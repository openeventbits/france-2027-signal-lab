import copy
import hashlib
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

import build_candidate_reference as reference
from candidate_hub import DIRECTORY_ASSETS, directory_asset_urls
from candidate_candidacy_status import active_candidate_records
from candidate_page_contract import (
    candidate_detail_artifacts,
    project_candidate_page_index,
    project_candidate_page_lifecycle,
)
from candidate_portraits import load_candidate_portraits


ROOT = Path(__file__).resolve().parent


class CandidateHubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = reference.load_sources(ROOT)
        cls.active = active_candidate_records(
            cls.sources["candidate_candidacy_status"]
        )
        cls.page_index = project_candidate_page_index(
            cls.sources["candidate_candidacy_status"]
        )
        cls.artifacts = reference.build_all_active_artifacts(
            cls.sources,
            ROOT,
        )
        cls.fr = cls.artifacts[Path("candidates/index.html")].decode("utf-8")
        cls.en = cls.artifacts[Path("en/candidates/index.html")].decode("utf-8")
        cls.javascript = (ROOT / "assets/candidate-hub.js").read_text(
            encoding="utf-8"
        )
        cls.css = (ROOT / "assets/candidate-hub.css").read_text(
            encoding="utf-8"
        )
        cls.shell_css = (ROOT / "assets/candidate-page-shell.css").read_text(
            encoding="utf-8"
        )
        cls.hud_javascript = (
            ROOT / "assets/candidate-family-hud.js"
        ).read_text(encoding="utf-8")

    @staticmethod
    def _candidate_ids(document):
        return re.findall(r'<article class="candidate-hub-card"[^>]*data-candidate-id="([^"]+)"', document)

    @staticmethod
    def _card_links(document):
        cards = re.findall(
            r'<article class="candidate-hub-card"(?P<attrs>[^>]*)>(?P<body>.*?)</article>',
            document,
            re.DOTALL,
        )
        result = {}
        for attrs, body in cards:
            candidate_id = re.search(r'data-candidate-id="([^"]+)"', attrs).group(1)
            links = re.findall(r'<a[^>]+href="([^"]+)"', body)
            result[candidate_id] = links
        return result

    def test_hub_count_and_membership_equal_canonical_active_roster(self):
        expected = {candidate["candidate_id"] for candidate in self.active}
        for document in (self.fr, self.en):
            ids = self._candidate_ids(document)
            self.assertEqual(len(ids), len(self.active))
            self.assertEqual(set(ids), expected)
            self.assertEqual(len(ids), len(set(ids)))
            self.assertIn(
                f"<strong data-candidate-total>{len(self.active)}</strong>",
                document,
            )

    def test_retained_archives_are_discoverable_outside_active_cards(self):
        archived_ids = project_candidate_page_lifecycle(
            self.sources["candidate_candidacy_status"], ROOT
        )["retained_archived_ids"]
        self.assertTrue(archived_ids)
        for lang, document in (("fr", self.fr), ("en", self.en)):
            from lxml import html
            tree = html.fromstring(document)
            archive_links = tree.xpath('//*[@data-candidate-archive-directory]//a/@href')
            prefix = "/en" if lang == "en" else ""
            for candidate_id in archived_ids:
                self.assertIn(f"{prefix}/candidates/{candidate_id}/", archive_links)
                self.assertNotIn(candidate_id, self._candidate_ids(document))
        self.assertIn('selected === "archived"', self.javascript)

    def test_active_dossier_becomes_retained_ruled_out_archive(self):
        from build_candidate_signals import build_candidate_signals
        from fetch_claims_under_scrutiny import build_candidate_query

        candidate_id = "edouard-philippe"
        sources = copy.deepcopy(self.sources)
        registry = sources["candidate_candidacy_status"]
        record = next(item for item in registry["candidates"]
                      if item["candidate_id"] == candidate_id)
        self.assertIn(candidate_id, {item["candidate_id"] for item in self.active})
        record.update(status="ruled_out", display_tier="hidden")
        sources["claims_under_scrutiny"]["candidate_query"] = build_candidate_query(registry)
        sources["candidate_signals"] = build_candidate_signals(
            sources["polls"], sources["news_wire"],
            sources["claims_under_scrutiny"], registry,
        )
        # Attention refreshes only the active field; the retained dossier owns
        # the last published attention snapshot after the transition.
        attention = sources["candidate_attention"]
        attention["candidates"] = [item for item in attention["candidates"]
                                   if item["candidate_id"] != candidate_id]
        attention["candidate_universe"]["count"] -= 1
        attention["candidate_universe"]["article_eligible_count"] -= 1
        attention["validation"]["candidate_count"] -= 1
        attention["validation"]["observed_candidate_count"] -= 1

        with tempfile.TemporaryDirectory() as directory:
            site_root = Path(directory)
            paths = candidate_detail_artifacts(candidate_id)
            for path in paths:
                (site_root / path).parent.mkdir(parents=True, exist_ok=True)
                (site_root / path).write_bytes(self.artifacts[path])
            before = {path: (site_root / path).read_bytes() for path in paths}
            lifecycle = project_candidate_page_lifecycle(registry, site_root)
            self.assertEqual(lifecycle["retained_archived_ids"], [candidate_id])
            self.assertNotIn(candidate_id, lifecycle["active_ids"])
            self.assertNotIn(candidate_id, lifecycle["prunable_ids"])
            with self.assertRaisesRegex(reference.CandidateReferenceError,
                                        "not in the active monitoring field"):
                reference.build_projection(sources, ROOT, candidate_id=candidate_id)

            artifacts = reference.build_all_active_artifacts(sources, ROOT, site_root=site_root)
            self.assertTrue(all(path in artifacts for path in paths))
            archived = json.loads(artifacts[paths[0]])
            prior = json.loads(before[paths[0]])
            self.assertEqual(archived["candidate"]["status"], "ruled_out")
            self.assertEqual(archived["candidate"]["display_tier"], "hidden")
            self.assertEqual(archived["attention"], prior["attention"])
            self.assertEqual(archived["polling"]["first_round_history"],
                             prior["polling"]["first_round_history"])
            for language, path, label in (
                ("fr", paths[1], "DOSSIER ARCHIVÉ · CANDIDATURE ÉCARTÉE"),
                ("en", paths[2], "ARCHIVED DOSSIER · CANDIDACY RULED OUT"),
            ):
                document = artifacts[path].decode("utf-8")
                self.assertIn(f'<span class="candidate-status">{label}</span>', document)
                self.assertIn(f'https://france2027.app/{path.parent.as_posix()}/', document)
                self.assertNotIn(f'data-candidate-id="{candidate_id}"',
                                 artifacts[Path("candidates/index.html") if language == "fr"
                                           else Path("en/candidates/index.html")].decode("utf-8"))
            self.assertEqual(before, {path: (site_root / path).read_bytes() for path in paths})

    def test_retained_archive_statuses_render_without_active_labels(self):
        candidate_id = "francois-baroin"
        projection = json.loads(self.artifacts[Path("candidates") / candidate_id / "data.json"])
        hud = reference.derive_hud_metrics(self.sources)
        for status, french, english in (
            ("ruled_out", "CANDIDATURE ÉCARTÉE", "CANDIDACY RULED OUT"),
            ("withdrawn", "CANDIDATURE RETIRÉE", "CANDIDACY WITHDRAWN"),
            ("primary_eliminated", "ÉLIMINATION EN PRIMAIRE", "ELIMINATED IN PRIMARY"),
            ("historical_poll_only", "SONDAGES HISTORIQUES UNIQUEMENT", "HISTORICAL POLLS ONLY"),
        ):
            with self.subTest(status=status):
                projection["candidate"]["status"] = status
                with self.assertRaisesRegex(reference.CandidateReferenceError,
                                            "unsupported active candidacy status"):
                    reference._candidate_status_label_fr(status)
                for language, label in (("fr", f"DOSSIER ARCHIVÉ · {french}"),
                                        ("en", f"ARCHIVED DOSSIER · {english}")):
                    document = reference.render_html(projection, hud, lang=language).decode("utf-8")
                    self.assertIn(f'<span class="candidate-status">{label}</span>', document)

    def test_generator_contains_no_fixed_candidate_count(self):
        for filename in (
            "candidate_hub.py",
            "build_candidates_hub.py",
            "build_candidate_reference.py",
        ):
            source = (ROOT / filename).read_text(encoding="utf-8")
            self.assertNotRegex(source, r"\bactive_count\s*=\s*44\b")
            self.assertNotRegex(source, r"\bcount\s*=\s*44\b")
            self.assertNotIn('"44 candidates"', source)
            self.assertNotIn('"44 candidats"', source)

    def test_order_matches_candidate_monitor_contract(self):
        import json
        import candidate_hub as hub

        root = Path(__file__).resolve().parent

        payload = json.loads(
            (root / "candidate_signals.json").read_text(
                encoding="utf-8"
            )
        )

        ordered_ids = hub._workspace_order_candidate_ids(
            payload
        )

        by_id = {
            candidate["candidate_id"]: candidate
            for candidate in payload["candidates"]
        }

        # Candidate Monitor supplies relative order.
        # The public directory presents current non-potential profiles
        # first, followed seamlessly by current potential profiles.
        expected_main = [
            candidate_id
            for candidate_id in ordered_ids
            if by_id[candidate_id]["candidacy"]["status"]
            != "active_potential"
        ]

        expected_potential = [
            candidate_id
            for candidate_id in ordered_ids
            if by_id[candidate_id]["candidacy"]["status"]
            == "active_potential"
        ]

        expected = [
            *expected_main,
            *expected_potential,
        ]

        self.assertEqual(
            self._candidate_ids(self.fr),
            expected,
        )
        self.assertEqual(
            self._candidate_ids(self.en),
            expected,
        )

    def test_every_card_has_candidate_id_and_locale_peer_dossier_links(self):
        fr_links = self._card_links(self.fr)
        en_links = self._card_links(self.en)
        self.assertEqual(set(fr_links), set(en_links))
        for candidate_id in fr_links:
            fr_route = f"/candidates/{candidate_id}/"
            en_route = f"/en/candidates/{candidate_id}/"
            self.assertTrue(fr_links[candidate_id])
            self.assertTrue(en_links[candidate_id])
            self.assertTrue(all(link == fr_route for link in fr_links[candidate_id]))
            self.assertTrue(all(link == en_route for link in en_links[candidate_id]))

    def test_directory_asset_versions_follow_exact_bytes(self):
        versions = directory_asset_urls(ROOT)
        self.assertEqual(versions, directory_asset_urls(ROOT))
        for name in DIRECTORY_ASSETS:
            path = ROOT / "assets" / name
            self.assertEqual(versions[name], f"/assets/{name}?v={hashlib.sha256(path.read_bytes()).hexdigest()}")
            for document in (self.fr, self.en):
                self.assertIn(f'"{versions[name]}"', document)
                self.assertNotIn(f'"/assets/{name}"', document)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "assets").mkdir()
            for name in DIRECTORY_ASSETS:
                (root / "assets" / name).write_bytes((ROOT / "assets" / name).read_bytes())
            self.assertEqual(versions, directory_asset_urls(root))
            with (root / "assets" / "candidate-hub.js").open("ab") as output:
                output.write(b"\\n// changed bytes\\n")
            changed = directory_asset_urls(root)
            self.assertNotEqual(changed["candidate-hub.js"], versions["candidate-hub.js"])
            self.assertEqual(changed["candidate-hub.css"], versions["candidate-hub.css"])
            self.assertEqual(changed["candidate-family-hud.js"], versions["candidate-family-hud.js"])

    def test_directory_search_metadata_is_localized_and_reproducible(self):
        expected = (
            (self.fr, "candidates/index.html",
             "Candidats à la présidentielle 2027 | France 2027 Signal Lab",
             "Qui se présente à la présidentielle de 2027 en France ? "
             "Consultez les candidatures déclarées ou potentielles, les sondages disponibles et les sources."),
            (self.en, "en/candidates/index.html",
             "2027 French presidential candidates | France 2027 Signal Lab",
             "Who is running for president of France in 2027? "
             "Browse the list of declared and potential candidates. Check their status, sources and available polls."),
        )
        rebuilt = reference.build_all_active_artifacts(self.sources, ROOT)
        cards = json.loads((ROOT / "assets/social/cards.json").read_text(encoding="utf-8"))
        titles = set()
        for document, path, title, description in expected:
            card = cards["/" + path.removesuffix("index.html")]
            self.assertEqual(card["title"], title)
            self.assertIn(f'property="og:image" content="https://france2027.app/assets/social/{card["file"]}"', document)
            self.assertEqual(rebuilt[Path(path)], self.artifacts[Path(path)])
            self.assertEqual(re.findall(r"<title>(.*?)</title>", document), [title])
            titles.add(title)
            self.assertIn(f'<meta name="description" content="{description}">', document)
            for attr, prefix in (("property", "og"), ("name", "twitter")):
                for key, value in (("title", title), ("description", description)):
                    self.assertIn(f'<meta {attr}="{prefix}:{key}" content="{value}">', document)
        self.assertEqual(len(titles), 2)

    def test_search_head_is_indexable_canonical_and_reciprocal(self):
        contracts = (
            (
                self.fr,
                "https://france2027.app/candidates/",
                "fr_FR",
            ),
            (
                self.en,
                "https://france2027.app/en/candidates/",
                "en_GB",
            ),
        )
        for document, canonical, locale in contracts:
            self.assertIn(
                '<meta name="robots" content="index,follow,max-image-preview:large">',
                document,
            )
            self.assertIn(f'<link rel="canonical" href="{canonical}">', document)
            self.assertIn(
                '<link rel="alternate" hreflang="fr" href="https://france2027.app/candidates/">',
                document,
            )
            self.assertIn(
                '<link rel="alternate" hreflang="en" href="https://france2027.app/en/candidates/">',
                document,
            )
            self.assertIn(
                '<link rel="alternate" hreflang="x-default" href="https://france2027.app/candidates/">',
                document,
            )
            self.assertIn(reference.FR27_FAVICON_MARKUP, document)
            self.assertIn(f'<meta property="og:locale" content="{locale}">', document)
            self.assertIn('<meta name="twitter:card" content="summary_large_image">', document)

    def test_hubs_include_breadcrumb_json_ld(self):
        for document, home_name, hub_name, home_url, hub_url in (
            (
                self.fr,
                "ACCUEIL",
                "CANDIDATS",
                "https://france2027.app/home/",
                "https://france2027.app/candidates/",
            ),
            (
                self.en,
                "HOME",
                "CANDIDATES",
                "https://france2027.app/en/home/",
                "https://france2027.app/en/candidates/",
            ),
        ):
            match = re.search(
                r'<script type="application/ld\+json">(.*?)</script>',
                document,
                re.DOTALL,
            )
            self.assertIsNotNone(match)
            payload = json.loads(match.group(1))
            self.assertEqual(payload["@type"], "BreadcrumbList")
            crumbs = payload["itemListElement"]
            self.assertEqual(
                [(item["name"], item["item"]) for item in crumbs],
                [(home_name, home_url), (hub_name, hub_url)],
            )
            self.assertIn(f'<a href="{home_url.removeprefix("https://france2027.app")}">{home_name}</a>', document)

    def test_static_cards_and_links_do_not_depend_on_javascript(self):
        for document in (self.fr, self.en):
            self.assertEqual(
                document.count('data-candidate-card data-candidate-id='),
                len(self.active),
            )
            self.assertEqual(document.count('class="candidate-hub-open"'), len(self.active))
        self.assertNotIn("innerHTML", self.javascript)
        self.assertNotIn("createElement", self.javascript)
        self.assertIn('document.querySelectorAll("[data-candidate-card]")', self.javascript)
        self.assertIn("card.hidden = !show", self.javascript)

    def test_search_status_controls_and_visible_count_remain_present(self):
        for document in (self.fr, self.en):
            self.assertIn("data-candidate-search", document)
            self.assertIn("data-candidate-status", document)
            self.assertIn("data-candidate-visible-count", document)
            self.assertIn("data-candidate-filter-fallback", document)

    def test_directory_feedback_and_dossier_accessibility(self):
        from lxml import html

        for language, source in (("fr", self.fr), ("en", self.en)):
            document = html.fromstring(source)
            status, = document.xpath('//*[@data-candidate-visible-count]')
            self.assertEqual(status.get("role"), "status")
            self.assertEqual(status.get("aria-atomic"), "true")
            self.assertNotIn("visually-hidden", status.get("class").split())
            self.assertNotEqual(status.get("data-one"), status.get("data-many"))
            self.assertTrue(status.get("data-empty"))
            self.assertTrue(document.xpath('//button[@data-candidate-reset and @hidden]'))
            self.assertEqual(document.xpath('//button[@data-candidate-potential-toggle]/@aria-controls'),
                             ["candidate-hub-directory-grid"])
            self.assertTrue(document.xpath('//input[@data-candidate-search and @disabled]'))
            self.assertTrue(document.xpath('//select[@data-candidate-status and @disabled]'))
            legend, = document.xpath('//*[@data-candidate-legend]/ul')
            self.assertEqual(len(legend.xpath('./li')), 3)
            self.assertEqual(legend.xpath('./li/span[@aria-hidden="true"]/text()'), ["✓", "–", "×"])

            for card in document.xpath('//*[@data-candidate-card]'):
                name = card.get("data-candidate-name")
                self.assertEqual(card.xpath("string(.//h2)"), name)
                link, = card.xpath('.//a')
                expected = f"Ouvrir le dossier de {name}" if language == "fr" else f"Open {name}’s dossier"
                self.assertEqual(link.get("aria-label"), expected)
                self.assertEqual(link.get("tabindex"), "0")
                for signal in card.xpath('.//li[@data-evidence-state]'):
                    self.assertTrue(signal.xpath('./span[@class="visually-hidden"]/text()'))
            for link in document.xpath('//*[@data-candidate-archive-record]/a'):
                self.assertIn(link.text_content(), link.get("aria-label"))

            project, = document.xpath('//*[@id="fr27-hud-share"]/@aria-label')
            self.assertEqual(project, "France 2027 Signal Lab " +
                             ("sur" if language == "fr" else "on") + " X · @fr27signal")

    def test_polling_lab_aligned_masthead_countdown_metrics_and_hud(self):
        for document in (self.fr, self.en):
            self.assertIn('class="candidate-masthead-tools"', document)
            self.assertIn('class="candidate-countdown" data-countdown', document)
            self.assertIn('class="candidate-hub-metrics"', document)
            self.assertEqual(document.count('class="candidate-hub-metric"'), 5)
            self.assertIn('id="candidate-app-hud" class="fr27-app-hud"', document)
            self.assertIn('id="fr27-hud-paris-time"', document)
            self.assertIn('id="fr27-hud-countdown-days"', document)
            self.assertIn('id="fr27-hud-domains-value"', document)
            self.assertIn('id="fr27-hud-polls-value"', document)
            self.assertIn('class="fr27-dashboard-cta"', document)
            self.assertIn('<link rel="stylesheet" href="/assets/candidate-page.css">', document)
            self.assertIn(f'<script src="{directory_asset_urls(ROOT)["candidate-family-hud.js"]}" defer></script>', document)

    def test_directory_mobile_toolbar_caption_and_search_label(self):
        self.assertIn('placeholder="Nom ou prénom"', self.fr)
        self.assertIn('<span>Rechercher une candidature</span><input type="search"', self.fr)
        for document, caption in ((self.fr, "Tableau de bord et outils"), (self.en, "Dashboard and tools")):
            self.assertIn(f'data-mobile-toolbar-caption="{caption}" aria-expanded="true"', document)
        for path, content in self.artifacts.items():
            if path.name == "index.html" and path.parent.name != "candidates":
                self.assertNotIn(b"data-mobile-toolbar-caption", content)

    def test_summary_metrics_are_derived_from_canonical_statuses(self):
        expected = {
            status: sum(candidate["status"] == status for candidate in self.active)
            for status in (
                "declared",
                "party_selected",
                "primary_contender",
                "active_potential",
            )
        }
        for document in (self.fr, self.en):
            for count in expected.values():
                self.assertIn(f"<strong>{count}</strong>", document)

    def test_dashboard_link_is_visible_and_crawlable(self):
        self.assertIn(
            'class="fr27-dashboard-cta" href="https://france2027.app/"',
            self.fr,
        )
        self.assertIn(
            'class="fr27-dashboard-cta" href="https://france2027.app/en/"',
            self.en,
        )

    def test_canonical_hud_exists_on_every_bilingual_candidate_route(self):
        hierarchy = (
            'id="candidate-app-hud" class="fr27-app-hud"',
            'class="fr27-app-hud-toggle"',
            'class="fr27-app-hud-surface"',
            'class="fr27-app-hud-content fr27-linear-console"',
            'class="fr27-linear-zone fr27-zone-live"',
            'class="fr27-linear-zone fr27-zone-countdown"',
            'class="fr27-linear-zone fr27-zone-infra"',
            'class="fr27-linear-zone fr27-zone-dashboard"',
            'class="fr27-linear-zone fr27-zone-utility"',
            'class="fr27-dashboard-cta"',
            'class="fr27-linear-actions"',
            'class="fr27-hud-contact-popover"',
            'class="fr27-hud-info-popover"',
        )
        expected_paths = []
        for candidate in self.active:
            candidate_id = candidate["candidate_id"]
            expected_paths.extend((
                Path("candidates") / candidate_id / "index.html",
                Path("en") / "candidates" / candidate_id / "index.html",
            ))

        self.assertEqual(len(expected_paths), len(self.active) * 2)
        for path in expected_paths:
            document = self.artifacts[path].decode("utf-8")
            for token in hierarchy:
                self.assertIn(token, document, str(path))
            self.assertIn('id="fr27-hud-polls-value">—</strong>', document)
            self.assertIn('id="fr27-hud-email-toggle"', document)
            self.assertIn('id="fr27-hud-info-toggle"', document)
            self.assertIn('href="https://x.com/fr27signal"', document)
            self.assertIn(
                'href="https://github.com/openeventbits/france-2027-signal-lab"',
                document,
            )
            self.assertIn(
                '<script src="/assets/candidate-family-hud.js" defer></script>',
                document,
            )

    def test_hud_poll_metric_has_no_generated_or_template_literal_dependency(self):
        documents = [self.fr, self.en] + [
            content.decode("utf-8")
            for path, content in self.artifacts.items()
            if path.name == "index.html"
        ]
        for document in documents:
            self.assertIn('id="fr27-hud-polls-value">—</strong>', document)
            self.assertNotRegex(
                document,
                r'id="fr27-hud-polls-value">(?:65|66)</strong>',
            )

        template_source = "\n".join(
            (ROOT / filename).read_text(encoding="utf-8")
            for filename in ("candidate_hub.py", "build_candidate_reference.py")
        )
        self.assertNotIn('hud_metrics["poll_packages"]', template_source)
        self.assertNotRegex(
            template_source,
            r'id="fr27-hud-polls-value">(?:65|66)</strong>',
        )
        self.assertIn('fetch("/poll_pages_manifest.json"', self.hud_javascript)
        self.assertIn("metrics.wave_count", self.hud_javascript)
        self.assertNotIn("poll_packages", self.hud_javascript)
        self.assertNotIn("polls.json", self.hud_javascript)

    def test_runtime_poll_metric_follows_only_manifest_payload(self):
        harness = r'''
const hudPollsValue = { textContent: "—" };
global.window = globalThis;
window.setInterval = () => 0;
window.setTimeout = setTimeout;
global.document = {
  documentElement: { lang: "en" },
  readyState: "complete",
  querySelector: () => null,
  getElementById: id => id === "fr27-hud-polls-value" ? hudPollsValue : null
};
global.fetch = async url => ({
  ok: url === "/poll_pages_manifest.json",
  json: async () => JSON.parse(process.argv[1])
});
require(process.argv[2]);
setTimeout(() => process.stdout.write(hudPollsValue.textContent), 20);
'''
        observed = []
        for wave_count in (17, 18):
            test_payload = json.dumps({"wave_count": wave_count})
            result = subprocess.run(
                [
                    "node",
                    "-e",
                    harness,
                    test_payload,
                    str(ROOT / "assets" / "candidate-family-hud.js"),
                ],
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            observed.append(result.stdout)
        self.assertEqual(observed, ["17", "18"])

    def test_status_filters_include_archive_lifecycle_category(self):
        import re

        for html in (self.fr, self.en):
            card_statuses = set(
                re.findall(
                    r'data-candidate-status="([^"]+)"',
                    html,
                )
            )

            options = set(
                re.findall(
                    r'<option value="([^"]*)"',
                    html,
                )
            )

            self.assertEqual(
                options,
                {
                    "",
                    *card_statuses,
                    "archived",
                },
            )

    def test_portraits_come_from_dashboard_registry_with_initials_fallback(self):
        portraits = load_candidate_portraits(ROOT / "index.html")
        self.assertEqual(
            portraits["Marine Le Pen"],
            "/assets/candidates/lepen.png",
        )
        self.assertIn('src="/assets/candidates/lepen.png"', self.fr)

        expected_fallbacks = [
            candidate
            for candidate in self.page_index["candidates"]
            if candidate["candidate_name"] not in portraits
        ]
        self.assertEqual(
            self.fr.count('candidate-hub-portrait is-fallback'),
            len(expected_fallbacks),
        )
        for candidate in expected_fallbacks:
            self.assertIn(
                f'data-candidate-id="{candidate["candidate_id"]}"',
                self.fr,
            )

    def test_unavailable_attention_is_distinct_from_not_observed(self):
        for document, label in (
            (self.fr, "indisponible"),
            (self.en, "unavailable"),
        ):
            card = re.search(
                r'<article class="candidate-hub-card"[^>]*data-candidate-id="benoit-mathieu".*?</article>',
                document,
                re.DOTALL,
            ).group(0)
            self.assertIn(
                'data-signal="attention" data-available="false" '
                'data-evidence-state="unavailable"',
                card,
            )
            self.assertIn('class="candidate-hub-mark is-unavailable" aria-hidden="true">×', card)
            self.assertIn(f'<span class="visually-hidden"> · {label}</span>', card)

    def test_no_duplicate_element_ids(self):
        for document in (self.fr, self.en):
            ids = re.findall(r'\sid="([^"]+)"', document)
            self.assertEqual(len(ids), len(set(ids)))

    def test_no_links_to_unimplemented_evidence_hubs(self):
        forbidden = (
            "/polls/",
            "/runoffs/",
            "/issues/",
            "/events/",
            "/sources/",
        )
        for document in (self.fr, self.en):
            hrefs = re.findall(r'href="([^"]+)"', document)
            for href in hrefs:
                self.assertFalse(any(href == route for route in forbidden), href)

    def test_all_active_routes_are_generated_and_hub_links_resolve(self):
        fr_links = self._card_links(self.fr)
        en_links = self._card_links(self.en)
        for candidate in self.page_index["candidates"]:
            candidate_id = candidate["candidate_id"]
            self.assertIn(
                Path("candidates") / candidate_id / "data.json",
                self.artifacts,
            )
            fr_path = Path("candidates") / candidate_id / "index.html"
            en_path = Path("en") / "candidates" / candidate_id / "index.html"
            self.assertIn(fr_path, self.artifacts)
            self.assertIn(en_path, self.artifacts)
            self.assertIn(candidate["routes"]["fr"], fr_links[candidate_id])
            self.assertIn(candidate["routes"]["en"], en_links[candidate_id])

    def test_generated_routes_have_matching_canonical_and_hreflang(self):
        for candidate in self.page_index["candidates"]:
            candidate_id = candidate["candidate_id"]
            fr = self.artifacts[
                Path("candidates") / candidate_id / "index.html"
            ].decode("utf-8")
            en = self.artifacts[
                Path("en") / "candidates" / candidate_id / "index.html"
            ].decode("utf-8")
            fr_url = candidate["canonical"]["fr"]
            en_url = candidate["canonical"]["en"]
            self.assertIn(f'<link rel="canonical" href="{fr_url}">', fr)
            self.assertIn(f'<link rel="canonical" href="{en_url}">', en)
            for document in (fr, en):
                self.assertIn(
                    f'<link rel="alternate" hreflang="fr" href="{fr_url}">',
                    document,
                )
                self.assertIn(
                    f'<link rel="alternate" hreflang="en" href="{en_url}">',
                    document,
                )

    def test_mobile_masthead_has_explicit_stable_control_breakpoint(self):
        mobile_start = self.shell_css.index(
            "@media (max-width: 679px)"
        )
        small_start = self.shell_css.index(
            "@media (max-width: 359px)"
        )

        mobile = self.shell_css[
            mobile_start:small_start
        ]

        small = self.shell_css[
            small_start:
        ]

        self.assertIn(
            "flex-wrap: nowrap",
            mobile,
        )
        self.assertIn(
            "width: 92px",
            mobile,
        )
        self.assertIn(
            "flex: 0 0 92px",
            mobile,
        )
        self.assertIn(
            "flex: 1 1 0",
            mobile,
        )
        self.assertIn(
            "width: auto",
            mobile,
        )

        self.assertIn(
            "flex-wrap: wrap",
            small,
        )
        self.assertIn(
            "flex: 1 0 100%",
            small,
        )

    def test_css_uses_established_three_responsive_regimes(self):
        self.assertIn("@media (min-width: 760px) and (max-width: 1349px)", self.css)
        self.assertIn("@media (max-width: 759px)", self.css)
        self.assertIn("repeat(4, minmax(0, 1fr))", self.css)


    def test_archive_lifecycle_contract(self):
        import candidate_hub as hub

        self.assertEqual(
            set(hub.ARCHIVED_CANDIDACY_STATUSES),
            {
                "ruled_out",
                "withdrawn",
                "primary_eliminated",
                "historical_poll_only",
            },
        )

        self.assertTrue(
            hub.is_archived_candidacy_status("withdrawn")
        )
        self.assertTrue(
            hub.is_archived_candidacy_status("primary_eliminated")
        )
        self.assertFalse(
            hub.is_archived_candidacy_status("active_potential")
        )

    def test_directory_uses_one_continuous_grid(self):
        for html in (self.fr, self.en):
            self.assertEqual(
                html.count("data-candidate-directory-grid"),
                1,
            )
            self.assertNotIn(
                "data-candidate-main-grid",
                html,
            )
            self.assertNotIn(
                "data-candidate-potential-grid",
                html,
            )

        self.assertIn("AFFICHER PLUS", self.fr)
        self.assertIn("SHOW MORE", self.en)


if __name__ == "__main__":
    unittest.main()
