import json
import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent


class TopicCoverageModalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dashboard = (
            ROOT / "assets" / "hybrid-dashboard.js"
        ).read_text(encoding="utf-8")
        cls.modal_js = (
            ROOT / "assets" / "topic-coverage-modal.js"
        ).read_text(encoding="utf-8")
        cls.modal_css = (
            ROOT / "assets" / "topic-coverage-modal.css"
        ).read_text(encoding="utf-8")
        cls.html = (
            ROOT / "index.html"
        ).read_text(encoding="utf-8")

    def test_assets_load_before_dashboard(self):
        topic_position = self.html.index(
            "assets/topic-coverage-modal.js"
        )
        dashboard_position = self.html.index(
            "assets/hybrid-dashboard.js"
        )
        self.assertLess(
            topic_position,
            dashboard_position,
        )
        self.assertIn(
            "assets/topic-coverage-modal.css",
            self.html,
        )

    def test_dashboard_trigger_keeps_accessible_dialog_contract(self):
        position = self.dashboard.index(
            "Open coverage analysis"
        )
        context = self.dashboard[
            position - 700:position + 120
        ]

        for contract in (
            'type="button"',
            "data-topic-coverage-open",
            'aria-haspopup="dialog"',
            'aria-controls="topic-coverage-modal"',
            'aria-expanded="false"',
        ):
            self.assertIn(contract, context)

    def test_modal_is_a_four_module_terminal(self):
        order = [
            self.modal_js.index('"Active-field coverage shift"'),
            self.modal_js.index('"Topic coverage"'),
            self.modal_js.index('"Top publishers"'),
            self.modal_js.index('"Daily volume"'),
        ]
        self.assertEqual(order, sorted(order))

        for contract in (
            "tcm-intelligence-grid",
            "renderCoverageShiftRows",
            "renderTopicRows",
            "renderPublisherRows",
            "renderDailyVolume",
        ):
            self.assertIn(contract, self.modal_js)

    def test_old_reader_controls_and_article_detail_are_removed(self):
        for forbidden in (
            "Candidate shift</button>",
            "Topic coverage</button>",
            "data-tcm-search",
            "data-tcm-sort",
            "tcm-view-tabs",
            "tcm-toolbar",
            "Supporting coverage",
            "Source-linked coverage",
            "renderCoverageRows",
            "View all publishers",
            "View all topics",
            "See full coverage shift",
            "View volume details",
        ):
            self.assertNotIn(forbidden, self.modal_js)

    def test_complete_model_arrays_feed_scrollable_modules(self):
        for contract in (
            "mediaModel.activeFieldVisibility?.primary",
            "mediaModel.agendaCoverageTopics",
            "mediaModel.publisherRanking",
            "mediaModel.dailyActivity",
        ):
            self.assertIn(contract, self.modal_js)

        self.assertIn(
            "publisherRanking,",
            self.dashboard,
        )
        self.assertIn(
            "publisherRanking.slice(0, 5);",
            self.dashboard,
        )

    def test_candidate_module_honors_active_tiers_and_raw_differences(self):
        open_block = self.modal_js[
            self.modal_js.index("  const open = ("):
            self.modal_js.index(
                "  window.France2027TopicCoverageModal"
            )
        ]

        renderer = self.modal_js[
            self.modal_js.index(
                "const renderCoverageShiftRows"
            ):
            self.modal_js.index(
                "const renderTopicRows"
            )
        ]

        legend_start = self.modal_js.index(
            "const renderPeriodLegend"
        )
        legend_end = self.modal_js.index(
            "const renderCoverageShiftRows",
            legend_start,
        )
        legend_source = self.modal_js[
            legend_start:legend_end
        ]

        render_body = self.modal_js[
            self.modal_js.index(
                "const renderBody ="
            ):
            self.modal_js.index(
                "const focusableElements"
            )
        ]

        for contract in (
            "activePrimary.main.map",
            "activePrimary.secondary.map",
            'comparison_quality?.status === "comparable"',
            'const candidateComparisonLabel',
            '"RAW Δ pp"',
            '"publisher panel changed"',
            "Raw arithmetic differences are current-minus-prior",
        ):
            self.assertIn(
                contract,
                self.modal_js,
            )

        self.assertRegex(
            renderer,
            r'renderGroup\(\s*"main",\s*translate\('
            r'\s*"coverage_analysis\.main_field"',
        )
        self.assertRegex(
            renderer,
            r'renderGroup\(\s*"secondary",\s*translate\('
            r'\s*"coverage_analysis\.secondary_field"',
        )

        self.assertEqual(
            self.modal_js.count('"RAW Δ pp"'),
            1,
        )

        self.assertIn(
            "candidateComparisonLabel(),",
            render_body,
        )
        self.assertNotIn(
            "Active candidate-linked share",
            self.modal_js,
        )

        self.assertIn(
            "const rawDeltaAvailable",
            renderer,
        )
        self.assertIn(
            "item.latestShare - item.previousShare",
            renderer,
        )
        self.assertIn(
            "deltaArrow(displayedDelta)",
            renderer,
        )
        self.assertIn(
            "formatDelta(displayedDelta)",
            renderer,
        )
        self.assertIn(
            "deltaClass(displayedDelta)",
            renderer,
        )

        self.assertIn(
            'class="tcm-shift-row${displayedDelta === null ? " is-limited" : ""}${highlighted}"',
            renderer,
        )
        self.assertNotIn(
            'class="tcm-shift-row${item.changeAvailable ? "" : " is-limited"}',
            renderer,
        )

        self.assertIn(
            'class="tcm-delta ${displayedDelta === null ? "is-limited" : deltaClass(displayedDelta)}"',
            renderer,
        )

        self.assertIn(
            "Raw arithmetic difference ${deltaMarkup}",
            renderer,
        )
        self.assertNotIn(
            "Not comparable",
            renderer,
        )

        self.assertIn(
            'class="tcm-shift-track"',
            renderer,
        )
        self.assertIn(
            '<strong>${escapeHtml(item.name)}</strong>',
            renderer,
        )
        self.assertNotIn(
            "hybrid-status-chip",
            renderer,
        )
        self.assertNotIn(
            "item.tierLabel",
            renderer,
        )
        self.assertNotIn(
            "mediaModel.candidateCoverage",
            open_block,
        )
        self.assertNotIn(
            "candidate_watch",
            open_block,
        )

        script = r"""
let candidateProjectionAvailable = true;
let candidateComparisonAvailable = false;
let candidateComparisonReason =
  "publisher_panel_changed";
let latestPeriodLabel = "25–31 Jul";
let priorPeriodLabel = "18–24 Jul";
const escapeHtml = value => String(value);
const escapeAttribute = escapeHtml;
const localizedMessages = new Map([
  [
    "coverage_analysis.publisher_panel_changed",
    "localized publisher-panel reason"
  ],
  [
    "coverage_analysis.comparison_raw_explanation",
    "localized raw comparison: {reason}"
  ],
  [
    "coverage_analysis.comparable_active_field_percentage_point_change",
    "localized comparable comparison"
  ],
  [
    "coverage_analysis.period_legend",
    "localized legend: {quality}"
  ],
  ["coverage_analysis.current", "localized current"],
  ["coverage_analysis.prior", "localized prior"]
]);
const translate = (key, fallback, parameters = {}) => {
  const message = localizedMessages.get(key) || fallback;
  return message.replace(
    /\{(\w+)\}/g,
    (_match, name) => String(parameters[name] ?? `{${name}}`)
  );
};
""" + legend_source + r"""
const invalid = renderPeriodLegend();
candidateComparisonAvailable = true;
candidateComparisonReason = "comparable";
const comparable = renderPeriodLegend();
process.stdout.write(
  JSON.stringify({ invalid, comparable })
);
"""

        completed = subprocess.run(
            ["node", "-"],
            input=script,
            cwd=ROOT,
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=True,
        )

        rendered = json.loads(
            completed.stdout
        )

        self.assertNotIn(
            "RAW Δ pp",
            rendered["invalid"],
        )
        self.assertNotIn(
            "data-tcm-candidate-comparison-quality",
            rendered["invalid"],
        )
        self.assertIn(
            "localized publisher-panel reason",
            rendered["invalid"],
        )
        self.assertIn(
            "localized raw comparison",
            rendered["invalid"],
        )
        self.assertIn(
            "localized comparable comparison",
            rendered["comparable"],
        )

    def test_candidate_projection_fallback_is_module_scoped(self):
        renderer = self.modal_js[
            self.modal_js.index("const renderCoverageShiftRows"):
            self.modal_js.index("const renderTopicRows")
        ]
        self.assertIn("candidateProjectionAvailable", renderer)
        self.assertIn("Active-field candidate comparison unavailable.", renderer)
        self.assertIn("const renderTopicRows", self.modal_js)
        self.assertIn("const renderPublisherRows", self.modal_js)
        self.assertIn("const renderDailyVolume", self.modal_js)

    def test_three_lists_scroll_but_daily_volume_fits_without_scrolling(self):
        for contract in (
            'class="tcm-shift-list tcm-scroll-y"',
            'class="tcm-topic-list tcm-scroll-y"',
            'class="tcm-publisher-list tcm-scroll-y"',
            ".tcm-scroll-y",
            "overflow-y: scroll;",
            "scrollbar-width: thin;",
        ):
            self.assertIn(contract, self.modal_js + self.modal_css)

        for contract in (
            'class="tcm-volume-wrap"',
            ".tcm-volume-wrap",
            "grid-template-columns: repeat(14, minmax(0, 1fr));",
            "overflow: hidden;",
        ):
            self.assertIn(contract, self.modal_js + self.modal_css)

        self.assertNotIn("overflow-x: auto;", self.modal_css)
        self.assertNotIn('class="tcm-volume-scroll"', self.modal_js)

        for contract in (
            "scrollbar-gutter: stable;",
            "renderDailyVolumeMeta",
            "formatVolumeDay",
            'class="tcm-volume-wrap"',
        ):
            self.assertIn(contract, self.modal_js + self.modal_css)

    def test_candidate_shift_uses_names_without_rank_column(self):
        shift_start = self.modal_js.index(
            "const renderCoverageShiftRows"
        )
        shift_end = self.modal_js.index(
            "const renderTopicRows",
            shift_start,
        )
        shift_renderer = self.modal_js[shift_start:shift_end]

        self.assertNotIn(
            '<span class="tcm-rank">',
            shift_renderer,
        )
        self.assertNotIn("data-fr27-tooltip", shift_renderer)
        self.assertIn('tabindex="0"', shift_renderer)
        self.assertIn('aria-label="${escapeAttribute(', shift_renderer)

    def test_dialog_matches_compact_mockup_geometry(self):
        self.assertRegex(
            self.modal_css,
            re.compile(
                r"\.tcm-dialog\s*\{[^}]*"
                r"width:\s*min\(800px,\s*"
                r"calc\(100vw - 48px\)\);[^}]*"
                r"height:\s*min\(690px,\s*"
                r"calc\(100dvh - 48px\)\);",
                re.DOTALL,
            ),
        )

        self.assertRegex(
            self.modal_css,
            re.compile(
                r"\.tcm-intelligence-grid\s*\{[^}]*"
                r"grid-template-columns:\s*"
                r"minmax\(0,\s*1fr\)\s*"
                r"minmax\(0,\s*1fr\);[^}]*"
                r"grid-template-rows:\s*"
                r"minmax\(0,\s*1fr\)\s*"
                r"minmax\(0,\s*1fr\);",
                re.DOTALL,
            ),
        )

    def test_modal_header_owns_its_fixed_track_geometry(self):
        header_rule = re.search(
            r"\.tcm-header\s*\{(?P<body>[^}]*)\}",
            self.modal_css,
        )
        self.assertIsNotNone(header_rule)

        for contract in (
            "flex-flow: row nowrap;",
            "min-height: 0;",
        ):
            self.assertIn(
                contract,
                header_rule.group("body"),
            )

        self.assertRegex(
            self.modal_css,
            re.compile(
                r"\.tcm-dialog\s*\{[^}]*"
                r"grid-template-rows:\s*42px\s+"
                r"minmax\(0,\s*1fr\);",
                re.DOTALL,
            ),
        )

    def test_modal_keeps_public_api_and_focus_safety(self):
        for contract in (
            "window.France2027TopicCoverageModal",
            "open,",
            "close,",
            "reconcileReturnFocus",
            'event.key === "Escape"',
            'event.key !== "Tab"',
            'aria-modal="true"',
        ):
            self.assertIn(contract, self.modal_js)

    def test_modal_uses_no_fetch_or_external_visual_assets(self):
        combined = (
            self.modal_js + "\n" + self.modal_css
        ).lower()

        for forbidden in (
            "fetch(",
            "<img",
            "<picture",
            "thumbnail",
            "publisher-logo",
            "background-image",
        ):
            self.assertNotIn(forbidden, combined)


if __name__ == "__main__":
    unittest.main()
