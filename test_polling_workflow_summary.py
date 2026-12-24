import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from polling_workflow_summary import write_summary


def notice(number, *, state="unresolved", date="2026-12-19", classification="unsupported"):
    return {
        "notice_id": f"commission:{number}", "title": f"Notice {number}",
        "classification": classification, "classification_reason": "Document confirmed both rounds",
        "listed_date": date, "survey_metadata": {"fieldwork_end": date},
        "resolved_url": f"https://www.commission-des-sondages.fr/{number}.pdf",
        "confirmed_rounds": ["first_round", "second_round"],
        "coverage": {"state": state, "method": "no_exact_published_wave", "matched_event_ids": []},
    }


def observation(number, identifier, date, round_name="first_round"):
    return {"event_id": identifier, "official_notice_id": f"commission:{number}", "pollster": "Harris",
            "fieldwork_start": date, "fieldwork_end": date, "round": round_name,
            "source_url": f"https://www.commission-des-sondages.fr/{number}.pdf"}


class PollingWorkflowSummaryTests(unittest.TestCase):
    def test_newly_unresolved_is_warned_once_and_actual_coverage_is_reported(self):
        old = notice(10000, date="2025-11-01")
        partial = notice(10442, date="2026-12-17")
        missing = notice(10444, date="2026-12-23")
        undated = dict(notice(10446, date="2026-12-24"), survey_metadata=None)
        present = notice(10443, state="reconciled", date="2026-12-22")
        non_voting = notice(10445, classification="excluded_non_voting")
        partial_event = observation(10442, "partial-event", "2026-12-17")
        events = [partial_event, observation(10443, "first", "2026-12-22"),
                  observation(10443, "runoff", "2026-12-22", "second_round")]
        previous = {"notices": [old, partial, undated]}
        successor = {"notices": [old, partial, missing, present, non_voting, undated]}
        holds = [{"source_url": missing["resolved_url"], "reason": "ambiguous combined pollster label"}] * 3
        with tempfile.TemporaryDirectory() as temp:
            summary = Path(temp) / "summary.md"
            logs = io.StringIO()
            with contextlib.redirect_stdout(logs):
                write_summary(summary, previous, successor, [partial_event], events, holds)
                write_summary(summary, successor, successor, events, events, holds)
            output = summary.read_text(encoding="utf-8")
        self.assertEqual(logs.getvalue().count("::warning"), 1)
        self.assertIn("commission:10444", logs.getvalue())
        self.assertIn("ambiguous combined pollster label", logs.getvalue())
        self.assertIn("Latest incorporated fieldwork end **2026-12-22**", output)
        self.assertIn("Studies with new observations **1**. Observations admitted **2**.", output)
        self.assertIn("commission:10442 — Notice 10442 · no_exact_published_wave", output)
        self.assertIn("(partially covered)", output)
        self.assertIn("without published results **commission:10444**", output)
        self.assertIn("with unverified fieldwork dates commission:10446", output)
        self.assertNotIn("commission:10445", output)
        self.assertNotIn("commission:10000", logs.getvalue())
