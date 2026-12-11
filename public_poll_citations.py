"""Authenticated reader-facing citations, independent of historical source identity."""
import argparse
import hashlib
import json
import re
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REVIEW_PATH = ROOT / "reviewed_public_poll_citations.json"
REVIEW_SHA256 = "25c1d20e9be6cd8bd836594cf17f247b4ec92c06cd3e1a4198913229094f373b"


def load_reviews(path=REVIEW_PATH):
    reviews = json.loads(path.read_bytes())
    canonical = json.dumps(reviews, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    if hashlib.sha256(canonical.encode()).hexdigest() != REVIEW_SHA256:
        raise ValueError("Public citation attestation changed; re-review required")
    ids = [review["notice_id"] for review in reviews]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate public citation review")
    for review in reviews:
        required_digests = {"document_sha256", "historical_response_sha256"}
        if "packages" in review:
            required_digests.add("historical_document_sha256")
        if not required_digests <= review.keys() or any(
            not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", value)
            for key, value in review.items() if key.endswith("_sha256")
        ):
            raise ValueError(f"{review['notice_id']}: invalid SHA-256 evidence")
        if "packages" in review and review["historical_document_sha256"] != review["document_sha256"]:
            raise ValueError(f"{review['notice_id']}: replacement is not the historical document")
    return reviews


def verify_notice(review, notices):
    matches = [row for row in notices if row.get("notice_id") == review["notice_id"]]
    if len(matches) != 1:
        raise ValueError(f"{review['notice_id']}: missing or ambiguous registry association")
    row = matches[0]
    metadata = (review["registry_survey_metadata"] if "packages" in review
                else {k: review[k] for k in ("fieldwork_start", "fieldwork_end")})
    if (row.get("resolved_url") != review["official_url"]
            or row.get("content_sha256") != review["document_sha256"]
            or row.get("institute") != review["institute"]
            or row.get("survey_metadata") != metadata):
        raise ValueError(f"{review['notice_id']}: Commission evidence differs from the attestation")


def authenticate_pdf(notice_id, pdf_bytes):
    reviews = load_reviews()
    review = next((r for r in reviews if r["notice_id"] == notice_id), None)
    if review is None:
        raise ValueError(f"{notice_id}: no public citation review")
    verify_notice(review, json.loads((ROOT / "commission_notice_registry.json").read_bytes())["notices"])
    if not pdf_bytes or hashlib.sha256(pdf_bytes).hexdigest() != review["document_sha256"]:
        raise ValueError(f"{notice_id}: PDF bytes differ from the reviewed document")
    return review["official_url"]


@cache
def reviewed_citations():
    notices = json.loads((ROOT / "commission_notice_registry.json").read_bytes())["notices"]
    first = json.loads((ROOT / "polls.json").read_bytes())
    second = json.loads((ROOT / "second_round_polls.json").read_bytes())["events"]
    records = []
    fields = ("pollster", "fieldwork_start", "fieldwork_end", "sample_size")
    events = first + second
    for review in load_reviews():
        verify_notice(review, notices)
        legacy = review["historical_url"]
        if "packages" in review:
            packages = review["packages"]
            wave_ids = review["wave_ids"]
        else:
            # Preserve the original 10405 attestation and its closed single package.
            packages = [{
                "key": [review["institute"], review["fieldwork_start"],
                        review["fieldwork_end"], review["sample_size"]],
                "event_ids": review["event_ids"],
            }]
            wave_ids = [review["wave_id"]]

        linked_events = []
        package_keys = []
        for package in packages:
            members = [event for event in events if [event.get(field) for field in fields] == package["key"]]
            if sorted(event["event_id"] for event in members) != package["event_ids"]:
                raise ValueError(f"{review['notice_id']}: reviewed poll membership changed")
            linked_events.extend(event["event_id"] for event in members if event["source_url"] == legacy)
            package_keys.append(json.dumps(package["key"], ensure_ascii=False, separators=(",", ":")))
        # Verify all and only the reviewed events still carry the exact retained citation.
        if (sorted(linked_events) != review["event_ids"]
                or sorted(e["event_id"] for e in events if e["source_url"] == legacy) != review["event_ids"]):
            raise ValueError(f"{review['notice_id']}: reviewed poll source association changed")
        identities = (*review["event_ids"], *package_keys, *wave_ids, *review.get("source_table_ids", []))
        records.append((legacy, review["official_url"], identities))
        if "ledger_id" in review:
            records.append((review["ledger_source_url"], review["official_url"], (review["ledger_id"],)))
    return tuple(records)


def public_source(url, identity):
    for historical, public, identities in reviewed_citations():
        if historical == url and identity in identities:
            return public
    return url


def browser_asset():
    records = json.dumps(reviewed_citations(), indent=2)
    return ("""// Generated by build_poll_pages.py from authenticated public citations.
(() => {
  const records = """ + records + """;
  globalThis.fr27PublicPollSource = (url, identity) => {
    const record = records.find(([historical, , identities]) =>
      historical === url && identities.includes(identity));
    return record ? record[1] : url;
  };
})();
""").encode("utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Authenticate a retrieved Commission PDF against a reviewed citation.")
    parser.add_argument("notice_id")
    parser.add_argument("pdf", type=Path)
    args = parser.parse_args()
    print(authenticate_pdf(args.notice_id, args.pdf.read_bytes()))
