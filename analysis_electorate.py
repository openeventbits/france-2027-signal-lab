"""The December 16 Lisnard article. Generate inline plots and standalone SVGs
from the same frozen inputs. Run python analysis_electorate.py to export.
"""
from html import escape
import json
from pathlib import Path
from textwrap import wrap

from analysis_figures import figure, source_link, table

SLUG = "david-lisnard-electorate"
ROOT = Path(__file__).resolve().parent
# Resolved FR27 analysis shell tokens. Lisnard and Philippe retain the
# first article's series colors. Unassigned choices use the neutral ink.
PANEL, TEXT, MUTED, RULE = "#061321", "#e8f2f8", "#8ca6b7", "#173a52"
CYAN, VIOLET, WARN, GRID = "#35d8ff", "#8b79ff", "#ffbd58", "#245a76"


def number(value, lang, *, percent=False, decimal=False):
    label = f"{value:.1f}" if decimal else f"{value:g}"
    if lang == "fr":
        label = label.replace(".", ",")
    return label + ((" %" if lang == "fr" else "%") if percent else "")


def comparisons(data):
    for name, support, *others in data["rows"]:
        required = support * data["scenario"] / data["national"]
        # The source suppresses entries below 1%. Keep the upper limit open.
        bound = "<1" in others
        combined = support + sum(1 if x == "<1" else x for x in others)
        yield name, support, required, combined, bound


class Plot:
    def __init__(self, lang, compact):
        self.lang = lang
        self.width = 296 if compact else 620
        self.compact = compact
        self.marks = []

    def text(self, x, y, label, color=TEXT, size=15, weight=500, anchor="start"):
        self.marks.append(
            f'<text x="{x:g}" y="{y:g}" text-anchor="{anchor}" fill="{color}" '
            f'font-size="{size}" font-weight="{weight}">{escape(label)}</text>'
        )

    def rect(self, x, y, w, h, color):
        self.marks.append(
            f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" fill="{color}"/>'
        )

    def rule(self, y):
        self.rect(0, y, self.width, 1, RULE)

    def pct(self, value, decimal=False):
        return number(value, self.lang, percent=True, decimal=decimal)

    def origins(self, d, c):
        w = self.width
        left = 152 if self.compact else 203
        span = w - left - (39 if self.compact else 57)
        rows = d["preferences"]
        points = sum(value for _, value in rows)
        assert points + d["participation"] == d["score"]
        self.text(0, 19, c["headers"][0], CYAN, 15, 700)
        self.text(w, 19, number(points, self.lang) + " pts", CYAN, 15, 700, "end")
        self.rule(30)
        for i, (label, value) in enumerate(rows):
            y = 53 + i * 32
            self.text(0, y, label, size=14 if self.compact else 16)
            self.rect(left, y - 10, span, 10, RULE)
            self.rect(left, y - 10, span * value / 4, 10, VIOLET if label == "Édouard Philippe" else MUTED)
            self.text(w, y, number(value, self.lang), TEXT, 16, 700, "end")
        self.rule(230)
        self.text(0, 257, c["participation"], CYAN, 15, 700)
        amount = number(d["participation"], self.lang)
        y = 305 if self.compact else 290
        self.text(w, y, amount, TEXT, 16, 700, "end")
        self.text(0, 282 if self.compact else y, c["mobilisation"], size=14)
        # Separate track for changes in turnout certainty, with the same
        # zero-to-four-point scale as the preference bars.
        self.rect(left, y - 10, span, 10, RULE)
        self.rect(left, y - 10, span * d["participation"] / 4, 10, "url(#participation)")
        self.rule(324)
        self.text(0, 351, c["total"], TEXT, 14 if self.compact else 17, 700)
        self.text(w, 351, self.pct(d["score"]), CYAN, 19, 700, "end")
        return 361

    def composition(self, d, c):
        w = self.width
        start = 6
        end = w - 7
        for v in range(0, 101, 25):
            x = start + (end - start) * v / 100
            self.text(x, 16, self.pct(v), MUTED, 13, 600,
                      "start" if not v else "end" if v == 100 else "middle")
            for row in range(4):
                self.rect(x, 54 + row * 105, 1, 29, GRID)
        for i, (name, current, target, total, bound) in enumerate(comparisons(d)):
            y = 50 + i * 105
            self.text(start, y, name, TEXT, 16, 700)
            scale = (end - start) / 100
            self.rect(start, y + 14, end - start, 12, RULE)
            length = scale * total
            if bound:
                self.marks.append(
                    f'<path d="M{start} {y+20}h{length:g}" fill="none" stroke="{MUTED}" '
                    'stroke-dasharray="3 3" stroke-width="9"/>'
                )
            else:
                self.rect(start, y + 14, length, 12, MUTED)
            self.rect(start, y + 14, current * scale, 12, CYAN)
            x = start + target * scale
            self.marks.append(
                f'<path d="M{x:g} {y+9}l7 11 -7 11 -7 -11Z" stroke="{WARN}" '
                f'stroke-width="2" fill="{PANEL}"/>'
            )
            values = [self.pct(current), ("< " if bound else "") + self.pct(total), self.pct(target, True)]
            for j, (label, value, color) in enumerate(zip(c["keys"], values, [CYAN, TEXT, WARN], strict=True)):
                x = [start, w / 2, end][j]
                anchor = ["start", "middle", "end"][j]
                self.text(x, y + 52, ("◇ " if j == 2 else "") + label, color, 13 if self.compact else 14, 550, anchor)
                self.text(x, y + 73, value, color, 16, 700, anchor)
            if i != 3:
                self.rule(y + 87)
        return 449

    def runoffs(self, d, c):
        w = self.width
        columns = [w * .529, w * .739, w * .995] if self.compact else [w * .51, w * .75, w * .99]
        for i, case in enumerate(d["configurations"]):
            y = 20 + i * 187
            opponent = case["opponent"].split()[-1]
            ink = CYAN if i == 0 else TEXT
            self.text(0, y, f'{opponent} {c["duel"]} Le Pen', TEXT, 17, 700)
            for x, label, color in zip(columns, [opponent, *c["headers"][1:]], [ink, MUTED, MUTED], strict=True):
                self.text(x, y + 30, label, color, 13 if self.compact else 15, 600, "end")
            for j, (name, values) in enumerate(zip(d["first_round"], case["rows"], strict=True)):
                assert sum(values) == 100
                row = y + 57 + 54 * j
                self.text(0, row, name.split()[-1] if self.compact else name, TEXT, 14 if self.compact else 16, 600)
                offset = 0
                for x, v, color in zip(columns, values, [ink, MUTED, "url(#unexpressed)"], strict=True):
                    self.text(x, row, self.pct(v), TEXT, 15, 700, "end")
                    self.rect(offset, row + 10, w * v / 100, 14, color)
                    if offset:
                        self.rect(offset - 1, row + 10, 2, 14, PANEL)
                    offset += w * v / 100
            if not i:
                self.rule(y + 158)
        return 352

    def draw(self, key, data, copy, *, export=False):
        h = getattr(self, key)(data, copy)
        w = self.width
        markup = "\n".join(self.marks)
        if export:
            self.marks = []
            y = 25
            for content, limit, size, weight, color in [
                (copy["title"], 52, 21, 700, TEXT), (copy["subtitle"], 71, 16, 500, MUTED)
            ]:
                for line in wrap(content, limit):
                    self.text(0, y, line, color, size, weight)
                    y += size + 6
                y += 4
            self.marks.append(f'<g transform="translate(0 {y})">{markup}</g>')
            y += h + 20
            for line in wrap(copy["note"], 82):
                self.text(0, y, line, MUTED, 14)
                y += 20
            y += 8
            source = copy["source"] + (" · " + " · ".join(copy["pages"]) if "pages" in copy else "")
            for line in wrap("Source · " + source, 81):
                self.text(0, y, line, CYAN, 14)
                y += 20
            w, h = w + 48, y + 34
            markup = f'<rect width="100%" height="100%" fill="{PANEL}"/><g transform="translate(24 16)">' + "\n".join(self.marks) + "</g>"
        style = "compact" if self.compact else "wide"
        attrs = f'width="{w}" height="{h}"' if export else f'class="electorate-{style}"'
        pattern = "participation" if key == "origins" else "unexpressed"
        ref = f"{key}-{style}"
        defs = ""
        if key != "composition":
            markup = markup.replace(f"#{pattern}", f"#{ref}-stripe")
            defs = (f'<defs><pattern id="{ref}-stripe" width="6" height="6" patternUnits="userSpaceOnUse">'
                    f'<rect width="6" height="6" fill="{RULE}"/><path d="M-1 1L1 -1M0 6L6 0M5 7L7 5" '
                    f'stroke="{MUTED}" stroke-width="1.6"/></pattern></defs>')
        return f"""<svg xmlns="http://www.w3.org/2000/svg" {attrs} viewBox="0 0 {w} {h}" role="img"
  aria-labelledby="{ref}-title" aria-describedby="{ref}-desc" focusable="false"
  font-family="Inter, Segoe UI, sans-serif" style="font-variant-numeric:tabular-nums">
<title id="{ref}-title">{escape(copy['title'])}</title>
<desc id="{ref}-desc">{escape(copy['description'])}</desc>
{defs}
{markup}
</svg>"""


def render(key, data, copy, lang):
    fr = lang == "fr"
    charts = "".join(Plot(lang, compact).draw(key, data, copy) for compact in [False, True])
    sources = source_link(data["source"], copy["source"])
    if key == "origins":
        rows = [[name, number(v, lang)] for name, v in data["preferences"]]
        rows.append([copy["mobilisation"], number(data["participation"], lang)])
        values = table(copy["headers"], rows)
    elif key == "composition":
        rows = []
        for name, now, target, total, bound in comparisons(data):
            prefix = ("Moins de " if fr else "Under ") if bound else ""
            rows.append([name, number(now, lang, percent=True), number(target, lang, percent=True, decimal=True),
                         prefix + number(total, lang, percent=True)])
        values = (f'<p>{escape(copy["tableTitle"])}</p>' + table(copy["headers"], rows)
                  + f'<p>{escape(copy["tableNote"])}</p>')
    else:
        values = ""
        for case in data["configurations"]:
            headers = [copy["headers"][0], case["opponent"], *copy["headers"][1:]]
            rows = [[name, *(number(v, lang, percent=True) for v in scores)]
                    for name, scores in zip(data["first_round"], case["rows"], strict=True)]
            values += table(headers, rows)
        sources = (copy["source"] + " · " + source_link(data["source"], copy["pages"][0])
                   + " · " + source_link(data["other_source"], copy["pages"][1]))
    label = "Données du graphique" if fr else "Chart data"
    details = f'<details class="analysis-chart-data"><summary>{label}</summary>{values}</details>'
    return figure(key, copy, f'<div class="electorate-plot">{charts}</div>{details}', sources)


if __name__ == "__main__":
    folder = ROOT / "content" / "analysis" / SLUG
    dest = ROOT / "assets" / "analysis" / SLUG
    dest.mkdir(parents=True, exist_ok=True)
    data = json.loads((folder / "data.json").read_text(encoding="utf-8"))
    for lang in ["en", "fr"]:
        copy = json.loads((folder / f"figures.{lang}.json").read_text(encoding="utf-8"))
        for key in data["groups"]:
            svg = Plot(lang, False).draw(key, data[key], copy[key], export=True)
            (dest / f"{key}.{lang}.svg").write_text(svg + "\n", encoding="utf-8", newline="\n")
