import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import reviewed_notice_10415 as review
from commission_notice_coverage import reconcile_commission_notices, unresolved_coverage
from poll_contract import validate_poll_events


class Ipsos10415ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.evidence = review.load_review()
        cls.notice = {
            **cls.evidence["notice_identity"],
            "confirmed_rounds": cls.evidence["round_evidence"]["discovered_rounds"],
            "coverage": unresolved_coverage("no_exact_published_wave"),
        }

    def admit(self, first=(), runoff=(), notice=None):
        return review.admit_ipsos_10415(list(first), list(runoff), {"notices": [notice or self.notice]})

    def test_five_exact_registered_ballots_are_admitted_once(self):
        events, count = self.admit()
        self.assertEqual((len(events), count), (5, 5))
        validate_poll_events(events)
        records = {row["event_id"]: row for row in self.evidence["configurations"]}
        self.assertEqual(
            [row["expressed_certain_voters"] for row in self.evidence["configurations"]],
            [9376, 9265, 9247, 9165, 9102],
        )
        for event in events:
            record = records.pop(event["event_id"])
            self.assertEqual(event["round"], "first_round")
            self.assertEqual(event["official_notice_id"], review.NOTICE_ID)
            self.assertEqual(event["source_url"], review.OFFICIAL_PDF)
            self.assertEqual((event["fieldwork_start"], event["fieldwork_end"]), ("2026-11-26", "2026-12-03"))
            self.assertEqual((event["sample_scope"], event["sample_size"]), ("registered_voters", 12490))
            self.assertEqual(event["respondent_bases"], {
                "expressed_certain_voters": record["expressed_certain_voters"]
            })
            self.assertEqual(event["candidates"], record["candidates"])
            polony = [c for c in event["candidates"] if c["name"] == "Natacha Polony"]
            self.assertEqual(polony, [{"name": "Natacha Polony", "score": 1}] if record["hypothesis"] == "H1" else [])
        self.assertFalse(records)
        self.assertEqual(self.admit(events), (events, 0))

    def test_historical_transaction_without_this_notice_requires_no_new_fixtures(self):
        with patch.object(review, "load_review", side_effect=AssertionError("unexpected new evidence")):
            self.assertEqual(review.admit_ipsos_10415([], [], {"notices": []}), ([], 0))
        events, _ = self.admit()
        with self.assertRaisesRegex(ValueError, "notice is missing or duplicated"):
            review.admit_ipsos_10415(events, [], {"notices": []})
        with self.assertRaisesRegex(ValueError, "notice is missing or duplicated"):
            review.admit_ipsos_10415([], [], {"notices": [self.notice, self.notice]})

    def test_reconciliation_requires_every_configuration_and_corrects_only_round_markers(self):
        events, _ = self.admit()
        notice = copy.deepcopy(self.notice)
        registry = {"notices": [notice]}
        summary = reconcile_commission_notices(registry, [], reviewed_events=[])
        self.assertEqual(notice, self.notice)
        self.assertEqual(summary["unresolved_notice_ids"], [review.NOTICE_ID])
        for partial in (events[:-1], events + [events[0]]):
            with self.assertRaisesRegex(ValueError, "missing, duplicate or altered"):
                reconcile_commission_notices(registry, partial, reviewed_events=partial)
            self.assertEqual(notice, self.notice)
        summary = reconcile_commission_notices(registry, events, reviewed_events=events)
        self.assertEqual(summary["unresolved_notice_ids"], [])
        self.assertEqual(notice, {
            **self.notice, "confirmed_rounds": ["first_round"],
            "coverage": {
                "state": "reconciled", "matched_event_ids": sorted(e["event_id"] for e in events),
                "method": "reviewed_10415_exact_first_round_configurations",
            },
        })
        self.assertEqual(self.admit(events, notice=notice), (events, 0))
        with self.assertRaisesRegex(ValueError, "missing its reviewed events"):
            self.admit(notice=notice)
        summary = reconcile_commission_notices(registry, [], reviewed_events=[])
        self.assertEqual(summary["unresolved_notice_ids"], [review.NOTICE_ID])
        self.assertEqual(notice["coverage"], unresolved_coverage("no_exact_published_wave"))
        self.assertEqual(notice["confirmed_rounds"], ["first_round"])

    def test_changed_notice_identity_does_not_pass_either_admission_or_reconciliation(self):
        events, _ = self.admit()
        for field, value in (
            ("content_sha256", "a" * 64),
            ("listed_url", "https://www.commission-des-sondages.fr/medias/fichiers/add/2443"),
            ("resolved_url", "https://www.commission-des-sondages.fr/unrelated.pdf"),
            ("confirmed_rounds", ["second_round"]),
            ("survey_metadata", {"fieldwork_start": "2026-11-27", "fieldwork_end": "2026-12-03"}),
        ):
            changed = {**self.notice, field: value}
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "notice identity changed"):
                self.admit(notice=changed)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "notice identity changed"):
                reconcile_commission_notices({"notices": [changed]}, events, reviewed_events=events)

    def test_changed_or_missing_bytes_in_both_pdfs_are_rejected(self):
        documents = ("commission-10415.pdf", "ipsos-10415-cevipof.pdf")
        for name in documents:
            for missing in (True, False):
                with self.subTest(document=name, missing=missing), tempfile.TemporaryDirectory() as prefix:
                    root = Path(prefix)
                    for source in documents:
                        if source != name or not missing:
                            data = (review._PDF_DIR / source).read_bytes()
                            (root / source).write_bytes(data if source != name else data + b"tampered")
                    with patch.object(review, "_PDF_DIR", root):
                        error = FileNotFoundError if missing else ValueError
                        with self.assertRaises(error):
                            self.admit()

    def test_changed_transcription_is_rejected_even_when_both_pdfs_still_match(self):
        bad = copy.deepcopy(self.evidence)
        bad["configurations"][0]["expressed_certain_voters"] += 1
        with tempfile.TemporaryDirectory() as prefix:
            path = Path(prefix) / "review.json"
            path.write_text(json.dumps(bad), encoding="utf-8")
            with patch.object(review, "_REVIEW", path), self.assertRaisesRegex(ValueError, "review changed"):
                self.admit()

    def test_changed_scores_bases_source_and_polony_omission_are_rejected(self):
        events, _ = self.admit()
        event = next(e for e in events if any(c["name"] == "Natacha Polony" for c in e["candidates"]))
        rest = [e for e in events if e is not event]
        for field, value in (
            ("candidates", [c for c in event["candidates"] if c["name"] != "Natacha Polony"]),
            ("candidates", [{**event["candidates"][0], "score": 0}, *event["candidates"][1:]]),
            ("sample_size", 9376),
            ("respondent_bases", {"expressed_certain_voters": 12490}),
            ("source_url", review.RESULTS_PDF),
            ("fieldwork_start", "2026-11-27"),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "altered configurations"):
                self.admit([{**event, field: value}, *rest])

    def test_alternative_identity_candidates_and_runoff_cannot_join_the_wave(self):
        events, _ = self.admit()
        event = events[0]
        duplicate = {**event, "event_id": "f" * 64, "pollster": "Ipsos BVA", "source_url": review.RESULTS_PDF}
        runoff = {**event, "event_id": "e" * 64, "round": "second_round"}
        with self.assertRaisesRegex(ValueError, "duplicate or altered"):
            self.admit([*events, duplicate])
        with self.assertRaisesRegex(ValueError, "duplicate or altered"):
            self.admit(events, [runoff])
