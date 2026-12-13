"""Exact, first-round-only admission and coverage for Ipsos notice 10415."""

import hashlib
import json
from pathlib import Path

from poll_contract import normalize_identity
from poll_migration import FIRST_ROUND, pollster_identity

NOTICE_ID = "commission:10415"
OFFICIAL_PDF = (
    "https://www.commission-des-sondages.fr/files/notices/2026/decembre/"
    "10415-pres-enquete-electorale-v4-ipsos-bva-6-decembre.pdf"
)
RESULTS_PDF = (
    "https://www.sciencespo.fr/cevipof/sites/sciencespo.fr.cevipof/files/"
    "ENEF2026vague4_CEVIPOF_FJJ_LeMonde_IM_IpsosBvaCESI_dec26.pdf"
)
START, END = "2026-11-26", "2026-12-03"
RECONCILED_METHOD = "reviewed_10415_exact_first_round_configurations"
_ROOT = Path(__file__).resolve().parent
_REVIEW = _ROOT / "fr27_commission_10415_review.json"
_REVIEW_SHA256 = "35ba4f6799f90e67b931f5c43a65ac38cb72cde797a2d7dd344dd9f57250e361"
_PDF_DIR = _ROOT / "test_fixtures/fr27_polling"


def load_review():
    """Authenticate the reviewed ballots, Commission notice and original results."""
    review = json.loads(_REVIEW.read_bytes())
    encoded = json.dumps(review, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if hashlib.sha256(encoded.encode("utf-8")).hexdigest() != _REVIEW_SHA256:
        raise ValueError("Ipsos 10415 configuration review changed")
    for name, digest in (
        ("commission-10415.pdf", review["notice_identity"]["content_sha256"]),
        ("ipsos-10415-cevipof.pdf", review["results_sha256"]),
    ):
        if hashlib.sha256((_PDF_DIR / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Ipsos 10415 reviewed PDF changed: {name}")
    return review


def _reviewed_events(review):
    from rehearse_fr_poll_migration import _make_normal_first_event

    events = {}
    for record in review["configurations"]:
        event = _make_normal_first_event({
            "pollster": "Ipsos",
            "fieldwork_start": START,
            "fieldwork_end": END,
            "sample_size": review["registered_voters"],
            "source_url": OFFICIAL_PDF,
            "source_locator": record["source_locator"],
            "candidates": record["candidates"],
        })
        if event["event_id"] != record["event_id"] or event["event_id"] in events:
            raise ValueError("Ipsos 10415 reviewed event identity changed")
        event.update(
            commissioner=review["commissioner"],
            official_notice_id=NOTICE_ID,
            sample_scope="registered_voters",
            respondent_bases={"expressed_certain_voters": record["expressed_certain_voters"]},
        )
        events[event["event_id"]] = event
    return events


def _wave_events(events):
    return [
        event for event in events
        if event.get("official_notice_id") == NOTICE_ID
        or event.get("source_url") in (OFFICIAL_PDF, RESULTS_PDF)
        or (
            pollster_identity(event["pollster"]) in ("ipsos", "ipsos-bva")
            and (event["fieldwork_start"], event["fieldwork_end"]) == (START, END)
        )
    ]


def _authenticate_wave(notice, existing):
    review = load_review()
    rounds = review["round_evidence"]
    if (
        any(notice.get(key) != value for key, value in review["notice_identity"].items())
        or notice.get("confirmed_rounds") not in (rounds["discovered_rounds"], rounds["confirmed_rounds"])
    ):
        raise ValueError("Ipsos 10415 Commission notice identity changed")
    expected = _reviewed_events(review)
    if not existing and notice.get("coverage", {}).get("method") == RECONCILED_METHOD:
        raise ValueError("Ipsos 10415 reconciled notice is missing its reviewed events")
    if existing and (
        len(existing) != len(expected)
        or {event["event_id"]: event for event in existing} != expected
    ):
        raise ValueError("Ipsos 10415 wave has missing, duplicate or altered configurations")
    return expected


def admit_ipsos_10415(first, runoff, registry):
    """Append the five exact documented first-round configurations once."""
    existing = _wave_events([*first, *runoff])
    notices = [n for n in registry["notices"] if n["notice_id"] == NOTICE_ID]
    if not notices and not existing:
        return first, 0
    if len(notices) != 1:
        raise ValueError("Ipsos 10415 Commission notice is missing or duplicated")
    expected = _authenticate_wave(notices[0], existing)
    if existing:
        return first, 0

    def order(event):
        return (
            -int(event["fieldwork_end"].replace("-", "")),
            -int(event["fieldwork_start"].replace("-", "")),
            normalize_identity(event["pollster"]),
            event["scenario_key"],
            event["event_id"],
        )

    return sorted([*first, *expected.values()], key=order), len(expected)


def reconcile_coverage(notice, events):
    from commission_notice_coverage import unresolved_coverage

    existing = _wave_events(events)
    if not existing:
        return unresolved_coverage("no_exact_published_wave")
    expected = _authenticate_wave(notice, existing)
    # The second-round reference in the report concerns legislative elections.
    notice["confirmed_rounds"] = [FIRST_ROUND]
    return {
        "state": "reconciled",
        "matched_event_ids": sorted(expected),
        "method": RECONCILED_METHOD,
    }
