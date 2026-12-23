"""Publication routing, editorial fidelity and source-link regression checks."""
from hashlib import sha256
from html import escape, unescape
from pathlib import Path
import json
import re
from struct import unpack
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import parse_qs, unquote, urlsplit
from xml.etree import ElementTree

from build_analysis_pages import CONTENT, archive_paths, article_paths, build_pages, publications

ROOT = Path(__file__).resolve().parent
# SHA-256 of the visible Word paragraphs joined by LF, including title, subtitle,
# section headings and research cutoff. Hyperlink destinations are checked separately.
APPROVED_TEXT = {
    "en": "510f7c9d1e88682f2ba10dc7067954802b79943e22339389aea2180186ea141b",
    "fr": "10404f22227802b197147bf4551cd1eb3f94a68240c4c30c126b6fb9a050c9c4",
}
APPROVED_LINKS = "2d478a6ae13257962d7e8df245d39080c8f846182b2e73f2efde2c521134f7e6"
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
                body = page.split('<div class="analysis-prose">', 1)[1].split('<div class="analysis-end">', 1)[0]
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
                figures = re.findall(r'<figure class="analysis-figure" aria-labelledby="([^"]+)-title">', body)
                self.assertEqual(figures, ["contenders", "fillon", "favorability"])
                self.assertNotRegex(body, r'<h3[^>]*>\s*(?:Fig(?:ure)?\.?|Graphique)\s*0?[1-3]\b')
                for figure, count in (("contenders", 2), ("fillon", 5), ("favorability", 11)):
                    preceding = body.split(f'aria-labelledby="{figure}-title"', 1)[0]
                    self.assertEqual(len(re.findall(r"^<p>.*?</p>$", preceding, re.M)), count)

    def test_all_sources_and_url_hygiene(self):
        for route in self.articles.values():
            page = self.pages[route]
            body = page.split('<div class="analysis-prose">', 1)[1].split('<div class="analysis-end">', 1)[0]
            prose = "\n".join(re.findall(r"^<p>.*?</p>$", body, re.M))
            integrated = [unescape(href) for href in re.findall(r'<a href="([^"]+)"', prose)]
            self.assertEqual(len(integrated), 35)
            self.assertEqual(sha256("\n".join(integrated).encode()).hexdigest(), APPROVED_LINKS)
            hrefs = [unescape(href) for href in re.findall(r'<a href="([^"]+)"', body)]
            self.assertEqual(len(hrefs), 41)
            self.assertEqual(sum(urlsplit(url).fragment == "page=18" for url in hrefs), 4)
            self.assertTrue(any(urlsplit(url).fragment == "page=9" for url in hrefs))
            self.assertTrue(any(urlsplit(url).fragment == "page=31" for url in hrefs))
            for href in hrefs:
                self.assertEqual(urlsplit(href).scheme, "https")
                self.assertNotRegex(unquote(href), SOURCE_TRACKING)

    def test_publication_date_and_localized_article_covers(self):
        published = self.record["published_on"]
        self.assertIsNotNone(published)
        self.assertGreater(published, self.record["research_cutoff"])
        self.assertIsNone(self.record["author"])
        for language, route in self.articles.items():
            page = self.pages[route]
            edition = self.record["editions"][language]
            cover = edition["cover"]
            url = "https://france2027.app" + cover["path"]
            data = (ROOT / cover["path"].lstrip("/")).read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(unpack(">II", data[16:24]), (1200, 630))
            for prop, value in {
                "og:type": "article",
                "og:url": "https://france2027.app" + route,
                "og:title": edition["title"],
                "og:description": edition["subtitle"],
                "og:image": url,
                "og:image:width": "1200",
                "og:image:height": "630",
                "og:image:alt": cover["alt"],
                "article:published_time": published,
            }.items():
                self.assertIn(f'<meta property="{prop}" content="{escape(value)}">', page)
            self.assertIn('<meta name="twitter:card" content="summary_large_image">', page)
            self.assertIn(f'<meta name="twitter:image" content="{url}">', page)
            schema = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', page)[1])
            self.assertEqual(schema["datePublished"], published)
            self.assertEqual(schema["headline"], edition["title"])
            self.assertEqual(schema["inLanguage"], language)
            archive = self.pages[self.archives[language]]
            self.assertIn(f'<time datetime="{published}">', page)
            self.assertIn(f'<time datetime="{published}">', archive)
            self.assertIn(escape(edition["subtitle"]), archive)
            self.assertIn(f'content="https://france2027.app/assets/social/analysis-{language}-', archive)
            self.assertNotIn('data-analysis-share', archive)

    def test_sharing_is_localized_and_uses_the_article_canonical(self):
        for language, route in self.articles.items():
            page = self.pages[route]
            canonical = "https://france2027.app" + route
            title = self.record["editions"][language]["title"]
            heading = "Partager cette analyse" if language == "fr" else "Share this analysis"
            section = page.split('<section class="analysis-share"', 1)[1].split("</section>", 1)[0]
            links = [urlsplit(unescape(href)) for href in re.findall(r'href="([^"]+)"', section)]
            self.assertEqual([(link.scheme, link.netloc, link.path) for link in links], [
                ("https", "x.com", "/intent/tweet"),
                ("https", "www.linkedin.com", "/sharing/share-offsite/"),
                ("mailto", "", ""),
            ])
            self.assertEqual([parse_qs(link.query) for link in links], [
                {"url": [canonical], "text": [title]},
                {"url": [canonical]},
                {"subject": [title], "body": [canonical]},
            ])
            self.assertNotRegex(unquote(section), SOURCE_TRACKING)
            self.assertIn(f'id="analysis-share-title">{heading}<', section)
            self.assertIn(f'<input type="url" readonly value="{canonical}">', section)
            self.assertIn('role="status"', section)
            self.assertLess(page.index('class="analysis-cutoff"'), page.index('data-analysis-share'))
            self.assertLess(page.index('data-analysis-share'), page.index('class="analysis-return"'))

    def test_chart_sharing_targets_and_downloads_in_both_languages(self):
        from lxml import html

        editions = {
            "david-lisnard": ["contenders", "fillon", "favorability"],
            "david-lisnard-electorate": ["origins", "composition", "runoffs"],
            "lecornu-budget": ["parliamentary-votes", "fiscal-effects", "pension-allowance", "fiscal-calendar"],
            "presidential-competition": ["f01", "f02", "f03", "f04", "f05"],
        }
        for slug, keys in editions.items():
            record = next(r for r in publications(ROOT) if r["id"] == slug)
            for lang, route in article_paths(record).items():
                page = html.fromstring(self.pages[route])
                charts = page.xpath('//figure[@class="analysis-figure"]')
                self.assertEqual([e.get("aria-labelledby") for e in charts], [k+"-title" for k in keys])
                for key, figure in zip(keys, charts, strict=True):
                    target = f"{key}-title"
                    link = f"https://france2027.app{route}#{target}"
                    self.assertEqual(len(page.xpath('//*[@id=$name]', name=target)), 1)
                    self.assertEqual(figure.xpath('.//a[@class="chart-link"]/@href'), [link])
                    copied, citation = figure.xpath('.//button/@data-chart-copy')
                    self.assertEqual(copied, link)
                    self.assertTrue(citation.endswith(link))
                    self.assertIn(figure.xpath('string(h3)'), citation)
                    self.assertIn(record["editions"][lang]["title"], citation)
                    self.assertNotRegex(citation, SOURCE_TRACKING)
                    downloads = figure.xpath('.//a[@download]/@href')
                    asset, = [url for url in downloads if url.endswith(".png")]
                    if record.get("svg_downloads"):
                        svg, = [url for url in downloads if url.endswith(".svg")]
                        self.assertTrue((ROOT / svg.lstrip("/")).is_file())
                        if key in record.get("versioned_svg_downloads", []):
                            original = ROOT / "assets" / "analysis" / slug / f"{key}.{lang}.svg"
                            markup = original.read_text(encoding="utf-8")
                            digest = sha256(markup.encode("utf-8")).hexdigest()[:16]
                            self.assertEqual(svg, f"/assets/analysis/{slug}/charts/{key}.{lang}.{digest}.svg")
                            self.assertEqual((ROOT / svg.lstrip("/")).read_text(encoding="utf-8"), markup)
                    else:
                        self.assertEqual(downloads, [asset])
                    self.assertRegex(asset, rf"^/assets/analysis/{slug}/charts/{key}[.]{lang}[.][0-9a-f]{{16}}[.]png$")
                    self.assertEqual(figure.xpath('.//div/@data-chart-asset'), [asset])
                    self.assertNotIn(asset, page.xpath('//@src'))
                    png = (ROOT / asset.lstrip("/")).read_bytes()
                    self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
                    self.assertEqual(unpack(">II", png[16:24])[0], 1600)

    def test_lecornu_budget_fidelity_and_figure_placement(self):
        from lxml import html

        record = next(r for r in publications(ROOT) if r["id"] == "lecornu-budget")
        self.assertEqual(record["research_cutoff"], "2026-12-22")
        expected = {
            "en": "97b2165db19f6ab76653af25c20391dd4c363f6b8e4dd8141858598a6c1900fb",
            "fr": "59b007a87b4fa22def4bd876608ce8ec80c1ff87615a75e32f8cdb806e4e66b3",
        }
        expected_links = {
            "en": "ee1b0d10d62956b021002fafe79d67ab1d6c20f07276b38d863c1e6e3c98d945",
            "fr": "7db27561f80ec07f167da250a9ec76217ac282d455b6a5c0d740c086fc53db6a",
        }
        for lang, route in article_paths(record).items():
            page = html.fromstring(self.pages[route])
            body = page.xpath('//div[@class="analysis-prose"]')[0]
            blocks = body.xpath("./p|./h2|./footer/p")
            copy = [record["editions"][lang][k] for k in ("title", "subtitle")]
            copy.extend(node.text_content() for node in blocks)
            self.assertEqual(sha256("\n".join(copy).encode()).hexdigest(), expected[lang])
            links = body.xpath("./p/a/@href")
            self.assertEqual(len(links), 38)
            self.assertEqual(sha256("\n".join(links).encode()).hexdigest(), expected_links[lang])
            self.assertTrue(all(not SOURCE_TRACKING.search(unquote(url)) for url in links))
            for local in (urlsplit(url) for url in links if url.startswith("/")):
                evidence = html.parse(str(ROOT / local.path.lstrip("/")))
                self.assertEqual(len(evidence.xpath('//*[@id=$name]', name=local.fragment)), 1)
            figures = body.xpath("./figure")
            self.assertEqual([len(figure.xpath("preceding-sibling::p|preceding-sibling::h2")) for figure in figures],
                             [6, 18, 28, 33])
            for figure in figures:
                self.assertEqual(len(figure.xpath(".//details/table")), 1)
            cover = record["editions"][lang]["cover"]["path"]
            self.assertEqual(unpack(">II", (ROOT / cover.lstrip("/")).read_bytes()[16:24]), (1200, 630))

    def test_modified_figure_cannot_offer_an_old_png(self):
        from build_analysis_pages import chart_actions
        sample = '<h3 id="contenders-title">Changed finding</h3><figcaption>  </figcaption>'
        changed = chart_actions(self.record, "fr", sample, ROOT)
        self.assertNotIn(" download=", changed)
        self.assertIn("Changed finding", changed)
        self.assertIn('class="chart-link"', changed)

    def test_presidential_competition_manuscripts_and_evidence(self):
        from lxml import html
        from analysis_competition import grouped_electorate, pair_bounds

        record = next(r for r in publications(ROOT) if r["id"] == "presidential-competition")
        folder = ROOT / CONTENT / record["id"]
        self.assertEqual(record["research_cutoff"], "2026-12-22")
        filenames = {"en": "FR27_Presidential_Competition_EN_Final.md", "fr": "FR27_Presidentielle_2027_FR_Final.md"}
        positions = [37, 55, 87, 115, 145]
        for lang, route in article_paths(record).items():
            manuscript = (folder / "evidence" / filenames[lang]).read_text(encoding="utf-8-sig").splitlines()
            expected = [re.sub(r"\[([^]]+)\]\(https?://[^)]+\)", r"\1", line).strip("# ").replace("*", "")
                        for line in manuscript if line.strip()]
            page = html.fromstring(self.pages[route])
            body = page.xpath('//div[@class="analysis-prose"]')[0]
            blocks = body.xpath("./p|./h2|./footer/p")
            edition = record["editions"][lang]
            actual = [edition["title"], edition["subtitle"], *(node.text_content() for node in blocks)]
            self.assertEqual(actual, expected)
            self.assertEqual(len(body.xpath("./h2")), 7)
            links = body.xpath("./p//a/@href")
            self.assertEqual(links, re.findall(r"\]\((https?://[^)]+)\)", "\n".join(manuscript)))
            self.assertEqual(len(links), 84)
            self.assertFalse(any(SOURCE_TRACKING.search(unquote(url)) for url in links))
            figures = body.xpath("./figure")
            self.assertEqual([f.get("aria-labelledby") for f in figures], [f"f{i:02d}-title" for i in range(1, 6)])
            self.assertEqual([len(f.xpath("preceding-sibling::p|preceding-sibling::h2")) for f in figures],
                             [sum(bool(line.strip()) for line in manuscript[4:position]) for position in positions])
            cover = edition["cover"]["path"]
            self.assertEqual(unpack(">II", (ROOT / cover.lstrip("/")).read_bytes()[16:24]), (1200, 630))
            self.assertIn(f'href="https://france2027.app{route}"', self.pages[route])
        data = json.loads((folder / "data.json").read_text(encoding="utf-8"))
        illustration = data["f01"]["illustration_1981"]
        self.assertEqual((illustration["valid_first"], illustration["valid_second"]), (29038117, 30350568))
        self.assertEqual([row[-1] for row in illustration["first_round"]], [4456922, 7505960, 8222432, 5225845])
        self.assertEqual([row[-1] for row in illustration["second_round"]], [15708262, 14642306])
        self.assertEqual(sum(row[-1] for row in illustration["second_round"]), illustration["valid_second"])
        self.assertEqual([row[2:] for row in data["f02"]["rows"]], [[190921,25538636], [None,29038117],
                         [4375894,30406038], [4570838,30462633], [4804713,28498471], [3834530,36719396],
                         [6421426,35883209], [7678491,36054394], [8133828,35132947]])
        self.assertEqual([[v for _, v in p["rows"]] for p in data["f03"]["panels"]],
                         [[1,24,15,47,3,3,6,1], [0,2,0,3,0,39,21,2,3,18,12]])
        self.assertEqual([grouped_electorate(panel, leading) for panel, leading in
                          zip(data["f03"]["panels"], data["f03"]["display_candidates"], strict=True)],
                         [[("Macron",47),("Mélenchon",24),("Hamon",15),("Le Pen",6),("other",8)],
                          [("Macron",39),("Pécresse",21),("Le Pen",18),("Zemmour",12),("other",10)]])
        measurements = {name: values for name, *values in data["f04"]["rows"]}
        self.assertEqual([pair_bounds([measurements[name][i] for name in names])
                          for i, names in enumerate(data["f04"]["pairs"])], [(38,68), (0,15), (6,11)])
        self.assertEqual([sum(len(p["rows"]) for p in data["f05"]["history"]), data["f05"]["claim_count"]], [7,5])
        alignment = data["f05"]["claim_alignment"]
        self.assertEqual(alignment, [["Mélenchon","Mélenchon"],[None,None],["Macron","Macron"],["Fillon",None],["Le Pen","Le Pen"]])
        for i, panel in enumerate(data["f05"]["history"]):
            self.assertEqual({row[i] for row in alignment if row[i] is not None}, {name for name, _ in panel["rows"]})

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

    def test_published_rss_matches_archive_and_canonicals(self):
        from email.utils import parsedate_to_datetime
        from build_analysis_pages import build_feeds, feed_path, ORIGIN
        from lxml import html

        records = publications(ROOT)
        feeds = build_feeds(records)
        seen = set()
        for lang, archive in self.archives.items():
            path = feed_path(lang)
            self.assertEqual((ROOT / path[1:]).read_text("utf8"), feeds[path])
            rss = ElementTree.fromstring(feeds[path])
            self.assertEqual((rss.tag, rss.get("version")), ("rss", "2.0"))
            channel = rss.find("channel")
            self.assertEqual(channel.findtext("language"), lang)
            self.assertEqual(channel.findtext("link"), ORIGIN + archive)
            self.assertEqual(channel.find("{http://www.w3.org/2005/Atom}link").get("href"), ORIGIN + path)
            index = html.fromstring(self.pages[archive])
            paths = [article_paths(record)[lang] for record in records]
            self.assertEqual(index.xpath('//article[@class="analysis-entry"]//a/@href'), paths)
            items = channel.findall("item")
            self.assertEqual(len(items), len(records))
            for item, record, route in zip(items, records, paths):
                self.assertEqual(item.findtext("link"), ORIGIN + route)
                self.assertEqual(item.findtext("title"), record["editions"][lang]["title"])
                self.assertEqual(item.findtext("description"), record["editions"][lang]["subtitle"])
                self.assertEqual(parsedate_to_datetime(item.findtext("pubDate")).date().isoformat(),
                                 record["published_on"])
                guid = item.find("guid")
                self.assertEqual(guid.get("isPermaLink"), "false")
                self.assertNotIn(guid.text, seen)
                seen.add(guid.text)

            for route in [archive, *paths]:
                page = html.fromstring(self.pages[route])
                self.assertEqual(page.xpath('//link[@type="application/rss+xml"]/@href'), [ORIGIN + path])
                self.assertEqual(page.xpath('//main//a[@type="application/rss+xml"]/@href'), [path])
                schema, crumbs = [json.loads(s) for s in page.xpath('//script[@type="application/ld+json"]/text()')]
                self.assertEqual(crumbs["@type"], "BreadcrumbList")
                self.assertEqual(crumbs["itemListElement"][-1]["item"], ORIGIN + route)
                self.assertEqual(schema["url"], ORIGIN + route)
                self.assertEqual(schema["publisher"]["name"], "France 2027 Signal Lab")
                if route == archive:
                    self.assertEqual(schema["@type"], "CollectionPage")
                    self.assertEqual([e["url"] for e in schema["mainEntity"]["itemListElement"]],
                                     [ORIGIN + p for p in paths])
                    continue
                record = records[paths.index(route)]
                self.assertEqual(schema["@type"], "Article")
                self.assertEqual(schema.get("dateModified"), record.get("modified_on"))
                self.assertEqual(schema.get("author", {}).get("name"), record.get("author"))
                self.assertIn(schema["publisher"]["name"], page.xpath('//p[@class="analysis-byline"]')[0].text_content())
                links = page.xpath('//nav[@class="fr27-reading"]/a/@href')
                self.assertEqual(len(links), len(set(links)))
                self.assertNotIn(route, links)
                if record.get("poll_wave_id"):
                    self.assertTrue(any("/sondages/" in href for href in links))
                for href in links:
                    parts = urlsplit(href)
                    destination = ROOT / parts.path.strip("/") / "index.html"
                    self.assertTrue(destination.is_file(), href)
                    if parts.fragment:
                        self.assertIsNotNone(html.parse(str(destination)).find(f'.//*[@id="{parts.fragment}"]'))

    def test_new_article_drafts_and_explicit_revision(self):
        from build_analysis_pages import build_feeds, feed_path, main
        from unittest.mock import patch

        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "candidates").mkdir()
            (root / "candidates/index.html").write_text('<strong id="fr27-hud-domains-value">1</strong>')
            entry = {"id": "example", "published_on": "2027-01-02", "research_cutoff": "2027-01-01",
                     "modified_on": "2027-01-03", "editions": {
                         lang: {"slug": "example", "title": "A & B", "subtitle": "A < B & C"}
                         for lang in self.archives}}
            directory = root / CONTENT / entry["id"]
            directory.mkdir(parents=True)
            for lang in self.archives:
                (directory / f"{lang}.html").write_text("<p>Example</p>")
            draft = {"id": "draft", "published_on": None, "research_cutoff": "2027-01-01",
                     "editions": {lang: {"slug": "draft"} for lang in self.archives}}
            manifest = root / CONTENT / "publications.json"
            manifest.write_text(json.dumps([draft, entry]))
            with patch("sys.argv", ["build_analysis_pages.py", "--root", folder]):
                main()
            for lang, path in article_paths(entry).items():
                article = (root / path.strip("/") / "index.html").read_text("utf8")
                self.assertIn('article:modified_time" content="2027-01-03"', article)
                self.assertIn('"dateModified": "2027-01-03"', article)
                self.assertIn('<time datetime="2027-01-03">', article)
                feed = feed_path(lang)
                rss = ElementTree.parse(root / feed[1:])
                self.assertEqual([i.text for i in rss.findall("./channel/item/title")], ["A & B"])
                entry["editions"][lang]["slug"] = "renamed"
                updated = ElementTree.fromstring(build_feeds([entry])[feed])
                self.assertEqual(rss.findtext("./channel/item/guid"), updated.findtext("./channel/item/guid"))
            manifest.write_text(json.dumps([{**entry, "modified_on": "2026-12-30"}]))
            with self.assertRaises(ValueError):
                publications(root)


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
