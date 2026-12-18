"""Build the static bilingual Analysis archive and article editions."""
import argparse
from hashlib import sha256
from html import escape, unescape
import json
from pathlib import Path
import re

from analysis_figures import date_label, render_figures
from candidate_hub import COPY, FR27_FAVICON_MARKUP, render_candidate_masthead, render_candidate_hud
from fr27_section_launcher import install_section_launcher
from analysis_links import (
    ARCHIVES, CONTENT, archive_paths, article_paths, publications, related_reading,
)

from urllib.parse import quote, urlencode

ROOT = Path(__file__).resolve().parent
ORIGIN = "https://france2027.app"
SITE_NAME = "France 2027 Signal Lab"
ARCHIVE_DESCRIPTION = {
    "fr": "Analyses sourcées de la présidentielle française de 2027.",
    "en": "Source-linked analysis of the 2027 French presidential election.",
}


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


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
    cover = record["editions"][language].get("cover") if record else None
    image = f'{ORIGIN}{cover["path"]}' if cover else f"{ORIGIN}/assets/og-cover.png"
    image_alt = cover["alt"] if cover else SITE_NAME
    dimensions = (
        '  <meta property="og:image:width" content="1200">\n'
        '  <meta property="og:image:height" content="630">\n' if cover else ""
    )
    share_script = '  <script src="/assets/analysis-share.js" defer></script>\n' if record else ""
    schema = {
        "@context": "https://schema.org",
        "@type": "Article" if record else "CollectionPage",
        "headline" if record else "name": title,
        "description": description,
        "inLanguage": language,
        "url": canonical,
        "publisher": {"@type": "Organization", "name": SITE_NAME},
    }
    if cover:
        schema["image"] = image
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
  <meta property="og:image:alt" content="{escape(image_alt)}">
{dimensions}{published}  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:title" content="{escape(title)}">
  <meta name="twitter:description" content="{escape(description)}">
  <meta name="twitter:image" content="{image}">
  <meta name="twitter:image:alt" content="{escape(image_alt)}">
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
{share_script}</head>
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
    from social_preview import with_preview
    return install_section_launcher(with_preview(document), language)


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


SHARE_COPY = {
    "en": ("Share this analysis", "Email", "Copy link", "Link copied.",
           "Copy the selected link manually.", "Article link", "Back to Analysis"),
    "fr": ("Partager cette analyse", "Courriel", "Copier le lien", "Lien copié.",
           "Copiez manuellement le lien sélectionné.", "Lien de l’analyse", "Retour aux analyses"),
}

SHARE_ICONS = {
    "x": '<path fill="currentColor" stroke="none" d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-5.214-6.817L4.99 21.75H1.68l7.73-8.835L1.25 2.25h6.828l4.713 6.231zm-1.161 17.52h1.833L7.095 4.126H5.127z"/>',
    "linkedin": '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M8 11v6m0-10h.01M12 17v-6m0 2a2.5 2.5 0 0 1 5 0v4"/>',
    "email": '<rect x="3.25" y="5.5" width="17.5" height="13" rx="1.7"/><path d="m4.6 7.1 7.4 5.75 7.4-5.75"/>',
    "copy": '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 5H6a2 2 0 0 0-2 2v10"/>',
}


def share_icon(name):
    return f'<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">{SHARE_ICONS[name]}</svg>'


def article_sharing(record, language):
    heading, email, copy, success, error, link_label, back = SHARE_COPY[language]
    canonical = ORIGIN + article_paths(record)[language]
    title = record["editions"][language]["title"]
    x = "https://x.com/intent/tweet?" + urlencode({"text": title, "url": canonical})
    linkedin = "https://www.linkedin.com/sharing/share-offsite/?" + urlencode({"url": canonical})
    mailto = "mailto:?" + urlencode({"subject": title, "body": canonical}, quote_via=quote)
    return f"""        <div class="analysis-end">
          <section class="analysis-share" data-analysis-share aria-labelledby="analysis-share-title"
            data-copy-success="{escape(success)}" data-copy-error="{escape(error)}">
            <h2 id="analysis-share-title">{heading}</h2>
            <div class="analysis-share-controls">
              <a class="candidate-hub-more analysis-share-control" href="{escape(x)}" target="_blank" rel="noopener noreferrer" aria-label="X">{share_icon('x')}</a>
              <a class="candidate-hub-more analysis-share-control" href="{escape(linkedin)}" target="_blank" rel="noopener noreferrer">{share_icon('linkedin')}LinkedIn</a>
              <a class="candidate-hub-more analysis-share-control" href="{escape(mailto)}">{share_icon('email')}{email}</a>
              <button class="candidate-hub-more analysis-share-control" type="button" data-copy-link hidden>{share_icon('copy')}{copy}</button>
            </div>
            <label class="analysis-copy-fallback" data-copy-fallback hidden>{escape(link_label)}
              <input type="url" readonly value="{escape(canonical)}">
            </label>
            <p class="analysis-share-status" role="status"></p>
          </section>
          <a class="analysis-return" href="{archive_paths()[language]}"><span aria-hidden="true">←</span> {back}</a>
        </div>"""


def chart_actions(record, language, chart, root):
    """Use the existing heading ID so old links and graphic descriptions stay valid."""
    match = re.search(r'<h3 id="([a-z0-9-]+)-title">([^<]+)</h3>', chart)
    if not match or chart.count("</figcaption>") != 1:
        raise ValueError(f"Missing chart title or caption for {record['id']}")
    key, title = match.groups()
    anchor = f"{key}-title"
    url = f"{ORIGIN}{article_paths(record)[language]}#{anchor}"
    published = record.get("published_on")
    day = date_label(published, language, year=True) if published else ""
    citation = " — ".join(filter(None, [
        SITE_NAME, unescape(title), record["editions"][language]["title"], day, url,
    ]))
    # A change to the chart, its source, date or route cannot leave a stale image linked.
    digest = sha256((chart + "\n" + citation).encode()).hexdigest()[:16]
    asset = f'/assets/analysis/{record["id"]}/charts/{key}.{language}.{digest}.png'
    fr = language == "fr"
    link = "Lien du graphique" if fr else "Chart link"
    copy = "Copier le lien" if fr else "Copy link"
    cite = "Copier la référence" if fr else "Copy citation"
    copied = "Copié." if fr else "Copied."
    manual = "Copiez le texte sélectionné." if fr else "Copy the selected text."
    png = "Télécharger le PNG" if fr else "Download PNG"
    download = ""
    if (root / asset.lstrip("/")).is_file():
        filename = f'FR27-{record["id"]}-{key}-{language}.png'
        download = f'<a class="chart-download" href="{asset}" download="{filename}">{png}</a>'
    controls = f"""    <div class="chart-actions" role="group" aria-labelledby="{anchor}"
         data-chart-asset="{asset}" data-chart-date="{escape(day)}"
         data-success="{copied}" data-manual="{manual}">
      <div class="chart-buttons">
        <a class="chart-link" href="{url}">{link}</a>
        <button type="button" data-chart-copy="{url}" hidden>{copy}</button>
        <button type="button" data-chart-copy="{escape(citation)}" hidden>{cite}</button>
        {download}
      </div>
      <input type="text" readonly hidden aria-label="{manual}">
      <span role="status"></span>
    </div>"""
    return chart.replace("</figcaption>", controls.lstrip() + "\n  </figcaption>")


def article_content(record, language, directory, records=(), *, root=ROOT):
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
            body = body.replace(marker, chart_actions(record, language, chart, root))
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
{article_sharing(record, language)}
{related_reading(records, language, record.get("candidate_id"), current=record)}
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
                article_content(record, language, directory, records, root=root), domains, record=record,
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
