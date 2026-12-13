import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import reviewed_notice_10419 as review
from commission_notice_coverage import reconcile_commission_notices, unresolved_coverage
from poll_respondent_bases import EXPRESSED_INTENDING_VOTERS as EXPRESSED, validate_intending_bases


class Odoxa10419ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = review.load_review()
        cls.notice = {
            **cls.record["notice_identity"],
            "coverage": unresolved_coverage("no_exact_published_wave"),
        }

    def admit(self, first=(), runoff=(), notice=None):
        return review.admit_odoxa_10419(list(first), list(runoff), {
            "notices": [self.notice if notice is None else notice]
        })

    def test_exact_rounded_scores_and_documented_populations_in_both_rounds(self):
        first, runoff, count = self.admit()
        self.assertEqual((len(first), len(runoff), count), (3, 4, 7))
        expected = {r["event_id"]: r for r in self.record["configurations"]}
        for event in first + runoff:
            row = expected.pop(event["event_id"])
            self.assertEqual(event["candidates"], row["candidates"])
            self.assertEqual(event["round"], row["round"])
            self.assertEqual((event["fieldwork_start"], event["fieldwork_end"]), ("2026-12-02", "2026-12-03"))
            self.assertEqual(event["source_url"], review.OFFICIAL_PDF)
            self.assertEqual(event["official_notice_id"], review.NOTICE_ID)
            self.assertEqual((event["sample_scope"], event["sample_size"]), ("registered_voters", 1202))
            self.assertEqual(event["respondent_bases"], {
                "adults": 1302, "registered_voters": 1202, EXPRESSED: row[EXPRESSED]
            })
        self.assertFalse(expected)
        self.assertEqual(sorted(e["respondent_bases"][EXPRESSED] for e in first), [881, 889, 929])
        self.assertEqual(sorted(e["respondent_bases"][EXPRESSED] for e in runoff), [770, 774, 841, 868])
        self.assertEqual(self.admit(first, runoff), (first, runoff, 0))

    def test_filtered_coverage_and_missing_retained_production_evidence(self):
        first, runoff, _ = self.admit()
        notice = copy.deepcopy(self.notice)
        reg = {"notices": [notice]}
        self.assertEqual(reconcile_commission_notices(reg, [])["unresolved_notice_ids"], [review.NOTICE_ID])
        self.assertEqual(notice, self.notice)
        summary = reconcile_commission_notices(reg, first, reviewed_events=first + runoff[:-1])
        self.assertEqual(summary["unresolved_notice_ids"], [review.NOTICE_ID])
        self.assertEqual(notice["coverage"], unresolved_coverage("reviewed_10419_incomplete_configurations"))
        altered = {**first[0], "sample_size": 1302}
        with self.assertRaisesRegex(ValueError, "missing, duplicate or altered"):
            reconcile_commission_notices(reg, first, reviewed_events=[altered, *first[1:], *runoff])
        self.assertEqual(reconcile_commission_notices(reg, first, reviewed_events=first + runoff)["unresolved"], 0)
        self.assertEqual(notice["coverage"], {
            "state": "reconciled", "method": review.RECONCILED_METHOD,
            "matched_event_ids": sorted(e["event_id"] for e in first + runoff),
        })
        self.assertEqual(self.admit(first, runoff, notice), (first, runoff, 0))
        with self.assertRaisesRegex(ValueError, "missing its reviewed events"):
            self.admit(notice=notice)
        self.assertEqual(reconcile_commission_notices(reg, [])["unresolved_notice_ids"], [review.NOTICE_ID])

    def test_incomplete_and_duplicate_waves_fail_closed(self):
        first, runoff, _ = self.admit()
        for a, b in ((first, runoff[:-1]), (first + first[:1], runoff), (first[:-1], runoff)):
            with self.subTest(first=len(a), runoff=len(b)), self.assertRaisesRegex(ValueError, "duplicate or altered"):
                self.admit(a, b)

    def test_discovery_samples_and_altered_ballots_cannot_enter_the_reviewed_wave(self):
        first, runoff, _ = self.admit()
        for field, value in (
            ("sample_size", 1032), ("sample_size", 1302), ("sample_size", 2103),
            ("fieldwork_start", "2026-10-12"),
            ("candidates", first[0]["candidates"][:-1]),
            ("source_url", review.RESULTS_PDF),
            ("respondent_bases", {"adults": 1302, "registered_voters": 1202, EXPRESSED: 930}),
            ("respondent_bases", {"adults": 1302, "registered_voters": 1202, "expressed_certain_voters": 929}),
        ):
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, "altered configurations"):
                self.admit([{**first[0], field: value}, *first[1:]], runoff)

    def test_odoxa_population_shape_validates_bounds_and_rejects_certain_voter_label(self):
        valid = {"adults": 1302, "registered_voters": 1202, EXPRESSED: 929}
        validate_intending_bases(valid, 1202)
        validate_intending_bases({"adults": 1302, "registered_voters": 1202}, 1202, require_ballot=False)
        for bases in (
            {**valid, EXPRESSED: 1203}, {**valid, EXPRESSED: True}, {**valid, "adults": 1201},
            {**valid, "registered_voters": 1302}, {"adults": 1302, "registered_voters": 1202, "expressed_certain_voters": 929},
        ):
            with self.subTest(bases=bases), self.assertRaises(ValueError):
                validate_intending_bases(bases, 1202)

    def test_either_changed_or_missing_pdf_fails_authentication(self):
        names = ("commission-10419.pdf", "odoxa-10419-results.pdf")
        for changed in names:
            for missing in (False, True):
                with self.subTest(changed=changed, missing=missing), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    for name in names:
                        if missing and name == changed:
                            continue
                        data = (review._PDF_DIR / name).read_bytes()
                        (root / name).write_bytes(data + (b"tampered" if name == changed else b""))
                    with patch.object(review, "_PDF_DIR", root), self.assertRaises(FileNotFoundError if missing else ValueError):
                        self.admit()

    def test_review_and_listing_cannot_be_substituted(self):
        for field, value in (
            ("content_sha256", "a" * 64),
            ("listed_url", "https://www.commission-des-sondages.fr/medias/fichiers/add/2443"),
            ("survey_metadata", {"fieldwork_start": "2026-10-12", "fieldwork_end": "2026-10-13"}),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "identity changed"):
                self.admit(notice={**self.notice, field: value})
        with tempfile.TemporaryDirectory() as tmp:
            changed = copy.deepcopy(self.record)
            changed["configurations"][0][EXPRESSED] = 1032
            file = Path(tmp) / "review.json"
            file.write_text(json.dumps(changed), encoding="utf-8")
            with patch.object(review, "_REVIEW", file), self.assertRaisesRegex(ValueError, "review changed"):
                self.admit()

    def test_pre_notice_replays_require_no_new_evidence(self):
        with patch.object(review, "load_review", side_effect=AssertionError("new evidence in historical replay")):
            self.assertEqual(review.admit_odoxa_10419([], [], {"notices": []}), ([], [], 0))
