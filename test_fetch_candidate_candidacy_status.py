"""Tests for the pinned French Wikipedia candidacy-status collector."""

from __future__ import annotations

import copy
import gzip
import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote
from unittest import mock

import candidate_candidacy_status
import fetch_candidate_candidacy_status as collector
from candidate_candidacy_status import validate_candidate_candidacy_status
from candidate_identity import candidate_id


TEST_ROOT = Path(__file__).resolve().parent
REVISION_ID = 7654321
REVISION_TIMESTAMP = "2026-08-06T20:48:08Z"


def candidate_table(*names: str, linked: bool = True) -> str:
    rows = []
    for name in names:
        if linked:
            label = f'<a href="/wiki/{candidate_id(name)}">{name}</a>'
        else:
            label = f"<strong>{name}</strong>"
        rows.append(
            "<tr><th>"
            f'<span style="display:none">sort key</span>{label}'
            "<br>(42 ans)<br>Parti test</th><td>Structured data</td></tr>"
        )
    return (
        '<table class="wikitable"><tbody>'
        "<tr><th>Candidat (nom et âge)</th><th>Commentaires</th></tr>"
        + "".join(rows)
        + "</tbody></table>"
    )


def fixture_html(
    *,
    declared_names: tuple[str, ...] = ("Élodie Déclarée",),
    primary_names: tuple[str, ...] = ("François Primaire",),
    prospective_names: tuple[str, ...] = ("Zoë Sans Article",),
    withdrawn_names: tuple[str, ...] = ("Clément Retiré",),
    declined_names: tuple[str, ...] = ("Agnès Déclinée",),
) -> str:
    withdrawn = "".join(
        f'<li><a href="/wiki/{candidate_id(name)}">{name}</a>, ancien mandat.</li>'
        for name in withdrawn_names
    )
    declined = "".join(
        f'<li><a href="/wiki/{candidate_id(name)}">{name}</a> (TEST), fonction.</li>'
        for name in declined_names
    )
    return f"""
    <div class="mw-parser-output">
      <h2>Candidats déclarés</h2>
      {candidate_table(*declared_names)}
      <h3>Candidats déclarés dans le cadre d'une primaire</h3>
      <h4>Primaire de test</h4>
      {candidate_table(*primary_names)}
      <h2>Candidats pressentis</h2>
      {candidate_table(*prospective_names, linked=False)}
      <h2>Candidatures retirées</h2>
      <ul>{withdrawn}</ul>
      <h2>Candidats pressentis ayant décliné</h2>
      <h3>Famille politique</h3>
      <ul>{declined}</ul>
      <h2>Sondages</h2>
      <table><tr><th>Candidat</th></tr><tr><td>Not a candidate row</td></tr></table>
    </div>
    """


def supplemental_fixture_html(
    *,
    official_names: tuple[str, ...] = ("François Primaire",),
    unsuccessful_names: tuple[str, ...] = (),
) -> str:
    unsuccessful = "".join(
        (
            "<li>"
            f'<a href="/wiki/{name.replace(" ", "_")}">{name}</a>'
            "</li>"
        )
        for name in unsuccessful_names
    )
    return f"""
    <div class="mw-parser-output">
      <h2>Candidats officiels</h2>
      {candidate_table(*official_names)}
      <h2>Candidatures n'ayant pas abouti</h2>
      <ul>{unsuccessful}</ul>
    </div>
    """


def query_response(
    *,
    revision_id: int = REVISION_ID,
    timestamp: str = REVISION_TIMESTAMP,
) -> dict:
    return {
        "query": {
            "pages": [
                {
                    "pageid": 123,
                    "title": collector.PAGE_TITLE,
                    "revisions": [
                        {"revid": revision_id, "timestamp": timestamp}
                    ],
                }
            ]
        }
    }


def parse_response(
    html: str | None = None,
    *,
    revision_id: int = REVISION_ID,
) -> dict:
    return {
        "parse": {
            "title": collector.PAGE_TITLE,
            "pageid": 123,
            "revid": revision_id,
            "text": fixture_html() if html is None else html,
        }
    }


_DEFAULT_RESPONSE = object()


class FakeFetch:
    supplemental_revision_id = 8765432
    supplemental_revision_timestamp = "2026-09-16T12:00:00Z"

    def __init__(
        self,
        query=_DEFAULT_RESPONSE,
        parsed=_DEFAULT_RESPONSE,
        article_responses=None,
    ):
        self.query = query_response() if query is _DEFAULT_RESPONSE else query
        self.parsed = parse_response() if parsed is _DEFAULT_RESPONSE else parsed
        self.article_responses = article_responses or {}
        self.calls: list[dict[str, str]] = []

    def __call__(self, params):
        copied = dict(params)
        self.calls.append(copied)

        if copied.get("action") == "query" and copied.get("prop") == "revisions":
            title = copied["titles"]
            if title == collector.PAGE_TITLE:
                return copy.deepcopy(self.query)
            if title == collector.SOCIALIST_PRIMARY_PAGE_TITLE:
                return {
                    "query": {
                        "pages": [
                            {
                                "pageid": 321,
                                "title": collector.SOCIALIST_PRIMARY_PAGE_TITLE,
                                "revisions": [
                                    {
                                        "revid": self.supplemental_revision_id,
                                        "timestamp": self.supplemental_revision_timestamp,
                                    }
                                ],
                            }
                        ]
                    }
                }
            raise AssertionError(f"unexpected revision title: {title!r}")

        if copied.get("action") == "parse":
            if copied["oldid"] == str(self.supplemental_revision_id):
                return {
                    "parse": {
                        "title": collector.SOCIALIST_PRIMARY_PAGE_TITLE,
                        "pageid": 321,
                        "revid": self.supplemental_revision_id,
                        "text": supplemental_fixture_html(),
                    }
                }
            return copy.deepcopy(self.parsed)
        if copied.get("action") == "query" and copied.get("prop") == "info":
            title = copied["titles"]
            response = self.article_responses.get(title)
            if response is None:
                requested_titles = title.split("|")
                response = {
                    "query": {
                        "pages": [
                            {
                                "pageid": 1000 + index,
                                "ns": 0,
                                "title": requested_title,
                            }
                            for index, requested_title in enumerate(
                                requested_titles
                            )
                        ]
                    }
                }
            return copy.deepcopy(response)
        raise AssertionError(f"unexpected MediaWiki action: {copied!r}")


class DualSourceFakeFetch:
    supplemental_revision_id = 8765432
    supplemental_revision_timestamp = "2026-09-16T12:00:00Z"

    def __init__(
        self,
        *,
        main_html: str | None = None,
        supplemental_html: str | None = None,
    ):
        self.main_html = fixture_html() if main_html is None else main_html
        self.supplemental_html = (
            supplemental_fixture_html()
            if supplemental_html is None
            else supplemental_html
        )
        self.calls: list[dict[str, str]] = []

    def __call__(self, params):
        copied = dict(params)
        self.calls.append(copied)

        if copied.get("action") == "query" and copied.get("prop") == "revisions":
            title = copied["titles"]
            if title == collector.PAGE_TITLE:
                return query_response()
            if title == collector.SOCIALIST_PRIMARY_PAGE_TITLE:
                return {
                    "query": {
                        "pages": [
                            {
                                "pageid": 321,
                                "title": collector.SOCIALIST_PRIMARY_PAGE_TITLE,
                                "revisions": [
                                    {
                                        "revid": self.supplemental_revision_id,
                                        "timestamp": self.supplemental_revision_timestamp,
                                    }
                                ],
                            }
                        ]
                    }
                }
            raise AssertionError(f"unexpected revision title: {title!r}")

        if copied.get("action") == "parse":
            oldid = copied["oldid"]
            if oldid == str(REVISION_ID):
                return parse_response(self.main_html)
            if oldid == str(self.supplemental_revision_id):
                return {
                    "parse": {
                        "title": collector.SOCIALIST_PRIMARY_PAGE_TITLE,
                        "pageid": 321,
                        "revid": self.supplemental_revision_id,
                        "text": self.supplemental_html,
                    }
                }
            raise AssertionError(f"unexpected parse oldid: {oldid!r}")

        if copied.get("action") == "query" and copied.get("prop") == "info":
            requested_titles = copied["titles"].split("|")
            return {
                "query": {
                    "pages": [
                        {
                            "pageid": 2000 + index,
                            "ns": 0,
                            "title": requested_title,
                        }
                        for index, requested_title in enumerate(requested_titles)
                    ]
                }
            }

        raise AssertionError(f"unexpected MediaWiki action: {copied!r}")


class CandidateExtractionTests(unittest.TestCase):
    def setUp(self):
        self.revision = collector.RevisionSnapshot(
            REVISION_ID,
            REVISION_TIMESTAMP,
        )
        self.payload, self.extracted = collector.build_payload(
            self.revision,
            fixture_html(),
        )
        self.by_name = {
            candidate["candidate_name"]: candidate
            for candidate in self.payload["candidates"]
        }

    def test_declared_candidate_extraction(self):
        candidate = self.by_name["Élodie Déclarée"]
        self.assertEqual(candidate["status"], "declared")
        self.assertEqual(candidate["display_tier"], "main")

    def test_leading_break_before_candidate_name_is_accepted(self):
        standard = candidate_table("Élodie Déclarée")
        leading_break = standard.replace(
            '<th><span style="display:none">sort key</span>',
            "<th><br>",
            1,
        )
        html = fixture_html().replace(standard, leading_break)

        payload, _ = collector.build_payload(self.revision, html)
        by_name = {
            candidate["candidate_name"]: candidate
            for candidate in payload["candidates"]
        }

        self.assertIn("Élodie Déclarée", by_name)
        self.assertEqual(by_name["Élodie Déclarée"]["status"], "declared")

    def test_multiple_leading_breaks_before_candidate_name_fail_closed(self):
        standard = candidate_table("Élodie Déclarée")
        multiple_leading_breaks = standard.replace(
            '<th><span style="display:none">sort key</span>',
            "<th><br><br>",
            1,
        )
        html = fixture_html().replace(
            standard,
            multiple_leading_breaks,
        )

        with self.assertRaisesRegex(
            collector.CandidateCandidacyFetchError,
            "malformed name",
        ):
            collector.build_payload(self.revision, html)

    def test_primary_contender_extraction(self):
        candidate = self.by_name["François Primaire"]
        self.assertEqual(candidate["status"], "primary_contender")
        self.assertEqual(candidate["display_tier"], "main")

    def test_prospective_candidate_extraction(self):
        candidate = self.by_name["Zoë Sans Article"]
        self.assertEqual(candidate["status"], "active_potential")
        self.assertEqual(candidate["display_tier"], "secondary")

    def test_withdrawn_candidate_extraction(self):
        candidate = self.by_name["Clément Retiré"]
        self.assertEqual(candidate["status"], "withdrawn")
        self.assertEqual(candidate["display_tier"], "hidden")

    def test_declined_candidate_extraction_under_family_subsection(self):
        candidate = self.by_name["Agnès Déclinée"]
        self.assertEqual(candidate["status"], "ruled_out")
        self.assertEqual(candidate["display_tier"], "hidden")

    def test_nested_primary_table_is_not_double_counted_as_declared(self):
        primary = [
            item
            for item in self.payload["candidates"]
            if item["candidate_name"] == "François Primaire"
        ]
        self.assertEqual(len(primary), 1)
        self.assertEqual(primary[0]["status"], "primary_contender")

    def test_candidate_without_personal_article_survives(self):
        extracted = {
            item.candidate_name: item for item in self.extracted
        }
        self.assertFalse(extracted["Zoë Sans Article"].has_personal_article)
        self.assertIn("Zoë Sans Article", self.by_name)
        self.assertIsNone(
            self.by_name["Zoë Sans Article"]["wikipedia_article"]
        )

    def test_candidate_ids_reuse_shared_identity_logic(self):
        for name, candidate in self.by_name.items():
            with self.subTest(name=name):
                self.assertEqual(candidate["candidate_id"], candidate_id(name))

    def test_accents_normalize_to_ascii_ids(self):
        self.assertEqual(
            self.by_name["Élodie Déclarée"]["candidate_id"],
            "elodie-declaree",
        )
        self.assertEqual(
            self.by_name["Agnès Déclinée"]["candidate_id"],
            "agnes-declinee",
        )

    def test_duplicate_id_collision_fails_closed(self):
        html = fixture_html(
            primary_names=("Łukasz Test",),
            prospective_names=("ukasz Test",),
        )
        with self.assertRaisesRegex(
            collector.CandidateCandidacyFetchError,
            "candidate id collision",
        ):
            collector.build_payload(self.revision, html)

    def test_same_person_in_conflicting_sections_fails_closed(self):
        html = fixture_html(primary_names=("Élodie Déclarée",))
        with self.assertRaisesRegex(
            collector.CandidateCandidacyFetchError,
            "conflicting semantic categories",
        ):
            collector.build_payload(self.revision, html)

    def test_malformed_candidate_name_fails_closed(self):
        malformed = candidate_table("Valid Candidate").replace(
            '<a href="/wiki/valid-candidate">Valid Candidate</a>',
            "",
        )
        html = fixture_html().replace(
            candidate_table("Élodie Déclarée"),
            malformed,
        )
        with self.assertRaisesRegex(
            collector.CandidateCandidacyFetchError,
            "malformed name",
        ):
            collector.build_payload(self.revision, html)

    def test_missing_required_section_fails_closed(self):
        html = fixture_html().replace(
            "<h2>Candidatures retirées</h2>",
            "<h2>Section supprimée</h2>",
        )
        with self.assertRaisesRegex(
            collector.CandidateCandidacyFetchError,
            "required semantic sections are missing",
        ):
            collector.build_payload(self.revision, html)

    def test_empty_candidate_set_fails_closed(self):
        html = fixture_html(
            declared_names=(),
            primary_names=(),
            prospective_names=(),
            withdrawn_names=(),
            declined_names=(),
        )
        with self.assertRaisesRegex(
            collector.CandidateCandidacyFetchError,
            "no candidates",
        ):
            collector.build_payload(self.revision, html)

    def test_no_active_candidates_fails_closed(self):
        html = fixture_html(
            declared_names=(),
            primary_names=(),
            prospective_names=(),
        )
        with self.assertRaisesRegex(
            collector.CandidateCandidacyFetchError,
            "no active candidates",
        ):
            collector.build_payload(self.revision, html)

    def test_dynamic_candidate_total_validates(self):
        self.assertEqual(len(self.payload["candidates"]), 5)
        validate_candidate_candidacy_status(self.payload)

    def test_arbitrary_main_secondary_hidden_counts_validate(self):
        html = fixture_html(
            declared_names=("Alpha Main", "Beta Main"),
            primary_names=(),
            prospective_names=("Gamma Secondary", "Delta Secondary"),
            withdrawn_names=("Epsilon Hidden", "Eta Hidden"),
            declined_names=("Theta Hidden",),
        )
        payload, _ = collector.build_payload(self.revision, html)
        counts = {
            tier: sum(
                item["display_tier"] == tier
                for item in payload["candidates"]
            )
            for tier in ("main", "secondary", "hidden")
        }
        self.assertEqual(counts, {"main": 2, "secondary": 2, "hidden": 3})

    def test_old_fixed_snapshot_assumptions_are_absent(self):
        source = Path(candidate_candidacy_status.__file__).read_text(
            encoding="utf-8"
        )
        for obsolete in (
            "_EXPECTED_TOTAL",
            "_EXPECTED_TIER_COUNTS",
            "_EXPECTED_HIDDEN_IDS",
            "exactly 20 entries",
            "complete 20-person coverage",
            "current hidden candidate IDs",
        ):
            with self.subTest(obsolete=obsolete):
                self.assertNotIn(obsolete, source)

    def test_exact_revision_permanent_url_is_emitted(self):
        urls = {item["source_url"] for item in self.payload["candidates"]}
        self.assertEqual(urls, {self.revision.permanent_url})
        self.assertIn(f"oldid={REVISION_ID}", self.revision.permanent_url)
        self.assertEqual(self.payload["status_as_of"], "2026-08-06")
        self.assertTrue(
            all(item["source_date"] == "2026-08-06" for item in self.payload["candidates"])
        )


class MediaWikiApiTests(unittest.TestCase):
    def test_canonical_source_is_dedicated_candidatures_page(self):
        self.assertEqual(
            collector.PAGE_TITLE,
            "Candidatures à l'élection présidentielle française de 2027",
        )

        fake = FakeFetch()
        collector.fetch_candidate_candidacy_status(fake)

        self.assertEqual(
            fake.calls[0]["titles"],
            "Candidatures à l'élection présidentielle française de 2027",
        )

    def test_revision_metadata_then_exact_oldid_parse(self):
        fake = FakeFetch()
        result = collector.fetch_candidate_candidacy_status(fake)
        self.assertEqual(result.revision.revision_id, REVISION_ID)
        self.assertEqual(result.revision.revision_timestamp, REVISION_TIMESTAMP)
        self.assertEqual(
            [
                (
                    call["action"],
                    call.get("titles"),
                    call.get("oldid"),
                )
                for call in fake.calls[:4]
            ],
            [
                ("query", collector.PAGE_TITLE, None),
                ("parse", None, str(REVISION_ID)),
                (
                    "query",
                    collector.SOCIALIST_PRIMARY_PAGE_TITLE,
                    None,
                ),
                (
                    "parse",
                    None,
                    str(fake.supplemental_revision_id),
                ),
            ],
        )
        self.assertTrue(
            all(call.get("prop") == "info" for call in fake.calls[4:])
        )
        self.assertEqual(
            sum(call.get("prop") == "info" for call in fake.calls),
            1,
        )
        self.assertEqual(fake.calls[1]["oldid"], str(REVISION_ID))
        self.assertNotIn("page", fake.calls[1])

    def test_post_revision_failure_reports_exact_revision(self):
        malformed_html = "<h2>Unexpected structure</h2>"
        fake = FakeFetch(parsed=parse_response(malformed_html))

        with self.assertRaises(
            collector.CandidateCandidacyFetchError
        ) as context:
            collector.fetch_candidate_candidacy_status(fake)

        message = str(context.exception)
        self.assertIn(
            f"Wikipedia revision {REVISION_ID}",
            message,
        )
        self.assertIn(REVISION_TIMESTAMP, message)
        self.assertIn(
            "required semantic sections are missing",
            message,
        )


    def test_supplemental_status_change_uses_supplied_revision_provenance(self):
        name = "Alexis Supplémentaire"

        previous, _ = collector.build_payload(
            collector.RevisionSnapshot(
                REVISION_ID,
                REVISION_TIMESTAMP,
            ),
            fixture_html(
                primary_names=("François Primaire", name),
            ),
        )

        current_revision = collector.RevisionSnapshot(
            REVISION_ID + 1,
            "2026-08-07T04:05:00Z",
        )
        supplemental_revision = collector.RevisionSnapshot(
            8765432,
            "2026-09-16T12:00:00Z",
            page_title=collector.SOCIALIST_PRIMARY_PAGE_TITLE,
        )
        supplemental_candidate = collector.ExtractedCandidate(
            candidate_name=name,
            section_title="Candidatures n'ayant pas abouti",
            requested_article_title=name,
            source_page_title=collector.SOCIALIST_PRIMARY_PAGE_TITLE,
        )

        payload, _ = collector.build_payload(
            current_revision,
            fixture_html(),
            previous_registry=previous,
            supplemental_candidates=(supplemental_candidate,),
            supplemental_revision=supplemental_revision,
        )

        candidate = next(
            row
            for row in payload["candidates"]
            if row["candidate_name"] == name
        )

        self.assertEqual(candidate["upstream_presence"], "present")
        self.assertEqual(candidate["status"], "ruled_out")
        self.assertEqual(candidate["display_tier"], "hidden")
        self.assertEqual(
            candidate["status_as_of"],
            supplemental_revision.revision_date,
        )
        self.assertEqual(
            candidate["source_date"],
            supplemental_revision.revision_date,
        )
        self.assertEqual(
            candidate["source_title"],
            collector.SOCIALIST_PRIMARY_PAGE_TITLE,
        )
        self.assertEqual(
            candidate["source_url"],
            supplemental_revision.permanent_url,
        )
        self.assertEqual(
            candidate["source_publisher"],
            collector.SOURCE_PUBLISHER,
        )


    def test_dual_source_fetch_applies_supplemental_status_with_its_provenance(self):
        name = "Alexis Supplémentaire"

        previous, _ = collector.build_payload(
            collector.RevisionSnapshot(
                REVISION_ID,
                REVISION_TIMESTAMP,
            ),
            fixture_html(
                primary_names=("François Primaire", name),
            ),
        )

        fake = DualSourceFakeFetch(
            main_html=fixture_html(),
            supplemental_html=supplemental_fixture_html(
                unsuccessful_names=(name,),
            ),
        )

        result = collector.fetch_candidate_candidacy_status(
            fake,
            previous_registry=previous,
        )

        candidate = next(
            row
            for row in result.payload["candidates"]
            if row["candidate_name"] == name
        )

        self.assertEqual(candidate["upstream_presence"], "present")
        self.assertEqual(candidate["status"], "ruled_out")
        self.assertEqual(candidate["display_tier"], "hidden")
        self.assertEqual(
            candidate["status_as_of"],
            "2026-09-16",
        )
        self.assertEqual(
            candidate["source_date"],
            "2026-09-16",
        )
        self.assertEqual(
            candidate["source_title"],
            collector.SOCIALIST_PRIMARY_PAGE_TITLE,
        )
        self.assertIn(
            f"oldid={fake.supplemental_revision_id}",
            candidate["source_url"],
        )

        self.assertEqual(
            [
                (
                    call["action"],
                    call.get("titles"),
                    call.get("oldid"),
                )
                for call in fake.calls[:4]
            ],
            [
                ("query", collector.PAGE_TITLE, None),
                ("parse", None, str(REVISION_ID)),
                (
                    "query",
                    collector.SOCIALIST_PRIMARY_PAGE_TITLE,
                    None,
                ),
                (
                    "parse",
                    None,
                    str(fake.supplemental_revision_id),
                ),
            ],
        )

    def test_dual_source_fetch_fails_closed_on_malformed_supplemental_page(self):
        fake = DualSourceFakeFetch(
            supplemental_html=(
                '<div class="mw-parser-output">'
                "<h2>Candidats officiels</h2>"
                + candidate_table("François Primaire")
                + "</div>"
            ),
        )

        with self.assertRaisesRegex(
            collector.CandidateCandidacyFetchError,
            "required semantic sections are missing",
        ):
            collector.fetch_candidate_candidacy_status(fake)

    def test_revision_only_refresh_reports_no_semantic_change(self):
        previous = collector.fetch_candidate_candidacy_status(
            FakeFetch()
        ).payload
        next_revision = REVISION_ID + 1
        fake = FakeFetch(
            query=query_response(
                revision_id=next_revision,
                timestamp="2026-08-07T04:05:00Z",
            ),
            parsed=parse_response(revision_id=next_revision),
        )
        result = collector.fetch_candidate_candidacy_status(
            fake,
            previous_registry=previous,
        )
        self.assertFalse(result.semantic_changed)

    def test_curated_first_party_evidence_overrides_wikipedia_status(self):
        name = "Élodie Déclarée"
        curated = collector.CuratedCandidacySource(
            source_id="elodie-official",
            candidate_id=collector.candidate_id(name),
            candidate_name=name,
            source_type="candidate_first_party",
            publisher="Official campaign",
            url="https://unit-fixture.fr/elodie-2027",
            source_date="2026-08-07",
            source_title="Official candidacy update",
            status="withdrawn",
            status_as_of="2026-08-07",
            status_note="Officially announced withdrawal.",
        )

        result = collector.fetch_candidate_candidacy_status(
            FakeFetch(),
            curated_sources=(curated,),
        )
        candidate = next(
            row for row in result.payload["candidates"]
            if row["candidate_name"] == name
        )

        self.assertEqual(candidate["status"], "withdrawn")
        self.assertEqual(candidate["display_tier"], "hidden")
        self.assertEqual(candidate["source_publisher"], "Official campaign")
        self.assertEqual(candidate["source_url"], "https://unit-fixture.fr/elodie-2027")
        self.assertEqual(result.payload["status_as_of"], "2026-08-07")

    def test_stale_curated_evidence_cannot_rollback_last_good_status(self):
        name = "Élodie Déclarée"
        identifier = collector.candidate_id(name)
        newer = collector.CuratedCandidacySource(
            source_id="elodie-newer",
            candidate_id=identifier,
            candidate_name=name,
            source_type="candidate_first_party",
            publisher="Official campaign",
            url="https://unit-fixture.fr/elodie-newer",
            source_date="2026-08-08",
            source_title="Newer official candidacy update",
            status="withdrawn",
            status_as_of="2026-08-08",
            status_note="Officially announced withdrawal.",
        )
        previous = collector.fetch_candidate_candidacy_status(
            FakeFetch(),
            curated_sources=(newer,),
        ).payload

        stale = collector.CuratedCandidacySource(
            source_id="elodie-stale",
            candidate_id=identifier,
            candidate_name=name,
            source_type="candidate_first_party",
            publisher="Older official page",
            url="https://unit-fixture.fr/elodie-stale",
            source_date="2026-08-07",
            source_title="Older candidacy page",
            status="declared",
            status_as_of="2026-08-07",
            status_note="Previously described as a candidate.",
        )
        result = collector.fetch_candidate_candidacy_status(
            FakeFetch(),
            previous_registry=previous,
            curated_sources=(stale,),
        )
        candidate = next(
            row for row in result.payload["candidates"]
            if row["candidate_name"] == name
        )

        self.assertEqual(candidate["status"], "withdrawn")
        self.assertEqual(candidate["display_tier"], "hidden")
        self.assertEqual(candidate["source_publisher"], "Official campaign")
        self.assertEqual(candidate["source_url"], "https://unit-fixture.fr/elodie-newer")
        self.assertEqual(candidate["status_as_of"], "2026-08-08")


    def test_malformed_api_payload_fails_closed(self):
        for malformed in (None, {}, {"query": {}}, {"query": {"pages": []}}):
            with self.subTest(malformed=malformed):
                with self.assertRaises(collector.CandidateCandidacyFetchError):
                    collector.fetch_current_revision(lambda _params: malformed)

    def test_malformed_parse_payload_fails_closed(self):
        for malformed in (None, {}, {"parse": {}}, {"parse": {"text": "x"}}):
            with self.subTest(malformed=malformed):
                fake = FakeFetch(parsed=malformed)
                with self.assertRaises(collector.CandidateCandidacyFetchError):
                    collector.fetch_candidate_candidacy_status(fake)

    def test_missing_revision_id_fails_closed(self):
        response = query_response()
        del response["query"]["pages"][0]["revisions"][0]["revid"]
        with self.assertRaisesRegex(
            collector.CandidateCandidacyFetchError,
            "revision response|revision ID",
        ):
            collector.fetch_current_revision(lambda _params: response)

    def test_missing_revision_timestamp_fails_closed(self):
        response = query_response()
        del response["query"]["pages"][0]["revisions"][0]["timestamp"]
        with self.assertRaisesRegex(
            collector.CandidateCandidacyFetchError,
            "revision response|revision timestamp",
        ):
            collector.fetch_current_revision(lambda _params: response)

    def test_invalid_revision_timestamp_fails_closed(self):
        response = query_response(timestamp="2026-02-30T20:48:08Z")
        with self.assertRaisesRegex(
            collector.CandidateCandidacyFetchError,
            "timestamp is invalid",
        ):
            collector.fetch_current_revision(lambda _params: response)

    def test_parse_revision_mismatch_fails_closed(self):
        fake = FakeFetch(parsed=parse_response(revision_id=REVISION_ID + 1))
        with self.assertRaisesRegex(
            collector.CandidateCandidacyFetchError,
            "does not match requested oldid",
        ):
            collector.fetch_candidate_candidacy_status(fake)


class CommandLineTests(unittest.TestCase):
    def test_previous_defaults_to_tracked_registry_path(self):
        args = collector._parser().parse_args(["--output", "result.json"])
        self.assertFalse(args.no_previous)
        self.assertEqual(args.previous, collector.DEFAULT_PREVIOUS_PATH)

    def test_explicit_no_previous_mode(self):
        args = collector._parser().parse_args(
            ["--output", "result.json", "--no-previous"]
        )
        self.assertTrue(args.no_previous)


GILLES_SOURCE_ROWS = """
<tr><th rowspan="2"><a href="/w/index.php?title=Gilles_Platret&amp;action=edit&amp;redlink=1"
 class="new" title="Gilles Platret (page inexistante)">Gilles Platret</a>
<p>(53 ans)<a href="/wiki/Les_R%C3%A9publicains" title="Les Républicains">Les Républicains</a></p>
</th><td rowspan="2"></td><td rowspan="2"></td><td rowspan="2"></td>
<td rowspan="2"></td><td>Previous functions</td></tr>
<tr><td>Il annonce se présente le 8 octobre 2026<sup class="reference">[71][72]</sup></td></tr>
"""


def parsed_table(markup):
    parser = collector._TreeParser()
    parser.feed(markup)
    return collector._descendants(parser.root, "table")[0]


class LogicalCandidateTableTests(unittest.TestCase):
    def extract(self, markup):
        return collector._extract_candidate_table(
            parsed_table(markup), "Candidats déclarés", collector.PAGE_TITLE,
        )

    def test_simple_and_br_and_unlinked_presentations(self):
        for presentation in (
            "Gilles Platret", "<strong>Gilles Platret</strong>",
            '<a href="/wiki/Gilles_Platret">Gilles Platret</a>',
            '<a href="/wiki/Gilles_Platret">Gilles Platret</a><br>(53 ans)<br>Party',
        ):
            with self.subTest(presentation=presentation):
                rows = self.extract('<table><tr><th>Candidat</th></tr><tr><th>' + presentation + '</th></tr></table>')
                self.assertEqual([row.candidate_name for row in rows], ["Gilles Platret"])

    def test_subordinate_metadata_never_extends_identity_or_selects_article(self):
        for tag in ("p", "ul", "ol", "div", "dl"):
            with self.subTest(tag=tag):
                markup = (
                    '<table><tr><th>Candidat</th></tr><tr><th>'
                    '<a class="new" href="/w/index.php?title=Gilles_Platret&amp;redlink=1">Gilles Platret</a>'
                    f'<{tag}>(53 ans)<a href="/wiki/Les_R%C3%A9publicains">Les Républicains</a></{tag}>'
                    '</th></tr></table>'
                )
                rows = self.extract(markup)
                self.assertEqual(rows[0].candidate_name, "Gilles Platret")
                self.assertEqual(candidate_id(rows[0].candidate_name), "gilles-platret")
                self.assertIsNone(rows[0].requested_article_title)
                self.assertIsNone(rows[0].wikipedia_article)

    def test_live_article_selection_excludes_subordinate_links(self):
        markup = ('<table><tr><th>Candidat</th></tr><tr><th>'
                  '<a href="/wiki/Gilles_Platret">Gilles Platret</a>'
                  '<p><a href="/wiki/Party">Gilles Platret</a></p></th></tr></table>')
        self.assertEqual(self.extract(markup)[0].requested_article_title, "Gilles Platret")

    def test_redlink_identity_is_not_an_existing_article(self):
        markup = ('<table><tr><th>Candidat</th></tr><tr><th>'
                  '<a class="new" href="/wiki/Gilles_Platret?redlink=1">Gilles Platret</a>'
                  '</th></tr></table>')
        row = self.extract(markup)[0]
        self.assertEqual(row.candidate_name, "Gilles Platret")
        self.assertIsNone(row.requested_article_title)

    def test_combined_row_and_column_spans_preserve_next_identity(self):
        markup = ('<table><tr><th colspan="2">Group</th><th>Candidat</th>'
                  '<th colspan="2">Details</th></tr>'
                  '<tr><td colspan="2" rowspan="2"></td>'
                  '<th rowspan="2">Alpha Candidate</th><td colspan="2"></td></tr>'
                  '<tr><td colspan="2">Arbitrary continuation</td></tr>'
                  '<tr><td colspan="2"></td><th>Beta Candidate</th>'
                  '<td colspan="2"></td></tr></table>')
        grid = collector._table_grid(parsed_table(markup))
        self.assertEqual(grid[2][2].row_index, 1)
        self.assertEqual(grid[2][3].column_index, 3)
        self.assertEqual(grid[2][4].column_index, 3)
        self.assertEqual([row.candidate_name for row in self.extract(markup)],
                         ["Alpha Candidate", "Beta Candidate"])

    def test_ambiguous_candidate_headers_fail_closed(self):
        with self.assertRaisesRegex(collector.CandidateCandidacyFetchError, 'ambiguous candidate headers'):
            self.extract('<table><tr><th>Candidat</th><th>Candidate</th></tr>'
                         '<tr><th>Alpha Candidate</th><td>Details</td></tr></table>')

    def test_rowspan_owns_continuation_candidate_column(self):
        for prose in ("Il annonce se présente le 8 octobre 2026", "Completely different details", "Alice Detail"):
            with self.subTest(prose=prose):
                markup = '<table><tr><th colspan="3">Candidat</th><th>Functions</th><th>Campaign</th><th>Notes</th></tr>'
                markup += GILLES_SOURCE_ROWS.replace("Il annonce se présente le 8 octobre 2026", prose) + '</table>'
                table = parsed_table(markup)
                grid = collector._table_grid(table)
                self.assertEqual(grid[2][0].row_index, 1)
                self.assertEqual(grid[2][5].row_index, 2)
                self.assertEqual(grid[2][5].column_index, 5)
                self.assertEqual([row.candidate_name for row in self.extract(markup)], ["Gilles Platret"])

    def test_candidate_header_uses_logical_not_physical_column(self):
        markup = ('<table><tr><th colspan="2">Other</th><th>Candidat</th></tr>'
                  '<tr><td></td><td></td><th>Gilles Platret</th></tr></table>')
        self.assertEqual(self.extract(markup)[0].candidate_name, "Gilles Platret")

    def test_malformed_spans_fail_closed(self):
        cases = {
            "overlap": '<tr><td></td><td rowspan="2"></td><th>Alpha Candidate</th></tr><tr><td colspan="2"></td><th>Beta Candidate</th></tr>',
            "incomplete": '<tr><td></td><th>Alpha Candidate</th></tr>',
            "overrun": '<tr><td colspan="3"></td><th>Alpha Candidate</th></tr>',
            "ambiguous ownership": '<tr><td></td><th colspan="2">Alpha Candidate</th></tr>',
            "beyond table": '<tr><td></td><td></td><th rowspan="2">Alpha Candidate</th></tr>',
        }
        for label, rows in cases.items():
            with self.subTest(label=label), self.assertRaises(collector.CandidateCandidacyFetchError):
                self.extract('<table><tr><th>Other</th><th>Other</th><th>Candidat</th></tr>' + rows + '</table>')
        for attribute in ("rowspan", "colspan"):
            for value in ("0", "-1", "two", "1.5", "", "999999", " 2"):
                with self.subTest(attribute=attribute, value=value), self.assertRaisesRegex(collector.CandidateCandidacyFetchError, 'invalid ' + attribute):
                    self.extract(f'<table><tr><th>Candidat</th></tr><tr><th {attribute}="{value}">Alpha Candidate</th></tr></table>')

    def test_ambiguous_identity_fails_closed(self):
        for identity in (
            '<a href="/wiki/Alpha">Alpha Candidate</a><a href="/wiki/Beta">Beta Candidate</a>',
            '<a href="/wiki/Alpha">Alpha Candidate</a> plus unseparated party metadata',
            '<p><a href="/wiki/Alpha">Alpha Candidate</a></p>',
        ):
            with self.subTest(identity=identity), self.assertRaisesRegex(collector.CandidateCandidacyFetchError, 'ambiguous|malformed name'):
                self.extract('<table><tr><th>Candidat</th></tr><tr><th>' + identity + '</th></tr></table>')


class ReviewedFalseAdditionRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.origin = collector.RevisionSnapshot(240211682, "2026-10-09T11:10:48Z")
        self.current = collector.RevisionSnapshot(240212264, "2026-10-09T11:39:38Z")
        self.previous, _ = collector.build_payload(self.origin, fixture_html())
        evidence = collector._status_source_fields(self.origin, collector.SECTION_RULES['Candidats déclarés'])
        for identifier, name in collector._REVIEWED_FALSE_IDENTITIES.items():
            self.previous['candidates'].append({
                'candidate_id': identifier, 'candidate_name': name,
                'status': 'declared', 'display_tier': 'main',
                'upstream_presence': 'present', 'wikipedia_article': None,
                'previous_names': [], **evidence,
            })
        self.previous['candidates'].sort(key=lambda row: (row['candidate_name'].casefold(), row['candidate_id']))
        self.extracted = collector.extract_candidates(fixture_html())

    def test_reviewed_pair_removed_without_mutating_previous_or_registry_schema(self):
        original = copy.deepcopy(self.previous)
        payload, extracted, preserved, new_ids, changes, repairs, conflicts = collector._build_payload_details(
            self.current, fixture_html(), previous_registry=self.previous,
        )
        self.assertEqual(self.previous, original)
        self.assertEqual(len(payload['candidates']), 5)
        self.assertEqual(len(extracted), 5)
        self.assertEqual(len(preserved), 5)
        self.assertEqual(new_ids, ())
        self.assertEqual(changes, ())
        self.assertEqual(repairs, ({
            'type': 'remove_parser_artifacts', 'previous_source_revision': 240211682,
            'removed_candidate_ids': sorted(collector._REVIEWED_FALSE_IDENTITIES),
            'replacement_candidate_id': None,
        },))
        self.assertNotIn('reviewed_identity_repairs', payload)
        self.assertTrue(all(not row['previous_names'] for row in payload['candidates']))
        validate_candidate_candidacy_status(payload)

    def test_recovery_report_is_exposed_by_fetch_and_cli(self):
        fake = FakeFetch(query=query_response(revision_id=240212264, timestamp=self.current.revision_timestamp), parsed=parse_response(revision_id=240212264))
        result = collector.fetch_candidate_candidacy_status(fake, previous_registry=self.previous)
        self.assertEqual(len(result.reviewed_identity_repairs), 1)
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(collector, 'fetch_candidate_candidacy_status', return_value=result):
            output = Path(directory) / 'registry.json'
            with mock.patch('sys.stdout', new_callable=io.StringIO) as stream:
                self.assertEqual(collector.main(['--no-previous', '--output', str(output)]), 0)
            report = json.loads(stream.getvalue())
            self.assertEqual(report['reviewed_identity_repairs'], list(result.reviewed_identity_repairs))
            self.assertNotIn('reviewed_identity_repairs', json.loads(output.read_text(encoding='utf-8')))

    def test_later_revision_can_remove_pair_but_already_recovered_registry_is_noop(self):
        later = collector.RevisionSnapshot(240212265, '2026-10-10T00:00:00Z')
        details = collector._build_payload_details(later, fixture_html(), previous_registry=self.previous)
        self.assertEqual(len(details[-2]), 1)
        repeat = collector._build_payload_details(later, fixture_html(), previous_registry=details[0])
        self.assertEqual(repeat[-2], ())

    def test_changed_reviewed_facts_do_not_activate_recovery(self):
        bad_id = 'gilles-platret-53-ans-les-republicains'
        mutations = ('only_one', 'name', 'status', 'tier', 'article', 'source_revision',
                     'source_timestamp', 'source_page', 'legitimate_gilles', 'related_previous',
                     'correct_gilles_extracted', 'bad_gilles_extracted', 'bad_prose_extracted',
                     'related_extracted', 'unrelated_pair_disappears', 'same_revision',
                     'older_timestamp', 'wrong_current_page', 'previous_names', 'record_evidence')
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                previous = copy.deepcopy(self.previous)
                extracted = list(self.extracted)
                revision = self.current
                record = next(row for row in previous['candidates'] if row['candidate_id'] == bad_id)
                if mutation == 'only_one':
                    previous['candidates'].remove(record)
                elif mutation == 'name': record['candidate_name'] += ' changed'
                elif mutation == 'status': record.update(status='active_potential', display_tier='secondary')
                elif mutation == 'tier': record['display_tier'] = 'secondary'
                elif mutation == 'article': record['wikipedia_article'] = {'page_id': 999, 'title': 'Gilles Platret', 'url': collector._canonical_article_url('Gilles Platret')}
                elif mutation == 'source_revision':
                    previous['source']['revision_id'] = 240211681
                    previous['source']['revision_url'] = collector.RevisionSnapshot(240211681, self.origin.revision_timestamp).permanent_url
                elif mutation == 'source_timestamp': previous['source']['revision_timestamp'] = '2026-10-09T11:10:47Z'
                elif mutation == 'source_page': previous['source']['page_title'] = 'Unexpected source'
                elif mutation in ('legitimate_gilles', 'related_previous'):
                    extra = copy.deepcopy(record)
                    name = 'Gilles Platret' if mutation == 'legitimate_gilles' else 'Gilles Platret Extra'
                    extra.update(candidate_id=candidate_id(name), candidate_name=name)
                    previous['candidates'].append(extra)
                    previous['candidates'].sort(key=lambda row: (row['candidate_name'].casefold(), row['candidate_id']))
                elif mutation in ('correct_gilles_extracted', 'bad_gilles_extracted', 'bad_prose_extracted', 'related_extracted'):
                    name = {'correct_gilles_extracted': 'Gilles Platret', 'bad_gilles_extracted': collector._REVIEWED_FALSE_IDENTITIES[bad_id], 'bad_prose_extracted': 'Il annonce se présente le 8 octobre 2026', 'related_extracted': 'Gilles Platret Extra'}[mutation]
                    extracted.append(collector.ExtractedCandidate(name, 'Candidats déclarés', None))
                elif mutation == 'unrelated_pair_disappears': extracted = [row for row in extracted if row.candidate_name not in ('Élodie Déclarée', 'François Primaire')]
                elif mutation == 'same_revision': revision = self.origin
                elif mutation == 'older_timestamp': revision = collector.RevisionSnapshot(self.current.revision_id, '2026-10-09T11:10:47Z')
                elif mutation == 'wrong_current_page': revision = collector.RevisionSnapshot(self.current.revision_id, self.current.revision_timestamp, page_title='Unexpected source')
                elif mutation == 'previous_names': record['previous_names'] = ['Gilles Previous']
                elif mutation == 'record_evidence': record['source_date'] = '2026-10-08'
                try:
                    baseline, repairs = collector._reviewed_false_addition_recovery(revision, extracted, previous)
                except collector.CandidateCandidacyFetchError as error:
                    self.assertIn('previous registry is invalid', str(error))
                    continue
                self.assertIs(baseline, previous)
                self.assertEqual(repairs, ())
                # Compare with the ordinary guard, including its permitted
                # single-disappearance retention; do not invent new thresholds.
                matches, _, _ = collector.reconcile_candidate_identities(extracted, previous)
                try:
                    collector.validate_extraction_anomalies(extracted, previous, matches)
                except collector.CandidateCandidacyFetchError as ordinary_error:
                    with mock.patch.object(collector, 'extract_candidates', return_value=extracted), self.assertRaisesRegex(collector.CandidateCandidacyFetchError, str(ordinary_error)):
                        collector._build_payload_details(revision, 'fixture', previous_registry=previous)
                else:
                    with mock.patch.object(collector, 'extract_candidates', return_value=extracted):
                        details = collector._build_payload_details(revision, 'fixture', previous_registry=previous)
                    self.assertEqual(details[-2], ())


# Reduced identity fixtures transcribed from exact revision 240073416.
# Revision 240211682 adds only GILLES_SOURCE_ROWS; 240212264 reverts them.
PINNED_SECTION_IDENTITIES = {
    'Candidats déclarés': (
        ('Nathalie Arthaud', 'Nathalie Arthaud'),
        ('François Asselineau', 'François Asselineau'),
        ('Gabriel Attal', 'Gabriel Attal'),
        ('Delphine Batho', 'Delphine Batho'),
        ('Olivier Becht', 'Olivier Becht'),
        ('Xavier Bertrand', 'Xavier Bertrand'),
        ('Karim Bouamrane', 'Karim Bouamrane'),
        ('Bernard Cazeneuve', 'Bernard Cazeneuve'),
        ('Nicolas Dupont-Aignan', 'Nicolas Dupont-Aignan'),
        ('Sylvain Durif', 'Sylvain Durif'),
        ('Anasse Kazib', 'Anasse Kazib'),
        ('Selma Labib', None),
        ('Francis Lalanne', 'Francis Lalanne'),
        ('Marine Le Pen', 'Marine Le Pen'),
        ('Mira Markovic', None),
        ('Benoît Mathieu', None),
        ('Jean-Luc Mélenchon', 'Jean-Luc Mélenchon'),
        ('Manolo Mlekuz', None),
        ('Édouard Philippe', 'Édouard Philippe'),
        ('Florian Philippot', 'Florian Philippot'),
        ('Bruno Retailleau', 'Bruno Retailleau'),
        ('Fabien Roussel', 'Fabien Roussel'),
        ('Éric Zemmour', 'Éric Zemmour'),
    ),
    "Candidats déclarés dans le cadre d'une primaire": (
        ('François Ruffin', 'François Ruffin'),
        ('Marine Tondelier', 'Marine Tondelier'),
        ('Olivier Faure', 'Olivier Faure'),
        ('Raphaël Glucksmann', 'Raphaël Glucksmann'),
        ('Jérôme Guedj', 'Jérôme Guedj'),
        ('Emmanuel Maurel', 'Emmanuel Maurel'),
        ('Ségolène Royal', 'Ségolène Royal'),
        ('David Lisnard', 'David Lisnard'),
    ),
    'Candidats pressentis': (
        ('François Baroin', 'François Baroin'),
        ('Jean-Noël Barrot', 'Jean-Noël Barrot'),
        ('Aurore Bergé', 'Aurore Bergé'),
        ('François Hollande', 'François Hollande'),
        ('Jean Lassalle', 'Jean Lassalle'),
        ('Bruno Le Maire', 'Bruno Le Maire'),
        ('Matthieu Pigasse', 'Matthieu Pigasse'),
        ('Natacha Polony', 'Natacha Polony'),
        ('Teddy Riner', 'Teddy Riner'),
        ('Sandrine Rousseau', 'Sandrine Rousseau'),
        ('Manuel Valls', 'Manuel Valls'),
        ('Dominique de Villepin', 'Dominique de Villepin'),
        ('Philippe de Villiers', 'Philippe de Villiers'),
    ),
    'Candidatures retirées': (
        ('Clémentine Autain', 'Clémentine Autain'),
        ('Benjamin Lucas-Lundy', 'Benjamin Lucas-Lundy'),
        ('Lydie Massard', 'Lydie Massard'),
    ),
    'Candidats pressentis ayant décliné': (
        ('Philippe Poutou', 'Philippe Poutou'),
        ('Lucie Castets', 'Lucie Castets'),
        ('Carole Delga', 'Carole Delga'),
        ('Boris Vallaud', 'Boris Vallaud'),
        ('Yannick Jadot', 'Yannick Jadot'),
        ('Christiane Taubira', 'Christiane Taubira'),
        ('François Bayrou', 'François Bayrou'),
        ('Élisabeth Borne', 'Élisabeth Borne'),
        ('Yaël Braun-Pivet', 'Yaël Braun-Pivet'),
        ('Gérald Darmanin', 'Gérald Darmanin'),
        ('Sébastien Lecornu', 'Sébastien Lecornu'),
        ('Michel Barnier', 'Michel Barnier'),
        ('Jean Castex', 'Jean Castex'),
        ('Christine Lagarde', 'Christine Lagarde'),
        ('Robert Ménard', 'Robert Ménard'),
        ('Valérie Pécresse', 'Valérie Pécresse'),
        ('Laurent Wauquiez', 'Laurent Wauquiez'),
        ('Jordan Bardella', 'Jordan Bardella'),
        ('Éric Ciotti', 'Éric Ciotti'),
        ('Sarah Knafo', 'Sarah Knafo'),
        ('Marion Maréchal', 'Marion Maréchal'),
        ('Laurent Berger', 'Laurent Berger'),
        ('Cyril Hanouna', 'Cyril Hanouna'),
        ('Michel-Édouard Leclerc', 'Michel-Édouard Leclerc'),
    ),
}


def pinned_revision_html(*, with_gilles=False):
    """Reduced source fixtures: the complete identity roster and changed DOM.

    Unchanged metadata columns are placeholders. The Gilles/continuation cell
    structure is preserved separately in GILLES_SOURCE_ROWS, rather than
    replacing its presentation with the expected extracted name.
    """
    sections = []
    for section, identities in PINNED_SECTION_IDENTITIES.items():
        rows = []
        for name, article in identities:
            if with_gilles and name == 'Bruno Retailleau':
                rows.append(GILLES_SOURCE_ROWS)
            label = (f'<a href="/wiki/{quote(article.replace(" ", "_"))}">{name}</a>'
                     if article else f'<strong>{name}</strong>')
            if collector.SECTION_RULES[section].structured_kind == 'table':
                rows.append(f'<tr><th>{label}<br>(42 ans)<br>Parti</th>'
                            '<td>Portrait</td><td>Profession</td><td>Mandat</td>'
                            '<td>Logo</td><td>Présentation</td></tr>')
            else:
                rows.append(f'<li>{label}, présentation</li>')
        if collector.SECTION_RULES[section].structured_kind == 'table':
            structure = ('<table><tr><th colspan="3">Candidat</th><th>Mandat</th>'
                         '<th>Logo</th><th>Présentation</th></tr>' + ''.join(rows) + '</table>')
        else:
            structure = '<ul>' + ''.join(rows) + '</ul>'
        sections.append(f'<h2>{section}</h2>{structure}')
    return ''.join(sections)


class PinnedCandidateUniverseRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Immutable incident commits, available in the workflow's depth-0 checkout.
        def registry(ref):
            return json.loads(subprocess.check_output(
                ['git', 'show', ref + ':candidate_candidacy_status.json'], cwd=TEST_ROOT))
        cls.last_good = registry('e589fdc1c7795a78823c180f6c3ad16daf82bbbe^')
        cls.polluted = registry('e589fdc1c7795a78823c180f6c3ad16daf82bbbe')

    def assert_universe(self, details, raw, total, active, tiers):
        payload, extracted = details[:2]
        self.assertEqual(len(extracted), raw)
        self.assertEqual(len(payload['candidates']), total)
        self.assertEqual(len(candidate_candidacy_status.active_candidate_records(payload)), active)
        self.assertEqual([sum(row['display_tier'] == tier for row in payload['candidates'])
                          for tier in ('main', 'secondary', 'hidden')], tiers)
        previous = {row['candidate_id']: row for row in self.last_good['candidates']}
        current = {row['candidate_id']: row for row in payload['candidates']}
        for identifier, row in previous.items():
            self.assertEqual(current[identifier], row, identifier)
        return current

    def test_revision_240073416_last_good_parity(self):
        details = collector._build_payload_details(
            collector.RevisionSnapshot(240073416, '2026-10-04T17:28:26Z'),
            pinned_revision_html(), previous_registry=self.last_good)
        self.assert_universe(details, 71, 74, 44, [32, 13, 29])
        self.assertEqual(details[-2], ())

    def test_revision_240211682_exactly_one_gilles(self):
        details = collector._build_payload_details(
            collector.RevisionSnapshot(240211682, '2026-10-09T11:10:48Z'),
            pinned_revision_html(with_gilles=True), previous_registry=self.last_good)
        current = self.assert_universe(details, 72, 75, 45, [33, 13, 29])
        self.assertEqual(set(current) - {row['candidate_id'] for row in self.last_good['candidates']},
                         {'gilles-platret'})
        gilles = [row for row in details[1] if row.candidate_name == 'Gilles Platret']
        self.assertEqual(len(gilles), 1)
        self.assertIsNone(gilles[0].requested_article_title)
        self.assertIsNone(current['gilles-platret']['wikipedia_article'])
        self.assertEqual(current['gilles-platret']['candidate_name'], 'Gilles Platret')
        names = [row.candidate_name for row in details[1]]
        position = names.index('Gilles Platret')
        self.assertEqual(names[position - 1:position + 2],
                         ['Florian Philippot', 'Gilles Platret', 'Bruno Retailleau'])
        self.assertTrue(set(collector._REVIEWED_FALSE_IDENTITIES).isdisjoint(current))
        self.assertEqual(details[-2], ())

    def test_revision_240212264_reviewed_live_recovery(self):
        details = collector._build_payload_details(
            collector.RevisionSnapshot(240212264, '2026-10-09T11:39:38Z'),
            pinned_revision_html(), previous_registry=self.polluted)
        current = self.assert_universe(details, 71, 74, 44, [32, 13, 29])
        self.assertTrue((set(collector._REVIEWED_FALSE_IDENTITIES) | {'gilles-platret'}).isdisjoint(current))
        self.assertEqual(len(details[-2]), 1)
        self.assertEqual(details[-2][0]['removed_candidate_ids'],
                         sorted(collector._REVIEWED_FALSE_IDENTITIES))
        self.assertIsNone(details[-2][0]['replacement_candidate_id'])
        self.assertEqual(sum(row['upstream_presence'] == 'temporarily_missing'
                             for row in current.values()), 3)


class CompletedPrimaryLayoutRegressionTests(unittest.TestCase):
    """Exact API evidence from the 1 November live-collection incident."""
    BASELINE = "c35ba9886943f6e143c89f20450442e58c36332b"
    AS_OF = "2026-11-01T16:33:01Z"
    FIXTURE_SHA256 = "c26b4afb2d746fc256523335dc060046be3d48dbad0bed38c52ce317ad74470e"

    @classmethod
    def setUpClass(cls):
        raw = (TEST_ROOT / "test_fixtures/candidate_universe/wikipedia_240912833.json.gz").read_bytes()
        if hashlib.sha256(raw).hexdigest() != cls.FIXTURE_SHA256:
            raise ValueError("completed-primary API evidence changed")
        evidence = json.loads(gzip.decompress(raw))
        if evidence["baseline_commit"] != cls.BASELINE:
            raise ValueError("completed-primary baseline commit changed")
        cls.baseline_files = evidence["baseline_files"]
        for name, content in cls.baseline_files.items():
            encoded = content.encode("utf-8")
            blob = b"blob " + str(len(encoded)).encode() + b"\0" + encoded
            if hashlib.sha1(blob).hexdigest() != evidence["baseline_git_blobs"][name]:
                raise ValueError("completed-primary baseline Git evidence changed: " + name)
        published = json.loads(cls.baseline_files["publication_manifest.json"])
        if hashlib.sha256(cls.baseline_source("candidate_candidacy_status.json")).hexdigest() != published["lanes"]["candidacy_status"]["sha256"]:
            raise ValueError("completed-primary baseline differs from publication manifest")
        cls.responses = evidence["requests"]
        cls.html = collector.fetch_parsed_revision(240912833, cls.replay)
        cls.previous_bytes = cls.baseline_source("candidate_candidacy_status.json")
        cls.previous = json.loads(cls.previous_bytes)

    @classmethod
    def baseline_source(cls, name):
        return cls.baseline_files[name].encode("utf-8")

    @classmethod
    def replay(cls, params):
        matches = [row for row in cls.responses if row["params"] == params]
        if len(matches) != 1:
            raise AssertionError("unexpected MediaWiki request: " + repr(params))
        return copy.deepcopy(matches[0]["response"])

    def assert_missing(self, html):
        with self.assertRaisesRegex(collector.CandidateCandidacyFetchError,
                                   "required semantic sections are missing"):
            collector.extract_candidates(html)

    def test_exact_failed_revision_excludes_primary_results_and_totals(self):
        rows = collector.extract_candidates(self.html)
        self.assertEqual(len(rows), 71)
        self.assertEqual({section: sum(r.section_title == section for r in rows)
                          for section in collector.SECTION_RULES if any(r.section_title == section for r in rows)},
                         {"Candidats déclarés": 30, "Candidats pressentis": 12,
                          "Candidatures retirées": 3, "Candidats pressentis ayant décliné": 26})
        self.assertTrue({r.candidate_name for r in rows} <= {r["candidate_name"] for r in self.previous["candidates"]})
        self.assertNotIn("Olivier Faure", {r.candidate_name for r in rows})

    def test_complete_pinned_replay_preserves_identity_and_lifecycle(self):
        with tempfile.TemporaryDirectory() as directory:
            sources = Path(directory) / "sources.json"
            sources.write_bytes(self.baseline_source("candidate_candidacy_sources.json"))
            result = collector.fetch_candidate_candidacy_status(
                self.replay, previous_registry=self.previous,
                curated_sources=collector.load_curated_candidacy_sources(sources), as_of=self.AS_OF)
        validate_candidate_candidacy_status(result.payload)
        self.assertEqual(result.revision.revision_id, 240912833)
        self.assertEqual(result.revision.revision_timestamp, "2026-11-01T12:13:58Z")
        self.assertEqual(result.raw_candidate_count, 75)
        self.assertEqual(len(result.payload["candidates"]), 77)
        self.assertEqual(result.new_candidate_ids, ())
        old = {row["candidate_id"]: row for row in self.previous["candidates"]}
        new = {row["candidate_id"]: row for row in result.payload["candidates"]}
        self.assertEqual(old.keys(), new.keys())
        for identifier in ("raphael-glucksmann", "olivier-faure", "segolene-royal", "emmanuel-maurel", "jerome-guedj"):
            for key in ("status", "status_as_of", "source_date", "source_url"):
                self.assertEqual(new[identifier][key], old[identifier][key], (identifier, key))
        self.assertEqual({new[i]["status"] for i in ("gabriel-attal", "bruno-retailleau")}, {"declared"})

    def test_other_required_categories_remain_required(self):
        primary = "Candidats déclarés dans le cadre d'une primaire"
        for title in collector.SECTION_RULES.keys() - {primary}:
            with self.subTest(title=title):
                changed = self.html.replace(title + "</h2>", "Unrecognized category</h2>")
                self.assertNotEqual(changed, self.html)
                self.assert_missing(changed)

    def test_unknown_or_absent_primary_replacement_fails_closed(self):
        for title in ("Other results", "Élections primaires", ""):
            with self.subTest(title=title):
                changed = self.html.replace("Élection primaire</h2>", title + "</h2>")
                self.assertNotEqual(changed, self.html)
                self.assert_missing(changed)

    def test_results_require_exact_caption_headers_and_subsection(self):
        replacements = (("Résultats définitifs validés par la Haute Autorité", "Results"),
                        ("Primaire socialiste</h3>", "Other primary</h3>"),
                        ("Voix\n</th>", "Count\n</th>"))
        for old, new in replacements:
            with self.subTest(old=old):
                changed = self.html.replace(old, new)
                self.assertNotEqual(changed, self.html)
                self.assert_missing(changed)

    def test_unrelated_and_duplicate_results_do_not_satisfy_category(self):
        caption = self.html.index("<caption>Résultats définitifs")
        start = self.html.rfind("<table", 0, caption)
        end = self.html.index("</table>", caption) + len("</table>")
        table = self.html[start:end]
        for changed in (self.html[:start] + "<h2>Unrelated</h2>" + self.html[start:],
                        self.html.replace(table, table + table),
                        self.html + "<h2>Élection primaire</h2>"):
            self.assert_missing(changed)

    def test_unknown_layout_cannot_replace_last_good_output(self):
        fetch = collector.fetch_candidate_candidacy_status
        def changed(params):
            response = self.replay(params)
            if params.get("oldid") == "240912833":
                response["parse"]["text"] = response["parse"]["text"].replace(
                    "Élection primaire</h2>", "Unrecognized</h2>")
            return response
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            previous, sources, output = (root / name for name in ("previous.json", "sources.json", "output.json"))
            previous.write_bytes(self.previous_bytes)
            sources.write_bytes(self.baseline_source("candidate_candidacy_sources.json"))
            output.write_bytes(self.previous_bytes)
            before = {p.name: p.read_bytes() for p in root.iterdir()}
            with mock.patch.object(collector, "fetch_candidate_candidacy_status",
                                   side_effect=lambda **kwargs: fetch(changed, **kwargs)):
                with self.assertRaisesRegex(collector.CandidateCandidacyFetchError,
                                           "required semantic sections are missing"):
                    collector.main(["--previous", str(previous), "--sources", str(sources),
                                    "--output", str(output), "--as-of", self.AS_OF])
            self.assertEqual({p.name: p.read_bytes() for p in root.iterdir()}, before)


class SerializationAndWriteTests(unittest.TestCase):
    def setUp(self):
        revision = collector.RevisionSnapshot(REVISION_ID, REVISION_TIMESTAMP)
        self.payload, _ = collector.build_payload(revision, fixture_html())

    def test_serialization_is_deterministic(self):
        first = collector.serialize_payload(self.payload)
        second = collector.serialize_payload(copy.deepcopy(self.payload))
        self.assertEqual(first, second)
        self.assertTrue(first.endswith("\n"))
        self.assertEqual(json.loads(first), self.payload)

    def test_output_is_not_written_when_validation_fails(self):
        invalid = copy.deepcopy(self.payload)
        invalid["candidates"] = []
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "registry.json"
            output.write_text("last-good\n", encoding="utf-8")
            with self.assertRaises(collector.CandidateCandidacyFetchError):
                collector.write_payload_atomic(invalid, output)
            self.assertEqual(output.read_text(encoding="utf-8"), "last-good\n")
            self.assertEqual(list(Path(directory).iterdir()), [output])

    def test_successful_output_is_written_atomically(self):
        real_replace = os.replace
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "registry.json"
            with mock.patch.object(
                collector.os,
                "replace",
                side_effect=real_replace,
            ) as replace:
                collector.write_payload_atomic(self.payload, output)
            replace.assert_called_once()
            temporary, destination = map(Path, replace.call_args.args)
            self.assertEqual(temporary.parent, output.parent)
            self.assertEqual(destination, output)
            self.assertEqual(
                output.read_text(encoding="utf-8"),
                collector.serialize_payload(self.payload),
            )
            self.assertEqual(list(Path(directory).iterdir()), [output])


class GroupedPrimaryLayoutRegressionTests(unittest.TestCase):
    """MediaWiki API evidence from the 4 December live-collection failure."""

    @classmethod
    def setUpClass(cls):
        fixture = TEST_ROOT / "test_fixtures/candidate_universe/wikipedia_241924511.json.gz"
        raw = fixture.read_bytes()
        expected = "19ad4c44c8174ae1ab9f7e5742b8734f9cf5f45102bfc40075622bf1039ecbfc"
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("grouped-primary API evidence changed")
        cls.evidence = json.loads(gzip.decompress(raw))
        cls.html = collector.fetch_parsed_revision(241924511, cls.replay)

    @classmethod
    def replay(cls, params):
        for row in cls.evidence["requests"]:
            if row["params"] == params:
                return copy.deepcopy(row["response"])
        raise AssertionError(f"unexpected MediaWiki request: {params!r}")

    def test_grouped_primary_leaves_results_outside_candidacy_sections(self):
        rows = collector.extract_candidates(self.html)
        self.assertEqual(len(rows), 71)
        self.assertEqual(
            {title: sum(row.section_title == title for row in rows)
             for title in collector.SECTION_RULES},
            {
                "Candidats déclarés": 29,
                "Candidats déclarés dans le cadre d'une primaire": 0,
                "Candidats pressentis": 9,
                "Candidatures retirées": 5,
                "Candidats pressentis ayant décliné": 28,
            },
        )
        self.assertEqual(
            [row.section_title for row in rows if row.candidate_name == "Raphaël Glucksmann"],
            ["Candidats déclarés"],
        )
        self.assertFalse(
            {"Olivier Faure", "Ségolène Royal", "Emmanuel Maurel", "Jérôme Guedj",
             "Votes valides", "Total", "Inscrits / participation"}
            & {row.candidate_name for row in rows}
        )

    def test_grouped_primary_still_requires_the_reviewed_results_structure(self):
        caption = self.html.index("<caption>Résultats définitifs")
        start = self.html.rfind("<table", 0, caption)
        end = self.html.index("</table>", caption) + len("</table>")
        table = self.html[start:end]
        variants = {
            "unknown parent": self.html.replace(
                "Primaire et tentatives de primaires</h2>", "Autres primaires</h2>"
            ),
            "missing table": self.html[:start] + self.html[end:],
            "wrong subsection": (
                self.html[:start] + "<h3>Autres résultats</h3>" + self.html[start:]
            ),
            "duplicate table": self.html[:end] + table + self.html[end:],
            "missing header": self.html.replace(table, table.replace("Voix\n</th>", "</th>", 1)),
            "wrong caption": self.html.replace(
                "Résultats définitifs validés par la Haute Autorité", "Résultats provisoires"
            ),
        }
        for case, changed in variants.items():
            with self.subTest(case=case):
                self.assertNotEqual(changed, self.html)
                with self.assertRaisesRegex(
                    collector.CandidateCandidacyFetchError, "required semantic sections are missing"
                ):
                    collector.extract_candidates(changed)

    def test_pinned_replay_preserves_ids_and_reconciles_owned_evidence(self):
        baseline = self.evidence["baseline_files"]
        previous = json.loads(baseline["candidate_candidacy_status.json"])
        self.assertEqual(previous["source"]["revision_id"], 241614272)
        with tempfile.TemporaryDirectory() as directory:
            sources = Path(directory) / "sources.json"
            sources.write_text(baseline["candidate_candidacy_sources.json"], encoding="utf-8")
            result = collector.fetch_candidate_candidacy_status(
                self.replay,
                previous_registry=previous,
                curated_sources=collector.load_curated_candidacy_sources(sources),
                as_of="2026-12-04T05:09:01Z",
            )
        validate_candidate_candidacy_status(result.payload)
        self.assertEqual(result.revision.revision_id, 241924511)
        self.assertEqual(result.revision.revision_timestamp, "2026-12-03T23:38:53Z")
        self.assertEqual(result.raw_candidate_count, 75)
        self.assertEqual(result.new_candidate_ids, ())
        old = {row["candidate_id"]: row for row in previous["candidates"]}
        new = {row["candidate_id"]: row for row in result.payload["candidates"]}
        self.assertEqual(old.keys(), new.keys())
        for field, expected in (
            ("status", {"bruno-le-maire": "ruled_out", "karim-bouamrane": "withdrawn"}),
            ("upstream_presence", {"antoine-mikolajczak": "present"}),
            ("candidate_name", {}),
            ("previous_names", {}),
        ):
            self.assertEqual(
                {identifier: row[field] for identifier, row in new.items()
                 if row[field] != old[identifier][field]},
                expected,
            )
        article_changes = {
            identifier: row["wikipedia_article"]["page_id"]
            for identifier, row in new.items()
            if row["wikipedia_article"] != old[identifier]["wikipedia_article"]
        }
        self.assertEqual(article_changes, {"gilles-platret": 15324607})


if __name__ == "__main__":
    unittest.main()
