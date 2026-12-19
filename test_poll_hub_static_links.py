from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

import build_poll_hub_static_links as static_links


ROOT = Path(__file__).resolve().parent


class PollHubStaticLinksTests(unittest.TestCase):
    def test_coverage_matches_publication_and_reviewed_evidence(self):
        from lxml import html
        from commission_notice_coverage import coverage_summary

        registry = json.loads((ROOT / "commission_notice_registry.json").read_bytes())
        notices = {n["notice_id"]: n for n in registry["notices"]}
        summary = coverage_summary(registry)
        # Only compare with source data here. The scheduled job writes the
        # publication manifest after building the hubs.
        for language, path in static_links.HUBS.items():
            tree = html.fromstring(path.read_text(encoding="utf8"))
            [panel] = tree.xpath('//details[@id="poll-coverage"]')
            self.assertNotIn("open", panel.attrib)
            self.assertTrue(panel.xpath('preceding::section[@class="fr27-recent-polls"]'))
            rows = panel.xpath('./ul/li')
            self.assertEqual([r.get("data-notice") for r in rows], summary["unresolved_notice_ids"])
            self.assertEqual(len(rows), summary["unresolved"])
            self.assertEqual(panel.xpath('summary//time/@datetime')[-1], registry["coverage_checked_on"])
            for row in rows:
                notice = notices[row.get("data-notice")]
                self.assertEqual(row.xpath('.//a/@href')[0], notice["resolved_url"])
                self.assertEqual(row.xpath('.//time/@datetime'), [notice["listed_date"]])
                self.assertIn(notice["notice_id"].split(":")[1], row.text_content())
                self.assertTrue(row.xpath('./div[2]/b/text()'))
            states = {r.get("data-notice"): r.get("data-status") for r in rows}
            for number in ("10371", "10319", "10333", "10327", "10414", "10260"):
                self.assertEqual(states["commission:" + number], "partial")
            self.assertEqual(states["commission:10264"], "document")
            self.assertEqual(states["commission:10424"], "unmatched")
            self.assertNotIn("commission:10439", states)

    @classmethod
    def setUpClass(cls):
        cls.explorer = json.loads(
            (ROOT / "poll_explorer.json").read_text(
                encoding="utf-8"
            )
        )
        cls.waves = cls.explorer["waves"]

    def test_committed_hubs_match_generated_contract(self):
        for language, path in static_links.HUBS.items():
            with self.subTest(language=language):
                actual = path.read_text(
                    encoding="utf-8"
                )

                expected = static_links.expected_document(
                    path,
                    waves=self.waves,
                    language=language,
                )

                self.assertEqual(actual, expected)

    def test_every_wave_has_crawlable_static_link(self):
        expected_count = (
            len(self.waves)
            + sum('wave_id' in entry for entry in static_links.directory_entries(self.waves)[:10])
        )

        for language, path in static_links.HUBS.items():
            with self.subTest(language=language):
                document = path.read_text(
                    encoding="utf-8"
                )

                hrefs = re.findall(
                    r'<a class="polling-wave-open-link" '
                    r'href="([^"]+)"',
                    document,
                )

                self.assertEqual(
                    len(hrefs),
                    expected_count,
                )

                key = (
                    "page_path_fr"
                    if language == "fr"
                    else "page_path_en"
                )

                for wave in self.waves:
                    self.assertIn(
                        wave[key],
                        hrefs,
                    )

    def test_latest_ten_mixed_entries_are_linked_twice(self):
        for language, path in static_links.HUBS.items():
            with self.subTest(language=language):
                document = path.read_text(
                    encoding="utf-8"
                )

                hrefs = re.findall(
                    r'<a class="polling-wave-open-link" '
                    r'href="([^"]+)"',
                    document,
                )

                key = (
                    "page_path_fr"
                    if language == "fr"
                    else "page_path_en"
                )

                latest_paths = {
                    wave[key]
                    for wave in static_links.directory_entries(self.waves)[:10] if 'wave_id' in wave
                }

                for wave in self.waves:
                    expected = (
                        2
                        if wave[key] in latest_paths
                        else 1
                    )

                    self.assertEqual(
                        hrefs.count(wave[key]),
                        expected,
                    )

    def test_static_links_are_language_safe(self):
        fr_document = static_links.HUBS[
            "fr"
        ].read_text(encoding="utf-8")

        en_document = static_links.HUBS[
            "en"
        ].read_text(encoding="utf-8")

        fr_hrefs = re.findall(
            r'<a class="polling-wave-open-link" '
            r'href="([^"]+)"',
            fr_document,
        )

        en_hrefs = re.findall(
            r'<a class="polling-wave-open-link" '
            r'href="([^"]+)"',
            en_document,
        )

        self.assertTrue(
            all(
                href.startswith("/sondages/")
                for href in fr_hrefs
            )
        )

        self.assertTrue(all(href.startswith('/en/sondages/') for href in en_hrefs))

    def test_sources_are_in_main_latest_and_complete_directories(self):
        from lxml import html
        for language, path in static_links.HUBS.items():
            tree = html.fromstring(path.read_text(encoding='utf-8'))
            expected = static_links.directory_entries(self.waves)
            for container, entries in [('latest-wave-directory', expected[:10]), ('polling-browse-panel', expected)]:
                rows = tree.xpath(f'//*[@id="{container}"]//tbody/tr')
                self.assertEqual(len(rows), len(entries))
                for row, entry in zip(rows, entries):
                    self.assertEqual(row.xpath('.//a/@href'), [entry[f'page_path_{language}']])
                sources = [row for row in rows if row.get('data-source-scenario-id')]
                self.assertEqual(len(sources), sum('source_scenario_id' in e for e in entries))
                expected_sources = {e['source_scenario_id']: e for e in entries if 'source_scenario_id' in e}
                for row in sources:
                    entry = expected_sources[row.get('data-source-scenario-id')]
                    self.assertIn(entry['commissioner'], row.text_content())
                    self.assertIn('SOURCE', row.text_content())
                    for candidate in entry['candidates']:
                        self.assertIn(candidate['candidate_name'], row.text_content())
                    self.assertIn('&lt;1%', html.tostring(row, encoding='unicode'))

    def test_og_cover_workflow_validates_static_links(self):
        workflow = (
            ROOT
            / ".github"
            / "workflows"
            / "refresh-og-cover.yml"
        ).read_text(encoding="utf-8")

        self.assertIn(
            "test_poll_hub_static_links.py",
            workflow,
        )



    def test_recent_links_precede_the_controls_and_match_the_current_corpus(self):
        from lxml import html

        waves = [wave for wave in static_links.directory_entries(self.waves)
                 if wave.get("wave_id") and any(
                     row.get("election_scope") != "retrospective_2022_revote"
                     for row in wave["scenarios"])]
        for language, path in static_links.HUBS.items():
            document = path.read_text(encoding="utf-8")
            self.assertLess(document.index("fr27-recent-polls"), document.index('id="compare-title"'))
            links = html.fromstring(document).xpath(
                '//section[@class="fr27-recent-polls"]//a[starts-with(@href, "/")]/@href')
            self.assertEqual(links, [wave[f"page_path_{language}"] for wave in waves[:3]])
            self.assertEqual(len(waves), self.explorer["default_2027"]["metrics"]["wave_count"])

    def test_poll_workflow_tracks_the_generated_browser_citations(self):
        workflow = (ROOT / ".github/workflows/update-polls.yml").read_text(encoding="utf-8")
        for command in ("git status --porcelain --", "git add --", "git diff --exit-code --"):
            block = next(part for part in workflow.split(command)[1:]
                         if "poll_pages_manifest.json" in part.split("\n\n", 1)[0])
            self.assertIn("assets/public-poll-citations.js", block.split("\n\n", 1)[0])

    def test_update_polls_workflow_regenerates_static_links(self):
        workflow = (
            ROOT
            / ".github"
            / "workflows"
            / "update-polls.yml"
        ).read_text(encoding="utf-8")

        commands = [
            line.strip()
            for line in workflow.splitlines()
        ]

        self.assertEqual(
            commands.count(
                "python -B "
                "build_poll_hub_static_links.py"
            ),
            2,
        )

        self.assertEqual(
            commands.count(
                "python -B "
                "build_poll_hub_static_links.py "
                "--check"
            ),
            2,
        )

        self.assertIn(
            "test_poll_hub_static_links.py",
            workflow,
        )


if __name__ == "__main__":
    unittest.main()
