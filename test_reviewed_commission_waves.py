"""Authentication, complete configurations, and replay of reviewed waves."""

import copy
import json
import unittest
from unittest.mock import patch

from public_poll_citations import load_reviews
from reviewed_commission_waves import (
    BOUNDED, COMPLETE, ROOT, admit_reviewed_waves, load_review,
    reconcile_reviewed_waves,
)


class ReviewedCommissionWavesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = json.loads((ROOT / "commission_notice_registry.json").read_bytes())
        cls.first = json.loads((ROOT / "polls.json").read_bytes())
        cls.runoff = json.loads((ROOT / "second_round_polls.json").read_bytes())["events"]
        cls.review = load_review()

    def test_complete_admissions_and_documentary_associations(self):
        first, added = admit_reviewed_waves(self.first, self.runoff, self.registry, self.registry)
        self.assertIn(added, ({}, {"commission:10430": 5, "commission:10404": 1, "commission:10166a": 4}))
        prior = {event["event_id"]: event for event in self.first + self.runoff}
        after = {event["event_id"]: event for event in first + self.runoff}
        self.assertEqual(wanted := {key: after[key] for key in prior}, prior)
        self.assertEqual(len(wanted) + sum(added.values()), len(after))
        registry = copy.deepcopy(self.registry)
        reconcile_reviewed_waves(registry, first + self.runoff)
        notice_by_id = {notice["notice_id"]: notice for notice in registry["notices"]}
        for number, record in self.review.items():
            decision = notice_by_id["commission:" + number]["coverage"]
            if number == "10424":
                self.assertEqual(decision, {"state": "unresolved", "method": BOUNDED, "matched_event_ids": []})
                self.assertEqual([row["published_bound"] for row in record["documentary_obligations"]], ["<1%"] * 3)
            else:
                self.assertEqual(decision["method"], COMPLETE)
                self.assertEqual(decision["matched_event_ids"], sorted(row["event_id"] for row in record["observations"]))
        self.assertEqual(
            admit_reviewed_waves(first, self.runoff, registry, registry), (first, {})
        )

    def test_altered_missing_and_duplicate_evidence_is_rejected(self):
        first, _ = admit_reviewed_waves(self.first, self.runoff, self.registry, self.registry)
        registry = copy.deepcopy(self.registry)
        reconcile_reviewed_waves(registry, first + self.runoff)
        elabe = [event for event in first if event.get("official_notice_id") == "commission:10430"]
        self.assertEqual(len(elabe), 5)
        replacements = (
            [event for event in first if event not in elabe],
            [event for event in first if event != elabe[0]],
            first + elabe[:1],
            [{**event, "sample_size": 1506} if event == elabe[0] else event for event in first],
            [{**event, "candidates": [{**candidate, "score": 0} for candidate in event["candidates"]]}
             if event == elabe[0] else event for event in first],
        )
        for candidate in replacements:
            with self.subTest(size=len(candidate)), self.assertRaises(ValueError):
                admit_reviewed_waves(candidate, self.runoff, registry, registry)
        for field, invalid in (("listed_url", "https://example.test/incorrect"),
                               ("content_sha256", "a" * 64),
                               ("survey_metadata", {})):
            changed = copy.deepcopy(registry)
            next(notice for notice in changed["notices"] if notice["notice_id"] == "commission:10430")[field] = invalid
            with self.subTest(field=field), self.assertRaises(ValueError):
                admit_reviewed_waves(first, self.runoff, changed, registry)
        with patch("reviewed_commission_waves.REVIEW_SHA256", "0" * 64), self.assertRaisesRegex(ValueError, "catalog"):
            load_review()

    def test_public_citations_remain_authenticated(self):
        self.assertEqual(len(load_reviews()), 30)
