"""Render the locked presidential-competition evidence with the FR27 chart primitives."""
from base64 import b64encode
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from textwrap import wrap

from analysis_electorate import CYAN, GRID, MUTED, PANEL, RULE, TEXT, VIOLET, WARN, Plot, number
from analysis_figures import figure, source_link, table

ROOT = Path(__file__).resolve().parent
PUBLICATION = "presidential-competition"
VERSIONED_DOWNLOADS = {"f01", "f03", "f05"}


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


def arrow(plot, start, end, y, color, *, dashed=False, both=False):
    direction = 1 if end > start else -1
    dash = ' stroke-dasharray="4 4"' if dashed else ""
    plot.marks.append(f'<path d="M{start:g} {y:g} H{end:g}" stroke="{color}" stroke-width="1.5"{dash} fill="none"/>')
    for point, sign in [(end, direction)] + ([(start, -direction)] if both else []):
        plot.marks.append(f'<path d="M{point - sign * 5:g} {y - 4:g} L{point:g} {y:g} L{point - sign * 5:g} {y + 4:g}" stroke="{color}" stroke-width="1.5" fill="none"/>')


def bipolar(plot, data, copy):
    """An annotated two-round contest, with positions distinct from voter flows."""
    w = plot.width
    compact = plot.compact
    mid = w / 2
    positions = [w * f for f in (.125, .375, .625, .875)]
    colors = [VIOLET, VIOLET, CYAN, CYAN]
    election = data["illustration_1981"]
    plot.text(0, 18, copy["round_one"], TEXT, 14 if compact else 16, 700)
    plot.rule(29)
    for center, camp, color in zip((w / 4, 3 * w / 4), copy["camps"], (VIOLET, CYAN), strict=True):
        plot.text(center, 51, camp, color, 12 if compact else 16, 700, "middle")
    for x, (party, candidate, count), color in zip(positions, election["first_round"], colors, strict=True):
        plot.text(x, 80, party, color, 16 if compact else 20, 700, "middle")
        plot.text(x, 100, candidate, TEXT, 12 if compact else 15, 600, "middle")
        plot.text(x, 124, plot.pct(100 * count / election["valid_first"], True), TEXT, 15 if compact else 20, 700, "middle")
    offset = 22 if compact else 35
    for left, right, color in ((positions[0], positions[1], VIOLET), (positions[2], positions[3], CYAN)):
        arrow(plot, left + offset, right - offset, 75, color, both=True)
    plot.marks.append(f'<path d="M{mid:g} 38 V135" stroke="{RULE}" fill="none"/>')

    plot.rule(143)
    plot.text(0, 164, copy["between_rounds"], MUTED, 13 if compact else 15, 700)
    # Dashed lines encode public positions, with no magnitude or vote transfer implied.
    for index, (start, end, color) in enumerate(((positions[0], positions[1], VIOLET), (positions[3], positions[2], CYAN))):
        center = (start + end) / 2
        arrow(plot, start, end, 187, color, dashed=True)
        labels = copy["positions"][index]
        leading = 17 if compact else 20
        for row, line in enumerate(labels):
            plot.text(center, 225 - (len(labels) - 1) * leading / 2 + row * leading, line, TEXT, 11.5 if compact else 14, 600, "middle")
    plot.rule(260)
    plot.text(0, 282, copy["round_two"], TEXT, 14 if compact else 16, 700)
    for x, (name, count), color in zip((w / 4, 3 * w / 4), election["second_round"], (VIOLET, CYAN), strict=True):
        plot.text(x, 311, name, color, 15 if compact else 20, 700, "middle")
        plot.text(x, 348, plot.pct(100 * count / election["valid_second"], True), TEXT, 22 if compact else 28, 700, "middle")
    arrow(plot, mid - (16 if compact else 45), mid + (16 if compact else 45), 342, MUTED, both=True)
    plot.text(w / 4, 372, copy["elected"], VIOLET, 12 if compact else 14, 700, "middle")
    return 383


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


def grouped_electorate(panel, leading):
    values = dict(panel["rows"])
    chosen = [(name, values[name]) for name in leading]
    other = sum(value for name, value in values.items() if name not in leading)
    assert sum(value for _, value in chosen) + other == 100
    return chosen + [("other", other)]


def electorates(plot, data, copy):
    w = plot.width
    compact = plot.compact
    # Candidate labels are direct. Macron's identical cyan segment is aligned at zero;
    # the two traditional party nominees and Le Pen retain the same colors.
    colors = {"Macron": CYAN, "Mélenchon": VIOLET, "Hamon": MUTED, "Pécresse": MUTED,
              "Le Pen": WARN, "Zemmour": TEXT, "other": GRID}
    y = 20
    for i, panel in enumerate(data["panels"]):
        chosen = grouped_electorate(panel, data["display_candidates"][i])
        plot.text(0, y, copy["panels"][i], TEXT, 13 if compact else 16, 700)
        y += 14
        height = 42 if compact else 48
        x = 0
        for name, value in chosen:
            size = w * value / 100
            plot.rect(x, y, size, height, colors[name])
            if x:
                plot.rect(x - .5, y, 1, height, PANEL)
            if name == "Macron":
                plot.text(x + 8, y + height / 2 + 5, f"Macron {plot.pct(value)}", PANEL, 14 if compact else 19, 700)
            x += size
        y += height + 22
        columns = 2 if compact else 4
        cell = w / columns
        for j, (name, value) in enumerate(chosen[1:]):
            x = (j % columns) * cell
            yy = y + (j // columns) * 23
            plot.rect(x, yy - 10, 10, 10, colors[name])
            plot.text(x + 16, yy, copy["other_short"] if name == "other" else name, TEXT, 13 if compact else 14, 600)
            plot.text(x + cell - 9, yy, plot.pct(value), TEXT, 13 if compact else 15, 700, "end")
        y += (2 if compact else 1) * 23 + 14
        if i == 0:
            plot.rule(y - 8)
            y += 12
    return y - 20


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


def competition_matrix(plot, data, copy, *, social=False, top=0):
    """Align historical candidates by political tendency, leaving 2027 unquantified."""
    w = plot.width
    compact = plot.compact
    # 2027 gets a slightly wider column for qualitative names, not an electoral scale.
    cell = w * (.30 if compact else .32)
    gap = 8 if compact else 18
    bar_width = cell - gap
    right = cell * 2 + gap
    year_size = 19 if compact else (26 if social else 24)
    body_size = 12 if compact else (18 if social else 15)
    small_size = 11 if compact else (15 if social else 13)
    row_height = 56 if compact else (49 if social else 47)
    y = top + 24
    for i, panel in enumerate(data["history"]):
        x = i * cell
        plot.text(x, y, str(panel["year"]), TEXT, year_size, 700)
        plot.text(x, y + 19, copy["leading_counts"][i], CYAN, small_size, 600)
    plot.text(right, y, "2027", VIOLET, year_size, 700)
    plot.text(right, y + 19, copy["claim_count"], VIOLET, small_size, 600)
    y += 30
    plot.rule(y)
    divider = cell * 2 - gap / 2
    end_y = y + len(data["claim_alignment"]) * row_height
    plot.marks.append(f'<path d="M{divider:g} {y:g} V{end_y:g}" stroke="{VIOLET}" stroke-dasharray="3 5" stroke-opacity=".65" fill="none"/>')
    history = [{name: 100 * votes / panel["valid"] for name, votes in panel["rows"]} for panel in data["history"]]
    for index, (claim, names) in enumerate(zip(copy["claims"], data["claim_alignment"], strict=True)):
        yy = y + index * row_height
        for i, name in enumerate(names):
            x = i * cell
            if name is None:
                plot.text(x, yy + row_height / 2 + 3, "—", MUTED, body_size, 500)
                continue
            score = history[i][name]
            if compact:
                plot.text(x, yy + 16, name, TEXT, body_size, 600)
                plot.text(x, yy + 33, plot.pct(score, True), CYAN, body_size, 700)
                bar_y = yy + 39
            else:
                plot.text(x, yy + 18, name, TEXT, body_size, 600)
                plot.text(x + bar_width, yy + 18, plot.pct(score, True), TEXT, body_size, 700, "end")
                bar_y = yy + 28
            plot.rect(x, bar_y, bar_width, 6 if compact else 8, RULE)
            plot.rect(x, bar_y, bar_width * score / 30, 6 if compact else 8, CYAN)
        # The qualitative markers have constant typographic size; no bars or areas.
        center_y = yy + row_height / 2 + 4
        plot.text(right, center_y, "◇", VIOLET, body_size + 2, 700)
        claim_x = right + (18 if compact else 22)
        wrapped = wrap(claim, 13 if compact else 26, break_long_words=False)
        start = center_y - (len(wrapped) - 1) * (body_size + 3) / 2
        for j, line in enumerate(wrapped):
            plot.text(claim_x, start + j * (body_size + 3), line, TEXT, body_size, 600)
        plot.rule(yy + row_height)
    return end_y + 5


def competition(plot, data, copy):
    return competition_matrix(plot, data, copy)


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
        election = data["illustration_1981"]
        rows = [[copy["round_labels"][0], f"{name} ({party})", str(count), str(election["valid_first"]), pct(100 * count / election["valid_first"])]
                for party, name, count in election["first_round"]]
        parties = {name: party for party, name, _ in election["first_round"]}
        rows += [[copy["round_labels"][1], f"{name} ({parties[name]})", str(count), str(election["valid_second"]), pct(100 * count / election["valid_second"])]
                 for name, count in election["second_round"]]
    elif key == "f02":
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
        competition_matrix(plot, data, copy, social=True, top=139)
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
            markup = svg(key, data[key], copy[key], lang, standalone=True) + "\n"
            (dest / f"{key}.{lang}.svg").write_text(markup, encoding="utf-8", newline="\n")
            if key in VERSIONED_DOWNLOADS:
                digest = sha256(markup.encode("utf-8")).hexdigest()[:16]
                charts = dest / "charts"
                charts.mkdir(exist_ok=True)
                (charts / f"{key}.{lang}.{digest}.svg").write_text(markup, encoding="utf-8", newline="\n")
            if key in ("f04", "f05"):
                (dest / f"{key}.x.{lang}.svg").write_text(social_svg(key, data[key], copy[key], lang) + "\n", encoding="utf-8", newline="\n")
