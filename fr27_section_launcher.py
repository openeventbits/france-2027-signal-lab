"""Canonical static section disclosure for FR27 masthead hosts.

Builders render links on the server; the shared JavaScript only controls disclosure.
The CLI refreshes the authored dashboard and Polling hub shells, idempotently.
"""
from __future__ import annotations

from introduction_links import ROUTES as INTRODUCTIONS

import argparse
import re
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
# One registry owns order, localized labels, and route prefixes (including history).
FAMILIES = (
    ("candidates", ("CANDIDATS", "/candidates/"), ("CANDIDATES", "/en/candidates/")),
    ("polls", ("SONDAGES", "/sondages/"), ("POLLS", "/en/sondages/")),
    ("issues", ("ENJEUX", "/enjeux/"), ("ISSUES", "/en/issues/")),
    ("agenda", ("AGENDA", "/agenda/"), ("AGENDA", "/en/agenda/")),
    ("analysis", ("ANALYSES", "/analyses/"), ("ANALYSIS", "/en/analysis/")),
)
FIRST_ROUND_DATE = "2027-04-11"
ELECTION_DATE_COPY = {
    "fr": ("11 avr. 2027", "date annoncée", "Le décret de convocation fixera les dates du scrutin."),
    "en": ("11 Apr 2027", "announced date", "The decree convening voters will set the voting dates."),
}


def qualify_election_countdowns(document: str, language: str) -> str:
    """Qualify the family clocks and refresh inherited date attributes."""
    date, status, legal = ELECTION_DATE_COPY[language]
    label = f"{date} · {status}"
    document = re.sub(
        r'(<div class="candidate-countdown-date">)<span(?: aria-label="[^"]*")?>[^<]*</span>',
        lambda match: f'{match[1]}<span aria-label="{label}. {legal}">{label}</span>',
        document,
    )
    return re.sub(
        r'<time class="fr27-countdown-date" datetime="[^"]*"(?: aria-label="[^"]*")?>[^<]*</time>',
        f'<time class="fr27-countdown-date" datetime="{FIRST_ROUND_DATE}" '
        f'aria-label="{label}. {legal}">{label}</time>',
        document,
    )

ELECTION_CALENDAR_ASSET = '  <script src="/assets/fr27-election-calendar.js" defer></script>'
ANALYTICS = '  <script src="/assets/fr27-analytics.js" defer></script>'
ASSETS = '''  <link rel="stylesheet" href="/assets/fr27-section-launcher.css">
  <script src="/assets/fr27-section-launcher.js" defer></script>''' + '\n' + ANALYTICS


def family_for_path(path: str) -> str | None:
    path = urlsplit(path).path
    for family, fr, en in FAMILIES:
        if any(path == route.rstrip("/") or path.startswith(route) for _, route in (fr, en)):
            return family
    return None


def render_section_menu(language: str, path: str) -> str:
    if language not in {"fr", "en"}:
        raise ValueError("unsupported launcher language")
    active = family_for_path(path)
    label = "Sections du site" if language == "fr" else "Site sections"
    rows = []
    for family, fr, en in FAMILIES:
        text, route = fr if language == "fr" else en
        current = ' aria-current="true"' if family == active else ""
        rows.append(f'        <a class="fr27-section-row" href="{route}" data-section-family="{family}"{current}>'
                    f'<span class="fr27-section-label">{text}</span></a>')
    return ('<!-- FR27_SECTION_MENU_START -->\n'
            f'      <nav class="fr27-section-menu" id="fr27-section-menu" aria-label="{label}" hidden>\n'
            + "\n".join(rows) + '\n      </nav>\n      <!-- FR27_SECTION_MENU_END -->')


def _button(mark_class: str, icon: str, language: str) -> str:
    label = "Explorer les sections" if language == "fr" else "Explore sections"
    return (f'<button class="{mark_class} fr27-section-launcher-trigger" type="button" '
            f'aria-label="{label}" aria-expanded="false" aria-controls="fr27-section-menu">'
            f'<span class="fr27-section-icon" aria-hidden="true">{icon}</span>'
            '<span class="fr27-section-caret" aria-hidden="true"></span></button>')


def _finish_header(header: str, language: str, path: str) -> str:
    if "data-fr27-section-launcher" not in header:
        header = re.sub(r'(<header\b[^>]*)(>)', r'\1 data-fr27-section-launcher\2', header, count=1)
    menu = render_section_menu(language, path)
    if "<!-- FR27_SECTION_MENU_START -->" in header:
        return re.sub(r'<!-- FR27_SECTION_MENU_START -->.*?<!-- FR27_SECTION_MENU_END -->',
                      lambda _: menu, header, count=1, flags=re.DOTALL)
    return header.replace("</header>", f"{menu}\n    </header>", 1)


def prepare_section_header(header: str, language: str, path: str) -> str:
    """Thin static-shell adapter: retain the authored SVG, Home link and controls."""
    brand = re.search(r'<a class="candidate-brand"[^>]*>.*?</a>', header, re.DOTALL)
    if not brand:
        raise ValueError("launcher requires the authored Home wordmark")
    # A section wordmark is always a home link, even in inherited polling shells.
    wordmark = re.sub(r'href="[^"]*"', f'href="{INTRODUCTIONS[language]}"', brand.group(), count=1)
    header = header[:brand.start()] + wordmark + header[brand.end():]
    brand = re.search(r'<a class="candidate-brand"[^>]*>.*?</a>', header, re.DOTALL)
    mark = re.search(r'<span class="candidate-mark"[^>]*>(.*?)</span>', brand.group(), re.DOTALL)
    if mark:
        wordmark = brand.group().replace(mark.group(), "").replace("\n        \n", "\n")
        replacement = ('<!-- FR27_SECTION_BRAND_START -->\n'
                       '      <div class="fr27-masthead-brand">\n'
                       f'        {_button("candidate-mark", mark[1], language)}\n'
                       f'        {wordmark}\n      </div>\n      <!-- FR27_SECTION_BRAND_END -->')
        header = header[:brand.start()] + replacement + header[brand.end():]
    else:
        button = re.search(r'<button class="candidate-mark fr27-section-launcher-trigger".*?</button>', header, re.DOTALL)
        if not button:
            raise ValueError("launcher requires one authored signal tile")
        icon = re.search(r'<svg\b.*?</svg>', button.group(), re.DOTALL)
        if not icon:
            raise ValueError("launcher signal SVG is missing")
        header = header[:button.start()] + _button("candidate-mark", icon.group(), language) + header[button.end():]
    return _finish_header(header, language, path)


def prepare_dashboard_header(header: str, language: str) -> str:
    """Dashboard adapter leaves brand-copy, tools and shell geometry intact."""
    home = "Accueil" if language == "fr" else "Home"
    header = re.sub(
        r'<h1>(?:<a class="dashboard-brand"[^>]*>)?(FRANCE 2027 <span>SIGNAL LAB</span>)(?:</a>)?</h1>',
        lambda m: f'<h1><a class="dashboard-brand" href="{INTRODUCTIONS[language]}" '
                  f'aria-label="France 2027 Signal Lab — {home}">{m[1]}</a></h1>',
        header, count=1,
    )
    mark = re.search(r'<div class="mark" aria-hidden="true">(.*?)</div>', header, re.DOTALL)
    if mark:
        header = header[:mark.start()] + _button("mark", mark[1], language) + header[mark.end():]
    else:
        button = re.search(r'<button class="mark fr27-section-launcher-trigger".*?</button>', header, re.DOTALL)
        if not button:
            raise ValueError("dashboard launcher requires one authored signal tile")
        icon = re.search(r'<span class="fr27-section-icon" aria-hidden="true">(.*?)</span>', button.group(), re.DOTALL)
        if not icon:
            raise ValueError("dashboard signal SVG is missing")
        header = header[:button.start()] + _button("mark", icon[1], language) + header[button.end():]
    return _finish_header(header, language, "/en/" if language == "en" else "/")


def install_section_launcher(document: str, language: str) -> str:
    canonical = re.search(r'<link\b[^>]*rel="canonical"[^>]*href="([^"]+)"', document)
    if not canonical:
        raise ValueError("launcher requires a canonical route")
    document, count = re.subn(
        r'<header class="(?:candidate-masthead|masthead)".*?</header>',
        lambda match: prepare_section_header(match.group(), language, canonical[1])
        if match.group().startswith('<header class="candidate-masthead"')
        else prepare_dashboard_header(match.group(), language),
        document, count=1, flags=re.DOTALL,
    )
    if count != 1:
        raise ValueError("launcher requires exactly one masthead")
    if '/assets/fr27-section-launcher.css"' not in document:
        document = document.replace("</head>", ASSETS + "\n</head>", 1)
    # The dashboards already own their early adapter. Upgrade authored hubs too.
    if "fr27-analytics.js" not in document:
        anchor = '<script src="/assets/fr27-section-launcher.js" defer></script>'
        document = document.replace(anchor, anchor + "\n" + ANALYTICS, 1)
    is_dashboard = urlsplit(canonical[1]).path in {"/", "/en/"}
    calendar_asset = ELECTION_CALENDAR_ASSET.replace(" defer", "") if is_dashboard else ELECTION_CALENDAR_ASSET
    if '/assets/fr27-election-calendar.js"' not in document:
        document = document.replace('<head>', f'<head>\n{calendar_asset}', 1)
    elif is_dashboard:
        # The dashboard clock is initialized by an inline script.
        document = document.replace(ELECTION_CALENDAR_ASSET, calendar_asset, 1)
    return qualify_election_countdowns(document, language)


def rendered_section_pages(root: Path):
    """Find static family pages that already use the shared masthead."""
    for _, fr, en in FAMILIES:
        for language, (_, route) in (("fr", fr), ("en", en)):
            for path in sorted((root / route.strip("/")).rglob("index.html")):
                yield language, path.relative_to(root)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--all-pages", action="store_true", help="Refresh the launcher on existing static family pages")
    args = parser.parse_args()
    pages = [("fr", Path("index.html")), ("en", Path("en/index.html"))]
    if args.all_pages:
        pages.extend(rendered_section_pages(args.root))
    else:
        pages.extend((("fr", Path("sondages/index.html")), ("en", Path("en/sondages/index.html"))))
    for language, relative in pages:
        target = args.root / relative
        source = target.read_text(encoding="utf-8")
        if args.all_pages and "<!-- FR27_SECTION_MENU_START -->" not in source:
            continue
        rendered = install_section_launcher(source, language)
        if args.check:
            if rendered != source:
                raise SystemExit(f"stale authored launcher: {relative}")
        elif rendered != source:
            target.write_text(rendered, encoding="utf-8", newline="\n")
            print(f"refreshed authored shell {relative}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
