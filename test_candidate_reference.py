"""Contracts for the fixed Marine Le Pen candidate reference page."""

from __future__ import annotations

import html as html_module
import copy
import json
import re
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from lxml import html

import build_candidate_reference as reference

from candidate_dossier_test_support import dossier_test_sources

ROOT = Path(__file__).resolve().parent
DATA_PATH = ROOT / "candidates" / "marine-le-pen" / "data.json"
HTML_PATH = ROOT / "candidates" / "marine-le-pen" / "index.html"
CSS_PATH = ROOT / "assets" / "candidate-page.css"
SHELL_CSS_PATH = ROOT / "assets" / "candidate-page-shell.css"
JS_PATH = ROOT / "assets" / "candidate-page.js"


class CandidateReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sources = dossier_test_sources(ROOT)
        cls.projection = reference.build_projection(cls.sources, ROOT)
        cls.published = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        cls.html = HTML_PATH.read_text(encoding="utf-8")
        visible_html = re.sub(
            r"<(?:script|style)\b[^>]*>.*?</(?:script|style)>",
            " ",
            cls.html,
            flags=re.DOTALL | re.IGNORECASE,
        )
        cls.visible_text = html_module.unescape(
            re.sub(r"<[^>]+>", " ", visible_html)
        )
        cls.css = CSS_PATH.read_text(encoding="utf-8")
        cls.shell_css = SHELL_CSS_PATH.read_text(encoding="utf-8")
        cls.javascript = JS_PATH.read_text(encoding="utf-8")
        cls.hud_javascript = (
            ROOT / "assets" / "candidate-family-hud.js"
        ).read_text(encoding="utf-8")

    def test_candidate_search_head_is_indexable_and_uses_root_brand_contract(self):
        root_html = (ROOT / "index.html").read_text(encoding="utf-8")

        favicon = re.search(
            r'<link rel="icon" type="image/svg\+xml" '
            r'href="data:image/svg\+xml;base64,[^"]+">',
            root_html,
        )
        self.assertIsNotNone(favicon)

        rendered_fr = reference.render_html(
            self.projection,
            reference.derive_hud_metrics(self.sources),
            lang="fr",
        ).decode("utf-8")

        rendered_en = reference.render_html(
            self.projection,
            reference.derive_hud_metrics(self.sources),
            lang="en",
        ).decode("utf-8")

        for rendered, canonical in (
            (
                rendered_fr,
                "https://france2027.app/candidates/marine-le-pen/",
            ),
            (
                rendered_en,
                "https://france2027.app/en/candidates/marine-le-pen/",
            ),
        ):
            self.assertIn(
                '<meta name="robots" '
                'content="index,follow,max-image-preview:large">',
                rendered,
            )
            self.assertIn(favicon.group(0), rendered)
            self.assertIn(
                f'<link rel="canonical" href="{canonical}">',
                rendered,
            )
            self.assertIn(
                '<link rel="alternate" hreflang="fr" '
                'href="https://france2027.app/candidates/marine-le-pen/">',
                rendered,
            )
            self.assertIn(
                '<link rel="alternate" hreflang="en" '
                'href="https://france2027.app/en/candidates/marine-le-pen/">',
                rendered,
            )
            self.assertIn(
                '<link rel="alternate" hreflang="x-default" '
                'href="https://france2027.app/candidates/marine-le-pen/">',
                rendered,
            )
            self.assertIn(
                '<meta property="og:site_name" '
                'content="France 2027 Signal Lab">',
                rendered,
            )
            self.assertIn(
                '<meta property="og:image" content="',
                rendered,
            )
            self.assertIn(
                '<meta name="twitter:card" '
                'content="summary_large_image">',
                rendered,
            )
            self.assertNotIn(
                'content="noindex,nofollow"',
                rendered,
            )

        synthetic = {
            "candidate": {
                "candidate_id": "gabriel-attal",
                "candidate_name": "Gabriel Attal",
            }
        }

        fr_contract = reference._candidate_locale_contract(
            synthetic,
            "fr",
        )
        en_contract = reference._candidate_locale_contract(
            synthetic,
            "en",
        )

        self.assertEqual(
            fr_contract["canonical"],
            "https://france2027.app/candidates/gabriel-attal/",
        )
        self.assertEqual(
            en_contract["canonical"],
            "https://france2027.app/en/candidates/gabriel-attal/",
        )
        self.assertIn(
            "Gabriel Attal",
            fr_contract["title"],
        )
        self.assertIn(
            "Gabriel Attal",
            en_contract["description"],
        )

    def test_generated_projection_and_html_are_current(self):
        self.assertTrue(
            reference._newline_equivalent(
                DATA_PATH.read_bytes(),
                reference.serialize_projection(self.projection),
            )
        )
        self.assertTrue(
            reference._newline_equivalent(
                HTML_PATH.read_bytes(),
                reference.render_html(self.projection),
            )
        )

    def test_generated_html_check_tolerates_only_line_ending_conversion(self):
        expected = b"<main>alpha\nbeta</main>"
        windows_checkout = b"<main>alpha\r\nbeta</main>"
        changed_content = b"<main>alpha\r\ngamma</main>"

        self.assertTrue(
            reference._newline_equivalent(windows_checkout, expected)
        )
        self.assertFalse(
            reference._newline_equivalent(changed_content, expected)
        )

    def test_canonical_identity_and_declared_status_are_locked(self):
        self.assertEqual(reference.CANDIDATE_ID, "marine-le-pen")
        self.assertEqual(self.published["candidate_id"], "marine-le-pen")
        self.assertEqual(self.published["candidate"]["candidate_id"], "marine-le-pen")
        self.assertEqual(self.published["candidate"]["candidate_name"], "Marine Le Pen")
        self.assertEqual(self.published["candidate"]["status"], "declared")
        self.assertNotIn("affiliation", self.published["candidate"])

    def test_projection_candidate_id_is_parameterized_and_active_scoped(self):
        explicit = reference.build_projection(
            self.sources,
            ROOT,
            candidate_id=reference.CANDIDATE_ID,
        )
        self.assertEqual(explicit, self.projection)

        registry = self.sources["candidate_candidacy_status"]
        hidden = next(
            candidate
            for candidate in registry["candidates"]
            if candidate["display_tier"] == "hidden"
        )

        with self.assertRaisesRegex(
            reference.CandidateReferenceError,
            "not in the active monitoring field",
        ):
            reference.build_projection(
                self.sources,
                ROOT,
                candidate_id=hidden["candidate_id"],
            )

    def test_current_polling_renders_projected_range_and_hypothesis_count(self):
        current = self.published["polling"]["current"]
        projected = self.projection["polling"]["current"]

        self.assertEqual(
            current,
            projected,
        )

        if current["evidence_state"] != "reported":
            return

        count = current["hypothesis_count"]
        range_text = (
            f'{reference._number(current["range_min"])}–'
            f'{reference._number(current["range_max"])}%'
        )
        hypothesis_text = reference._hypothesis_text(
            count
        )
        combined = (
            f"{range_text} · {hypothesis_text}"
        )

        self.assertIn(
            combined,
            self.html,
        )

        dossier = re.search(
            r'<dl class="candidate-dossier-metrics">'
            r'(?P<body>.*?)</dl>',
            self.html,
            flags=re.DOTALL,
        )

        self.assertIsNotNone(dossier)

        self.assertIn(
            combined,
            dossier.group("body"),
        )

        polling_section = self._section_html(
            "polling",
            "media",
        )

        readout = re.search(
            r'<div class="candidate-poll-readout">'
            r'<strong>(?P<range>.*?)</strong>'
            r'<span>(?P<hypotheses>.*?)</span></div>',
            polling_section,
        )

        self.assertIsNotNone(readout)

        self.assertEqual(
            readout.group("range"),
            range_text,
        )

        self.assertEqual(
            readout.group("hypotheses"),
            hypothesis_text,
        )

        self.assertNotIn(
            "·",
            readout.group(0),
        )

        self.assertEqual(
            reference._hypothesis_text(1),
            "1 hypothèse",
        )

        self.assertEqual(
            reference._hypothesis_text(2),
            "2 hypothèses",
        )

    def test_featured_poll_observation_resolution_is_package_keyed_and_fail_closed(
        self,
    ):
        featured = {
            "featured_polling_package": {
                "package_key": "featured-package",
            },
        }

        featured_observation = {
            "package_key": "featured-package",
            "pollster": "Ifop",
            "fieldwork_start": "2026-10-12",
            "fieldwork_end": "2026-10-14",
            "sample_size": 1390,
            "hypothesis_count": 4,
            "selected_score": 36,
            "range_min": 32,
            "range_max": 36,
            "source_urls": ["https://example.test/ifop"],
        }

        later_history_tail = {
            "package_key": "chronological-tail",
            "pollster": "OpinionWay",
            "fieldwork_start": "2026-10-13",
            "fieldwork_end": "2026-10-14",
            "sample_size": 1043,
            "hypothesis_count": 2,
            "selected_score": 37,
            "range_min": 35,
            "range_max": 37,
            "source_urls": ["https://example.test/opinionway"],
        }

        signals = {
            "polling": {
                "evidence_state": "reported",
                "hypothesis_count": 4,
                "range_min": 32,
                "range_max": 36,
            },
            "poll_history": {
                "observations": [
                    featured_observation,
                    later_history_tail,
                ],
            },
        }

        self.assertEqual(
            reference._resolve_featured_poll_observation(
                featured,
                signals,
            ),
            featured_observation,
        )

        missing = copy.deepcopy(signals)
        missing["poll_history"]["observations"] = [
            later_history_tail,
        ]

        with self.assertRaisesRegex(
            reference.CandidateReferenceError,
            "does not resolve to exactly one",
        ):
            reference._resolve_featured_poll_observation(
                featured,
                missing,
            )

        duplicate = copy.deepcopy(signals)
        duplicate["poll_history"]["observations"].insert(
            1,
            copy.deepcopy(featured_observation),
        )

        with self.assertRaisesRegex(
            reference.CandidateReferenceError,
            "does not resolve to exactly one",
        ):
            reference._resolve_featured_poll_observation(
                featured,
                duplicate,
            )

        drifted = copy.deepcopy(signals)
        drifted["poll_history"]["observations"][0][
            "range_max"
        ] = 35

        with self.assertRaisesRegex(
            reference.CandidateReferenceError,
            "does not reconcile to featured",
        ):
            reference._resolve_featured_poll_observation(
                featured,
                drifted,
            )

        not_observed = {
            "polling": {
                "evidence_state": "not_observed",
            },
            "poll_history": {
                "observations": [],
            },
        }

        self.assertIsNone(
            reference._resolve_featured_poll_observation(
                featured,
                not_observed,
            )
        )

    def test_current_polling_resolves_featured_package_identity(
        self,
    ):
        signals = next(
            candidate
            for candidate in self.sources[
                "candidate_signals"
            ]["candidates"]
            if candidate["candidate_id"]
            == reference.CANDIDATE_ID
        )

        featured = self.sources[
            "candidate_signals"
        ]["featured_polling_package"]

        matching = [
            observation
            for observation in signals[
                "poll_history"
            ]["observations"]
            if observation["package_key"]
            == featured["package_key"]
        ]

        self.assertEqual(
            len(matching),
            1,
        )

        current = self.projection[
            "polling"
        ]["current"]

        self.assertEqual(
            (
                current["pollster"],
                current["fieldwork_start"],
                current["fieldwork_end"],
                current["sample_size"],
            ),
            (
                featured["pollster"],
                featured["fieldwork_start"],
                featured["fieldwork_end"],
                featured["sample_size"],
            ),
        )

        self.assertEqual(
            (
                current["hypothesis_count"],
                current["range_min"],
                current["range_max"],
            ),
            (
                matching[0]["hypothesis_count"],
                matching[0]["range_min"],
                matching[0]["range_max"],
            ),
        )

    def test_poll_history_projection_data_is_unchanged_and_ordered(self):
        published = self.published["polling"]["first_round_history"]
        projected = self.projection["polling"]["first_round_history"]
        self.assertEqual(published["observation_count"], len(published["observations"]))
        self.assertEqual(published["observation_count"], projected["observation_count"])
        fields = (
            "pollster",
            "fieldwork_start",
            "fieldwork_end",
            "sample_size",
            "hypothesis_count",
            "selected_score",
            "range_min",
            "range_max",
            "source_urls",
        )
        self.assertEqual(
            [{field: item[field] for field in fields} for item in published["observations"]],
            [{field: item[field] for field in fields} for item in projected["observations"]],
        )

    def test_poll_history_has_real_accessible_tooltip_interaction(self):
        polling_section = self._section_html("polling", "media")
        self.assertIn("candidate-poll-history-panel", polling_section)
        self.assertIn("candidate-panel-info-wrap", polling_section)
        self.assertIn('aria-describedby="poll-history-note"', polling_section)
        self.assertIn('role="group" aria-label="Historique des scores publiés', polling_section)
        methodology = (
            "Chaque marque représente une observation de sondage de premier tour "
            "regroupée par institut, dates de terrain et taille d’échantillon. "
            "Un point indique le score exact de l’hypothèse sélectionnée lorsqu’il existe. "
            "Une barre verticale indique la fourchette publiée entre hypothèses. "
            "La position horizontale suit la date de fin de terrain. "
            "Aucune moyenne, aucun lissage ni interpolation."
        )
        self.assertIn(methodology, polling_section)
        self.assertNotIn(
            f'<p class="candidate-method-note">{methodology}</p>',
            polling_section,
        )

        poll_renderer = self.javascript[
            self.javascript.index("const renderPollHistory"):
            self.javascript.index("const renderLineChart")
        ]
        for text in (
            'tooltip.className = "candidate-chart-tooltip"',
            "point.pollster",
            'candidateText("Terrain", "Fieldwork")',
            'candidateText("Fourchette publiée", "Published range")',
            'candidateText("Score exact de l’hypothèse sélectionnée", "Exact selected-hypothesis score")',
            'candidateText("Fourchette du scénario", "Scenario range")',
            "formatHypotheses(point.hypothesis_count)",
            'candidateText("échantillon", "sample")',
            'candidateText("Voir la source ↗", "View source ↗")',
            "tabindex: 0",
            'trigger.addEventListener("pointerenter"',
            'trigger.addEventListener("focus"',
            'trigger.addEventListener("keydown"',
            'trigger.setAttribute("target", "_blank")',
            'trigger.setAttribute("rel", "noopener noreferrer")',
        ):
            self.assertIn(text, poll_renderer)
        self.assertIn('"aria-describedby": tooltip.id', poll_renderer)
        self.assertIn('class: "candidate-chart-hit-target"', poll_renderer)
        self.assertIn('class: "candidate-chart-range-hit-target"', poll_renderer)

    def test_poll_history_keeps_fixed_honest_axis_and_discrete_marks(self):
        poll_renderer = self.javascript[
            self.javascript.index("const renderPollHistory"):
            self.javascript.index("const renderLineChart")
        ]
        self.assertIn("maxY: 50", poll_renderer)
        self.assertIn("yTicks: 5", poll_renderer)
        self.assertIn(
            '"(min-width: 1350px)"',
            poll_renderer,
        )
        self.assertIn(
            ").matches ? 170 : 230",
            poll_renderer,
        )
        self.assertIn(
            "height: pollHistoryHeight",
            poll_renderer,
        )
        self.assertNotIn("pathFor(", poll_renderer)
        self.assertNotIn("candidate-chart-line", poll_renderer)

    def test_media_pulse_is_coverage_share_and_reconciles(self):
        signals = next(
            item
            for item in self.sources["candidate_signals"]["candidates"]
            if item["candidate_id"] == reference.CANDIDATE_ID
        )
        media = self.published["media"]
        self.assertEqual(
            media["available_record_count"],
            signals["campaign_attention"]["record_count"],
        )
        self.assertEqual(media["summary"], signals["campaign_attention"])
        self.assertEqual(
            len({item["publisher"] for item in self._current_news_records()}),
            signals["campaign_attention"]["publisher_count"],
        )
        self.assertIn("PART DE LA COUVERTURE ÉLECTION + CAMPAGNE", self.html)
        self.assertIn("Il ne mesure ni soutien, ni approbation, ni sentiment, ni intention de vote", self.html)

    def test_media_top_row_preserves_summary_and_exposes_definition(self):
        media = self.published["media"]
        summary = media["summary"]
        source_summary = next(
            candidate["campaign_attention"]
            for candidate in self.sources["candidate_signals"]["candidates"]
            if candidate["candidate_id"] == reference.CANDIDATE_ID
        )
        self.assertEqual(summary, source_summary)
        self.assertEqual(
            (
                summary["record_count"],
                summary["publisher_count"],
                summary["story_cluster_count"],
                summary["active_day_count"],
            ),
            (
                source_summary["record_count"],
                source_summary["publisher_count"],
                source_summary["story_cluster_count"],
                source_summary["active_day_count"],
            ),
        )
        media_section = self._section_html("media", "agenda")
        self.assertIn(
            reference._percent(summary["share"]),
            media_section,
        )
        self.assertIn('aria-describedby="media-pulse-note"', media_section)
        self.assertIn('id="media-pulse-note" role="tooltip"', media_section)
        self.assertIn(
            "Media Pulse mesure la part des articles associés à Marine Le Pen",
            media_section,
        )
        self.assertIn(
            "Il ne mesure ni soutien, ni approbation, ni sentiment, ni intention de vote.",
            media_section,
        )
        self.assertIn(
            "Part des articles associés à Marine Le Pen dans les périmètres "
            "« élection » et « campagne ».",
            media_section,
        )

    def test_media_history_projection_is_unchanged_and_ordered(self):
        published = self.published["media"]["recent_history"]
        projected = self.projection["media"]["recent_history"]
        self.assertEqual(len(published), 29)
        self.assertEqual(
            [
                {
                    "date": item["date"],
                    "share": item["share"],
                    "record_count": item["record_count"],
                    "publisher_count": item["publisher_count"],
                }
                for item in published
            ],
            [
                {
                    "date": item["date"],
                    "share": item["share"],
                    "record_count": item["record_count"],
                    "publisher_count": item["publisher_count"],
                }
                for item in projected
            ],
        )

    def test_media_history_has_compact_honest_axis_and_real_tooltip(self):
        renderer = self.javascript[
            self.javascript.index("const renderMediaHistory"):
            self.javascript.index("const renderAttentionHistory")
        ]
        for text in (
            "Math.ceil(maximumPercent / 10) * 10",
            "Math.min(100, Math.max(10",
            "maxY: ceilingPercent / 100",
            "height: 230",
            'tooltip.className = "candidate-chart-tooltip"',
            "formatDate(point.date)",
            'candidateText("Part quotidienne", "Daily share")',
            'candidateText("Articles associés", "Associated articles")',
            'candidateText("Éditeurs", "Publishers")',
            'candidateText("Observation indisponible", "Observation unavailable")',
            'class: "candidate-chart-hit-target"',
            'trigger.addEventListener("pointerenter"',
            'trigger.addEventListener("pointerdown"',
            'trigger.addEventListener("focus"',
            'trigger.addEventListener("keydown"',
            'event.key === "Escape"',
        ):
            self.assertIn(text, renderer)
        self.assertNotIn("1.08", renderer)
        self.assertNotIn("108%", renderer)
        self.assertIn("segments.forEach", renderer)
        self.assertIn("if (value === null)", renderer)
        self.assertIn("const available = share !== null", renderer)
        self.assertIn("? frame.y(share)", renderer)

    def test_media_history_methodology_is_in_header_info_control(self):
        media_section = self._section_html("media", "agenda")
        methodology = (
            "Part quotidienne des articles du périmètre « élection + campagne » "
            "associés à Marine Le Pen. La série couvre 29 jours UTC complets et "
            "ne mesure ni soutien, ni approbation, ni sentiment, ni intention de vote."
        )
        self.assertIn("candidate-media-history-panel", media_section)
        self.assertIn("candidate-media-history-chart", media_section)
        self.assertIn('aria-describedby="media-history-note"', media_section)
        self.assertIn(methodology, media_section)
        self.assertNotIn(
            f'<p class="candidate-method-note">{methodology}</p>',
            media_section,
        )
        self.assertNotIn(
            '<p class="candidate-method-note">Part quotidienne des articles du '
            'périmètre élection + campagne associés à la candidate.</p>',
            media_section,
        )

    def test_agenda_has_two_static_profile_cards_without_period_controls(self):
        agenda = self.published["agenda"]
        section = self._section_html("agenda", "scrutiny")
        current_card = self._agenda_profile_html(section, "current")
        cumulative_card = self._agenda_profile_html(section, "cumulative")
        self.assertEqual(section.count("<h3>PROFIL THÉMATIQUE · 30 J</h3>"), 1)
        self.assertEqual(
            section.count("<h3>PROFIL THÉMATIQUE · DEPUIS LE DÉBUT</h3>"), 1
        )
        self.assertEqual(section.count("<h3>ÉVOLUTION DES THÈMES</h3>"), 1)
        self.assertLess(section.index(current_card), section.index(cumulative_card))
        self.assertLess(
            section.index(cumulative_card), section.index("<h3>ÉVOLUTION DES THÈMES</h3>")
        )
        self.assertIn(
            f'{self._fr_count(agenda["current"]["association_count"], "association", "associations")} · '
            f'{self._fr_count(agenda["current"]["day_count"], "jour", "jours")}',
            current_card,
        )
        self.assertIn(
            f'{self._fr_count(agenda["since_tracking"]["association_count"], "association", "associations")} · '
            f'{self._fr_count(agenda["since_tracking"]["day_count"], "jour", "jours")}',
            cumulative_card,
        )
        for obsolete in (
            "candidate-agenda-period-switch",
            "data-agenda-period",
            "initAgendaProfile",
            ">30 J<",
            ">DEPUIS LE DÉBUT<",
        ):
            self.assertNotIn(obsolete, section)
            self.assertNotIn(obsolete, self.javascript)
        self.assertNotIn("aria-pressed", section)

    def test_agenda_since_tracking_card_discloses_exact_period(self):
        agenda = self.published["agenda"]
        section = self._section_html(
            "agenda",
            "scrutiny",
        )

        cumulative_card = self._agenda_profile_html(
            section,
            "cumulative",
        )

        expected_period = (
            f'{agenda["since_tracking"]["period_start"]}'
            " → "
            f'{agenda["since_tracking"]["period_end"]}'
        )

        self.assertIn(
            expected_period,
            cumulative_card,
        )

    def test_agenda_profile_cards_sort_independently_by_displayed_share(self):
        agenda = self.published["agenda"]
        agenda_before = json.loads(
            json.dumps(agenda, ensure_ascii=False)
        )
        section = self._section_html("agenda", "scrutiny")
        cards = {
            "current": self._agenda_profile_html(
                section,
                "current",
            ),
            "cumulative": self._agenda_profile_html(
                section,
                "cumulative",
            ),
        }
        profiles = {
            "current": agenda["current"],
            "cumulative": agenda["since_tracking"],
        }

        rendered_orders = {}

        for profile_name, card in cards.items():
            profile = profiles[profile_name]
            expected_order = (
                reference._topic_ids_by_displayed_share(profile)
            )
            rendered_order = re.findall(
                r'data-topic-id="([^"]+)"',
                card,
            )
            rendered_orders[profile_name] = rendered_order

            self.assertEqual(
                rendered_order,
                expected_order,
            )
            self.assertEqual(
                card.count('class="candidate-topic-row"'),
                8,
            )

            topics_by_id = {
                topic["id"]: topic
                for topic in profile["topics"]
            }

            for topic_id in expected_order:
                topic = topics_by_id[topic_id]
                row = re.search(
                    rf'<li class="candidate-topic-row"[^>]*'
                    rf'data-topic-id="{topic_id}"'
                    rf'[^>]*>(?P<body>.*?)</li>',
                    card,
                    flags=re.DOTALL,
                )
                self.assertIsNotNone(row)
                body = row.group("body")

                self.assertIn(
                    (
                        f'<strong>'
                        f'{reference._percent(topic["share"])}'
                        f'</strong>'
                    ),
                    body,
                )
                self.assertIn(
                    (
                        'class="candidate-topic-bar" '
                        f'style="--topic-share:{topic["share"]}"'
                    ),
                    body,
                )

            zero_topics = [
                topic
                for topic in profile["topics"]
                if topic["share"] == 0
            ]

            for topic in zero_topics:
                self.assertIn(
                    reference.TOPIC_LABELS_FR[topic["id"]],
                    card,
                )
                self.assertIn("0,0%", card)

        # Explicitly prove that sorting uses the displayed one-decimal
        # percentage and preserves canonical source order on displayed ties.
        synthetic_current = {
            "topics": [
                {"id": "topic-a", "share": 0.0821},
                {"id": "topic-b", "share": 0.0824},
                {"id": "topic-c", "share": 0.4290},
            ]
        }
        synthetic_cumulative = {
            "topics": [
                {"id": "topic-a", "share": 0.2000},
                {"id": "topic-b", "share": 0.5000},
                {"id": "topic-c", "share": 0.3000},
            ]
        }

        self.assertEqual(
            reference._topic_ids_by_displayed_share(
                synthetic_current
            ),
            ["topic-c", "topic-a", "topic-b"],
        )
        self.assertEqual(
            reference._topic_ids_by_displayed_share(
                synthetic_cumulative
            ),
            ["topic-b", "topic-c", "topic-a"],
        )

        # Sorting is presentation-only.
        self.assertEqual(agenda, agenda_before)

    def test_agenda_profile_counts_remain_accessible_supporting_evidence(self):
        agenda = self.published["agenda"]
        section = self._section_html("agenda", "scrutiny")
        profiles = (
            (
                "current",
                agenda["current"],
                f'{agenda["current"]["day_count"]} derniers jours',
            ),
            ("cumulative", agenda["since_tracking"], "depuis le début du suivi"),
        )
        for modifier, profile, period_label in profiles:
            card = self._agenda_profile_html(section, modifier)
            for topic in profile["topics"]:
                row = re.search(
                    rf'<li class="candidate-topic-row" tabindex="0" '
                    rf'data-topic-id="{topic["id"]}" '
                    rf'aria-describedby="agenda-topic-{modifier}-{topic["id"]}-note" '
                    rf'aria-label="(?P<label>[^"]+)">(?P<body>.*?)</li>',
                    card,
                    flags=re.DOTALL,
                )
                self.assertIsNotNone(row)
                association_count = self._fr_count(
                    topic["count"], "association", "associations"
                )
                self.assertIn(
                    f'Part du profil : {reference._percent(topic["share"])}',
                    row.group("label"),
                )
                self.assertIn(association_count, row.group("label"))
                self.assertIn(f'Période : {period_label}', row.group("label"))
                grammar = re.search(
                    r"(?<!\d)(\d+) association(s?)(?!\d)",
                    row.group("label"),
                )
                self.assertIsNotNone(grammar)
                self.assertEqual(
                    grammar.group(2),
                    "" if int(grammar.group(1)) == 1 else "s",
                )
                for evidence in (
                    f'Part du profil : {reference._percent(topic["share"])}',
                    f'Associations : {reference._number(topic["count"])}',
                    f'Période : {period_label}',
                    'class="candidate-chart-tooltip candidate-topic-tooltip"',
                ):
                    self.assertIn(evidence, row.group("body"))

    def test_agenda_evolution_history_and_interaction_contract(self):
        published = self.published["agenda"]
        projected = self.projection["agenda"]
        self.assertEqual(published["evolution_topic_ids"], projected["evolution_topic_ids"])
        self.assertEqual(published["evolution"], projected["evolution"])

        renderer_start = self.javascript.index("const renderAgendaHistory")
        next_boundary = re.search(r"\n  const [A-Za-z0-9_]+ = ", self.javascript[renderer_start + 1:])
        self.assertIsNotNone(next_boundary)
        renderer_end = renderer_start + 1 + next_boundary.start()
        renderer = self.javascript[renderer_start:renderer_end]
        for text in (
            "height: 210",
            "pathFor(points, frame.x, frame.y, point => point.counts[topicId])",
            "candidate-agenda-zero-baseline",
            "point.counts[topicId]",
            'tooltip.className = "candidate-chart-tooltip"',
            "formatDate(point.date)",
            'class: "candidate-chart-date-hit-target"',
            'trigger.addEventListener("pointerenter"',
            'trigger.addEventListener("pointerdown"',
            'trigger.addEventListener("focus"',
            'trigger.addEventListener("keydown"',
            'event.key === "Escape"',
        ):
            self.assertIn(text, renderer)
        self.assertIn("candidateText(", renderer)
        self.assertIn("no average, smoothing or interpolation", renderer.lower())
        self.assertIn("sans moyenne, lissage ni interpolation", renderer)

    def test_agenda_structure_removes_comparison_markers_and_keeps_evolution_once(self):
        section = self._section_html("agenda", "scrutiny")
        self.assertEqual(section.count('class="candidate-topic-row"'), 16)
        self.assertEqual(section.count("<h3>ÉVOLUTION DES THÈMES</h3>"), 1)
        self.assertEqual(section.count('data-chart="agenda-history"'), 1)
        self.assertIn("4 thèmes principaux", section)
        for obsolete in (
            "candidate-agenda-comparison-key",
            "candidate-topic-cumulative-marker",
            "candidate-topic-comparison-track",
        ):
            self.assertNotIn(obsolete, section)
            self.assertNotIn(obsolete, self.css)
        self.assertIn(
            "Ils décrivent la composition de la couverture médiatique, pas les "
            "priorités ou positions de la candidate.",
            section,
        )
        visible = html_module.unescape(re.sub(r"<[^>]+>", " ", section)).lower()
        self.assertNotIn("priorités du programme", visible)
        self.assertNotIn("priorités des électeurs", visible)
        self.assertNotIn("positions politiques déduites", visible)

    def _current_news_records(self):
        news = self.sources["news_wire"]
        period = news["candidate_visibility"]["current_period"]
        primary = set(news["candidate_visibility"]["primary_scopes"])
        return [
            item
            for item in news["candidate_watch"]
            if "Marine Le Pen" in item.get("candidates", [])
            and item.get("coverage_scope") in primary
            and period["start_date"] <= item["published_at"][:10] <= period["end_date"]
        ]

    def _section_html(self, section_id, next_section_id):
        match = re.search(
            rf'<section class="candidate-section[^"]*" id="{section_id}".*?'
            rf'(?=<section class="candidate-section[^"]*" id="{next_section_id}")',
            self.html,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(match)
        return match.group(0)

    def _agenda_profile_html(self, section, modifier):
        match = re.search(
            rf'<article class="candidate-panel candidate-agenda-profile '
            rf'candidate-agenda-profile-{modifier}">(?P<body>.*?)</article>',
            section,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(match)
        return match.group(0)

    @staticmethod
    def _fr_count(count, singular, plural):
        return f"{reference._number(count)} {singular if count == 1 else plural}"

    def _actualite_card(self, class_name):
        section = self._section_html("now", "polling")
        match = re.search(
            rf'<article class="candidate-panel {class_name}">(?P<body>.*?)'
            rf'(?=<article class="candidate-panel |\s*</div>\s*</section>)',
            section,
            flags=re.DOTALL,
        )
        self.assertIsNotNone(match)
        return match.group("body")

    def test_actualite_latest_articles_use_independent_news_order(self):
        news = self.sources["news_wire"]
        candidate_name = self.published["candidate"]["candidate_name"]
        primary_scopes = set(
            news["candidate_visibility"]["primary_scopes"]
        )

        source_records = [
            item
            for item in news["candidate_watch"]
            if candidate_name in item.get("candidates", [])
            and item.get("coverage_scope") in primary_scopes
        ]
        source_records.sort(
            key=lambda item: (
                item["published_at"],
                item["id"],
            ),
            reverse=True,
        )

        expected = source_records[: reference.MAX_LATEST_NEWS]
        projected = self.published["now"]["latest_news"]

        self.assertEqual(
            [item["id"] for item in projected],
            [item["id"] for item in expected],
        )

        self.assertLessEqual(
            len(projected),
            reference.MAX_LATEST_NEWS,
        )

        card = self._actualite_card(
            "candidate-latest-news"
        )

        self.assertIn(
            "<h3>DERNIÈRES ACTUALITÉS</h3>",
            card,
        )

        self.assertEqual(
            card.count('class="candidate-coverage-item"'),
            len(expected),
        )

        for item in expected:
            self.assertIn(
                reference._h(item["headline"]),
                card,
            )

        if len(source_records) > reference.MAX_LATEST_NEWS:
            excluded = source_records[
                reference.MAX_LATEST_NEWS
            ]
            self.assertNotIn(
                f'href="{reference._h(excluded["url"])}"',
                card,
            )

        period = news["candidate_visibility"]["current_period"]

        for item in self.published["media"]["latest_coverage"]:
            self.assertLessEqual(
                period["start_date"],
                item["published_at"][:10],
            )
            self.assertLessEqual(
                item["published_at"][:10],
                period["end_date"],
            )

    def test_actualite_events_prioritize_upcoming_then_recent(self):
        upcoming = self.published["events"]["upcoming"]
        recent = self.published["events"]["recent"]
        selected_upcoming = upcoming[:5]
        selected_recent = recent[: 5 - len(selected_upcoming)]
        expected = selected_upcoming + selected_recent
        card = self._actualite_card("candidate-actualite-events")
        self.assertIn("<h3>ÉVÉNEMENTS</h3>", card)
        self.assertLessEqual(len(expected), 5)
        self.assertEqual(card.count('class="candidate-event-item"'), len(expected))
        meta = []
        if selected_upcoming:
            meta.append(f"{len(selected_upcoming)} à venir")
        if selected_recent:
            count = len(selected_recent)
            meta.append(
                f"{count} récent" + ("" if count == 1 else "s")
            )
        self.assertIn(" · ".join(meta), card)
        positions = []
        for item in expected:
            escaped_title = html_module.escape(item["title"], quote=True)
            self.assertIn(escaped_title, card)
            positions.append(card.index(escaped_title))
            source = item.get("source")
            if source:
                self.assertIn(
                    f'href="{html_module.escape(source["url"], quote=True)}"',
                    card,
                )
        self.assertEqual(positions, sorted(positions))

        full_events = self._section_html("events", "related-candidates")
        self.assertEqual(
            full_events.count('class="candidate-event-item"'),
            len(upcoming) + len(recent),
        )
        for item in upcoming + recent:
            self.assertIn(html_module.escape(item["title"], quote=True), full_events)

    def test_events_viewport_has_one_authoritative_geometry_contract(self):
        events_css = self.css[
            self.css.index("/* === EVENTS VIEWPORT CONTRACT START ==="):
            self.css.index("/* === EVENTS VIEWPORT CONTRACT END ===")
        ]
        events_js = self.javascript[
            self.javascript.index("// === EVENTS VIEWPORT CONTRACT START ==="):
            self.javascript.index("// === EVENTS VIEWPORT CONTRACT END ===")
        ]

        for contract in (
            "height: var(--candidate-events-visible-height);",
            "overflow-y: scroll;",
            "overflow-x: hidden;",
            "scrollbar-gutter: stable;",
            "scrollbar-width: thin;",
            "align-content: start;",
        ):
            self.assertIn(contract, events_css)

        self.assertEqual(
            self.javascript.count("const initCandidateEventsViewport"),
            1,
        )
        self.assertIn("const recentList = lists[1];", events_js)
        self.assertIn("const thirdRect = recentItems[2].getBoundingClientRect();", events_js)
        self.assertIn("recentList.scrollTop + paddingBottom", events_js)
        self.assertIn('document.fonts.ready.then(syncGeometry)', events_js)
        self.assertIn('window.addEventListener("resize", syncGeometry', events_js)
        self.assertNotIn("ResizeObserver", events_js)
        self.assertLess(
            self.javascript.index("// === EVENTS VIEWPORT CONTRACT START ==="),
            self.javascript.index("// === FR27 SCRUTINY SCROLL PATCH START ==="),
        )

        for obsolete in (
            "EVENTS EQUAL THREE-ROW VIEWPORT",
            "candidate-events-third-gap",
            "initCandidateEventViewport",
            "naturalSparseHeight",
            "threeRowHeights",
            "285px",
            "max-height: 360px",
        ):
            self.assertNotIn(obsolete, self.css + self.javascript)

        full_events = self._section_html("events", "related-candidates")
        self.assertNotIn("data-archive-toggle", full_events)
        self.assertNotIn("Afficher plus", full_events)
        self.assertNotIn("Show more", full_events)

    def test_actualite_changes_keep_all_projected_records(self):
        changes = self.published["now"]["recent_changes"]
        card = self._actualite_card("candidate-recent-changes")
        self.assertEqual(
            changes,
            self.projection["now"]["recent_changes"],
        )
        self.assertIn(
            f"<span>{len(changes)} éléments</span>",
            card,
        )
        self.assertEqual(card.count('class="candidate-ledger-item"'), len(changes))
        positions = []
        for item in changes:
            escaped_headline = html_module.escape(item["headline"], quote=True)
            self.assertIn(escaped_headline, card)
            positions.append(card.index(escaped_headline))
        self.assertEqual(positions, sorted(positions))

    def test_actualite_preserves_projection_contract_and_public_vocabulary(self):
        self.assertEqual(
            self.published["now"]["latest_development"],
            self.projection["now"]["latest_development"],
        )
        self.assertEqual(
            self.published["media"]["latest_coverage"],
            self.projection["media"]["latest_coverage"],
        )
        self.assertEqual(self.published["events"], self.projection["events"])
        section = self._section_html("now", "polling")
        self.assertIn(
            "Derniers articles, événements et changements sourcés.",
            section,
        )
        self.assertNotIn("DERNIER DÉVELOPPEMENT", section)
        self.assertNotIn("PROCHAIN ÉVÉNEMENT", section)
        self.assertNotIn("DERNIER ÉVÉNEMENT", section)

    def test_media_projection_uses_exact_published_29_day_history(self):
        history = self.published["media"]["recent_history"]
        source_candidate = next(
            item
            for item in self.sources["candidate_visibility_history"]["candidates"]
            if item["candidate_id"] == reference.CANDIDATE_ID
        )
        self.assertEqual(history, source_candidate["campaign_attention"]["daily_series"])
        self.assertEqual(len(history), 29)
        self.assertIn("29 jours complets · UTC", self.html)

    def test_wikipedia_attention_is_not_presented_as_opinion(self):
        warning = (
            "Les pages vues Wikipédia mesurent la consultation de l’article. "
            "Elles ne mesurent ni soutien, ni sentiment, ni approbation, ni intention de vote."
        )
        self.assertIn(warning, self.html)
        self.assertEqual(self.published["attention"]["evidence_state"], "observed")
        self.assertEqual(len(self.published["attention"]["daily_series"]), 90)

    def test_scrutiny_preserves_by_and_about(self):
        def review(review_id, claim_text, claimant, relationship):
            return {
                "id": review_id,
                "review_url": f"https://example.org/reviews/{review_id}",
                "publisher_name": "Fixture publisher",
                "review_date": "2025-12-03",
                "claim_text": claim_text,
                "claimant": claimant,
                "rating": "Fixture rating",
                "candidate_associations": [
                    {"candidate_id": "marine-le-pen", "relationship": relationship}
                ],
            }

        by_claim = "Fixture claim by the candidate"
        about_claim = "Fixture claim mentioning the candidate"
        other_speaker = "Camille Martin"
        sources = {
            **self.sources,
            "claims_under_scrutiny": {
                **self.sources["claims_under_scrutiny"],
                "reviews": [
                    review("by-review", by_claim, "Marine Le Pen", "by"),
                    review("about-review", about_claim, other_speaker, "about"),
                ],
            },
        }
        projection = reference.build_projection(sources, ROOT, _sources_validated=True)
        self.assertDictEqual(
            {
                item["id"]: (item["relationship"], item["claimant"])
                for item in projection["accountability"]["reviews"]
            },
            {
                "by-review": ("by", "Marine Le Pen"),
                "about-review": ("about", other_speaker),
            },
        )

        hud = reference.derive_hud_metrics(sources)
        for lang, by_label, about_label in (
            ("fr", "PAR", "À PROPOS"),
            ("en", "BY", "ABOUT"),
        ):
            with self.subTest(lang=lang):
                document = html.fromstring(
                    reference.render_html(projection, hud, lang=lang).decode("utf-8")
                )
                for claim, label in ((by_claim, by_label), (about_claim, about_label)):
                    labels = document.xpath(
                        '//*[@id="scrutiny"]//article[@class="candidate-review-item"][h4=$claim]'
                        '/div[contains(@class, "candidate-review-tag")]/text()',
                        claim=claim,
                    )
                    self.assertEqual(labels, [label], claim)

        self.assertIn(
            "affirmation attribuée à Marine Le Pen",
            self.html,
        )
        self.assertIn(
            (
                "Marine Le Pen est mentionnée ; l’affirmation est "
                "attribuée à une autre personne"
            ),
            self.html,
        )

    def test_all_active_candidates_have_valid_projection_shapes(self):
        active = reference.active_candidate_records(
            self.sources["candidate_candidacy_status"]
        )

        original_validate_sources = reference.validate_sources
        reference.validate_sources = lambda *_args, **_kwargs: None

        try:
            projected = [
                reference.build_projection(
                    self.sources,
                    ROOT,
                    candidate_id=candidate["candidate_id"],
                )
                for candidate in active
            ]
        finally:
            reference.validate_sources = original_validate_sources

        self.assertEqual(len(projected), len(active))

        self.assertEqual(
            {payload["candidate_id"] for payload in projected},
            {candidate["candidate_id"] for candidate in active},
        )

        for payload in projected:
            reference.validate_projection(
                payload,
                candidate_id=payload["candidate_id"],
            )

            portrait_paths = [
                payload["candidate"].get("portrait_path")
            ]
            portrait_paths.extend(
                candidate.get("portrait_path")
                for candidate in payload["related_candidates"]
            )
            portrait_paths.extend(
                matchup.get("opponent_portrait_path")
                for matchup in payload["polling"]["tested_runoffs"]
            )

            for portrait_path in portrait_paths:
                if portrait_path is None:
                    continue
                self.assertTrue(
                    (ROOT / portrait_path.lstrip("/")).is_file(),
                    portrait_path,
                )

            if (
                payload["polling"]["current"]["evidence_state"]
                == "not_observed"
            ):
                self.assertIsNone(
                    payload["polling"]["current"]["pollster"]
                )
                self.assertIsNone(
                    payload["polling"]["current"]["fieldwork_start"]
                )
                self.assertEqual(
                    payload["polling"]["current"]["source_urls"],
                    [],
                )

    def test_runoff_projection_filters_current_opponents_and_uses_canonical_portraits(self):
        raw_runoffs = self.sources["second_round_polls"]
        raw_before = json.dumps(
            raw_runoffs,
            ensure_ascii=False,
            sort_keys=True,
        )

        registry = self.sources["candidate_candidacy_status"]
        aliases = reference.candidate_registry_by_alias(registry)
        eligible_ids = {row["candidate_id"] for row in reference.active_candidate_records(registry)}
        expected_opponents = set()
        for event in raw_runoffs["events"]:
            candidate_ids = {
                aliases[key]["candidate_id"]
                for entry in event["candidates"]
                if (key := reference.normalized_candidate_key(entry["name"])) in aliases
            }
            if len(candidate_ids) == 2 and "edouard-philippe" in candidate_ids:
                expected_opponents.update((candidate_ids - {"edouard-philippe"}) & eligible_ids)

        philippe = reference.build_projection(
            self.sources,
            ROOT,
            candidate_id="edouard-philippe",
        )

        # Projection must never mutate the raw polling corpus.
        self.assertEqual(
            json.dumps(
                raw_runoffs,
                ensure_ascii=False,
                sort_keys=True,
            ),
            raw_before,
        )

        matchups = philippe["polling"]["tested_runoffs"]
        by_id = {
            matchup["opponent_id"]: matchup
            for matchup in matchups
        }

        self.assertEqual(set(by_id), expected_opponents)

        for matchup in matchups:
            expected_portrait = (
                reference._projection_portrait_path(
                    matchup["opponent"],
                    ROOT,
                )
            )
            self.assertEqual(
                matchup["opponent_portrait_path"],
                expected_portrait,
            )

            if expected_portrait is not None:
                self.assertTrue(
                    (
                        ROOT
                        / expected_portrait.lstrip("/")
                    ).is_file()
                )

        hud = reference.derive_hud_metrics(
            self.sources
        )
        rendered_fr = reference.render_html(
            philippe,
            hud,
            lang="fr",
        ).decode("utf-8")
        rendered_en = reference.render_html(
            philippe,
            hud,
            lang="en",
        ).decode("utf-8")

        opponent_pattern = re.compile(
            r'<section class="candidate-runoff-group" '
            r'data-opponent-id="([^"]+)">'
        )

        fr_ids = opponent_pattern.findall(
            rendered_fr
        )
        en_ids = opponent_pattern.findall(
            rendered_en
        )

        self.assertEqual(
            fr_ids,
            en_ids,
        )
        self.assertEqual(
            fr_ids,
            [
                matchup["opponent_id"]
                for matchup in matchups
            ],
        )

        visible_count = sum(
            len(matchup["observations"])
            for matchup in matchups
        )
        opponent_count = len(matchups)

        expected_header = (
            f"{opponent_count} adversaire"
            f'{"s" if opponent_count != 1 else ""}'
            f" · {visible_count} observation"
            f'{"s" if visible_count != 1 else ""} affichée'
            f'{"s" if visible_count != 1 else ""}'
        )

        self.assertIn(
            expected_header,
            rendered_fr,
        )

    def test_dossier_runoff_eligibility_transition_preserves_source_observation(self):
        registry = {
            "candidates": [
                {"candidate_id": "alice-test", "candidate_name": "Alice Test"},
                {"candidate_id": "bruno-test", "candidate_name": "Bruno Test"},
            ]
        }
        event = {
            "event_id": "fixture-poll", "pollster": "Fixture Pollster",
            "fieldwork_start": "2026-06-01", "fieldwork_end": "2026-06-02",
            "sample_size": 1000, "source_url": "https://example.com/fixture",
            "candidates": [{"name": "Alice Test", "score": 48}, {"name": "Bruno Test", "score": 52}],
        }
        for active, expected in (({"alice-test", "bruno-test"}, ["bruno-test"]),
                                 ({"alice-test"}, []),
                                 ({"alice-test", "bruno-test"}, ["bruno-test"])):
            projected = reference._runoff_projection(
                [event], candidate_id="alice-test", candidacy_payload=registry,
                active_candidate_ids=active, root=ROOT,
            )
            self.assertEqual([row["opponent_id"] for row in projected], expected)
            if expected:
                self.assertEqual(projected[0]["observations"][0]["source_url"], event["source_url"])
                self.assertEqual(projected[0]["observations"][0]["opponent_score"], 52)

    def test_generic_candidate_identity_helpers_preserve_reference_and_fallbacks(self):
        self.assertEqual(
            reference._candidate_status_label_fr(
                "declared",
                reference_candidate=True,
            ),
            "DÉCLARÉE",
        )

        self.assertEqual(
            reference._candidate_status_label_fr(
                "declared",
            ),
            "CANDIDATURE DÉCLARÉE",
        )

        self.assertEqual(
            reference._candidate_status_label_fr(
                "active_potential",
            ),
            "CANDIDATURE POTENTIELLE",
        )

        fallback = reference._candidate_portrait_html(
            {
                "candidate_name": "Example Candidate",
                "portrait_path": None,
            }
        )

        self.assertIn(
            "candidate-portrait-fallback",
            fallback,
        )
        self.assertIn(">EC<", fallback)
        self.assertNotIn("<img", fallback)

        portrait = reference._candidate_portrait_html(
            {
                "candidate_name": "Marine Le Pen",
                "portrait_path": "/assets/candidates/lepen.png",
            }
        )

        self.assertIn(
            'src="/assets/candidates/lepen.png"',
            portrait,
        )
        self.assertIn(
            "Portrait illustré de Marine Le Pen",
            portrait,
        )

    def test_all_active_status_labels_keep_their_bilingual_rendering(self):
        projection = reference.build_projection(
            self.sources, ROOT, candidate_id="edouard-philippe",
            _sources_validated=True,
        )
        hud = reference.derive_hud_metrics(self.sources)
        for status, french, english in (
            ("declared", "CANDIDATURE DÉCLARÉE", "DECLARED CANDIDACY"),
            ("party_selected", "CANDIDATURE SÉLECTIONNÉE PAR UN PARTI", "PARTY-SELECTED CANDIDACY"),
            ("primary_contender", "CANDIDATURE EN SÉLECTION", "CANDIDACY IN SELECTION"),
            ("active_potential", "CANDIDATURE POTENTIELLE", "POTENTIAL CANDIDACY"),
            ("conditional", "CANDIDATURE CONDITIONNELLE", "CONDITIONAL CANDIDACY"),
        ):
            with self.subTest(status=status):
                self.assertEqual(reference._candidate_status_label_fr(status), french)
                payload = copy.deepcopy(projection)
                payload["candidate"]["status"] = status
                for language, label in (("fr", french), ("en", english)):
                    document = reference.render_html(payload, hud, lang=language).decode("utf-8")
                    self.assertIn(f'<span class="candidate-status">{label}</span>', document)

    def test_not_observed_poll_and_campaign_agenda_render_without_null_assumptions(self):
        original_validate_sources = reference.validate_sources
        reference.validate_sources = lambda *_args, **_kwargs: None

        try:
            active_signals = [
                candidate
                for candidate in self.sources["candidate_signals"]["candidates"]
                if candidate["candidacy"]["active_field_eligible"]
            ]
            poll_empty = next(
                candidate
                for candidate in active_signals
                if candidate["polling"]["evidence_state"] == "not_observed"
            )
            poll_payload = reference.build_projection(
                self.sources,
                ROOT,
                candidate_id=poll_empty["candidate_id"],
            )

            self.assertEqual(
                poll_payload["polling"]["current"]["evidence_state"],
                "not_observed",
            )

            poll_fr = reference.render_html(
                poll_payload,
                reference.derive_hud_metrics(self.sources),
                lang="fr",
            ).decode("utf-8")

            poll_en = reference.render_html(
                poll_payload,
                reference.derive_hud_metrics(self.sources),
                lang="en",
            ).decode("utf-8")

            self.assertIn(
                "Non observé dans la dernière vague",
                poll_fr,
            )

            self.assertIn(
                "Not observed in the latest wave",
                poll_en,
            )

            agenda_empty = next(
                candidate
                for candidate in active_signals
                if candidate["agenda_profile"]["association_count"] == 0
            )
            agenda_payload = reference.build_projection(
                self.sources,
                ROOT,
                candidate_id=agenda_empty["candidate_id"],
            )

            topic_ids = {
                topic["id"]
                for topic in agenda_payload["agenda"]["current"]["topics"]
            }

            self.assertIn(
                "candidacies_endorsements",
                topic_ids,
            )

            self.assertEqual(
                reference._candidate_topic_label_fr(
                    {"id": "candidacies_endorsements"}
                ),
                "CANDIDATURES & SOUTIENS",
            )

            agenda_fr = reference.render_html(
                agenda_payload,
                reference.derive_hud_metrics(self.sources),
                lang="fr",
            ).decode("utf-8")

            self.assertIn(
                "Aucune activité thématique observée",
                agenda_fr,
            )

        finally:
            reference.validate_sources = original_validate_sources

    def test_not_observed_media_uses_explicit_empty_states_and_keeps_history(self):
        original_validate_sources = reference.validate_sources
        reference.validate_sources = lambda *_args, **_kwargs: None

        try:
            source_candidate = next(
                candidate
                for candidate in self.sources["candidate_signals"]["candidates"]
                if candidate["candidacy"]["active_field_eligible"]
                and candidate["campaign_attention"]["evidence_state"]
                == "not_observed"
            )
            payload = reference.build_projection(
                self.sources,
                ROOT,
                candidate_id=source_candidate["candidate_id"],
            )

            self.assertEqual(
                payload["media"]["summary"]["evidence_state"],
                "not_observed",
            )

            source_history = next(
                candidate["campaign_attention"]["daily_series"]
                for candidate in self.sources[
                    "candidate_visibility_history"
                ]["candidates"]
                if candidate["candidate_id"]
                == source_candidate["candidate_id"]
            )
            self.assertEqual(
                payload["media"]["recent_history"],
                source_history,
            )

            hud = reference.derive_hud_metrics(
                self.sources
            )

            rendered_fr = reference.render_html(
                payload,
                hud,
                lang="fr",
            ).decode("utf-8")

            rendered_en = reference.render_html(
                payload,
                hud,
                lang="en",
            ).decode("utf-8")

            for phrase in (
                "Non observé dans la fenêtre courante",
                "Structure de couverture indisponible",
                "Aucun éditeur observé",
                "Aucun groupe narratif observé",
                "Aucune couverture récente",
            ):
                self.assertIn(
                    phrase,
                    rendered_fr,
                )

            for phrase in (
                "Not observed in the current window",
                "Coverage structure unavailable",
                "No publisher observed",
                "No story cluster observed",
                "No recent coverage",
            ):
                self.assertIn(
                    phrase,
                    rendered_en,
                )

            self.assertIn(
                'data-chart="media-history"',
                rendered_fr,
            )

            self.assertIn(
                'data-chart="media-history"',
                rendered_en,
            )

        finally:
            reference.validate_sources = original_validate_sources

    def test_unavailable_wikipedia_attention_uses_explicit_bilingual_empty_states(self):
        original_validate_sources = reference.validate_sources
        reference.validate_sources = lambda *_args, **_kwargs: None

        try:
            hud = reference.derive_hud_metrics(
                self.sources
            )

            unavailable = reference.build_projection(
                self.sources,
                ROOT,
                candidate_id="benoit-mathieu",
            )

            self.assertEqual(
                unavailable["attention"]["evidence_state"],
                "unavailable_no_personal_article",
            )

            self.assertIsNone(
                unavailable["attention"]["wikipedia_article"],
            )

            self.assertEqual(
                unavailable["attention"]["daily_series"],
                [],
            )

            rendered_fr = reference.render_html(
                unavailable,
                hud,
                lang="fr",
            ).decode("utf-8")

            rendered_en = reference.render_html(
                unavailable,
                hud,
                lang="en",
            ).decode("utf-8")

            for phrase in (
                "Attention Wikipédia indisponible",
                "Historique indisponible",
                "aucune série",
            ):
                self.assertIn(
                    phrase,
                    rendered_fr,
                )

            for phrase in (
                "Wikipedia attention unavailable",
                "History unavailable",
                "no series",
            ):
                self.assertIn(
                    phrase,
                    rendered_en,
                )

            self.assertNotIn(
                'data-chart="attention-history"',
                rendered_fr,
            )

            self.assertNotIn(
                'data-chart="attention-history"',
                rendered_en,
            )

            observed = reference.build_projection(
                self.sources,
                ROOT,
                candidate_id="marine-le-pen",
            )

            observed_fr = reference.render_html(
                observed,
                hud,
                lang="fr",
            ).decode("utf-8")

            observed_en = reference.render_html(
                observed,
                hud,
                lang="en",
            ).decode("utf-8")

            self.assertIn(
                'data-chart="attention-history"',
                observed_fr,
            )

            self.assertIn(
                'data-chart="attention-history"',
                observed_en,
            )

            self.assertIn(
                "Ouvrir l’article Wikipédia",
                observed_fr,
            )

            self.assertIn(
                "Open Wikipedia article",
                observed_en,
            )

        finally:
            reference.validate_sources = original_validate_sources

    def test_zero_evidence_sections_use_bilingual_empty_states_without_empty_charts(self):
        # Reuse the page shell, but supply the evidence that drives each panel.
        sparse = copy.deepcopy(self.projection)
        polling = {
            "evidence_state": "not_observed",
            "range_min": None, "range_max": None, "hypothesis_count": None,
            "fieldwork_start": None, "fieldwork_end": None,
            "pollster": None, "sample_size": None, "source_urls": [],
        }
        sparse["dossier"]["polling"] = polling
        sparse["polling"] = {
            "current": polling,
            "first_round_history": {
                "evidence_state": "not_observed", "observation_count": 0,
                "period_start": None, "period_end": None, "observations": [],
            },
            "tested_runoffs": [],
        }
        sparse["accountability"].update(review_count=0, reviews=[])
        sparse["events"].update(upcoming=[], recent=[])
        sparse["now"]["next_or_recent_event"] = None

        topic = "rules_calendar"
        current = {
            "profile_mode": "campaign",
            "period_start": "2026-10-02", "period_end": "2026-10-31",
            "day_count": 30, "association_count": 0,
            "topics": [{"id": topic, "count": 0, "share": 0.0}],
        }
        sparse["agenda"] = {
            "current": current,
            "since_tracking": dict(current, period_start="2026-10-01", day_count=31),
            "evolution_topic_ids": [],
            "evolution": [
                {"date": f"2026-10-{day:02d}", "counts": {}} for day in range(1, 32)
            ],
        }

        historical = copy.deepcopy(sparse)
        agenda = historical["agenda"]
        # The sole association predates the 30-day window.
        agenda["since_tracking"].update(
            association_count=1, topics=[{"id": topic, "count": 1, "share": 1.0}],
        )
        agenda["evolution_topic_ids"] = [topic]
        for day in agenda["evolution"]:
            day["counts"] = {topic: int(day["date"] == "2026-10-01")}

        hud = reference.derive_hud_metrics(self.sources)
        messages = {
            "fr": (
                "Aucun historique de premier tour observé", "Aucun duel de second tour observé",
                "Aucune activité thématique observée", "Historique thématique indisponible",
                "Aucune vérification associée", "Aucun événement publié",
            ),
            "en": (
                "No first-round history observed", "No runoff observed",
                "No thematic activity observed", "Thematic history unavailable",
                "No associated review", "No published events",
            ),
        }
        for lang, (poll, runoff, theme, history, review, event) in messages.items():
            for has_history, projection in ((False, sparse), (True, historical)):
                with self.subTest(lang=lang, has_history=has_history):
                    document = reference.render_html(projection, hud, lang=lang)
                    page = html.fromstring(document.decode("utf-8"))
                    empty_titles = page.xpath('//*[@class="candidate-empty-state"]/strong/text()')
                    for title in (poll, runoff, review, event):
                        self.assertIn(title, empty_titles)
                    self.assertEqual(history in empty_titles, not has_history)

                    for section, empty in (("current", True), ("cumulative", not has_history)):
                        panel, = page.find_class(f"candidate-agenda-profile-{section}")
                        self.assertEqual(theme in panel.text_content(), empty)

                    self.assertFalse(page.xpath('//*[@data-chart="poll-history"]'))
                    charts = page.xpath('//*[@data-chart="agenda-history"]')
                    self.assertEqual(len(charts), int(has_history))
                    visible = " ".join(page.xpath(
                        "//body//text()[not(ancestor::script or ancestor::style)]"
                    ))
                    self.assertNotRegex(visible, r"\b(?:None|null)\b")

    def test_related_profiles_use_declared_candidacy_rotation(self):
        candidate_id = "maya-fixture"
        later_ids = [f"zoe-fixture-{number}" for number in range(7)]
        fixture_order = [
            ("alice-fixture", "declared"),
            ("bruno-fixture", "declared"),
            (candidate_id, "declared"),
            ("nora-fixture", "primary_contender"),
            *((identifier, "declared") for identifier in later_ids),
        ]
        page_index = {"candidates": [
            {
                "candidate_id": identifier,
                "candidate_name": identifier.replace("-", " ").title(),
                "status": status,
                "routes": {"fr": f"/candidates/{identifier}/", "en": f"/en/candidates/{identifier}/"},
            }
            for identifier, status in fixture_order
        ]}
        with patch.object(reference, "project_candidate_page_index", return_value=page_index):
            related = reference._related_candidate_projection({}, candidate_id, ROOT)

        self.assertEqual([item["candidate_id"] for item in related], [*later_ids, "alice-fixture"])
        self.assertTrue(all(item["status"] == "declared" for item in related))

        projection = {**self.projection, "related_candidates": related}
        hud = reference.derive_hud_metrics(self.sources)
        for lang, title, prefix, link_label in (
            ("fr", "AUTRES CANDIDATURES DÉCLARÉES", "", "VOIR TOUS LES CANDIDATS →"),
            ("en", "OTHER DECLARED CANDIDATES", "/en", "VIEW ALL CANDIDATES →"),
        ):
            with self.subTest(lang=lang):
                rendered = reference.render_html(projection, hud, lang=lang).decode("utf-8")
                self.assertIn(f'<h2 id="related-candidates-title">{title}</h2>', rendered)
                self.assertIn(f'href="{prefix}/candidates/">{link_label}', rendered)
                self.assertIn('id="related-candidates"', rendered)
                self.assertNotIn("candidate-related-status", rendered)
                self.assertNotIn('id="sources"', rendered)
                for item in related:
                    self.assertIn(f'href="{item["routes"][lang]}"', rendered)
                if lang == "fr":
                    self.assertIn("POURSUIVRE L’EXPLORATION", rendered)

        non_declared_fr = reference._render_related_candidates(related, "primary_contender")
        self.assertIn('<h2 id="related-candidates-title">CANDIDATURES DÉCLARÉES</h2>', non_declared_fr)

        english_parser = reference._CandidateEnglishHTMLParser()
        english_parser.feed(non_declared_fr)
        english_parser.close()
        self.assertIn('<h2 id="related-candidates-title">DECLARED CANDIDATES</h2>', "".join(english_parser.parts))
        self.assertIn(".candidate-related-grid", self.css)

    def test_polling_runoff_methodology_is_tooltip_only_and_wide_chart_is_compact(self):
        polling_section = self._section_html(
            "polling",
            "media",
        )

        self.assertIn(
            'id="runoff-history-note"',
            polling_section,
        )
        self.assertIn(
            (
                "Pour chaque duel, France 2027 Signal Lab affiche "
                "au maximum les trois observations les plus récentes"
            ),
            polling_section,
        )
        self.assertNotIn(
            (
                "Uniquement les configurations effectivement "
                "testées et publiées. Aucune moyenne n’est calculée."
            ),
            polling_section,
        )

        self.assertIn(
            (
                ".candidate-page .candidate-runoff-panel-head "
                ".candidate-panel-info-wrap"
            ),
            self.css,
        )
        self.assertIn(
            "left: -12px;",
            self.css,
        )
        self.assertIn(
            "@media (min-width: 1350px)",
            self.css,
        )
        self.assertIn(
            "min-height: 170px;",
            self.css,
        )
        self.assertIn(
            "height: 170px;",
            self.css,
        )

    def test_projection_is_bounded(self):
        payload = self.published
        bounds = payload["bounds"]
        self.assertLessEqual(len(payload["now"]["recent_changes"]), bounds["recent_changes"])
        self.assertLessEqual(len(payload["polling"]["tested_runoffs"]), bounds["runoff_matchups"])
        self.assertTrue(
            all(
                len(matchup["observations"]) <= bounds["runoff_events_per_matchup"]
                for matchup in payload["polling"]["tested_runoffs"]
            )
        )
        self.assertLessEqual(len(payload["media"]["top_publishers"]), bounds["top_publishers"])
        self.assertLessEqual(len(payload["media"]["top_story_clusters"]), bounds["story_clusters"])
        self.assertLessEqual(len(payload["media"]["latest_coverage"]), bounds["latest_coverage"])
        self.assertLessEqual(len(payload["accountability"]["reviews"]), bounds["scrutiny_reviews"])
        # Full polling and cumulative agenda histories retain source evidence.
        # On 2026-11-04 the valid projection reached 151,303 bytes; 200 kB
        # leaves ~32% growth headroom while keeping a fixed payload ceiling.
        max_projection_bytes = 200_000
        self.assertLess(DATA_PATH.stat().st_size, max_projection_bytes)
        # Also cover fresh source growth when the published file is stale.
        self.assertLess(
            len(reference.serialize_projection(self.projection)), max_projection_bytes
        )

    def test_browser_has_no_runtime_news_wire_dependency(self):
        browser_sources = self.html + self.javascript + self.css + self.shell_css
        self.assertNotIn("news_wire.json", browser_sources)
        self.assertNotIn("polls.json", browser_sources)
        self.assertNotIn("candidate_signals.json", browser_sources)
        self.assertIn('"data_url":"/candidates/marine-le-pen/data.json"', self.html)

    def test_semantic_html_contains_frozen_structure_without_javascript(self):
        expected_order = [
            'class="candidate-masthead"',
            'class="candidate-breadcrumb"',
            'class="candidate-dossier"',
            'class="candidate-local-nav"',
            'id="now"',
            'id="polling"',
            'id="media"',
            'id="agenda"',
            'id="scrutiny"',
            'id="attention"',
            'id="events"',
            'id="related-candidates"',
            'id="candidate-app-hud"',
        ]
        offsets = [self.html.index(token) for token in expected_order]
        self.assertEqual(offsets, sorted(offsets))
        for text in (
            "Marine Le Pen",
            "DÉCLARÉE",
            "DERNIÈRES ACTUALITÉS",
            "DERNIÈRE VAGUE",
            "MEDIA PULSE",
            "STATUT DE CANDIDATURE",
            "POURSUIVRE L’EXPLORATION",
            "AUTRES CANDIDATURES DÉCLARÉES",
        ):
            self.assertIn(text, self.html)
        self.assertIn("<h1 id=\"candidate-name\">Marine Le Pen</h1>", self.html)

    def test_dossier_description_is_an_accessible_localized_name_tooltip(self):
        note_fr = (
            "Synthèse descriptive des données publiées par France 2027 Signal Lab. "
            "Aucune moyenne · aucune prévision · aucun conseil de vote."
        )
        note_en = (
            "Descriptive summary of data published by France 2027 Signal Lab. "
            "No average · no forecast · no voting advice."
        )
        rendered_en = reference.render_html(
            self.projection,
            reference.derive_hud_metrics(self.sources),
            lang="en",
        ).decode("utf-8")

        for document, note, label in (
            (self.html, note_fr, "Informations sur ce dossier"),
            (rendered_en, note_en, "Information about this dossier"),
        ):
            self.assertIn('<div class="candidate-name-row">', document)
            self.assertIn('<h1 id="candidate-name">Marine Le Pen</h1>', document)
            self.assertIn(
                f'aria-label="{label}" aria-describedby="candidate-dossier-note"',
                document,
            )
            self.assertIn(
                '<span class="candidate-section-tooltip" '
                'id="candidate-dossier-note" role="tooltip">'
                + note
                + "</span>",
                document,
            )
            self.assertNotIn(f"<p>{note}</p>", document)

        self.assertNotIn(".candidate-dossier-copy > p", self.css)

    def test_candidate_application_hud_structure_and_runtime_poll_placeholder(self):
        self.assertNotIn('class="candidate-footer"', self.html)
        self.assertEqual(self.html.count('id="candidate-app-hud"'), 1)
        self.assertEqual(self.html.count('class="fr27-app-hud"'), 1)

        metrics = reference.derive_hud_metrics(self.sources)
        self.assertIn(
            f'id="fr27-hud-domains-value">{metrics["domains"]}</strong>',
            self.html,
        )
        self.assertIn(
            'id="fr27-hud-polls-value">—</strong>',
            self.html,
        )
        self.assertNotIn("fr27-hud-metric-loading", self.html)

        for token in (
            'id="fr27-hud-paris-zone"',
            'id="fr27-hud-paris-time"',
            'id="fr27-hud-paris-date"',
            'id="fr27-hud-countdown-days"',
            'datetime="2027-04-18"',
            'id="fr27-hud-domains-value"',
            'id="fr27-hud-polls-value"',
            'href="https://france2027.app/"',
            '>TABLEAU DE BORD<',
            '>OUVRIR LE MONITEUR ↗<',
            'class="fr27-hud-command github"',
            'id="fr27-hud-email-toggle"',
            'id="fr27-hud-share"',
            'id="fr27-hud-info-toggle"',
            'id="fr27-app-hud-toggle"',
            'data-expanded="true"',
            'aria-expanded="true"',
            'aria-controls="fr27-app-hud-surface"',
            'aria-hidden="false"',
        ):
            self.assertIn(token, self.html)

    def test_static_hud_domain_metric_follows_dashboard_contract(self):
        manifest_value = self.sources["publication_manifest"]["source_network"][
            "approved_publisher_domains"
        ]
        metrics = reference.derive_hud_metrics(self.sources)
        self.assertEqual(metrics["domains"], manifest_value)
        self.assertNotIn("poll_packages", metrics)
        self.assertNotIn("hud", self.published)

    def test_hud_controller_preserves_production_interaction_contract(self):
        controller = self.hud_javascript
        for token in (
            "const initClocks",
            "const initApplicationHud",
            "const initStandaloneShell",
            'toggle.addEventListener("click"',
            'event.key !== "Escape"',
            "syncHudGeometry",
            "getBoundingClientRect",
            'window.addEventListener("resize"',
            '"ResizeObserver" in window',
            'new ResizeObserver(syncHudGeometry)',
            'timeZone: "Europe/Paris"',
            "refreshParisClock",
            'content.setAttribute("aria-hidden"',
            '"inert" in content',
            "fr27-app-hud-collapsed",
            'fetch("/poll_pages_manifest.json"',
            "metrics.wave_count",
            "hudPollsValue.textContent = formatInteger(metrics.wave_count)",
        ):
            self.assertIn(token, controller)
        self.assertIn("refreshCountdown", controller)
        self.assertNotIn("poll_packages", controller)
        self.assertNotIn("polls.json", controller)
        self.assertNotIn("initApplicationHud", self.javascript)

    def test_hud_css_is_namespaced_and_legacy_footer_rules_are_removed(self):
        combined = self.css + self.shell_css
        self.assertIn("FR27 APPLICATION HUD — CANDIDATE-PAGE TRANSPLANT", self.css)
        self.assertIn(".candidate-page #candidate-app-hud.fr27-app-hud", self.css)
        self.assertNotIn(".candidate-footer", combined)

    def test_public_vocabulary_excludes_internal_prototype_terms(self):
        prohibited = (
            "DOSSIER CANDIDATE",
            "ÉVIDENCE SONDAGE",
            "ÉVIDENCE ACTUELLE",
            "RESPONSABILITÉ",
            "PREUVE DE CANDIDATURE",
            "Ouvrir la preuve",
            "FRAÎCHEUR DES PREUVES",
            "PROCHAIN / RÉCENT ÉVÉNEMENT",
            "CHANGEMENTS RÉCENTS",
            "archive bornée",
            "archives bornées",
            "paquet de sondage",
            "identifiant canonique",
            "data.json",
            "News Wire",
            "Projection fixe",
            "Projection candidate",
        )
        for term in prohibited:
            self.assertNotIn(term, self.visible_text)

    def test_mobile_local_navigation_selector_is_progressive_enhancement(self):
        root = Path(__file__).resolve().parent
        css = (root / "assets" / "candidate-page.css").read_text(
            encoding="utf-8"
        )
        js = (root / "assets" / "candidate-page.js").read_text(
            encoding="utf-8"
        )

        self.assertIn("candidate-local-nav-mobile", css)
        self.assertIn(
            "@media (max-width: 759.98px)",
            css,
        )
        self.assertIn(
            ".candidate-local-nav.has-mobile-selector > a",
            css,
        )

        self.assertIn(
            'mobileControl.className = "candidate-local-nav-mobile"',
            js,
        )
        self.assertIn(
            'mobileSelect.className = "candidate-local-nav-mobile-select"',
            js,
        )
        self.assertIn(
            'mobileSelect.value = activeHref',
            js,
        )
        self.assertIn(
            'nav.classList.add("has-mobile-selector")',
            js,
        )

    def test_javascript_only_enhances_existing_html(self):
        self.assertNotIn("document.body.innerHTML", self.javascript)
        self.assertNotIn("document.documentElement.innerHTML", self.javascript)
        self.assertIn("renderCharts(await loadProjection())", self.javascript)
        self.assertIn("semantic HTML remains active", self.javascript)

    def test_css_has_one_namespace_and_three_geometry_regimes(self):
        hud_start = self.css.index("/* ================================================================", self.css.index("FR27 APPLICATION HUD") - 100)
        hud_end_marker = "/* === END FR27 UNIVERSAL HUD MICRO-POLISH LOCK === */"
        hud_end = self.css.index(hud_end_marker) + len(hud_end_marker)
        non_hud_css = self.css[:hud_start] + self.css[hud_end:] + self.shell_css
        selector_lines = [
            line.strip()
            for line in non_hud_css.splitlines()
            if line.strip().endswith("{") and not line.lstrip().startswith("@")
        ]
        self.assertTrue(selector_lines)
        for line in selector_lines:
            self.assertTrue(
                line.startswith(".candidate-page") or line.startswith("from") or line.startswith("to"),
                line,
            )
        self.assertIn("@media (min-width: 760px) and (max-width: 1349.98px)", self.css)
        self.assertIn("@media (max-width: 759.98px)", self.css)
        self.assertIn("grid-template-columns: minmax(280px, 32fr) minmax(0, 68fr)", self.css)
        self.assertIn("grid-template-columns: minmax(0, 65fr) minmax(300px, 35fr)", self.css)
        self.assertIn("position: sticky", self.css)
        self.assertIn("scroll-margin-top", self.css)




class CandidateBilingualReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import re

        cls.re = re
        cls.sources = reference.load_sources(ROOT)
        reference.validate_sources(cls.sources, ROOT)
        cls.projection = reference.build_projection(cls.sources, ROOT)
        cls.hud_metrics = reference.derive_hud_metrics(cls.sources)

        cls.fr = reference.render_html(
            cls.projection,
            cls.hud_metrics,
            lang="fr",
        ).decode("utf-8")
        cls.en = reference.render_html(
            cls.projection,
            cls.hud_metrics,
            lang="en",
        ).decode("utf-8")

    def test_both_language_outputs_are_generated(self):
        self.assertTrue(
            (ROOT / "candidates" / "marine-le-pen" / "index.html").exists()
        )
        self.assertTrue(
            (ROOT / "en" / "candidates" / "marine-le-pen" / "index.html").exists()
        )

    def test_events_structure_order_counts_and_sources_are_bilingual_peers(self):
        def section(document):
            match = self.re.search(
                r'<section class="candidate-section" id="events".*?'
                r'(?=<section class="candidate-section candidate-related")',
                document,
                flags=self.re.DOTALL,
            )
            self.assertIsNotNone(match)
            return match.group(0)

        def event_contract(document):
            result = []
            for item in self.re.findall(
                r'<article class="candidate-event-item">.*?</article>',
                section(document),
                flags=self.re.DOTALL,
            ):
                result.append(
                    (
                        self.re.search(r'<time datetime="([^"]+)"', item).group(1),
                        self.re.search(r'<h4(?: lang="fr")?>(.*?)</h4>', item).group(1),
                        self.re.search(r'<a class="candidate-source-link" href="([^"]+)"', item).group(1),
                    )
                )
            return result

        fr_events = section(self.fr)
        en_events = section(self.en)
        self.assertEqual(
            self.re.findall(r'<(/?)([a-z0-9]+)(?:\s+[^>]*)?>', fr_events),
            self.re.findall(r'<(/?)([a-z0-9]+)(?:\s+[^>]*)?>', en_events),
        )
        self.assertEqual(
            self.re.findall(r'class="([^"]+)"', fr_events),
            self.re.findall(r'class="([^"]+)"', en_events),
        )
        self.assertEqual(event_contract(self.fr), event_contract(self.en))
        self.assertEqual(
            fr_events.count('class="candidate-panel-body candidate-event-list"'),
            2,
        )
        self.assertEqual(
            en_events.count('class="candidate-panel-body candidate-event-list"'),
            2,
        )
        self.assertEqual(
            fr_events.count('class="candidate-event-item"'),
            len(self.projection["events"]["upcoming"])
            + len(self.projection["events"]["recent"]),
        )
        for document in (fr_events, en_events):
            self.assertNotIn("data-archive-toggle", document)
            self.assertNotIn("Afficher plus", document)
            self.assertNotIn("Show more", document)

    def test_candidate_breadcrumb_links_to_language_hub(self):
        self.assertIn(
            '<a href="/candidates/">CANDIDATS</a>',
            self.fr,
        )
        self.assertIn(
            '<a href="/en/candidates/">CANDIDATES</a>',
            self.en,
        )

        self.assertNotIn(
            'href="/#candidates"',
            self.fr,
        )
        self.assertNotIn(
            'href="/#candidates"',
            self.en,
        )

    def test_document_language_contract(self):
        self.assertIn('<html lang="fr"', self.fr)
        self.assertIn('<html lang="en"', self.en)

    def test_canonical_and_reciprocal_hreflang_contract(self):
        self.assertIn(
            '<link rel="canonical" href="https://france2027.app/candidates/marine-le-pen/">',
            self.fr,
        )
        self.assertIn(
            '<link rel="canonical" href="https://france2027.app/en/candidates/marine-le-pen/">',
            self.en,
        )

        for document in (self.fr, self.en):
            self.assertIn(
                'hreflang="fr" href="https://france2027.app/candidates/marine-le-pen/"',
                document,
            )
            self.assertIn(
                'hreflang="en" href="https://france2027.app/en/candidates/marine-le-pen/"',
                document,
            )
            self.assertIn(
                'hreflang="x-default" href="https://france2027.app/candidates/marine-le-pen/"',
                document,
            )

    def test_language_toggle_opens_candidate_peer_at_top(self):
        self.assertIn(
            'data-candidate-peer-base="/en/candidates/marine-le-pen/"',
            self.fr,
        )
        self.assertIn(
            'data-candidate-peer-base="/candidates/marine-le-pen/"',
            self.en,
        )
        self.assertIn('aria-current="page">FR</a>', self.fr)
        self.assertIn('aria-current="page">EN</a>', self.en)

        javascript = Path("assets/candidate-page.js").read_text(
            encoding="utf-8"
        )

        start = javascript.index(
            "const initCandidateLanguageToggle"
        )
        end = javascript.index(
            "const init = async",
            start,
        )
        toggle = javascript[start:end]

        self.assertIn(
            'peer.setAttribute("href", base);',
            toggle,
        )
        self.assertNotIn(
            "window.location.hash",
            toggle,
        )
        self.assertNotIn(
            "${base}${hash}",
            toggle,
        )

    def assert_projected_portrait(self, elements, path):
        self.assertEqual(len(elements), 1)
        portrait = elements[0]
        images = [portrait] if portrait.tag == "img" else portrait.findall(".//img")
        if path is None:
            self.assertEqual(images, [])
            self.assertTrue(portrait.text_content().strip())
            return

        self.assertTrue(path.startswith("/assets/candidates/"), path)
        self.assertTrue((ROOT / path.removeprefix("/")).is_file(), path)
        self.assertEqual([image.get("src") for image in images], [path])

    def assert_candidate_portraits(self, projection, document, lang):
        self.assertNotIn("../../assets/candidates/", document)
        page = html.fromstring(document)
        for src in page.xpath("//img/@src"):
            if "assets/candidates/" in src:
                self.assertTrue(src.startswith("/assets/candidates/"), src)

        with self.subTest(lang=lang, candidate=projection["candidate_id"]):
            self.assert_projected_portrait(
                page.find_class("candidate-portrait"),
                projection["candidate"]["portrait_path"],
            )

        related_cards = page.find_class("candidate-related-card")
        for candidate in projection["related_candidates"]:
            route = candidate["routes"][lang]
            with self.subTest(lang=lang, related_candidate=route):
                cards = [card for card in related_cards if card.get("href") == route]
                self.assertEqual(len(cards), 1)
                self.assert_projected_portrait(
                    cards[0].find_class("candidate-related-portrait"),
                    candidate["portrait_path"],
                )

        runoff_groups = page.find_class("candidate-runoff-group")
        for matchup in projection["polling"]["tested_runoffs"]:
            opponent_id = matchup["opponent_id"]
            with self.subTest(lang=lang, runoff_opponent=opponent_id):
                groups = [
                    group for group in runoff_groups
                    if group.get("data-opponent-id") == opponent_id
                ]
                self.assertEqual(len(groups), 1)
                self.assert_projected_portrait(
                    groups[0].find_class("candidate-runoff-opponent-portrait"),
                    matchup["opponent_portrait_path"],
                )

    def test_nested_english_route_preserves_candidate_images_and_brand_mark(self):
        # Exercise both related-card portrait branches independently of the live selection.
        portrait_examples = (
            ("francois-ruffin", "François Ruffin", "/assets/candidates/ruffin.png"),
            ("example-candidate", "Example Candidate", None),
        )
        controlled_projection = {
            **self.projection,
            "related_candidates": [
                {
                    "candidate_id": candidate_id,
                    "candidate_name": name,
                    "status": "declared",
                    "routes": {
                        "fr": f"/candidates/{candidate_id}/",
                        "en": f"/en/candidates/{candidate_id}/",
                    },
                    "portrait_path": path,
                }
                for candidate_id, name, path in portrait_examples
            ],
        }
        for lang, document in (("fr", self.fr), ("en", self.en)):
            with self.subTest(projection="live"):
                self.assert_candidate_portraits(self.projection, document, lang)
            with self.subTest(projection="controlled"):
                rendered = reference.render_html(
                    controlled_projection, self.hud_metrics, lang=lang,
                ).decode("utf-8")
                self.assert_candidate_portraits(controlled_projection, rendered, lang)

        mark_pattern = re.compile(
            r'<button class="candidate-mark fr27-section-launcher-trigger"[^>]*>.*?(<svg\b.*?</svg>)',
            flags=re.DOTALL,
        )

        french_mark = mark_pattern.search(self.fr)
        english_mark = mark_pattern.search(self.en)

        self.assertIsNotNone(french_mark)
        self.assertIsNotNone(english_mark)

        self.assertEqual(
            french_mark.group(1),
            english_mark.group(1),
        )

        self.assertIn(
            'viewBox="0 0 32 32"',
            english_mark.group(0),
        )

        self.assertNotIn(
            'viewbox="0 0 32 32"',
            english_mark.group(0),
        )

        self.assertIn(
            'fill="#071522"/>',
            english_mark.group(0),
        )

    def test_candidate_slug_and_shared_data_contract_are_identical(self):
        for document in (self.fr, self.en):
            self.assertIn('data-page-candidate-id="marine-le-pen"', document)
            self.assertIn(
                '"data_url":"/candidates/marine-le-pen/data.json"',
                document,
            )

        self.assertFalse(
            (ROOT / "en" / "candidates" / "marine-le-pen" / "data.json").exists()
        )

    def test_both_languages_use_identical_shared_assets(self):
        shared = (
            "/assets/fr27-ui.css",
            "/assets/candidate-page-shell.css",
            "/assets/candidate-page.css",
            "/assets/fr27-ui.js",
            "/assets/candidate-page.js",
            "/assets/candidate-family-hud.js",
        )

        for asset in shared:
            self.assertIn(asset, self.fr)
            self.assertIn(asset, self.en)

        self.assertNotIn("candidate-page-en.css", self.en)
        self.assertNotIn("candidate-page-en.js", self.en)

    def test_english_fractional_poll_range_is_localized(self):
        self.assertEqual(
            reference._candidate_product_ui_en("31–33,5% · 5 hypothèses"),
            "31–33.5% · 5 hypotheses",
        )

    def test_english_poll_range_bounds_and_hypothesis_counts(self):
        for french, english in (
            ("31–33% · 5 hypothèses", "31–33% · 5 hypotheses"),
            ("30,5–30,5% · 1 hypothèse", "30.5–30.5% · 1 hypothesis"),
            ("30,5–31% · 2 hypothèses", "30.5–31% · 2 hypotheses"),
            ("31–33,5% · 5 hypothèses", "31–33.5% · 5 hypotheses"),
        ):
            with self.subTest(label=french):
                self.assertEqual(reference._candidate_product_ui_en(french), english)

    def test_decimal_localization_is_bounded_to_compositional_labels(self):
        for evidence in ("30,5–31%", "Le sondage indique 30,5%.",
                         "https://example.org/30,5", "30,5–31% · source"):
            with self.subTest(evidence=evidence):
                self.assertIsNone(reference._candidate_product_ui_en(evidence))

    def test_poll_range_localization_preserves_projection_and_french_render(self):
        projection = copy.deepcopy(self.projection)
        french = reference.render_html(projection, self.hud_metrics, lang="fr")
        english = reference.render_html(projection, self.hud_metrics, lang="en")
        self.assertEqual(projection, self.projection)
        self.assertEqual(french.decode("utf-8"), self.fr)
        self.assertEqual(english.decode("utf-8"), self.en)

    def test_english_generated_compositional_ui_is_localized(self):
        current_poll = self.projection["polling"]["current"]

        self.assertEqual(
            current_poll["evidence_state"],
            "reported",
        )

        poll_count = current_poll["hypothesis_count"]

        poll_line = (
            f'{current_poll["range_min"]}–'
            f'{current_poll["range_max"]}% · '
            f'{poll_count} '
            f'{"hypothesis" if poll_count == 1 else "hypotheses"}'
        )

        fieldwork_line = (
            f'{current_poll["pollster"]} · fieldwork from '
            f'{reference._candidate_date_en(reference._fr_date(current_poll["fieldwork_start"]))} '
            f'to {reference._candidate_date_en(reference._fr_date(current_poll["fieldwork_end"]))}'
        )
        upcoming = self.projection["events"]["upcoming"][:5]
        recent = self.projection["events"]["recent"][
            : 5 - len(upcoming)
        ]
        event_meta = []
        event_meta_fr = []
        if upcoming:
            event_meta.append(f"{len(upcoming)} upcoming")
            event_meta_fr.append(f"{len(upcoming)} à venir")
        if recent:
            event_meta.append(f"{len(recent)} recent")
            event_meta_fr.append(
                f"{len(recent)} récent"
                + ("" if len(recent) == 1 else "s")
            )

        agenda = self.projection["agenda"]
        current_topic = max(
            agenda["current"]["topics"],
            key=lambda topic: (topic["share"], topic["id"]),
        )
        cumulative_topic = max(
            agenda["since_tracking"]["topics"],
            key=lambda topic: (topic["share"], topic["id"]),
        )
        media_summary = self.projection["media"]["summary"]
        cumulative_associations = agenda["since_tracking"][
            "association_count"
        ]
        cumulative_days = agenda["since_tracking"]["day_count"]

        expected = (
            poll_line,
            fieldwork_line,
            "in the current 7-day window",
            " · ".join(event_meta),
            "Period: last 30 days",
            "Period: since tracking began",
            f'Profile share: {current_topic["share"] * 100:.1f}%',
            f'Associations: {current_topic["count"]}',
            (
                f'{cumulative_associations} '
                f'{"association" if cumulative_associations == 1 else "associations"} · '
                f'{cumulative_days} '
                f'{"day" if cumulative_days == 1 else "days"}'
            ),
            "FR27 sur X · @fr27signal",
            f'Profile share: {cumulative_topic["share"] * 100:.1f}%',
            f'Associations: {cumulative_topic["count"]}',
            f'{media_summary["share"] * 100:.1f}%',
        )

        for value in expected:
            self.assertIn(value, self.en)

        forbidden = (
            reference._hypothesis_text(poll_count),
            "terrain du",
            "sur la fenêtre courante de 7 jours",
            " · ".join(event_meta_fr),
            "Période : 30 derniers jours",
            "Période : depuis le début du suivi",
            "Part du profil :",
            "Associations :",
            (
                f'{cumulative_associations} '
                f'{"association" if cumulative_associations == 1 else "associations"} · '
                f'{cumulative_days} '
                f'{"jour" if cumulative_days == 1 else "jours"}'
            ),
            reference._percent(media_summary["share"]),
        )

        for value in forbidden:
            self.assertNotIn(value, self.en)

        # Source-language evidence and scrutiny vocabulary intentionally remain French.
        latest_news = self.projection["now"]["latest_news"]
        if latest_news:
            self.assertIn(latest_news[0]["headline"], self.en)
        else:
            self.assertIn("No recent coverage", self.en)

    def test_event_count_localization_across_calendar_transitions(self):
        events = [
            {
                "event_id": f"test-event-{day}",
                "candidate_ids": ["marine-le-pen"],
                "event_type": "meeting",
                "title": f"Réunion publique {day}",
                "scheduled_start": f"2026-11-{day:02d}",
                "time_precision": "date",
                "timezone": "Europe/Paris",
                "status": "scheduled",
                "evidence_status": "verified",
            }
            for day in range(1, 6)
        ]
        cases = (
            (5, 1, "5 à venir", "5 upcoming"),
            (5, 2, "4 à venir · 1 récent", "4 upcoming · 1 recent"),
            (5, 3, "3 à venir · 2 récents", "3 upcoming · 2 recent"),
            (5, 6, "5 récents", "5 recent"),
            (1, 2, "1 récent", "1 recent"),
        )
        for event_count, day, french, english in cases:
            with self.subTest(event_count=event_count, day=day):
                sources = {
                    **self.sources,
                    "campaign_events": {
                        "campaign_events": events[:event_count],
                        "institutional_milestones": [],
                        "event_watch": [],
                    },
                }
                with patch.object(
                    reference, "_event_reference_date", return_value=date(2026, 11, day),
                ):
                    projection = reference.build_projection(sources, ROOT, _sources_validated=True)

                for lang, heading, count in (
                    ("fr", "ÉVÉNEMENTS", french),
                    ("en", "EVENTS", english),
                ):
                    document = reference.render_html(
                        projection, self.hud_metrics, lang=lang,
                    ).decode("utf-8")
                    self.assertIn(
                        '<article class="candidate-panel candidate-actualite-events">'
                        f'<div class="candidate-panel-head"><h3>{heading}</h3><span>{count}</span>',
                        document,
                    )

    def test_english_route_has_no_remaining_compositional_locale_leaks(self):
        current_poll = self.projection["polling"]["current"]
        fieldwork_line = (
            f'{current_poll["pollster"]} · fieldwork from '
            f'{reference._candidate_date_en(reference._fr_date(current_poll["fieldwork_start"]))} '
            f'to {reference._candidate_date_en(reference._fr_date(current_poll["fieldwork_end"]))}'
        )
        history = self.projection["media"]["recent_history"]
        history_line = (
            "Published history from "
            f'{reference._candidate_date_en(reference._fr_date(history[0]["date"]))} '
            "to "
            f'{reference._candidate_date_en(reference._fr_date(history[-1]["date"]))}.'
        )
        expected = [
            fieldwork_line,
            '<span class="candidate-countdown-unit">days</span>',
            "Enable JavaScript for the interactive visualization.",
            "7-day peak",
            "period peak",
            "Daily pageviews of Marine Le Pen&#x27;s French Wikipedia article",
            'title="French candidate page"',
            'aria-label="Utility links"',
            history_line,
        ]
        forbidden = [
            (
                f'terrain du {reference._fr_date(current_poll["fieldwork_start"])} '
                f'au {reference._fr_date(current_poll["fieldwork_end"])}'
            ),
            '<span class="candidate-countdown-unit">jours</span>',
            "Activez JavaScript pour la visualisation interactive.",
            ">pic sur 7 jours<",
            ">pic de période<",
            'title="Page candidat en français"',
            'aria-label="Liens utilitaires"',
        ]

        latest_news = self.projection["now"]["latest_news"]
        if latest_news:
            first_coverage = latest_news[0]
            coverage_kicker = (
                f'{reference.SCOPE_LABELS_FR[first_coverage["coverage_scope"]]} · '
                f'{first_coverage["publisher"]}'
            )
            expected.append(
                reference._candidate_translate_en(coverage_kicker)
            )
            forbidden.append(coverage_kicker)

        clusters = self.projection["media"]["top_story_clusters"]
        if clusters:
            first_cluster = clusters[0]
            cluster_count = first_cluster["record_count"]
            cluster_publishers = first_cluster["publisher_count"]
            expected.append(
                f'{cluster_count} article'
                f'{"" if cluster_count == 1 else "s"} · '
                f'{cluster_publishers} publisher'
                f'{"" if cluster_publishers == 1 else "s"}'
            )

        for value in expected:
            self.assertIn(value, self.en)

        for value in forbidden:
            self.assertNotIn(value, self.en)

    def test_scrutiny_is_static_and_english_key_is_localized(self):
        fr_start = self.fr.index('id="scrutiny"')
        fr_end = self.fr.index('id="attention"', fr_start)
        fr_scrutiny = self.fr[fr_start:fr_end]

        en_start = self.en.index('id="scrutiny"')
        en_end = self.en.index('id="attention"', en_start)
        en_scrutiny = self.en[en_start:en_end]

        for document in (fr_scrutiny, en_scrutiny):
            self.assertNotIn("data-archive", document)
            self.assertNotIn("data-archive-toggle", document)
            self.assertNotIn("data-archive-extra", document)
            self.assertNotIn("candidate-archive-toggle", document)

        self.assertIn(
            "<b>BY</b> — claim attributed to Marine Le Pen",
            en_scrutiny,
        )
        self.assertIn(
            (
                "<b>ABOUT</b> — Marine Le Pen is mentioned; "
                "the claim is attributed to another person"
            ),
            en_scrutiny,
        )

        self.assertEqual(
            reference._candidate_translate_en(
                "— affirmation enregistrée comme attribuée à cette candidature"
            ),
            "— claim recorded as attributed to this candidacy",
        )
        self.assertEqual(
            reference._candidate_translate_en(
                (
                    "— cette candidature est mentionnée ; "
                    "l’affirmation est attribuée à une autre personne"
                )
            ),
            (
                "— this candidacy is mentioned; "
                "the claim is attributed to another person"
            ),
        )

    def test_english_runoff_interface_copy_is_localized(self):
        matchups = self.projection["polling"]["tested_runoffs"]

        visible_count = sum(
            len(matchup["observations"])
            for matchup in matchups
        )
        opponent_count = len(matchups)

        header_fr = (
            f"{opponent_count} adversaire"
            f'{"s" if opponent_count != 1 else ""}'
            f" · {visible_count} observation"
            f'{"s" if visible_count != 1 else ""} affichée'
            f'{"s" if visible_count != 1 else ""}'
        )

        expected_pairs = [
            (
                header_fr,
                reference._candidate_translate_en(header_fr),
            )
        ]

        for matchup in matchups:
            observations = matchup["observations"]
            shown_count = len(observations)
            total_count = matchup["observation_count"]

            if total_count > shown_count:
                group_fr = (
                    f"{total_count} tests au total · "
                    f"{shown_count} plus récents affichés"
                )
            else:
                group_fr = (
                    f"{total_count} test"
                    f'{"s" if total_count != 1 else ""} au total'
                )

            expected_pairs.append(
                (
                    group_fr,
                    reference._candidate_translate_en(group_fr),
                )
            )

            for observation in observations:
                sample_fr = (
                    "Échantillon : "
                    f'{reference._number(observation["sample_size"])}'
                )
                expected_pairs.append(
                    (
                        sample_fr,
                        reference._candidate_translate_en(sample_fr),
                    )
                )

        self.assertTrue(expected_pairs)

        for french_value, english_value in expected_pairs:
            self.assertIn(french_value, self.fr)
            self.assertIn(english_value, self.en)

            if french_value != english_value:
                self.assertNotIn(french_value, self.en)

    def test_english_page_has_no_known_product_ui_leaks(self):
        media = self.projection["media"]
        summary = media["summary"]
        history = media["recent_history"]
        active_days = summary["active_day_count"]
        expected_english = (
            "before the first round",
            (
                "Descriptive summary of data published by France 2027 Signal Lab. "
                "No average · no forecast · no voting advice."
            ),
            "POLLING DATA",
            (
                "share of election + campaign coverage, "
                "not a measure of support"
            ),
            (
                f'articles · {active_days} active '
                f'{"day" if active_days == 1 else "days"}'
            ),
            "<span>publishers</span>",
            "<span>story clusters</span>",
            "<span>active days</span>",
            "RECENT COVERAGE TREND",
            (
                "Published history from "
                f'{reference._candidate_date_en(reference._fr_date(history[0]["date"]))} '
                "to "
                f'{reference._candidate_date_en(reference._fr_date(history[-1]["date"]))}.'
            ),
            (
                'aria-label="History of Marine Le Pen&#x27;s '
                'published first-round scores"'
            ),
            (
                'aria-label="Recent history of Marine Le Pen&#x27;s '
                'daily coverage share"'
            ),
        )

        for value in expected_english:
            self.assertIn(value, self.en)

        forbidden_english = (
            ">avant le premier tour<",
            "Synthèse descriptive des données publiées par France 2027 Signal Lab.",
            ">DONNÉES DE SONDAGE<",
            "part de la couverture élection + campagne, pas un indicateur de soutien",
            f"articles · {active_days} jours actifs",
            "<span>éditeurs</span>",
            "<span>groupes narratifs</span>",
            "<span>jours actifs</span>",
            ">TENDANCE RÉCENTE DE COUVERTURE<",
            (
                "Historique publié du "
                f'{reference._fr_date(history[0]["date"])} au '
                f'{reference._fr_date(history[-1]["date"])}.'
            ),
            (
                'aria-label="Historique des scores publiés '
                'au premier tour de Marine Le Pen"'
            ),
            (
                'aria-label="Historique récent de la part quotidienne '
                'de couverture de Marine Le Pen"'
            ),
            'data-collapsed-label="Afficher plus de vérifications"',
        )

        for value in forbidden_english:
            self.assertNotIn(value, self.en)

        french_contracts = (
            ">avant le premier tour<",
            "Synthèse descriptive des données publiées par France 2027 Signal Lab.",
            ">DONNÉES DE SONDAGE<",
            (
                f"articles · {active_days} jour"
                f'{"" if active_days == 1 else "s"} actif'
                f'{"" if active_days == 1 else "s"}'
            ),
            "<span>éditeurs</span>",
            "<span>groupes narratifs</span>",
            "<span>jours actifs</span>",
            ">TENDANCE RÉCENTE DE COUVERTURE<",
            (
                'aria-label="Historique des scores publiés '
                'au premier tour de Marine Le Pen"'
            ),
            (
                'aria-label="Historique récent de la part quotidienne '
                'de couverture de Marine Le Pen"'
            ),
        )

        for value in french_contracts:
            self.assertIn(value, self.fr)

    def test_major_section_ids_are_stable_and_unique(self):
        expected = [
            "now",
            "polling",
            "media",
            "agenda",
            "scrutiny",
            "attention",
            "public-signals",
            "events",
            "related-candidates",
        ]

        def ids(document):
            return self.re.findall(
                r'<section class="candidate-section[^"]*" id="([^"]+)"',
                document,
            )

        self.assertEqual(ids(self.fr), expected)
        self.assertEqual(ids(self.en), expected)
        self.assertEqual(len(ids(self.fr)), len(set(ids(self.fr))))
        self.assertEqual(len(ids(self.en)), len(set(ids(self.en))))

    def test_structural_panel_and_evidence_counts_match(self):
        structural_tokens = (
            'class="candidate-panel',
            'class="candidate-runoff-card"',
            'class="candidate-runoff-group"',
            'class="candidate-coverage-item"',
            'class="candidate-topic-row"',
            'class="candidate-review-item"',
            'class="candidate-event-item"',
            'data-chart="poll-history"',
            'data-chart="media-history"',
            'data-chart="agenda-history"',
            'data-chart="attention-history"',
        )

        for token in structural_tokens:
            self.assertEqual(
                self.fr.count(token),
                self.en.count(token),
                token,
            )

    def test_external_evidence_urls_are_identical(self):
        pattern = self.re.compile(r'href="(https?://[^"]+)"')

        def evidence_urls(document):
            return sorted(
                url
                for url in pattern.findall(document)
                if "france2027.app/" not in url
            )

        self.assertEqual(
            evidence_urls(self.fr),
            evidence_urls(self.en),
        )

    def test_english_interface_vocabulary_is_present(self):
        expected = (
            "CANDIDATE DOSSIER",
            ">NEWS<",
            ">POLLS<",
            ">MEDIA<",
            "WHAT CHANGED",
            "MEDIA PULSE",
            "FIRST-ROUND POLL HISTORY",
            "TESTED RUNOFFS",
            "TOP PUBLISHERS",
            "CLAIMS UNDER SCRUTINY",
            "CANDIDACY STATUS",
            "WIKIPEDIA PAGEVIEWS",
            "UPCOMING EVENTS",
            "CONTINUE EXPLORING",
            "OTHER DECLARED CANDIDATES",
            "VIEW ALL CANDIDATES →",
            "OPEN THE MONITOR",
        )

        for text in expected:
            self.assertIn(text, self.en)

    def test_known_french_interface_labels_do_not_leak_into_english(self):
        forbidden = (
            ">ACTUALITÉ<",
            ">SONDAGES<",
            ">MÉDIAS<",
            ">VÉRIFICATIONS<",
            ">ÉVÉNEMENTS<",
            ">DERNIÈRE VAGUE<",
            ">HISTORIQUE DES SONDAGES · 1ER TOUR<",
            ">STATUT DE CANDIDATURE<",
            ">FRAÎCHEUR DES DONNÉES<",
            ">COMPTE À REBOURS<",
            ">OUVRIR LE MONITEUR ↗<",
            'aria-label="Contexte de cette section"',
            "Informations sur l’historique",
        )

        for text in forbidden:
            self.assertNotIn(text, self.en)

    def test_french_reference_remains_french(self):
        expected = (
            ">ACTUALITÉ<",
            ">SONDAGES<",
            ">MÉDIAS<",
            ">VÉRIFICATIONS<",
            ">ÉVÉNEMENTS<",
            "DOSSIER CANDIDAT",
            "POURSUIVRE L’EXPLORATION",
            "AUTRES CANDIDATURES DÉCLARÉES",
            "VOIR TOUS LES CANDIDATS →",
        )

        for text in expected:
            self.assertIn(text, self.fr)

    def test_source_headlines_remain_source_language(self):
        # Source-originated titles are explicitly marked rather than translated.
        self.assertIn('<h4 lang="fr">', self.en)

    def test_client_side_localization_contract_is_shared(self):
        javascript = JS_PATH.read_text(encoding="utf-8")
        self.assertIn("candidateLocaleTag", javascript)
        self.assertIn('candidateLocale === "en" ? "en-GB" : "fr-FR"', javascript)
        self.assertIn("initCandidateLanguageToggle", javascript)
        self.assertIn("data-candidate-language-peer", self.fr)
        self.assertIn("data-candidate-language-peer", self.en)




class CandidatePollHistoryGenericTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.javascript = (
            ROOT / "assets" / "candidate-page.js"
        ).read_text(encoding="utf-8")

    def test_shared_candidate_page_js_uses_page_identity(self):
        self.assertNotIn(
            'const CANDIDATE_ID = "marine-le-pen"',
            self.javascript,
        )
        self.assertIn(
            "document.documentElement.dataset.pageCandidateId",
            self.javascript,
        )
        self.assertIn(
            "projection.candidate?.candidate_id !== settings.candidate_id",
            self.javascript,
        )
        self.assertNotIn("Marine Le Pen", self.javascript)

    def test_poll_history_uses_fieldwork_time_but_remains_discrete(self):
        start = self.javascript.index("const renderPollHistory")
        end = self.javascript.index("const renderLineChart", start)
        renderer = self.javascript[start:end]

        self.assertIn("fieldworkTimes", renderer)
        self.assertIn("xForTime", renderer)
        self.assertIn(
            "addTimeDateLabels(frame, startTime, endTime)",
            renderer,
        )
        self.assertNotIn("frame.x(index, points.length)", renderer)
        self.assertIn("maxY: 50", renderer)
        self.assertIn("yTicks: 5", renderer)
        self.assertNotIn("pathFor(", renderer)
        self.assertNotIn("candidate-chart-line", renderer)

    def test_representative_generated_pages_publish_first_round_poll_history(self):
        for candidate_id in (
            "marine-le-pen",
            "edouard-philippe",
            "gabriel-attal",
        ):
            payload = json.loads(
                (
                    ROOT / "candidates" / candidate_id / "data.json"
                ).read_text(encoding="utf-8")
            )

            count = payload["polling"]["first_round_history"][
                "observation_count"
            ]

            fr = (
                ROOT / "candidates" / candidate_id / "index.html"
            ).read_text(encoding="utf-8")

            en = (
                ROOT / "en" / "candidates" / candidate_id / "index.html"
            ).read_text(encoding="utf-8")

            self.assertIn(
                "HISTORIQUE DES SONDAGES · 1ER TOUR",
                fr,
            )
            self.assertIn(
                "FIRST-ROUND POLL HISTORY",
                en,
            )
            self.assertIn(
                f">{count} observations</span>",
                fr,
            )
            self.assertIn(
                f">{count} observations</span>",
                en,
            )



class CandidateEventClockTests(unittest.TestCase):
    def test_candidate_event_reference_date_is_independent_of_media_window(self):
        class FrozenDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                instant = datetime(2025, 12, 31, 23, 30, tzinfo=timezone.utc)
                return instant.astimezone(tz) if tz is not None else instant.replace(tzinfo=None)

        sources = reference.load_sources(ROOT)
        signals = sources["candidate_signals"]["candidates"]
        candidate = next(item for item in signals if item["candidate_id"] == reference.CANDIDATE_ID)
        candidate["campaign_attention"].update(record_count=0, publisher_count=0)
        news = sources["news_wire"]
        news["candidate_watch"] = []
        media_period = news["candidate_visibility"]["current_period"]
        media_period.update(start_date="2025-12-20", candidate_metrics=[])
        event = {
            "event_id": "test-new-year-event",
            "candidate_ids": [reference.CANDIDATE_ID],
            "event_type": "meeting",
            "title": "New Year meeting",
            "scheduled_start": "2026-01-01",
            "time_precision": "date",
            "timezone": "Europe/Paris",
            "status": "scheduled",
            "evidence_status": "confirmed",
        }
        sources["campaign_events"] = {
            "campaign_events": [event],
            "institutional_milestones": [],
            "event_watch": [],
        }
        with patch.object(reference, "datetime", FrozenDateTime):
            for media_end in ("2025-12-26", "2025-12-31"):
                with self.subTest(media_end=media_end):
                    media_period["end_date"] = media_end
                    projection = reference.build_projection(sources, ROOT, _sources_validated=True)
                    self.assertEqual(projection["freshness"]["media_period_end"], media_end)
                    self.assertEqual(projection["events"]["reference_date"], "2026-01-01")
                    self.assertEqual(
                        [item["event_id"] for item in projection["events"]["upcoming"]],
                        [event["event_id"]],
                    )
                    self.assertEqual(projection["events"]["recent"], [])

            explicit = reference.build_projection(
                sources, ROOT, _sources_validated=True, reference_date=date(2026, 1, 2),
            )["events"]
            self.assertEqual(explicit["reference_date"], "2026-01-02")
            self.assertEqual(explicit["upcoming"], [])
            self.assertEqual([item["event_id"] for item in explicit["recent"]], [event["event_id"]])

    def test_generated_events_partition_around_reference_date(self):
        for data_path in sorted(
            (ROOT / "candidates").glob("*/data.json")
        ):
            payload = json.loads(
                data_path.read_text(encoding="utf-8")
            )

            reference = payload["events"]["reference_date"]

            for event in payload["events"]["upcoming"]:
                self.assertGreaterEqual(
                    event["scheduled_start"][:10],
                    reference,
                    payload["candidate_id"],
                )

            for event in payload["events"]["recent"]:
                self.assertLess(
                    event["scheduled_start"][:10],
                    reference,
                    payload["candidate_id"],
                )


if __name__ == "__main__":
    unittest.main()
