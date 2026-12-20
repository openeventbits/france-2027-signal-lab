"""Authenticated reader-facing citations, independent of historical source identity."""
import argparse
import hashlib
import json
import re
from functools import cache
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent
REVIEW_PATH = ROOT / "reviewed_public_poll_citations.json"
REVIEW_SHA256 = "25c1d20e9be6cd8bd836594cf17f247b4ec92c06cd3e1a4198913229094f373b"


# Checked by the December 2026 audit. These destinations were unavailable or
# returned a different notice. Keep the underlying historical identities.
UNAVAILABLE_EVIDENCE = {
    "http://www.commission-des-sondages.fr/notices/files/notices/2023/avril/9686-pres-ifop-7-04-fig-mag-sud-radio.pdf": "unrelated_document",
    "http://www.commission-des-sondages.fr/notices/files/notices/2023/avril/9689-pres-ow-le-figaro-magazine.pdf": "unrelated_document",
    "http://www.commission-des-sondages.fr/notices/files/notices/2024/avril/9753-pdt-ruffin-cluster-17-picardie-debout-21-avril-2024.pdf": "unrelated_document",
    "https://www.commission-des-sondages.fr/notices/files/notices/2024/avril/9753-pdt-ruffin-cluster-17-picardie-debout-21-avril-2024.pdf": "unrelated_document",
    "https://www.commission-des-sondages.fr/notices/files/notices/2024/avril/9766-pdt-ifop-le-figaro-magazine-26-04.pdf": "unrelated_document",
    "https://www.commission-des-sondages.fr/notices/files/notices/2024/septembre/9889-pdt-ifop-le-figaro-magazine-du-13-09-24.pdf": "unrelated_document",
    "https://www.commission-des-sondages.fr/notices/files/notices/2025/avril/9916-pres-elabe-bfmtv-tribune-dimanche-5-avril.pdf": "unavailable",
    "https://www.commission-des-sondages.fr/notices/files/notices/2025/mai/9930-pres-ifop-hexagone-5-mai.pdf": "unavailable",
    "https://www.commission-des-sondages.fr/notices/files/notices/2025/mars/9912-pres-ifop-jdd-30-mars-notice-pour-publication.pdf": "unavailable",
    "https://www.commission-des-sondages.fr/notices/files/notices/2025/novembre/10007-pres-elabe-bfmtv-la-tribune-1er-novembre.pdf": "unavailable",
    "https://www.commission-des-sondages.fr/notices/files/notices/2025/octobre/9990-pres-cluster-17-le-point-3-octobre.pdf": "unavailable",
    "https://www.commission-des-sondages.fr/notices/files/notices/2026/octobre/10323-pres-iv-yougov-le-huffpost-18-octobre.pdf": "unrelated_document",
    "https://www.commission-des-sondages.fr/notices/files/notices/2026/septembre/10284-pres-barometre-election-presidentielle-v6-ifop-le-figaro-30-septembre.pdf": "unrelated_document",
}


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
            expected_ids = package["event_ids"]
            if sorted(event["event_id"] for event in members) != expected_ids:
                if review["notice_id"] not in {"commission:10404", "commission:10371"}:
                    raise ValueError(f"{review['notice_id']}: reviewed poll membership changed")
                from reviewed_commission_waves import canonical_digest, load_review

                successor = load_review()[review["notice_id"].split(":")[1]]
                new_members = [event for event in members if event["event_id"] not in expected_ids]
                [addition] = [row for row in successor["observations"] if "admission" in row]
                identity = successor["identity"]
                notice = next(row for row in notices if row["notice_id"] == review["notice_id"])
                if (len(new_members) != 1
                    or canonical_digest(new_members[0]) != addition["event_sha256"]
                    or any(notice.get(key) != value for key, value in identity.items())
                    or sorted(event["event_id"] for event in members) != sorted([*expected_ids, addition["event_id"]])):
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



# Both HTTP schemes and URL decorations reach the same reviewed bad resource.
# Compare exact paths only on the original Commission hosts. This deny rule
# never grants a new citation association or changes the identity resolver.
UNAVAILABLE_PATHS = frozenset(urlsplit(url).path for url in UNAVAILABLE_EVIDENCE)
UNAVAILABLE_DESTINATIONS = frozenset(
    f"{scheme}://www.commission-des-sondages.fr{path}"
    for path in UNAVAILABLE_PATHS for scheme in ("http", "https")
)
_COMMISSION_HOSTS = {"www.commission-des-sondages.fr", "commission-des-sondages.fr"}


def is_unavailable_destination(url):
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url)
        return (parts.scheme in ("http", "https", "") and parts.hostname in _COMMISSION_HOSTS
                and unquote(parts.path) in UNAVAILABLE_PATHS)
    except ValueError:
        return False


def public_evidence_source(url, identity):
    resolved = public_source(url, identity)
    return None if is_unavailable_destination(resolved) else resolved


def _browser_resolver(*, indent=None):
    from reviewed_commission_waves import published_runoff_documents

    runoff_evidence = json.dumps(published_runoff_documents(), indent=indent)
    records = json.dumps(reviewed_citations(), indent=indent)
    unavailable = json.dumps(sorted(UNAVAILABLE_PATHS), indent=indent)
    return """(() => {
  const records = """ + records + """;
  const resolveReviewedSource = (url, identity) => {
    const record = records.find(([historical, , identities]) =>
      historical === url && identities.includes(identity));
    return record ? record[1] : url;
  };
  const unavailable = new Set(""" + unavailable + """);
  const fr27PublicPollEvidenceSource = (url, identity) => {
    const source = resolveReviewedSource(url, identity);
    if (typeof source !== "string") return source;
    try {
      const parsed = new URL(source.startsWith("//") ? "https:" + source : source);
      if (["http:", "https:"].includes(parsed.protocol)
        && ["www.commission-des-sondages.fr", "commission-des-sondages.fr"].includes(parsed.hostname)
        && unavailable.has(decodeURIComponent(parsed.pathname))) return null;
    } catch (_) {
      // Source-link validators still handle non-HTTP or malformed input.
    }
    return source;
  };
  const runoffEvidence = """ + runoff_evidence + """;
  const fr27RunoffDocument = eventId =>
    Object.hasOwn(runoffEvidence, eventId) ? runoffEvidence[eventId] : null;
  return {fr27PublicPollSource: resolveReviewedSource, fr27PublicPollEvidenceSource, fr27RunoffDocument};
})()"""


def browser_asset():
    # Retain the standalone public API for other page families.
    return ("// Generated by build_poll_pages.py from authenticated public citations.\n"
            "Object.assign(globalThis, " + _browser_resolver(indent=2) + ");\n").encode("utf-8")


def dashboard_script():
    """Only expose screened evidence and documentary metadata to dashboard renderers."""
    resolver = _browser_resolver().replace("</", "<\\/")
    return ("  <script>\n"
            "    const {fr27PublicPollEvidenceSource, fr27RunoffDocument} = " + resolver + ";\n"
            "  </script>")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Authenticate a retrieved Commission PDF against a reviewed citation.")
    parser.add_argument("notice_id")
    parser.add_argument("pdf", type=Path)
    args = parser.parse_args()
    print(authenticate_pdf(args.notice_id, args.pdf.read_bytes()))
