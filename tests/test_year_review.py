from __future__ import annotations

import unittest
from datetime import date
from types import SimpleNamespace

from services.composition_service import (
    composition_parts,
    extract_composition_from_text,
    normalize_composition,
    resolve_composition,
)
from services.year_review_markdown import build_year_review_markdown
from services.year_review_service import compute_year_review


def _ev(id, d, type_, name, creator="Oksman"):
    return SimpleNamespace(id=id, date=d, type=type_, name=name, creator_name=creator)


class CompositionParsingTests(unittest.TestCase):
    def test_extracts_plain_and_markdown_lines(self):
        self.assertEqual(extract_composition_from_text("Terrain: X\nComposition: Infantry\nTime: 20"), "Infantry")
        self.assertEqual(extract_composition_from_text("**Composition:** Motorised"), "Motorised")
        self.assertEqual(extract_composition_from_text("**Composition**: Mechanized"), "Mechanized")
        self.assertEqual(extract_composition_from_text("> composition : Air Assault\r\nfoo"), "Air Assault")

    def test_no_composition_line(self):
        self.assertIsNone(extract_composition_from_text("Just a briefing"))
        self.assertIsNone(extract_composition_from_text(""))

    def test_normalize_known_and_variants(self):
        self.assertEqual(normalize_composition("motorized"), "Motorised")
        self.assertEqual(normalize_composition("Armoured platoon"), "Armored")
        self.assertEqual(normalize_composition("Infantry + Armored"), "Armored")

    def test_normalize_unknown(self):
        self.assertEqual(normalize_composition("Weird Thing"), "Weird Thing")
        self.assertIsNone(normalize_composition("Weird Thing", keep_unknown=False))

    def test_preferred_label_spelling(self):
        self.assertEqual(normalize_composition("infantry", preferred_labels=["INFANTRY"]), "INFANTRY")

    def test_typo_in_text_falls_back_to_forum_tag(self):
        self.assertEqual(
            resolve_composition("Composition: Boterrised", ["Framework 3.0", "Sunday", "Amphibious"]),
            ("Amphibious", "tags"),
        )
        # No usable tag: keep the raw text as last resort.
        self.assertEqual(
            resolve_composition("Composition: Boterrised", ["Sunday"]), ("Boterrised", "text")
        )
        self.assertEqual(normalize_composition("Airborne (MV-22)"), "Airborne")

    def test_infantry_dropped_when_combined(self):
        self.assertEqual(normalize_composition("Amphibious / Infantry"), "Amphibious")
        self.assertEqual(normalize_composition("Infantry / Motorised"), "Motorised")
        self.assertEqual(normalize_composition("Infantry"), "Infantry")
        self.assertEqual(composition_parts("Motorised / Mechanized"), ["Motorised", "Mechanised"])
        self.assertEqual(composition_parts("Airborne"), ["Airborne"])
        self.assertEqual(normalize_composition("Mechanized Infantry"), "Mechanised")

    def test_resolve_prefers_text_then_tags(self):
        self.assertEqual(resolve_composition("Composition: Armored", ["Infantry"]), ("Armored", "text"))
        self.assertEqual(resolve_composition("no line", ["Framework 3.0", "Infantry"]), ("Infantry", "tags"))
        self.assertIsNone(resolve_composition("no line", ["Framework 3.0", "Sunday"]))


class YearReviewComputeTests(unittest.TestCase):
    def setUp(self):
        self.today = date(2026, 12, 28)
        self.events = [
            # 2025 (previous year)
            _ev(1, date(2025, 3, 6), "Mission", "Operation Old"),
            # 2026
            _ev(2, date(2026, 1, 4), "Mission", "Operation Alpha", "🛡 Oksman"),
            _ev(3, date(2026, 1, 8), "Mission", "Operation Old", "Oksman"),
            _ev(4, date(2026, 1, 8), "Training", "CQB Basics", "Blu."),
            _ev(5, date(2026, 1, 11), "Mission", "EVENT CANCELLED"),
            _ev(6, date(2026, 2, 1), "Mission", "Replay - Operation Alpha", "Oksman 🛡"),
            _ev(7, date(2026, 2, 5), "Training", "CQB Basics", "Blu."),
            _ev(8, date(2026, 2, 8), "Mission", "TBA"),
            _ev(9, date(2027, 1, 3), "Mission", "Operation Future"),
        ]
        self.review = compute_year_review(
            self.events,
            2026,
            compositions={2: "Infantry", 3: "Motorised / Infantry"},
            polls=[
                {"status": "completed", "framework_filter": "Framework 3.0"},
                {"status": "failed", "framework_filter": "Framework 3.0 + Framework 4.0"},
            ],
            loas=[
                {"user_id": 1, "start_date": date(2026, 3, 1), "end_date": date(2026, 3, 7)},
                {"user_id": 2, "start_date": date(2026, 3, 10), "end_date": date(2026, 3, 10)},
            ],
            today=self.today,
        )

    def test_markdown_export_has_full_lists(self):
        md = build_year_review_markdown(self.review)
        self.assertTrue(md.startswith("# Year in Review - 2026"))
        self.assertIn("| Operation Alpha | 2 |", md)
        self.assertIn("## Training topics", md)
        self.assertIn("| CQB Basics | 2 |", md)
        self.assertIn("Compared to 2025", md)

    def test_counts(self):
        r = self.review
        self.assertEqual(r.missions_played, 3)
        self.assertEqual(r.missions_cancelled, 1)
        self.assertEqual(r.missions_unset, 1)
        self.assertEqual(r.trainings_played, 2)
        self.assertEqual(r.thursday_missions, 1)
        self.assertEqual(r.sunday_missions, 2)
        self.assertEqual(r.monthly_missions[0], 2)
        self.assertEqual(r.monthly_missions[1], 1)

    def test_new_vs_replay(self):
        r = self.review
        self.assertEqual(r.unique_missions, 2)
        # Alpha first played this year; Old was played in 2025 already.
        self.assertEqual(r.new_missions, 1)
        self.assertEqual(r.replayed_plays, 2)
        self.assertEqual(r.top_missions, [("Operation Alpha", 2)])

    def test_training_series_grouping(self):
        from services.year_review_service import _training_series

        cases = {
            "CQB Rotation 2 - Movement in Built Up Terrain": "CQB",
            "Mechanised Rotation - Session 1": "Mechanised",
            "Mechanised 1 - IFV Crews": "Mechanised",
            "Mechanised Infantry 3": "Mechanised",
            "Mechanized Infantry": "Mechanised",
            "Motorised Infantry - Combat": "Motorised",
            "Motorised Infantry Training": "Motorised",
            "Motorised Refresher": "Motorised",
            "Infantry Basics": "Infantry Basics",
            "60mm Mortars - Skills & Squad Context": "60mm Mortars",
            "Amphibious Concepts (Continuation)": "Amphibious",
            "Amphibious Doctrine Basics": "Amphibious",
            "Air Assault Exercise": "Air Assault",
            "Unspecified Ground Training & Hammer Specialist Pt.2": "Unspecified Ground Training & Hammer Specialist",
        }
        for raw, expected in cases.items():
            self.assertEqual(_training_series(raw), expected, raw)

    def test_training_key_ignores_trailing_training(self):
        from services.year_review_service import _training_key

        self.assertEqual(
            _training_key("Unspecified Ground Training & Hammer Specialist Training"),
            _training_key("Unspecified Ground Training & Hammer Specialist"),
        )

    def test_mission_key_numerals_and_spacing(self):
        from services.year_review_service import _mission_key, _mission_label, _training_series

        key = _mission_key("Operation Broken Dome")
        for variant in ("Operation Brockendome", "Operation Brokendome", "Operation Broken Dome"):
            self.assertEqual(_mission_key(variant), key, variant)
        self.assertEqual(_mission_label("Operation Brockendome", key), "Operation Broken Dome")
        self.assertEqual(_training_series("MG/AT Range"), _training_series("Machine Gun Teams"))

        self.assertEqual(
            _mission_key("Operation Chernarus Break I"), _mission_key("Operation Chernarus Break 1")
        )
        self.assertEqual(_mission_key("Operation Broken Dome"), _mission_key("Operation Brokendome"))
        # Different parts must stay different.
        self.assertNotEqual(
            _mission_key("Operation Chernarus Break II"), _mission_key("Operation Chernarus Break III")
        )
        self.assertEqual(
            _mission_key("Operation Chernarus Break II"), _mission_key("Operation Chernarus Break 2")
        )

    def test_creators_are_merged(self):
        self.assertEqual(self.review.top_mission_creators[0], ("Oksman", 3))

    def test_creator_rank_prefixes_and_emoji_are_stripped(self):
        from services.year_review_service import _creator_key_and_label

        for raw in ("Oksman", "🛡 Oksman", "Oksman 🛡", "1Lt. Oksman", "1Lt Oksman",
                    "<:1Lt:1477456471892561972> Oksman", "Cpl. Oksman", "LCpl. oksman"):
            self.assertEqual(_creator_key_and_label(raw)[0], "oksman", raw)
        self.assertEqual(_creator_key_and_label("Blu.")[0], _creator_key_and_label("Blu")[0])
        self.assertEqual(_creator_key_and_label("Cpl. Filth")[1], "Filth")
        # A name that is only a rank token is kept rather than emptied.
        self.assertEqual(_creator_key_and_label("Cpl.")[0], "cpl")

    def test_compositions(self):
        r = self.review
        self.assertEqual(dict(r.compositions), {"Infantry": 1, "Motorised": 1})
        self.assertEqual(r.missions_with_composition, 2)
        self.assertEqual(r.missions_without_composition, 1)

    def test_polls_loa_and_comparison(self):
        r = self.review
        self.assertEqual((r.polls_total, r.polls_completed, r.polls_failed), (2, 1, 1))
        self.assertEqual(dict(r.poll_frameworks), {"Framework 3.0": 2, "Framework 4.0": 1})
        self.assertEqual(r.loa_count, 2)
        self.assertEqual(r.loa_members, 2)
        self.assertAlmostEqual(r.loa_avg_days, 4.0)
        self.assertEqual(r.loa_busiest_month, 3)
        self.assertEqual(r.previous.missions_played, 1)
        self.assertTrue(r.is_partial_year)


if __name__ == "__main__":
    unittest.main()
