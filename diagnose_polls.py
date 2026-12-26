"""Compare French source revisions and replay production reconciliation in memory."""

import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import re

from commission_notice_coverage import is_relevant_notice
from commission_notice_discovery import discover_registry, load_registry
from fetch_polls import (
    fetch_official_events, integrate_french_migration_source, load_poll_wave_overrides,
    load_previous_second_round_events, validate_registry_retention,
)
from poll_migration import FIRST_ROUND, SECOND_ROUND, exact_factual_key
from rehearse_fr_poll_migration import (
    _assert_production_source_structure, _rejected_row_signature, fetch_live_french_parse,
)
from reviewed_poll_source_metadata import REVIEWED_SOURCES, attribution_label


def read_source(path, revision):
    if path is None:
        return fetch_live_french_parse(revision=revision)
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as source:
        parsed = json.load(source)["parse"]
    if revision is not None and parsed["revid"] != revision:
        raise ValueError(f"{path} has revision {parsed['revid']}, expected {revision}")
    return parsed


def notice_urls(registry):
    urls = defaultdict(set)
    for notice in registry["notices"]:
        for key in ("resolved_url", "listed_url"):
            if notice.get(key):
                urls[notice[key]].add(notice["notice_id"])
    for notice_id, review in REVIEWED_SOURCES.items():
        urls[review.document_url].add(notice_id)
        if review.earlier_citation:
            urls[review.earlier_citation].add(notice_id)
    return urls


def snapshot(row):
    key = exact_factual_key(row)
    return {
        "round": key.round,
        "fieldwork_start": key.fieldwork_start,
        "fieldwork_end": key.fieldwork_end,
        "candidate_ids": [candidate for candidate, _ in key.candidates],
        "scores": dict(key.candidates),
        "sample_size": key.sample_size,
        "sample_scope": key.sample_scope,
        "respondent_bases": row.get("respondent_bases"),
        "pollster": row["pollster"],
        "source_url": row["source_url"],
    }


def review_metadata_change(old, new, notice_ids, registry):
    if len(notice_ids) != 1:
        return False
    (notice_id,) = notice_ids
    review = REVIEWED_SOURCES.get(notice_id)
    notice = next((entry for entry in registry["notices"] if entry["notice_id"] == notice_id), {})
    if review is None or not review.matches_document(notice):
        return False
    if (new["fieldwork_start"], new["fieldwork_end"]) != review.fieldwork:
        return False
    urls = {review.document_url, notice["resolved_url"]}
    if review.earlier_citation:
        urls.add(review.earlier_citation)
    return {old["source_url"], new["source_url"]} <= urls and all(
        review.accepts_attribution(row["round"], row["pollster"]) for row in (old, new)
    )


def compare_rows(previous, incoming, registry):
    """Report every row delta. A comparison pair never authorizes reconciliation."""
    urls = notice_urls(registry)
    changes = []

    def report(kind, old, new, *, old_count=None, new_count=None):
        example = new or old
        notice_ids = set().union(*(urls[row["source_url"]] for row in (old, new) if row))
        fields = {
            field: {"previous": old.get(field) if old else None, "incoming": new.get(field) if new else None}
            for field in example
            if old is None or new is None or old.get(field) != new.get(field)
        }
        if kind == "changed":
            if set(fields) <= {"pollster", "source_url"}:
                if review_metadata_change(old, new, notice_ids, registry):
                    kind = "verified_metadata"
                elif set(fields) == {"pollster"} and attribution_label(old["pollster"]) == attribution_label(new["pollster"]):
                    kind = "presentation"
                else:
                    kind = "unresolved_metadata"
            else:
                kind = "factual_change"
        actions = {
            "verified_metadata": "Retain the published observation and its authenticated provenance.",
            "presentation": "Compare the normalized values and retain the published observation.",
            "unresolved_metadata": "Verify the label and citation against the official document before reviewing an alias.",
            "factual_change": "Check the official ballot, candidate identities and respondent bases before reviewing a correction.",
            "added": "Confirm this ballot against the official source and check production admission.",
            "missing": "Check for source relocation, extraction loss or a removed ballot. Review the retained observation.",
            "duplicate": "Locate the repeated source rows and verify whether they represent distinct ballots.",
        }
        change = {"category": kind, "notice_ids": sorted(notice_ids),
                  "ballot": {k: example[k] for k in ("round", "fieldwork_start", "fieldwork_end", "candidate_ids")},
                  "changed_fields": fields, "recommended_action": actions[kind]}
        if old_count is not None:
            change["changed_fields"]["scenario_count"] = {"previous": old_count, "incoming": new_count}
        changes.append(change)

    def rows_by_snapshot(records):
        rows = {}
        counts = Counter()
        for round_name in (FIRST_ROUND, SECOND_ROUND):
            for row in records[round_name]:
                data = snapshot(row)
                key = json.dumps(data, sort_keys=True, ensure_ascii=False)
                rows[key] = data
                counts[key] += 1
        return rows, counts

    before, old_counts = rows_by_snapshot(previous)
    after, new_counts = rows_by_snapshot(incoming)
    for key, count in sorted(new_counts.items()):
        if count > 1:
            report("duplicate", before.get(key), after[key], old_count=old_counts[key], new_count=count)
    old_rows = [before[key] for key in sorted(before.keys() - after.keys())]
    new_rows = [after[key] for key in sorted(after.keys() - before.keys())]

    def related(old, new):
        same_source = old["source_url"] == new["source_url"]
        same_pollster = old["pollster"] == new["pollster"]
        same_ballot = old["candidate_ids"] == new["candidate_ids"]
        same_dates = all(old[field] == new[field] for field in ("fieldwork_start", "fieldwork_end"))
        same_notice = bool(urls[old["source_url"]] & urls[new["source_url"]])
        return old["round"] == new["round"] and (
            (same_ballot and same_dates and (same_source or same_pollster or same_notice))
            or (same_dates and same_source and same_pollster)
            or (same_ballot and same_source and same_pollster)
        )

    # Pair exact ballot identities first. If a broader match is ambiguous,
    # report the unmatched rows individually with their full values.
    used_old, used_new = set(), set()
    for exact_ballot in (True, False):
        matches, reverse = defaultdict(list), defaultdict(list)
        for i, old in enumerate(old_rows):
            if i in used_old:
                continue
            for j, new in enumerate(new_rows):
                if j in used_new or not related(old, new):
                    continue
                if exact_ballot and any(old[k] != new[k] for k in ("candidate_ids", "fieldwork_start", "fieldwork_end")):
                    continue
                matches[i].append(j)
                reverse[j].append(i)
        for i, candidates in matches.items():
            if len(candidates) == 1 and len(reverse[candidates[0]]) == 1:
                j = candidates[0]
                report("changed", old_rows[i], new_rows[j])
                used_old.add(i)
                used_new.add(j)
    for i, old in enumerate(old_rows):
        if i not in used_old:
            report("missing", old, None)
    for j, new in enumerate(new_rows):
        if j not in used_new:
            report("added", None, new)
    return changes


def registry_changes(previous, incoming):
    old = {n["notice_id"]: n for n in previous["notices"]}
    new = {n["notice_id"]: n for n in incoming["notices"]}
    fields = ("listed_url", "resolved_url", "content_sha256", "classification", "confirmed_rounds", "survey_metadata")
    changes = []
    for notice_id in sorted(old.keys() | new.keys()):
        before, after = old.get(notice_id, {}), new.get(notice_id, {})
        diff = {key: {"previous": before.get(key), "incoming": after.get(key)}
                for key in fields if before.get(key) != after.get(key)}
        if not diff:
            continue
        same_digest = before.get("content_sha256") and before["content_sha256"] == after.get("content_sha256")
        relocation = same_digest and diff.keys() <= {"listed_url", "resolved_url"}
        changes.append({
            "notice_id": notice_id, "changed_fields": diff,
            "category": "verified_document_relocation" if relocation else "official_evidence_change",
            "recommended_action": (
                "Retain authenticated observations and review any new citation."
                if relocation else "Inspect the official document and confirm affected ballots and respondent bases."
            ),
        })
    return changes


def print_summary(report):
    print("## Polling source diagnostic")
    print(f"\nFrench Wikipedia revision {report['source_revision']} "
          f"compared with {report['baseline_revision']}.")
    if not report["changes"]:
        print("\nNo extracted polling row changes were reported.")
    for change in report["changes"][:30]:
        notices = ", ".join(change["notice_ids"]) or "notice unresolved"
        ballot = ", ".join(change["ballot"]["candidate_ids"])
        fields = json.dumps(change["changed_fields"], ensure_ascii=False, sort_keys=True)
        print(f"\n- **{change['category'].replace('_', ' ')}** · {notices} · {ballot}\n"
              f"  {fields}\n"
              f"  {change['recommended_action']}")
    if len(report["changes"]) > 30:
        print("\nThe JSON artifact contains the complete row comparison.")
    for issue in report["errors"]:
        print(f"\n- **{issue['stage'].replace('_', ' ')}** · {issue['message']}")



def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", type=Path, help="format a previously captured JSON report for GitHub Actions")
    parser.add_argument("--revision", type=int, help="incoming revision (default: live)")
    parser.add_argument("--compare-to", type=int, help="baseline revision (default: published runoff source revision)")
    parser.add_argument("--source-fixture", type=Path, help="incoming MediaWiki JSON or JSON.gz")
    parser.add_argument("--baseline-fixture", type=Path, help="baseline MediaWiki JSON or JSON.gz")
    parser.add_argument("--first-round", type=Path, default=Path("polls.json"))
    parser.add_argument("--second-round", type=Path, default=Path("second_round_polls.json"))
    parser.add_argument("--commission-registry", type=Path, default=Path("commission_notice_registry.json"))
    parser.add_argument("--check-official", action="store_true",
                        help="retrieve current Commission evidence and include its parsed ballots in the replay")
    args = parser.parse_args(argv)
    if args.summary is not None:
        print_summary(json.loads(args.summary.read_text(encoding="utf-8")))
        return 0
    report = {"source_revision": None, "baseline_revision": None, "changes": [], "errors": []}

    def error(stage, exc):
        message = str(exc)
        ids = {f"commission:{number}" for number in re.findall(r"(?:commission:|Notice )(\d+)", message, re.I)}
        report["errors"].append({"stage": stage, "notice_ids": sorted(ids), "message": message,
                                 "recommended_action": "Resolve the evidence or structural failure and replay this revision."})

    parsed = baseline = None
    try:
        parsed = read_source(args.source_fixture, args.revision)
        report["source_revision"] = parsed["revid"]
    except (OSError, TypeError, ValueError, KeyError) as exc:
        error("incoming_source", exc)
    try:
        revision = args.compare_to
        if revision is None and args.baseline_fixture is None:
            published = json.loads(args.second_round.read_text(encoding="utf-8"))
            revision = int(published["source"]["revision_id"])
        baseline = parsed if parsed and revision == parsed["revid"] and not args.baseline_fixture else read_source(
            args.baseline_fixture, revision,
        )
        report["baseline_revision"] = baseline["revid"]
    except (OSError, TypeError, ValueError, KeyError) as exc:
        error("baseline_source", exc)

    try:
        registry = load_registry(args.commission_registry)
    except (OSError, TypeError, ValueError, KeyError) as exc:
        error("commission_registry", exc)
        print(json.dumps(report, ensure_ascii=True, indent=2, sort_keys=True))
        return 2
    current_registry = registry
    official, parsed_notices = [], []
    if args.check_official:
        try:
            discovery = discover_registry(registry)
            current_registry = discovery.registry
            report["commission_changes"] = registry_changes(registry, current_registry)
            report["commission_diagnostics"] = discovery.diagnostics
            validate_registry_retention(registry, current_registry)
            official, _, parsed_notices = fetch_official_events(
                current_registry, parser_documents=discovery.parser_documents,
            )
        except (OSError, TypeError, ValueError, KeyError) as exc:
            error("official_evidence", exc)
    report["unresolved_commission_evidence"] = [
        {
            "notice_id": notice["notice_id"], "source_url": notice.get("resolved_url"),
            "coverage": notice["coverage"],
            "recommended_action": "Review the notice and reconcile the independently authenticated ballots.",
        }
        for notice in current_registry["notices"]
        if is_relevant_notice(notice) and notice["coverage"]["state"] == "unresolved"
    ]
    if parsed and baseline:
        try:
            before = _assert_production_source_structure(baseline)
            after = before if parsed is baseline else _assert_production_source_structure(parsed)
            report["changes"] = compare_rows(before, after, current_registry)
            old_rejections = Counter(_rejected_row_signature(row) for row in before["rejected"])
            new_rejections = Counter(_rejected_row_signature(row) for row in after["rejected"])
            report["extraction_rejection_changes"] = [
                {
                    "row_signature": signature,
                    "previous_count": old_rejections[signature],
                    "incoming_count": new_rejections[signature],
                    "recommended_action": "Inspect the rejected source rows and verify the ballot and its evidence.",
                }
                for signature in sorted(old_rejections.keys() | new_rejections.keys(), key=repr)
                if old_rejections[signature] != new_rejections[signature]
            ]
            report["source_counts"] = {
                "previous": {kind: len(before[kind]) for kind in (FIRST_ROUND, SECOND_ROUND, "rejected")},
                "incoming": {kind: len(after[kind]) for kind in (FIRST_ROUND, SECOND_ROUND, "rejected")},
            }
        except (OSError, TypeError, ValueError, KeyError) as exc:
            error("source_comparison", exc)
    if parsed:
        try:
            first = json.loads(args.first_round.read_text(encoding="utf-8"))
            second = load_previous_second_round_events(args.second_round)
            first, second, replay, _ = integrate_french_migration_source(
                parsed, first, second, official, load_poll_wave_overrides(),
                retain_published_history=True, parsed_official_notices=parsed_notices,
                official_registry=current_registry,
            )
            holds = {
                (row["round"], row["source_locator"], row["reason"]): row
                for row in replay["admission_holds"]
            }
            urls = notice_urls(current_registry)
            report["reconciliation"] = {
                "first_round_events": len(first), "second_round_events": len(second),
                "held_rows": [
                    {**row, "notice_ids": sorted(urls[row["source_url"]])}
                    for _, row in sorted(holds.items())
                ],
                "historical_retention": replay["historical_retention"],
            }
        except (OSError, TypeError, ValueError, KeyError) as exc:
            error("production_reconciliation", exc)
    print(json.dumps(report, ensure_ascii=True, indent=2, sort_keys=True))
    return 2 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
