"""Project unresolved Commission notices without changing reconciliation decisions."""
from collections import defaultdict
from html import escape
import json
from pathlib import Path
import re

from commission_notice_coverage import coverage_summary
from commission_notice_discovery import validate_registry
from poll_source_tables import load_source_tables
from public_poll_citations import public_source
from reviewed_commission_waves import canonical_digest
from reviewed_notice_10414 import load_review as harris_review

ROOT = Path(__file__).resolve().parent


def read(name):
    return json.loads((ROOT / name).read_bytes())


def linked_events(registry, waves, runoffs):
    """Use published identities and reviewed bindings, never date proximity."""
    notices = {n["notice_id"]: n for n in registry["notices"]}
    published = {s["event_id"] for w in waves for s in w["scenarios"]
                 if s.get("election_scope") != "retrospective_2022_revote"}
    events = {e["event_id"]: e for e in read("polls.json") if e["event_id"] in published}
    events.update({e["event_id"]: e for e in runoffs})
    links = defaultdict(set)
    urls = {n["resolved_url"]: n["notice_id"] for n in registry["notices"] if n.get("resolved_url")}
    for key, event in events.items():
        notice_id = event.get("official_notice_id") or urls.get(public_source(event["source_url"], key))
        if notice_id:
            links[notice_id].add(key)

    # Some retained observations cite the institute or commissioning outlet.
    review = harris_review()
    identity = review["notice_identity"]
    if all(notices.get(identity["notice_id"], {}).get(k) == v for k, v in identity.items()):
        for key, row in review["observations"].items():
            if key in events and canonical_digest(events[key]) == row["event_sha256"]:
                links[identity["notice_id"]].add(key)

    for record in read("fr27_commission_barometer_review.json")["notices"]:
        key = record["notice_id"]
        if notices.get(key, {}).get("content_sha256") == record["content_sha256"]:
            links[key].update(set(record["published_event_ids"]).intersection(events))

    packet = read("fr27_reviewed_scenario_manifest.json")
    pins = {doc["document_id"]: doc["sha256"] for doc in packet["documents"]}
    for survey in packet["surveys"]:
        key = survey["official_notice_id"]
        if notices.get(key, {}).get("content_sha256") != pins[survey["document_id"]]:
            continue
        for scenario in survey["scenarios"]:
            binding = scenario.get("reviewed_event_binding")
            if binding and binding["event_id"] in events:
                event = events[binding["event_id"]]
                if canonical_digest(event) == binding["event_object_sha256"]:
                    links[key].add(event["event_id"])
    return links


def explanation(method, bounded_table, fr):
    method = re.sub(r"^reviewed_(?:\d+_)?", "", method)
    if "arthaud_source_dash" in method:
        return ("Un tiret remplace le score de Nathalie Arthaud dans certaines hypothèses du premier tour."
                if fr else "A dash replaces Nathalie Arthaud’s score in some first-round scenarios.")
    if method == "barometer_unresolved_literal_score":
        return ("La source indique un tiret pour Nathalie Arthaud là où la série historique indique zéro. L’écart reste ouvert."
                if fr else "The source shows a dash for Nathalie Arthaud where the historical series records zero. The discrepancy remains open.")
    if method.endswith("questionnaire_only_runoffs"):
        return ("Le questionnaire mentionne des duels sans résultats publiés dans les documents vérifiés."
                if fr else "The questionnaire lists runoffs without results in the verified documents.")
    if method == "no_exact_published_wave" and bounded_table:
        return ("Le tableau du premier tour donne des seuils inférieurs à 1 % sans scores exacts."
                if fr else "The first-round table reports values below 1% without exact scores.")
    if "bounded" in method or "below_one_percent" in method or "published_bounds" in method:
        return ("Au premier tour, au moins un résultat est inférieur à 1 %. Aucun score exact n’est déduit."
                if fr else "At least one first-round result is below 1%. No exact score is inferred.")
    return ("Le rapprochement avec les scénarios publiés reste à vérifier."
            if fr else "The match with published scenarios still needs verification.")


def render_coverage(waves, language, format_date):
    registry = read("commission_notice_registry.json")
    validate_registry(registry)
    summary = coverage_summary(registry)
    pending = set(summary["unresolved_notice_ids"])
    runoffs = read("second_round_polls.json")["events"]
    links = linked_events(registry, waves, runoffs)
    tables = load_source_tables()
    ends = [w["fieldwork_end"] for w in waves
            if any(s.get("election_scope") != "retrospective_2022_revote" for s in w["scenarios"])]
    ends.extend(e["fieldwork_end"] for e in runoffs if e.get("source_scope") == "current_tested")
    fr = language == "fr"

    def date(value):
        if not value:
            return "—"
        return f'<time datetime="{escape(value)}">{escape(format_date(value, language))}</time>'

    rows = []
    for notice in registry["notices"]:
        key = notice["notice_id"]
        if key not in pending:
            continue
        number = key.removeprefix("commission:")
        document = tables["standalone_pages"].get(number)
        if document and tables["tables"][number]["table"]["source"]["pdf_sha256"] != notice.get("content_sha256"):
            document = None
        if links[key]:
            state, label = "partial", "Couverture partielle" if fr else "Partially covered"
        elif document:
            state, label = "document", "Tableau source seul" if fr else "Source table only"
        else:
            state, label = "unmatched", "Aucun résultat associé" if fr else "No linked results"
        bounded = document and any(r["result"]["kind"] == "strict_upper_bound"
                                   for r in tables["tables"][number]["table"]["rows"])
        reason = explanation(notice.get("coverage", {}).get("method", ""), bounded, fr)
        institute = notice.get("institute") or ("Institut non précisé" if fr else "Institute unspecified")
        url = notice.get("resolved_url") or notice["listed_url"]
        source = f'<a href="{escape(url)}">Notice {escape(number)}</a>'
        if document:
            source += (f' · <a href="{escape(document["page_path_" + language])}">'
                       f'{"Tableau" if fr else "Table"} {escape(number)}</a>')
        rows.append(
            f'<li data-notice="{escape(key)}" data-status="{state}">'
            f'<div><strong>{escape(institute)}</strong> · {date(notice.get("listed_date"))}<br>{source}</div>'
            f'<div><b>{label}</b><br>{escape(reason)}</div></li>'
        )

    field = "Fin du dernier terrain intégré" if fr else "Latest fieldwork end"
    check = "Couverture vérifiée le" if fr else "Coverage checked"
    heading = "Couverture des sondages" if fr else "Poll coverage"
    count = len(rows)
    if count:
        status = (f"Notices à vérifier · {count} sur {summary['relevant']}" if fr else
                  f"Notices under review · {count} of {summary['relevant']}")
    else:
        status = "Aucune notice en attente" if fr else "No notices pending"
    note = ("Seules les notices pertinentes de la Commission des sondages sont comptées. "
            "Les dates ci-dessous sont celles des notices. Une couverture partielle signifie qu’au moins un scénario est intégré."
            if fr else "Only relevant notices from the French polling commission are counted. "
            "Dates below refer to the notices. Partial coverage means at least one scenario is included.")
    checked = registry.get("coverage_checked_on")
    stamp = f' · {check} {date(checked)}' if checked else ""
    return (
        '<details class="fr27-coverage" id="poll-coverage">'
        f'<summary><strong>{heading}</strong> <b>{status}</b>'
        f'<span>{field} · {date(max(ends, default=None))}{stamp}</span></summary>'
        f'<p>{note}</p><ul>{"".join(rows)}</ul></details>'
    )
