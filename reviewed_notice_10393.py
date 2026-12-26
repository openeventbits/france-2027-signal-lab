"""The four sample-base corrections authenticated by Commission notice 10393."""

from dataclasses import replace
import json
from pathlib import Path

from reviewed_poll_source_metadata import REVIEWED_SOURCES, attribution_label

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
_SOURCE = REVIEWED_SOURCES[NOTICE_ID]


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
            or (incoming and attribution_label(row["pollster"]) in _SOURCE.labels)
        )
    )


def reconcile_sample_bases(rows, revision, first, second, *, official_notice=None):
    """Correct retained ballots, using exact factual keys and exact source URLs."""
    from rehearse_fr_poll_migration import RehearsalError

    review = json.loads(REVIEW.read_text(encoding="utf-8"))
    ballots = list(_ballots(review))
    ids = {record["event_id"] for record, _, _ in ballots}
    attribution_urls = {review["document_url"]}
    if official_notice is not None:
        digest = official_notice.get("content_sha256")
        if not _SOURCE.matches_document(official_notice):
            raise ValueError(
                f"Notice 10393 official document fingerprint changed at revision {revision}: "
                f"{review['document_sha256']} -> {digest!r}; re-authenticate the official PDF"
            )
        attribution_urls.add(official_notice["resolved_url"])
    official_urls = {review["source_url"], *attribution_urls}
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
            raise ValueError(
                "Notice 10393 retained facts, respondent bases or provenance changed "
                f"for {event_id} at revision {revision}: "
                f"legacy={old.to_dict()}, corrected={canonical.to_dict()}, actual={key.to_dict()}, "
                f"respondent_bases={event.get('respondent_bases')!r} expected={expected_bases!r}, "
                f"source_url={event['source_url']!r} expected={record['previous_source_url']!r}"
            )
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
    problems = []
    shares_review_anchor = False
    for row in incoming:
        key = exact_factual_key(row)
        url = row.get("source_url")
        reviewed_key = key
        if (
            live and url in attribution_urls
            and _SOURCE.accepts_attribution(key.round, row["pollster"])
        ):
            reviewed_key = replace(key, pollster_identity=_SOURCE.pollster_identity)
        event_id = allowed.get((reviewed_key, url))
        if event_id is None or "respondent_bases" in row:
            shares_review_anchor |= review_anchor(row) in known_anchors
            comparable = [
                (expected_key, expected_url)
                for expected_key, expected_url in allowed
                if expected_key.round == reviewed_key.round
                and expected_key.fieldwork_start == reviewed_key.fieldwork_start
                and tuple(c for c, _ in expected_key.candidates)
                == tuple(c for c, _ in reviewed_key.candidates)
            ]
            expected_keys = sorted({key for key, _ in comparable})
            actual = reviewed_key.to_dict()
            differences = {
                field: {"expected": expected_keys[0].to_dict()[field], "incoming": value}
                for field, value in actual.items()
                if len(expected_keys) == 1 and expected_keys[0].to_dict()[field] != value
            }
            if not expected_keys:
                differences["ballot"] = {"expected": "one reviewed configuration", "incoming": actual}
            if "respondent_bases" in row:
                differences["respondent_bases"] = {"expected": "absent", "incoming": row["respondent_bases"]}
            problems.append({
                "row": row.get("source_locator"), "round": key.round,
                "attribution": row["pollster"], "source_url": url,
                "accepted_attributions": sorted(_SOURCE.labels),
                "accepted_urls": sorted({u for _, u in comparable} or official_urls),
                "changed_fields": differences,
            })
            continue
        if event_id in incoming_keys:
            problems.append({"duplicate source representations": event_id, "row": row.get("source_locator")})
        incoming_keys[event_id] = key
    if live and ids - incoming_keys.keys():
        problems.append({"missing reviewed configurations": sorted(ids - incoming_keys.keys())})
    if problems:
        details = json.dumps(problems, ensure_ascii=False, sort_keys=True)
        prefix = (
            "unregistered French row shares a review anchor; " if shares_review_anchor else ""
        )
        raise RehearsalError(
            f"{prefix}Notice 10393 incoming facts or provenance changed; explicit mapping required "
            f"(Wikipedia revision {revision}): {details}"
        )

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
            or (
                notice.get("resolved_url") not in {
                    url, review["source_url"], review["source_url"].replace("https://", "http://", 1),
                }
                and not _SOURCE.matches_document(notice)
            )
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
