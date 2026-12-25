import json
from pathlib import Path
from lxml import html
import unittest

from public_poll_citations import UNAVAILABLE_EVIDENCE, is_unavailable_destination

ROOT = Path(__file__).resolve().parent


class PublicReleaseContracts(unittest.TestCase):
    def test_home_footer_announced_date_uses_the_shared_tooltip(self):
        cases = (
            ("fr", "index.html", "COMPTE À REBOURS",
             "Date annoncée du premier tour, sous réserve du décret de convocation des électeurs."),
            ("en", "en/index.html", "COUNTDOWN",
             "Announced first-round date, pending the official decree convening voters."),
        )
        for lang, filename, label, qualification in cases:
            with self.subTest(language=lang):
                document = html.fromstring((ROOT / filename).read_text(encoding="utf-8"))
                trigger = document.get_element_by_id("fr27-hud-countdown-info")
                zone = trigger.getparent()
                self.assertIn("fr27-zone-countdown", zone.classes)
                self.assertEqual(zone.get("data-clock-target"), "first")
                self.assertEqual(trigger.text_content().strip(), label)
                self.assertIn("fr27-hud-label-with-info", trigger.classes)
                self.assertIn("data-fr27-tooltip", trigger.attrib)
                self.assertEqual(trigger.get("data-fr27-tooltip-affordance"), "term")
                self.assertEqual(trigger.get("tabindex"), "0")
                self.assertNotIn("title", trigger.attrib)
                self.assertFalse(zone.find_class("fr27-countdown-date"))
                catalog = (ROOT / "locales" / f"{lang}.js").read_text(encoding="utf-8")
                self.assertIn(
                    f'"election_clock.first_round_date_tooltip": "{{date}} — {qualification}"',
                    catalog,
                )

    def test_every_public_clock_qualifies_its_date_in_its_page_language(self):
        registry = json.loads((ROOT / "route_registry.json").read_bytes())
        clocks = set()
        for route in registry["routes"]:
            if route["family"] not in {"core", "polls", "candidates", "agenda", "issues", "analysis"}:
                continue
            document = html.fromstring((ROOT / route["source_file"]).read_text(encoding="utf-8"))
            nodes = document.xpath(
                '//*[contains(concat(" ", normalize-space(@class), " "), " candidate-countdown-date ") '
                'or contains(concat(" ", normalize-space(@class), " "), " masthead-countdown-date ") '
                'or contains(concat(" ", normalize-space(@class), " "), " fr27-countdown-date ")]'
            )
            if not nodes:
                # Some non-voting utility routes deliberately omit the clock.
                self.assertIn(route["family"], {"core"})
                continue
            clocks.add((route["family"], route["language"]))
            self.assertIn("/assets/fr27-election-calendar.js", document.xpath("//script/@src"))
            for node in nodes:
                with self.subTest(route=route["path"]):
                    text = node.text_content().casefold()
                    expected = "announced date" if route["language"] == "en" else "date annoncée"
                    self.assertIn(expected, text)
                    self.assertIn("11 apr 2027" if route["language"] == "en" else "11 avr. 2027", text)
                    if node.tag == "time":
                        self.assertEqual(node.get("datetime"), "2027-04-11")
                    self.assertNotIn("date annoncée" if route["language"] == "en" else "announced date", text)
        self.assertEqual(len(clocks), 12)

    def test_invalid_legacy_citations_never_appear_as_links_or_citation_metadata(self):
        self.assertEqual(len(UNAVAILABLE_EVIDENCE), 13)
        registry = json.loads((ROOT / "route_registry.json").read_bytes())
        historical = json.loads((ROOT / "polls.json").read_bytes())
        historical += json.loads((ROOT / "second_round_polls.json").read_bytes())["events"]
        self.assertTrue(all(any(row["source_url"] == url for row in historical) for url in UNAVAILABLE_EVIDENCE))

        def citation_values(data):
            if isinstance(data, dict):
                for key, value in data.items():
                    if key in {"isBasedOn", "citation", "url", "@id", "sameAs", "contentUrl"}:
                        yield from citation_values(value)
                    elif isinstance(value, (list, dict)):
                        yield from citation_values(value)
            elif isinstance(data, list):
                for value in data:
                    yield from citation_values(value)
            elif isinstance(data, str):
                yield data

        for route in registry["routes"] + registry.get("compatibility_pages", []):
            filename = route.get("source_file")
            if not filename:
                continue
            document = html.fromstring((ROOT / filename).read_text(encoding="utf-8"))
            links = document.xpath('//@href | //@src | //meta/@content')
            for tag in document.xpath('//script[@type="application/ld+json"]'):
                links.extend(citation_values(json.loads(tag.text)))
            self.assertFalse([url for url in links if is_unavailable_destination(url)], filename)

    def test_raw_browser_citation_resolution_is_never_used_by_renderers(self):
        for filename in ("index.html", "en/index.html", "assets/hybrid-dashboard.js",
                         "assets/candidate-page.js", "assets/polling-lab.js"):
            self.assertNotIn("fr27PublicPollSource(", (ROOT / filename).read_text(encoding="utf-8"), filename)
