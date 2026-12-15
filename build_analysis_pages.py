"""Build the static bilingual Analysis archive and article editions."""
import argparse
from datetime import date
from html import escape
import json
from pathlib import Path
import re

from analysis_figures import date_label, render_figures
from build_candidate_reference import FR27_FAVICON_MARKUP
from candidate_hub import COPY, render_candidate_masthead, render_candidate_hud
from fr27_section_launcher import install_section_launcher, FAMILIES

ROOT = Path(__file__).resolve().parent
CONTENT = Path("content/analysis")
ORIGIN = "https://france2027.app"
SITE_NAME = "France 2027 Signal Lab"
ARCHIVES = {
    language: destination
    for family, fr, en in FAMILIES if family == "analysis"
    for language, destination in (("fr", fr), ("en", en))
}
ARCHIVE_DESCRIPTION = {
    "fr": "Analyses sourcées de la présidentielle française de 2027.",
    "en": "Source-linked analysis of the 2027 French presidential election.",
}


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def publications(root):
    manifest = root / CONTENT / "publications.json"
    records = load_json(manifest) if manifest.is_file() else []
    ids = set()
    slugs = {"fr": set(), "en": set()}
    for record in records:
        article_id = record["id"]
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", article_id) or article_id in ids:
            raise ValueError(f"Invalid or duplicate analysis ID: {article_id}")
        ids.add(article_id)
        cutoff = date.fromisoformat(record["research_cutoff"])
        if record["published_on"] and date.fromisoformat(record["published_on"]) < cutoff:
            raise ValueError(f"Publication date precedes research cutoff: {article_id}")
        if set(record["editions"]) != set(ARCHIVES):
            raise ValueError(f"Analysis must have both editions: {article_id}")
        for language, edition in record["editions"].items():
            slug = edition["slug"]
            if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or slug in slugs[language]:
                raise ValueError(f"Invalid or duplicate {language} analysis slug: {slug}")
            slugs[language].add(slug)
    return sorted(records, key=lambda record: record["published_on"] or "", reverse=True)


def archive_paths():
    return {language: route for language, (_, route) in ARCHIVES.items()}


def article_paths(record):
    return {
        language: f'{route}{record["editions"][language]["slug"]}/'
        for language, route in archive_paths().items()
    }


def metadata_line(record, language):
    parts = []
    if record.get("author"):
        parts.append(escape(record["author"]))
    if record["published_on"]:
        value = record["published_on"]
        parts.append(f'<time datetime="{value}">{date_label(value, language, year=True)}</time>')
    return '<p class="analysis-byline">' + " · ".join(parts) + "</p>" if parts else ""


def render_page(language, paths, title, description, content, domains, *, record=None):
    path = paths[language]
    canonical = ORIGIN + path
    alternate = "".join(
        f'  <link rel="alternate" hreflang="{lang}" href="{ORIGIN}{paths[lang]}">\n'
        for lang in ("fr", "en")
    )
    locale_code = COPY[language]["og_locale"]
    locale_alternate = COPY["en" if language == "fr" else "fr"]["og_locale"]
    page_title = f"{title} — {SITE_NAME}"
    image = f"{ORIGIN}/assets/og-cover.png"
    schema = {
        "@context": "https://schema.org",
        "@type": "Article" if record else "CollectionPage",
        "headline" if record else "name": title,
        "description": description,
        "inLanguage": language,
        "url": canonical,
        "publisher": {"@type": "Organization", "name": SITE_NAME},
    }
    if record and record.get("author"):
        schema["author"] = {"@type": "Person", "name": record["author"]}
    published = ""
    if record and record["published_on"]:
        schema["datePublished"] = record["published_on"]
        published = f'  <meta property="article:published_time" content="{record["published_on"]}">\n'
    structured = json.dumps(schema, ensure_ascii=False).replace("<", "\\u003c")
    header = render_candidate_masthead(language, COPY[language], paths=paths)
    site_label = "Fil d’Ariane" if language == "fr" else "Breadcrumb"
    skip = "Aller au contenu" if language == "fr" else "Skip to content"
    section, archive = ARCHIVES[language]
    home_path = "/" if language == "fr" else "/en/"
    crumb = f'<a href="{archive}">{section}</a>' if record else f'<span aria-current="page">{section}</span>'
    document = f"""<!doctype html>
<html lang="{language}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="index,follow,max-image-preview:large">
  <meta name="description" content="{escape(description)}">
  <link rel="canonical" href="{canonical}">
{alternate}  <link rel="alternate" hreflang="x-default" href="{ORIGIN}{paths["fr"]}">
  {FR27_FAVICON_MARKUP}
  <meta name="theme-color" content="#050b14">
  <meta name="color-scheme" content="dark">
  <meta property="og:type" content="{"article" if record else "website"}">
  <meta property="og:site_name" content="{SITE_NAME}">
  <meta property="og:title" content="{escape(title)}">
  <meta property="og:description" content="{escape(description)}">
  <meta property="og:url" content="{canonical}">
  <meta property="og:locale" content="{locale_code}">
  <meta property="og:locale:alternate" content="{locale_alternate}">
  <meta property="og:image" content="{image}">
  <meta property="og:image:alt" content="{SITE_NAME}">
{published}  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{escape(title)}">
  <meta name="twitter:description" content="{escape(description)}">
  <meta name="twitter:image" content="{image}">
  <title>{escape(page_title)}</title>
  <script type="application/ld+json">{structured}</script>
  <link rel="stylesheet" href="/assets/fr27-ui.css">
  <link rel="stylesheet" href="/assets/candidate-page-shell.css">
  <link rel="stylesheet" href="/assets/candidate-page.css">
  <link rel="stylesheet" href="/assets/candidate-hub.css">
  <link rel="stylesheet" href="/assets/analysis.css">
  <script src="/assets/fr27-ui.js" defer></script>
  <script src="/assets/candidate-hub.js" defer></script>
  <script src="/assets/candidate-family-hud.js" defer></script>
</head>
<body class="candidate-page candidate-hub-page analysis-page">
  <a class="analysis-skip" href="#analysis-main">{skip}</a>
  <div class="candidate-shell">
    {header}
    <nav class="candidate-hub-breadcrumb" aria-label="{site_label}"><a href="{home_path}">{COPY[language]["home"]}</a><span aria-hidden="true">/</span>{crumb}</nav>
    <main id="analysis-main" tabindex="-1">
{content}
    </main>
  </div>
  {render_candidate_hud(language, domains)}
</body>
</html>
"""
    return install_section_launcher(document, language)


def archive_content(language, records):
    section, _ = ARCHIVES[language]
    action = "Lire l’analyse" if language == "fr" else "Read the analysis"
    items = []
    for record in records:
        edition = record["editions"][language]
        path = article_paths(record)[language]
        items.append(f"""      <li class="candidate-hub-card analysis-entry">
        <h2><a href="{path}">{escape(edition["title"])}</a></h2>
        {metadata_line(record, language)}
        <p>{escape(edition["subtitle"])}</p>
        <a class="analysis-read-link" href="{path}" aria-label="{action} — {escape(edition["title"])}">{action} <span aria-hidden="true">→</span></a>
      </li>""")
    return f"""      <div class="candidate-hub-intro">
        <div class="candidate-hub-title-row"><h1>{section}</h1></div>
      </div>
      <ul class="analysis-directory">
{chr(10).join(items)}
      </ul>"""


def article_content(record, language, directory):
    edition = record["editions"][language]
    body = (directory / f"{language}.html").read_text(encoding="utf-8").strip()
    if record.get("figures"):
        charts = render_figures(
            load_json(directory / "data.json"), load_json(directory / f"figures.{language}.json"), language,
        )
        for name, chart in charts.items():
            marker = f"<!-- figure:{name} -->"
            if body.count(marker) != 1:
                raise ValueError(f"Expected one {marker} for {record['id']} ({language})")
            body = body.replace(marker, chart)
    if "<!-- figure:" in body:
        raise ValueError(f"Unresolved analysis figure for {record['id']} ({language})")
    return f"""      <article class="analysis-article" data-publication-id="{record["id"]}">
        <header class="analysis-heading">
          <h1>{escape(edition["title"])}</h1>
          <p class="analysis-deck">{escape(edition["subtitle"])}</p>
          {metadata_line(record, language)}
        </header>
        <div class="analysis-prose">
{body}
        </div>
      </article>"""


def build_pages(root):
    records = publications(root)
    # Counts belong to the shared HUD. Article evidence is read only from CONTENT.
    domains = int(re.search(r'id="fr27-hud-domains-value">([0-9]+)</strong>',
                           (root / "candidates/index.html").read_text(encoding="utf-8"))[1])
    pages = {}
    for language, path in archive_paths().items():
        pages[path] = render_page(language, archive_paths(), ARCHIVES[language][0],
                                  ARCHIVE_DESCRIPTION[language], archive_content(language, records), domains)
        for record in records:
            paths = article_paths(record)
            edition = record["editions"][language]
            directory = root / CONTENT / record["id"]
            pages[paths[language]] = render_page(
                language, paths, edition["title"], edition["subtitle"],
                article_content(record, language, directory), domains, record=record,
            )
    return pages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for route, document in build_pages(args.root).items():
        path = args.root / route.strip("/") / "index.html"
        if path.is_file() and path.read_text(encoding="utf-8") == document:
            continue
        if args.check:
            raise SystemExit(f"Stale analysis page: {route}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(document, encoding="utf-8", newline="\n")
        print(f"Built {route}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

