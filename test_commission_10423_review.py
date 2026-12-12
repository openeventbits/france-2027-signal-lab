
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import reviewed_notice_10423 as review
from commission_notice_coverage import reconcile_commission_notices, unresolved_coverage
from fetch_polls import validate_second_round_event
from poll_contract import validate_poll_events


class Ifop10423ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.evidence = review.load_review()
        cls.notice = cls.evidence["notice_identity"]
        cls.registry = {"notices": [cls.notice]}

    def test_admits_exact_review_once_and_keeps_equal_harris_scores_distinct(self):
        payload = json.loads((review._ROOT / "second_round_polls.json").read_bytes())
        harris = next(e for e in payload["events"] if e["event_id"].startswith("9655fca4c63f"))
        original = copy.deepcopy(harris)
        first, runoff, count = review.admit_ifop_10423([], [harris], self.registry)
        self.assertEqual((len(first), len(runoff), count), (4, 5, 8))
        self.assertIn(original, runoff)
        self.assertEqual(harris, original)
        expected = {
            record["event_id"]: record for record in self.evidence["admitted"]
        }
        for event in first + runoff:
            if event is harris:
                continue
            record = expected.pop(event["event_id"])
            self.assertEqual(event["official_notice_id"], review.NOTICE_ID)
            self.assertEqual(event["source_url"], review.OFFICIAL_PDF)
            self.assertEqual(event["sample_scope"], "registered_voters")
            self.assertEqual(event["sample_size"], 1884)
            self.assertEqual(event["respondent_bases"], {
                "expressed_certain_voters": record["expressed_certain_voters"]
            })
            self.assertEqual(event["candidates"], record["candidates"])
        self.assertFalse(expected)
        validate_poll_events(first)
        for event in runoff:
            validate_second_round_event(event)
        tied = [e for e in runoff if e["margin"] == 0]
        self.assertEqual({e["pollster"] for e in tied}, {"Ifop", "Harris"})
        self.assertEqual(len({e["event_id"] for e in tied}), 2)
        self.assertEqual(review.admit_ifop_10423(first, runoff, self.registry), (first, runoff, 0))

    def test_does_not_install_evidence_into_historical_replays(self):
        with patch.object(review, "load_review", side_effect=AssertionError("unexpected evidence read")):
            self.assertEqual(review.admit_ifop_10423([], [], {"notices": []}), ([], [], 0))

    def test_rejects_changed_or_missing_pdf_bytes_for_either_document(self):
        for name in ("commission-10423.pdf", "ifop-123014.pdf"):
            for missing in (True, False):
                with self.subTest(document=name, missing=missing), tempfile.TemporaryDirectory() as prefix:
                    root = Path(prefix)
                    for source in ("commission-10423.pdf", "ifop-123014.pdf"):
                        if source != name or not missing:
                            data = (review._PDF_DIR / source).read_bytes()
                            (root / source).write_bytes(data if source != name else data + b"tampered")
                    with patch.object(review, "_PDF_DIR", root):
                        error = FileNotFoundError if missing else ValueError
                        with self.assertRaises(error):
                            review.admit_ifop_10423([], [], self.registry)

    def test_rejects_changed_named_notice_and_changed_transcription(self):
        for key, value in (
            ("content_sha256", "0" * 64),
            ("listed_url", "https://www.commission-des-sondages.fr/medias/fichiers/add/2455"),
            ("resolved_url", "https://www.commission-des-sondages.fr/unrelated.pdf"),
            ("institute", "Harris"),
            ("survey_metadata", {"fieldwork_start": "2026-12-06", "fieldwork_end": "2026-12-09"}),
        ):
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, "notice identity changed"):
                review.admit_ifop_10423([], [], {"notices": [{**self.notice, key: value}]})
        with tempfile.TemporaryDirectory() as prefix:
            path = Path(prefix) / "review.json"
            copy_review = copy.deepcopy(self.evidence)
            copy_review["admitted"][0]["expressed_certain_voters"] += 1
            path.write_text(json.dumps(copy_review), encoding="utf-8")
            with patch.object(review, "_REVIEW", path), self.assertRaisesRegex(ValueError, "review changed"):
                review.admit_ifop_10423([], [], self.registry)

    def test_rejects_altered_scores_names_dates_and_bases(self):
        first, runoff, _ = review.admit_ifop_10423([], [], self.registry)
        for field, value in (
            ("event_id", "f" * 64),
            ("source_url", "https://example.org/poll.pdf"),
            ("fieldwork_start", "2026-12-08"),
            ("sample_size", 1196),
            ("sample_scope", "reported"),
            ("respondent_bases", {"expressed_certain_voters": 1884}),
            ("candidates", [{"name": "Nathalie Arthaud", "score": 100}]),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "altered configurations"):
                review.admit_ifop_10423([{**first[0], field: value}, *first[1:]], runoff, self.registry)

    def test_rejects_partial_wave_duplicate_and_dash_to_zero(self):
        first, runoff, _ = review.admit_ifop_10423([], [], self.registry)
        h1 = self.evidence["documentary_h1"]
        self.assertIn({"name": "Nathalie Arthaud", "published": "-"}, h1["candidates"])
        dash_to_zero = {
            **first[0], "event_id": "d" * 64,
            "candidates": [
                {"name": row["name"], "score": 0 if row["published"] == "-" else row["published"]}
                for row in h1["candidates"]
            ],
        }
        for candidates in (first[:-1], first + [first[0]], [dash_to_zero], first + [dash_to_zero]):
            with self.subTest(count=len(candidates)), self.assertRaisesRegex(ValueError, "altered configurations"):
                review.admit_ifop_10423(candidates, runoff, self.registry)

    def test_generic_direct_and_wave_match_cannot_promote_the_scoped_notice(self):
        registry = copy.deepcopy(self.registry)
        first, runoff, _ = review.admit_ifop_10423([], [], registry)
        summary = reconcile_commission_notices(registry, first, reviewed_events=first + runoff)
        self.assertEqual(summary["unresolved_notice_ids"], [review.NOTICE_ID])
        expected = unresolved_coverage(review.DOCUMENTARY_METHOD)
        self.assertEqual(registry["notices"][0]["coverage"], expected)
        summary = reconcile_commission_notices(registry, first, reviewed_events=first + runoff)
        self.assertEqual(summary["unresolved_notice_ids"], [review.NOTICE_ID])
        self.assertEqual(registry["notices"][0]["coverage"], expected)
        with self.assertRaisesRegex(ValueError, "missing, duplicate or altered"):
            reconcile_commission_notices(registry, first, reviewed_events=first + runoff[:-1])

    def test_documentary_link_requires_the_complete_reviewed_first_round_subset(self):
        first, _, _ = review.admit_ifop_10423([], [], self.registry)
        self.assertEqual(review.documentary_h1_url(first), self.evidence["results_url"] + "#page=8")
        self.assertIsNone(review.documentary_h1_url(first[:-1]))
        self.assertIsNone(review.documentary_h1_url([{**first[0], "source_url": "https://example.org"}, *first[1:]]))
