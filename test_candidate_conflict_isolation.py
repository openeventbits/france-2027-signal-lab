"""Pinned source replay and conflict isolation, including effective-dated precedence."""
from __future__ import annotations

import copy
import gzip
import hashlib
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import fetch_candidate_candidacy_status as collector
from candidate_candidacy_status import (
    CuratedCandidacySource, active_candidate_ids, active_candidate_records_as_of,
    candidate_state_as_of, validate_candidate_candidacy_status,
)
from candidate_conflict_register import (
    conflict_state, empty_conflict_register, serialize_conflict_register, validate_conflict_register,
)
from test_fetch_candidate_candidacy_status import fixture_html

ROOT = Path(__file__).resolve().parent
PINNED_TIME = "2026-12-22T06:45:00Z"


def by_id(payload):
    return {row["candidate_id"]: row for row in payload["candidates"]}


class PinnedConflictTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = (ROOT / "test_fixtures/candidate_universe/wikipedia_242574292.json.gz").read_bytes()
        if hashlib.sha256(raw).hexdigest() != "1ed32a8895a942bf9c3092b73c1ee7452f0d60d0e197f37cae86c4ca5b2ca0d5":
            raise ValueError("pinned December source evidence changed")
        cls.evidence = json.loads(gzip.decompress(raw))
        cls.previous = json.loads(cls.evidence["baseline_files"]["candidate_candidacy_status.json"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sources.json"
            path.write_text(cls.evidence["baseline_files"]["candidate_candidacy_sources.json"], encoding="utf-8")
            cls.previous_sources = collector.load_curated_candidacy_sources(path)
        cls.sources = collector.load_curated_candidacy_sources(ROOT / "candidate_candidacy_sources.json")

    @classmethod
    def replay(cls, params):
        for row in cls.evidence["requests"]:
            if row["params"] == params:
                return copy.deepcopy(row["response"])
        raise AssertionError(f"unexpected MediaWiki request: {params!r}")

    def fetch(self, *, previous=None, conflicts=None, sources=None):
        return collector.fetch_candidate_candidacy_status(
            self.replay, previous_registry=self.previous if previous is None else previous,
            previous_conflicts=conflicts, curated_sources=self.sources if sources is None else sources,
            as_of=PINNED_TIME,
        )

    def test_actual_prior_and_contradictory_revisions_without_review(self):
        self.assertEqual(self.previous["source"]["revision_id"], 242428314)
        prior_html = collector.fetch_parsed_revision(242428314, self.replay)
        self.assertEqual(len(collector.extract_candidates(prior_html)), 72)
        actual = self.fetch(sources=self.previous_sources)
        self.assertEqual(actual.revision.revision_id, 242574292)
        self.assertEqual(by_id(actual.payload)["yael-braun-pivet"], by_id(self.previous)["yael-braun-pivet"])
        self.assertEqual(by_id(actual.payload)["matthieu-pigasse"]["status"], "ruled_out")
        self.assertEqual(by_id(actual.payload)["pierre-legrand"]["status"], "declared")
        self.assertEqual(by_id(actual.payload)["clara-egger"], by_id(self.previous)["clara-egger"])
        entry, = actual.conflicts["conflicts"]
        self.assertEqual(conflict_state(entry), "unresolved")
        self.assertEqual({row["status"] for row in entry["history"][0]["observations"]},
                         {"active_potential", "ruled_out"})
        self.assertEqual(entry["history"][0]["previous_verified"], by_id(self.previous)["yael-braun-pivet"])
        repeated = self.fetch(previous=actual.payload, conflicts=actual.conflicts, sources=self.previous_sources)
        self.assertFalse(repeated.semantic_changed)
        self.assertEqual(serialize_conflict_register(actual.conflicts), serialize_conflict_register(repeated.conflicts))

    def test_authorized_evidence_resolution_and_historical_boundary(self):
        unresolved = self.fetch(sources=self.previous_sources)
        result = self.fetch(previous=unresolved.payload, conflicts=unresolved.conflicts)
        entry, = result.conflicts["conflicts"]
        self.assertEqual([event["state"] for event in entry["history"]], ["unresolved", "resolved_editorial"])
        row = by_id(result.payload)["yael-braun-pivet"]
        self.assertEqual(row["status"], "active_potential")
        self.assertEqual(row["source_publisher"], "LCP - Assemblée nationale")
        self.assertEqual(row["status_as_of"], "2026-12-18")
        review = entry["history"][-1]["reviewed_resolution"]
        self.assertEqual(review["effective_date"], "2026-12-18")
        self.assertEqual(review["supporting_evidence"][0]["source_date"], "2026-12-08")
        self.assertEqual(candidate_state_as_of(row,"2026-12-18T22:59:58Z",sources=self.sources),"ruled_out")
        self.assertEqual(candidate_state_as_of(row,"2026-12-18T22:59:59Z",sources=self.sources),"active_potential")
        self.assertNotIn("yael-braun-pivet", {r["candidate_id"] for r in
                         active_candidate_records_as_of(self.previous,PINNED_TIME)})
        self.assertIn("yael-braun-pivet", active_candidate_ids(result.payload))
        repeated = self.fetch(previous=result.payload, conflicts=result.conflicts)
        self.assertFalse(repeated.semantic_changed)
        self.assertFalse(repeated.reviewed_evidence_changed)
        self.assertEqual(serialize_conflict_register(repeated.conflicts), serialize_conflict_register(result.conflicts))
        self.assertEqual(by_id(result.payload), by_id(repeated.payload))
        validate_candidate_candidacy_status(result.payload)

    def test_ledger_corrupt_provenance_is_rejected(self):
        result = self.fetch()
        damaged = copy.deepcopy(result.conflicts)
        damaged["conflicts"][0]["history"][0]["observations"][0]["revision"]["revision_id"] += 1
        with self.assertRaises(collector.CandidateCandidacyStatusError):
            validate_conflict_register(damaged)
        damaged = copy.deepcopy(result.conflicts)
        damaged["conflicts"][0]["history"][0]["state"] = "resolved_source"
        with self.assertRaises(collector.CandidateCandidacyStatusError):
            validate_conflict_register(damaged)

    def test_invalid_reviewed_potential_evidence_fails_validation(self):
        inventory = json.loads((ROOT / "candidate_candidacy_sources.json").read_text("utf-8"))
        approved = next(source for source in inventory["sources"] if source["candidate_id"] == "yael-braun-pivet")
        mutations = (
            {**approved, "effective_at": "2026-12-18T10:00:00Z"},
            {**approved, "status": "declared"},
            {key: value for key, value in approved.items() if key != "prior_status"},
            {**approved, "supporting_evidence": [{**approved["supporting_evidence"][0], "source_date": "2026-12-19"}]},
            {**approved, "url": "https://example.com/placeholder"},
        )
        for evidence in mutations:
            with self.subTest(evidence=evidence):
                with self.assertRaises(collector.CandidateCandidacyStatusError):
                    from candidate_candidacy_status import validate_curated_candidacy_sources
                    validate_curated_candidacy_sources({"schema_version": "1.0", "sources": [evidence]})

    def test_supporting_evidence_change_is_detected_even_when_registry_status_is_unchanged(self):
        initial = self.fetch()
        decision = next(source for source in self.sources if source.candidate_id == "yael-braun-pivet")
        revised_decision = replace(decision, supporting_evidence=(*decision.supporting_evidence, {
            "publisher":"Test source", "url":"https://www.parti-socialiste.fr/fixture-additional-evidence",
            "source_date":"2026-12-18", "source_title":"Test additional corroboration",
        }))
        sources = tuple(revised_decision if source == decision else source for source in self.sources)
        revised = self.fetch(previous=initial.payload, conflicts=initial.conflicts, sources=sources)
        self.assertEqual(initial.payload, revised.payload)
        self.assertTrue(revised.reviewed_evidence_changed)
        self.assertNotEqual(initial.conflicts["reviewed_evidence_sha256"], revised.conflicts["reviewed_evidence_sha256"])
        repeated = self.fetch(previous=revised.payload, conflicts=revised.conflicts, sources=sources)
        self.assertFalse(repeated.reviewed_evidence_changed)
        self.assertEqual(revised.conflicts, repeated.conflicts)

    def test_new_authoritative_evidence_supersedes_without_wikipedia_edit(self):
        initial = self.fetch()
        decision = next(source for source in self.sources if source.candidate_id == "yael-braun-pivet")
        new = replace(decision, source_id="test-later-potential-review", url="https://www.parti-socialiste.fr/fixture-verified-statement",
                      source_date="2026-12-21", status_as_of="2026-12-22", effective_date=None,
                      effective_at="2026-12-21T21:00:00Z", prior_status="active_potential",
                      supporting_evidence=())
        revised = self.fetch(previous=initial.payload, conflicts=initial.conflicts, sources=(*self.sources,new))
        self.assertFalse(revised.semantic_changed)
        self.assertTrue(revised.reviewed_evidence_changed)
        self.assertEqual(by_id(revised.payload)["yael-braun-pivet"]["source_url"], new.url)
        self.assertEqual(conflict_state(revised.conflicts["conflicts"][0]), "resolved_editorial")


DECLARED=("Camille Exemple","Luc Exemple","Anna Exemple","Louis Exemple","Claire Exemple",
          "Marc Exemple","Jean Exemple","Élodie Déclarée","Alice Exemple","Yves Exemple")
PROSPECTIVE=("Zoë Sans Article", "Jean Prudent")
DECLINED=("Agnès Déclinée", "Paul Prudent")


class IsolationTests(unittest.TestCase):
    def setUp(self):
        self.initial_html=fixture_html(declared_names=DECLARED, prospective_names=PROSPECTIVE, declined_names=DECLINED)
        self.previous = collector.build_payload(
            collector.RevisionSnapshot(100,"2026-08-01T00:00:00Z"),self.initial_html,
            as_of="2026-08-02T00:00:00Z")[0]

    def build(self, html, *, previous=None, conflicts=None, revision=101, sources=(), resolver=None):
        details=collector._build_payload_details(
            collector.RevisionSnapshot(revision,f"2026-08-{revision-99:02d}T00:00:00Z"),
            html, previous_registry=self.previous if previous is None else previous,
            previous_conflicts=empty_conflict_register() if conflicts is None else conflicts,
            curated_sources=sources, as_of="2026-08-10T00:00:00Z", article_resolver=resolver,
        )
        return details[0], details[-1]

    def test_multiple_conflicts_and_independent_addition_then_automatic_reconciliation(self):
        disputed = fixture_html(declared_names=(*DECLARED,"Nouveau Profil"),
            prospective_names=(*PROSPECTIVE,"Agnès Déclinée","Noémie En Attente"),
            declined_names=(*DECLINED,"Noémie En Attente"))
        registry, ledger = self.build(disputed)
        records=by_id(registry)
        self.assertEqual(records["agnes-declinee"], by_id(self.previous)["agnes-declinee"])
        self.assertNotIn("noemie-en-attente",records)
        self.assertIn("nouveau-profil",records)
        self.assertEqual({entry["identity_ref"] for entry in ledger["conflicts"]},
                         {"agnes-declinee","noemie-en-attente"})
        pending=next(entry for entry in ledger["conflicts"] if entry["identity_ref"]=="noemie-en-attente")
        self.assertIsNone(pending["candidate_id"])
        # Reprocessing identical evidence does not append entries or alter the registry.
        again, again_ledger=self.build(disputed,previous=registry,conflicts=ledger)
        self.assertEqual(registry,again)
        self.assertEqual(ledger,again_ledger)
        # An isolated disappearance from the source cannot silently resolve a known dispute.
        absent=fixture_html(declared_names=(*DECLARED,"Nouveau Profil"),
            prospective_names=(*PROSPECTIVE,"Noémie En Attente"),
            declined_names=("Paul Prudent","Noémie En Attente"))
        retained, retained_ledger=self.build(absent,previous=registry,conflicts=ledger,revision=102)
        self.assertEqual(by_id(retained)["agnes-declinee"],records["agnes-declinee"])
        self.assertEqual(conflict_state(retained_ledger["conflicts"][0]),"unresolved")
        consistent=fixture_html(declared_names=(*DECLARED,"Nouveau Profil","Noémie En Attente"),
            prospective_names=(*PROSPECTIVE,"Agnès Déclinée"),declined_names=("Paul Prudent",))
        resolved, history=self.build(consistent,previous=retained,conflicts=retained_ledger,revision=103)
        self.assertEqual(by_id(resolved)["agnes-declinee"]["status"],"active_potential")
        self.assertEqual(by_id(resolved)["noemie-en-attente"]["status"],"declared")
        self.assertTrue(all(conflict_state(entry)=="resolved_source" and len(entry["history"])==2
                            for entry in history["conflicts"]))
        self.assertEqual(self.build(consistent,previous=resolved,conflicts=history,revision=104)[1],history)

    def test_pending_article_cannot_be_introduced_under_a_different_identity(self):
        from urllib.parse import quote
        def resolver(title):
            identifier = "noemie-en-attente" if title == "nora-exemple" else title
            return {"page_id": int(hashlib.sha256(identifier.encode()).hexdigest()[:8], 16) + 1,
                    "title": identifier, "url": "https://fr.wikipedia.org/wiki/" + quote(identifier)}
        disputed = fixture_html(declared_names=DECLARED,
            prospective_names=(*PROSPECTIVE,"Noémie En Attente"),
            declined_names=(*DECLINED,"Noémie En Attente"))
        registry, ledger = self.build(disputed, resolver=resolver)
        renamed = fixture_html(declared_names=(*DECLARED,"Nora Exemple"),
            prospective_names=PROSPECTIVE, declined_names=DECLINED)
        with self.assertRaisesRegex(collector.CandidateCandidacyFetchError,"pending identity changed"):
            self.build(renamed, previous=registry, conflicts=ledger, revision=102, resolver=resolver)

    def test_legitimate_declination_and_reinstatement_remain_normal(self):
        declined=fixture_html(declared_names=DECLARED,prospective_names=("Zoë Sans Article",),
                             declined_names=(*DECLINED,"Jean Prudent"))
        registry, ledger=self.build(declined)
        self.assertEqual(by_id(registry)["jean-prudent"]["status"],"ruled_out")
        restored, ledger=self.build(self.initial_html,previous=registry,conflicts=ledger,revision=102)
        self.assertEqual(by_id(restored)["jean-prudent"]["status"],"active_potential")
        self.assertEqual(ledger,empty_conflict_register())

    def test_widespread_contradictions_and_structural_duplicate_are_rejected(self):
        names=DECLARED[:5]
        corrupt=fixture_html(declared_names=DECLARED,prospective_names=(*PROSPECTIVE,*names),declined_names=DECLINED)
        with self.assertRaisesRegex(collector.CandidateCandidacyFetchError,"widespread contradictory"):
            self.build(corrupt)
        duplicate=fixture_html(declared_names=(*DECLARED,DECLARED[0]),prospective_names=PROSPECTIVE,
                               declined_names=DECLINED)
        with self.assertRaisesRegex(collector.CandidateCandidacyFetchError,"duplicate candidate identity"):
            self.build(duplicate)
        with self.assertRaisesRegex(collector.CandidateCandidacyFetchError,"required semantic sections"):
            self.build(self.initial_html.replace("Candidatures retirées","Other section"))

    def test_quarantining_one_identity_does_not_mask_roster_loss(self):
        corrupt=fixture_html(declared_names=DECLARED[3:],
            prospective_names=(*PROSPECTIVE,"Agnès Déclinée"),declined_names=DECLINED)
        with self.assertRaisesRegex(collector.CandidateCandidacyFetchError,"catastrophic unexplained"):
            self.build(corrupt)

    def test_ambiguous_article_identity_is_never_quarantined_as_a_status_conflict(self):
        row=collector.ExtractedCandidate("Agnès Déclinée","Candidats pressentis","Agnès Déclinée",
            {"page_id":1,"title":"Agnès Déclinée","url":"https://fr.wikipedia.org/wiki/Agn%C3%A8s_D%C3%A9clin%C3%A9e"})
        with self.assertRaisesRegex(collector.CandidateCandidacyFetchError,"ambiguous identity"):
            collector._group_source_observations([row,replace(row,section_title="Candidats pressentis ayant décliné",
                wikipedia_article={**row.wikipedia_article,"page_id":2})])

    def test_source_consistency_closes_review_without_roster_change(self):
        from candidate_candidacy_status import semantic_sha256
        decision = CuratedCandidacySource("test-review", "agnes-declinee", "Agnès Déclinée", "candidate_first_party",
            "Test source", "https://www.parti-socialiste.fr/fixture-statement", "2026-08-02", "Test direct statement",
            "active_potential", "2026-08-02", "Test evidence.", effective_at="2026-08-02T12:00:00Z",
            event_type="potential_candidacy", prior_status="ruled_out")
        first, ledger = self.build(self.initial_html, sources=(decision,))
        self.assertEqual(conflict_state(ledger["conflicts"][0]), "review_required")
        consistent = fixture_html(declared_names=DECLARED, prospective_names=(*PROSPECTIVE, "Agnès Déclinée"),
                                  declined_names=("Paul Prudent",))
        resolved, history = self.build(consistent, previous=first, conflicts=ledger, revision=102, sources=(decision,))
        self.assertEqual(semantic_sha256(resolved), semantic_sha256(first))
        self.assertEqual(by_id(resolved)["agnes-declinee"], by_id(first)["agnes-declinee"])
        self.assertEqual(conflict_state(history["conflicts"][0]), "resolved_source")
        self.assertNotEqual(ledger, history)
        self.assertEqual(self.build(consistent, previous=resolved, conflicts=history, revision=103,
                                    sources=(decision,))[1], history)

    def test_newer_ordinary_wikipedia_edits_do_not_override_reviewed_status(self):
        decision=CuratedCandidacySource("test-review","agnes-declinee","Agnès Déclinée","candidate_first_party",
            "Test source","https://www.parti-socialiste.fr/fixture-source","2026-08-02","Test direct statement",
            "active_potential","2026-08-02","Test evidence explicitly leaves candidature open.",
            effective_at="2026-08-02T12:00:00Z",event_type="potential_candidacy",prior_status="ruled_out")
        first, ledger=self.build(self.initial_html,sources=(decision,))
        self.assertEqual(by_id(first)["agnes-declinee"]["status"],"active_potential")
        self.assertEqual(conflict_state(ledger["conflicts"][0]),"review_required")
        again, ledger=self.build(self.initial_html,previous=first,conflicts=ledger,revision=102,sources=(decision,))
        self.assertEqual(by_id(again)["agnes-declinee"]["status"],"active_potential")
        self.assertEqual(len(ledger["conflicts"][0]["history"]),1)
        new=replace(decision,source_id="later-withdrawal",status="withdrawn",event_type="withdrawal",
                    effective_at="2026-08-04T12:00:00Z",source_date="2026-08-04",status_as_of="2026-08-04",
                    url="https://www.parti-socialiste.fr/fixture-withdrawal",prior_status="active_potential")
        later,ledger=self.build(self.initial_html,previous=again,conflicts=ledger,revision=103,sources=(decision,new))
        self.assertEqual(by_id(later)["agnes-declinee"]["status"],"withdrawn")
        self.assertEqual(candidate_state_as_of(by_id(later)["agnes-declinee"],"2026-08-03",sources=(decision,new)),
                         "active_potential")


if __name__ == "__main__":
    unittest.main()
