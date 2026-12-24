"""Report coverage changes separately from technical polling success."""

from collections import Counter, defaultdict
from html import escape
from pathlib import Path

from commission_notice_coverage import is_relevant_notice
from poll_migration import pollster_identity


def _workflow_message(text):
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def write_summary(path, previous_registry, registry, previous_events, events, holds=()):
    prior_relevant = {n["notice_id"]: n for n in previous_registry["notices"] if is_relevant_notice(n)}
    relevant = {n["notice_id"]: n for n in registry["notices"] if is_relevant_notice(n)}
    prior_ids = {event["event_id"] for event in previous_events}
    added = Counter((pollster_identity(event["pollster"]), event["fieldwork_start"], event["fieldwork_end"],
                     event.get("official_notice_id") or "")
                    for event in events if event["event_id"] not in prior_ids)
    latest = max((event["fieldwork_end"] for event in events
                  if event.get("source_scope") != "source_declined_candidate_section"), default="")

    links = defaultdict(set)
    urls = defaultdict(set)
    for key, notice in relevant.items():
        for field in ("listed_url", "resolved_url"):
            if notice.get(field):
                urls[notice[field]].add(key)
    for event in events:
        matches = urls[event["source_url"].partition("#")[0]]
        key = event.get("official_notice_id")
        if key is None and len(matches) == 1:
            key = next(iter(matches))
        if key in relevant:
            links[key].add(event["event_id"])

    hold_reasons = defaultdict(set)
    for hold in holds:
        for key in urls[hold["source_url"].partition("#")[0]]:
            hold_reasons[key].add(hold["reason"])

    newly_discovered = relevant.keys() - prior_relevant.keys()
    unresolved = {key: notice for key, notice in relevant.items()
                  if notice.get("coverage", {}).get("state", "unresolved") == "unresolved"}
    newly_unresolved = {key for key in unresolved if key in newly_discovered
                        or prior_relevant[key].get("coverage", {}).get("state", "unresolved") != "unresolved"}
    partial = {key for key, notice in unresolved.items() if links[key]
               or notice.get("coverage", {}).get("method", "").endswith("questionnaire_only_runoffs")}
    newer_missing, unknown_dates = [], []
    for key, notice in unresolved.items():
        if key in partial or not notice.get("confirmed_rounds"):
            continue
        if fieldwork := (notice.get("survey_metadata") or {}).get("fieldwork_end"):
            if fieldwork > latest:
                newer_missing.append(key)
        elif (notice.get("listed_date") or "") > latest:
            unknown_dates.append(key)

    def detail(key):
        notice = relevant[key]
        reason = notice.get("coverage", {}).get("method", "not_yet_reconciled")
        parts = [notice["title"], reason, *sorted(hold_reasons[key])]
        if reason in {"no_exact_published_wave", "not_yet_reconciled"}:
            parts.append(notice["classification_reason"])
        return f"{key} — " + " · ".join(parts)

    lines = ["## Polling coverage", "", "Coverage of the validated ingestion outputs for this run.", "",
             f"- Latest incorporated fieldwork end **{latest or 'unknown'}**",
             f"- Studies with new observations **{len(added)}**. Observations admitted **{sum(added.values())}**.",
             f"- Newly relevant notices **{len(newly_discovered)}**. Newly unresolved **{len(newly_unresolved)}**. Partially covered **{len(partial)}**.",
             "- Newer confirmed voting-intention notices without published results **" +
             (", ".join(sorted(newer_missing)) if newer_missing else "none with verified fieldwork dates") + "**"]
    if unknown_dates:
        lines.append("- Confirmed notices listed later with unverified fieldwork dates " + ", ".join(sorted(unknown_dates)))
    if added:
        lines += ["", "### Admissions"]
        for (institute, start, end, _), count in sorted(added.items(), key=lambda item: (item[0][2], item[0][0]), reverse=True):
            lines.append(f"- {escape(institute)} · {start} to {end} · {count} observations")
    if listed := newly_discovered | newly_unresolved | partial | set(newer_missing) | set(unknown_dates):
        lines += ["", "### Commission notices"]
        for key in sorted(listed, reverse=True):
            status = "partially covered" if key in partial else relevant[key].get("coverage", {}).get("state", "unresolved")
            lines.append(f"- {escape(detail(key))} ({status})")
    lines += ["", f"Unresolved relevant notices in total **{len(unresolved)}**.", ""]
    with Path(path).open("a", encoding="utf-8") as summary:
        summary.write("\n".join(lines))
    for key in sorted(newly_unresolved):
        print("::warning title=Newly unresolved polling notice::" + _workflow_message(detail(key)))
