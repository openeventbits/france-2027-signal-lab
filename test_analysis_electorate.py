"""Regression checks for the second Lisnard publication."""
from hashlib import sha256
from html import unescape
import json
import re
from struct import unpack
import unittest

from analysis_electorate import Plot, ROOT, SLUG, comparisons
from build_analysis_pages import article_paths, build_pages, publications

# Word paragraphs joined by LF, including the approved Odoxa correction.
# The heading, rows and source note of the English exhibit are checked separately.
COPY = {
    "en": "48a31857a86becd15663576b304f0c81200c65930bf66e1da04fe3054dca6a99",
    "fr": "381772542d0e6348d0a84cdb0c2ce44fc68c32a495c62e73c7ac8fd956e80aa1",
}


class ElectorateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entry = next(r for r in publications(ROOT) if r["id"] == SLUG)
        cls.content = ROOT / "content" / "analysis" / SLUG
        cls.data = json.loads((cls.content / "data.json").read_text(encoding="utf-8"))
        cls.assets = ROOT / "assets" / "analysis" / SLUG
        cls.pages = build_pages(ROOT)

    def test_prose_placement_and_sharing(self):
        paths = article_paths(self.entry)
        for lang, path in paths.items():
            page = self.pages[path]
            self.assertEqual(page, (ROOT / path.strip("/") / "index.html").read_text(encoding="utf-8"))
            edition = self.entry["editions"][lang]
            blocks = [edition["title"], edition["subtitle"]]
            positions = []
            for line in (self.content / f"{lang}.html").read_text(encoding="utf-8").splitlines():
                if line.startswith("<!-- figure:"):
                    positions.append((len(blocks) - 1, line[12:-4]))
                else:
                    blocks.append(unescape(re.sub("<[^>]+>", "", line)))
            self.assertEqual(positions, [(8, "origins"), (21, "composition"), (38, "runoffs")])
            self.assertEqual(sha256("\n".join(blocks).encode()).hexdigest(), COPY[lang])
            self.assertEqual(page.count('<figure class="analysis-figure"'), 3)
            self.assertEqual(page.count('<details class="analysis-chart-data"'), 3)
            self.assertIn("10371-pres-iv-opinionway-cnews-12-novembre.pdf#page=14", page)
            self.assertNotRegex(page, r"(?i)(?:utm_|fbclid|gclid|chatgpt\.com)")
            self.assertIn("data-analysis-share", page)
            self.assertIn(f'<meta property="og:url" content="https://france2027.app{path}">', page)
            self.assertIn(f'https://france2027.app/assets/analysis/{SLUG}/{lang}.png', page)
            self.assertEqual(unpack(">II", (self.assets / f"{lang}.png").read_bytes()[16:24]), (1200, 630))

    def test_contributions_thresholds_and_runoffs(self):
        d = self.data
        self.assertEqual(d["research_cutoff"], "2026-12-16")
        self.assertEqual(sum(v for _, v in d["origins"]["preferences"]), 11)
        self.assertEqual(d["origins"]["participation"], 2.5)
        self.assertEqual([(now, round(need, 1), total, bound)
                          for _, now, need, total, bound in comparisons(d["composition"])],
                         [(22, 40.7, 60, False), (43, 79.6, 74, False),
                          (15, 27.8, 20, True), (7, 13.0, 10, True)])
        self.assertEqual([c["rows"] for c in d["runoffs"]["configurations"]],
                         [[[56, 21, 23], [55, 5, 40]], [[5, 37, 58], [29, 10, 61]]])

    def test_exports_match_inputs(self):
        for lang in COPY:
            copy = json.loads((self.content / f"figures.{lang}.json").read_text(encoding="utf-8"))
            for key in self.data["groups"]:
                svg = Plot(lang, False).draw(key, self.data[key], copy[key], export=True)
                self.assertEqual((self.assets / f"{key}.{lang}.svg").read_text(encoding="utf-8"), svg + "\n")
                width, height = map(int, re.search(r'width="(\d+)" height="(\d+)"', svg).groups())
                png = (self.assets / f"{key}.{lang}.png").read_bytes()
                self.assertEqual(unpack(">II", png[16:24]), (width * 4, height * 4))
