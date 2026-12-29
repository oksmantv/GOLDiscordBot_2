import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Iterable, Optional

from .composition_service import composition_parts
from .event_repository import event_repository
from .roster_service import RANK_PREFIXES
from .mission_play_count_service import (
    canonicalize_history_name,
    normalize_mission_title,
    should_count_history_name,
)
from .training_play_count_service import (
    canonicalize_training_name,
    should_count_training_name,
)
from .year_review_repository import year_review_repository

_CANCELLED_PATTERN = re.compile(r"\b(cancelled|canceled)\b", re.IGNORECASE)
_TBA_PATTERN = re.compile(r"^\s*tb[ad]\s*$", re.IGNORECASE)

TOP_N = 5


@dataclass
class YearComparison:
    year: int
    missions_played: int
    missions_cancelled: int
    trainings_played: int


@dataclass
class YearReview:
    year: int
    is_partial_year: bool = False

    missions_played: int = 0
    missions_cancelled: int = 0
    missions_unset: int = 0  # past event day with blank / TBA mission
    trainings_played: int = 0
    trainings_cancelled: int = 0

    monthly_missions: list[int] = field(default_factory=lambda: [0] * 12)
    thursday_missions: int = 0
    sunday_missions: int = 0

    unique_missions: int = 0
    new_missions: int = 0  # missions played for the first time ever this year
    replayed_plays: int = 0  # plays that were not a first-time play

    top_missions: list[tuple[str, int]] = field(default_factory=list)
    top_trainings: list[tuple[str, int]] = field(default_factory=list)
    top_mission_creators: list[tuple[str, int]] = field(default_factory=list)
    top_trainers: list[tuple[str, int]] = field(default_factory=list)

    all_missions: list[tuple[str, int]] = field(default_factory=list)
    all_trainings: list[tuple[str, int]] = field(default_factory=list)
    all_mission_creators: list[tuple[str, int]] = field(default_factory=list)
    all_trainers: list[tuple[str, int]] = field(default_factory=list)
    compositions: list[tuple[str, int]] = field(default_factory=list)
    missions_with_composition: int = 0
    missions_without_composition: int = 0

    polls_total: int = 0
    polls_completed: int = 0
    polls_failed: int = 0
    polls_active: int = 0
    poll_frameworks: list[tuple[str, int]] = field(default_factory=list)

    loa_count: int = 0
    loa_members: int = 0
    loa_avg_days: float = 0.0
    loa_busiest_month: Optional[int] = None

    previous: Optional[YearComparison] = None


def _classify(name: str, kind: str) -> str:
    """Return 'played', 'cancelled', 'unset' or 'excluded' for an event name."""
    stripped = (name or "").strip()
    if not stripped or _TBA_PATTERN.match(stripped):
        return "unset"
    if stripped.upper() == "EVENT CANCELLED" or _CANCELLED_PATTERN.search(stripped):
        return "cancelled"
    if kind == "Mission":
        canonical = canonicalize_history_name(stripped)
        return "played" if should_count_history_name(canonical) else "excluded"
    canonical = canonicalize_training_name(stripped)
    return "played" if should_count_training_name(canonical) else "excluded"


_ROMAN_NUMERALS = {
    "i": "1", "ii": "2", "iii": "3", "iv": "4", "vi": "6",
    "vii": "7", "viii": "8", "ix": "9",
}


# Known misspellings / alternate names, applied after the key is normalised.
# alias key -> canonical key; canonical key -> display label.
_MISSION_KEY_ALIASES = {
    "brockendome": "brokendome",
}
_MISSION_LABEL_OVERRIDES = {
    "brokendome": "Operation Broken Dome",
}

# training series (casefold) -> canonical series label
_TRAINING_SERIES_ALIASES = {
    "mg/at range": "Machine Gun Teams",
}


def _mission_key(name: str) -> str:
    """Key used to decide that two event names are the same mission.

    Beyond the shared title normalisation this treats a trailing Roman numeral
    as its digit ("Break I" == "Break 1") and ignores spaces
    ("Broken Dome" == "Brokendome").  Single-letter V / X are left alone
    because they are too ambiguous.
    """
    title = normalize_mission_title(canonicalize_history_name(name), strip_event_wrapper=True)
    tokens = title.split()
    if len(tokens) > 1 and tokens[-1] in _ROMAN_NUMERALS:
        tokens[-1] = _ROMAN_NUMERALS[tokens[-1]]
    key = "".join(tokens)
    return _MISSION_KEY_ALIASES.get(key, key)


def _mission_label(name: str, key: str) -> str:
    return _MISSION_LABEL_OVERRIDES.get(key) or canonicalize_history_name(name)


# Training topics named after a composition collapse to that composition
# ("Mechanised Infantry", "Motorised Refresher" -> "Mechanised", "Motorised").
# Infantry itself is not collapsed: "Infantry Basics" is its own topic.
_TRAINING_COMPOSITION_RE = re.compile(
    r"^(?P<label>mechani[sz]ed|motori[sz]ed|amphibious|air assault|airborne|battle ?bus)\b",
    re.IGNORECASE,
)
_TRAINING_COMPOSITION_LABELS = {
    "mechanised": "Mechanised",
    "mechanized": "Mechanised",
    "motorised": "Motorised",
    "motorized": "Motorised",
    "amphibious": "Amphibious",
    "air assault": "Air Assault",
    "airborne": "Airborne",
    "battlebus": "Battlebus",
    "battle bus": "Battlebus",
}


def _training_series(name: str) -> str:
    """Reduce a training name to its series/topic.

    'CQB Rotation 2 - Movement in Built Up Terrain' -> 'CQB'
    'Mechanised Rotation - Session 1'               -> 'Mechanised'
    'Motorised Infantry - Combat'                   -> 'Motorised Infantry'
    """
    value = canonicalize_training_name(name)
    value = re.split(r"\s+[-–—]\s+", value, maxsplit=1)[0]
    value = re.sub(r"\([^)]*\)", " ", value)
    value = re.sub(r"\b(?:session|part|pt)\.?\s*\d+(?:\s*/\s*\d+)?", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\brotation\b", " ", value, flags=re.IGNORECASE)
    value = re.sub(r"\s*\d+(?:\s*/\s*\d+)?\s*$", " ", value)
    value = re.sub(r"\s+", " ", value).strip(" .-–—")
    value = value or canonicalize_training_name(name)
    composition = _TRAINING_COMPOSITION_RE.match(value)
    if composition:
        return _TRAINING_COMPOSITION_LABELS[composition.group("label").lower()]
    return _TRAINING_SERIES_ALIASES.get(value.casefold(), value)


def _training_key(name: str) -> str:
    key = _training_series(name).casefold()
    # "... Hammer Specialist Training" == "... Hammer Specialist"
    stripped = re.sub(r"\s+training$", "", key)
    return stripped or key


# Rank prefixes from the roster ("1Lt.", "Cpl.", ...) plus older shorthand.
_RANK_PREFIX_RE = re.compile(
    r"^(?:"
    + "|".join(
        re.escape(p.rstrip("."))
        for p in sorted({*RANK_PREFIXES, "Am.", "Sgt.", "Lt.", "Cpt.", "Capt.", "Maj."}, key=len, reverse=True)
    )
    + r")\.?(?:\s+|$)",
    re.IGNORECASE,
)


def _creator_key_and_label(name: str) -> tuple[str, str]:
    """Collapse variants like '🛡 Oksman' / 'Oksman 🛡' / '1Lt. Oksman' to one key."""
    label = re.sub(r"<a?:\w+:\d+>|:\w+:", " ", name or "")
    label = re.sub(r"[^\w\s.\-]|_", "", label, flags=re.UNICODE)
    label = re.sub(r"\s+", " ", label).strip(" .-")
    # Strip leading rank prefix(es); keep the name if nothing would remain.
    while True:
        stripped = _RANK_PREFIX_RE.sub("", label, count=1).strip(" .-")
        if not stripped or stripped == label:
            break
        label = stripped
    return label.casefold(), label


def _top_creators(
    rows: Iterable[tuple[str, int]], limit: Optional[int] = TOP_N
) -> list[tuple[str, int]]:
    counts: Counter = Counter()
    labels: dict[str, Counter] = {}
    for raw_name, _ in rows:
        key, label = _creator_key_and_label(raw_name)
        if not key:
            continue
        counts[key] += 1
        labels.setdefault(key, Counter())[label] += 1
    return [(labels[key].most_common(1)[0][0], n) for key, n in counts.most_common(limit)]


def _count_year(events: list, year: int, today: date) -> tuple[int, int, int]:
    missions = cancelled = trainings = 0
    for event in events:
        if not event.date or event.date.year != year:
            continue
        status = _classify(event.name, event.type)
        if event.type == "Mission":
            if status == "played" and event.date < today:
                missions += 1
            elif status == "cancelled":
                cancelled += 1
        elif event.type == "Training" and status == "played" and event.date < today:
            trainings += 1
    return missions, cancelled, trainings


def compute_year_review(
    events: list,
    year: int,
    *,
    compositions: Optional[dict[int, str]] = None,
    polls: Optional[list[dict]] = None,
    loas: Optional[list[dict]] = None,
    today: Optional[date] = None,
) -> YearReview:
    """Pure computation; ``events`` should hold all guild events (all years)."""
    today = today or date.today()
    compositions = compositions or {}
    review = YearReview(year=year, is_partial_year=year >= today.year)

    # First-ever play date per mission, across all years, for new-vs-replay.
    first_played: dict[str, date] = {}
    for event in sorted((e for e in events if e.date), key=lambda e: e.date):
        if event.type == "Mission" and event.date < today and _classify(event.name, "Mission") == "played":
            first_played.setdefault(_mission_key(event.name), event.date)

    mission_counts: Counter = Counter()
    mission_labels: dict[str, str] = {}
    training_counts: Counter = Counter()
    training_labels: dict[str, str] = {}
    mission_creator_rows: list[tuple[str, int]] = []
    trainer_rows: list[tuple[str, int]] = []
    composition_counts: Counter = Counter()
    new_keys: set[str] = set()

    for event in sorted((e for e in events if e.date and e.date.year == year), key=lambda e: e.date):
        status = _classify(event.name, event.type)

        if event.type == "Mission":
            if status == "cancelled":
                review.missions_cancelled += 1
            elif status == "unset" and event.date < today:
                review.missions_unset += 1
            elif status == "played" and event.date < today:
                review.missions_played += 1
                review.monthly_missions[event.date.month - 1] += 1
                if event.date.weekday() == 3:
                    review.thursday_missions += 1
                elif event.date.weekday() == 6:
                    review.sunday_missions += 1

                key = _mission_key(event.name)
                mission_counts[key] += 1
                mission_labels[key] = _mission_label(event.name, key)
                if first_played.get(key) == event.date and key not in new_keys:
                    new_keys.add(key)
                mission_creator_rows.append((event.creator_name, 1))

                composition = compositions.get(event.id)
                if composition:
                    review.missions_with_composition += 1
                    for part in composition_parts(composition):
                        composition_counts[part] += 1
                else:
                    review.missions_without_composition += 1

        elif event.type == "Training":
            if status == "cancelled":
                review.trainings_cancelled += 1
            elif status == "played" and event.date < today:
                review.trainings_played += 1
                key = _training_key(event.name)
                training_counts[key] += 1
                training_labels.setdefault(key, _training_series(event.name))
                trainer_rows.append((event.creator_name, 1))

    review.unique_missions = len(mission_counts)
    review.new_missions = len(new_keys)
    review.replayed_plays = review.missions_played - review.new_missions

    review.top_missions = [
        (mission_labels[k], n) for k, n in mission_counts.most_common(TOP_N) if n >= 2
    ]
    review.top_trainings = [
        (training_labels[k], n) for k, n in training_counts.most_common(TOP_N)
    ]
    review.top_mission_creators = _top_creators(mission_creator_rows)
    review.top_trainers = _top_creators(trainer_rows)
    # Full rankings (used by the markdown export)
    review.all_missions = [(mission_labels[k], n) for k, n in mission_counts.most_common()]
    review.all_trainings = [(training_labels[k], n) for k, n in training_counts.most_common()]
    review.all_mission_creators = _top_creators(mission_creator_rows, None)
    review.all_trainers = _top_creators(trainer_rows, None)
    review.compositions = composition_counts.most_common()

    # Polls
    polls = polls or []
    review.polls_total = len(polls)
    framework_counts: Counter = Counter()
    for poll in polls:
        status = (poll.get("status") or "").lower()
        if status == "completed":
            review.polls_completed += 1
        elif status == "failed":
            review.polls_failed += 1
        elif status == "active":
            review.polls_active += 1
        for fw in (poll.get("framework_filter") or "").split("+"):
            fw = fw.strip()
            if fw:
                framework_counts[fw] += 1
    review.poll_frameworks = framework_counts.most_common()

    # Leave of absence
    loas = loas or []
    review.loa_count = len(loas)
    review.loa_members = len({row["user_id"] for row in loas})
    if loas:
        lengths = [(row["end_date"] - row["start_date"]).days + 1 for row in loas]
        review.loa_avg_days = sum(lengths) / len(lengths)
        month_counts = Counter(row["start_date"].month for row in loas)
        review.loa_busiest_month = month_counts.most_common(1)[0][0]

    # Year-over-year
    prev_missions, prev_cancelled, prev_trainings = _count_year(events, year - 1, today)
    if prev_missions or prev_cancelled or prev_trainings:
        review.previous = YearComparison(year - 1, prev_missions, prev_cancelled, prev_trainings)

    return review


class YearReviewService:
    async def build(self, guild_id: int, year: int) -> YearReview:
        events = await event_repository.get_all_events_by_guild(guild_id)
        compositions = await year_review_repository.get_compositions(guild_id)
        polls = await year_review_repository.get_polls_in_year(guild_id, year)
        loas = await year_review_repository.get_loas_in_year(guild_id, year)
        return compute_year_review(
            events, year, compositions=compositions, polls=polls, loas=loas
        )


year_review_service = YearReviewService()
