"""Complete original-table comparisons and bounded live Commission reviews."""

import copy
import gzip
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from commission_notice_coverage import (
    BAROMETER_REVIEW, BAROMETER_REVIEW_SHA256,
    load_notice_reconciliation_review, reconcile_commission_notices,
)
from fetch_polls import integrate_french_migration_source
from poll_contract import make_event_id, validate_poll_events
from poll_migration import candidate_identity, parse_french_frozen_fixture, reviewed_candidate_name
from reviewed_commission_coverage import (
    NOTICE_IDS, _notice_matches, admit_batch2_configurations, load_batch2_review,
    reconcile_batch2_notice_coverage,
)


ROOT = Path(__file__).parent
FIXTURES = ROOT / "test_fixtures/fr27_polling"
BLOCKED = {"commission:10264", "commission:10260", "commission:10205"}
# Independently captured from unmodified origin/main before adding the identity.
FROZEN_EXTRACTION_DIGESTS = {
    "fr_mediawiki_238906992.json": "8de9a8b4342e29f8d8d671491bb5bb2c992605f89f399295aefb237800d89f91",
    "fr_mediawiki_239248634.json": "c39b5df75ac394c628f1af8fcd19c038bfc90f5fe2afbefe66e1cca1d9a2e5bd",
    "fr_mediawiki_239255702.json": "6aefdef1c506475660dffbc4e7481f65454257ca241b6f6cd9761228f3a6ff31",
    "fr_mediawiki_239587014.json": "89f355217c0bf1019ace496535aaa9e7aab057dc99320f9a726dafb5c2365f8e",
    "fr_mediawiki_240128358.json": "e09d3a37a790083a247121f984626183a114ab485ad222e0398e8cd70d0a79b4",
    "fr_mediawiki_240131611.json": "2c0a4d98fd3227b8a997b422c77253a8977c97be4eb0d2dcc439d6267089cc76",
    "fr_mediawiki_240287946.json": "91dde20324c166b3aefa719a6fdb822303b3aaf3c4b1a6192065c215cae22f68",
    "fr_mediawiki_240408882.json": "1cf44374cd70c3d3f640438f9d3397c3602c19b1c3ff97e2974dc5e9d33ec670",
    "fr_mediawiki_240418689.json": "42852c29c96d35f7a4102661acc73eab179267cd7b20803d7fab51e71998c665",
    "fr_mediawiki_240485606.json": "85a25b461ce1355e3172651b44a1349627a8f12b0ea902b18cf2096e6ce93eb9",
    "fr_mediawiki_240490172.json.gz": "149ef15e6e602f9800fb766d0706e5da80825a61ddb9d624ebfc28bd5cb38368",
    "fr_mediawiki_240498648.json.gz": "55a7fa5bca8aa1c3eb388c0b8ccee98c7dd609c1bee8de63c1a5c7f264f17ddb",
    "fr_mediawiki_240522402.json.gz": "f8eb6bd39e4718332bd63ed5a58a1c42c579c6d5ac8f418747b5dbf6217e60e0",
    "fr_mediawiki_240562307.json.gz": "f61126b093229d94edf730eda22a2dbcf723a289acfca923bdad53b99eadc811",
}


def digest(value):
    return hashlib.sha256(json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    ).encode()).hexdigest()


def fixture(name):
    path = FIXTURES / name
    return json.loads(gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes())


def official_scores(candidates):
    return {c["name"]: float(c["published_score"].rstrip("%").replace(",", ".")) for c in candidates}


def event_scores(event):
    return {reviewed_candidate_name(c["name"]): c["score"] for c in event["candidates"]}


class CommissionCoverageBatch2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = gzip.decompress((FIXTURES / "batch2_pre_review_335_102.json.gz").read_bytes())
        if hashlib.sha256(raw).hexdigest() != "edd1c15a32fc5350ed6b035546c495fd1fa3b37aebd78dda1e5ead3fdd1d1a3b":
            raise AssertionError("Batch 2 historical baseline changed")
        cls.before = json.loads(raw)
        cls.tables = fixture("batch2_original_tables.json")
        if digest(cls.tables) != "d3284beeb5b3cea6c0d0aa28d22113f68c5a2d194838a0ca05c048e425fd0010":
            raise AssertionError("Batch 2 original-table transcription changed")
        cls.review = load_batch2_review()
        cls.first, cls.admission_report = admit_batch2_configurations(
            cls.before["first_round"], cls.before["commission_registry"],
        )
        cls.second = cls.before["second_round"]

    def coverage(self, events=None, registry=None):
        notices = copy.deepcopy(self.before["commission_registry"] if registry is None else registry)
        reconcile_batch2_notice_coverage(notices, self.first + self.second if events is None else events)
        return {n["notice_id"]: n for n in notices["notices"]}

    def test_complete_audit_has_all_79_current_configurations_and_twelve_original_hashes(self):
        self.assertEqual(len(self.tables["notices"]), 12)
        self.assertEqual(sum(len(n["configurations"]) for n in self.tables["notices"]), 79)
        before = {n["notice_id"]: n for n in self.before["commission_registry"]["notices"]}
        for notice in self.tables["notices"]:
            self.assertEqual(notice["content_sha256"], before[notice["notice_id"]]["content_sha256"])
            self.assertTrue(all(c["pdf_page"] > 0 for c in notice["configurations"]))

    def test_all_reconciled_tables_match_exact_original_publication_values(self):
        records = {r["notice_identity"]["notice_id"]: r for r in self.review["notice_reviews"]}
        count = 0
        for notice in self.tables["notices"]:
            if notice["notice_id"] in BLOCKED:
                continue
            events = records[notice["notice_id"]]["published_events"]
            for table in notice["configurations"]:
                candidates = table.get("original_public_report", table)["candidates"]
                matches = [e for e in events if e["round"] == table["round"]
                           and event_scores(e) == official_scores(candidates)]
                self.assertEqual(len(matches), 1, (notice["notice_id"], table["configuration"]))
                self.assertEqual(table["published_event_ids_before"], [matches[0]["event_id"]])
                count += 1
        self.assertEqual(count, 70)

    def test_only_two_numeric_opinionway_tables_are_admitted_with_exact_ids(self):
        self.assertEqual((len(self.first), len(self.second)), (337, 102))
        self.assertEqual(self.admission_report["admitted"], 2)
        self.assertCountEqual([d["canonical_event"]["event_id"] for d in self.review["admissions"]], [
            "34b67c973777cf14f9c19068b4642d119367e3312053f442ba16e9612c051cac",
            "547d14cf13fb2f407e743b91f6347dad9c0a3db48e750b380bdfc27b8fede2cd",
        ])
        notice = next(n for n in self.tables["notices"] if n["notice_id"] == "commission:10260")
        for decision, table in zip(self.review["admissions"], notice["configurations"][:2]):
            event = decision["canonical_event"]
            self.assertIsNone(decision["previous_event"])
            self.assertEqual(event_scores(event), official_scores(table["candidates"]))
            self.assertEqual(event["reported_total"], 100)
            self.assertNotIn("supersedes_event_id", event)
            self.assertNotIn("official_notice_id", event)  # No parser claim.
            self.assertEqual((event["sample_size"], event["sample_scope"]), (935, "registered_voters"))
            self.assertIsNone(event["publication_date"])  # Listing date is not an asserted publication date.

    def test_all_437_historical_objects_and_all_batch1_lineage_are_unchanged(self):
        after = {e["event_id"]: e for e in self.first + self.second}
        old = self.before["first_round"] + self.before["second_round"]
        self.assertEqual(len(old), 437)
        for event in old:
            self.assertEqual(after[event["event_id"]], event)
        self.assertEqual(len(after), 439)
        from reviewed_polling_accuracy import load_batch1_review
        for decision in load_batch1_review()["decisions"]:
            self.assertEqual(after[decision["canonical_event"]["event_id"]], decision["canonical_event"])

    def test_harris_surveys_are_complete_aliases_and_cannot_be_admitted_again(self):
        expected = {"commission:10305": (5, 2), "commission:10277": (5, 2), "commission:10263": (5, 3)}
        for record in self.review["notice_reviews"]:
            notice_id = record["notice_identity"]["notice_id"]
            if notice_id in expected:
                events = record["published_events"]
                self.assertEqual(tuple(sum(e["round"] == r for e in events) for r in ("first_round", "second_round")), expected[notice_id])
                self.assertTrue(all(e["pollster"] == "Harris" for e in events))
        self.assertTrue(all(d["notice_id"] == "commission:10260" for d in self.review["admissions"]))

    def test_cluster_paired_precision_evidence_preserves_every_legacy_object(self):
        for notice in self.tables["notices"]:
            if notice["notice_id"] not in {"commission:10273", "commission:10251"}:
                continue
            self.assertEqual(len(notice["additional_primary_evidence"]["sha256"]), 64)
            for table in notice["configurations"]:
                self.assertNotEqual(official_scores(table["candidates"]), official_scores(table["original_public_report"]["candidates"]))
            record = next(r for r in self.review["notice_reviews"] if r["notice_identity"]["notice_id"] == notice["notice_id"])
            original = {e["event_id"]: e for e in self.before["first_round"]}
            self.assertTrue(all(e == original[e["event_id"]] for e in record["published_events"]))

    def test_all_nine_reconciliations_require_complete_first_and_second_round_collections(self):
        result = self.coverage()
        for record in self.review["notice_reviews"]:
            notice_id = record["notice_identity"]["notice_id"]
            coverage = result[notice_id]["coverage"]
            self.assertEqual(coverage["state"], record["outcome"])
            if notice_id not in BLOCKED:
                self.assertEqual(coverage["matched_event_ids"], [e["event_id"] for e in record["published_events"]])
        self.assertEqual(sum(result[n]["coverage"]["state"] == "reconciled" for n in NOTICE_IDS), 9)

    def test_all_other_notice_objects_including_10324_remain_exactly_unchanged(self):
        result = self.coverage()
        for notice in self.before["commission_registry"]["notices"]:
            if notice["notice_id"] not in NOTICE_IDS:
                self.assertEqual(result[notice["notice_id"]], notice)

    def test_bounded_scores_are_literal_and_never_numeric_admissions(self):
        bounded = [(n["notice_id"], c) for n in self.tables["notices"] for c in n["configurations"]
                   if any(v["published_score"].startswith("<") for v in c["candidates"])]
        self.assertEqual(len(bounded), 2)
        self.assertEqual(sum(v["published_score"].startswith("<") for _, c in bounded for v in c["candidates"]), 3)
        for notice_id, table in bounded:
            self.assertEqual(table["published_event_ids_before"], [])
            self.assertEqual(self.coverage()[notice_id]["coverage"]["state"], "unresolved")
        for decision in self.review["admissions"]:
            event = copy.deepcopy(decision["canonical_event"])
            event["candidates"][0]["score"] = "<1%"
            with self.assertRaisesRegex(ValueError, "numeric"):
                validate_poll_events([event])

    def test_composite_rn_option_is_not_relabelled_as_bardella(self):
        table = next(n for n in self.tables["notices"] if n["notice_id"] == "commission:10205")
        self.assertTrue(all(any(c["name"] == "Le candidat du RN, Marine Le Pen ou Jordan Bardella" for c in t["candidates"]) for t in table["configurations"]))
        self.assertTrue(all(not t["published_event_ids_before"] for t in table["configurations"]))
        coverage = self.coverage()["commission:10205"]["coverage"]
        self.assertEqual(coverage["method"], "reviewed_composite_candidate_identity_conflict")
        self.assertEqual(coverage["matched_event_ids"], [])

    def test_partial_10260_stays_unresolved_even_when_ordinary_coverage_accepts_two_tables(self):
        registry = copy.deepcopy(self.before["commission_registry"])
        reconcile_commission_notices(registry, self.first)
        notice = next(n for n in registry["notices"] if n["notice_id"] == "commission:10260")
        self.assertEqual(notice["coverage"]["state"], "reconciled")
        reconcile_batch2_notice_coverage(registry, self.first + self.second)
        self.assertEqual(notice["coverage"]["state"], "unresolved")
        self.assertEqual(notice["coverage"]["method"], "reviewed_incomplete_bounded_score_configuration")

    def test_repeat_admission_and_coverage_are_identical_without_mutating_inputs(self):
        first, registry = copy.deepcopy(self.first), copy.deepcopy(self.before["commission_registry"])
        repeated, report = admit_batch2_configurations(first, registry)
        self.assertEqual(repeated, self.first)
        self.assertEqual(report["already_applied"], 2)
        self.assertEqual(report["admitted"], 0)
        self.assertEqual(first, self.first)
        self.assertEqual(registry, self.before["commission_registry"])
        reconcile_batch2_notice_coverage(registry, first + self.second)
        before = copy.deepcopy(registry)
        reconcile_batch2_notice_coverage(registry, first + self.second)
        self.assertEqual(registry, before)

    def test_changed_canonical_objects_and_alternative_id_duplicates_fail_closed(self):
        for operation in ("score", "sample", "scope", "provenance", "lineage", "duplicate"):
            events = copy.deepcopy(self.first)
            event = next(e for e in events if e.get("reviewed_correction_id") == "FR27-B2-10260-H1")
            if operation == "score": event["candidates"][0]["score"] += .1; event["reported_total"] += .1
            if operation == "sample": event["sample_size"] = 1001
            if operation == "scope": event["sample_scope"] = "reported"
            if operation == "provenance": event["commissioner"] = "another buyer"
            if operation == "lineage": event["reviewed_notice_page"] = 14
            if operation == "duplicate":
                extra = copy.deepcopy(event)
                extra["source_url"] = "https://example.test/duplicate"
                extra["event_id"] = make_event_id(extra["pollster"], extra["fieldwork_start"], extra["fieldwork_end"], extra["hypothesis"], extra["source_url"])
                events.append(extra)
            with self.subTest(operation=operation), self.assertRaises(ValueError):
                admit_batch2_configurations(events, self.before["commission_registry"])

    def test_future_discovery_identity_cannot_create_a_second_configuration(self):
        events = copy.deepcopy(self.before["first_round"])
        incoming = copy.deepcopy(self.review["admissions"][0]["canonical_event"])
        incoming["hypothesis"] = "French source — discovered elsewhere"
        incoming["event_id"] = make_event_id(incoming["pollster"], incoming["fieldwork_start"], incoming["fieldwork_end"], incoming["hypothesis"], incoming["source_url"])
        events.append(incoming)
        with self.assertRaisesRegex(ValueError, "identity collision"):
            admit_batch2_configurations(events, self.before["commission_registry"])

    def test_admission_requires_exact_notice_evidence(self):
        for operation in ("missing", "duplicate", "hash", "url", "dates"):
            registry = copy.deepcopy(self.before["commission_registry"])
            notice = next(n for n in registry["notices"] if n["notice_id"] == "commission:10260")
            if operation == "missing": registry["notices"].remove(notice)
            if operation == "duplicate": registry["notices"].append(copy.deepcopy(notice))
            if operation == "hash": notice["content_sha256"] = "0" * 64
            if operation == "url": notice["resolved_url"] += "?different"
            if operation == "dates": notice["survey_metadata"]["fieldwork_end"] = "2026-09-11"
            with self.subTest(operation=operation), self.assertRaisesRegex(ValueError, "notice"):
                admit_batch2_configurations(self.before["first_round"], registry)

    def test_every_notice_identity_change_fails_closed_without_affecting_other_records(self):
        changes = {"content_sha256": "0" * 64, "resolved_url": "https://example.test/unreviewed.pdf",
                   "institute": "Another institute", "listed_date": "2026-10-21", "title": "different",
                   "commissioner": "unreviewed", "listed_url": "https://example.test/notice",
                   "confirmed_rounds": [], "survey_metadata": {"fieldwork_start": "2026-01-01", "fieldwork_end": "2026-01-02"}}
        for notice_id in NOTICE_IDS - BLOCKED:
            for field, value in changes.items():
                registry = copy.deepcopy(self.before["commission_registry"])
                notice = next(n for n in registry["notices"] if n["notice_id"] == notice_id)
                notice[field] = value
                with self.subTest(notice_id=notice_id, field=field):
                    result = self.coverage(registry=registry)
                    self.assertEqual(result[notice_id]["coverage"]["state"], "unresolved")
                    self.assertEqual(result[notice_id]["coverage"]["matched_event_ids"], [])

    def test_missing_changed_duplicate_extra_and_wrong_round_objects_cannot_resolve(self):
        for notice_id in NOTICE_IDS - BLOCKED:
            record = next(r for r in self.review["notice_reviews"] if r["notice_identity"]["notice_id"] == notice_id)
            event_id = record["published_events"][0]["event_id"]
            for operation in ("missing", "score", "sample", "source", "duplicate", "extra", "round", "dates"):
                events = copy.deepcopy(self.first + self.second)
                event = next(e for e in events if e["event_id"] == event_id)
                if operation == "missing": events.remove(event)
                if operation == "score": event["candidates"][0]["score"] += .1
                if operation == "sample": event["sample_size"] += 1
                if operation == "source": event["source_url"] = "https://example.test/another"
                if operation == "duplicate": events.append(copy.deepcopy(event))
                if operation == "extra": events.append({**copy.deepcopy(event), "event_id": "f" * 64})
                if operation == "round": event["round"] = "unreviewed_round"
                if operation == "dates": event["fieldwork_end"] = "2026-10-21"
                with self.subTest(notice_id=notice_id, operation=operation):
                    self.assertEqual(self.coverage(events=events)[notice_id]["coverage"]["state"], "unresolved")

    def test_round_one_alone_is_insufficient_for_surveys_with_runoffs(self):
        result = self.coverage(events=self.first)
        for notice_id in ("commission:10305", "commission:10277", "commission:10263", "commission:10323", "commission:10270", "commission:10242"):
            self.assertEqual(result[notice_id]["coverage"]["state"], "unresolved")

    def test_duplicate_or_reclassified_reviewed_notices_stop(self):
        for operation in ("duplicate", "irrelevant"):
            registry = copy.deepcopy(self.before["commission_registry"])
            notice = next(n for n in registry["notices"] if n["notice_id"] == "commission:10305")
            if operation == "duplicate": registry["notices"].append(copy.deepcopy(notice))
            else: notice["classification"] = "irrelevant"
            with self.subTest(operation=operation), self.assertRaises(ValueError):
                reconcile_batch2_notice_coverage(registry, self.first + self.second)

    def test_unreviewed_notice_identity_is_never_authorized(self):
        notice = copy.deepcopy(next(n for n in self.before["commission_registry"]["notices"] if n["notice_id"] == "commission:10305"))
        notice["notice_id"] = "commission:99999"
        registry = {"notices": [notice]}
        before = copy.deepcopy(registry)
        reconcile_batch2_notice_coverage(registry, self.first + self.second)
        self.assertEqual(registry, before)

    def test_reviewed_bundle_changes_require_a_new_explicit_decision(self):
        for field in ("admissions", "notice_reviews"):
            value = copy.deepcopy(self.review)
            value[field].pop()
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "changed.json"
                path.write_text(json.dumps(value), encoding="utf-8")
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, "explicit review"):
                    load_batch2_review(path)

    def test_candidate_identity_does_not_change_any_of_fourteen_frozen_extractions(self):
        self.assertEqual(candidate_identity("Karim Bouamrane"), "karim-bouamrane")
        for name, expected in FROZEN_EXTRACTION_DIGESTS.items():
            parsed = fixture(name)
            parsed = parsed.get("parse", parsed)
            result = parse_french_frozen_fixture(parsed, allow_reviewed_polony=parsed["revid"] >= 240562307)
            with self.subTest(name=name):
                self.assertEqual(digest(result), expected)

    def test_current_and_older_wikipedia_ingestion_preserve_all_events_and_admissions(self):
        from reviewed_composite_rn import load_composite_review

        # The separate 10205 review supersedes three historical objects after
        # Batch 2. Every other object and both Batch 2 admissions stay exact.
        decisions = load_composite_review()["decisions"]
        superseded = {d["previous_event"]["event_id"] for d in decisions}
        expected = {e["event_id"]: e for e in self.first if e["event_id"] not in superseded}
        expected.update({d["canonical_event"]["event_id"]: d["canonical_event"] for d in decisions})
        first, second = self.first, self.second
        for name in ("fr_mediawiki_240570516.json.gz", "fr_mediawiki_240569682.json.gz", "fr_mediawiki_240562307.json.gz", "fr_mediawiki_240522402.json.gz"):
            parsed = fixture(name)
            migrated, runoff, report, _ = integrate_french_migration_source(
                parsed, first, second,
                [e for e in self.before["first_round"] if e.get("official_notice_id")],
                retain_published_history=True,
            )
            after, admissions = admit_batch2_configurations(migrated, self.before["commission_registry"])
            self.assertEqual({e["event_id"]: e for e in after}, expected)
            self.assertEqual(runoff, second)
            self.assertEqual(admissions["already_applied"], 2)
            self.assertEqual(report["unexplained_historical_losses"], 0)
            self.assertEqual(report["polling_accuracy_batch1"]["already_applied"], 9)
            first = after

    def test_10327_review_changes_only_eight_exact_source_variants(self):
        from reviewed_polling_accuracy import load_batch1_review

        review = copy.deepcopy(load_batch1_review())
        refresh, = review.pop("source_refresh_reviews")
        self.assertEqual(refresh["review_id"], "FR27-B2-IFOP-SOURCE-10327")
        self.assertEqual(refresh["content_sha256"], "39b82377458a44db5c7de3ad95ca4f7938f87dd791163083206538c32795fac5")
        self.assertEqual(refresh["methodology_pdf_page"], 2)
        self.assertEqual({r["pdf_page"] for r in refresh["representations"]}, {13, 16, 17, 18, 19, 20, 21})
        self.assertEqual(len(refresh["representations"]), 8)
        for representation in reversed(refresh["representations"]):
            decision = next(d for d in review["decisions"] if d["decision_id"] == representation["decision_id"])
            self.assertEqual(decision["source_variants"].pop(), representation["incoming_variant"])
            self.assertEqual(decision["canonical_event"]["event_id"], representation["canonical_event_id"])
        # Exact original registry, including every canonical/predecessor object,
        # previous source variant, evidence and 10324 coverage review.
        self.assertEqual(digest(review), "ecce41bfd0ff61dc30fd8003c8fea2ae5fc43e21743922f735b2b3eda4db207b")

    def test_10327_exact_variants_do_not_allow_other_source_or_factual_drift(self):
        from rehearse_fr_poll_migration import _assert_production_source_structure
        from reviewed_polling_accuracy import reconcile_batch1_accuracy

        from reviewed_polling_accuracy import load_batch1_review
        refresh, = load_batch1_review()["source_refresh_reviews"]
        for representation in refresh["representations"]:
            revision = representation.get("discovery_revision", refresh["discovery_revision"])
            parsed = fixture(f"fr_mediawiki_{revision}.json.gz")
            rows = _assert_production_source_structure(parsed)
            for field in ("source_url", "score", "sample_size", "sample_scope"):
                changed = copy.deepcopy(rows)
                row = next(r for values in (changed["first_round"], changed["second_round"])
                           for r in values if r["source_locator"] == representation["source_locator"])
                if field == "source_url": row[field] += "?unreviewed=1"
                elif field == "score": row["candidates"][0]["score"] += .125
                elif field == "sample_size": row[field] += 1
                else: row[field] = "registered_voters"
                with self.subTest(locator=row["source_locator"], field=field):
                    with self.assertRaisesRegex(ValueError, "reviewed source facts/provenance changed"):
                        reconcile_batch1_accuracy(changed, parsed["revid"], self.first, self.second,
                                                  retain_published_history=True)

    def test_extraction_loss_guard_still_runs_before_official_admissions(self):
        from rehearse_fr_poll_migration import SourceDriftError
        parsed = fixture("fr_mediawiki_240562307.json.gz")
        rows = parse_french_frozen_fixture(parsed, allow_reviewed_polony=True)
        rows["first_round"] = rows["first_round"][:50]
        with patch("rehearse_fr_poll_migration._assert_production_source_structure", return_value=rows):
            with self.assertRaises(SourceDriftError):
                integrate_french_migration_source(parsed, self.first, self.second, [], retain_published_history=True)

    def test_only_live_french_cli_applies_later_review(self):
        source = (ROOT / "fetch_polls.py").read_text(encoding="utf-8")
        self.assertIn('if not args.french_fixture:\n                from reviewed_commission_coverage import admit_batch2_configurations', source)
        self.assertIn('if args.wikipedia_source == "french" and not args.french_fixture:', source)
        for decision in self.review["admissions"]:
            self.assertFalse({"candidacy_status", "declared", "status"} & set(decision["canonical_event"]))


class Batch2RelocatedIdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.historical = fixture("batch2_pre_review_335_102.json.gz")
        cls.live = fixture("batch2_relocated_identities.json")
        if digest(cls.live) != "eef6ed91ca4b73d39f401d5aabfffcf472195819fc74ae4ed55d1a81ad00ffc7":
            raise AssertionError("Authenticated Batch 2 discovery snapshot changed")
        cls.identities = {
            record["notice_identity"]["notice_id"]: record["notice_identity"]
            for record in load_batch2_review()["notice_reviews"]
        }

    def registry(self, relocated=False):
        registry = copy.deepcopy(self.historical["commission_registry"])
        if relocated:
            for notice in registry["notices"]:
                notice.update(self.live.get(notice["notice_id"], {}))
        return registry

    def test_all_twelve_relocated_notices_preserve_admissions_and_coverage(self):
        self.assertEqual(set(self.live), NOTICE_IDS)
        def run(registry):
            original = self.historical["first_round"]
            first, report = admit_batch2_configurations(original, registry)
            by_id = {event["event_id"]: event for event in first}
            self.assertEqual([by_id[e["event_id"]] for e in original], original)
            self.assertEqual((report["admitted"], report["already_applied"]), (2, 0))
            replay, report = admit_batch2_configurations(first, registry)
            self.assertEqual(replay, first)
            self.assertEqual((report["admitted"], report["already_applied"]), (0, 2))
            reconcile_batch2_notice_coverage(registry, first + self.historical["second_round"])
            return first, {n["notice_id"]: n["coverage"] for n in registry["notices"]
                           if n["notice_id"] in NOTICE_IDS}

        first, historical = run(self.registry())
        self.assertEqual(run(self.registry(relocated=True)), (first, historical))
        self.assertEqual(sum(c["state"] == "reconciled" for c in historical.values()), 9)
        review = next(r for r in load_notice_reconciliation_review()["notices"]
                      if r["notice_id"] == "commission:10323")
        registry = self.registry()
        notice = next(n for n in registry["notices"] if n["notice_id"] == "commission:10323")
        replacement = review["notice_identity"]
        notice.update({k: v for k, v in replacement.items() if k != "resolved_urls"},
                      resolved_url=replacement["resolved_urls"][0])
        self.assertEqual(run(registry), (first, historical))

    def test_10260_add_listing_requires_the_pinned_pdf_and_preserves_both_objects(self):
        notice_id = "commission:10260"
        identity = self.identities[notice_id]
        source = self.live[notice_id]
        new_listing = "https://www.commission-des-sondages.fr/medias/fichiers/add/2273"
        fresh = {**source, "listed_url": new_listing}
        registry = self.registry(relocated=True)
        notice = next(n for n in registry["notices"] if n["notice_id"] == notice_id)
        notice["listed_url"] = new_listing
        expected, _ = admit_batch2_configurations(
            self.historical["first_round"], self.registry(relocated=True),
        )
        actual, report = admit_batch2_configurations(self.historical["first_round"], registry)
        self.assertEqual(actual, expected)
        self.assertEqual(report["admitted"], 2)
        self.assertEqual(admit_batch2_configurations(actual, registry)[0], expected)
        self.assertEqual(notice["listed_url"], new_listing)
        for field, value in (
            ("listed_url", new_listing + "?unreviewed"),
            ("listed_url", new_listing[:-1] + "4"),
            ("resolved_url", identity["resolved_urls"][0]),
            ("resolved_url", self.live["commission:10205"]["resolved_url"]),
            ("content_sha256", "0" * 64),
            ("notice_id", "commission:10264"),
            ("survey_metadata", {"fieldwork_start": "2026-01-01"}),
        ):
            with self.subTest(field=field, value=value):
                self.assertFalse(_notice_matches({**fresh, field: value}, identity))

    def test_batch2_add_listings_keep_exact_coverage_and_require_complete_events(self):
        listing_ids = {
            "commission:10242": 2250,
            "commission:10250": 2262,
            "commission:10251": 2263,
            "commission:10263": 2276,
            "commission:10270": 2293,
            "commission:10273": 2286,
            "commission:10277": 2290,
            "commission:10305": 2321,
            "commission:10323": 2346,
        }
        registry = self.registry(relocated=True)
        first, _ = admit_batch2_configurations(self.historical["first_round"], registry)
        events = first + self.historical["second_round"]
        for notice_id, listing_id in listing_ids.items():
            with self.subTest(notice_id=notice_id):
                old = copy.deepcopy(next(n for n in registry["notices"] if n["notice_id"] == notice_id))
                reconcile_batch2_notice_coverage({"notices": [old]}, events)
                expected = old["coverage"]
                self.assertEqual(expected["state"], "reconciled")
                url = f"https://www.commission-des-sondages.fr/medias/fichiers/add/{listing_id}"
                moved = {**old, "listed_url": url}
                reconcile_batch2_notice_coverage({"notices": [moved]}, events)
                self.assertEqual(moved["coverage"], expected)
                self.assertEqual(moved["listed_url"], url)
                missing = [e for e in events if e["event_id"] != expected["matched_event_ids"][0]]
                reconcile_batch2_notice_coverage({"notices": [moved]}, missing)
                self.assertEqual(moved["coverage"]["method"], "reviewed_notice_incomplete_or_changed_configurations")
                for change in (
                    {"listed_url": url.rsplit("/", 1)[0] + "/2273"},
                    {"resolved_url": self.live["commission:10260"]["resolved_url"]},
                    {"content_sha256": "0" * 64},
                    {"title": "Unreviewed title"},
                    {"survey_metadata": {"fieldwork_start": "2026-01-01", "fieldwork_end": "2026-01-02"}},
                ):
                    with self.subTest(change=change):
                        altered = {**moved, **change}
                        reconcile_batch2_notice_coverage({"notices": [altered]}, events)
                        self.assertEqual(altered["coverage"]["method"], "reviewed_notice_identity_mismatch")
                        self.assertEqual(altered["coverage"]["matched_event_ids"], [])

        bounded = "commission:10264"
        moved_bounded = {
            **self.live[bounded],
            "classification": "unsupported",
            "listed_url": "https://www.commission-des-sondages.fr/medias/fichiers/add/2277",
        }
        reconcile_batch2_notice_coverage({"notices": [moved_bounded]}, events)
        self.assertEqual(moved_bounded["coverage"], {
            "state": "unresolved",
            "method": "reviewed_unrepresentable_bounded_score",
            "matched_event_ids": [],
        })
        for change in (
            {"listed_url": moved_bounded["listed_url"][:-1] + "8"},
            {"resolved_url": self.live["commission:10260"]["resolved_url"]},
            {"content_sha256": "0" * 64},
            {"title": "Unreviewed title"},
        ):
            with self.subTest(notice_id=bounded, change=change):
                self.assertFalse(_notice_matches({**moved_bounded, **change}, self.identities[bounded]))

    def test_relocated_identity_rejects_unreviewed_pairs_digests_and_metadata(self):
        for notice_id, notice in self.live.items():
            identity = self.identities[notice_id]
            self.assertTrue(_notice_matches(notice, identity))
            other = next(n for k, n in self.live.items() if k != notice_id)
            changes = {
                "listed_url": identity["listed_url"],
                "resolved_url": identity["resolved_urls"][0],
                "content_sha256": "0" * 64,
                "title": "Unreviewed",
                "survey_metadata": {"fieldwork_start": "2026-01-01", "fieldwork_end": "2026-01-02"},
            }
            for field, wrong in changes.items():
                with self.subTest(notice_id=notice_id, field=field):
                    self.assertFalse(_notice_matches({**notice, field: wrong}, identity))
            with self.subTest(notice_id=notice_id, case="cross-notice URLs"):
                self.assertFalse(_notice_matches({
                    **notice, "listed_url": other["listed_url"], "resolved_url": other["resolved_url"],
                }, identity))
        yougov = "commission:10323"
        self.assertFalse(_notice_matches({
            **self.live[yougov], "content_sha256": self.identities[yougov]["content_sha256"],
        }, self.identities[yougov]))
        opinionway = "commission:10205"
        self.assertFalse(_notice_matches({**self.live[opinionway], "survey_metadata": None},
                                         self.identities[opinionway]))

    def test_10205_composite_coverage_requires_exact_live_identity_and_objects(self):
        from reviewed_composite_rn import load_composite_review, reconcile_composite_notice_coverage

        notice_id = "commission:10205"
        record = load_composite_review()
        events = [d["canonical_event"] for d in record["decisions"]]
        original = next(n for n in self.registry()["notices"] if n["notice_id"] == notice_id)
        live = {**original, **self.live[notice_id]}
        historical_enriched = {**original, "survey_metadata": live["survey_metadata"]}
        live_add = {**live, "listed_url": "https://www.commission-des-sondages.fr/medias/fichiers/add/2210"}
        for notice in (original, historical_enriched, live, live_add):
            registry = {"notices": [copy.deepcopy(notice)]}
            reconcile_composite_notice_coverage(registry, events)
            outcome = registry["notices"][0]["coverage"]
            self.assertEqual(outcome["state"], "reconciled")
            self.assertEqual(set(outcome["matched_event_ids"]), {e["event_id"] for e in events})
        registry = {"notices": [{**live_add, "survey_metadata": None}]}
        reconcile_composite_notice_coverage(registry, events)
        self.assertEqual(registry["notices"][0]["coverage"]["method"],
                         "reviewed_10205_notice_identity_mismatch")
        registry = {"notices": [copy.deepcopy(live_add)]}
        reconcile_composite_notice_coverage(registry, events[1:])
        self.assertEqual(registry["notices"][0]["coverage"]["method"],
                         "reviewed_10205_incomplete_or_changed_configurations")


class OtherReviewedRelocationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from reviewed_polling_accuracy import load_batch1_review

        cls.live = fixture("reviewed_coverage_relocated_identities.json")
        if digest(cls.live) != "5c86e1f0addb5294e77b81d6741583a550cbf0bcdb0fba25112308b557df6d4d":
            raise AssertionError("Authenticated reviewed coverage discovery snapshot changed")
        historic = fixture("batch2_pre_review_335_102.json.gz")
        archived_events = historic["first_round"] + historic["second_round"]
        barometers = json.loads(BAROMETER_REVIEW.read_bytes())
        if digest(barometers) != BAROMETER_REVIEW_SHA256:
            raise AssertionError("Historical barometer evidence changed")
        cls.events = {
            r["notice_id"]: [e for e in archived_events if e["event_id"] in r["published_event_ids"]]
            for r in barometers["notices"]
        }
        reconciliation = [r for r in load_notice_reconciliation_review()["notices"]
                          if r["notice_id"] in {"commission:10332", "commission:10319"}]
        cls.events.update({r["notice_id"]: r.get("published_events", []) for r in reconciliation})
        cls.historical = {
            identity["notice_id"]: {
                **cls.live[identity["notice_id"]],
                **{k: v for k, v in identity.items() if k != "resolved_urls"},
                "resolved_url": identity["resolved_urls"][0],
            }
            for identity in (r["notice_identity"] for r in barometers["notices"] + reconciliation)
        }
        batch1 = load_batch1_review()["notice_coverage_reviews"][0]
        cls.events["commission:10324"] = batch1["configurations"]
        cls.historical["commission:10324"] = {
            **cls.live["commission:10324"],
            "listed_url": "https://www.commission-des-sondages.fr/notices/medias/fichiers/add/2339",
            "resolved_url": batch1["notice_identity"]["resolved_urls"][0],
        }
        cls.expected = {
            "commission:10284": "reviewed_barometer_complete_configurations",
            "commission:10327": "reviewed_barometer_unresolved_literal_score",
            "commission:10332": "reviewed_10332_complete_configurations",
            "commission:10319": "reviewed_cnews_incomplete_bounded_first_round",
            "commission:10324": "reviewed_notice_complete_configurations",
        }

    def coverage_for(self, notice, events=None):
        from reviewed_polling_accuracy import reconcile_batch1_notice_coverage

        events = self.events[notice["notice_id"]] if events is None else events
        registry = {"notices": [copy.deepcopy(notice)]}
        if notice["notice_id"] == "commission:10324":
            reconcile_batch1_notice_coverage(registry, events)
        else:
            reconcile_commission_notices(registry, events, reviewed_events=events)
        return registry["notices"][0]["coverage"]

    def test_five_current_url_pairs_preserve_historical_coverage_and_reasons(self):
        self.assertEqual(set(self.live), set(self.expected))
        for notice_id, method in self.expected.items():
            with self.subTest(notice_id=notice_id):
                old = self.coverage_for(self.historical[notice_id])
                new = self.coverage_for(self.live[notice_id])
                self.assertEqual(new, old)
                self.assertEqual(new["method"], method)

    def test_add_listings_keep_barometer_elabe_and_harris_complete_coverage(self):
        for notice_id, listing_id in (
            ("commission:10284", 2308), ("commission:10324", 2339), ("commission:10332", 2351),
        ):
            with self.subTest(notice_id=notice_id):
                notice = self.live[notice_id]
                url = f"https://www.commission-des-sondages.fr/medias/fichiers/add/{listing_id}"
                moved = {**notice, "listed_url": url}
                self.assertEqual(self.coverage_for(moved), self.coverage_for(notice))
                incomplete = self.coverage_for(moved, self.events[notice_id][1:])
                self.assertTrue(incomplete["method"].endswith("incomplete_or_changed_configurations"))
                for change in (
                    {"listed_url": url.rsplit("/", 1)[0] + "/2273"},
                    {"resolved_url": "https://www.commission-des-sondages.fr/files/unreviewed.pdf"},
                    {"content_sha256": "0" * 64},
                    {"survey_metadata": {"fieldwork_start": "2026-01-01", "fieldwork_end": "2026-01-02"}},
                ):
                    with self.subTest(change=change):
                        outcome = self.coverage_for({**moved, **change})
                        self.assertTrue(outcome["method"].endswith("notice_identity_mismatch"))
                        self.assertEqual(outcome["matched_event_ids"], [])
        for notice_id, listing_id in (("commission:10319", 2347), ("commission:10327", 2343)):
            notice = {
                **self.live[notice_id],
                "listed_url": f"https://www.commission-des-sondages.fr/medias/fichiers/add/{listing_id}",
            }
            self.assertEqual(self.coverage_for(notice), {
                "state": "unresolved",
                "method": self.expected[notice_id],
                "matched_event_ids": [],
            })
            wrong_listing = {**notice, "listed_url": notice["listed_url"] + "?unreviewed"}
            self.assertTrue(self.coverage_for(wrong_listing)["method"].endswith("notice_identity_mismatch"))

    def test_relocated_coverage_rejects_wrong_digest_and_mixed_urls(self):
        for notice_id, notice in self.live.items():
            for variation in (
                {**notice, "content_sha256": "0" * 64},
                {**notice, "listed_url": self.historical[notice_id]["listed_url"]},
                {**notice, "resolved_url": "https://example.test/unreviewed.pdf"},
                {**notice, "survey_metadata": {"fieldwork_start": "2026-01-01", "fieldwork_end": "2026-01-02"}},
            ):
                with self.subTest(notice_id=notice_id, variation=variation):
                    coverage = self.coverage_for(variation)
                    self.assertTrue(coverage["method"].endswith("notice_identity_mismatch"))
                    self.assertEqual(coverage["matched_event_ids"], [])

    def test_relocated_notice_cannot_reconcile_an_incomplete_or_changed_collection(self):
        for notice_id in ("commission:10284", "commission:10332", "commission:10324"):
            events = self.events[notice_id]
            changed = copy.deepcopy(events)
            changed[-1]["candidates"][0]["score"] += 1
            for variation in (events[1:], changed, events + events[-1:]):
                with self.subTest(notice_id=notice_id, event_count=len(variation)):
                    coverage = self.coverage_for(self.live[notice_id], variation)
                    self.assertEqual(coverage["state"], "unresolved")
                    self.assertTrue(coverage["method"].endswith("incomplete_or_changed_configurations"))


if __name__ == "__main__":
    unittest.main()
