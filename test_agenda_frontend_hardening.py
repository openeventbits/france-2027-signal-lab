import copy
import unittest

from test_final_dashboard_shell import (
    agenda_evolution_payload,
    run_media_model_script,
)


class AgendaFrontendHardeningTests(unittest.TestCase):
    def build_state(self, payload):
        return run_media_model_script(
            payload,
            "(() => { const model = api.buildAgendaViewModel(); return { state: model.state, ready: Boolean(model.evolutionReady), topicCount: model.topics?.length ?? 0, evolutionCount: model.evolutionTopics?.length ?? 0, selectedTopic: model.selectedTopic?.id ?? null, selectedEvolutionTopic: model.selectedEvolutionTopic?.id ?? null }; })()",
        )

    def test_below_threshold_topics_are_not_displayed(self):
        payload = agenda_evolution_payload()

        for topic in payload["campaign_agenda"]["topics"]:
            topic["display_eligible"] = False

        for topic in payload["campaign_agenda"]["evolution"]["topics"]:
            topic["display_eligible"] = False

        result = self.build_state(payload)

        self.assertEqual(result["state"], "empty")
        self.assertEqual(result["topicCount"], 0)
        self.assertEqual(result["evolutionCount"], 0)
        self.assertIsNone(result["selectedTopic"])
        self.assertIsNone(result["selectedEvolutionTopic"])
        self.assertFalse(result["ready"])

    def test_evolution_does_not_fallback_to_below_threshold_topics(self):
        payload = agenda_evolution_payload()

        for topic in payload["campaign_agenda"]["evolution"]["topics"]:
            topic["display_eligible"] = False

        result = self.build_state(payload)

        self.assertEqual(result["state"], "ready")
        self.assertGreater(result["topicCount"], 0)
        self.assertEqual(result["evolutionCount"], 0)
        self.assertFalse(result["ready"])

    def test_malformed_base_topic_fails_closed(self):
        payload = agenda_evolution_payload()
        payload["campaign_agenda"]["topics"][0][
            "display_eligible"
        ] = "true"

        result = self.build_state(payload)

        self.assertEqual(result["state"], "invalid")
        self.assertFalse(result["ready"])

    def test_malformed_daily_count_falls_back_to_legacy_agenda(self):
        payload = agenda_evolution_payload()
        payload["campaign_agenda"]["evolution"]["topics"][0][
            "daily_activity"
        ][0]["item_count"] = "corrupted"

        result = self.build_state(payload)

        self.assertEqual(result["state"], "ready")
        self.assertGreater(result["topicCount"], 0)
        self.assertEqual(result["evolutionCount"], 0)
        self.assertFalse(result["ready"])

    def test_nonconsecutive_evolution_dates_fall_back(self):
        payload = agenda_evolution_payload()
        topic = payload["campaign_agenda"]["evolution"]["topics"][0]
        topic["daily_activity"][8]["date"] = topic[
            "daily_activity"
        ][7]["date"]

        result = self.build_state(payload)

        self.assertEqual(result["state"], "ready")
        self.assertFalse(result["ready"])
        self.assertEqual(result["evolutionCount"], 0)

    def test_evolution_topic_identity_drift_falls_back(self):
        payload = agenda_evolution_payload()
        payload["campaign_agenda"]["evolution"]["topics"][0][
            "id"
        ] = "wrong_topic"

        result = self.build_state(payload)

        self.assertEqual(result["state"], "ready")
        self.assertFalse(result["ready"])
        self.assertEqual(result["evolutionCount"], 0)

    def test_evolution_window_relationship_drift_falls_back(self):
        payload = agenda_evolution_payload()
        payload["campaign_agenda"]["evolution"][
            "latest_end"
        ] = "2026-08-08"

        result = self.build_state(payload)

        self.assertEqual(result["state"], "ready")
        self.assertFalse(result["ready"])
        self.assertEqual(result["evolutionCount"], 0)

    def test_malformed_base_agenda_is_isolated_from_media_topic_coverage(self):
        payload = agenda_evolution_payload()
        payload["campaign_agenda"]["topics"][0][
            "display_eligible"
        ] = "false"

        result = run_media_model_script(
            payload,
            '(() => { const model = api.buildMediaViewModel(); return { state: model.state, topicCoverageCount: model.topicCoverage.length }; })()',
        )

        self.assertEqual(result["state"], "empty")
        self.assertEqual(
            result["topicCoverageCount"],
            0,
        )

    def test_media_topics_match_the_agenda_calendar_window(self):
        payload = agenda_evolution_payload()
        result = run_media_model_script(payload, """(() => {
          const media = api.buildMediaViewModel();
          const agenda = api.buildAgendaViewModel();
          return {
            media: media.topicCoverage.map(topic => [topic.id, topic.sourceDays]),
            agenda: Object.fromEntries(agenda.evolutionTopics.map(
              topic => [topic.id, topic.source_day_count]
            )),
            activeCount: agenda.diagnostics.activeTopics
          };
        })()""")
        self.assertTrue(result["media"])
        for topic_id, source_days in result["media"]:
            self.assertEqual(source_days, result["agenda"][topic_id])
        self.assertEqual(result["activeCount"], sum(
            topic["source_day_count"] > 0
            for topic in payload["campaign_agenda"]["evolution"]["topics"]
        ))

    def test_coverage_period_and_counts_use_records_outside_the_recent_feed(self):
        payload = agenda_evolution_payload()
        first, last = "2026-07-10T23:00:00Z", "2026-08-08T10:00:00Z"
        payload["election_news"] = [
            {"id": str(index), "publisher": "Recent Publisher", "published_at": last}
            for index in range(55)
        ] + [{"id": "old", "publisher": "Earlier Publisher", "published_at": first}]
        result = run_media_model_script(payload, """(() => {
          const model = api.buildMediaViewModel();
          return {
            articles: model.electionNewsCount, publishers: model.acceptedNewsPublisherCount,
            period: model.acceptedNewsPeriod, feed: model.feedItems.length
          };
        })()""")
        self.assertEqual(result, {
            "articles": 56, "publishers": 2, "period": {"start": first, "end": last}, "feed": 50
        })

    def test_valid_evolution_remains_available(self):
        result = self.build_state(
            copy.deepcopy(
                agenda_evolution_payload()
            )
        )

        self.assertEqual(result["state"], "ready")
        self.assertTrue(result["ready"])
        self.assertGreater(result["topicCount"], 0)
        self.assertGreater(result["evolutionCount"], 0)
        self.assertEqual(
            result["selectedTopic"],
            result["selectedEvolutionTopic"],
        )


if __name__ == "__main__":
    unittest.main()
