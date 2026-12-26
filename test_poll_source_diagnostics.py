"""Regression replay against the exact December 25 MediaWiki revisions."""

from collections import Counter
import copy
import gzip
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from pypdf import PdfReader

from diagnose_polls import compare_rows, read_source, registry_changes
from commission_notice_discovery import FetchResult, INDEX_URL, discover_registry
from fetch_polls import fetch_official_events, integrate_french_migration_source
from poll_migration import FIRST_ROUND, SECOND_ROUND
from rehearse_fr_poll_migration import _assert_production_source_structure
from reviewed_notice_10393 import reconcile_sample_bases
from reviewed_poll_source_metadata import REVIEWED_SOURCES


FIXTURES = Path(__file__).with_name("test_fixtures") / "fr27_polling"
REVISIONS = (242626625, 242683176, 242685876)
ID = "commission:10393"


class PollSourceDiagnosticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = {
            revision: read_source(FIXTURES / f"fr_mediawiki_{revision}.json.gz", revision)
            for revision in REVISIONS
        }
        cls.rows = {revision: _assert_production_source_structure(parsed)
                    for revision, parsed in cls.sources.items()}
        with gzip.open(FIXTURES / "december_25_published_polls.json.gz", "rt", encoding="utf-8") as source:
            published = json.load(source)
        cls.first = published["first"]
        cls.second = published["second"]["events"]
        cls.registry = published["registry"]
        cls.notice = next(n for n in cls.registry["notices"] if n["notice_id"] == ID)
        cls.harris_runoff = next(
            row for row in cls.rows[REVISIONS[-1]][SECOND_ROUND]
            if row["source_url"] == REVIEWED_SOURCES[ID].document_url
        )

    def test_exact_revision_deltas_are_independent_of_production_stopping_point(self):
        baseline, edit, current = (self.rows[v] for v in REVISIONS)
        changes = compare_rows(baseline, edit, self.registry)
        self.assertEqual(Counter((change["category"], tuple(change["notice_ids"])) for change in changes), {
            ("verified_metadata", (ID,)): 1,
            ("verified_metadata", ("commission:10414",)): 1,
            ("verified_metadata", ("commission:10192",)): 6,
        })
        change = next(change for change in changes if change["notice_ids"] == [ID])
        self.assertEqual(change["changed_fields"], {"pollster": {
            "previous": "Harris pour M6 et RTL",
            "incoming": "Harris pour M6, RTL et L'Express",
        }})
        self.assertEqual(compare_rows(edit, current, self.registry), [])

    def test_all_three_production_revisions_and_consecutive_publications(self):
        first, second = self.first, self.second
        expected = {event["event_id"]: event for event in first + second}
        for revision in REVISIONS:
            with self.subTest(revision=revision):
                first, second, report, _ = integrate_french_migration_source(
                    self.sources[revision], first, second, [],
                    retain_published_history=True, official_registry=self.registry,
                )
                self.assertEqual({event["event_id"]: event for event in first + second}, expected)
                self.assertFalse(any(
                    row["source_url"] == REVIEWED_SOURCES["commission:10192"].document_url
                    and row["round"] == SECOND_ROUND for row in report["admission_holds"]
                ))
        again_first, again_second, _, _ = integrate_french_migration_source(
            self.sources[REVISIONS[-1]], first, second, [],
            retain_published_history=True, official_registry=self.registry,
        )
        self.assertEqual((first, second), (again_first, again_second))

    def small_rows(self, *runoffs):
        return {FIRST_ROUND: [], SECOND_ROUND: list(runoffs)}

    def test_reports_facts_absences_and_ambiguous_evidence(self):
        runoff = self.harris_runoff
        prior = self.small_rows(runoff)
        for field, value in (
            ("sample_size", 1209),
            ("respondent_bases", {"matchup_respondents": 1209}),
            ("candidates", [{"name": "Jean-Luc Mélenchon", "score": 34},
                            {"name": "Marine Le Pen", "score": 66}]),
            ("candidates", [{"name": "Jean-Luc Mélenchon", "score": 35},
                            {"name": "Jordan Bardella", "score": 65}]),
            ("source_url", "https://unreviewed.example/notice.pdf"),
        ):
            with self.subTest(field=field, value=value):
                altered = {**runoff, field: value}
                (change,) = compare_rows(prior, self.small_rows(altered), self.registry)
                expected = "unresolved_metadata" if field == "source_url" else "factual_change"
                self.assertEqual(change["category"], expected)
                self.assertTrue(change["changed_fields"])
                rows = {**self.rows[REVISIONS[-1]], SECOND_ROUND: [
                    altered if row is runoff else row for row in self.rows[REVISIONS[-1]][SECOND_ROUND]
                ]}
                with self.assertRaisesRegex(ValueError, "Notice 10393.*explicit mapping required"):
                    reconcile_sample_bases(rows, REVISIONS[-1], self.first, self.second)
        self.assertEqual(compare_rows(prior, self.small_rows(), self.registry)[0]["category"], "missing")
        (duplicate,) = compare_rows(prior, self.small_rows(runoff, runoff), self.registry)
        self.assertEqual(duplicate["category"], "duplicate")
        self.assertEqual(duplicate["changed_fields"]["scenario_count"], {"previous": 1, "incoming": 2})

    def test_only_fingerprint_verified_official_relocation_preserves_exact_ballots(self):
        new_url = "https://www.commission-des-sondages.fr/files/notices/relocated-harris.pdf"
        rows = self.rows[REVISIONS[-1]]
        moved = {**rows, SECOND_ROUND: [
            {**row, "source_url": new_url} if row is self.harris_runoff else row
            for row in rows[SECOND_ROUND]
        ]}
        notice = {**self.notice, "resolved_url": new_url}
        first, second, _, _ = reconcile_sample_bases(
            moved, REVISIONS[-1], self.first, self.second, official_notice=notice,
        )
        self.assertEqual((first, second), (self.first, self.second))
        old = {"notices": [self.notice]}
        (change,) = registry_changes(old, {"notices": [notice]})
        self.assertEqual(change["category"], "verified_document_relocation")
        notice["content_sha256"] = "f" * 64
        (change,) = registry_changes(old, {"notices": [notice]})
        self.assertEqual(change["category"], "official_evidence_change")
        with self.assertRaisesRegex(ValueError, "official document fingerprint changed"):
            reconcile_sample_bases(moved, REVISIONS[-1], self.first, self.second, official_notice=notice)

    def test_discovery_reuses_configured_pdf_pages_for_ballot_parsing(self):
        notice_id = "commission:10166"
        notice = next(n for n in self.registry["notices"] if n["notice_id"] == notice_id)
        registry = {**self.registry, "notices": [notice]}
        from test_commission_notice_discovery import index_html

        index = index_html((notice["listed_url"], notice["title"]))
        pdf = (FIXTURES / "commission_10166_original.pdf").read_bytes()
        responses = {
            INDEX_URL: FetchResult(index.encode(), INDEX_URL, "text/html"),
            notice["listed_url"]: FetchResult(pdf, notice["resolved_url"], "application/pdf"),
        }

        def fetch(url, method):
            self.assertEqual(method, "GET")
            return responses[url]

        with patch("pypdf.PdfReader", wraps=PdfReader) as reader:
            discovered = discover_registry(registry, fetch=fetch)
            document = discovered.parser_documents[notice_id]
            with patch("fetch_polls.fetch_official_url") as download, patch.object(
                document.pages[6], "extract_text", wraps=document.pages[6].extract_text,
            ) as extract:
                _, counts, _ = fetch_official_events(
                    discovered.registry, parser_documents=discovered.parser_documents,
                )
                download.assert_not_called()
                extract.assert_not_called()
            reader.assert_called_once()
        self.assertEqual(counts, {notice_id: 6})

    def test_retained_base_conflict_remains_blocked(self):
        first = copy.deepcopy(self.first)
        record = next(event for event in first if event.get("respondent_bases", {}).get("expressed_certain_voters") == 1460
                      and event["fieldwork_start"] == "2026-11-18")
        record["respondent_bases"]["expressed_certain_voters"] = 1461
        with self.assertRaisesRegex(ValueError, "retained facts, respondent bases or provenance changed"):
            reconcile_sample_bases(self.rows[REVISIONS[-1]], REVISIONS[-1], first, self.second)


if __name__ == "__main__":
    unittest.main()
