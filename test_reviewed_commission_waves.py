"""Authentication, complete configurations, and replay of reviewed waves."""

import copy
import json
import re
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
        first, runoff, added = admit_reviewed_waves(self.first, self.runoff, self.registry, self.registry)
        expected_counts = {"commission:10442": 5, "commission:10433": 3, "commission:10434": 6, "commission:10436": 12}
        self.assertEqual(added, {notice_id: expected_counts[notice_id] for notice_id in added})
        prior = {event["event_id"]: event for event in self.first + self.runoff}
        after = {event["event_id"]: event for event in first + runoff}
        self.assertEqual(wanted := {key: after[key] for key in prior}, prior)
        self.assertEqual(len(wanted) + sum(added.values()), len(after))
        registry = copy.deepcopy(self.registry)
        reconcile_reviewed_waves(registry, first + runoff)
        notice_by_id = {notice["notice_id"]: notice for notice in registry["notices"]}
        for number, record in self.review.items():
            decision = notice_by_id["commission:" + number]["coverage"]
            if number == "10424":
                self.assertEqual(decision, {"state": "unresolved", "method": BOUNDED, "matched_event_ids": []})
                self.assertEqual([row["published_bound"] for row in record["documentary_obligations"]], ["<1%"] * 3)
            elif number == "10371":
                self.assertEqual(decision["state"], "unresolved")
                self.assertEqual(record["documentary_obligations"][0]["candidates"][5],
                                 {"name": "Karim Bouamrane", "score": "<1%"})
                self.assertEqual([r["page"] for r in record["observations"]], [14, 15, 16, 17])
            elif number in ("10433", "10434"):
                self.assertEqual(decision["state"], "unresolved")
                self.assertEqual([item["candidates"][0]["score"] for item in record["documentary_obligations"]],
                                 ["<1%"] if number == "10433" else ["-", "-"])
            else:
                self.assertEqual(decision["method"], COMPLETE)
                self.assertEqual(decision["matched_event_ids"], sorted(row["event_id"] for row in record["observations"]))
        self.assertEqual(
            admit_reviewed_waves(first, runoff, registry, registry), (first, runoff, {})
        )

    def test_altered_missing_and_duplicate_evidence_is_rejected(self):
        first, runoff, _ = admit_reviewed_waves(self.first, self.runoff, self.registry, self.registry)
        registry = copy.deepcopy(self.registry)
        reconcile_reviewed_waves(registry, first + runoff)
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
                admit_reviewed_waves(candidate, runoff, registry, registry)
        for field, invalid in (("listed_url", "https://example.test/incorrect"),
                               ("content_sha256", "a" * 64),
                               ("survey_metadata", {})):
            changed = copy.deepcopy(registry)
            next(notice for notice in changed["notices"] if notice["notice_id"] == "commission:10430")[field] = invalid
            with self.subTest(field=field), self.assertRaises(ValueError):
                admit_reviewed_waves(first, runoff, changed, registry)
        with patch("reviewed_commission_waves.REVIEW_SHA256", "0" * 64), self.assertRaisesRegex(ValueError, "catalog"):
            load_review()

    def test_opinionway_second_hypothesis_matches_published_column_and_replays(self):
        import re
        from pypdf import PdfReader

        pdf = PdfReader(ROOT / "test_fixtures/fr27_polling/commission-10371.pdf")
        self.assertIn("Karim Bouamrane <1%", pdf.pages[12].extract_text())
        page = pdf.pages[13].extract_text().split("N’expriment")[0]
        rows = re.findall(r"^(.+?) (\d+)%(?: \d+%){8}\s*$", page, re.MULTILINE)
        self.assertEqual(len(rows), 13)
        first, runoff, _ = admit_reviewed_waves(self.first, self.runoff, self.registry, self.registry)
        published_registry = copy.deepcopy(self.registry)
        reconcile_reviewed_waves(published_registry, first + runoff)
        [event] = [row for row in first if row.get("official_notice_id") == "commission:10371"]
        self.assertEqual(event["candidates"], [{"name": name, "score": int(score)} for name, score in rows])
        self.assertEqual(event["sample_size"], 964)
        self.assertIn("Expriment un vote : 600 personnes", page)
        self.assertEqual(self.review["10371"]["observations"][0]["bases"]["expressed_certain_voters"], 600)
        before = [row for row in first if row != event]
        with self.assertRaisesRegex(ValueError, "previous admission"):
            admit_reviewed_waves(before, runoff, published_registry, published_registry)
        previous = copy.deepcopy(published_registry)
        notice = next(n for n in previous["notices"] if n["notice_id"] == "commission:10371")
        notice["coverage"]["method"] = "no_exact_published_wave"
        self.assertEqual(admit_reviewed_waves(before, runoff, published_registry, previous),
                         (first, runoff, {"commission:10371": 1}))

    def test_december_rounds_bases_and_retention(self):
        first, runoff, _ = admit_reviewed_waves(self.first, self.runoff, self.registry, self.registry)
        registry = copy.deepcopy(self.registry)
        reconcile_reviewed_waves(registry, first + runoff)
        for number, expected in (("10433", (0, 3)), ("10434", (2, 4)), ("10436", (6, 6)), ("10442", (3, 2))):
            notice = "commission:" + number
            self.assertEqual(tuple(sum(e.get("official_notice_id") == notice for e in rows)
                                   for rows in (first, runoff)), expected)
            reduced = [[e for e in rows if e.get("official_notice_id") != notice]
                       for rows in (first, runoff)]
            with self.assertRaisesRegex(ValueError, "previous admission"):
                admit_reviewed_waves(*reduced, registry, registry)
        yougov = self.review["10436"]["observations"]
        self.assertEqual([row["bases"]["weighted_decided"] for row in yougov],
                         [712, 698, 700, 684, 670, 703, 594, 647, 597, 583, 461, 561])
        self.assertEqual([row["admission"]["reported_total"] for row in yougov[:6]],
                         [101, 100, 100, 101, 101, 99])

    def test_harris_ballots_match_the_notice_and_reject_competing_admission(self):
        from pypdf import PdfReader

        notice_id = "commission:10442"
        pdf = PdfReader(ROOT / "test_fixtures/fr27_polling/commission-10442.pdf")
        first, runoff, added = admit_reviewed_waves(self.first, self.runoff, self.registry, self.registry)
        self.assertIn(added.get(notice_id), (None, 5))
        events = {e["event_id"]: e for e in first + runoff if e.get("official_notice_id") == notice_id}
        observations = self.review["10442"]["observations"]
        self.assertEqual([(item["page"], item["bases"]["expressed_certain_voters"]) for item in observations],
                         [(37, 1347), (40, 1345), (43, 1341), (51, 1135), (54, 1103)])
        for item in observations:
            event = events[item["event_id"]]
            page = pdf.pages[item["page"] - 1].extract_text(extraction_mode="layout")
            rows = re.findall(r"^ {8,}([^\n]+?) {2,}(\d+) {2,}(?:[+-]\d+|=) *$", page, re.MULTILINE)
            self.assertEqual(event["candidates"], [{"name": name, "score": int(score)} for name, score in rows])
            self.assertIn(f"soit {item['bases']['expressed_certain_voters']:,} personnes".replace(",", " "), page)
            self.assertEqual((event["fieldwork_start"], event["fieldwork_end"]), ("2026-12-15", "2026-12-17"))
            self.assertEqual((event["sample_scope"], event["sample_size"]), ("registered_voters", 2059))
            self.assertEqual(item["bases"]["adults"], 2388)
            self.assertEqual(event["commissioner"], "M6, RTL et L’Express")

        competing = dict(next(iter(events.values())), event_id="f" * 64,
                         pollster="Harris pour M6, RTL et L'Express",
                         source_url="https://example.test/harris.pdf", official_notice_id=None)
        with self.assertRaisesRegex(ValueError, "10442 observation duplicate, unexpected or altered"):
            admit_reviewed_waves(first + [competing], runoff, self.registry, self.registry)

    def test_public_citations_remain_authenticated(self):
        self.assertEqual(len(load_reviews()), 30)
