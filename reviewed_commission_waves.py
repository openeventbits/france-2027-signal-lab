"""Apply exact, independently authenticated Commission wave reviews.

The review catalog binds signed-off event objects and documentary populations
to retained PDF bytes. Existing objects are verified without rewriting them.
"""

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

from commission_notice_coverage import coverage_summary, unresolved_coverage
from poll_contract import normalize_identity

ROOT = Path(__file__).resolve().parent
REVIEW = ROOT / "fr27_reviewed_commission_waves.json"
PDF_DIR = ROOT / "test_fixtures/fr27_polling"
REVIEW_SHA256 = "0486941cad0313406ed4034c6510747480ac6f94ae8f0044051961cafff7c949"
COMPLETE = "reviewed_exact_presidential_wave_configurations"
BOUNDED = "reviewed_10424_published_bounds_without_complete_point_scores"


def canonical_digest(value):
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def load_review():
    review = json.loads(REVIEW.read_bytes())
    if canonical_digest(review) != REVIEW_SHA256:
        raise ValueError("reviewed Commission wave catalog changed")
    for number, record in review.items():
        pins = {f"commission-{number}.pdf": record["identity"]["content_sha256"]}
        if "results" in record:
            pins[f"elabe-{number}-results.pdf"] = record["results"]["sha256"]
        for filename, digest in pins.items():
            if hashlib.sha256((PDF_DIR / filename).read_bytes()).hexdigest() != digest:
                raise ValueError(f"reviewed Commission wave PDF changed: {filename}")
    return review


def _order(event):
    return (-int(event["fieldwork_end"].replace("-", "")),
            -int(event["fieldwork_start"].replace("-", "")),
            normalize_identity(event["pollster"]),
            event.get("scenario_key") or event["matchup_key"], event["event_id"])


def _reviewed_notice(number, record, registry):
    identity = record["identity"]
    notices = [row for row in registry["notices"] if row["notice_id"] == identity["notice_id"]]
    if len(notices) != 1 or any(notices[0].get(key) != value for key, value in identity.items()):
        raise ValueError(f"Commission {number} reviewed notice identity missing, repeated or altered")
    return notices[0]


def _checked_events(number, record, events):
    expected = {item["event_id"]: item for item in record["observations"]}
    notice_id = record["identity"]["notice_id"]
    urls = {record["identity"]["resolved_url"]}
    if "results" in record:
        urls.add(record["results"]["url"])
    aliases = {normalize_identity(name) for name in record.get("pollster_aliases", ())}
    window = record["identity"].get("survey_metadata", {})
    existing = {}
    for event in events:
        event_id = event["event_id"]
        same_wave = (
            aliases
            and normalize_identity(event["pollster"]).partition(" pour ")[0] in aliases
            and event["fieldwork_start"] == window.get("fieldwork_start")
            and event["fieldwork_end"] == window.get("fieldwork_end")
        )
        bound = event_id in expected or event.get("official_notice_id") == notice_id
        if not bound and not same_wave and event["source_url"] not in urls:
            continue
        if (event_id in existing or event_id not in expected
            or canonical_digest(event) != expected[event_id]["event_sha256"]):
            raise ValueError(f"Commission {number} observation duplicate, unexpected or altered")
        existing[event_id] = event
    mandatory = {key for key, item in expected.items() if "admission" not in item}
    admitted = expected.keys() - mandatory
    if mandatory - existing.keys() or admitted & existing.keys() not in (set(), admitted):
        raise ValueError(f"Commission {number} required observations missing or partial")
    return [expected[key]["admission"] for key in sorted(admitted - existing.keys())]


def admit_reviewed_waves(first, runoff, registry, previous_registry):
    """Admit only a complete reviewed pack on its first authenticated publication."""
    review = load_review()
    previous_ids = {row["notice_id"]: row for row in previous_registry["notices"]}
    added = []
    for number, record in review.items():
        _reviewed_notice(number, record, registry)
        missing = _checked_events(number, record, [*first, *runoff])
        previous = previous_ids.get(record["identity"]["notice_id"], {})
        if missing and previous.get("coverage", {}).get("method") in {
            COMPLETE, reviewed_decision(record)["method"],
        }:
            raise ValueError(f"Commission {number} previous admission is missing")
        added.extend(missing)
    if not added:
        return first, runoff, {}
    counts = {}
    for event in added:
        notice_id = event["official_notice_id"]
        counts[notice_id] = counts.get(notice_id, 0) + 1

    def merge(events, round_name):
        additions = [event for event in added if event["round"] == round_name]
        return sorted([*events, *additions], key=_order) if additions else events

    return merge(first, "first_round"), merge(runoff, "second_round"), counts


def reconcile_reviewed_waves(registry, events):
    """Override generic representative matching only for these exact reviews."""
    for number, record in load_review().items():
        notice = _reviewed_notice(number, record, registry)
        if _checked_events(number, record, events):
            raise ValueError(f"Commission {number} admission incomplete at reconciliation")
        notice["coverage"] = reviewed_decision(record)
    return coverage_summary(registry)


def reviewed_decision(record):
    if "documentary_obligations" in record:
        return unresolved_coverage({
            "commission:10371": "reviewed_first_round_bouamrane_below_one_percent",
            "commission:10424": BOUNDED,
            "commission:10433": "reviewed_10433_first_round_arthaud_below_one_percent",
            "commission:10434": "reviewed_10434_h2_h4_arthaud_source_dash",
        }[record["identity"]["notice_id"]])
    return {
        "state": "reconciled",
        "matched_event_ids": sorted(item["event_id"] for item in record["observations"]),
        "method": COMPLETE,
    }


@lru_cache(maxsize=1)
def publication_bindings():
    # One evidence check per deterministic presentation process.
    return {
        item["event_id"]: {
            "event_sha256": item["event_sha256"],
            "bases": item.get("bases", {}),
            "notice_id": record["identity"]["notice_id"],
            "url": record["identity"]["resolved_url"],
            "page": item["page"],
        }
        for record in load_review().values() for item in record["observations"]
    }


def review_population_rows(bases, language):
    labels = {
        "adults": ("Adultes", "Adults"),
        "registered_voters": ("Inscrits", "Registered voters"),
        "certain_voters": ("Certains de voter", "Certain to vote"),
        "expressed_likely_voters": (
            "Choix exprimés parmi les inscrits évaluant leur intention de voter à 8–10 sur 10",
            "Expressed choices among registered voters rating their likelihood to vote 8–10 out of 10",
        ),
        "expressed_voters": ("Choix exprimés", "Expressed choices"),
        "effective_weighted": ("Effectif efficace après pondération", "Effective weighted base"),
        "expressed_certain_voters": (
            "Choix exprimés parmi les inscrits certains de voter",
            "Expressed choices among registered voters certain to vote",
        ),
        "actual_decided": ("Votants décidés, effectif brut", "Decided voters, unweighted base"),
        "weighted_decided": ("Votants décidés, base pondérée", "Decided voters, weighted base"),
    }
    return [(translations[language == "en"], bases[key])
            for key, translations in labels.items() if key in bases]


def exact_official_document(event):
    """Project provenance attached by an exact official documentary parser."""
    if "official_notice_content_sha256" not in event:
        return None
    bases = event["respondent_bases"]
    page = event["official_notice_page"]
    if (not re.fullmatch(r"[0-9a-f]{64}", event["official_notice_content_sha256"])
            or type(page) is not int or page < 1
            or event["official_notice_url"] != event["source_url"]
            or event["sample_scope"] != "registered_voters"
            or set(bases) != {"adults", "registered_voters", "expressed_certain_voters"}
            or any(type(value) is not int for value in bases.values())
            or not 0 < bases["expressed_certain_voters"] <= bases["registered_voters"] == event["sample_size"] <= bases["adults"]):
        raise ValueError(f"invalid documentary populations or provenance for {event['event_id']}")
    return {"notice_id": event["official_notice_id"], "url": event["official_notice_url"],
            "page": page, "bases": bases}


@lru_cache(maxsize=1)
def published_runoff_documents():
    """Attach documentary populations to authenticated published runoff IDs."""
    bindings = publication_bindings()
    result = {}
    runoff = json.loads((ROOT / "second_round_polls.json").read_bytes())["events"]
    for event in runoff:
        key = event["event_id"]
        binding = bindings.get(key)
        if binding is not None and canonical_digest(event) != binding["event_sha256"]:
            raise ValueError(f"reviewed runoff observation changed: {key}")
        if binding is None:
            binding = exact_official_document(event)
        if binding is None:
            continue
        result[key] = {
            "url": f'{binding["url"]}#page={binding["page"]}',
            "populations": {language: review_population_rows(binding["bases"], language)
                            for language in ("fr", "en")},
        }
    return result
