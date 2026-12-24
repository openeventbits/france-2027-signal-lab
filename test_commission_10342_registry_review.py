"""10342 extends only the authenticated registry delta, never polling coverage."""

import copy
import gzip
import hashlib
import json
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader

import commission_notice_coverage as coverage
import commission_notice_discovery as discovery
import test_commission_reconciliation_review as reconciliation
from reviewed_notice_10393 import REVIEW as NOTICE_10393_REVIEW, reconcile_notice_coverage
from test_commission_notice_coverage import _authenticate_historical_polling_corpus
from test_commission_notice_discovery import index_html


ROOT = Path(__file__).parent
NOTICE_ID = "commission:10342"
ELABE_10430_ID = "commission:10430"
ELABE_10430_IDENTITY = {
    "listed_date": "2026-12-12",
    "category": "Pres",
    "title": "10430 Pres Les Français et l'élection présidentielle ELABE 12 décembre",
    "institute": "Elabe",
    "commissioner": None,
    "listed_url": "https://www.commission-des-sondages.fr/medias/fichiers/add/2459",
    "resolved_url": (
        "https://www.commission-des-sondages.fr/files/notices/2026/decembre/"
        "10430-pres-les-francais-et-l-election-presidentielle-elabe-12-decembre.pdf"
    ),
    "confirmed_rounds": ["first_round", "second_round"],
    "survey_metadata": {"fieldwork_start": "2026-12-10", "fieldwork_end": "2026-12-11"},
}
CURRENT_PENDING_NOTICE_METHODS = {
    "commission:10442": "no_exact_published_wave",
    "commission:10433": "no_exact_published_wave",
    "commission:10434": "no_exact_published_wave",
    "commission:10436": "missing_structured_metadata",
    ELABE_10430_ID: "no_exact_published_wave",
    "commission:10362": "no_exact_published_wave",
    "commission:10371": "no_exact_published_wave",
    "commission:10382": "missing_structured_metadata",
    "commission:10404": "no_exact_published_wave",
    "commission:10166a": "no_exact_published_wave",
}
# The authenticated AUDIT-002 publication adds these five unresolved obligations.
PROJECTED_PENDING_NOTICE_IDS = frozenset({
    "commission:10414", "commission:10415", "commission:10419",
    "commission:10423", "commission:10424",
})
CURRENT_PENDING_DOCUMENT_SHA256 = {
    ELABE_10430_ID: "e335efbd0dceb9a1df12a57f0dc7cff541f8d877a63a5bde781cf08ff867d4b9",
    "commission:10382": "b6f93bfa317307bb063f37b0baffe153d6fa4c48d0383c433a6cf6fe8b5de3a3",
    # December 10 audit documentary checks found unresolved official configurations.
    "commission:10404": "d19d43de0e1d714f591d539bdd091e030c86fbfbb69eef475d306efbad523acc",
    "commission:10166a": "ad667d095614d16b6117574f54513d21f06c1b732aebf5c9d20bec9328f71e65",
}
TURNOUT_NOTICE_ID = "commission:10381"
HARRIS_NOTICE_ID = "commission:10393"
HARRIS_PDF_SHA256 = "1c2100e959efa837f898e4b2963c14494a34b3bacef4fa7ec115c33d246e2619"
SUD_RADIO_NOTICE_ID = "commission:10392"
# The turnout review and December 10 audit authenticated the same Sud Radio PDF.
# Its four archived events keep the source URL from before the registry relocation.
SUD_RADIO_EVENT_SOURCE = (
    "https://www.commission-des-sondages.fr/notices/files/notices/2026/novembre/"
    "10392-pres-iv-ifop-sud-radio-20-novembre.pdf"
)
SUD_RADIO_DOCUMENT_URL = (
    "https://www.commission-des-sondages.fr/files/notices/2026/novembre/"
    "10392-pres-iv-ifop-sud-radio-20-novembre.pdf"
)
SUD_RADIO_PDF_SHA256 = "176be3ccfd68b40df531e1812b28b9c5084dcb43c58ae36c687b84b930499c09"
SUD_RADIO_EVENT_IDS = {
    "4b5284f46605201037bb1050cb726b3343975317018cbe03ced78a1a37fafdf3",
    "65a51508949d45be7c35d7aaa2ea0f87238f51d7c6c7cc9d95e3c18c323ab6ba",
    "9d591d92fedf313abda3e0976deeb95213a54e80f9cea190ccd76f955e9b506f",
    "f6d5659fe148795ff6e5dcc79e73d1976ef3cc60ad449f1e231bf170c49b1a11",
}
PDF_SHA256 = "08dd618195a23f1523099488a224440efd87c7f6dc96176e32a32c21f888bc3d"
RECORD_SHA256 = "6e636e49c9ecf15cfcd010d055b6adb876581aeb2580d37e71c40d5a407ac1a8"


# Complete published inputs from accepted PR #334, fd7091515849dcc83bee56d620fdc938141ca5b8.
# See the adjacent fixture provenance note. No current-data filtering or pin update.
HISTORICAL_POLLING_FIXTURE = ROOT / "test_fixtures/fr27_polling/commission_353_108.json.gz"
HISTORICAL_POLLING_SHA256 = "d33745280a060212c65168bbf89b322bde40462533aa5e093314caac31a1ab8c"


def historical_polling_inputs(path=HISTORICAL_POLLING_FIXTURE):
    raw = gzip.decompress(Path(path).read_bytes())
    if hashlib.sha256(raw).hexdigest() != HISTORICAL_POLLING_SHA256:
        raise ValueError("353/108 historical polling fixture changed")
    payload = json.loads(raw)
    first, second = payload["polls.json"], payload["second_round_polls.json"]["events"]
    _authenticate_historical_polling_corpus(first, second)
    return first, second


class Commission10342RegistryReviewTests(unittest.TestCase):
    def setUp(self):
        self.review = reconciliation._load_10342_registry_review()
        self.record = self.review["original_record"]
        self.pdf = ROOT / self.review["source_document"]["fixture"]
        # Every negative test starts from an independently authenticated success.
        self.registry = reconciliation._archival_registry_with_10342()
        historical, self.summary = reconciliation._authenticate_registry_baseline(self.registry)
        self.assertEqual((len(self.registry["notices"]), len(historical["notices"])), (177, 173))

    def test_archival_176_plus_exact_original_record_passes_without_mutation(self):
        fixture = self.review["archival_registry"]
        raw = gzip.decompress((ROOT / fixture["fixture"]).read_bytes())
        self.assertEqual(hashlib.sha256(raw).hexdigest(), fixture["uncompressed_sha256"])
        archive = json.loads(raw)
        self.assertEqual(len(archive["notices"]), 176)
        self.assertNotIn(NOTICE_ID, {n["notice_id"] for n in archive["notices"]})
        before = copy.deepcopy(self.registry)
        historical, summary = reconciliation._authenticate_registry_baseline(self.registry)
        self.assertEqual(coverage._canonical_sha256(historical),
                         "a2963a840d0d60adfd232c5af6d63dab970d5ffa2b90c35bf2f61175995243d9")
        self.assertEqual(coverage.coverage_summary(archive), summary)
        self.assertEqual(coverage.coverage_summary(self.registry), summary)
        self.assertEqual(self.registry, before)

    def test_original_historical_digest_and_three_earlier_pins_are_unchanged(self):
        self.assertEqual(reconciliation._HISTORICAL_REGISTRY_SHA256,
                         "a2963a840d0d60adfd232c5af6d63dab970d5ffa2b90c35bf2f61175995243d9")
        self.assertEqual(reconciliation._REVIEWED_REGISTRY_ADDITIONS, {
            "commission:10306": "ff4b757c3b67165a92a1d9068c754af5e84f9d080bb22017b997c645320670cc",
            "commission:10339": "e93b81651a458882500cf932191deabf96cd13ac9ee4eb09f1a228f6eced2d57",
            "commission:10340": "e6e1e78e047d569b15de8d834e499d77e38df5160f90086be5decd0bbad5954d",
        })
        for notice_id, expected in reconciliation._REVIEWED_REGISTRY_ADDITIONS.items():
            record = next(n for n in self.registry["notices"] if n["notice_id"] == notice_id)
            self.assertEqual(coverage._canonical_sha256(record), expected)

    def test_original_pdf_bytes_and_all_seven_pages_support_exclusion(self):
        self.assertEqual(hashlib.sha256(self.pdf.read_bytes()).hexdigest(), PDF_SHA256)
        self.assertEqual(self.pdf.stat().st_size, 259627)
        pages = [page.extract_text() for page in PdfReader(self.pdf).pages]
        self.assertEqual(len(pages), 7)
        self.assertEqual([p["page"] for p in self.review["classification_review"]["pages"]], list(range(1, 8)))
        text = "\n".join(pages)
        self.assertEqual(discovery.confirm_document_eligibility(text), (
            False, ["first_round", "second_round"],
            "document lacks 2027 presidential context and voting-intention language"))
        self.assertEqual(discovery.extract_official_fieldwork_dates(text), {
            "fieldwork_start": "2026-10-27", "fieldwork_end": "2026-10-28"})
        for page, marker in zip(pages, ("BFMTV", "Q1.", "Q4.", "95", "2022", "89", "32")):
            self.assertIn(marker, page)

    def test_round_metadata_is_preserved_as_recalled_weighting_not_2027_ballots(self):
        pages = [page.extract_text() for page in PdfReader(self.pdf).pages]
        weighting = discovery.normalize_text(pages[4])
        self.assertIn("presidentielle 2022", weighting)
        self.assertIn("legislatives 2024", weighting)
        self.assertEqual(discovery.confirm_document_eligibility(pages[4])[1], ["first_round", "second_round"])
        for i, page in enumerate(pages):
            if i != 4:
                self.assertEqual(discovery.confirm_document_eligibility(page)[1], [])
        self.assertEqual(self.record["confirmed_rounds"], ["first_round", "second_round"])
        self.assertEqual(self.review["metadata_limitations"]["confirmed_rounds"]["measured_2027_rounds"], [])
        self.assertIsNone(self.record["commissioner"])
        self.assertEqual(coverage._canonical_sha256(self.record), RECORD_SHA256)

    def test_fuel_question_and_conflicting_published_label_are_both_retained(self):
        pages = [page.extract_text() for page in PdfReader(self.pdf).pages]
        conflict = self.review["metadata_limitations"]["fuel_price_wording"]
        self.assertIn(discovery.normalize_text(conflict["questionnaire_literal"]), discovery.normalize_text(pages[1]))
        self.assertIn(discovery.normalize_text(conflict["published_table_literal"]), discovery.normalize_text(pages[5]))
        self.assertEqual(conflict["published_percent"], 89)
        self.assertNotEqual(conflict["questionnaire_literal"], conflict["published_table_literal"])

    def test_changed_original_record_fields_are_each_rejected(self):
        changes = {
            "notice_id": "commission:99999", "listed_date": "2026-10-29", "category": "Autre",
            "title": self.record["title"] + " changed", "institute": "Ifop", "commissioner": "BFMTV",
            "listed_url": self.record["listed_url"] + "?changed",
            "resolved_url": self.record["resolved_url"].replace("http:", "https:"),
            "classification": "unsupported", "classification_reason": "unreviewed",
            "first_discovered_at": "2026-10-28T23:00:17.814469Z",
            "content_sha256": "0" * 64, "confirmed_rounds": [],
        }
        self.assertEqual(set(changes), set(self.record))
        for field, value in changes.items():
            registry = copy.deepcopy(self.registry)
            registry["notices"][0][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "Commission registry addition"):
                reconciliation._authenticate_registry_baseline(registry)

    def test_unexpected_record_fields_cannot_hide_coverage_or_parser_admission(self):
        for field, value in {
            "unexpected": None, "parser": "elabe",
            "coverage": coverage.unresolved_coverage("unreviewed"),
            "survey_metadata": {"fieldwork_start": "2026-10-27", "fieldwork_end": "2026-10-28"},
        }.items():
            registry = copy.deepcopy(self.registry)
            registry["notices"][0][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "changed: commission:10342"):
                reconciliation._authenticate_registry_baseline(registry)

    def test_every_missing_original_record_field_is_rejected(self):
        for field in self.record:
            registry = copy.deepcopy(self.registry)
            del registry["notices"][0][field]
            with self.subTest(field=field), self.assertRaises((ValueError, KeyError)):
                reconciliation._authenticate_registry_baseline(registry)

    def test_missing_historical_and_each_reviewed_addition_are_rejected(self):
        historical = next(n["notice_id"] for n in self.registry["notices"]
                          if n["notice_id"] not in {NOTICE_ID, *reconciliation._REVIEWED_REGISTRY_ADDITIONS})
        for notice_id in (historical, *reconciliation._REVIEWED_REGISTRY_ADDITIONS, NOTICE_ID):
            registry = copy.deepcopy(self.registry)
            registry["notices"] = [n for n in registry["notices"] if n["notice_id"] != notice_id]
            with self.subTest(notice_id=notice_id), self.assertRaises(ValueError):
                reconciliation._authenticate_registry_baseline(registry)

    def test_duplicate_historical_and_each_reviewed_addition_are_rejected(self):
        historical = next(n["notice_id"] for n in self.registry["notices"]
                          if n["notice_id"] not in {NOTICE_ID, *reconciliation._REVIEWED_REGISTRY_ADDITIONS})
        for notice_id in (historical, *reconciliation._REVIEWED_REGISTRY_ADDITIONS, NOTICE_ID):
            registry = copy.deepcopy(self.registry)
            registry["notices"].append(copy.deepcopy(next(n for n in registry["notices"] if n["notice_id"] == notice_id)))
            with self.subTest(notice_id=notice_id), self.assertRaisesRegex(ValueError, "Duplicate Commission"):
                reconciliation._authenticate_registry_baseline(registry)

    def test_unauthorized_excluded_and_relevant_additions_remain_rejected(self):
        for template_id in (NOTICE_ID, "commission:10339"):
            registry = copy.deepcopy(self.registry)
            extra = dict(next(n for n in registry["notices"] if n["notice_id"] == template_id), notice_id="commission:99999")
            registry["notices"].append(extra)
            with self.subTest(template=template_id), self.assertRaisesRegex(ValueError, "unexpectedly extended"):
                reconciliation._authenticate_registry_baseline(registry)

    def test_unreviewed_10343_is_rejected_independently_of_10339_drift(self):
        current = json.loads((ROOT / "commission_notice_registry.json").read_bytes())
        extra = copy.deepcopy(next(n for n in current["notices"] if n["notice_id"] == "commission:10343"))
        self.assertEqual(extra["classification"], "excluded_non_voting")
        self.registry["notices"].insert(0, extra)
        with self.assertRaisesRegex(ValueError, "Historical Commission records.*unexpectedly extended"):
            reconciliation._authenticate_registry_baseline(self.registry)

    def test_changed_current_10339_is_rejected_independently_of_10343(self):
        current = json.loads((ROOT / "commission_notice_registry.json").read_bytes())
        changed = next(n for n in current["notices"] if n["notice_id"] == "commission:10339")
        original = next(n for n in self.registry["notices"] if n["notice_id"] == changed["notice_id"])
        self.assertNotEqual(changed["content_sha256"], original["content_sha256"])
        for label, successor in (
            ("PDF digest alone", {**original, "content_sha256": changed["content_sha256"]}),
            ("complete current successor", changed),
        ):
            isolated = dict(self.registry, notices=[
                copy.deepcopy(successor) if n["notice_id"] == changed["notice_id"] else n
                for n in self.registry["notices"]
            ])
            with self.subTest(label=label), self.assertRaisesRegex(
                ValueError, "Reviewed Commission registry addition changed: commission:10339"
            ):
                reconciliation._authenticate_registry_baseline(isolated)

    def test_current_10306_is_a_url_only_successor_and_fails_the_historical_gate(self):
        notice_id = "commission:10306"
        current, _ = self.current_publication_inputs()
        old = next(n for n in self.registry["notices"] if n["notice_id"] == notice_id)
        successor = next(n for n in current["notices"] if n["notice_id"] == notice_id)
        # Commission listing 2360 resolves to the relocated PDF with the original
        # pinned digest. No content, classification or coverage delta is authorized.
        self.assert_reviewed_listing(successor, 2360)
        self.assertEqual(successor, {
            **old,
            "listed_url": successor["listed_url"],
            "resolved_url": (
                "https://www.commission-des-sondages.fr/files/notices/2026/octobre/"
                "10306-pres-evolutions-carrieres-ifop-13-octobre.pdf"
            ),
        })
        isolated = dict(self.registry, notices=[
            successor if n["notice_id"] == notice_id else n for n in self.registry["notices"]
        ])
        before = copy.deepcopy(isolated)
        with self.assertRaisesRegex(ValueError, "Reviewed Commission registry addition changed: commission:10306"):
            reconciliation._authenticate_registry_baseline(isolated)
        self.assertEqual(isolated, before)

    def test_altered_review_sections_or_self_reported_hash_cannot_repin_evidence(self):
        changes = {
            "scope": "accept all excluded notices", "original_record": {**self.record, "confirmed_rounds": []},
            "record_canonical_sha256": "0" * 64,
            "source_document": {**self.review["source_document"], "sha256": "0" * 64},
            "introduction": {**self.review["introduction"], "commit": "0" * 40},
            "classification_review": {**self.review["classification_review"], "classification": "eligible"},
            "metadata_limitations": {}, "archival_registry": {}, "authorization_limits": [], "unexpected": True,
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "review.json"
            for field, value in changes.items():
                changed = copy.deepcopy(self.review)
                changed[field] = value
                path.write_text(json.dumps(changed), encoding="utf-8")
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, "explicit review required"):
                    reconciliation._load_10342_registry_review(path)

    def test_duplicate_review_json_keys_are_rejected_even_with_same_values(self):
        raw = reconciliation._10342_REVIEW.read_text(encoding="utf-8")
        raw = raw.replace('"review_id":', '"review_id": "FR27-COMMISSION-10342-HISTORICAL-REGISTRY-20261029", "review_id":', 1)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "review.json"
            path.write_text(raw, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate 10342 evidence JSON key"):
                reconciliation._load_10342_registry_review(path)

    def test_missing_changed_truncated_or_transcribed_original_pdf_is_rejected(self):
        original = self.pdf.read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / self.review["source_document"]["fixture"]
            target.parent.mkdir(parents=True)
            with self.assertRaises(FileNotFoundError):
                reconciliation._load_10342_registry_review(fixture_root=root)
            for label, raw in {"changed": original + b"\n", "truncated": original[:100],
                               "transcription": b"Les Francais et les revendications des mobilisations sociales"}.items():
                target.write_bytes(raw)
                with self.subTest(fixture=label), self.assertRaisesRegex(ValueError, "original PDF bytes changed"):
                    reconciliation._load_10342_registry_review(fixture_root=root)

    def test_changed_archival_fixture_is_rejected_before_becoming_a_positive_control(self):
        fixture = self.review["archival_registry"]
        raw = gzip.decompress((ROOT / fixture["fixture"]).read_bytes())
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / fixture["fixture"]
            target.parent.mkdir(parents=True)
            target.write_bytes(gzip.compress(raw + b"\n", mtime=0))
            with patch.object(reconciliation, "ROOT", root), self.assertRaisesRegex(ValueError, "archival registry fixture changed"):
                reconciliation._archival_registry_with_10342()

    def test_offline_discovery_reproduces_the_original_record_and_repeats_exactly(self):
        body = index_html(("/notices/medias/fichiers/add/2362", self.record["title"])).replace("Juillet 2026", "Octobre 2026").encode()
        def fetch(url, method):
            self.assertEqual(method, "GET")
            if url == discovery.INDEX_URL:
                return discovery.FetchResult(body, discovery.INDEX_URL, "text/html")
            self.assertEqual(url, self.record["listed_url"])
            return discovery.FetchResult(self.pdf.read_bytes(), self.record["resolved_url"], "application/pdf")
        empty = dict(self.registry, notices=[])
        with (patch.object(socket.socket, "connect", side_effect=AssertionError("offline only")),
              patch.object(subprocess, "run", side_effect=AssertionError("no Git at test runtime")),
              patch.object(subprocess, "check_output", side_effect=AssertionError("no Git at test runtime"))):
            reconciliation._authenticate_registry_baseline(self.registry)
            once = discovery.discover_registry(empty, fetch=fetch, discovered_at=self.record["first_discovered_at"]).registry
            twice = discovery.discover_registry(once, fetch=fetch, discovered_at="2026-10-29T00:00:00Z").registry
        self.assertEqual(once["notices"], [self.record])
        self.assertEqual(twice, once)
        self.assertEqual(empty["notices"], [])

    def test_no_numerical_admission_or_change_to_observations_and_five_warnings(self):
        self.assertFalse(coverage.is_relevant_notice(self.record))
        self.assertNotIn(NOTICE_ID, [n["notice_id"] for n in discovery.registry_event_notices(self.registry)])
        self.assertTrue({"coverage", "parser", "survey_metadata"}.isdisjoint(self.record))
        # This finite authenticated scope predates later production notices.
        self.assertEqual(coverage.coverage_summary(self.registry), self.summary)
        self.assertEqual((self.summary["relevant"], self.summary["reconciled"]), (43, 35))
        self.assertEqual(self.summary["unresolved_notice_ids"], ["commission:10333", "commission:10327", "commission:10319", "commission:10264", "commission:10260"])
        self.assertEqual(len(coverage.coverage_warnings(self.registry)), 5)
        first, second = historical_polling_inputs()
        before = copy.deepcopy(first + second)
        _authenticate_historical_polling_corpus(first, second)
        # Prior 349 plus four individually authenticated Ifop additions.
        self.assertEqual((len(first), len(second)), (353, 108))
        self.assertEqual(first + second, before)


    def assert_reviewed_listing(self, notice, listing_id):
        base = "https://www.commission-des-sondages.fr/medias/fichiers"
        self.assertIn(notice["listed_url"], (f"{base}/open/{listing_id}", f"{base}/add/{listing_id}"))

    def assert_current_publication_coverage(self, current, lane):
        discovery.validate_registry(current)
        records = [n for n in current["notices"] if n["notice_id"] == NOTICE_ID]
        # Commission listing 2362 still serves the original seven-page Elabe PDF.
        self.assertEqual(len(records), 1)
        self.assert_reviewed_listing(records[0], 2362)
        self.assertEqual(records, [{
            **self.record,
            "listed_url": records[0]["listed_url"],
            "resolved_url": (
                "https://www.commission-des-sondages.fr/files/notices/2026/octobre/"
                "10342-pres-revendications-mobilisations-sociales-elabe-28-octobre.pdf"
            ),
        }])
        self.assertNotIn(NOTICE_ID, [n["notice_id"] for n in discovery.registry_event_notices(current)])
        turnout = next((n for n in current["notices"] if n["notice_id"] == TURNOUT_NOTICE_ID), None)
        self.assertIsNotNone(turnout)
        self.assertEqual(turnout["classification"], "excluded_non_voting")
        self.assertEqual(turnout["classification_reason"], "document lacks voting-intention language")
        self.assertEqual(turnout["content_sha256"],
                         "3c23709951d424e7d0e3848b335b8b3275472679ff72b21c803ec070436bf151")
        self.assertTrue({"coverage", "parser"}.isdisjoint(turnout))
        current_summary = coverage.coverage_summary(current)
        projected = PROJECTED_PENDING_NOTICE_IDS.intersection(n["notice_id"] for n in current["notices"])
        self.assertIn(projected, (frozenset(), PROJECTED_PENDING_NOTICE_IDS))
        pending_methods = {**CURRENT_PENDING_NOTICE_METHODS, **dict.fromkeys(projected, "no_exact_published_wave")}
        if projected:
            from reviewed_notice_10423 import coverage_method

            first = json.loads((ROOT / "polls.json").read_bytes())
            second = json.loads((ROOT / "second_round_polls.json").read_bytes())["events"]
            harris = next(n for n in current["notices"] if n["notice_id"] == "commission:10414")
            pending_methods["commission:10414"] = self.assert_current_10414_coverage(harris, first + second)["method"]
            notice = next(n for n in current["notices"] if n["notice_id"] == "commission:10423")
            pending_methods["commission:10423"] = coverage_method(notice, first + second)
            ipsos = next(n for n in current["notices"] if n["notice_id"] == "commission:10415")
            if self.assert_current_10415_coverage(ipsos, first + second):
                del pending_methods["commission:10415"]
            odoxa = next(n for n in current["notices"] if n["notice_id"] == "commission:10419")
            if self.assert_current_10419_coverage(odoxa, first + second):
                del pending_methods["commission:10419"]
            from reviewed_commission_waves import load_review, reviewed_decision

            by_notice = {row["notice_id"]: row for row in current["notices"]}
            by_event = {event["event_id"]: event for event in first + second}
            from reviewed_commission_waves import canonical_digest

            for record in load_review().values():
                identity = record["identity"]
                notice = by_notice.get(identity["notice_id"])
                self.assertIsNotNone(notice)
                self.assertEqual({key: notice.get(key) for key in identity}, identity)
                decision = reviewed_decision(record)
                if notice["coverage"] == decision:
                    for item in record["observations"]:
                        event = by_event.get(item["event_id"])
                        self.assertIsNotNone(event)
                        self.assertEqual(canonical_digest(event), item["event_sha256"])
                    if decision["state"] == "reconciled":
                        pending_methods.pop(identity["notice_id"])
                    else:
                        pending_methods[identity["notice_id"]] = decision["method"]
                else:
                    self.assertEqual(notice["coverage"], coverage.unresolved_coverage(
                        pending_methods[identity["notice_id"]]
                    ))
        mandatory = {*self.summary["unresolved_notice_ids"], *pending_methods}
        # Additional discoveries come from the published registry, independently
        # of the candidate registry/manifest pair under test. The production
        # writer enforces continuity against its input registry before promotion.
        published = json.loads((ROOT / "commission_notice_registry.json").read_bytes())
        self.assertEqual(
            {row["notice_id"] for row in current["notices"]},
            {row["notice_id"] for row in published["notices"]},
        )
        additional = {
            row["notice_id"]: row for row in published["notices"]
            if coverage.is_relevant_notice(row)
            and row.get("coverage", {}).get("state") == "unresolved"
            and row["notice_id"] not in mandatory
        }
        self.assertEqual(set(current_summary["unresolved_notice_ids"]), mandatory | additional.keys())
        self.assertEqual(
            {row["notice_id"]: row for row in current["notices"] if row["notice_id"] in additional},
            additional,
        )
        for notice_id, method in pending_methods.items():
            pending_records = [n for n in current["notices"] if n["notice_id"] == notice_id]
            self.assertEqual(len(pending_records), 1)
            pending = pending_records[0]
            self.assertEqual(pending["classification"], "unsupported")
            self.assertNotIn("parser", pending)
            self.assertEqual(pending["coverage"], coverage.unresolved_coverage(method))
            if notice_id == ELABE_10430_ID:
                self.assertEqual(
                    {field: pending[field] for field in ELABE_10430_IDENTITY},
                    ELABE_10430_IDENTITY,
                )
            if notice_id in CURRENT_PENDING_DOCUMENT_SHA256:
                self.assertEqual(pending["content_sha256"], CURRENT_PENDING_DOCUMENT_SHA256[notice_id])
        self.assert_current_10393_coverage(current)
        self.assertTrue(lane["valid"])
        self.assertEqual(lane["warnings"], coverage.coverage_warnings(current))
        # New reconciled notices may change current counts, never archival pins.
        self.assertEqual(lane["commission_notice_coverage"], current_summary)

    def assert_current_10414_coverage(self, notice, events):
        from reviewed_notice_10414 import reconcile_coverage

        reviewed = reconcile_coverage(notice, events)
        # The published baseline still has no association before this repair runs.
        self.assertIn(notice["coverage"], (coverage.unresolved_coverage("no_exact_published_wave"), reviewed))
        return notice["coverage"]

    def assert_current_10419_coverage(self, notice, events):
        from reviewed_notice_10419 import reconcile_coverage

        expected = copy.deepcopy(notice)
        expected["coverage"] = reconcile_coverage(expected, events)
        self.assertEqual(notice, expected)
        return expected["coverage"]["state"] == "reconciled"

    def assert_current_10415_coverage(self, notice, events):
        from reviewed_notice_10415 import reconcile_coverage

        expected = copy.deepcopy(notice)
        expected["coverage"] = reconcile_coverage(expected, events)
        self.assertEqual(notice, expected)
        return expected["coverage"]["state"] == "reconciled"

    def assert_current_10393_coverage(self, current):
        review = json.loads(NOTICE_10393_REVIEW.read_bytes())
        notice = next((n for n in current["notices"] if n["notice_id"] == HARRIS_NOTICE_ID), None)
        self.assertIsNotNone(notice)
        self.assert_reviewed_listing(notice, 2417)
        self.assertEqual(notice["resolved_url"], review["document_url"])
        self.assertEqual(notice["content_sha256"], HARRIS_PDF_SHA256)
        self.assertEqual(notice["classification"], "unsupported")
        self.assertNotIn("parser", notice)
        self.assertEqual(notice["coverage"], {
            "state": "reconciled",
            "method": "reviewed_10393_exact_ballot_bases",
            "matched_event_ids": sorted(record["event_id"] for record in review["configurations"]),
        })

    def test_current_10393_replays_the_authenticated_successor_coverage(self):
        current, _ = self.current_publication_inputs()
        self.assert_current_10393_coverage(current)
        review = json.loads(NOTICE_10393_REVIEW.read_bytes())
        pdf = ROOT / "test_fixtures/fr27_polling/commission_10393_original.pdf"
        self.assertEqual(hashlib.sha256(pdf.read_bytes()).hexdigest(), HARRIS_PDF_SHA256)
        self.assertEqual(review["document_sha256"], HARRIS_PDF_SHA256)
        first = json.loads((ROOT / "polls.json").read_bytes())
        second = json.loads((ROOT / "second_round_polls.json").read_bytes())["events"]
        events = first + second
        before = copy.deepcopy(events)
        self.assertFalse(any(event.get("official_notice_id") == HARRIS_NOTICE_ID for event in events))
        notice = copy.deepcopy(next(n for n in current["notices"] if n["notice_id"] == HARRIS_NOTICE_ID))
        expected_coverage = notice.pop("coverage")
        self.assertEqual(reconcile_notice_coverage({"notices": [notice]}, events)["unresolved_notice_ids"], [])
        self.assertEqual(notice["coverage"], expected_coverage)
        self.assertEqual(events, before)

    def current_publication_inputs(self):
        current = json.loads((ROOT / "commission_notice_registry.json").read_bytes())
        lane = json.loads((ROOT / "publication_manifest.json").read_bytes())["lanes"]["polls"]
        return current, lane

    def test_current_manifest_coverage_matches_validated_current_registry(self):
        self.assert_current_publication_coverage(*self.current_publication_inputs())

    def test_current_publication_rejects_10342_admission_even_with_matching_manifest(self):
        current, lane = self.current_publication_inputs()
        record = next(n for n in current["notices"] if n["notice_id"] == NOTICE_ID)
        record.update(classification="unsupported", coverage={
            "state": "reconciled", "method": "unreviewed_admission", "matched_event_ids": ["f" * 64],
        })
        discovery.validate_registry(current)
        lane["commission_notice_coverage"] = coverage.coverage_summary(current)
        with self.assertRaises(AssertionError):
            self.assert_current_publication_coverage(current, lane)

    def test_current_publication_rejects_invalid_registry_coverage(self):
        current, lane = self.current_publication_inputs()
        record = next(n for n in current["notices"] if n.get("coverage", {}).get("state") == "reconciled")
        record["coverage"]["matched_event_ids"] = []
        with self.assertRaisesRegex(discovery.CommissionNoticeError, "coverage must match events"):
            self.assert_current_publication_coverage(current, lane)

    def test_current_publication_rejects_each_missing_warning(self):
        current, lane = self.current_publication_inputs()
        for warning in lane["warnings"]:
            changed = copy.deepcopy(lane)
            changed["warnings"].remove(warning)
            with self.subTest(warning=warning), self.assertRaises(AssertionError):
                self.assert_current_publication_coverage(current, changed)

    def test_historical_polling_fixture_rejects_missing_truncated_or_changed_bytes(self):
        raw = gzip.decompress(HISTORICAL_POLLING_FIXTURE.read_bytes())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "historical.json.gz"
            with self.assertRaises(FileNotFoundError):
                historical_polling_inputs(path)
            path.write_bytes(HISTORICAL_POLLING_FIXTURE.read_bytes()[:20])
            with self.assertRaises((EOFError, gzip.BadGzipFile)):
                historical_polling_inputs(path)
            changed = json.loads(raw)
            changed["polls.json"][0]["candidates"][0]["score"] += .5
            for content in (raw + b"\n", json.dumps(changed).encode()):
                path.write_bytes(gzip.compress(content, mtime=0))
                with self.assertRaisesRegex(ValueError, "historical polling fixture changed"):
                    historical_polling_inputs(path)

    def test_expanded_current_polling_remains_outside_historical_admission(self):
        first = json.loads((ROOT / "polls.json").read_bytes())
        second = json.loads((ROOT / "second_round_polls.json").read_bytes())["events"]
        before = copy.deepcopy((first, second))
        with self.assertRaisesRegex(ValueError, "Historical polling objects"):
            _authenticate_historical_polling_corpus(first, second)
        self.assertEqual((first, second), before)

    def test_current_pending_notices_remain_unresolved_without_polling_admission(self):
        current, _ = self.current_publication_inputs()
        first = json.loads((ROOT / "polls.json").read_bytes())
        second = json.loads((ROOT / "second_round_polls.json").read_bytes())["events"]
        events_before = json.dumps((first, second), allow_nan=False)
        from reviewed_commission_waves import canonical_digest, load_review, reviewed_decision

        wave_reviews = {record["identity"]["notice_id"]: record for record in load_review().values()}
        by_event = {event["event_id"]: event for event in first + second}
        pending_ids = set(CURRENT_PENDING_NOTICE_METHODS) | PROJECTED_PENDING_NOTICE_IDS.intersection(
            n["notice_id"] for n in current["notices"]
        )
        for notice_id in sorted(pending_ids):
            with self.subTest(notice_id=notice_id):
                pending = copy.deepcopy(next(n for n in current["notices"] if n["notice_id"] == notice_id))
                before = copy.deepcopy(pending)
                official = [e for e in first + second if e.get("official_notice_id") == notice_id]
                unresolved = [notice_id]
                reviewed = wave_reviews.get(notice_id)
                if reviewed and pending["coverage"] == reviewed_decision(reviewed):
                    # The live entry point applies these exact documentary
                    # decisions after generic discovery and reconciliation.
                    expected_official = {
                        row["event_id"]: row["admission"]
                        for row in reviewed["observations"] if "admission" in row
                    }
                    self.assertEqual(len(official), len(expected_official))
                    self.assertEqual({event["event_id"]: event for event in official}, expected_official)
                    for record in reviewed["observations"]:
                        self.assertIn(record["event_id"], by_event)
                        self.assertEqual(canonical_digest(by_event[record["event_id"]]), record["event_sha256"])
                    continue
                if notice_id == "commission:10414":
                    from reviewed_notice_10414 import reconcile_coverage

                    self.assertFalse(official)
                    self.assert_current_10414_coverage(pending, first + second)
                    before["coverage"] = reconcile_coverage(pending, first + second)
                elif notice_id == "commission:10419":
                    if self.assert_current_10419_coverage(pending, first + second):
                        self.assertEqual(len(official), 7)
                        unresolved = []
                    else:
                        self.assertFalse(official)
                elif notice_id == "commission:10415":
                    if self.assert_current_10415_coverage(pending, first + second):
                        self.assertEqual(len(official), 5)
                        unresolved = []
                    else:
                        self.assertFalse(official)
                elif notice_id == "commission:10423" and official:
                    from reviewed_notice_10423 import DOCUMENTARY_METHOD

                    self.assertEqual(len(official), 8)
                    self.assertEqual(pending["coverage"], coverage.unresolved_coverage(DOCUMENTARY_METHOD))
                else:
                    self.assertFalse(official)
                summary = coverage.reconcile_commission_notices(
                    {"notices": [pending]}, first, reviewed_events=first + second)
                self.assertEqual(pending, before)
                self.assertEqual(summary["unresolved_notice_ids"], unresolved)
        turnout = copy.deepcopy(next(n for n in current["notices"] if n["notice_id"] == TURNOUT_NOTICE_ID))
        sud_radio = copy.deepcopy(next(n for n in current["notices"] if n["notice_id"] == SUD_RADIO_NOTICE_ID))
        self.assertFalse(any(e.get("official_notice_id") == TURNOUT_NOTICE_ID for e in first + second))
        self.assert_reviewed_listing(sud_radio, 2416)
        self.assertEqual(sud_radio["resolved_url"], SUD_RADIO_DOCUMENT_URL)
        self.assertEqual(sud_radio["content_sha256"], SUD_RADIO_PDF_SHA256)
        source_events = [event for event in first if event["source_url"] == SUD_RADIO_EVENT_SOURCE]
        self.assertEqual({event["event_id"] for event in source_events}, SUD_RADIO_EVENT_IDS)
        expected_sud_radio_coverage = {
            "state": "reconciled",
            "method": "exact_pollster_fieldwork_round",
            "matched_event_ids": ["4b5284f46605201037bb1050cb726b3343975317018cbe03ced78a1a37fafdf3"],
        }
        self.assertEqual(sud_radio["coverage"], expected_sud_radio_coverage)
        turnout_before = copy.deepcopy(turnout)
        summary = coverage.reconcile_commission_notices(
            {"notices": [turnout, sud_radio]}, first, reviewed_events=first + second,
        )
        self.assertEqual(summary, {
            "relevant": 1, "parsed": 0, "reconciled": 1,
            "unresolved": 0, "unresolved_notice_ids": [],
        })
        self.assertEqual(turnout, turnout_before)
        self.assertEqual(sud_radio["coverage"], expected_sud_radio_coverage)
        self.assertEqual(json.dumps((first, second), allow_nan=False), events_before)

    def test_current_publication_rejects_altered_extra_and_stale_warnings(self):
        current, lane = self.current_publication_inputs()
        for index, warning in enumerate(lane["warnings"]):
            warnings = list(lane["warnings"])
            warnings[index] = warning + " altered"
            with self.subTest(altered=warning), self.assertRaises(AssertionError):
                self.assert_current_publication_coverage(current, dict(lane, warnings=warnings))
        for warnings in ([*lane["warnings"], "poll coverage: unreviewed extra warning"],
                         coverage.coverage_warnings(self.registry)):
            changed = copy.deepcopy(lane)
            changed["warnings"] = warnings
            with self.subTest(warnings=warnings), self.assertRaises(AssertionError):
                self.assert_current_publication_coverage(current, changed)

    def test_production_notice_continuity_is_independent_of_the_dashboard_inventory(self):
        from fetch_polls import validate_registry_retention

        new = {
            "notice_id": "commission:99999",
            "classification": "unsupported",
            "coverage": coverage.unresolved_coverage("no_exact_published_wave"),
        }
        empty = {"notices": []}
        published = {"notices": [new]}
        validate_registry_retention(empty, published)
        validate_registry_retention(published, published)
        with self.assertRaisesRegex(ValueError, "missing.*commission:99999"):
            validate_registry_retention(published, empty)
        with self.assertRaisesRegex(ValueError, "lost relevance.*commission:99999"):
            validate_registry_retention(
                published, {"notices": [{**new, "classification": "excluded_non_voting"}]},
            )

    def test_current_publication_rejects_changed_pending_scope_even_with_matching_manifest(self):
        current, lane = self.current_publication_inputs()
        for notice_id in (TURNOUT_NOTICE_ID, *coverage.coverage_summary(current)["unresolved_notice_ids"]):
            changed = copy.deepcopy(current)
            changed["notices"] = [n for n in changed["notices"] if n["notice_id"] != notice_id]
            discovery.validate_registry(changed)
            updated = copy.deepcopy(lane)
            updated["warnings"] = coverage.coverage_warnings(changed)
            updated["commission_notice_coverage"] = coverage.coverage_summary(changed)
            with self.subTest(missing=notice_id), self.assertRaises(AssertionError):
                self.assert_current_publication_coverage(changed, updated)
        changed = copy.deepcopy(current)
        turnout = next(n for n in changed["notices"] if n["notice_id"] == TURNOUT_NOTICE_ID)
        sud_radio = next(n for n in changed["notices"] if n["notice_id"] == SUD_RADIO_NOTICE_ID)
        turnout.update(classification="unsupported", coverage=copy.deepcopy(sud_radio["coverage"]))
        discovery.validate_registry(changed)
        updated = dict(lane, warnings=coverage.coverage_warnings(changed),
                       commission_notice_coverage=coverage.coverage_summary(changed))
        with self.assertRaises(AssertionError):
            self.assert_current_publication_coverage(changed, updated)
        for notice_id in CURRENT_PENDING_NOTICE_METHODS:
            for mutation in ("parsed", "reconciled", "excluded", "extra"):
                changed = copy.deepcopy(current)
                pending = next(n for n in changed["notices"] if n["notice_id"] == notice_id)
                if mutation == "extra":
                    changed["notices"].insert(0, dict(copy.deepcopy(pending), notice_id="commission:99999"))
                elif mutation == "excluded":
                    pending["classification"] = "excluded_non_voting"
                    pending.pop("coverage")
                else:
                    pending["coverage"] = {"state": mutation, "method": "unreviewed", "matched_event_ids": ["f" * 64]}
                discovery.validate_registry(changed)
                updated = copy.deepcopy(lane)
                updated["warnings"] = coverage.coverage_warnings(changed)
                updated["commission_notice_coverage"] = coverage.coverage_summary(changed)
                with self.subTest(notice_id=notice_id, mutation=mutation), self.assertRaises(AssertionError):
                    self.assert_current_publication_coverage(changed, updated)

    def test_current_publication_rejects_unreviewed_successors_with_matching_manifest(self):
        current, lane = self.current_publication_inputs()
        mutations = (
            (NOTICE_ID, "listed_url", "https://www.commission-des-sondages.fr/medias/fichiers/add/2417"),
            (HARRIS_NOTICE_ID, "listed_url", "https://www.commission-des-sondages.fr/medias/fichiers/add/2362"),
            (NOTICE_ID, "resolved_url", self.record["resolved_url"]),
            (NOTICE_ID, "content_sha256", "0" * 64),
            (HARRIS_NOTICE_ID, "coverage", coverage.unresolved_coverage("no_exact_published_wave")),
            (HARRIS_NOTICE_ID, "coverage", {
                "state": "reconciled",
                "method": "reviewed_10393_exact_ballot_bases",
                "matched_event_ids": ["f" * 64],
            }),
        )
        for notice_id, field, value in mutations:
            changed = copy.deepcopy(current)
            record = next(n for n in changed["notices"] if n["notice_id"] == notice_id)
            record[field] = value
            discovery.validate_registry(changed)
            updated = dict(lane, warnings=coverage.coverage_warnings(changed),
                           commission_notice_coverage=coverage.coverage_summary(changed))
            with self.subTest(notice=notice_id, field=field), self.assertRaises(AssertionError):
                self.assert_current_publication_coverage(changed, updated)

    def test_current_publication_rejects_stale_or_invalid_manifest_coverage(self):
        current, lane = self.current_publication_inputs()
        stale = copy.deepcopy(lane["commission_notice_coverage"])
        stale["relevant"] -= 1
        stale["reconciled"] -= 1
        for field, value in {"stale_balanced_counts": stale, "historical_counts": self.summary,
                             "missing_summary": None, "invalid_lane": False}.items():
            changed = copy.deepcopy(lane)
            changed["valid" if field == "invalid_lane" else "commission_notice_coverage"] = value
            with self.subTest(field=field), self.assertRaises(AssertionError):
                self.assert_current_publication_coverage(current, changed)


if __name__ == "__main__":
    unittest.main()
