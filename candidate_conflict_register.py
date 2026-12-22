"""Auditable candidacy classification conflicts; independent of public roster membership."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from candidate_candidacy_status import (
    CandidateCandidacyStatusError, display_tier_for_status, parse_candidacy_instant,
    validate_candidate_candidacy_status, validate_curated_candidacy_sources, _validate_v2_source, _validate_wikipedia_article,
)

SCHEMA_VERSION = "1.0"
STATES = {"unresolved", "review_required", "resolved_editorial", "resolved_source"}


def empty_conflict_register():
    return {"schema_version": SCHEMA_VERSION, "reviewed_evidence_sha256": None, "conflicts": []}


def _require(condition, message):
    if not condition:
        raise CandidateCandidacyStatusError("candidate conflict register: " + message)


def _revision(value):
    _validate_v2_source(value)


def conflict_state(entry):
    return entry["history"][-1]["state"]


def validate_conflict_register(payload):
    _require(isinstance(payload, dict) and set(payload) == {"schema_version", "reviewed_evidence_sha256", "conflicts"}
             and payload["schema_version"] == SCHEMA_VERSION and isinstance(payload["conflicts"], list),
             "invalid schema")
    digest = payload["reviewed_evidence_sha256"]
    _require(digest is None or (isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}", digest)),
             "invalid reviewed evidence fingerprint")
    refs = set()
    for entry in payload["conflicts"]:
        _require(isinstance(entry, dict) and set(entry) == {"identity_ref", "candidate_id", "candidate_name",
                 "last_observed_revision", "history"}, "invalid conflict entry")
        ref = entry["identity_ref"]
        _require(isinstance(ref, str) and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", ref)
                 and ref not in refs, "duplicate or invalid identity reference")
        refs.add(ref)
        _require(entry["candidate_id"] in (None, ref) and isinstance(entry["candidate_name"], str)
                 and bool(entry["candidate_name"]), "invalid candidate identity")
        _revision(entry["last_observed_revision"])
        _require(isinstance(entry["history"], list) and bool(entry["history"]), "missing conflict history")
        latest = ""
        for event in entry["history"]:
            _require(isinstance(event, dict) and set(event) == {"state", "revision", "observations",
                     "previous_verified", "reviewed_resolution"}, "invalid history entry")
            _require(event["state"] in STATES, "invalid resolution state")
            _revision(event["revision"])
            stamp = event["revision"]["revision_timestamp"]
            _require(stamp >= latest, "conflict history moved backwards")
            latest = stamp
            observations = event["observations"]
            _require(isinstance(observations, list) and bool(observations), "missing source observations")
            seen_sections = set()
            for observation in observations:
                _require(isinstance(observation, dict) and set(observation) == {"candidate_name", "section",
                         "status", "requested_article_title", "wikipedia_article", "revision"}, "invalid observation")
                _revision(observation["revision"])
                _validate_wikipedia_article(observation["wikipedia_article"], "conflict observation article")
                _require(observation["requested_article_title"] is None or isinstance(observation["requested_article_title"], str), "invalid requested article title")
                display_tier_for_status(observation["status"])
                _require(isinstance(observation["section"], str) and bool(observation["section"])
                         and isinstance(observation["candidate_name"], str) and bool(observation["candidate_name"]),
                         "invalid observation name or section")
                section = (observation["revision"]["page_title"], observation["section"])
                _require(section not in seen_sections, "duplicate observed source category")
                seen_sections.add(section)
            prior = event["previous_verified"]
            if prior is not None:
                _require(isinstance(prior, dict) and prior.get("candidate_id") == ref, "invalid previous identity")
                validate_candidate_candidacy_status({
                    "schema_version": "2.0",
                    "status_as_of": max(prior["status_as_of"], stamp[:10]),
                    "source": event["revision"], "candidates": [prior],
                })
            review = event["reviewed_resolution"]
            if review is not None:
                _require(isinstance(review, dict) and review.get("candidate_id") == ref
                         and isinstance(review.get("source_id"), str) and bool(review.get("source_id"))
                         and isinstance(review.get("url"), str) and review["url"].startswith("https://"),
                         "invalid reviewed resolution")
                inventory_record = {key: value for key, value in review.items() if value is not None}
                if inventory_record.get("effective_date") is not None:
                    inventory_record.pop("effective_at")
                inventory_record["enabled"] = True
                validated, = validate_curated_candidacy_sources({"schema_version": "1.0", "sources": [inventory_record]})
                _require(validated.effective_at == review["effective_at"], "inconsistent reviewed evidence boundary")
            statuses = {row["status"] for row in observations}
            if event["state"] == "resolved_editorial":
                _require(review is not None and review["status"] in statuses and len(statuses) > 1
                         and entry["candidate_id"] == ref,
                         "editorial conflict resolution requires matching reviewed evidence and contradictory observations")
            if event["state"] == "unresolved":
                _require(len(statuses) > 1 and review is None, "unresolved dispute has no unreviewed contradiction")
            if event["state"] == "review_required":
                _require(review is not None and review["status"] not in statuses, "review-required conflict has no disagreement")
            if event["state"] == "resolved_source":
                _require(len(statuses) == 1 and entry["candidate_id"] == ref
                         and (review is None or review["status"] in statuses),
                         "source resolution requires consistent classification evidence")
        _require(entry["last_observed_revision"]["revision_timestamp"] >= latest,
                 "last observation precedes history")
    return payload


def load_conflict_register(path: Path):
    try:
        return validate_conflict_register(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as error:
        raise CandidateCandidacyStatusError(f"invalid candidate conflict register: {error}") from error


def serialize_conflict_register(payload):
    validate_conflict_register(payload)
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def record_observation(register, *, identity_ref, candidate_id, candidate_name, revision,
                       observations, previous_verified, state, reviewed_resolution):
    """Keep distinct evidence and resolution transitions, including resolved episodes."""
    by_ref = {entry["identity_ref"]: entry for entry in register["conflicts"]}
    entry = by_ref.get(identity_ref)
    if entry is None:
        if state == "resolved_source":
            return
        entry = {
            "identity_ref": identity_ref, "candidate_id": candidate_id, "candidate_name": candidate_name,
            "last_observed_revision": revision, "history": [],
        }
        register["conflicts"].append(entry)
        register["conflicts"].sort(key=lambda row: row["identity_ref"])
    elif conflict_state(entry) == "resolved_source" and state == "resolved_source":
        return
    if revision["revision_timestamp"] < entry["last_observed_revision"]["revision_timestamp"]:
        raise CandidateCandidacyStatusError("conflict register cannot reconcile against an older revision")

    previous_event = entry["history"][-1] if entry["history"] else None
    def comparable(rows):
        return [{key: value for key, value in row.items() if key != "revision"} for row in rows]

    changed = (previous_event is None or previous_event["state"] != state
               or comparable(previous_event["observations"]) != comparable(observations)
               or previous_event["reviewed_resolution"] != reviewed_resolution)
    if changed:
        new_episode = previous_event is None or previous_event["state"] == "resolved_source"
        entry["history"].append(copy.deepcopy({
            "state": state, "revision": revision, "observations": observations,
            "previous_verified": previous_verified if new_episode else None,
            "reviewed_resolution": reviewed_resolution,
        }))
    entry["candidate_id"] = candidate_id or entry["candidate_id"]
    entry["candidate_name"] = candidate_name
    entry["last_observed_revision"] = revision


def conflict_summary(register):
    return [{
        "identity_ref": entry["identity_ref"], "candidate_name": entry["candidate_name"],
        "state": conflict_state(entry),
        "source_categories": [row["section"] for row in entry["history"][-1]["observations"]],
    } for entry in register["conflicts"] if conflict_state(entry) != "resolved_source"]
