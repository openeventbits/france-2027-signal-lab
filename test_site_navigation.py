"""Check the meaning of navigation on every published and compatibility page."""
import json
from pathlib import Path
import unittest
from urllib.parse import urljoin

from lxml import html

from analysis_links import article_paths, publications
from fr27_section_launcher import FAMILIES
from introduction_links import ROUTES

ROOT = Path(__file__).resolve().parent
SITE = "https://france2027.app"


class SiteNavigationTests(unittest.TestCase):
    def test_all_published_destinations(self):
        registry = json.loads((ROOT / "route_registry.json").read_text("utf8"))
        for row in registry["routes"] + registry["compatibility_pages"]:
            with self.subTest(page=row["path"]):
                self.verify(row)

    def verify(self, row):
        lang = row["language"]
        dashboard = "/en/" if lang == "en" else "/"
        home = ROUTES[lang]
        doc = html.fromstring((ROOT / row["source_file"]).read_text("utf8"))
        self.assertEqual(doc.get("lang"), lang)
        base = SITE + row["path"]
        self.assertEqual(doc.xpath('//link[@rel="canonical"]/@href'), [row["canonical_url"]])

        def destinations(xpath):
            return [urljoin(base, href) for href in doc.xpath(xpath + "/@href")]

        if row.get("kind") == "introduction":
            self.assertEqual(row["path"], home)
            self.assertEqual(destinations('//a[@class="brand"]'), [SITE + home + "#top"] * 2)
            self.assertEqual(destinations('//a[@class="primary"]'), [SITE + dashboard])
            self.assertIn(SITE + dashboard, destinations("//footer//a"))
            return
        if row.get("kind") == "home":
            self.assertEqual(row["path"], dashboard)
            self.assertEqual(destinations('//h1/a[@class="dashboard-brand"]'), [SITE + home])
            self.assertFalse(doc.xpath("//h1//button|//button//a"))
            nav = json.loads(doc.get_element_by_id("published-dashboard-navigation").text)
            self.assertEqual(nav["introductions"], ROUTES)
            latest = next(r for r in publications(ROOT) if r["published_on"])
            for code in ROUTES:
                self.assertEqual(nav["featured"][code]["title"], latest["editions"][code]["title"])
                self.assertEqual(nav["featured"][code]["url"], article_paths(latest)[code])
                for family, fr, en in FAMILIES:
                    self.assertEqual(nav["hubs"][family][code], (fr if code == "fr" else en)[1])
            return

        self.assertEqual(destinations('//a[@class="candidate-brand"]'), [SITE + home])
        self.assertEqual(destinations('//a[@class="fr27-dashboard-cta"]'), [SITE + dashboard])
        for family, fr, en in FAMILIES:
            self.assertEqual(destinations(f'//a[@data-section-family="{family}"]'),
                             [SITE + (fr if lang == "fr" else en)[1]])
        crumbs = [a for a in doc.xpath('//nav//a') if a.text_content().strip().upper() in {"HOME", "ACCUEIL"}]
        has_home = row.get("kind") not in (None, "candidate-detail", "candidate-archive", "poll-source-evidence")
        self.assertEqual(len(crumbs), int(has_home))
        for link in crumbs:
            self.assertEqual(link.text_content().strip().upper(), "HOME" if lang == "en" else "ACCUEIL")
            self.assertEqual(urljoin(base, link.get("href")), SITE + home)
        objects = [json.loads(s) for s in doc.xpath('//script[@type="application/ld+json"]/text()')]
        lists = [obj for obj in objects if obj.get("@type") == "BreadcrumbList"]
        self.assertEqual(len(lists), int(has_home and row["path"] not in ("/sondages/", "/en/sondages/")))
        for trail in lists:
            first = trail["itemListElement"][0]
            self.assertEqual(first["item"], SITE + home)
            self.assertEqual(first["name"].upper(), crumbs[0].text_content().strip().upper())
            self.assertEqual(first["position"], 1)
        if row["path"] == "/en/issues/":
            self.assertNotIn("30 J", doc.text_content())
        if row["path"] == "/en/sondages/":
            for label in ("Period", "Display", "Historical candidate comparison", "Chart legend"):
                self.assertIn(label, doc.xpath("//@aria-label"))
            self.assertIn("COMPARABLE SERIES", doc.text_content())
            self.assertNotIn("SÉRIE COMPARABLE", doc.text_content())
        if not row.get("kind"):
            self.assertIn(row["canonical_url"], destinations('//section[@class="poll-detail-hero"]//a'))
            for href in destinations('//section[starts-with(@id, "scenario-")]//a'):
                self.assertTrue(href.startswith(row["canonical_url"] + "#scenario-"))
