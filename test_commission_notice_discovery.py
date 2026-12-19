import copy
import gzip
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from commission_notice_discovery import (
    CommissionNoticeError,
    FetchResult,
    atomic_write_registry,
    classify_listing,
    confirm_document_eligibility,
    discover_registry,
    empty_registry,
    extract_official_fieldwork_dates,
    fetch_official_url,
    load_registry,
    notice_identity,
    parse_notice_index,
    validate_registry,
)


INDEX_URL = "https://www.commission-des-sondages.fr/notices/"


def index_html(*rows):
    links = "".join(
        (
            '<p class="download-line">'
            f'<a class="pdf_download" href="{href}">{title}</a>'
            "</p>"
        )
        for href, title in rows
    )
    return (
        "<html><body><dl class='accordion'><dd>"
        "<h2 class='notices-mois-titre'>Juillet 2026</h2>"
        f"<div class='notices-elements'>{links}</div>"
        "</dd></dl></body></html>"
    )


class IndexParsingTests(unittest.TestCase):
    def test_document_order_relative_urls_and_listing_metadata(self):
        records = parse_notice_index(
            index_html(
                (
                    "/notices/medias/fichiers/add/2228",
                    "10223 Pres IV TOLUNA HARRIS INTERACTIVE RTL 8 juillet",
                ),
                (
                    "/notices/medias/fichiers/add/2241",
                    "10233 Pres Barometre stature vague 4 VERIAN "
                    "Le Figaro Magazine 23 juillet",
                ),
            )
        )

        self.assertEqual(
            [record["notice_id"] for record in records],
            ["commission:10223", "commission:10233"],
        )
        self.assertEqual(records[0]["listed_date"], "2026-07-08")
        self.assertEqual(records[0]["category"], "Pres")
        self.assertEqual(records[0]["institute"], "Harris Interactive")
        self.assertEqual(records[0]["commissioner"], "RTL")
        self.assertEqual(
            records[0]["listed_url"],
            INDEX_URL + "medias/fichiers/add/2228",
        )

    def test_duplicate_identical_listing_rows_deduplicate(self):
        row = (
            "/notices/medias/fichiers/add/2228",
            "10223 Pres IV TOLUNA HARRIS INTERACTIVE RTL 8 juillet",
        )
        records = parse_notice_index(index_html(row, row))
        self.assertEqual(len(records), 1)

    def test_conflicting_duplicate_notice_ids_fail(self):
        with self.assertRaisesRegex(
            CommissionNoticeError,
            "conflicting duplicate",
        ):
            parse_notice_index(
                index_html(
                    (
                        "/notices/medias/fichiers/add/2228",
                        "10223 Pres IV TOLUNA HARRIS INTERACTIVE RTL 8 juillet",
                    ),
                    (
                        "/notices/medias/fichiers/add/9999",
                        "10223 Pres different notice IFOP 9 juillet",
                    ),
                )
            )

    def test_lettered_visible_notice_designations_remain_distinct(self):
        records = parse_notice_index(
            index_html(
                (
                    "/notices/medias/fichiers/add/1",
                    "10153 a Mun Comprendre le vote IPSOS BVA 15 juillet",
                ),
                (
                    "/notices/medias/fichiers/add/2",
                    "10153 b Mun Sociologie IPSOS BVA 15 juillet",
                ),
            )
        )
        self.assertEqual(
            [record["notice_id"] for record in records],
            ["commission:10153a", "commission:10153b"],
        )

    def test_attached_and_separated_suffixes_preserve_listing_metadata(self):
        for designation in ("10246A", "10246 A", "10246a", "10246 a"):
            with self.subTest(designation=designation):
                records = parse_notice_index(
                    index_html(
                        (
                            "/notices/medias/fichiers/add/1",
                            "10246 Pres CLUSTER17 Le grand continent 31 août",
                        ),
                        (
                            "/notices/medias/fichiers/add/2",
                            f"{designation} Pres Indices de popularite IFOP LOpinion 31 août",
                        ),
                    ).replace("Juillet 2026", "Août 2026")
                )
                self.assertEqual(
                    [record["notice_id"] for record in records],
                    ["commission:10246", "commission:10246a"],
                )
                record = records[1]
                self.assertEqual(record["listed_date"], "2026-08-31")
                self.assertEqual(record["category"], "Pres")
                self.assertEqual(record["institute"], "Ifop")
                self.assertEqual(record["commissioner"], "LOpinion")
                self.assertEqual(record["listed_url"], INDEX_URL + "medias/fichiers/add/2")

    def test_attached_suffix_conflicts_with_different_filename_identity(self):
        for filename in ("10246-notice.pdf", "10246b-notice.pdf"):
            with self.subTest(filename=filename):
                with self.assertRaisesRegex(
                    CommissionNoticeError, "conflicting visible and filename"
                ):
                    notice_identity("10246A Pres IFOP 31 août", INDEX_URL + filename)

    def test_identity_uses_only_recognized_sources(self):
        self.assertEqual(
            notice_identity(
                "No visible identifier with year 2027 in its title",
                INDEX_URL + "medias/fichiers/add/2228",
            ),
            "commission-media:2228",
        )

    def test_off_origin_and_empty_indexes_fail(self):
        with self.assertRaisesRegex(CommissionNoticeError, "official origin"):
            parse_notice_index(
                index_html(
                    (
                        "https://example.test/notice",
                        "10223 Pres IV IFOP 8 juillet",
                    ),
                )
            )
        with self.assertRaisesRegex(CommissionNoticeError, "no recognizable"):
            parse_notice_index("<html><body><p>No notices</p></body></html>")


class EligibilityTests(unittest.TestCase):
    def test_retrospective_vote_and_quotation_do_not_make_a_ballot(self):
        root = Path(__file__).parent
        notice = next(n for n in load_registry(root / "commission_notice_registry.json")["notices"]
                      if n["notice_id"] == "commission:10439")
        pdf = (root / "test_fixtures/fr27_polling/commission-10439.pdf").read_bytes()
        listing = index_html((notice["listed_url"], notice["title"])).replace("Juillet", "Décembre")

        def replay(content):
            def fetch(url, method):
                if url == INDEX_URL:
                    return FetchResult(listing.encode("latin1"), url, "text/html")
                return FetchResult(content, notice["resolved_url"], "application/pdf")

            return discover_registry(empty_registry(), fetch=fetch).registry["notices"][0]

        current = replay(pdf)
        self.assertEqual(current["classification"], "excluded_non_voting")
        self.assertNotIn("coverage", current)
        for field in ("content_sha256", "classification_reason", "survey_metadata", "classification"):
            self.assertEqual(current[field], notice[field])
        # Even a valid PDF with the same questions at that URL must be reviewed
        # again if the authenticated bytes change.
        self.assertEqual(replay(pdf + b"\n")["coverage"]["state"], "unresolved")
        with self.assertRaises(CommissionNoticeError):
            validate_registry(dict(empty_registry(), coverage_checked_on="2026-02-30"))

    def record(self, title, category="Pres"):
        return {"title": title, "category": category}

    def test_listing_level_positive_negative_and_ambiguous_gates(self):
        positive = classify_listing(
            self.record("10223 Pres Intention de vote PR2027 IFOP")
        )
        negative = classify_listing(
            self.record("10233 Pres Baromètre stature VERIAN")
        )
        ambiguous = classify_listing(self.record("10226 Pres ELABE"))
        municipal = classify_listing(
            self.record("10250 Mun intention de vote Paris", "Mun")
        )

        self.assertTrue(positive.inspect_document)
        self.assertTrue(positive.strongly_eligible)
        self.assertEqual(negative.classification, "excluded_non_voting")
        self.assertFalse(negative.inspect_document)
        self.assertEqual(ambiguous.classification, "ambiguous")
        self.assertTrue(ambiguous.inspect_document)
        self.assertEqual(municipal.classification, "excluded_non_voting")

    def test_round_only_listing_requires_confirmation_of_candidate_choice(self):
        decision = classify_listing(
            self.record("20000 Pres participation 2nd tour IFOP")
        )
        self.assertEqual(decision.classification, "ambiguous")
        self.assertTrue(decision.inspect_document)
        self.assertFalse(decision.strongly_eligible)

        turnout = ("Election présidentielle de 2027. Si le second tour opposait "
                   "Alpha et Bêta, participeriez-vous au vote ?")
        eligible, rounds, reason = confirm_document_eligibility(turnout)
        self.assertFalse(eligible)
        self.assertEqual(rounds, ["second_round"])
        self.assertEqual(reason, "document lacks voting-intention language")

        choice = ("Election présidentielle de 2027. Si le second tour opposait "
                  "Alpha et Bêta, pour qui voteriez-vous ?")
        eligible, rounds, _ = confirm_document_eligibility(choice)
        self.assertTrue(eligible)
        self.assertEqual(rounds, ["second_round"])

    def test_document_confirmation_preserves_first_and_second_rounds(self):
        eligible, rounds, reason = confirm_document_eligibility(
            """
            Intentions de vote à l'élection présidentielle de 2027.
            Si le 1er tour avait lieu dimanche, pour qui voteriez-vous ?
            Si le second tour avait lieu dimanche, pour qui voteriez-vous ?
            """
        )
        self.assertTrue(eligible)
        self.assertEqual(rounds, ["first_round", "second_round"])
        self.assertIn("confirms", reason)

    def test_candidate_names_alone_do_not_confirm_eligibility(self):
        eligible, rounds, _ = confirm_document_eligibility(
            "Image et popularité de Jordan Bardella et Édouard Philippe"
        )
        self.assertFalse(eligible)
        self.assertEqual(rounds, [])


class ElectionBarometerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).parent
        raw = gzip.decompress((root / "test_fixtures/fr27_polling/commission_barometer_documents.json.gz").read_bytes())
        if hashlib.sha256(raw).hexdigest() != "14641ecd2ad3a7d03f1565ba47495f24691276c2257b8a9307f5a2ebef700d8f":
            raise AssertionError("original barometer document evidence changed")
        cls.documents = json.loads(raw)["documents"]
        cls.existing = load_registry(root / "commission_notice_registry.json")
        cls.notices = [n for n in cls.existing["notices"]
                       if n["notice_id"] in {"commission:10327", "commission:10284"}]

    def discovery(self, body=None, *, existing=None, error=None, timestamp="2026-10-21T15:00:00Z"):
        calls = []
        index = index_html(*[(n["listed_url"], n["title"]) for n in self.notices])
        def fetch(url, method):
            calls.append((url, method))
            if url == INDEX_URL:
                return FetchResult(index.encode(), INDEX_URL, "text/html")
            if error is not None:
                raise error
            notice = next(n for n in self.notices if n["listed_url"] == url)
            document = next(d for d in self.documents if d["notice_id"] == notice["notice_id"])
            if body == "malformed":
                return FetchResult(b"%PDF-broken", document["source_url"], "application/pdf")
            content = document["text"] if body is None else body
            return FetchResult(("<html><body>" + content + "</body></html>").encode(),
                               document["source_url"], "text/html")
        result = discover_registry(copy.deepcopy(self.existing if existing is None else existing),
                                   fetch=fetch, discovered_at=timestamp)
        return result, calls

    def test_both_real_titles_require_inspection_without_asserting_eligibility(self):
        for notice in self.notices:
            result = classify_listing(notice)
            self.assertTrue(result.inspect_document)
            self.assertEqual(result.classification, "ambiguous")
            self.assertFalse(result.strongly_eligible)

    def test_genuine_non_voting_barometers_remain_excluded(self):
        titles = ["Barometre popularite IFOP", "Baromètre stature VERIAN",
                  "Barometre image politique", "Barometre personnalites politiques",
                  "Barometre election image des personnalites", "Barometre confiance",
                  "Barometre approbation", "Barometre president ideal"]
        for title in titles:
            with self.subTest(title=title):
                result = classify_listing({"category": "Pres", "title": title})
                self.assertEqual(result.classification, "excluded_non_voting")
                self.assertFalse(result.inspect_document)

    def test_non_presidential_election_barometer_is_still_excluded(self):
        self.assertFalse(classify_listing({"category": "Mun", "title": "Barometre election"}).inspect_document)

    def test_10242_explicit_iv_marker_continues_to_trigger_inspection(self):
        notice = next(n for n in self.existing["notices"] if n["notice_id"] == "commission:10242")
        result = classify_listing(notice)
        self.assertTrue(result.inspect_document)
        self.assertTrue(result.strongly_eligible)

    def test_original_documents_confirm_the_dated_2027_election_and_actual_rounds(self):
        for document in self.documents:
            eligible, rounds, _ = confirm_document_eligibility(document["text"])
            self.assertTrue(eligible)
            self.assertEqual(rounds, ["first_round", "second_round"]
                             if document["notice_id"] == "commission:10327" else ["first_round"])

    def test_date_question_alone_is_not_candidate_voting_intention_evidence(self):
        for document in self.documents:
            self.assertFalse(confirm_document_eligibility(document["questionnaire_page_text"])[0])
            self.assertFalse(confirm_document_eligibility(document["text"].replace("2027", "2028"))[0])
        self.assertFalse(confirm_document_eligibility("Intentions de vote présidentielle. Budget 2027.")[0])

    def test_dated_phrase_extension_is_limited_to_election_barometer_documents(self):
        text = ("Intentions de vote à la prochaine élection présidentielle qui aura lieu "
                "le 18 avril 2027. Premier tour.")
        self.assertFalse(confirm_document_eligibility(text)[0])
        self.assertTrue(confirm_document_eligibility(
            "Baromètre de l'élection présidentielle. " + text)[0])

    def test_document_lacking_voting_evidence_cannot_become_eligible(self):
        result, _ = self.discovery("Image et popularité des personnalités à la présidentielle 2027.")
        for notice in result.registry["notices"]:
            if notice["notice_id"] in {n["notice_id"] for n in self.notices}:
                self.assertEqual(notice["classification"], "excluded_non_voting")
                self.assertNotIn("coverage", notice)

    def test_fetch_errors_and_malformed_pdf_remain_fail_closed(self):
        for error in (OSError("unavailable"), CommissionNoticeError("invalid evidence")):
            with self.subTest(error=error), self.assertRaises(CommissionNoticeError):
                self.discovery(error=error)
        with self.assertRaisesRegex(CommissionNoticeError, "could not be inspected"):
            self.discovery("malformed")

    def test_previously_excluded_notices_are_reinspected_and_start_unresolved(self):
        # Recreate the historical excluded state explicitly. The production
        # registry now contains reviewed coverage after the classifier cutover.
        excluded = copy.deepcopy(self.existing)
        for notice in excluded["notices"]:
            if notice["notice_id"] in {n["notice_id"] for n in self.notices}:
                notice["classification"] = "excluded_non_voting"
                notice.pop("coverage", None)
        result, calls = self.discovery(existing=excluded)
        for notice in result.registry["notices"]:
            if notice["notice_id"] in {n["notice_id"] for n in self.notices}:
                self.assertIn((notice["listed_url"], "GET"), calls)
                self.assertEqual(notice["classification"], "eligible")
                self.assertEqual(notice["coverage"], {
                    "state": "unresolved", "matched_event_ids": [], "method": "not_yet_reconciled"})
        self.assertEqual(len(calls), 3)

    def test_repeated_discovery_is_identical_and_preserves_other_notice_objects(self):
        first, _ = self.discovery()
        second, _ = self.discovery(existing=first.registry, timestamp="2026-10-22T15:00:00Z")
        self.assertEqual(first.registry, second.registry)
        after = {n["notice_id"]: n for n in first.registry["notices"]}
        for notice in self.existing["notices"]:
            if notice["notice_id"] not in {n["notice_id"] for n in self.notices}:
                self.assertEqual(after[notice["notice_id"]], notice)


class FieldworkExtractionTests(unittest.TestCase):
    def assert_fieldwork(self, text, start, end):
        self.assertEqual(
            extract_official_fieldwork_dates(text),
            {"fieldwork_start": start, "fieldwork_end": end},
        )

    def test_normal_date_range(self):
        self.assert_fieldwork(
            "Enquête réalisée du 9 au 10 juillet 2026 en ligne.",
            "2026-07-09",
            "2026-07-10",
        )

    def test_standalone_methodology_label_ignores_publication_date(self):
        self.assert_fieldwork(
            "Méthodologie. Réalisée du 8 au 10 juillet 2026. "
            "Enquête réalisée pour L'Hémicycle et publiée le 10 juillet 2026.",
            "2026-07-08",
            "2026-07-10",
        )

    def test_accented_french_month(self):
        self.assert_fieldwork(
            "Dates de réalisation : du 18 au 19 août 2026.",
            "2026-08-18",
            "2026-08-19",
        )

    def test_first_day_ordinal(self):
        self.assert_fieldwork(
            "Les interviews ont été réalisées du 1er au 6 février 2026.",
            "2026-02-01",
            "2026-02-06",
        )

    def test_single_day_survey(self):
        self.assert_fieldwork(
            "Enquête réalisée le 22 mars 2026.",
            "2026-03-22",
            "2026-03-22",
        )

    def test_harris_parenthetical_interruption(self):
        self.assert_fieldwork(
            "Enquête réalisée du 7 (après l'annonce des résultats) "
            "au 8 juillet 2026.",
            "2026-07-07",
            "2026-07-08",
        )

    def test_current_terrain_wins_over_unanchored_previous_wave(self):
        self.assert_fieldwork(
            "Rappel : l'enquête précédente couvrait du 2 au 3 juin 2026. "
            "Dates de réalisation du terrain : du 8 au 10 juillet 2026.",
            "2026-07-08",
            "2026-07-10",
        )

    def test_conflicting_contextual_ranges_fail_closed(self):
        self.assertIsNone(
            extract_official_fieldwork_dates(
                "Dates de réalisation : vague A du 8 au 9 juillet 2026, "
                "vague B du 9 au 10 juillet 2026."
            )
        )


class FetchRetryTests(unittest.TestCase):
    class Headers:
        @staticmethod
        def get_content_type():
            return "text/html"

    class Response:
        def __init__(self, content=b"ok", final_url=INDEX_URL):
            self.content = content
            self.final_url = final_url
            self.headers = FetchRetryTests.Headers()

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def geturl(self):
            return self.final_url

        def read(self):
            return self.content

    class SequenceOpener:
        def __init__(self, outcomes):
            self.outcomes = list(outcomes)
            self.calls = 0

        def open(self, request, timeout):
            self.calls += 1
            outcome = self.outcomes.pop(0)

            if isinstance(outcome, BaseException):
                raise outcome

            return outcome

    def test_connection_reset_retries_then_succeeds(self):
        opener = self.SequenceOpener(
            [
                URLError(
                    ConnectionResetError(
                        104,
                        "Connection reset by peer",
                    )
                ),
                self.Response(b"recovered"),
            ]
        )

        with (
            patch(
                "commission_notice_discovery.build_opener",
                return_value=opener,
            ),
            patch(
                "commission_notice_discovery.time.sleep"
            ) as sleeper,
        ):
            result = fetch_official_url(INDEX_URL)

        self.assertEqual(result.content, b"recovered")
        self.assertEqual(opener.calls, 2)
        sleeper.assert_called_once_with(1.0)

    def test_timeout_retries_then_succeeds(self):
        opener = self.SequenceOpener(
            [
                URLError(TimeoutError("timed out")),
                self.Response(),
            ]
        )

        with (
            patch(
                "commission_notice_discovery.build_opener",
                return_value=opener,
            ),
            patch(
                "commission_notice_discovery.time.sleep"
            ) as sleeper,
        ):
            fetch_official_url(INDEX_URL)

        self.assertEqual(opener.calls, 2)
        sleeper.assert_called_once_with(1.0)

    def test_transient_http_status_retries_then_succeeds(self):
        opener = self.SequenceOpener(
            [
                HTTPError(
                    INDEX_URL,
                    503,
                    "Service Unavailable",
                    {},
                    None,
                ),
                self.Response(),
            ]
        )

        with (
            patch(
                "commission_notice_discovery.build_opener",
                return_value=opener,
            ),
            patch(
                "commission_notice_discovery.time.sleep"
            ) as sleeper,
        ):
            fetch_official_url(INDEX_URL)

        self.assertEqual(opener.calls, 2)
        sleeper.assert_called_once_with(1.0)

    def test_repeated_transient_failure_still_fails_closed(self):
        opener = self.SequenceOpener(
            [
                URLError(
                    ConnectionResetError(
                        104,
                        "Connection reset by peer",
                    )
                )
                for _ in range(4)
            ]
        )

        with (
            patch(
                "commission_notice_discovery.build_opener",
                return_value=opener,
            ),
            patch(
                "commission_notice_discovery.time.sleep"
            ) as sleeper,
            self.assertRaises(URLError),
        ):
            fetch_official_url(INDEX_URL)

        self.assertEqual(opener.calls, 4)
        self.assertEqual(
            [call.args[0] for call in sleeper.call_args_list],
            [1.0, 2.0, 4.0],
        )

    def test_permanent_http_error_is_not_retried(self):
        opener = self.SequenceOpener(
            [
                HTTPError(
                    INDEX_URL,
                    404,
                    "Not Found",
                    {},
                    None,
                )
            ]
        )

        with (
            patch(
                "commission_notice_discovery.build_opener",
                return_value=opener,
            ),
            patch(
                "commission_notice_discovery.time.sleep"
            ) as sleeper,
            self.assertRaises(HTTPError),
        ):
            fetch_official_url(INDEX_URL)

        self.assertEqual(opener.calls, 1)
        sleeper.assert_not_called()

    def test_successful_first_request_has_no_retry_delay(self):
        opener = self.SequenceOpener([self.Response()])

        with (
            patch(
                "commission_notice_discovery.build_opener",
                return_value=opener,
            ),
            patch(
                "commission_notice_discovery.time.sleep"
            ) as sleeper,
        ):
            result = fetch_official_url(INDEX_URL)

        self.assertEqual(result.content, b"ok")
        self.assertEqual(opener.calls, 1)
        sleeper.assert_not_called()


class RegistryDiscoveryTests(unittest.TestCase):
    def test_pre_pass_b_registry_validates_without_mutating_legacy_coverage(
        self,
    ):
        payload = load_registry("commission_notice_registry.json")
        relevant = [
            notice
            for notice in payload["notices"]
            if notice["classification"] in {"eligible", "unsupported"}
        ]
        for notice in relevant:
            notice.pop("coverage", None)

        validate_registry(payload)

        self.assertTrue(relevant)
        self.assertTrue(all("coverage" not in notice for notice in relevant))

    def test_malformed_present_coverage_still_fails_registry_validation(self):
        payload = load_registry("commission_notice_registry.json")
        relevant = next(
            notice
            for notice in payload["notices"]
            if notice["classification"] in {"eligible", "unsupported"}
        )
        relevant["coverage"] = {"state": "unresolved"}

        with self.assertRaisesRegex(
            CommissionNoticeError,
            "coverage has an unexpected contract",
        ):
            validate_registry(payload)

    def test_irrelevant_notice_cannot_carry_coverage(self):
        payload = load_registry("commission_notice_registry.json")
        irrelevant = next(
            notice
            for notice in payload["notices"]
            if notice["classification"] not in {"eligible", "unsupported"}
        )
        irrelevant["coverage"] = {
            "state": "unresolved",
            "matched_event_ids": [],
            "method": "not_yet_reconciled",
        }

        with self.assertRaisesRegex(
            CommissionNoticeError,
            "is not relevant and must not have coverage state",
        ):
            validate_registry(payload)

    def setUp(self):
        self.eligible_url = INDEX_URL + "medias/fichiers/add/2228"
        self.excluded_url = INDEX_URL + "medias/fichiers/add/2241"
        self.index = index_html(
            (
                "/notices/medias/fichiers/add/2228",
                "10223 Pres IV TOLUNA HARRIS INTERACTIVE RTL 8 juillet",
            ),
            (
                "/notices/medias/fichiers/add/2241",
                "10233 Pres Barometre stature VERIAN Le Figaro 23 juillet",
            ),
        ).encode()

    def fetch(self, url, method):
        if url == INDEX_URL:
            return FetchResult(self.index, INDEX_URL, "text/html")
        if url == self.eligible_url:
            body = (
                "<html><body>Intentions de vote à l'élection "
                "présidentielle de 2027. Si le 1er tour avait lieu "
                "dimanche, pour qui voteriez-vous ? Enquête réalisée "
                "du 7 au 8 juillet 2026.</body></html>"
            ).encode()
            return FetchResult(
                body,
                "http://www.commission-des-sondages.fr/notices/files/"
                "notices/2026/juillet/10223-pres-iv.pdf",
                "text/html",
            )
        if url == self.excluded_url and method == "HEAD":
            raise OSError("popularity notice is temporarily unavailable")
        raise AssertionError((url, method))

    def test_merge_retains_old_records_and_stable_discovery_timestamp(self):
        old = {
            "notice_id": "commission:10000",
            "listed_date": "2025-12-01",
            "category": "Pres",
            "title": "10000 Pres old retained notice",
            "institute": None,
            "commissioner": None,
            "listed_url": INDEX_URL + "medias/fichiers/add/100",
            "resolved_url": INDEX_URL + "medias/fichiers/add/100",
            "classification": "excluded_non_voting",
            "classification_reason": "previously classified",
            "first_discovered_at": "2026-01-01T00:00:00Z",
            "content_sha256": None,
            "confirmed_rounds": [],
        }
        existing = empty_registry()
        existing["notices"] = [old]

        result = discover_registry(
            existing,
            fetch=self.fetch,
            discovered_at="2026-07-24T12:00:00Z",
        )
        by_id = {
            notice["notice_id"]: notice
            for notice in result.registry["notices"]
        }

        self.assertEqual(
            by_id["commission:10223"]["classification"],
            "eligible",
        )
        self.assertEqual(
            by_id["commission:10223"]["confirmed_rounds"],
            ["first_round"],
        )
        self.assertEqual(
            by_id["commission:10223"]["survey_metadata"],
            {
                "fieldwork_start": "2026-07-07",
                "fieldwork_end": "2026-07-08",
            },
        )
        self.assertEqual(
            by_id["commission:10223"]["first_discovered_at"],
            "2026-07-24T12:00:00Z",
        )
        self.assertEqual(
            by_id["commission:10000"]["first_discovered_at"],
            "2026-01-01T00:00:00Z",
        )
        self.assertEqual(
            by_id["commission:10233"]["classification"],
            "excluded_non_voting",
        )
        self.assertTrue(result.diagnostics)

    def test_ambiguous_fetch_failure_fails_discovery(self):
        ambiguous_index = index_html(
            (
                "/notices/medias/fichiers/add/2231",
                "10226 Pres ELABE 11 juillet",
            )
        ).encode()

        def failing_fetch(url, method):
            if url == INDEX_URL:
                return FetchResult(ambiguous_index, INDEX_URL, "text/html")
            raise OSError("document unavailable")

        with self.assertRaisesRegex(
            CommissionNoticeError,
            "ambiguous notice could not be inspected",
        ):
            discover_registry(empty_registry(), fetch=failing_fetch)

    def test_successful_inspection_removes_stale_conflicting_metadata(self):
        existing = discover_registry(empty_registry(), fetch=self.fetch).registry
        previous = next(
            notice
            for notice in existing["notices"]
            if notice["notice_id"] == "commission:10223"
        )
        self.assertIn("survey_metadata", previous)

        def conflicting_fetch(url, method):
            if url == INDEX_URL:
                return FetchResult(self.index, INDEX_URL, "text/html")
            if url == self.eligible_url:
                body = (
                    "<html><body>Intentions de vote à l'élection "
                    "présidentielle de 2027. Si le 1er tour avait lieu "
                    "dimanche, pour qui voteriez-vous ? "
                    "Dates de réalisation : vague A du 8 au 9 juillet 2026, "
                    "vague B du 9 au 10 juillet 2026.</body></html>"
                ).encode()
                return FetchResult(
                    body,
                    "http://www.commission-des-sondages.fr/notices/files/"
                    "notices/2026/juillet/10223-pres-iv.pdf",
                    "text/html",
                )
            raise AssertionError((url, method))

        refreshed = discover_registry(existing, fetch=conflicting_fetch)
        notice = next(
            notice
            for notice in refreshed.registry["notices"]
            if notice["notice_id"] == "commission:10223"
        )
        self.assertNotIn("survey_metadata", notice)

    def test_existing_eligible_fetch_failure_fails_discovery(self):
        existing = load_registry("commission_notice_registry.json")
        ifop = next(
            notice
            for notice in existing["notices"]
            if notice["notice_id"] == "commission:10211"
        )
        single_index = index_html(
            (ifop["listed_url"], ifop["title"])
        ).encode()

        def failing_fetch(url, method):
            if url == INDEX_URL:
                return FetchResult(single_index, INDEX_URL, "text/html")
            raise OSError("document unavailable")

        with self.assertRaisesRegex(
            CommissionNoticeError,
            "existing eligible notice could not be fetched",
        ):
            discover_registry(existing, fetch=failing_fetch)

    def test_atomic_write_is_idempotent_and_schema_validated(self):
        payload = load_registry("commission_notice_registry.json")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "registry.json"
            self.assertTrue(atomic_write_registry(path, payload))
            first = path.read_bytes()
            self.assertFalse(atomic_write_registry(path, copy.deepcopy(payload)))
            self.assertEqual(path.read_bytes(), first)

        invalid = json.loads(json.dumps(payload))
        invalid["notices"][0]["classification"] = "maybe"
        with self.assertRaisesRegex(CommissionNoticeError, "classification"):
            validate_registry(invalid)


if __name__ == "__main__":
    unittest.main()
