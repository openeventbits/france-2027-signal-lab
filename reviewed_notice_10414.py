"""Authenticate documentary evidence for the retained Harris December wave."""

import hashlib
import json
from pathlib import Path


NOTICE_ID = "commission:10414"
NOTICE_URL = (
    "https://www.commission-des-sondages.fr/files/notices/2026/decembre/"
    "10414-pres-iv-toluna-harris-interactive-rtl-6-decembre.pdf"
)
REPORT_URL = (
    "https://tolunacorporate.com/wp-content/uploads/2026/12/"
    "Rapport-Toluna-Harris-Interactive-Barometre-Presidentielle-2027-Vague-11-M6-RTL-LExpress-7-decembre-2026-1.pdf"
)
DOCUMENTARY_METHOD = "reviewed_10414_eight_observations_four_questionnaire_only_runoffs"
_ROOT = Path(__file__).resolve().parent
_REVIEW = _ROOT / "fr27_commission_10414_review.json"
_REVIEW_SHA256 = "c270a7c3611084b99c98bb541cb59e86203e559355d3e31e437f62b5f493dec6"
_PDF_DIR = _ROOT / "test_fixtures/fr27_polling"


def _digest(value):
    serialized = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def load_review():
    review = json.loads(_REVIEW.read_bytes())
    if _digest(review) != _REVIEW_SHA256:
        raise ValueError("Harris 10414 documentary review changed")
    for filename, digest in (
        ("commission-10414.pdf", review["notice_identity"]["content_sha256"]),
        ("harris-10414-results.pdf", review["publication"]["sha256"]),
    ):
        if hashlib.sha256((_PDF_DIR / filename).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Harris 10414 reviewed PDF changed: {filename}")
    return review


def _wave_candidate(event):
    return (
        event.get("source_url") in (NOTICE_URL, REPORT_URL)
        or event.get("official_notice_id") == NOTICE_ID
        or (
            event.get("pollster") in ("Harris", "Harris Interactive", "Toluna Harris Interactive")
            and (event.get("fieldwork_start"), event.get("fieldwork_end")) == ("2026-12-02", "2026-12-03")
        )
    )


def _verify_observations(events, expected, *, allow_subset=False):
    by_id = {event["event_id"]: event for event in events}
    if (
        len(by_id) != len(events)
        or any(event_id not in expected or _digest(event) != expected[event_id]["event_sha256"]
               for event_id, event in by_id.items())
        or (not allow_subset and by_id.keys() != expected.keys())
    ):
        raise ValueError("Harris 10414 retained observations are missing, duplicate or altered")
    return by_id.keys() == expected.keys()


def reconcile_coverage(notice, events, *, complete=True):
    from commission_notice_coverage import unresolved_coverage

    review = load_review()
    if any(notice.get(k) != v for k, v in review["notice_identity"].items()):
        raise ValueError("Harris 10414 Commission notice identity changed")
    expected = review["observations"]
    retained = [event for event in events if _wave_candidate(event) or event.get("event_id") in expected]
    if _verify_observations(retained, expected, allow_subset=not complete):
        return unresolved_coverage(DOCUMENTARY_METHOD)
    return unresolved_coverage("no_exact_published_wave")


def first_round_publication_review(events):
    if not any(_wave_candidate(event) for event in events):
        return None
    review = load_review()
    expected = {
        event_id: record for event_id, record in review["observations"].items()
        if record["round"] == "first_round"
    }
    _verify_observations(events, expected)
    return review
