
import hashlib
import json
from pathlib import Path

from poll_contract import normalize_identity
from poll_migration import FIRST_ROUND, SECOND_ROUND, pollster_identity
from poll_respondent_bases import EXPRESSED_INTENDING_VOTERS, validate_intending_bases


NOTICE_ID = "commission:10419"
OFFICIAL_PDF = (
    "https://www.commission-des-sondages.fr/files/notices/2026/decembre/"
    "10419-pres-iv-odoxa-8-decembre.pdf"
)
START, END = "2026-12-02", "2026-12-03"
RECONCILED_METHOD = "reviewed_10419_exact_two_round_configurations"
RESULTS_PDF = (
    "https://www.odoxa.fr/wp-content/uploads/2026/12/"
    "Odoxa-pour-la-Presse-Regionale-Public-Senat-et-le-Nouvel-Obs-Intentions-de-vote-a-lelection-presidentielle-de-2027.pdf"
)
_ROOT = Path(__file__).resolve().parent
_REVIEW = _ROOT / "fr27_commission_10419_review.json"
_REVIEW_SHA256 = "b052bc151265ecca039299d4c0c9c1a64a9d6171e40d06a61bc26d684f11519f"
_PDF_DIR = _ROOT / "test_fixtures/fr27_polling"


def load_review():
    """Authenticate the complete transcription and both archived source PDFs."""
    review = json.loads(_REVIEW.read_bytes())
    encoded = json.dumps(review, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if hashlib.sha256(encoded.encode("utf-8")).hexdigest() != _REVIEW_SHA256:
        raise ValueError("Odoxa 10419 configuration review changed")
    for name, digest in (
        ("commission-10419.pdf", review["notice_identity"]["content_sha256"]),
        ("odoxa-10419-results.pdf", review["results_sha256"]),
    ):
        if hashlib.sha256((_PDF_DIR / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Odoxa 10419 reviewed PDF changed: {name}")
    return review


def _reviewed_events(review):
    from rehearse_fr_poll_migration import _make_normal_first_event, _make_normal_second_event

    factories = {
        FIRST_ROUND: _make_normal_first_event,
        SECOND_ROUND: _make_normal_second_event,
    }
    events = {}
    for record in review["configurations"]:
        event = factories[record["round"]]({
            "pollster": "Odoxa",
            "fieldwork_start": START,
            "fieldwork_end": END,
            "sample_size": review["registered_voters"],
            "source_url": OFFICIAL_PDF,
            "source_locator": record["source_locator"],
            "candidates": record["candidates"],
        })
        if event["event_id"] != record["event_id"] or event["event_id"] in events:
            raise ValueError("Odoxa 10419 reviewed event identity changed")
        event.update(
            commissioner=review["commissioner"],
            official_notice_id=NOTICE_ID,
            sample_scope="registered_voters",
            respondent_bases={
                "adults": review["adults"],
                "registered_voters": review["registered_voters"],
                EXPRESSED_INTENDING_VOTERS: record[EXPRESSED_INTENDING_VOTERS],
            },
        )
        validate_intending_bases(event["respondent_bases"], event["sample_size"])
        events[event["event_id"]] = event
    return events


def _wave_events(events):
    return [
        event for event in events
        if event.get("official_notice_id") == NOTICE_ID
        or event.get("source_url") in (OFFICIAL_PDF, RESULTS_PDF)
        or (
            pollster_identity(event["pollster"]) == "odoxa"
            and (event["fieldwork_start"], event["fieldwork_end"]) == (START, END)
        )
    ]


def _authenticate_wave(notice, existing, *, allow_subset=False):
    review = load_review()
    if any(notice.get(key) != value for key, value in review["notice_identity"].items()):
        raise ValueError("Odoxa 10419 Commission notice identity changed")
    expected = _reviewed_events(review)
    if not existing and notice.get("coverage", {}).get("method") == RECONCILED_METHOD:
        raise ValueError("Odoxa 10419 reconciled notice is missing its reviewed events")
    by_id = {event["event_id"]: event for event in existing}
    if existing and (
        len(by_id) != len(existing)
        or any(expected.get(event_id) != event for event_id, event in by_id.items())
        or (not allow_subset and len(existing) != len(expected))
    ):
        raise ValueError("Odoxa 10419 wave has missing, duplicate or altered configurations")
    return expected


def admit_odoxa_10419(first, runoff, registry):
    """Append the seven exact configurations from the two pinned PDFs once."""
    existing = _wave_events([*first, *runoff])
    notices = [n for n in registry["notices"] if n["notice_id"] == NOTICE_ID]
    if not notices and not existing:
        return first, runoff, 0
    if len(notices) != 1:
        raise ValueError("Odoxa 10419 Commission notice is missing or duplicated")
    expected = _authenticate_wave(notices[0], existing)
    if existing:
        return first, runoff, 0

    def order(event):
        return (
            -int(event["fieldwork_end"].replace("-", "")),
            -int(event["fieldwork_start"].replace("-", "")),
            normalize_identity(event["pollster"]),
            event.get("scenario_key") or event["matchup_key"],
            event["event_id"],
        )

    added_first = [event for event in expected.values() if event["round"] == FIRST_ROUND]
    added_runoff = [event for event in expected.values() if event["round"] == SECOND_ROUND]
    return sorted([*first, *added_first], key=order), sorted([*runoff, *added_runoff], key=order), len(expected)


def reconcile_coverage(notice, events):
    from commission_notice_coverage import unresolved_coverage

    existing = _wave_events(events)
    if not existing:
        return unresolved_coverage("no_exact_published_wave")
    expected = _authenticate_wave(notice, existing, allow_subset=True)
    if len(existing) != len(expected):
        return unresolved_coverage("reviewed_10419_incomplete_configurations")
    return {
        "state": "reconciled",
        "matched_event_ids": sorted(expected),
        "method": RECONCILED_METHOD,
    }
