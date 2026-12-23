"""Render localized figures from a frozen analysis dataset."""
from datetime import date
from html import escape

MONTHS = {
    "en": ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
    "fr": ("janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."),
}


def date_label(value, language, *, year=False):
    day = date.fromisoformat(value)
    label = f"{day.day} {MONTHS[language][day.month - 1]}"
    return f"{label} {day.year}" if year else label


def percent(value, language):
    return f"{value}{' ' if language == 'fr' else ''}%"


def table(headers, rows, *, classes="", description=""):
    headings = "".join(f'<th scope="col">{escape(label)}</th>' for label in headers)
    cells = "\n".join(
        f'<tr><th scope="row">{escape(label)}</th>{"".join(f"<td>{value}</td>" for value in values)}</tr>'
        for label, *values in rows
    )
    described_by = f' aria-describedby="{description}"' if description else ""
    return f'<table class="analysis-table {classes}"{described_by}><thead><tr>{headings}</tr></thead><tbody>{cells}</tbody></table>'


def bar(value, maximum, language):
    return (
        '<span class="analysis-bar-cell">'
        f'<span class="analysis-bar" aria-hidden="true" style="--analysis-share:{100 * value / maximum:g}%"></span>'
        f'<strong>{percent(value, language)}</strong></span>'
    )


def bar_chart(key, data, copy, language, *, maximum, emphasize=None):
    rows = [
        (copy.get("other", label) if label == "other" else label,
         *(bar(value, maximum, language) for value in values))
        for label, *values in data["rows"]
    ]
    layout = "single" if len(copy["columns"]) == 2 else "dual"
    chart = table(copy["columns"], rows, classes=f"analysis-bars analysis-bars-{layout}",
                  description=f"{key}-subtitle")
    if emphasize is not None:
        chart = chart.replace(f'<tr><th scope="row">{escape(emphasize)}</th>',
                              f'<tr class="analysis-highlight"><th scope="row">{escape(emphasize)}</th>', 1)
    return figure(key, copy, chart, source_link(data["source"], copy["source"]))


def source_link(url, label):
    return f'<a href="{escape(url)}">{escape(label)}</a>'


def figure(key, copy, graphic, sources, *, multiple_sources=False):
    heading = "Sources" if multiple_sources else "Source"
    caption = f'    <p class="analysis-caption">{escape(copy["caption"])}</p>\n' if copy.get("caption") else ""
    return f"""<figure class="analysis-figure" aria-labelledby="{key}-title">
  <h3 id="{key}-title">{escape(copy["title"])}</h3>
  <p class="analysis-figure-subtitle" id="{key}-subtitle">{escape(copy["subtitle"])}</p>
  {graphic}
  <figcaption>
{caption}    <p>{escape(copy["note"])}</p>
    <p class="analysis-source">{heading} <span aria-hidden="true">·</span> {sources}</p>
  </figcaption>
</figure>"""


def line_chart(key, data, copy, language):
    rows = data["rows"]
    names = data["candidates"]
    days = [date.fromisoformat(row[0]) for row in rows]
    elapsed = (days[-1] - days[0]).days
    positions = [54 + (day - days[0]).days / elapsed * 348 for day in days]
    bottom = 206

    def y(value):
        return bottom - value * 1.9

    grid = "\n".join(
        f'<line x1="50" x2="411" y1="{y(value):g}" y2="{y(value):g}"/>'
        f'<text x="43" y="{y(value) + 4:g}" text-anchor="end">{percent(value, language)}</text>'
        for value in range(0, 101, 25)
    )
    dates = "\n".join(
        f'<text x="{x:.2f}" y="230" text-anchor="middle">{escape(date_label(row[0], language))}</text>'
        for x, row in zip(positions, rows, strict=True)
    )
    series = []
    legend = []
    for index, name in enumerate(names, start=1):
        points = [(x, y(row[index]), row[index]) for x, row in zip(positions, rows, strict=True)]
        polyline = " ".join(f"{x:.2f},{py:.2f}" for x, py, _ in points)
        marks = []
        for x, py, value in points:
            if index == 1:
                marker = f'<circle cx="{x:.2f}" cy="{py:.2f}" r="4.5"/>'
            else:
                marker = f'<path d="M{x:.2f},{py - 5:.2f} l5,5 -5,5 -5,-5 Z"/>'
            label_y = py + 23 if index == 1 else py - 12
            marks.append(
                f'{marker}<text x="{x:.2f}" y="{label_y:.2f}" text-anchor="middle">{percent(value, language)}</text>'
            )
        series.append(f'<g class="analysis-series-{index}"><polyline points="{polyline}"/>{"".join(marks)}</g>')
        legend.append(f'<li class="analysis-series-{index}"><span aria-hidden="true"></span>{escape(name)}</li>')
    legend_markup = f'<ul class="analysis-legend">{"".join(legend)}</ul>'
    svg = f"""<svg class="analysis-line" viewBox="0 0 438 244" role="img" focusable="false"
      aria-labelledby="{key}-chart-title" aria-describedby="{key}-chart-desc">
  <title id="{key}-chart-title">{escape(copy["title"])}</title>
  <desc id="{key}-chart-desc">{escape(copy["description"])}</desc>
  <g class="analysis-chart-grid">{grid}{dates}</g>
  {"".join(series)}
</svg>"""
    values = table([copy["date"], *names], [
        [date_label(day, language, year=True), *(percent(value, language) for value in scores)]
        for day, *scores in rows
    ])
    details_label = "Chart data" if language == "en" else "Données du graphique"
    details = f'<details class="analysis-chart-data"><summary>{details_label}</summary>{values}</details>'
    links = " · ".join(
        source_link(url, date_label(row[0], language, year=True))
        for url, row in zip(data["sources"], rows, strict=True)
    )
    return figure(key, copy, f"{legend_markup}\n{svg}\n{details}", f'{escape(copy["source"])} · {links}', multiple_sources=True)


def render_figures(data, copy, language):
    groups = {}
    for group, specifications in data["groups"].items():
        figures = []
        for spec in specifications:
            key = spec["id"]
            if spec["kind"] == "bars":
                graphic = bar_chart(
                    key, data[key], copy[key], language, maximum=spec["maximum"],
                    emphasize=spec.get("emphasize"),
                )
            elif spec["kind"] == "electorate":
                from analysis_electorate import render
                graphic = render(key, data[key], copy[key], language)
            elif spec["kind"] == "budget":
                from analysis_budget import render
                graphic = render(key, data[key], copy[key], language)
            elif spec["kind"] == "competition":
                from analysis_competition import render
                graphic = render(key, data[key], copy[key], language)
            elif spec["kind"] == "line":
                graphic = line_chart(key, data[key], copy[key], language)
            else:
                raise ValueError(f"Unknown analysis figure kind: {spec['kind']}")
            figures.append(graphic)
        if len(figures) != 1:
            raise ValueError(f"Expected one visualization per insertion point: {group}")
        groups[group] = figures[0]
    return groups
