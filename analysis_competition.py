"""Render the locked presidential-competition evidence with the FR27 chart primitives."""
from base64 import b64encode
from html import escape
import json
from pathlib import Path
from textwrap import wrap

from analysis_electorate import CYAN, GRID, MUTED, PANEL, RULE, TEXT, VIOLET, WARN, Plot, number
from analysis_figures import figure, source_link, table

ROOT = Path(__file__).resolve().parent
PUBLICATION = "presidential-competition"


def lines(plot, text, x, y, limit, *, color=TEXT, size=14, weight=500):
    for line in wrap(text, limit, break_long_words=False, break_on_hyphens=False):
        plot.text(x, y, line, color, size, weight)
        y += size + 5
    return y


def bar(plot, x, y, width, label, value, maximum, color=CYAN, decimal=False):
    plot.text(x, y, label, TEXT, 14)
    plot.text(x + width, y, plot.pct(value, decimal), TEXT, 15, 700, "end")
    plot.rect(x, y + 7, width, 7, RULE)
    plot.rect(x, y + 7, width * value / maximum, 7, color)


def bipolar(plot, data, copy):
    y = 25
    for i, (camp, parties) in enumerate(zip(copy["camps"], copy["parties"], strict=True)):
        color = VIOLET if i == 0 else CYAN
        plot.text(0, y, camp, color, 16, 700)
        y += 29
        for party in parties:
            plot.text(22, y, party, TEXT, 17, 700)
            plot.rect(0, y - 9, 7, 7, color)
            y += 33
        plot.rect(3, y - 69, 1, 34, color)
        y = lines(plot, copy["connection"], 22, y - 6, 34 if plot.compact else 80, color=MUTED)
        plot.rule(y + 7)
        y += 38
    return y - 20


def rise(plot, data, copy):
    y = 20
    name = None
    for year, candidate, votes, valid in data["rows"]:
        if candidate and candidate != name:
            name = candidate
            plot.text(0, y, name, VIOLET if year < 2012 else CYAN, 15, 700)
            y += 27
        if votes is None:
            plot.text(0, y, str(year), MUTED, 14)
            plot.text(plot.width, y, copy["absent"], MUTED, 13, anchor="end")
            y += 27
            continue
        bar(plot, 0, y, plot.width, str(year), 100 * votes / valid, 25,
            WARN if year == 2007 else VIOLET if year < 2012 else CYAN, decimal=True)
        y += 39
    return y - 7


def electorates(plot, data, copy):
    panel_width = plot.width if plot.compact else (plot.width - 28) / 2
    y = 22
    heights = []
    for i, panel in enumerate(data["panels"]):
        x = 0 if plot.compact else i * (panel_width + 28)
        current = y if plot.compact else 22
        current = lines(plot, copy["panels"][i], x, current, 33, color=CYAN, size=15, weight=700) + 10
        for name, value in sorted(panel["rows"], key=lambda row: -row[1]):
            bar(plot, x, current, panel_width, copy["other"] if name == "other" else name, value,
                50, CYAN if name == "Macron" else VIOLET if name in ("Mélenchon", "Hamon", "Pécresse") else MUTED)
            current += 38
        heights.append(current)
        y = current + 18
    return max(heights) + 4


def pair_bounds(values):
    """Fréchet bounds, using the published point estimates as rounded margins."""
    a, b = values
    return max(0, a + b - 100), min(a, b)


def divisions(plot, data, copy):
    y = 20
    values = {name: scores for name, *scores in data["rows"]}
    for index, (group, pair) in enumerate(zip(data["sympathizers"], data["pairs"], strict=True)):
        plot.text(0, y, group, CYAN, 16, 700)
        y += 26
        pair_values = [values[name][index] for name in pair]
        for name, score in zip(pair, pair_values, strict=True):
            bar(plot, 0, y, plot.width, name, score, 100, CYAN if name == pair[0] else VIOLET)
            y += 38
        low, high = pair_bounds(pair_values)
        plot.text(0, y, copy["lower"], MUTED, 13)
        y += 23
        plot.text(0, y, f"≈ {plot.pct(low)} – {plot.pct(high)}", WARN, 15, 700)
        y += 11
        plot.rect(0, y, plot.width, 2, GRID)
        start, end = plot.width * low / 100, plot.width * high / 100
        plot.marks.append(f'<line x1="{start:g}" y1="{y + 1:g}" x2="{end:g}" y2="{y + 1:g}" stroke="{WARN}" stroke-width="5" stroke-dasharray="4 3"/>')
        for endpoint in (start, end):
            plot.rect(endpoint, y - 4, 1, 10, WARN)
        y += 23
        plot.rule(y)
        y += 31
    return y - 20


def competition(plot, data, copy):
    y = 22
    plot.text(0, y, copy["historical"], CYAN, 15, 700)
    y += 27
    panel_width = plot.width if plot.compact else (plot.width - 28) / 2
    heights = []
    for i, panel in enumerate(data["history"]):
        x = 0 if plot.compact else i * (panel_width + 28)
        current = y if plot.compact else 49
        plot.text(x, current, str(panel["year"]), TEXT, 19, 700)
        current += 27
        for name, votes in panel["rows"]:
            bar(plot, x, current, panel_width, name, 100 * votes / panel["valid"], 30, CYAN, decimal=True)
            current += 39
        heights.append(current)
        y = current + 12
    y = max(heights) + 5
    plot.rule(y)
    y += 27
    y = lines(plot, copy["contemporary"], 0, y, 32 if plot.compact else 80, color=VIOLET, size=16, weight=700) + 10
    for claim in copy["claims"]:
        plot.text(0, y, "·", VIOLET, 17, 700)
        plot.text(16, y, claim, TEXT, 15)
        y += 27
    return y


DRAW = {"f01": bipolar, "f02": rise, "f03": electorates, "f04": divisions, "f05": competition}


def svg(key, data, copy, lang, *, compact=False, standalone=False):
    plot = Plot(lang, compact)
    width = plot.width
    height = DRAW[key](plot, data, copy)
    markup = "".join(plot.marks)
    classes = f'class="electorate-{"compact" if compact else "wide"}"'
    if standalone:
        plot.marks.clear()
        plot.text(0, 20, "FRANCE 2027 / SIGNAL LAB", CYAN, 15, 700)
        plot.rule(32)
        y = lines(plot, copy["title"], 0, 61, 47, size=24, weight=700)
        y = lines(plot, copy["subtitle"], 0, y + 6, 77, color=MUTED, size=15) + 14
        body = f'<g transform="translate(0 {y})">{markup}</g>'
        y += height + 10
        y = lines(plot, copy["note"], 0, y, 83, color=MUTED, size=13)
        y = lines(plot, " · ".join(copy["source_labels"]), 0, y + 8, 83, color=CYAN, size=13)
        plot.rule(y + 3)
        y = lines(plot, "france2027.app/" + ("analyses/" if lang == "fr" else "en/analysis/") + PUBLICATION + "/", 0, y + 22, 84, size=12)
        width += 48
        height = y + 16
        classes = f'width="{width}" height="{height}" xml:lang="{lang}"'
        font = b64encode((ROOT / "assets" / "analysis" / PUBLICATION / "InterVariable.woff2").read_bytes()).decode()
        markup = (f'<style>@font-face{{font-family:Inter;src:url(data:font/woff2;base64,{font});font-weight:100 900}}</style>'
                  f'<rect width="100%" height="100%" fill="{PANEL}"/><g transform="translate(24 8)">'
                  + "".join(plot.marks) + body + "</g>")
    ref = f'{key}-{"compact" if compact else "wide"}'
    return f'''<svg xmlns="http://www.w3.org/2000/svg" {classes} viewBox="0 0 {width} {height}"
      role="img" aria-labelledby="{ref}-title" aria-describedby="{ref}-desc" focusable="false"
      font-family="Inter, Segoe UI, sans-serif" style="font-variant-numeric:tabular-nums">
  <title id="{ref}-title">{escape(copy['title'])}</title>
  <desc id="{ref}-desc">{escape(copy['description'])}</desc>
  {markup}
</svg>'''


def data_table(key, data, copy, lang):
    pct = lambda value: number(value, lang, percent=True)
    if key == "f01":
        return ""
    if key == "f02":
        rows = [[str(year), name or copy["absent"], str(votes) if votes is not None else "—", str(valid),
                 pct(100 * votes / valid) if votes is not None else "—"] for year, name, votes, valid in data["rows"]]
    elif key == "f03":
        rows = [[str(p["year"]), copy["other"] if name == "other" else name, pct(value)]
                for p in data["panels"] for name, value in p["rows"]]
    elif key == "f04":
        rows = [[name, *(pct(v) for v in values)] for name, *values in data["rows"]]
    else:
        rows = [[str(p["year"]), name, str(votes), str(p["valid"]), pct(100 * votes / p["valid"])]
                for p in data["history"] for name, votes in p["rows"]]
    return table(copy["columns"], [[label, *(escape(cell) for cell in cells)] for label, *cells in rows])


def render(key, data, copy, lang):
    charts = "".join(svg(key, data, copy, lang, compact=compact) for compact in (False, True))
    values = data_table(key, data, copy, lang)
    label = "Données du graphique" if lang == "fr" else "Chart data"
    details = f'<details class="analysis-chart-data"><summary>{label}</summary>{values}</details>' if values else ""
    graphic = f'<div class="electorate-plot">{charts}</div>{details}'
    sources = " · ".join(source_link(url, label) for url, label in zip(data["sources"], copy["source_labels"], strict=True))
    return figure(key, copy, graphic, sources, multiple_sources=len(data["sources"]) > 1)


def social_svg(key, data, copy, lang):
    """Landscape X graphic. The three columns fit a shared 1200 × 675 canvas."""
    plot = Plot(lang, False)
    plot.width = 1104
    plot.text(0, 28, "FRANCE 2027 / SIGNAL LAB", CYAN, 18, 700)
    plot.rule(45)
    plot.text(0, 92, copy["title"], TEXT, 33, 700)
    plot.text(0, 124, copy["subtitle"], MUTED, 18)
    width = 340
    if key == "f04":
        values = {name: scores for name, *scores in data["rows"]}
        for index, (group, pair) in enumerate(zip(data["sympathizers"], data["pairs"], strict=True)):
            x = index * 382
            plot.text(x, 184, group, CYAN, 23, 700)
            pair_values = [values[name][index] for name in pair]
            for i, (name, score) in enumerate(zip(pair, pair_values, strict=True)):
                y = 226 + i * 73
                plot.text(x, y, name, TEXT, 17, 600)
                plot.text(x + width, y, plot.pct(score), TEXT, 21, 700, "end")
                plot.rect(x, y + 12, width, 13, RULE)
                plot.rect(x, y + 12, width * score / 100, 13, CYAN if i == 0 else VIOLET)
            low, high = pair_bounds(pair_values)
            plot.text(x, 370, copy["lower"], MUTED, 16)
            plot.text(x, 406, f"≈ {plot.pct(low)} – {plot.pct(high)}", WARN, 25, 700)
            plot.rect(x, 426, width, 2, GRID)
            plot.marks.append(f'<line x1="{x + width * low / 100:g}" x2="{x + width * high / 100:g}" y1="427" y2="427" stroke="{WARN}" stroke-width="7" stroke-dasharray="5 4"/>')
    else:
        for index, panel in enumerate(data["history"]):
            x = index * 382
            plot.text(x, 169, str(panel["year"]), CYAN, 26, 700)
            plot.text(x, 195, copy["historical"], MUTED, 16)
            for i, (name, votes) in enumerate(panel["rows"]):
                value = 100 * votes / panel["valid"]
                y = 235 + i * 58
                plot.text(x, y, name, TEXT, 18)
                plot.text(x + width, y, plot.pct(value, True), TEXT, 19, 700, "end")
                plot.rect(x, y + 10, width, 12, RULE)
                plot.rect(x, y + 10, width * value / 30, 12, CYAN)
        x = 764
        plot.text(x, 169, "2027", VIOLET, 26, 700)
        plot.text(x, 195, copy["contemporary"].split(" · ")[1], MUTED, 16)
        for i, claim in enumerate(copy["claims"]):
            plot.text(x, 238 + i * 42, "·", VIOLET, 20, 700)
            plot.text(x + 18, 238 + i * 42, claim, TEXT, 19)
    plot.rule(466)
    y = lines(plot, copy["note"], 0, 493, 125, color=MUTED, size=16)
    y = lines(plot, " · ".join(copy["source_labels"]), 0, y + 8, 120, color=CYAN, size=15)
    plot.rule(608)
    plot.text(0, 633, "france2027.app/" + ("analyses/" if lang == "fr" else "en/analysis/") + PUBLICATION + "/", TEXT, 15, 600)
    font = b64encode((ROOT / "assets" / "analysis" / PUBLICATION / "InterVariable.woff2").read_bytes()).decode()
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="675" viewBox="0 0 1200 675" xml:lang="{lang}" font-family="Inter, Segoe UI, sans-serif" role="img" aria-labelledby="title desc">
<title id="title">{escape(copy['title'])}</title><desc id="desc">{escape(copy['description'])}</desc>
<style>@font-face{{font-family:Inter;src:url(data:font/woff2;base64,{font});font-weight:100 900}}</style>
<rect width="1200" height="675" fill="{PANEL}"/><g transform="translate(48 10)">{''.join(plot.marks)}</g></svg>'''


if __name__ == "__main__":
    folder = ROOT / "content" / "analysis" / PUBLICATION
    dest = ROOT / "assets" / "analysis" / PUBLICATION
    data = json.loads((folder / "data.json").read_text(encoding="utf-8"))
    for lang in ("en", "fr"):
        copy = json.loads((folder / f"figures.{lang}.json").read_text(encoding="utf-8"))
        for key in data["groups"]:
            (dest / f"{key}.{lang}.svg").write_text(svg(key, data[key], copy[key], lang, standalone=True) + "\n", encoding="utf-8", newline="\n")
            if key in ("f04", "f05"):
                (dest / f"{key}.x.{lang}.svg").write_text(social_svg(key, data[key], copy[key], lang) + "\n", encoding="utf-8", newline="\n")
