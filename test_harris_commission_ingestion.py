"""Exercise the strict Harris adapter through authenticated and unsupported waves."""

import copy
import hashlib
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pypdf import PdfReader

from commission_notice_discovery import FetchResult
from harris_commission_ingestion import METHOD, admit_harris_waves, pending_harris_notices
from reviewed_commission_waves import exact_official_document


ROOT = Path(__file__).resolve().parent
NOTICE_ID = "commission:10442"


class HarrisCommissionIngestionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        registry = json.loads((ROOT / "commission_notice_registry.json").read_bytes())
        cls.notice = next(n for n in registry["notices"] if n["notice_id"] == NOTICE_ID)
        path = ROOT / "test_fixtures/fr27_polling/commission-10442.pdf"
        cls.document = FetchResult(path.read_bytes(), cls.notice["resolved_url"], "application/pdf")
        review = json.loads((ROOT / "fr27_reviewed_commission_waves.json").read_bytes())["10442"]
        cls.observations = review["observations"]
        cls.rows = [(item["round"], {
            **item["admission"], "pollster": "Harris pour M6, RTL et L'Express",
            "source_url": "https://commission-des-sondages.fr/notices/add/2470",
        }) for item in cls.observations]
        cls.pages = PdfReader(path).pages

    def test_complete_official_study_matches_reviewed_observations_and_replays(self):
        pending = {NOTICE_ID: self.notice}
        first, runoff, decisions = admit_harris_waves(pending, self.rows, [], [], fetch=lambda *args: self.document)
        self.assertEqual((len(first), len(runoff)), (3, 2))
        self.assertEqual(decisions[NOTICE_ID]["method"], METHOD)
        by_page = {event["official_notice_page"]: event for event in first + runoff}
        for item in self.observations:
            event = by_page[item["page"]]
            self.assertEqual(event["event_id"], item["event_id"])
            self.assertEqual(event["candidates"], item["admission"]["candidates"])
            self.assertEqual(exact_official_document(event)["bases"], item["bases"])
            self.assertEqual(event["publication_date"], "2026-12-21")
        self.assertEqual(admit_harris_waves(pending, [], first, runoff, fetch=lambda *args: self.document),
                         (first, runoff, decisions))
        self.assertEqual(pending_harris_notices({"notices": [self.notice]}, {"notices": []}, [], [], {NOTICE_ID}), {})

    def test_subsequent_wave_and_equivalent_label_do_not_duplicate_existing_evidence(self):
        notice_id = "commission:10502"
        url = "https://www.commission-des-sondages.fr/files/notices/2027/janvier/10502-example.pdf"
        content = b"%PDF-simulated-layout"
        notice = dict(self.notice, notice_id=notice_id, listed_url=url, resolved_url=url,
                      content_sha256=hashlib.sha256(content).hexdigest(),
                      survey_metadata={"fieldwork_start": "2027-01-05", "fieldwork_end": "2027-01-07"})
        rows = [(round_name, dict(row, pollster="Harris Interactive Toluna", source_url=url,
                                  fieldwork_start="2027-01-05", fieldwork_end="2027-01-07", sample_size=2071))
                for round_name, row in self.rows]
        rows[0][1]["pollster"] = "Harris Interactive Toluna pour L'Express / RTL / M6"

        def text_page(number, page):
            def extract_text(**kwargs):
                text = page.extract_text(**kwargs)
                if number == 0:
                    return text.replace("21 décembre 2026", "10 janvier 2027")
                if number == 2:
                    return (text.replace("15 au 17\ndécembre 2026", "5 au 7\njanvier 2027")
                            .replace("2 059", "2 071").replace("2 388", "2 409"))
                if number == 36:
                    return text.replace("1 347 personnes", "1 366 personnes")
                return text
            return SimpleNamespace(extract_text=extract_text)

        pdf = SimpleNamespace(pages=[text_page(index, page) for index, page in enumerate(self.pages)])
        historical = [copy.deepcopy(self.observations[0]["admission"])]
        pending = pending_harris_notices({"notices": [notice]}, {"notices": []}, historical, [], set())
        with patch("harris_commission_ingestion.PdfReader", return_value=pdf):
            first, runoff, decisions = admit_harris_waves(pending, [*rows, rows[0]], historical, [],
                                                         fetch=lambda *args: FetchResult(content, url, "application/pdf"))
        self.assertEqual(decisions[notice_id]["method"], METHOD)
        self.assertEqual((len(first), len(runoff)), (4, 2))
        newest = next(event for event in first if event.get("official_notice_page") == 37)
        self.assertEqual(newest["respondent_bases"], {
            "registered_voters": 2071, "adults": 2409, "expressed_certain_voters": 1366,
        })
        self.assertEqual([event for event in first if event["official_notice_id"] == NOTICE_ID], historical)

    def test_conflicting_or_missing_evidence_is_held(self):
        for kind, reason in (("sample", "harris_conflicting_french_attribution_dates_or_sample"),
                             ("score", "harris_conflicting_french_ballot_scores_or_lineup"),
                             ("missing", "harris_french_corroboration_incomplete")):
            rows = copy.deepcopy(self.rows)
            if kind == "sample":
                rows[0][1]["sample_size"] += 1
            elif kind == "score":
                rows[0][1]["candidates"][0]["score"] = 0
            else:
                rows.pop()
            with self.subTest(kind=kind):
                first, runoff, decisions = admit_harris_waves({NOTICE_ID: self.notice}, rows, [], [],
                                                             fetch=lambda *args: self.document)
                self.assertEqual((first, runoff), ([], []))
                self.assertEqual(decisions[NOTICE_ID]["method"], reason)

    def test_changed_pdf_keeps_previously_published_evidence(self):
        first, runoff, _ = admit_harris_waves({NOTICE_ID: self.notice}, self.rows, [], [],
                                             fetch=lambda *args: self.document)
        changed = dict(self.notice, content_sha256="1" * 64)
        actual_first, actual_runoff, decisions = admit_harris_waves({NOTICE_ID: changed}, self.rows, first, runoff)
        self.assertEqual((actual_first, actual_runoff), (first, runoff))
        self.assertEqual(decisions[NOTICE_ID]["method"], "harris_document_changed")

    def test_malformed_and_non_numeric_documents_are_isolated(self):
        content = b"%PDF-malformed"
        malformed = dict(self.notice, content_sha256=hashlib.sha256(content).hexdigest())
        _, _, decisions = admit_harris_waves({NOTICE_ID: malformed}, self.rows, [], [],
                                            fetch=lambda *args: FetchResult(content, self.notice["resolved_url"], "application/pdf"))
        self.assertEqual(decisions[NOTICE_ID]["method"], "harris_unrecognized_or_unavailable_document")

        class MissingScore:
            def extract_text(self, **kwargs):
                return self_page.extract_text(**kwargs).replace("31                  =", "–                   =")

        self_page = self.pages[36]
        pages = list(self.pages)
        pages[36] = MissingScore()
        with patch("harris_commission_ingestion.PdfReader", return_value=SimpleNamespace(pages=pages)):
            first, runoff, decisions = admit_harris_waves({NOTICE_ID: self.notice}, self.rows, [], [],
                                                         fetch=lambda *args: self.document)
        self.assertEqual((first, runoff), ([], []))
        self.assertEqual(decisions[NOTICE_ID]["method"], "harris_non_numeric_or_ambiguous_score")
