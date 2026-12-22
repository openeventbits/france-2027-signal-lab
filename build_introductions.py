"""Generate the introductory pages and verify their separate sharing images.

Run with --check to verify without Chromium or writes. Fresh graphics use
the existing Windows Chromium environment, with all network requests blocked.
"""

import argparse
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from html import escape as h
import json
from pathlib import Path
import re
import unicodedata
import math

from lxml import html

from analysis_links import publications, article_paths
from fr27_section_launcher import FAMILIES
from introduction_links import ROUTES

ROOT = Path(__file__).resolve().parent
ASSETS = Path("assets/intro")
live = "https://france2027.app"
source = "https://github.com/openeventbits/france-2027-signal-lab"


def canonical(lang):
    return live + ROUTES[lang]


def surname(name):
    # Keep Le/La with the family name and disregard French de/d’ for filing.
    parts = name.split(maxsplit=1)
    family = re.sub(r"^(?:de +|d['’])", "", parts[-1], flags=re.I)
    return by_name(family), by_name(name)


brand = "France 2027 Signal Lab"


def by_name(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if not unicodedata.combining(c))


def media_window(history, today):
    period = history["period"]
    if period["day_boundary"] != "UTC":
        raise ValueError("Expected UTC publication dates")
    end = min(date.fromisoformat(period["end_date"]), today - timedelta(days=1))
    first = date.fromisoformat(period["start_date"])
    rows = {}
    for point in history["corpus"]["daily"]:
        day = date.fromisoformat(point["date"])
        if not first <= day <= end:
            continue
        if day in rows:
            raise ValueError("Duplicate media date")
        n, p = point.get("item_count"), point.get("publisher_count")
        if n is not None and (type(n) != int or n < 0):
            raise ValueError("Bad daily count")
        if p is not None and (type(p) != int or p < 0 or n is not None and p > n):
            raise ValueError("Bad publisher count")
        rows[day] = point
    days = (end - timedelta(days=k) for k in reversed(range(90)))
    return [rows.get(day, {"date": day.isoformat()}) for day in days]


paths = {
    "next": "M4 12h16m-7-7 7 7-7 7",
    "down": "M12 4v16m-6-6 6 6 6-6",
    "open": "M5 19 19 5M6 5h13v13",
    "people": "M15.5 20v-1a5 5 0 0 0-5-5H7a5 5 0 0 0-5 5v1 M8.8 4a3.5 3.5 0 1 0 .01 7 3.5 3.5 0 0 0-.01-7 M16 4.4a3.4 3.4 0 0 1 0 6.4M18 14a5 5 0 0 1 4 5v1",
    "poll": "M3 20h18M5 16v-6m7 6V3m7 13V7",
    "issue": "m12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5",
    "agenda": "M4 5h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1M3 10h18M8 3v4m8-4v4M8 14h2m4 0h2m-8 3h2",
    "rss": "M4 4a16 16 0 0 1 16 16M4 10a10 10 0 0 1 10 10M5.5 17a1.5 1.5 0 1 0 .01 3 1.5 1.5 0 0 0-.01-3",
    "plus": "M5 12h14M12 5v14",
    "coverage": "M1 12h4l3-8 5 16 4-12 2 4h4",
    "menu": "M3 7h18M3 17h18",
    "grid": "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
}


def icon(name):
    return f'<svg class="i {name}" aria-hidden="true"><use href="#i-{name}"/></svg>'


symbols = "".join(
    f'<symbol id="i-{name}" viewBox="0 0 24 24"><path d="{d}"/></symbol>'
    for name, d in paths.items()
    if name != "grid"
)


def documents(root, today):
    def read(path):
        return (root / path).read_text("utf8")

    def data(name):
        return json.loads(read(name + ".json"))

    mark = read(ASSETS / "signal.svg").strip()
    history = data("issue_coverage_history")
    daily = media_window(history, today)
    polls = data("poll_explorer")
    metrics = polls["default_2027"]["metrics"]
    waves = [
        (w, sum(s["election_scope"] != "retrospective_2022_revote" for s in w["scenarios"]))
        for w in polls["waves"]
    ]
    if metrics["wave_count"] != sum(n > 0 for _, n in waves) or metrics["scenario_count"] != sum(
        n for _, n in waves
    ):
        raise ValueError("Inconsistent default polling projection")
    recent = sorted([(w, n) for w, n in waves if n], key=lambda v: v[0]["fieldwork_end"], reverse=True)[
        :3
    ]
    articles = publications(root)[:2]
    issues = {
        row["issue_id"]: row
        for row in data("issue_pages_manifest")["pages"]
        if row["lifecycle"] == "current"
    }
    agenda = [row for row in data("agenda_pages_manifest")["pages"] if row["lifecycle"] == "current"]
    labels = {x["id"]: x["labels"] for x in history["issues"]}

    return {
        lang: render(lang, root, mark, daily, metrics, recent, articles, issues, agenda, labels)
        for lang in ROUTES
    }


def candidate_profile_links(directory, root, candidate_path):
    profiles = []
    for card in directory.xpath("//*[@data-candidate-card]"):
        name = card.get("data-candidate-name")
        candidate_id = card.get("data-candidate-id", "")
        if not name or not name.strip() or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", candidate_id):
            raise ValueError(f"Invalid candidate identity in {candidate_path}: {candidate_id!r}, {name!r}")
        links = card.xpath(".//a[contains(concat(' ', normalize-space(@class), ' '), ' candidate-hub-open ')]")
        expected = f"{candidate_path}{candidate_id}/"
        if len(links) != 1 or links[0].get("href") != expected:
            raise ValueError(f"Expected exactly one candidate dossier link to {expected}")
        url = links[0].get("href")

        pictures = card.xpath(".//img/@srcset")
        if pictures:
            src = pictures[0].split()[0]
            if not src.startswith("/assets/candidates/thumbs/") or not (root / src[1:]).is_file():
                raise ValueError(f"Missing portrait: {src}")
            pic = f'<img src="{h(src)}" alt="" width="38" height="38" loading="lazy" decoding="async">'
        else:
            initials = card.xpath('.//span[@class="candidate-hub-portrait-fallback"]/text()')[0]
            pic = f'<span class="initials" aria-hidden="true">{h(initials)}</span>'
        profiles.append((surname(name), f'<li><a href="{live+h(url)}">{pic}{h(name)}</a></li>'))
    return [markup for _, markup in sorted(profiles)]


def render(lang, root, mark, daily, metrics, recent, articles, issues, agenda, labels):
    fr = lang == "fr"

    def t(a, b):
        return a if fr else b

    def fmt(n):
        return f"{n:,}".replace(",", t(" ", ","))

    months = t(
        "janv. févr. mars avr. mai juin juil. août sept. oct. nov. déc.",
        "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec",
    ).split()

    def stamp(day, year=True):
        d = date.fromisoformat(day)
        return f"{d.day} {months[d.month-1]}" + (f" {d.year}" if year else "")

    def period(start, end):
        if start == end:
            return stamp(end)
        if start[:7] == end[:7]:
            return str(int(start[-2:])) + "–" + stamp(end)
        return stamp(start, start[:4] != end[:4]) + " – " + stamp(end)

    dash = live + t("/", "/en/")
    routes = {k: live + t(a, b)[1] for k, a, b in FAMILIES}
    nav = "".join(f'<a href="{routes[k]}">{h(t(a,b)[0].capitalize())}</a>' for k, a, b in FAMILIES)
    feed = routes["analysis"] + "feed.xml"

    def link(url, label, arrow="next", context=""):
        if context:
            label += f'<span class="sr"> {h(context)}</span>'
        return f'<a class="link" href="{h(url)}">{label}{icon(arrow)}</a>'

    rss = f'<a class="rss" href="{feed}">{icon("rss")}{t("Flux RSS","RSS feed")}</a>'
    social = t("Présidentielle française de 2027", "France’s 2027 presidential election")
    title = (
        t(
            "Présidentielle 2027 – comprendre la campagne",
            "France’s 2027 election – a guide to the campaign",
        )
        + " | "
        + brand
    )
    desc = t(
        "Découvrez le suivi indépendant de la présidentielle française de 2027, des sondages aux débats de campagne, avec dossiers, analyses et sources.",
        "Explore independent research on France’s 2027 presidential election, from polls and campaign developments to media coverage, policy debates and sources.",
    )
    schema = {
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": title,
        "url": canonical(lang),
        "description": desc,
        "inLanguage": lang,
        "isPartOf": {"@type": "WebSite", "name": brand, "url": live + "/"},
        "about": {"@type": "Thing", "name": social},
        "significantLink": [dash, *routes.values()],
    }
    candidate_path = routes["candidates"].removeprefix(live)
    directory = html.fromstring((root / candidate_path.lstrip("/") / "index.html").read_text("utf8"))
    profiles = candidate_profile_links(directory, root, candidate_path)

    def topic(rows):
        return "".join(
            f'<li><a href="{live+h(u)}">{h(label)}{icon("next")}</a></li>'
            for label, u in sorted(rows, key=lambda p: by_name(p[0]))
        )

    topics = topic([(labels[k][lang], v["page_path_" + lang]) for k, v in issues.items()])
    events = topic([(v["labels"][lang], v["page_path_" + lang]) for v in agenda])
    sections = [
        ("people", len(profiles), t("Personnalités suivies", "Political figures tracked"), "candidates"),
        (
            "poll",
            metrics["wave_count"],
            t("Vagues de sondage au 1ᵉʳ tour · 2027", "First-round polling waves · 2027"),
            "polls",
        ),
        ("issue", len(issues), t("Enjeux suivis", "Policy issues tracked"), "issues"),
        ("agenda", len(agenda), t("Thèmes de campagne", "Campaign themes"), "agenda"),
    ]
    definitions = [
        t(
            "Dossiers disponibles, y compris les candidatures envisagées.",
            "Profiles include potential candidates.",
        ),
        t(
            "Une vague peut comporter plusieurs scénarios. La vue 2027 exclut les reconstitutions du scrutin de 2022, qui restent dans les archives complètes.",
            "A wave can include several scenarios. The 2027 view excludes hypothetical reruns of 2022, which remain in the full archive.",
        ),
        t(
            "Sujets de politique publique suivis dans les médias.",
            "Public policy topics monitored in the media.",
        ),
        t(
            "Thèmes de l’agenda politique, distincts des sujets de fond.",
            "Themes of campaign activity, separate from policy issues.",
        ),
    ]
    stats = "".join(
        f'<a href="{routes[key]}" aria-describedby="def-{key}">{icon(sym)}<span class="number">{fmt(n)}</span><span class="stat-label">{label}</span>{icon("open")}</a>'
        for sym, n, label, key in sections
    )
    definitions_html = "".join(
        f'<p><strong>{row[2]}</strong> · <span id="def-{row[-1]}">{definition}</span></p>'
        for row, definition in zip(sections, definitions)
    )

    def graph(span):
        series = daily[-span:]
        known = [d for d in series if d.get("item_count") is not None]
        total = sum(d["item_count"] for d in known)
        highest = max((d["item_count"] for d in known), default=0)
        peaks = [d["date"] for d in known if d["item_count"] == highest]
        partial = len(known) != span
        step = max(10, math.ceil(highest / 40) * 10)
        limit = step * 4
        ticks = "".join(f'<span style="bottom:{i*25}%"><b>{i*step}</b></span>' for i in range(5))

        def count(n):
            return f"{fmt(n)} article" + ("" if n == 1 else "s")

        def tooltip(row):
            n, p = row.get("item_count"), row.get("publisher_count")
            text = stamp(row["date"]) + " · "
            if n is None:
                return text + t("Données manquantes", "Data unavailable")
            text += count(n)
            if p is not None:
                text += " · " + fmt(p) + " " + t("média", "publisher") + ("" if p == 1 else "s")
            return text

        def bar(row):
            n = row.get("item_count")
            state = "missing" if n is None else "zero" if n == 0 else ""
            flag = f' class="{state}"' if state else ""
            return f'<i{flag} style="--n:{n or 0}" data-label="{tooltip(row)}"></i>'

        # The shorter range reuses the tail of the same static time series.
        bars = "".join(map(bar, series)) if span == len(daily) else ""
        if highest:
            day = date.fromisoformat(peaks[0])
            month = t(
                "janvier février mars avril mai juin juillet août septembre octobre novembre décembre",
                "January February March April May June July August September October November December",
            ).split()[day.month - 1]
            when = f"{day.day} {month}" + (
                f" {day.year}" if series[0]["date"][:4] != series[-1]["date"][:4] else ""
            )
            peak = (
                t("Pic observé", "Observed peak") if partial else t("Pic de couverture", "Peak coverage")
            )
            peak += " · " + count(highest) + t(" le ", " on ") + when
            if len(peaks) == 2:
                peak += t(" et le ", " and ") + stamp(
                    peaks[1], series[0]["date"][:4] != series[-1]["date"][:4]
                )
            elif len(peaks) > 2:
                peak += t(f" et {len(peaks)-1} autres jours", f" and {len(peaks)-1} other days")
        else:
            peak = (
                t("Aucun article les jours observés", "No articles on observed days")
                if known
                else t("Aucune observation disponible", "No observations available")
            )
        dates = "".join(
            f'<span style="left:{(round(i*(span-1)/4)+.5)*100/span:.2f}%">{stamp(series[round(i*(span-1)/4)]["date"],False)}</span>'
            for i in range(5)
        )
        subtitle = t(
            "articles recensés par date de publication (UTC)",
            "articles tracked by publication date (UTC)",
        )
        missing_note = ""
        if partial:
            missing_note = (
                "<p>"
                + t(
                    "Les repères orange indiquent les jours sans données. Les totaux portent uniquement sur les jours observés.",
                    "Orange marks indicate missing days. Totals include only observed days.",
                )
                + "</p>"
            )
        amount = fmt(total) if known else "—"
        if partial:
            subtitle = t(
                f"articles · {len(known)} jours sur {span} observés (UTC)",
                f"articles · {len(known)} of {span} days observed (UTC)",
            )
        if total == 1:
            subtitle = subtitle.replace("articles recensés", "article recensé").replace(
                "articles", "article"
            )
        info = f'{amount} {subtitle} · {peak} · {period(series[0]["date"], series[-1]["date"])}'
        return f"""<div id="days-{span}" class="figure" {'hidden' if span!=90 else ''}>
        <p class="units"><b>{amount}</b> {subtitle}</p>
        <div class="plot">
          <div class="scale" aria-hidden="true">{ticks}</div>
          <div class="bars" style="--limit:{limit}" aria-hidden="true">{bars}</div>
          <div class="tooltip" hidden aria-hidden="true"></div>
          <input type="range" min="0" max="{span-1}" value="{span-1}" aria-label="{t('Articles par jour, flèches pour changer de date','Daily articles, arrow keys to change date')}" aria-valuetext="{tooltip(series[-1])}" aria-describedby="range-{span}">
          <span class="sr" id="range-{span}">{info}</span>
        </div>
        <div class="dates" aria-hidden="true">{dates}</div>
        <p class="peak">{peak}</p>
        <div class="chart-foot"><span>{period(series[0]["date"],series[-1]["date"])}</span>
        <details class="dataset"><summary>{t('Explorer les données','Explore the data')}{icon('down')}</summary>
        <div class="note"><p>{t('Chaque barre compte les articles de campagne retenus dans les médias suivis, par jour de publication complet en UTC. Le survol, le toucher ou les flèches indiquent le nombre de médias distincts quand il est disponible. Le fichier contient aussi l’historique des enjeux.','Each bar counts campaign articles in the monitored outlets by full UTC publication day. Hover, tap or use the arrow keys for distinct publisher counts where available. The file also contains the issue history.')}</p>
        {missing_note}{link(live+'/issue_coverage_history.json',t('Données sources (JSON)','Source data (JSON)'),'open')}</div></details></div></div>"""

    poll_rows = ""
    for wave, num in recent:
        dates = period(wave["fieldwork_start"], wave["fieldwork_end"])
        poll_rows += f"""<li><a href="{live+h(wave['page_path_'+lang])}"><strong>{h(wave['pollster'])}</strong><span><span class="sr">{t('Terrain','Fieldwork')} </span>{dates}</span>
        <span><span class="sr">{t('Premier tour','First round')} </span>{num} {t('scénario','scenario')}{'s' if num>1 else ''}</span>{icon('next')}</a></li>"""
    stories = ""
    for rec in articles:
        ed = rec["editions"][lang]
        stories += f"""<li><a href="{live+h(article_paths(rec)[lang])}"><time datetime="{rec['published_on']}">{stamp(rec['published_on'])}</time>
        <span>{h(ed['title'])}</span><p>{h(re.split(r'(?<=[.!?])\s+',ed['subtitle'].strip(),1)[0])}</p>{icon('next')}</a></li>"""

    def category(name, details, body, style):
        return f"""<details><summary><span><b>{name}</b><span>{details}</span></span>{icon('plus')}</summary><ul class="{style}">{body}</ul></details>"""

    body = f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>{h(title)}</title>
<meta name="description" content="{h(desc)}">
<meta name="theme-color" content="#061321">
<link rel="canonical" href="{canonical(lang)}">
<link rel="alternate" hreflang="fr" href="{canonical('fr')}">
<link rel="alternate" hreflang="en" href="{canonical('en')}">
<link rel="alternate" hreflang="x-default" href="{canonical('fr')}">
<link rel="alternate" type="application/rss+xml" title="{brand} — {t('Analyses','Analysis')}" href="{feed}">
<meta property="og:locale" content="{t('fr_FR','en_GB')}">
<meta property="og:locale:alternate" content="{t('en_GB','fr_FR')}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="{brand}">
<meta property="og:title" content="{h(title)}">
<meta property="og:description" content="{h(desc)}">
<meta property="og:url" content="{canonical(lang)}">
<meta property="og:image" content="{live}/assets/intro/share-{lang}.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:type" content="image/png">
<meta property="og:image:alt" content="{brand} — {social}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{h(title)}">
<meta name="twitter:description" content="{h(desc)}">
<meta name="twitter:image" content="{live}/assets/intro/share-{lang}.png">
<meta name="twitter:image:alt" content="{brand} — {social}">
<script type="application/ld+json">{json.dumps(schema,ensure_ascii=False)}</script>
<link rel="icon" href="/assets/intro/signal.svg">
<link rel="stylesheet" href="/assets/intro/style.css">
<script>document.documentElement.classList.add('js')</script>
<script src="/assets/intro/intro.js" defer></script>
</head>
<body id="top">
<svg width="0" height="0" style="position:absolute" aria-hidden="true">{symbols}</svg>
<a href="#main" class="skip">{t('Aller au contenu','Skip to content')}</a>
<header>
 <div class="wrap mast">
  <a class="brand" href="#top">{mark}<span>{brand}</span></a>
  <button type="button" class="toggle" aria-expanded="false" aria-controls="main-nav" aria-label="Menu">{icon('menu')}</button>
  <nav id="main-nav" aria-label="{t('Navigation principale','Main navigation')}">{nav}</nav>
  <nav class="languages" aria-label="{t('Langue','Language')}"><a href="{ROUTES['fr']}" lang="fr" aria-label="Français" {t('aria-current="page"','')}>FR</a><a href="{ROUTES['en']}" lang="en" aria-label="English" {t('','aria-current="page"')}>EN</a></nav>
 </div>
</header>
<main id="main">
 <div class="night">
  <div class="wrap">
   <div class="lead">
    <div class="opening">
     <p class="eyebrow">{t('Observatoire indépendant','Independent election monitor')}</p>
     <h1>{t('Présidentielle <br>française de <em>2027</em>','France’s <em>2027</em> <br>presidential election')}</h1>
     <p class="intro">{t('Suivez l’évolution de la présidentielle française à travers les sondages, les dynamiques de campagne, la couverture médiatique et les enjeux du débat public. Explorez les données et leurs sources.','Track France’s presidential race through polling, campaign developments, media coverage and the issues shaping public debate. Explore the data and the sources behind it.')}</p>
     <div class="actions"><a class="primary" href="{dash}">{t('Ouvrir le tableau de bord','Open interactive dashboard')}{icon('next')}</a>
       <a class="approach" href="#method">{t('Notre méthode','Our approach')}{icon('down')}</a></div>
    </div>
    <section aria-labelledby="media" class="media">
     <div class="chart-head"><h2 id="media">{icon('coverage')}{t('La campagne dans les médias','Campaign media coverage')}</h2>
     <div class="switch" role="group" aria-label="{t('Période','Period')}">{''.join(f'<button type="button" aria-controls="days-{n}" aria-label="{n} {t("jours","days")}" aria-pressed="{"true" if n==90 else "false"}">{n} {t("j","d")}</button>' for n in [30,90])}</div></div>
     <span class="sr" id="period-readout" role="status"></span>{graph(90)}{graph(30)}
    </section>
   </div>
   <nav aria-label="{t('Périmètre du suivi','Research coverage')}" class="stats">{stats}</nav>
  </div>
 </div>
 <div class="wrap news">
  <section class="surveys">
   <div class="head"><h2>{t('Derniers sondages','Latest polls')}</h2>{link(routes['polls'],t('Tout voir','All polls'),context=t('— sondages',''))}</div>
   <div class="columns"><span>{t('Institut','Pollster')}</span><span>{t('Terrain','Fieldwork')}</span><span>{t('Premier tour','First round')}</span></div>
   <ul>{poll_rows}</ul>
   <div class="under">{link(routes['polls']+'#poll-coverage',t('Sources et couverture des sondages','Polling sources and coverage'),'open')}</div>
  </section>
  <section class="research">
   <div class="head"><h2>{t('Analyses et recherches','Research &amp; analysis')}</h2>{link(routes['analysis'],t('Archives','Archive'),context=t('des analyses','of original research'))}</div>
   <ul>{stories}</ul><div class="under">{rss.replace(t('Flux RSS','RSS feed'),t('Suivre les nouvelles analyses par RSS','Follow new analysis via RSS'))}</div>
  </section>
 </div>
 <section class="browse" aria-labelledby="explore">
  <div class="wrap split">
   <div><p class="eyebrow">{t('Répertoire','Directory')}</p><h2 id="explore">{t('Explorer la campagne','Explore the campaign')}</h2>
   <p>{t('Explorez les dossiers par personnalité ou par sujet. Dans le tableau de bord, retrouvez les faits de campagne, les dates à venir et les duels testés au second tour.','Browse by person or topic. The dashboard brings together campaign developments, upcoming events and second-round polling scenarios.')}</p>
   <div class="shortcuts">{link(dash+'#what-changed-title',t('Actualités','Campaign updates'))}{link(dash+'#signal-events',t('Calendrier électoral','Election calendar'),context=t('— onglet du tableau de bord','— dashboard tab'))}{link(dash+'#signal-runoff',t('Duels du second tour','Runoff scenarios'),context=t('— onglet du tableau de bord','— dashboard tab'))}</div></div>
   <div class="directory">
   {category(t('Personnalités suivies','Political figures'),t('Statut de la candidature, sondages et couverture médiatique','Candidacy status, polling and media coverage'),''.join(profiles),'profiles')}
   {category(t('Enjeux de fond','Policy issues'),t('Place des grands sujets dans la presse française','Coverage of policy debates in French media'),topics,'topics')}
   {category(t('Agenda politique','Campaign agenda'),t('Candidatures, soutiens et stratégies des partis','Candidacies, endorsements and party strategy'),events,'topics')}
   </div>
  </div>
 </section>
 <section class="wrap split method" id="method" aria-labelledby="about">
  <div><p class="eyebrow">{t('À propos','About')}</p><h2 id="about">{brand}</h2>
  <p>{t('France 2027 Signal Lab est un observatoire indépendant consacré à l’élection présidentielle française de 2027. Il rassemble des données de sondage, des informations sur les candidatures, une observation de la couverture médiatique et des analyses originales pour documenter l’évolution de la campagne.','France 2027 Signal Lab is an independent research project tracking the 2027 French presidential election. It brings together polling data, candidate information, media monitoring and original analysis to document how the campaign evolves.')}</p>
  <p>{t('Le projet n’est affilié à aucun candidat, parti politique ou institut de sondage.','The project has no affiliation with any candidate, political party or polling organisation.')}</p>
  <details class="indicator-definitions"><summary>{t('Définition des indicateurs','Indicator definitions')}{icon('plus')}</summary>
  {definitions_html}</details></div>
  <div><h3>{t('Notre méthode','Our approach')}</h3><p>{t('Nous citons les sources et séparons les scénarios selon les candidats testés. Comparez les dates de terrain et les choix proposés. La couverture médiatique ne mesure pas le soutien électoral. Ce suivi descriptif ne donne ni prévision ni consigne de vote.','We link to sources and separate scenarios by the candidates tested. Compare fieldwork dates and ballot choices across polls. Media coverage does not measure electoral support. We describe the campaign without forecasts or voting advice.')}</p>
  <div class="references">{link(source+'#research-design',t('Méthode détaillée (EN)','Research methods'),'open')}{link(live+t('/enjeux/historique/','/en/issues/history/'),t('Historique des enjeux','Issue history'),'open')}</div>
  <details class="corrections"><summary>{t('Signaler une erreur','Report an error')}{icon('plus')}</summary>
  <p>{t('Si le signalement peut être public, ouvrez un ticket dans la rubrique Issues de GitHub. Indiquez la page ou le fichier, l’erreur, le résultat attendu et la date du constat. Joignez si possible une source ou les étapes pour reproduire le problème.','For issues safe to discuss publicly, open a GitHub issue. Identify the affected page or file, what went wrong, what you expected and when you observed it. Include a source or steps to reproduce the problem where relevant.')}</p>
  {link(source+'/blob/main/CONTRIBUTING.md#issues',t('Consignes de correction (EN)','Correction guidelines'),'open')}</details></div>
 </section>
</main>
<footer><div class="wrap"><a class="brand" href="#top">{mark}<span>{brand}</span></a>
 <nav aria-label="{t('Ressources','Resources')}"><a href="{dash}">{t('Tableau de bord','Dashboard')}</a>{rss}<a href="mailto:contact@france2027.app">Contact</a><a href="{source}">GitHub {icon('open')}</a></nav>
</div></footer>
</body></html>"""
    return body + "\n"


# Use the same HTML and typography as the approved page. Only the visible
# header, introduction and chart are relevant to invalidating a preview.
SHARE_CSS = """
        .wrap{width:89%}body{background:var(--night)}
        header{border:0}.mast{height:126px}
        .mast .brand{font-size:21px}
        .mast:after{content:'france2027.app';margin-left:auto;color:var(--mist);font:21px var(--mono)}
        .night .lead{height:414px;padding:0;border-top:1px solid #2c4155;border-bottom:1px solid #2c4155}
        .actions,.switch,.toggle,.languages,#main-nav,.dataset,.stats,footer,.news,.browse,.method{display:none}
        .chart-foot{height:38px}.night .lead{align-items:center}.opening{padding:0}.media .plot{height:147px}.peak{margin-top:9px}
        .chart-foot span{font-size:17px}.dates,.scale b{font-size:15px}
        .intro{font-size:19px}.eyebrow{font-size:14px}
        .media .units{font-size:17px;margin-top:10px}.media h2{font-size:23px}
        .night:after{content:'Sondages   /   Candidats   /   Enjeux   /   Agenda   /   Analyses';display:block;width:89%;margin:0 auto;color:var(--mist);font:600 18px/90px "Segoe UI",Arial,sans-serif;letter-spacing:.06em;white-space:pre}
        html:lang(en) .night:after{content:'Polls   /   Candidates   /   Issues   /   Agenda   /   Analysis'}
        """


def card_markup(body, css):
    visible = body[
        body.index("<body") : body.index("<nav aria-label=", body.index('id="period-readout"'))
    ]
    language = re.search(r'<html lang="(fr|en)">', body)[1]
    return (
        f'<!doctype html><html lang="{language}"><head><meta charset="utf-8">'
        f"<style>{css}\n{SHARE_CSS}</style></head>" + visible + "</div></div></main></body></html>"
    )


def capture(cards):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1200, "height": 630}, java_script_enabled=False)
        page.route("**/*", lambda route: route.abort())
        for lang, markup in cards.items():
            page.set_content(markup)
            if not page.evaluate(
                "document.documentElement.scrollWidth===1200 && document.documentElement.scrollHeight===630"
            ):
                raise ValueError("Social preview overflow")
            yield lang, page.screenshot()
        browser.close()


def build(root=ROOT, *, check=False, today=None):
    root = Path(root)
    pages = documents(root, today or datetime.now(UTC).date())
    css = (root / ASSETS / "style.css").read_text("utf8")
    manifest = ASSETS / "cards.json"
    previous = json.loads((root / manifest).read_text("utf8")) if (root / manifest).exists() else {}
    files = {}
    cards = {}
    metadata = {}
    for lang, body in pages.items():
        files[Path(ROUTES[lang].strip("/")) / "index.html"] = body.encode()
        markup = card_markup(body, css)
        signature = sha256(markup.encode()).hexdigest()
        path = ASSETS / f"share-{lang}.png"
        raw = (root / path).read_bytes() if (root / path).exists() else b""
        metadata[lang] = {"input": signature, "png": sha256(raw).hexdigest()}
        if (
            previous.get(lang) != metadata[lang]
            or raw[:8] != b"\x89PNG\r\n\x1a\n"
            or raw[16:24] != bytes.fromhex("000004b000000276")
        ):
            cards[lang] = markup
    if cards and check:
        raise ValueError("Stale introduction cards: " + ", ".join(cards))
    if cards:
        for lang, raw in capture(cards):
            metadata[lang]["png"] = sha256(raw).hexdigest()
            files[ASSETS / f"share-{lang}.png"] = raw
    files[manifest] = (json.dumps(metadata, indent=2, sort_keys=True) + "\n").encode()
    changed = []
    for path, expected in files.items():
        target = root / path
        actual = target.read_bytes() if target.exists() else b""
        if path.suffix != ".png":
            actual = actual.replace(b"\r\n", b"\n")
        if actual != expected:
            changed.append(path.as_posix())
            if not check:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(expected)
    if check and changed:
        raise ValueError("Stale introduction outputs: " + ", ".join(changed))
    return changed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    print(build(check=args.check) or "Introductions current")
