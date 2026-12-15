"""The four sample-base corrections authenticated by Commission notice 10393."""

from dataclasses import replace
import json
from pathlib import Path

from poll_migration import (
    FIRST_ROUND,
    SECOND_ROUND,
    exact_factual_key,
    factual_key_from_dict,
    pollster_identity,
    review_anchor,
)

REVIEW = Path(__file__).with_name("fr27_poll_notice_10393_reconciliation.json")
NOTICE_ID = "commission:10393"
# Page 3 names the three clients. The wiki runoff uses the shorter M6/RTL barometer label.
_WIKIPEDIA_ATTRIBUTIONS = {
    FIRST_ROUND: "Harris pour M6, RTL et L'Express",
    SECOND_ROUND: "Harris pour M6 et RTL",
}


def _ballots(review):
    for record in review["configurations"]:
        old = factual_key_from_dict(record["previous_factual_key"], NOTICE_ID)
        canonical = replace(
            old, sample_size=record["sample_size"], sample_scope=record["sample_scope"]
        )
        yield record, old, canonical


def _matches_respondent_bases(event, expected):
    if expected is None:
        return "respondent_bases" not in event
    actual = event.get("respondent_bases")
    return (
        isinstance(actual, dict)
        and actual.keys() == expected.keys()
        and all(type(actual[base]) is int and actual[base] == count
                for base, count in expected.items())
    )


def _in_wave(row, *, incoming=False):
    return (
        row.get("fieldwork_start") == "2026-11-18"
        and row.get("fieldwork_end") == "2026-11-19"
        and (
            pollster_identity(row["pollster"]) == "harris-interactive"
            or (incoming and row["pollster"] in _WIKIPEDIA_ATTRIBUTIONS.values())
        )
    )


def reconcile_sample_bases(rows, revision, first, second):
    """Correct retained ballots, using exact factual keys and exact source URLs."""
    from rehearse_fr_poll_migration import RehearsalError

    review = json.loads(REVIEW.read_text(encoding="utf-8"))
    ballots = list(_ballots(review))
    ids = {record["event_id"] for record, _, _ in ballots}
    official_urls = {review["source_url"], review["document_url"]}
    sources = official_urls | {record["previous_source_url"] for record, _, _ in ballots}
    incoming = [
        row for round_name in (FIRST_ROUND, SECOND_ROUND) for row in rows[round_name]
        if _in_wave(row, incoming=True) or row.get("source_url") in sources
    ]
    live = revision >= review["revision_id"]
    if not live and not incoming:
        # With no evidence for this wave, historical extraction cannot change
        # any retained sample base or impose a new corpus requirement.
        return first, second, {}, []

    retained = [
        event for event in first + second
        if event["event_id"] in ids or _in_wave(event) or event.get("source_url") in sources
    ]
    if not retained and not incoming:
        return first, second, {}, []

    by_id = {event["event_id"]: event for event in retained}
    if len(retained) != len(ballots) or by_id.keys() != ids:
        raise ValueError("Notice 10393 retained configurations are missing, duplicated or unexpected")

    current_keys = {}
    allowed = {}
    for record, old, canonical in ballots:
        event_id = record["event_id"]
        event = by_id[event_id]
        key = exact_factual_key(event)
        expected_bases = record.get("respondent_bases")
        legacy = key == old and _matches_respondent_bases(event, None)
        corrected = key == canonical and _matches_respondent_bases(event, expected_bases)
        if event["source_url"] != record["previous_source_url"] or not (legacy or corrected):
            raise ValueError("Notice 10393 retained facts, respondent bases or provenance changed")
        current_keys[event_id] = key
        live_key = old if old.round == FIRST_ROUND else replace(old, sample_size=canonical.sample_size)
        for url in official_urls:
            allowed[live_key, url] = event_id
        if revision < review["revision_id"]:
            # Pinned revision 241704906 still lists 2,088 in the runoff
            # even after the citation switches to the official notice.
            for url in official_urls | {record["previous_source_url"]}:
                allowed[old, url] = event_id

    known_anchors = {review_anchor(event) for event in retained}
    incoming_keys = {}
    for row in incoming:
        key = exact_factual_key(row)
        url = row.get("source_url")
        reviewed_key = key
        if (
            live and url == review["document_url"]
            and row["pollster"] == _WIKIPEDIA_ATTRIBUTIONS.get(key.round)
        ):
            reviewed_key = replace(key, pollster_identity="harris-interactive")
        event_id = allowed.get((reviewed_key, url))
        if event_id is None or "respondent_bases" in row:
            if review_anchor(row) in known_anchors:
                raise RehearsalError(
                    "unregistered French row shares a review anchor; explicit mapping required "
                    "(Notice 10393 incoming facts or provenance changed)"
                )
            raise ValueError("Notice 10393 incoming facts or provenance changed")
        if event_id in incoming_keys:
            raise ValueError("Notice 10393 duplicate source representations")
        incoming_keys[event_id] = key
    if live and incoming_keys.keys() != ids:
        raise ValueError("Notice 10393 live source is missing reviewed configurations")

    corrected = {}
    handled = {}
    for record, _, canonical in ballots:
        event_id = record["event_id"]
        outcome = canonical if live else current_keys[event_id]
        event = by_id[event_id]
        if outcome != current_keys[event_id]:
            corrected[event_id] = {
                **event, "sample_size": outcome.sample_size, "sample_scope": outcome.sample_scope,
            }
            if "respondent_bases" in record:
                corrected[event_id]["respondent_bases"] = dict(record["respondent_bases"])
        if event_id in incoming_keys:
            handled[incoming_keys[event_id]] = outcome

    return (
        [corrected.get(event["event_id"], event) for event in first],
        [corrected.get(event["event_id"], event) for event in second],
        handled,
        [event_id for event_id in corrected if current_keys[event_id].round == FIRST_ROUND],
    )


def reconcile_notice_coverage(registry, events):
    """Clear only the exact notice and the four authenticated canonical ballots."""
    from commission_notice_coverage import (
        coverage_summary, is_relevant_notice, unresolved_coverage, validate_notice_coverage,
    )

    review = json.loads(REVIEW.read_text(encoding="utf-8"))
    expected = {
        record["event_id"]: (canonical, record["previous_source_url"], record.get("respondent_bases"))
        for record, _, canonical in _ballots(review)
    }
    actual = [
        event for event in events
        if event["event_id"] in expected or _in_wave(event)
    ]
    for notice in registry["notices"]:
        if notice["notice_id"] != NOTICE_ID or not is_relevant_notice(notice):
            continue
        metadata = notice.get("survey_metadata", {})
        url = review["document_url"]
        if (
            notice.get("content_sha256") != review["document_sha256"]
            or notice.get("resolved_url") not in {
                url, review["source_url"], review["source_url"].replace("https://", "http://", 1),
            }
            or notice.get("institute") != "Harris Interactive"
            or notice.get("listed_date") != "2026-11-23"
            or (metadata.get("fieldwork_start"), metadata.get("fieldwork_end"))
            != ("2026-11-18", "2026-11-19")
            or set(notice.get("confirmed_rounds", ())) != {FIRST_ROUND, SECOND_ROUND}
        ):
            notice["coverage"] = unresolved_coverage("reviewed_10393_notice_identity_mismatch")
        elif {event["event_id"] for event in actual} != expected.keys() or len(actual) != len(expected) or any(
            (exact_factual_key(event), event["source_url"]) != expected[event["event_id"]][:2]
            or not _matches_respondent_bases(event, expected[event["event_id"]][2])
            for event in actual
        ):
            notice["coverage"] = unresolved_coverage("reviewed_10393_incomplete_or_changed_configurations")
        else:
            notice["coverage"] = {
                "state": "reconciled",
                "matched_event_ids": sorted(expected),
                "method": "reviewed_10393_exact_ballot_bases",
            }
        validate_notice_coverage(notice)
    return coverage_summary(registry)
