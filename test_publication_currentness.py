"""Production repeat detection against real trees, commits and remote refs."""
import importlib.util
import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ACTION = ROOT / ".github/actions/publication-currentness"
SPEC = importlib.util.spec_from_file_location("snapshot", ACTION / "snapshot.py")
receipt = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(receipt)
NOW = datetime(2026, 12, 20, 22, 45, tzinfo=timezone.utc)
FAMILIES = ("agenda", "issue", "candidate")


class RepeatTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.org")
        self.git("remote", "add", "origin", ".")
        self.files = [
            "news_wire.json", "polls.json", "candidate_agenda_history.json",
            "candidate_candidacy_status.json", "issue_coverage_history.json",
            "agenda_coverage_history.json", "build_agenda_pages.py",
            "build_issue_coverage_history.py", "live_hub_markup.py", "locales/fr.js",
            "publication_manifest.json", "issue_pages_manifest.json",
            "agenda_pages_manifest.json", "route_registry.json", "sitemap-agenda.xml",
            "agenda/index.html", "en/issues/index.html", "candidates/index.html",
            *[f".github/workflows/publish-{family}-family.yml" for family in FAMILIES],
        ]
        for name in self.files:
            path = Path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"baseline")
        self.initial = self.commit()

    @staticmethod
    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()

    def commit(self):
        self.git("add", "-A")
        self.git("-c", "commit.gpgsign=false", "commit", "-qm", "test snapshot")
        return self.git("rev-parse", "HEAD")

    def run_phase(self, phase="probe", start="", event="workflow_run", family="agenda", now=NOW):
        return receipt.snapshot(family, phase, start, event, self.initial, now)

    def test_serial_events_only_reuse_complete_exact_publications(self):
        cache = set()
        builds = []
        for family in FAMILIES:
            for _ in range(3):
                probe = self.run_phase(family=family)
                if probe["key"] in cache and self.run_phase("confirm", probe["start"], family=family):
                    continue
                builds.append(family)
                cache.add(self.run_phase("record", probe["start"], family=family)["key"])
        self.assertEqual(builds, list(FAMILIES))
        for event in ("schedule", "workflow_dispatch", "push"):
            self.assertNotIn("key", self.run_phase(event=event))
            self.assertFalse(self.run_phase("confirm", probe["start"], event=event))

    def test_every_input_output_template_and_manifest_invalidates(self):
        prior = self.run_phase()
        for name in self.files:
            with self.subTest(name=name):
                path = Path(name)
                if name.endswith(".html"):
                    path.unlink()
                else:
                    path.write_bytes(b"changed or damaged")
                self.assertFalse(self.run_phase())
                self.commit()
                current = self.run_phase()
                self.assertNotEqual(prior["key"], current["key"])
                self.assertFalse(self.run_phase("confirm", prior["start"]))
                prior = current
        self.assertFalse(self.run_phase("record", prior["start"]))

    def test_reverted_news_still_changes_retained_history(self):
        before = self.run_phase()
        for content in (b"new observations", b"baseline"):
            Path("news_wire.json").write_bytes(content)
            self.commit()
        self.assertEqual(self.git("rev-parse", "HEAD^{tree}"), self.git("rev-parse", self.initial+"^{tree}"))
        self.assertNotEqual(before["key"], self.run_phase()["key"])

    def test_midnight_interruption_unpublished_and_intervening_push(self):
        before = self.run_phase()
        for instant in (NOW + timedelta(minutes=20), NOW + timedelta(hours=2)):
            self.assertNotEqual(before["key"], self.run_phase(now=instant)["key"])
            for phase in ("record", "confirm"):
                self.assertFalse(self.run_phase(phase, before["start"], now=instant))
        self.assertFalse(self.run_phase("record", ""))
        self.git("checkout", "-qb", "writer")
        Path("agenda/index.html").write_bytes(b"new")
        pushed = self.commit()
        self.assertFalse(self.run_phase("record", before["start"]))
        self.git("branch", "-f", "main", pushed)
        self.assertEqual(self.run_phase("record", before["start"])["key"], self.run_phase()["key"])
        Path("news_wire.json").write_bytes(b"concurrent")
        self.git("branch", "-f", "main", self.commit())
        self.assertFalse(self.run_phase("record", before["start"]))
        self.git("checkout", "-q", "--detach", self.initial)
        self.assertEqual(before, self.run_phase())
        self.assertFalse(self.run_phase("confirm", before["start"]))

    def test_runner_writes_only_marker_after_final_validation(self):
        with tempfile.TemporaryDirectory() as runner:
            output = Path(runner, "output")
            marker = Path(runner, "validated-publication")
            env = dict(GITHUB_REF="refs/heads/main", GITHUB_EVENT_NAME="workflow_run",
                       GITHUB_WORKFLOW_SHA=self.initial, GITHUB_OUTPUT=str(output),
                       FAMILY="issue", RUNNER_TEMP=runner, PHASE="probe")
            receipt.main(env)
            fields = dict(line.split("=", 1) for line in output.read_text().splitlines())
            self.assertFalse(marker.exists())
            self.assertNotIn("current", fields)
            receipt.main(dict(env, PHASE="record", START=fields["start"]))
            self.assertEqual(marker.read_text(), fields["key"])


class WiringTests(unittest.TestCase):
    def test_exact_lookup_only_and_fail_open_to_full_validation(self):
        action = (ACTION / "action.yml").read_text(encoding="utf8")
        self.assertIn("lookup-only: true", action)
        self.assertNotIn("restore-keys", action)
        self.assertIn("steps.lookup.outputs.cache-hit == 'true' && steps.lookup.outcome == 'success'", action)
        self.assertIn("inputs.phase == 'record' && steps.snapshot.outputs.key != ''", action)
        self.assertEqual(action.count("path: ${{ runner.temp }}/validated-publication"), 2)

    def test_serialized_fallbacks_and_post_validation_record(self):
        for family in FAMILIES:
            text = (ROOT / f".github/workflows/publish-{family}-family.yml").read_text(encoding="utf8")
            for token in ("queue: max", "cancel-in-progress: false", "group: production-data-update",
                          "workflow_dispatch:", "schedule:", "workflow_run:", "push:"):
                self.assertIn(token, text)
            self.assertEqual(text.count("if: steps.currentness.outputs.current != 'true'"), 3)
            pos = 0
            for token in ("fetch-depth: 1", "phase: probe", "fetch-depth: 0", "pip install",
                          "id: build", "id: commit", "git push", "Request GitHub Pages build",
                          "if: success() && (steps.commit.outputs.changed == 'false'", "phase: record"):
                pos = text.index(token, pos) + len(token)
            self.assertEqual(text.count(f"family: {family}\n"), 2)
            if family != "candidate":
                self.assertIn("|| steps.reconcile.outputs.pushed == 'true')", text)
                for phase in text.split("      - name: Rebase, reconcile and push"):
                    self.assertEqual(phase.count(f"  test_{family}_pages"), 1)
