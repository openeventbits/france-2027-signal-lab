"""Read editorial metadata without depending on generated HTML or dashboard data."""
from datetime import date
from html import escape
import json
from pathlib import Path
import re

from fr27_section_launcher import FAMILIES

CONTENT = Path("content/analysis")
ARCHIVES = {
    language: destination
    for family, fr, en in FAMILIES if family == "analysis"
    for language, destination in (("fr", fr), ("en", en))
}


def publications(root):
    manifest = root / CONTENT / "publications.json"
    records = json.loads(manifest.read_text(encoding="utf-8")) if manifest.is_file() else []
    ids = set()
    slugs = {"fr": set(), "en": set()}
    for record in records:
        article_id = record["id"]
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", article_id) or article_id in ids:
            raise ValueError(f"Invalid or duplicate analysis ID: {article_id}")
        ids.add(article_id)
        if "candidate_id" in record and not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", record["candidate_id"]):
            raise ValueError(f"Invalid candidate ID for {article_id}")
        cutoff = date.fromisoformat(record["research_cutoff"])
        if record["published_on"] and date.fromisoformat(record["published_on"]) < cutoff:
            raise ValueError(f"Publication date precedes research cutoff: {article_id}")
        if record.get("modified_on") and (
            not record["published_on"] or date.fromisoformat(record["modified_on"]) < date.fromisoformat(record["published_on"])
        ):
            raise ValueError(f"Invalid editorial revision date: {article_id}")
        if set(record["editions"]) != set(ARCHIVES):
            raise ValueError(f"Analysis must have both editions: {article_id}")
        for language, edition in record["editions"].items():
            slug = edition["slug"]
            if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or slug in slugs[language]:
                raise ValueError(f"Invalid or duplicate {language} analysis slug: {slug}")
            slugs[language].add(slug)
    return sorted((r for r in records if r["published_on"]),
                  key=lambda r: (r["published_on"], r.get("publication_merge_time_utc", "")), reverse=True)


def archive_paths():
    return {language: route for language, (_, route) in ARCHIVES.items()}


def article_paths(record):
    return {
        language: f'{route}{record["editions"][language]["slug"]}/'
        for language, route in archive_paths().items()
    }


def story_link(record, language):
    title = escape(record["editions"][language]["title"])
    return f'<a href="{article_paths(record)[language]}">{title}</a>'


def homepage_reading(records, language):
    fr = language == "fr"
    label = "Explorer" if fr else "Explore"
    destinations = {key: (fr_pair if fr else en_pair) for key, fr_pair, en_pair in FAMILIES}
    actions = "".join(
        f'<a href="{destinations[key][1]}">{escape(destinations[key][0].capitalize())}</a>'
        for key in ("polls", "analysis")
    )
    latest = next((row for row in records if row["published_on"]), None)
    feature = ""
    if latest:
        kicker = "À lire" if fr else "Latest analysis"
        feature = f'<div class="fr27-feature"><strong>{kicker}</strong>{story_link(latest, language)}</div>'
    return (f'    <nav class="fr27-quick" aria-label="{label}">'
            f'<div class="fr27-destinations">{actions}</div>{feature}</nav>')


def related_reading(records, language, candidate_id, *, current=None, wave=None):
    """Only join explicitly tagged, published stories, never infer from headlines."""
    if not candidate_id and not wave:
        return ""
    fr = language == "fr"
    heading = "À lire aussi" if fr else "Further reading"
    links = [story_link(record, language) for record in records
             if candidate_id and record["published_on"] and record.get("candidate_id") == candidate_id
             and (not current or record["id"] != current["id"])]
    if current:
        links = links[:3]
    if current and candidate_id:
        prefix = "" if fr else "/en"
        label = "Dossier et sondages du candidat" if fr else "Candidate profile and polls"
        links.append(f'<a href="{prefix}/candidates/{candidate_id}/#polling">{label}</a>')
    if wave:
        from analysis_figures import date_label
        end = date_label(wave["fieldwork_end"], language, year=True)
        label = "Sondage" if fr else "Poll"
        links.append(f'<a href="{escape(wave["page_path_" + language])}">'
                     f'{label} · {escape(wave["pollster"])} · {end}</a>')
    if not links:
        return ""
    return (f'<nav class="fr27-reading" aria-label="{heading}"><strong>{heading}</strong>'
            + "".join(links) + "</nav>")
