import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from build_poll_explorer import build_poll_explorer
from build_poll_pages import render_harris_documentary_evidence, wave_sources
from commission_notice_coverage import reconcile_commission_notices, unresolved_coverage
from reviewed_notice_10414 import (
    DOCUMENTARY_METHOD, NOTICE_ID, NOTICE_URL, REPORT_URL, load_review,
)
import reviewed_notice_10414 as review


ROOT = Path(__file__).resolve().parent


class Harris10414ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.first = json.loads((ROOT / "polls.json").read_bytes())
        cls.runoff = json.loads((ROOT / "second_round_polls.json").read_bytes())["events"]
        registry = json.loads((ROOT / "commission_notice_registry.json").read_bytes())
        cls.notice = next(n for n in registry["notices"] if n["notice_id"] == NOTICE_ID)
        cls.record = load_review()
        cls.events = [e for e in cls.first + cls.runoff if e["source_url"] == REPORT_URL]

    def reconcile(self, events, notice=None):
        notice = copy.deepcopy(self.notice if notice is None else notice)
        output = reconcile_commission_notices({"notices": [notice]}, [], reviewed_events=events)
        return notice, output

    def test_exact_existing_wave_and_unresolved_documentary_obligation(self):
        before = copy.deepcopy(self.events)
        notice, summary = self.reconcile(self.events)
        self.assertEqual(len(self.events), 8)
        self.assertEqual({e["event_id"] for e in self.events}, self.record["observations"].keys())
        self.assertEqual(self.events, before)
        self.assertEqual(notice["coverage"], unresolved_coverage(DOCUMENTARY_METHOD))
        self.assertEqual(summary["unresolved_notice_ids"], [NOTICE_ID])
        self.assertEqual(self.reconcile(self.events, notice), (notice, summary))
        self.assertEqual(self.record["questionnaire_only_runoffs"]["matchups"], [
            ["Gabriel Attal", "Marine Le Pen"], ["Édouard Philippe", "Marine Le Pen"],
            ["Raphaël Glucksmann", "Marine Le Pen"], ["Bruno Retailleau", "Marine Le Pen"],
        ])

    def test_bases_and_page_associations_use_both_rounds(self):
        rows = self.record["observations"].values()
        self.assertEqual((self.record["adults"], self.record["registered_voters"]), (2435, 2103))
        self.assertEqual([
            (r["commission_page"], r["report_page"], r["expressed_certain_voters"])
            for r in rows if r["round"] == "first_round"
        ], [(41, 13, 1415), (44, 16, 1414), (46, 18, 1409),
            (49, 21, 1402), (51, 23, 1407), (54, 26, 1393)])
        self.assertEqual([
            (r["matchup"][0], r["commission_page"], r["report_page"], r["expressed_certain_voters"])
            for r in rows if r["round"] == "second_round"
        ], [("Jean-Luc Mélenchon", 60, 32, 1175), ("David Lisnard", 63, 35, 1169)])

    def test_missing_partial_and_duplicate_evidence_cannot_yield_associations(self):
        for events in ([], self.events[:-1], self.events + self.events[:1]):
            with self.subTest(count=len(events)), self.assertRaisesRegex(ValueError, "missing, duplicate or altered"):
                self.reconcile(events)
        filtered = copy.deepcopy(self.notice)
        reconcile_commission_notices({"notices": [filtered]}, self.events[:1])
        self.assertEqual(filtered["coverage"], unresolved_coverage("no_exact_published_wave"))

    def test_no_institute_alias_or_unreviewed_retained_change_can_match(self):
        for field, value in (
            ("pollster", "Harris Interactive"), ("source_url", NOTICE_URL),
            ("sample_size", 2435), ("candidates", self.events[0]["candidates"][:-1]),
            ("fieldwork_start", "2026-12-01"), ("event_id", "9" * 64),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "missing, duplicate or altered"):
                self.reconcile([{**self.events[0], field: value}, *self.events[1:]])
        for field, value in (
            ("listed_url", self.notice["listed_url"] + "0"),
            ("classification", "excluded_non_voting"), ("content_sha256", "0" * 64),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "identity changed"):
                self.reconcile(self.events, {**self.notice, field: value})

    def test_missing_or_changed_pdfs_and_transcription_fail_authentication(self):
        for filename in ("commission-10414.pdf", "harris-10414-results.pdf"):
            with self.subTest(filename=filename), tempfile.TemporaryDirectory() as directory:
                docs = Path(directory)
                for path in review._PDF_DIR.glob("*10414*.pdf"):
                    if path.name != filename:
                        (docs / path.name).write_bytes(path.read_bytes())
                with patch.object(review, "_PDF_DIR", docs):
                    with self.assertRaises(FileNotFoundError):
                        self.reconcile(self.events)
                    (docs / filename).write_bytes(b"%PDF-1.7 altered")
                    with self.assertRaisesRegex(ValueError, "reviewed PDF changed"):
                        self.reconcile(self.events)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "review.json"
            path.write_text(json.dumps({**self.record, "adults": 2103}), encoding="utf-8")
            with patch.object(review, "_REVIEW", path), self.assertRaisesRegex(ValueError, "documentary review changed"):
                self.reconcile(self.events)

    def test_harris_projection_separates_populations_and_preserves_source(self):
        explorer = build_poll_explorer(copy.deepcopy(self.first))
        waves = [wave for wave in explorer["waves"] if wave.get("documentary_notice_id") == NOTICE_ID]
        self.assertEqual(len(waves), 1)
        wave = waves[0]
        self.assertEqual(wave["sample_scope"], "registered_voters")
        self.assertEqual(wave["respondent_bases"], {"adults": 2435, "registered_voters": 2103})
        self.assertEqual(wave_sources(wave), [REPORT_URL])
        for scenario in wave["scenarios"]:
            self.assertEqual(scenario["source_url"], REPORT_URL)
            self.assertEqual(scenario["respondent_bases"], {
                "expressed_certain_voters": self.record["observations"][scenario["event_id"]]["expressed_certain_voters"]
            })

    def test_bilingual_documentary_note_cites_the_published_and_questionnaire_pages(self):
        for language, terms in (
            ("fr", ("inscrits certains de voter", "sans scores publiés", "1\u202f175", "1\u202f169")),
            ("en", ("registered voters certain to vote", "no published scores", "1,175", "1,169")),
        ):
            with self.subTest(language=language):
                html = render_harris_documentary_evidence(self.record, language)
                for term in (*terms, "Gabriel Attal", "Édouard Philippe", "Raphaël Glucksmann",
                             "Bruno Retailleau", "#page=24", "#page=60", "#page=63"):
                    self.assertIn(term, html)
                self.assertEqual(html.count("n="), 2)
