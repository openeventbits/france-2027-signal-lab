"""FR27 figures for the frozen December 22 Lecornu budget analysis."""
from html import escape
import json
from pathlib import Path
from textwrap import wrap

from analysis_electorate import CYAN, GRID, MUTED, PANEL, RULE, TEXT, VIOLET, Plot, number
from analysis_figures import figure, source_link, table

ROOT = Path(__file__).resolve().parent
PUBLICATION = "lecornu-budget"


def vote(plot, data, copy):
    width = plot.width
    compact = plot.compact
    for i, (total, for_censure) in enumerate(data["rows"]):
        y = 21 + i * 53
        plot.text(0, y, copy["labels"][i], TEXT, 16, 700)
        plot.text(width, y, f"{for_censure} / {total}", CYAN if for_censure else TEXT, 16, 700, "end")
        scale = width / 50
        plot.rect(0, y + 9, total * scale, 10, MUTED)
        plot.rect(0, y + 9, for_censure * scale, 10, CYAN)
    y = 239
    for i, legend in enumerate(copy["legend"]):
        x = 0 if compact else i * 215
        yy = y + (i * 23 if compact else 0)
        plot.rect(x, yy - 10, 12, 10, [CYAN, MUTED][i])
        plot.text(x + 19, yy, legend, TEXT, 13)
    return y + (36 if compact else 13)


def fiscal(plot, data, copy):
    width = plot.width
    span = width - 43
    scale = span / 6
    first = 32
    for tick in range(7):
        x = tick * scale
        plot.rect(x, first + 13, 1, 115, GRID)
        plot.text(x, first + 153, str(tick), MUTED, 13, 500, "middle" if tick else "start")
    for i, (savings, tax) in enumerate(data["rows"]):
        y = first + i * 74
        plot.text(0, y, copy["labels"][i], TEXT, 15, 700)
        x = 0
        for amount, color in [(savings, VIOLET), (tax, CYAN)]:
            if amount:
                size = scale * amount
                plot.rect(x, y + 14, size, 31, color)
                plot.text(x + size / 2, y + 35, number(amount, plot.lang, decimal=True), PANEL, 16, 700, "middle")
                x += size
        plot.text(width, y + 35, number(savings + tax, plot.lang, decimal=True), TEXT, 16, 700, "end")
    y = first + 184
    for i, legend in enumerate(copy["legend"]):
        x = 0 if plot.compact else i * 265
        yy = y + (i * 23 if plot.compact else 0)
        plot.rect(x, yy - 10, 12, 10, [VIOLET, CYAN][i])
        plot.text(x + 19, yy, legend, TEXT, 13)
    return y + (37 if plot.compact else 15)


def euros(value, lang):
    digits = f"{value:,}"
    return digits.replace(",", " ") + " €" if lang == "fr" else "€" + digits


def allowance(plot, data, copy):
    width = plot.width
    for i, (value, label, status) in enumerate(zip(data["ceilings"], copy["labels"], copy["statuses"], strict=True)):
        y = 24 + i * 57
        plot.text(0, y, label, TEXT, 15, 700)
        plot.text(width, y, euros(value, plot.lang), CYAN if i == 2 else TEXT, 20, 700, "end")
        plot.text(0, y + 20, status, MUTED, 13)
        plot.rule(y + 30)
    y = 190
    for title, text, color in zip(copy["box_titles"], copy["box_texts"], [CYAN, VIOLET], strict=True):
        plot.text(0, y, title, color, 15, 700)
        y += 22
        for line in wrap(text, 41 if plot.compact else 82):
            plot.text(0, y, line, TEXT, 13)
            y += 19
        y += 11
    return y


def calendar(plot, data, copy):
    y = 22
    for i, (date, title, detail) in enumerate(copy["rows"]):
        color = VIOLET if data["categories"][i] in ("report", "election") else CYAN
        plot.rect(0, y - 9, 8, 8, color)
        plot.text(16, y, date, color, 14, 700)
        x = 16 if plot.compact else 157
        next_y = y + 21 if plot.compact else y
        plot.text(x, next_y, title, TEXT, 14, 700)
        next_y += 20
        for line in wrap(detail, 39 if plot.compact else 64):
            plot.text(x, next_y, line, MUTED, 13)
            next_y += 18
        y = next_y + 12
    plot.rule(y - 12)
    plot.text(0, y + 13, copy["pledge_title"], VIOLET, 15, 700)
    y += 35
    for line in wrap(copy["pledge"], 41 if plot.compact else 82):
        plot.text(0, y, line, TEXT, 13)
        y += 19
    return y + 4


DRAW = {"parliamentary-votes": vote, "fiscal-effects": fiscal, "pension-allowance": allowance, "fiscal-calendar": calendar}


def svg(key, data, copy, lang, *, compact=False, standalone=False):
    plot = Plot(lang, compact)
    classes = f'class="electorate-{"compact" if compact else "wide"}"'
    width = plot.width
    height = DRAW[key](plot, data, copy)
    markup = "".join(plot.marks)
    if standalone:
        plot.marks.clear()
        y = 30
        for line in wrap(copy["title"], 58):
            plot.text(0, y, line, TEXT, 21, 720)
            y += 26
        for line in wrap(copy["subtitle"], 82):
            plot.text(0, y, line, MUTED, 14)
            y += 21
        body = f'<g transform="translate(0 {y})">{markup}</g>'
        y += height + 12
        for text in (copy["note"], " · ".join(copy["source_labels"])):
            for line in wrap(text, 84):
                plot.text(0, y, line, MUTED, 13)
                y += 19
            y += 8
        width += 48
        height = y + 27
        classes = f'width="{width}" height="{height}" xml:lang="{lang}"'
        markup = (f'<style>@font-face{{font-family:Inter;src:url(InterVariable.woff2);font-weight:100 900}}</style>'
                  f'<rect width="100%" height="100%" fill="{PANEL}"/><g transform="translate(24 12)">'
                  + "".join(plot.marks) + body + "</g>")
    ref = f'{key}-{"compact" if compact else "wide"}'
    return f"""<svg xmlns="http://www.w3.org/2000/svg" {classes} viewBox="0 0 {width} {height}"
      role="img" aria-labelledby="{ref}-title" aria-describedby="{ref}-desc" focusable="false"
      font-family="Inter, Segoe UI, sans-serif" style="font-variant-numeric:tabular-nums">
  <title id="{ref}-title">{escape(copy['title'])}</title>
  <desc id="{ref}-desc">{escape(copy['description'])}</desc>
  {markup}
</svg>"""


def render(key, data, copy, lang):
    charts = "".join(svg(key, data, copy, lang, compact=compact) for compact in (False, True))
    if key == "parliamentary-votes":
        rows = [(label, str(total), str(votes), str(total - votes))
                for label, (total, votes) in zip(copy["labels"], data["rows"], strict=True)]
    elif key == "fiscal-effects":
        rows = [(label, *(number(v, lang, decimal=True) for v in (savings, tax, savings + tax)))
                for label, (savings, tax) in zip(copy["labels"], data["rows"], strict=True)]
    elif key == "pension-allowance":
        rows = [(label, euros(value, lang), status)
                for label, value, status in zip(copy["labels"], data["ceilings"], copy["statuses"], strict=True)]
    else:
        rows = copy["rows"]
    values = table(copy["columns"], [(label, *(escape(cell) for cell in values)) for label, *values in rows])
    label = "Données du graphique" if lang == "fr" else "Chart data"
    graphic = f'<div class="electorate-plot">{charts}</div><details class="analysis-chart-data"><summary>{label}</summary>{values}</details>'
    sources = " · ".join(source_link(url, name) for url, name in zip(data["sources"], copy["source_labels"], strict=True))
    return figure(key, copy, graphic, sources, multiple_sources=len(data["sources"]) > 1)


if __name__ == "__main__":
    folder = ROOT / "content" / "analysis" / PUBLICATION
    dest = ROOT / "assets" / "analysis" / PUBLICATION
    data = json.loads((folder / "data.json").read_text(encoding="utf-8"))
    for lang in ("en", "fr"):
        copy = json.loads((folder / f"figures.{lang}.json").read_text(encoding="utf-8"))
        for key in data["groups"]:
            (dest / f"{key}.{lang}.svg").write_text(
                svg(key, data[key], copy[key], lang, standalone=True) + "\n", encoding="utf-8", newline="\n",
            )
