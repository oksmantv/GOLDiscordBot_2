import logging
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Iterable, Optional

from .event_repository import event_repository
from .mission_play_count_service import (
    canonicalize_history_name,
    find_best_matching_thread_for_history_name,
    should_count_history_name,
)
from .year_review_repository import year_review_repository

logger = logging.getLogger(__name__)

COMPOSITION_SEPARATOR = " / "

# alias (lowercase) -> canonical label
_COMPOSITION_ALIASES = {
    "infantry": "Infantry",
    "motorised": "Motorised",
    "motorized": "Motorised",
    "mechanized": "Mechanized",
    "mechanised": "Mechanized",
    "air assault": "Air Assault",
    "airborne": "Air Assault",
    "amphibious": "Amphibious",
    "armored": "Armored",
    "armoured": "Armored",
    "battlebus": "Battlebus",
    "battle bus": "Battlebus",
    "special forces": "Special Forces",
}

# Matches a briefing line such as:
#   Composition: Infantry
#   **Composition:** Infantry
#   **Composition**: Motorised
#   > Composition : Mechanized
_COMPOSITION_LINE_RE = re.compile(
    r"^[ \t>#*_\-•]*(?:<a?:\w+:\d+>[ \t]*)?composition[ \t*_]*[:：][ \t*_]*(?P<value>[^\n]+?)[ \t*_]*$",
    re.IGNORECASE | re.MULTILINE,
)

_EMOJI_TAG_RE = re.compile(r"<a?:\w+:\d+>|:\w+:")


def extract_composition_from_text(text: str) -> Optional[str]:
    """Return the raw value of the first ``Composition: X`` line, if any."""
    if not text:
        return None
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    match = _COMPOSITION_LINE_RE.search(normalized)
    if not match:
        return None
    value = _EMOJI_TAG_RE.sub("", match.group("value"))
    value = re.sub(r"[*_`~]+", "", value).strip(" \t-–—:")
    return value or None


def normalize_composition(
    raw: str,
    *,
    preferred_labels: Iterable[str] = (),
    keep_unknown: bool = True,
) -> Optional[str]:
    """Map a free-text composition to canonical label(s).

    Known compositions found in ``raw`` are returned in order of appearance,
    joined with ``COMPOSITION_SEPARATOR``.  When nothing is recognised the
    cleaned raw text is returned (or ``None`` if ``keep_unknown`` is False).
    """
    cleaned = re.sub(r"\s+", " ", (raw or "")).strip()
    if not cleaned:
        return None

    preferred = {label.strip().lower(): label.strip() for label in preferred_labels if label}

    found: list[tuple[int, str]] = []
    # Longest aliases first so "air assault" is not shadowed by shorter ones.
    for alias in sorted(_COMPOSITION_ALIASES, key=len, reverse=True):
        match = re.search(rf"\b{re.escape(alias)}\b", cleaned, re.IGNORECASE)
        if match:
            canonical = _COMPOSITION_ALIASES[alias]
            canonical = preferred.get(canonical.lower(), canonical)
            found.append((match.start(), canonical))

    if not found:
        return cleaned[:100] if keep_unknown else None

    found.sort(key=lambda item: item[0])
    labels: list[str] = []
    for _, label in found:
        if label not in labels:
            labels.append(label)
    # Infantry is played in every mission, so it only counts when it is the
    # sole composition; otherwise the higher category (Amphibious, ...) wins.
    if len(labels) > 1:
        labels = [label for label in labels if label.lower() != "infantry"] or labels
    return COMPOSITION_SEPARATOR.join(labels)


def composition_parts(stored: str) -> list[str]:
    """Split a stored composition into counted categories.

    Re-normalises so rows stored before alias changes (e.g. "Airborne",
    "Amphibious / Infantry") are counted correctly without a resync.
    """
    normalized = normalize_composition(stored)
    if not normalized:
        return []
    return [p.strip() for p in normalized.split(COMPOSITION_SEPARATOR.strip()) if p.strip()]


def resolve_composition(
    text: str,
    tag_names: Iterable[str] = (),
    *,
    preferred_labels: Iterable[str] = (),
) -> Optional[tuple[str, str]]:
    """Resolve a composition for a briefing.

    Returns ``(composition, source)`` where source is ``"text"`` or ``"tags"``.
    The ``Composition:`` line in the briefing wins when it names a known
    composition.  Otherwise the thread's forum tags are used (they are curated,
    so a typo like "Boterrised" in the text resolves to the "Amphibious" tag).
    Unrecognised text is only kept as a last resort.
    """
    raw = extract_composition_from_text(text)
    if raw:
        known = normalize_composition(raw, preferred_labels=preferred_labels, keep_unknown=False)
        if known:
            return known, "text"

    tag_text = " ".join(t for t in tag_names if t)
    if tag_text:
        from_tags = normalize_composition(
            tag_text, preferred_labels=preferred_labels, keep_unknown=False
        )
        if from_tags:
            return from_tags, "tags"

    if raw:
        unknown = normalize_composition(raw, preferred_labels=preferred_labels)
        if unknown:
            return unknown, "text"

    return None


@dataclass
class CompositionSyncResult:
    year: int
    checked: int = 0
    already_set: int = 0
    updated: int = 0
    no_thread: list[str] = field(default_factory=list)
    no_composition: list[str] = field(default_factory=list)
    # raw "Composition:" text -> stored composition (for human review)
    raw_mappings: dict[str, str] = field(default_factory=dict)


class CompositionSyncService:
    """Fills ``events.composition`` for a year from the briefing forum."""

    async def _read_thread_text(self, thread) -> str:
        message = getattr(thread, "starter_message", None)
        if message is None:
            try:
                message = await thread.fetch_message(thread.id)
            except Exception as e:
                logger.warning("Could not fetch starter message for thread %s: %s", thread.id, e)
                return ""
        parts = [message.content or ""]
        for embed in getattr(message, "embeds", []) or []:
            if embed.description:
                parts.append(embed.description)
        return "\n".join(parts)

    @staticmethod
    def _thread_tag_names(thread) -> list[str]:
        return [tag.name.strip() for tag in getattr(thread, "applied_tags", []) or []]

    async def sync_year(
        self,
        guild_id: int,
        threads: list,
        year: int,
        *,
        overwrite: bool = False,
        preferred_labels: Iterable[str] = (),
    ) -> CompositionSyncResult:
        result = CompositionSyncResult(year=year)
        preferred_labels = list(preferred_labels)

        events = await event_repository.get_events_by_guild_and_date_range(
            guild_id, date(year, 1, 1), date(year, 12, 31)
        )
        missions = [
            e for e in events
            if e.type == "Mission"
            and should_count_history_name(canonicalize_history_name(e.name))
        ]
        existing = await year_review_repository.get_compositions(guild_id)
        winners = await year_review_repository.get_completed_poll_winners(guild_id)
        threads_by_id = {t.id: t for t in threads}
        text_cache: dict[int, str] = {}

        for event in missions:
            result.checked += 1
            if event.id in existing and not overwrite:
                result.already_set += 1
                continue

            thread = threads_by_id.get(winners.get(event.id))
            if thread is None:
                thread, _score = find_best_matching_thread_for_history_name(event.name, threads)
            if thread is None:
                result.no_thread.append(f"{event.date:%Y-%m-%d} {event.name}")
                continue

            if thread.id not in text_cache:
                text_cache[thread.id] = await self._read_thread_text(thread)

            resolved = resolve_composition(
                text_cache[thread.id],
                self._thread_tag_names(thread),
                preferred_labels=preferred_labels,
            )
            if resolved is None:
                result.no_composition.append(f"{event.date:%Y-%m-%d} {event.name}")
                continue

            composition, source = resolved
            await year_review_repository.set_composition(event.id, composition, thread.id)
            result.updated += 1
            if source == "text":
                raw = extract_composition_from_text(text_cache[thread.id]) or composition
                result.raw_mappings[raw] = composition

        return result


composition_sync_service = CompositionSyncService()
