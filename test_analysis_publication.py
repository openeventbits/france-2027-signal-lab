"""Publication routing, editorial fidelity and source-link regression checks."""
from hashlib import sha256
from html import unescape
from pathlib import Path
import json
import re
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

from build_analysis_pages import CONTENT, archive_paths, article_paths, build_pages, publications

ROOT = Path(__file__).resolve().parent
# SHA-256 of the visible Word paragraphs joined by LF, including title, subtitle,
# section headings and research cutoff. Hyperlink destinations are checked separately.
APPROVED_TEXT = {
    "en": "510f7c9d1e88682f2ba10dc7067954802b79943e22339389aea2180186ea141b",
    "fr": "cc2ff4321f838feccfdaebdd16f2d26fb875191f4891c719cda7b005734673cd",
}
SOURCE_TRACKING = re.compile(
    r"(?:chatgpt|openai|utm_[^=&#]+|fbclid|gclid|msclkid|mc_cid|mc_eid)", re.I,
)


def visible_text(markup):
    return unescape(re.sub(r"<[^>]+>", "", markup))


class AnalysisPublicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = next(record for record in publications(ROOT) if record["id"] == "david-lisnard")
        cls.archives = archive_paths()
        cls.articles = article_paths(cls.record)
        cls.pages = build_pages(ROOT)

    def test_static_output_and_bilingual_metadata(self):
        for routes in (self.archives, self.articles):
            for language, route in routes.items():
                with self.subTest(route=route):
                    document = (ROOT / route.strip("/") / "index.html").read_text(encoding="utf-8")
                    self.assertEqual(document, self.pages[route])
                    self.assertIn(f'<html lang="{language}">', document)
                    self.assertIn(f'<link rel="canonical" href="https://france2027.app{route}">', document)
                    for alternate, destination in routes.items():
                        self.assertIn(f'<a href="{destination}" lang="{alternate}" hreflang="{alternate}"', document)
                        self.assertIn(f'<link rel="alternate" hreflang="{alternate}" href="https://france2027.app{destination}">', document)
                    self.assertIn(f'hreflang="x-default" href="https://france2027.app{routes["fr"]}"', document)
                    self.assertIn('data-section-family="analysis" aria-current="true"', document)
                    self.assertIn('<meta property="og:type"', document)
                    self.assertIn('<meta name="twitter:description"', document)
                    if route in self.articles.values() and not self.record["published_on"]:
                        self.assertNotIn('article:published_time', document)
                        self.assertNotIn('datePublished', document)
                    self.assertNotIn('<!-- figure:', document)

    def test_exact_approved_copy_paragraph_sequence_and_figures(self):
        for language, route in self.articles.items():
            with self.subTest(language=language):
                page = self.pages[route]
                body = page.split('<div class="analysis-prose">', 1)[1].split("</article>", 1)[0]
                headings = re.findall(r"^<h2>(.*?)</h2>$", body, re.M)
                self.assertEqual(len(headings), 4)
                self.assertEqual(len(re.findall(r"^<p>.*?</p>$", body, re.M)), 16)
                prose = re.findall(r"^<(p|h2)>(.*?)</\1>$", body, re.M)
                cutoff = re.search(r'<footer class="analysis-cutoff"><p>(.*?)</p>', body)[1]
                edition = self.record["editions"][language]
                text = "\n".join([edition["title"], edition["subtitle"],
                                  *(visible_text(block) for _, block in prose), visible_text(cutoff)])
                self.assertEqual(sha256(text.encode()).hexdigest(), APPROVED_TEXT[language])
                self.assertEqual(body.count('<figure class="analysis-figure"'), 3)
                for mark, count in (('class="analysis-comparison"', 5), ('aria-labelledby="favorability-title"', 11)):
                    preceding = body.split(mark, 1)[0]
                    self.assertEqual(len(re.findall(r"^<p>.*?</p>$", preceding, re.M)), count)

    def test_all_sources_and_url_hygiene(self):
        for route in self.articles.values():
            page = self.pages[route]
            body = page.split('<div class="analysis-prose">', 1)[1].split("</article>", 1)[0]
            prose = "\n".join(re.findall(r"^<p>.*?</p>$", body, re.M))
            self.assertEqual(len(re.findall(r'<a href=', prose)), 35)
            hrefs = [unescape(href) for href in re.findall(r'<a href="([^"]+)"', body)]
            self.assertEqual(len(hrefs), 41)
            self.assertEqual(sum(urlsplit(url).fragment == "page=18" for url in hrefs), 4)
            self.assertTrue(any(urlsplit(url).fragment == "page=9" for url in hrefs))
            self.assertTrue(any(urlsplit(url).fragment == "page=31" for url in hrefs))
            for href in hrefs:
                self.assertEqual(urlsplit(href).scheme, "https")
                self.assertNotRegex(unquote(href), SOURCE_TRACKING)

    def test_frozen_chart_values_and_axis(self):
        data = json.loads((ROOT / CONTENT / self.record["id"] / "data.json").read_text(encoding="utf-8"))
        self.assertEqual([row[1] for row in data["fillon"]["rows"]], [39, 21, 18, 12, 10])
        self.assertEqual([row[1:] for row in data["contenders"]["rows"]], [[43, 22], [19, 5], [11, 24], [1, 9]])
        self.assertEqual(data["favorability"]["rows"], [
            ["2026-09-02", 15, 58], ["2026-09-30", 24, 70], ["2026-11-04", 34, 62], ["2026-12-02", 46, 54],
        ])
        for route in self.articles.values():
            page = self.pages[route]
            points = re.search(r'<polyline points="([^"]+)"', page)[1]
            x = [float(point.split(",")[0]) for point in points.split()]
            for index, days in enumerate((28, 35, 28)):
                self.assertAlmostEqual((x[index + 1] - x[index]) / (x[-1] - x[0]), days / 91, places=4)
            self.assertRegex(page, r'text-anchor="end">0\s?%<')
            self.assertRegex(page, r'text-anchor="end">100\s?%<')

    def test_registry_and_sitemap_cover_every_analysis_edition(self):
        registry = json.loads((ROOT / "route_registry.json").read_text(encoding="utf-8"))
        routes = {r["path"]: r for r in registry["routes"] if r["family"] == "analysis"}
        self.assertEqual(set(routes), set(self.pages))
        for route in self.articles.values():
            self.assertEqual(routes[route]["entity_id"], self.record["id"])
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        sitemap = ElementTree.parse(ROOT / "sitemap-analysis.xml")
        self.assertEqual(
            {loc.text for loc in sitemap.findall(".//s:loc", ns)},
            {f"https://france2027.app{route}" for route in self.pages},
        )

    def test_new_publications_are_sorted_by_publication_date(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / CONTENT).mkdir(parents=True)
            records = []
            for key, published in (("older-entry", "2026-12-16"), ("newer-entry", "2027-01-02")):
                records.append({
                    **self.record, "id": key, "published_on": published,
                    "editions": {
                        lang: {**edition, "slug": key}
                        for lang, edition in self.record["editions"].items()
                    },
                })
            (root / CONTENT / "publications.json").write_text(json.dumps([*records, self.record]), encoding="utf-8")
            self.assertEqual([r["id"] for r in publications(root)], ["newer-entry", "older-entry", "david-lisnard"])


if __name__ == "__main__":
    unittest.main()

