
import hashlib
import json
from pathlib import Path

from poll_contract import normalize_identity
from poll_migration import FIRST_ROUND, SECOND_ROUND, pollster_identity


NOTICE_ID = "commission:10423"
OFFICIAL_PDF = (
    "https://www.commission-des-sondages.fr/files/notices/2026/decembre/"
    "10423-pres-iv-ifop-lci-10-decembre.pdf"
)
START, END = "2026-12-07", "2026-12-09"
DOCUMENTARY_METHOD = "reviewed_10423_h1_arthaud_source_dash"
_ROOT = Path(__file__).resolve().parent
_REVIEW = _ROOT / "fr27_commission_10423_review.json"
_REVIEW_SHA256 = "72e9ca51b0daf59c98cf06ec3107e9747ff5ad780f26f86fcecd5da5a700fd18"
_PDF_DIR = _ROOT / "test_fixtures/fr27_polling"


def load_review():
    """Authenticate the complete transcription and both archived source PDFs."""
    review = json.loads(_REVIEW.read_bytes())
    encoded = json.dumps(review, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if hashlib.sha256(encoded.encode("utf-8")).hexdigest() != _REVIEW_SHA256:
        raise ValueError("Ifop 10423 configuration review changed")
    for name, digest in (
        ("commission-10423.pdf", review["notice_identity"]["content_sha256"]),
        ("ifop-123014.pdf", review["results_sha256"]),
    ):
        if hashlib.sha256((_PDF_DIR / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Ifop 10423 reviewed PDF changed: {name}")
    return review


def _reviewed_events(review):
    from rehearse_fr_poll_migration import _make_normal_first_event, _make_normal_second_event

    factories = {
        FIRST_ROUND: _make_normal_first_event,
        SECOND_ROUND: _make_normal_second_event,
    }
    events = {}
    for record in review["admitted"]:
        event = factories[record["round"]]({
            "pollster": "Ifop",
            "fieldwork_start": START,
            "fieldwork_end": END,
            "sample_size": review["registered_voters"],
            "source_url": OFFICIAL_PDF,
            "source_locator": record["source_locator"],
            "candidates": record["candidates"],
        })
        if event["event_id"] != record["event_id"] or event["event_id"] in events:
            raise ValueError("Ifop 10423 reviewed event identity changed")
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
        or event.get("source_url") == OFFICIAL_PDF
        or (
            pollster_identity(event["pollster"]) == "ifop"
            and (event["fieldwork_start"], event["fieldwork_end"]) == (START, END)
        )
    ]


def _authenticate_wave(notice, existing):
    review = load_review()
    if any(notice.get(key) != value for key, value in review["notice_identity"].items()):
        raise ValueError("Ifop 10423 Commission notice identity changed")
    expected = _reviewed_events(review)
    if existing and (
        len(existing) != len(expected)
        or {event["event_id"]: event for event in existing} != expected
    ):
        raise ValueError("Ifop 10423 wave has missing, duplicate or altered configurations")
    return expected


def admit_ifop_10423(first, runoff, registry):
    """Append the complete exact subset from the pinned PDFs once."""
    existing = _wave_events([*first, *runoff])
    notice = next((n for n in registry["notices"] if n["notice_id"] == NOTICE_ID), None)
    if notice is None:
        if existing:
            raise ValueError("Ifop 10423 Commission notice is missing")
        return first, runoff, 0
    expected = _authenticate_wave(notice, existing)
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


def coverage_method(notice, events):
    """The authenticated eight-event subset leaves the H1 obligation open."""
    existing = _wave_events(events)
    if existing:
        _authenticate_wave(notice, existing)
        return DOCUMENTARY_METHOD
    return "no_exact_published_wave"


def documentary_h1_url(scenarios):
    """Return the H1 results page only for the four associated first-round events."""
    if not scenarios or any(s["source_url"] != OFFICIAL_PDF for s in scenarios):
        return None
    review = load_review()
    if sorted(s["event_id"] for s in scenarios) != sorted(
        record["event_id"] for record in review["admitted"] if record["round"] == FIRST_ROUND
    ):
        return None
    return f'{review["results_url"]}#page={review["documentary_h1"]["results_page"]}'
