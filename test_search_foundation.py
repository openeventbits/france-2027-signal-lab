"""Search-engine foundation and semantic-snapshot contracts for FR27."""

import copy
from contextlib import contextmanager
import html
import json
import os
from pathlib import Path
import re
import shutil
import unittest
from unittest import mock
import uuid
import xml.etree.ElementTree as ET

from build_search_entrypoints import (
    MAX_RECENT_CHANGES,
    RACE_END,
    RACE_START,
    WHAT_CHANGED_END,
    WHAT_CHANGED_START,
    SearchEntrypointError,
    build_documents,
    build_english_entrypoint,
    construct_semantic_model,
    generate_entrypoints,
    render_navigation,
    render_semantic_regions,
)
from dashboard_navigation import navigation_model, poll_href
import build_route_registry as route_builder


ROOT = Path(__file__).resolve().parent
INDEX = ROOT / "index.html"
ENGLISH_INDEX = ROOT / "en" / "index.html"
ROBOTS = ROOT / "robots.txt"
SITEMAP = ROOT / "sitemap.xml"
CANDIDATE_SIGNALS = ROOT / "candidate_signals.json"
RECENT_CHANGES = ROOT / "recent_changes.json"

ROOT_URL = "https://france2027.app/"
ENGLISH_URL = "https://france2027.app/en/"

FRENCH_TITLE = "France 2027 Signal Lab — Signaux électoraux sourcés"
ENGLISH_TITLE = "France 2027 Signal Lab — Source-Linked Election Signals"

FRENCH_DESCRIPTION = (
    "Sondages sourcés, actualité électorale et vérifications pour la "
    "présidentielle française de 2027. "
    "Aucune moyenne, aucune prévision, aucun conseil de vote."
)
ENGLISH_DESCRIPTION = (
    "Source-linked polling, election news, candidate coverage and fact checks "
    "for France's 2027 presidential race. "
    "No averages, no forecast, no voting advice."
)


@contextmanager
def temporary_workspace():
    path = ROOT / f".test-search-foundation-{uuid.uuid4().hex}"
    path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path)


class SearchFoundationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root_html = INDEX.read_text(encoding="utf-8")
        cls.english_html = ENGLISH_INDEX.read_text(encoding="utf-8")
        cls.candidate_signals = json.loads(
            CANDIDATE_SIGNALS.read_text(encoding="utf-8")
        )
        cls.recent_changes = json.loads(
            RECENT_CHANGES.read_text(encoding="utf-8")
        )

    @staticmethod
    def owned_region(text, start_marker, end_marker):
        start = text.index(start_marker) + len(start_marker)
        end = text.index(end_marker, start)
        return text[start:end]

    def test_root_is_static_french_canonical(self):
        self.assertIn(
            '<html lang="fr" data-site-root="./"',
            self.root_html,
        )
        self.assertNotIn('<base href="/">', self.root_html)
        self.assertIn(
            f'<link rel="canonical" href="{ROOT_URL}">',
            self.root_html,
        )
        self.assertIn(
            f'<meta property="og:url" content="{ROOT_URL}">',
            self.root_html,
        )
        self.assertIn(
            f"<title>{FRENCH_TITLE}</title>",
            self.root_html,
        )
        self.assertIn(
            f'<meta name="description" content="{FRENCH_DESCRIPTION}">',
            self.root_html,
        )

    def test_english_entrypoint_is_static_english_canonical(self):
        self.assertIn(
            '<html lang="en" data-site-root="/"',
            self.english_html,
        )
        self.assertEqual(
            self.english_html.count('<base href="/">'),
            1,
        )
        self.assertIn(
            f'<link rel="canonical" href="{ENGLISH_URL}">',
            self.english_html,
        )
        self.assertIn(
            f'<meta property="og:url" content="{ENGLISH_URL}">',
            self.english_html,
        )
        self.assertIn(
            f"<title>{ENGLISH_TITLE}</title>",
            self.english_html,
        )
        self.assertIn(
            f'<meta name="description" content="{ENGLISH_DESCRIPTION}">',
            self.english_html,
        )
        self.assertIn(
            f'<meta property="og:title" content="{ENGLISH_TITLE}">',
            self.english_html,
        )
        self.assertIn(
            f'<meta property="og:description" content="{ENGLISH_DESCRIPTION}">',
            self.english_html,
        )
        self.assertIn(
            f'<meta name="twitter:title" content="{ENGLISH_TITLE}">',
            self.english_html,
        )
        self.assertIn(
            f'<meta name="twitter:description" content="{ENGLISH_DESCRIPTION}">',
            self.english_html,
        )

    def test_hreflang_cluster_is_reciprocal_and_identical(self):
        expected = (
            f'<link rel="alternate" hreflang="fr" href="{ROOT_URL}">',
            f'<link rel="alternate" hreflang="en" href="{ENGLISH_URL}">',
            f'<link rel="alternate" hreflang="x-default" href="{ROOT_URL}">',
        )
        for html in (self.root_html, self.english_html):
            for tag in expected:
                self.assertEqual(html.count(tag), 1)

    def test_static_language_links_use_canonical_routes(self):
        for html in (self.root_html, self.english_html):
            self.assertIn(
                '<a href="/" data-fr27-language="fr"',
                html,
            )
            self.assertIn(
                '<a href="/en/" data-fr27-language="en"',
                html,
            )
            self.assertNotIn('href="?lang=en"', html)

    def test_committed_english_entrypoint_is_deterministic(self):
        source = INDEX.read_text(encoding="utf-8")
        generated = build_english_entrypoint(source)
        self.assertEqual(generated, self.english_html)
        self.assertEqual(
            build_english_entrypoint(source),
            generated,
        )

    def test_committed_pair_is_deterministic_and_idempotent(self):
        french, english_document = build_documents(
            self.root_html,
            self.candidate_signals,
            self.recent_changes,
        )
        self.assertEqual(french, self.root_html)
        self.assertEqual(english_document, self.english_html)
        repeated = build_documents(
            french,
            self.candidate_signals,
            self.recent_changes,
        )
        self.assertEqual(repeated, (french, english_document))
        for document in repeated:
            self.assertEqual(document.count(WHAT_CHANGED_START), 1)
            self.assertEqual(document.count(WHAT_CHANGED_END), 1)
            self.assertEqual(document.count(RACE_START), 1)
            self.assertEqual(document.count(RACE_END), 1)

    @staticmethod
    def navigation_payload(document):
        return re.search(
            r'id="published-dashboard-navigation">(.*?)</script>', document
        ).group(1)

    def assert_navigation_invariant_under_manifest_reordering(self, family):
        filename = f"{family}_pages_manifest.json"
        route_family = "issues" if family == "issue" else family
        manifest = json.loads((ROOT / filename).read_text(encoding="utf-8"))
        manifest["pages"].reverse()
        original_routes = navigation_model()
        original_payloads = {
            language: self.navigation_payload(render_navigation(source, language))
            for language, source in (("fr", self.root_html), ("en", self.english_html))
        }
        real_read = Path.read_text

        def read(path, *args, **kwargs):
            if path == ROOT / filename:
                return json.dumps(manifest, ensure_ascii=False)
            return real_read(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", read):
            reordered_routes = navigation_model()
            # Prove this permutation changes insertion order but not destinations.
            self.assertNotEqual(
                list(original_routes[route_family]), list(reordered_routes[route_family])
            )
            self.assertEqual(original_routes, reordered_routes)
            for language, source in (("fr", self.root_html), ("en", self.english_html)):
                with self.subTest(language=language):
                    payload = self.navigation_payload(render_navigation(source, language))
                    self.assertEqual(
                        payload.encode("utf-8"),
                        original_payloads[language].encode("utf-8"),
                    )

    def test_navigation_payload_is_invariant_under_issue_page_reordering(self):
        self.assert_navigation_invariant_under_manifest_reordering("issue")

    def test_route_rebuild_requires_and_refreshes_both_search_entrypoints(self):
        # A newly published candidate route must reach both search entrypoints.
        # Use the published census while the candidate roster may be ahead of dossiers.
        published = json.loads((ROOT / "route_registry.json").read_text("utf8"))
        stored = copy.deepcopy(published)
        stored["routes"] = [route for route in stored["routes"]
                            if route.get("entity_id") != "marine-le-pen"]
        stored["route_count"] = len(stored["routes"])
        stored["family_counts"]["candidates"] -= 2
        real_read = Path.read_text

        def read(path, *args, **kwargs):
            if path == ROOT / "route_registry.json":
                return json.dumps(stored, ensure_ascii=False)
            return real_read(path, *args, **kwargs)

        with temporary_workspace() as temporary, mock.patch.object(Path, "read_text", read):
            source = temporary / "index.html"
            english = temporary / "en" / "index.html"
            english.parent.mkdir()
            source.write_bytes(INDEX.read_bytes())
            english.write_bytes(ENGLISH_INDEX.read_bytes())
            paths = {
                "source_path": source,
                "english_output_path": english,
                "candidate_signals_path": CANDIDATE_SIGNALS,
                "recent_changes_path": RECENT_CHANGES,
            }
            generate_entrypoints(**paths)
            self.assertEqual(generate_entrypoints(**paths, check=True), (False, False))
            stale_hashes = {"fr": route_builder._content_hash(source),
                            "en": route_builder._content_hash(english)}
            stored = published
            for route in stored["routes"]:
                if route["kind"] == "home":
                    route["content_sha256"] = stale_hashes[route["language"]]
            with self.assertRaises(SearchEntrypointError) as error:
                generate_entrypoints(**paths, check=True)
            self.assertIn(str(source), str(error.exception))
            self.assertIn(str(english), str(error.exception))
            self.assertEqual(generate_entrypoints(**paths), (True, True))
            self.assertEqual(generate_entrypoints(**paths, check=True), (False, False))
            before = (source.read_bytes(), english.read_bytes())
            real_read_bytes = Path.read_bytes

            def read_bytes(path):
                document = {INDEX: source, ENGLISH_INDEX: english}.get(path, path)
                return real_read_bytes(document)

            # Finalize core hashes from the rendered pair and prove that search
            # stays current without changing the published candidate census.
            with mock.patch.object(Path, "read_bytes", read_bytes):
                stored = route_builder.build_registry(effective_date="2026-10-10", core_only=True)
            self.assertEqual(
                [route for route in stored["routes"] if route["family"] != "core"],
                [route for route in published["routes"] if route["family"] != "core"],
            )
            for route in stored["routes"]:
                if route["kind"] == "home":
                    self.assertNotEqual(route["content_sha256"], stale_hashes[route["language"]])
            self.assertEqual(generate_entrypoints(**paths, check=True), (False, False))
            self.assertEqual(before, (source.read_bytes(), english.read_bytes()))
            for document in (source, english):
                payload = json.loads(self.navigation_payload(document.read_text(encoding="utf-8")))
                self.assertEqual(payload, navigation_model())
                self.assertEqual(payload["candidates"]["marine-le-pen"], {
                    "fr": "/candidates/marine-le-pen/",
                    "en": "/en/candidates/marine-le-pen/",
                })

    def test_navigation_payload_is_invariant_under_agenda_page_reordering(self):
        self.assert_navigation_invariant_under_manifest_reordering("agenda")

    def test_navigation_serialization_preserves_routes_and_event_list_order(self):
        routes = navigation_model()
        original = copy.deepcopy(routes)
        for language, source in (("fr", self.root_html), ("en", self.english_html)):
            with self.subTest(language=language):
                with mock.patch("build_search_entrypoints.navigation_model", return_value=routes):
                    payload = self.navigation_payload(render_navigation(source, language))
                decoded = json.loads(payload)
                self.assertEqual(decoded, original)
                for family in ("hubs", "candidates", "issues", "agenda", "waves"):
                    for identity, paths in original[family].items():
                        self.assertEqual(decoded[family][identity][language], paths[language])
                for event_id, association in original["events"].items():
                    wave_id, scenario_number = association
                    self.assertEqual(decoded["events"][event_id], [wave_id, scenario_number])
                    self.assertEqual(
                        poll_href(decoded, event_id, language),
                        f"{original['waves'][wave_id][language]}#scenario-{scenario_number}",
                    )
                self.assertEqual(
                    poll_href(decoded, "unpublished-event", language),
                    original["hubs"]["polls"][language],
                )
        self.assertEqual(routes, original)

    def test_model_uses_only_approved_authoritative_artifacts(self):
        script = (ROOT / "build_search_entrypoints.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('ROOT / "candidate_signals.json"', script)
        self.assertIn('ROOT / "recent_changes.json"', script)
        self.assertIn('ROOT / "news_wire.json"', script)
        self.assertIn('validateNewsWirePayload(input.news)', script)
        self.assertIn('const model = buildMediaViewModel();', script)
        for forbidden in (
            'ROOT / "polls.json"',
            'ROOT / "claims_under_scrutiny.json"',
        ):
            self.assertNotIn(forbidden, script)

        model = construct_semantic_model(
            self.candidate_signals,
            self.recent_changes,
        )
        board = self.candidate_signals["featured_poll_board"]
        self.assertEqual(model["race"]["selected_event_id"], board["selected_event_id"])
        self.assertEqual(model["race"]["scenario_key"], board["scenario_key"])
        self.assertEqual(model["race"]["source_urls"], board["source_urls"])
        self.assertEqual(model["race"]["candidates"], board["candidates"])
        self.assertEqual(
            model["changes"]["items"],
            self.recent_changes["items"][:MAX_RECENT_CHANGES],
        )

    def test_candidate_and_ledger_order_are_preserved_without_extra_selection(self):
        changes_region = self.owned_region(
            self.root_html,
            WHAT_CHANGED_START,
            WHAT_CHANGED_END,
        )
        race_region = self.owned_region(
            self.root_html,
            RACE_START,
            RACE_END,
        )
        rendered_change_ids = re.findall(
            r'data-fr27-change-id="([^"]+)"', changes_region
        )
        rendered_candidate_ids = re.findall(
            r'data-fr27-candidate-id="([^"]+)"', race_region
        )
        self.assertEqual(
            rendered_change_ids,
            [
                item["id"]
                for item in self.recent_changes["items"][:MAX_RECENT_CHANGES]
            ],
        )
        self.assertLessEqual(len(rendered_change_ids), 3)
        self.assertEqual(
            rendered_candidate_ids,
            [
                candidate["candidate_id"]
                for candidate in self.candidate_signals[
                    "featured_poll_board"
                ]["candidates"]
            ],
        )

    def test_french_and_english_labels_are_localized_but_evidence_is_unchanged(self):
        french_changes = self.owned_region(
            self.root_html, WHAT_CHANGED_START, WHAT_CHANGED_END
        )
        english_changes = self.owned_region(
            self.english_html, WHAT_CHANGED_START, WHAT_CHANGED_END
        )
        french_race = self.owned_region(
            self.root_html, RACE_START, RACE_END
        )
        english_race = self.owned_region(
            self.english_html, RACE_START, RACE_END
        )
        self.assertIn("CE QUI A CHANGÉ", french_changes)
        self.assertIn("14 DERNIERS JOURS", french_changes)
        self.assertIn("RAPPORT DE FORCE", french_race)
        self.assertIn("Aucune moyenne", self.root_html)
        self.assertNotIn('class="race-interpretation"', french_race)
        self.assertIn("WHAT CHANGED", english_changes)
        self.assertIn("LAST 14 DAYS", english_changes)
        self.assertIn("RACE AT A GLANCE", english_race)
        self.assertIn("No averages", self.english_html)
        self.assertNotIn('class="race-interpretation"', english_race)

        board = self.candidate_signals["featured_poll_board"]
        for document_region in (french_race, english_race):
            self.assertIn(html.escape(board["pollster"]), document_region)
            for candidate in board["candidates"]:
                self.assertIn(
                    html.escape(candidate["candidate_name"]), document_region
                )
                score = format(candidate["reported_score"], "g")
                self.assertIn(
                    f'<data class="score" value="{score}">{score}%</data>',
                    document_region,
                )
            from dashboard_navigation import navigation_model, poll_href
            language = "fr" if document_region == french_race else "en"
            href = poll_href(navigation_model(), board["selected_event_id"], language)
            self.assertIn(html.escape(href, quote=True), document_region)
            poll_page = (ROOT / href.split("#")[0].lstrip("/") / "index.html").read_text(encoding="utf-8")
            for url in board["source_urls"]:
                self.assertIn(html.escape(url, quote=True), poll_page)

        for item in self.recent_changes["items"][:MAX_RECENT_CHANGES]:
            for document_region in (french_changes, english_changes):
                self.assertIn(html.escape(item["headline"]), document_region)
                self.assertIn(
                    html.escape(item["primary_source"]["name"]),
                    document_region,
                )
                self.assertIn(
                    html.escape(item["primary_source"]["url"], quote=True),
                    document_region,
                )

    def test_semantic_snapshot_is_visible_body_content_before_runtime(self):
        body = self.root_html[self.root_html.index("<body>") :]
        runtime = body.index("function renderWhatChanged()")
        for marker in (WHAT_CHANGED_START, RACE_START):
            self.assertLess(body.index(marker), runtime)
        changes = self.owned_region(
            body, WHAT_CHANGED_START, WHAT_CHANGED_END
        )
        race = self.owned_region(body, RACE_START, RACE_END)
        for region in (changes, race):
            self.assertNotIn("visually-hidden", region)
            self.assertNotIn("display:none", region.replace(" ", ""))
            self.assertNotIn("<noscript", region)
            self.assertIn("<ol", region)
            self.assertIn("<a", region)
        self.assertIn("<time", changes)
        self.assertIn("<time", race)
        self.assertIn("<data", race)

    def test_valid_empty_recent_changes_renders_localized_visible_state(self):
        empty = copy.deepcopy(self.recent_changes)
        empty["items"] = []
        empty["counts"] = {
            key: 0 for key in self.recent_changes["counts"]
        }
        empty["newest_trusted_change_at"] = None
        empty["oldest_trusted_change_at"] = None
        model = construct_semantic_model(self.candidate_signals, empty)
        french = render_semantic_regions(self.root_html, model, "fr")
        english_document = render_semantic_regions(
            self.root_html, model, "en"
        )
        french_region = self.owned_region(
            french, WHAT_CHANGED_START, WHAT_CHANGED_END
        )
        english_region = self.owned_region(
            english_document, WHAT_CHANGED_START, WHAT_CHANGED_END
        )
        self.assertIn(
            "Aucun changement qualifié dans les 14 derniers jours.",
            french_region,
        )
        self.assertIn(
            "No qualifying change in the last 14 days.", english_region
        )
        self.assertNotIn("data-fr27-change-id", french_region)

    def test_invalid_input_failure_leaves_both_documents_unchanged(self):
        with temporary_workspace() as temporary:
            source = temporary / "index.html"
            english_output = temporary / "en" / "index.html"
            candidate_signals = temporary / "candidate_signals.json"
            recent_changes = temporary / "recent_changes.json"
            english_output.parent.mkdir()
            source.write_bytes(INDEX.read_bytes())
            english_output.write_bytes(ENGLISH_INDEX.read_bytes())
            candidate_signals.write_bytes(CANDIDATE_SIGNALS.read_bytes())
            recent_changes.write_text("{}\n", encoding="utf-8")
            before = (source.read_bytes(), english_output.read_bytes())

            with self.assertRaises(SearchEntrypointError):
                generate_entrypoints(
                    source_path=source,
                    english_output_path=english_output,
                    candidate_signals_path=candidate_signals,
                    recent_changes_path=recent_changes,
                )

            self.assertEqual(
                (source.read_bytes(), english_output.read_bytes()), before
            )

    def test_pair_write_rolls_back_if_second_replace_fails(self):
        with temporary_workspace() as temporary:
            source = temporary / "index.html"
            english_output = temporary / "en" / "index.html"
            english_output.parent.mkdir()
            source.write_text(
                self.root_html.replace("CE QUI A CHANGÉ", "ÉTAT PÉRIMÉ", 1),
                encoding="utf-8",
            )
            english_output.write_text("stale English", encoding="utf-8")
            before = (source.read_bytes(), english_output.read_bytes())
            real_replace = os.replace
            calls = 0

            def fail_second_replace(from_path, to_path):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("simulated English replacement failure")
                return real_replace(from_path, to_path)

            with mock.patch(
                "build_search_entrypoints.os.replace",
                side_effect=fail_second_replace,
            ):
                with self.assertRaises(OSError):
                    generate_entrypoints(
                        source_path=source,
                        english_output_path=english_output,
                        candidate_signals_path=CANDIDATE_SIGNALS,
                        recent_changes_path=RECENT_CHANGES,
                    )

            self.assertEqual(
                (source.read_bytes(), english_output.read_bytes()), before
            )

    def test_check_mode_detects_stale_root_or_english_output(self):
        with temporary_workspace() as temporary:
            source = temporary / "index.html"
            english_output = temporary / "en" / "index.html"
            english_output.parent.mkdir()
            source.write_bytes(INDEX.read_bytes())
            english_output.write_bytes(ENGLISH_INDEX.read_bytes())
            paths = {
                "source_path": source,
                "english_output_path": english_output,
                "candidate_signals_path": CANDIDATE_SIGNALS,
                "recent_changes_path": RECENT_CHANGES,
                "check": True,
            }
            self.assertEqual(generate_entrypoints(**paths), (False, False))

            source.write_text(
                self.root_html.replace("CE QUI A CHANGÉ", "PÉRIMÉ", 1),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(SearchEntrypointError, "index.html"):
                generate_entrypoints(**paths)

            source.write_bytes(INDEX.read_bytes())
            english_output.write_text("stale English", encoding="utf-8")
            with self.assertRaisesRegex(
                SearchEntrypointError, r"en[/\\]index.html"
            ):
                generate_entrypoints(**paths)

    def test_check_mode_accepts_crlf_checkout_without_rewrite(self):
        with temporary_workspace() as temporary:
            source = temporary / "index.html"
            english_output = temporary / "en" / "index.html"
            english_output.parent.mkdir()

            french_lf = (
                INDEX.read_bytes()
                .replace(b"\r\n", b"\n")
                .replace(b"\r", b"\n")
            )
            english_lf = (
                ENGLISH_INDEX.read_bytes()
                .replace(b"\r\n", b"\n")
                .replace(b"\r", b"\n")
            )

            source.write_bytes(
                french_lf.replace(b"\n", b"\r\n")
            )
            english_output.write_bytes(
                english_lf.replace(b"\n", b"\r\n")
            )

            before = (
                source.read_bytes(),
                english_output.read_bytes(),
            )

            self.assertEqual(
                generate_entrypoints(
                    source_path=source,
                    english_output_path=english_output,
                    candidate_signals_path=CANDIDATE_SIGNALS,
                    recent_changes_path=RECENT_CHANGES,
                    check=True,
                ),
                (False, False),
            )

            self.assertEqual(
                (
                    source.read_bytes(),
                    english_output.read_bytes(),
                ),
                before,
            )

    def test_runtime_preserves_published_or_live_content_while_loading_or_unavailable(self):
        runtime = self.root_html
        unavailable_guard = (
            'if (ledger.loading || ledger.unavailable) return;'
        )
        self.assertIn(unavailable_guard, runtime)
        self.assertIn(
            'container.removeAttribute("data-fr27-semantic-snapshot")',
            runtime,
        )
        self.assertLess(
            runtime.index(unavailable_guard),
            runtime.index("container.replaceChildren()", runtime.index(unavailable_guard)),
        )
        self.assertIn("const deliveredRaceSnapshot = (() => {", runtime)
        self.assertIn(
            'snapshotPanel?.dataset.fr27SemanticSnapshot === "true"',
            runtime,
        )
        self.assertIn(
            "deliveredRaceSnapshot.panel.cloneNode(true)", runtime
        )
        loaded_marker = runtime.index(
            'markDataset(\n          "polls",\n          "loaded"'
        )
        success_handoff = runtime.index(
            'removeAttribute(\n          "data-fr27-semantic-snapshot"',
            loaded_marker,
        )
        catch = runtime.index(".catch(error => {", success_handoff)
        self.assertLess(loaded_marker, success_handoff)
        self.assertLess(success_handoff, catch)

    def test_four_authoritative_writers_regenerate_and_stage_exact_html_pair(self):
        workflows = {
            name: (ROOT / ".github" / "workflows" / filename).read_text(
                encoding="utf-8"
            )
            for name, filename in {
                "polls": "update-polls.yml",
                "news": "update-news-wire.yml",
                "claims": "update-claims-under-scrutiny.yml",
                "candidate_universe": "update-candidate-universe.yml",
            }.items()
        }
        for name, workflow in workflows.items():
            with self.subTest(workflow=name):
                first_generator = workflow.index(
                    "python -B build_search_entrypoints.py"
                )
                first_manifest = workflow.index(
                    "build_publication_manifest"
                )
                self.assertLess(first_generator, first_manifest)
                commit = workflow.index("git commit")
                stage_start = workflow.rfind(
                    "git add --",
                    0,
                    commit,
                )
                self.assertGreaterEqual(
                    stage_start,
                    0,
                )
                stage = workflow[
                    stage_start:commit
                ]
                self.assertIn("index.html", stage)
                self.assertIn("en/index.html", stage)
                self.assertNotIn(
                    "git add -A",
                    workflow,
                )
                self.assertNotIn(
                    "git add --all",
                    workflow,
                )

        for name in ("news", "claims", "candidate_universe"):
            with self.subTest(post_rebase=name):
                workflow = workflows[name]
                rebase = workflow.index("git rebase ")
                generator = workflow.index(
                    "build_search_entrypoints", rebase
                )
                if name == "candidate_universe":
                    manifest = workflow.index("build_manifest", generator)
                else:
                    manifest = workflow.index(
                        "build_publication_manifest.py", generator
                    )
                self.assertLess(rebase, generator)
                self.assertLess(generator, manifest)
                amendment = workflow[
                    generator : workflow.index(
                        "git commit --amend --no-edit", generator
                    )
                ]
                self.assertIn("index.html", amendment)
                self.assertIn("en/index.html", amendment)

        candidate_attention = (
            ROOT / ".github" / "workflows" / "update-candidate-attention.yml"
        ).read_text(encoding="utf-8")
        self.assertNotIn("build_search_entrypoints", candidate_attention)

    def test_writer_transaction_order_and_exact_initial_stage_sets(self):
        workflows = {
            name: (ROOT / ".github" / "workflows" / filename).read_text(
                encoding="utf-8"
            )
            for name, filename in {
                "polls": "update-polls.yml",
                "news": "update-news-wire.yml",
                "claims": "update-claims-under-scrutiny.yml",
                "candidate_universe": "update-candidate-universe.yml",
            }.items()
        }
        derived_markers = {
            "polls": (
                "python generate_recent_changes.py",
                "python -B build_candidate_signals.py",
            ),
            "news": (
                "python generate_recent_changes.py",
                "python -B build_candidate_signals.py",
            ),
            "claims": (
                "python generate_recent_changes.py",
                "python -B build_candidate_signals.py",
            ),
            "candidate_universe": (
                "Rebuild Candidate Agenda History on registry change",
                "Rebuild Candidate Signals on registry change",
            ),
        }
        expected_stage_sets = {
            "polls": {
                "polls.json",
                "second_round_polls.json",
                "closest_tested_runoff.json",
                "commission_notice_registry.json",
                "recent_changes.json",
                "candidate_signals.json",
                "poll_explorer.json",
                "poll_pages_manifest.json",
                "route_registry.json",
                "sitemap.xml",
                "sitemap-candidates.xml",
                "sitemap-core.xml",
                "sitemap-polls.xml",
                "sondages",
                "en/sondages",
                "index.html",
                "en/index.html",
                "publication_manifest.json",
            },
            "news": {
                "route_registry.json",
                "sitemap.xml",
                "sitemap-core.xml",
                "agenda/live.json",
                "enjeux/live.json",
                "news_inventory.json",
                "news_corpus_ledger.json",
                "news_wire.json",
                "recent_changes.json",
                "source_health.json",
                "candidate_signals.json",
                "candidate_agenda_history.json",
                "candidate_visibility_history.json",
                "index.html",
                "en/index.html",
                "publication_manifest.json",
                "source_icons.json",
                "assets/source-icons",
            },
            "claims": {
                "route_registry.json",
                "sitemap.xml",
                "sitemap-core.xml",
                "claims_under_scrutiny.json",
                "recent_changes.json",
                "candidate_signals.json",
                "index.html",
                "en/index.html",
                "publication_manifest.json",
            },
            "candidate_universe": {
                "route_registry.json",
                "sitemap.xml",
                "sitemap-core.xml",
                "sitemap-candidates.xml",
                "candidate_candidacy_status.json",
                "candidate_candidacy_conflicts.json",
                "campaign_events.json",
                "closest_tested_runoff.json",
                "candidate_signals.json",
                "candidate_agenda_history.json",
                "candidate_visibility_history.json",
                "candidate_bluesky.json",
                "candidate_bluesky_history.json",
                "candidate_youtube.json",
                "candidate_youtube_history.json",
                "candidate_polymarket.json",
                "candidate_polymarket_history.json",
                "index.html",
                "en/index.html",
                "publication_manifest.json",
            },
        }

        for name, workflow in workflows.items():
            with self.subTest(workflow=name):
                generator = workflow.index(
                    "python -B build_search_entrypoints.py"
                )
                manifest_step = workflow.index(
                    "\n      - name: Rebuild", generator
                )
                for marker in derived_markers[name]:
                    self.assertLess(workflow.index(marker), generator)
                self.assertLess(generator, manifest_step)

                stage_start = workflow.index(
                    "git add --"
                )
                stage_end = workflow.index(
                    "git commit",
                    stage_start,
                )
                stage = workflow[
                    stage_start:stage_end
                ]

                staged_paths = set(
                    re.findall(
                        r"[A-Za-z0-9_./-]+"
                        r"(?:\.json|\.html|\.xml)",
                        stage,
                    )
                )

                for directory in (
                    "sondages",
                    "en/sondages",
                    "assets/source-icons",
                ):
                    pattern = (
                        r"(?<![A-Za-z0-9_./-])"
                        + re.escape(directory)
                        + r"(?![A-Za-z0-9_./-])"
                    )

                    if re.search(
                        pattern,
                        stage,
                    ):
                        staged_paths.add(
                            directory
                        )

                self.assertEqual(
                    staged_paths,
                    expected_stage_sets[name],
                )

    def test_candidate_dependency_writers_refresh_only_core_routes(self):
        for filename in ("update-news-wire.yml", "update-claims-under-scrutiny.yml"):
            with self.subTest(workflow=filename):
                workflow = (ROOT / ".github" / "workflows" / filename).read_text("utf8")
                commands = re.findall(r"^ +python -B build_route_registry\.py (.+)$", workflow, re.MULTILINE)
                self.assertEqual(
                    commands,
                    [
                        '--core-only --effective-date "$(date -u +%F)"',
                        "--core-only --check",
                        '--core-only --effective-date "$(date -u +%F)"',
                        "--core-only --check",
                        "--core-only --check",
                    ],
                )

    def test_sitemap_is_family_index_with_canonical_urls(self):
        route_registry = json.loads(
            (ROOT / "route_registry.json").read_text(
                encoding="utf-8"
            )
        )
        families = sorted(route_registry["family_counts"])
        tree = ET.parse(SITEMAP)
        namespace = {
            "sm": "http://www.sitemaps.org/schemas/sitemap/0.9"
        }

        sitemap_urls = [
            node.text
            for node in tree.findall(
                "sm:sitemap/sm:loc",
                namespace,
            )
        ]

        self.assertEqual(
            sitemap_urls,
            [
                f"https://france2027.app/sitemap-{family}.xml"
                for family in families
            ],
        )

        discovered = []

        for filename in (
            f"sitemap-{family}.xml"
            for family in families
        ):
            child = ET.parse(ROOT / filename)

            discovered.extend(
                node.text
                for node in child.findall(
                    "sm:url/sm:loc",
                    namespace,
                )
            )

        self.assertIn(ROOT_URL, discovered)
        self.assertIn(ENGLISH_URL, discovered)
        self.assertIn(
            "https://france2027.app/sondages/",
            discovered,
        )
        self.assertIn(
            "https://france2027.app/en/sondages/",
            discovered,
        )

        self.assertEqual(
            len(discovered),
            len(set(discovered)),
        )

        for url in discovered:
            self.assertNotIn("www.", url)
            self.assertNotIn("?lang=", url)

    def test_robots_is_permissive_and_advertises_sitemap(self):
        text = ROBOTS.read_text(encoding="utf-8")
        self.assertEqual(
            text,
            "User-agent: *\n"
            "Allow: /\n"
            "\n"
            "Sitemap: https://france2027.app/sitemap.xml\n",
        )

    def test_og_cover_workflow_regenerates_and_stages_english_entrypoint(self):
        workflow = (
            ROOT / ".github" / "workflows" / "refresh-og-cover.yml"
        ).read_text(encoding="utf-8")

        self.assertIn(
            "python .\\build_search_entrypoints.py",
            workflow,
        )
        self.assertIn(
            "python -B build_poll_pages.py",
            workflow,
        )
        self.assertIn(
            "python -B build_poll_pages.py --check",
            workflow,
        )
        self.assertIn(
            "python -B build_route_registry.py --check",
            workflow,
        )
        self.assertIn(
            "python -B build_sitemaps.py --check",
            workflow,
        )
        self.assertIn(
            r'".\sondages\index.html"',
            workflow,
        )
        self.assertIn(
            r'".\en\sondages\index.html"',
            workflow,
        )
        self.assertIn(
            "            en/index.html `",
            workflow,
        )
        self.assertIn(
            "            sondages `",
            workflow,
        )
        self.assertIn(
            "            en/sondages",
            workflow,
        )
        self.assertNotIn(
            "git add -A",
            workflow,
        )
        self.assertNotIn(
            "git add --all",
            workflow,
        )

    def test_issue_family_search_metadata_is_complete(self):
        manifest = json.loads(
            (ROOT / "issue_pages_manifest.json").read_text(encoding="utf-8")
        )
        route_pairs = [
            (
                ROOT / "enjeux" / "index.html",
                ROOT / "en" / "issues" / "index.html",
                "https://france2027.app/enjeux/",
                "https://france2027.app/en/issues/",
            )
        ]
        route_pairs.extend(
            (
                ROOT / page["page_path_fr"].strip("/") / "index.html",
                ROOT / page["page_path_en"].strip("/") / "index.html",
                "https://france2027.app" + page["page_path_fr"],
                "https://france2027.app" + page["page_path_en"],
            )
            for page in manifest["pages"]
        )
        titles = set()
        descriptions = set()
        for french_path, english_path, canonical_fr, canonical_en in route_pairs:
            for path, language, canonical in (
                (french_path, "fr", canonical_fr),
                (english_path, "en", canonical_en),
            ):
                document = path.read_text(encoding="utf-8")
                self.assertIn(f'<html lang="{language}">', document)
                self.assertEqual(
                    document.count(f'<link rel="canonical" href="{canonical}">'),
                    1,
                )
                self.assertEqual(
                    document.count(
                        f'<link rel="alternate" hreflang="fr" href="{canonical_fr}">'
                    ),
                    1,
                )
                self.assertEqual(
                    document.count(
                        f'<link rel="alternate" hreflang="en" href="{canonical_en}">'
                    ),
                    1,
                )
                self.assertEqual(
                    document.count(
                        f'<link rel="alternate" hreflang="x-default" href="{canonical_fr}">'
                    ),
                    1,
                )
                title = re.search(r"<title>(.*?)</title>", document).group(1)
                description = re.search(
                    r'<meta name="description" content="([^"]+)">', document
                ).group(1)
                self.assertNotIn(title, titles)
                self.assertNotIn(description, descriptions)
                titles.add(title)
                descriptions.add(description)
                self.assertIn('property="og:title"', document)
                self.assertIn('name="twitter:title"', document)
                self.assertIn('"@type":"BreadcrumbList"', document)

    def test_agenda_family_search_metadata_is_complete(self):
        manifest = json.loads(
            (ROOT / "agenda_pages_manifest.json").read_text(encoding="utf-8")
        )
        route_pairs = [
            (
                manifest["hubs"]["fr"],
                manifest["hubs"]["en"],
                True,
                False,
            ),
            (
                manifest["history_hubs"]["fr"],
                manifest["history_hubs"]["en"],
                True,
                True,
            ),
        ]
        route_pairs.extend(
            (
                page["page_path_fr"],
                page["page_path_en"],
                False,
                False,
            )
            for page in manifest["pages"]
        )
        route_pairs.extend(
            (
                page["history_page_path_fr"],
                page["history_page_path_en"],
                False,
                True,
            )
            for page in manifest["pages"]
        )

        for path_fr, path_en, is_hub, is_history in route_pairs:
            canonical_fr = "https://france2027.app" + path_fr
            canonical_en = "https://france2027.app" + path_en

            for route_path, language, canonical in (
                (path_fr, "fr", canonical_fr),
                (path_en, "en", canonical_en),
            ):
                path = ROOT / route_path.strip("/") / "index.html"
                document = path.read_text(encoding="utf-8")
                with self.subTest(path=route_path):
                    self.assertIn(f'<html lang="{language}">', document)
                    self.assertEqual(
                        document.count(
                            f'<link rel="canonical" href="{canonical}">'
                        ),
                        1,
                    )
                    for hreflang, target in (
                        ("fr", canonical_fr),
                        ("en", canonical_en),
                        ("x-default", canonical_fr),
                    ):
                        self.assertEqual(
                            document.count(
                                '<link rel="alternate" '
                                f'hreflang="{hreflang}" href="{target}">'
                            ),
                            1,
                        )
                    self.assertRegex(document, r"<title>[^<]+</title>")
                    self.assertRegex(
                        document,
                        r'<meta name="description" content="[^"]+">',
                    )
                    self.assertIn('property="og:title"', document)
                    self.assertIn('name="twitter:title"', document)
                    self.assertIn('"@type":"BreadcrumbList"', document)

                    if is_hub:
                        detail_field = (
                            f"history_page_path_{language}"
                            if is_history
                            else f"page_path_{language}"
                        )
                        for page in manifest["pages"]:
                            self.assertIn(
                                f'href="{page[detail_field]}"',
                                document,
                            )


if __name__ == "__main__":
    unittest.main()
