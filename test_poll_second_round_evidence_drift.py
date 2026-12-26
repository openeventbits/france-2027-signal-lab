import copy
import gzip
import hashlib
import re
import json
import unittest
from pathlib import Path

from lxml import html as lxml_html
from pypdf import PdfReader

from fetch_polls import (
    SECOND_ROUND,
    integrate_french_migration_source,
)
from poll_contract import FIRST_ROUND, make_event_id
from poll_migration import (
    FRENCH_FIXTURE,
    _french_runoff_table_plan,
    exact_factual_key,
    factual_key_from_dict,
    load_mediawiki_fixture,
    parse_french_frozen_fixture,
)
from rehearse_fr_poll_migration import (
    RehearsalError,
    reconcile_french_production_source,
)

from reviewed_notice_10393 import (
    REVIEW as NOTICE_10393_REVIEW,
    reconcile_notice_coverage,
    reconcile_sample_bases,
)


ROOT = Path(__file__).parent

# Historical replays require the corpus before the three reviewed expansions.
PRE_EXPANSION_FIRST_ROUND = (
    ROOT / "test_fixtures/fr27_polling/pre_candidate_expansion_first_round_23a2bbd.json"
)

CURRENT_REVISION = 239587014
CURRENT_FIXTURE = (
    ROOT
    / "test_fixtures"
    / "fr27_polling"
    / f"fr_mediawiki_{CURRENT_REVISION}.json"
)

PREVIOUS_FIRST = (
    ROOT
    / "test_fixtures"
    / "fr27_polling"
    / "post_audit_first_round_9579b90.json"
)

PREVIOUS_SECOND = (
    ROOT
    / "test_fixtures"
    / "fr27_polling"
    / "post_audit_second_round_9579b90.json"
)

EXPECTED_FIXTURE_SHA256 = (
    "97051c09f1bd692c62537618de95f41522b1846f9b6ab4bd6c3c2d4b21e6756e"
)

COMMISSION_IFOP_HEXAGONE = (
    "https://www.commission-des-sondages.fr/notices/files/notices/"
    "2025/mai/9930-pres-ifop-hexagone-5-mai.pdf"
)

SUPERSEDED_IFOP_EVENT_ID = (
    "aa99294773918e4dc5adaffaba64d09f714516d7e4b579a7344a0ed4b97d468a"
)

REPLACEMENT_IFOP_EVENT_ID = (
    "aef3b324f95d30232427645bc4571fc487509755f70742b012b9301db9a16649"
)


def candidate_key(*items):
    return tuple(sorted(items))


CURRENT_SOURCE = {
    "FR-R4r14": (
        "ifop",
        "2025-04-29",
        "2025-04-30",
        1838,
        candidate_key(
            ("edouard-philippe", "52"),
            ("marine-le-pen", "48"),
        ),
    ),
    "FR-R7r2": (
        "odoxa",
        "2025-11-19",
        "2025-11-20",
        1300,
        candidate_key(
            ("gabriel-attal", "44"),
            ("jordan-bardella", "56"),
        ),
    ),
    "FR-R7r3": (
        "ifop",
        "2025-04-11",
        "2025-04-18",
        9128,
        candidate_key(
            ("gabriel-attal", "48"),
            ("jordan-bardella", "52"),
        ),
    ),
    "FR-R8r2": (
        "odoxa",
        "2025-11-19",
        "2025-11-20",
        1300,
        candidate_key(
            ("jordan-bardella", "58"),
            ("raphael-glucksmann", "42"),
        ),
    ),
    "FR-R9r3": (
        "odoxa",
        "2025-11-19",
        "2025-11-20",
        1300,
        candidate_key(
            ("jean-luc-melenchon", "26"),
            ("jordan-bardella", "74"),
        ),
    ),
    "FR-R9r4": (
        "ifop",
        "2025-04-11",
        "2025-04-18",
        9128,
        candidate_key(
            ("jean-luc-melenchon", "33"),
            ("jordan-bardella", "67"),
        ),
    ),
    "FR-R10r4": (
        "odoxa",
        "2026-03-25",
        "2026-03-26",
        1299,
        candidate_key(
            ("edouard-philippe", "52"),
            ("jordan-bardella", "48"),
        ),
    ),
    "FR-R10r5": (
        "odoxa",
        "2025-11-19",
        "2025-11-20",
        1300,
        candidate_key(
            ("edouard-philippe", "47"),
            ("jordan-bardella", "53"),
        ),
    ),
    "FR-R10r6": (
        "ifop",
        "2025-04-11",
        "2025-04-18",
        9128,
        candidate_key(
            ("edouard-philippe", "50"),
            ("jordan-bardella", "50"),
        ),
    ),
    "FR-R11r2": (
        "ifop",
        "2025-04-11",
        "2025-04-18",
        9128,
        candidate_key(
            ("bruno-retailleau", "47"),
            ("jordan-bardella", "53"),
        ),
    ),
}


RETAINED_SAMPLE_CORRECTIONS = {
    "75ed87a4a48d81558c42f89166562c80f26ca80c12126d20a5c3de591b1bea3f": 776,
    "35d60d5654ce84831234eacb14e214eb40d29f7123249a96d0c9f5070d1acc92": 795,
    "fc7fa8547298e5e76d9157730548fbf2e260526eb386a56b0a9ad2e608ba9209": 689,
    "0a128d1a04d4987eef7023fef8c544869788d018edf2a8c8fa9e3c78c4cdc941": 803,
    "f7a3b8a301038c0e4233e412894d9c43e1ebf44e9a68243a145cdc2b8f4c3436": 812,
}


SOURCE_DRIFT_ONLY_RETAINED = {
    "d479888da6e05531ab54707e992f04da151d82128c632fac33f257f057f63e6c",
    "bae60c73fe365cadcc1cc4f6db5f2c0b3054d68f0ec6c90f4914994d6d25f5a2",
    "cfb9ecc41fc4fbc37065a249bb18b1f5be781096e7662bae869879326087221f",
    "b8473b739910f3b9b2a62cbf1c379188e3e8c9eb4fff92754a8419d4763514b1",
}


def read_previous_first():
    payload = json.loads(PREVIOUS_FIRST.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise AssertionError("previous first-round fixture is malformed")
    return payload


def read_previous_second():
    payload = json.loads(PREVIOUS_SECOND.read_text(encoding="utf-8"))
    events = payload.get("events") if isinstance(payload, dict) else None
    if not isinstance(events, list):
        raise AssertionError("previous second-round fixture is malformed")
    return events


def event_facts(event):
    return {
        "pollster": event["pollster"],
        "fieldwork_start": event["fieldwork_start"],
        "fieldwork_end": event["fieldwork_end"],
        "sample_size": event["sample_size"],
        "candidates": tuple(
            sorted(
                (candidate["name"], candidate["score"])
                for candidate in event["candidates"]
            )
        ),
    }


class CurrentSecondRoundEvidenceDriftTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = load_mediawiki_fixture(
            CURRENT_FIXTURE,
            CURRENT_REVISION,
        )
        cls.parsed = parse_french_frozen_fixture(cls.fixture)
        cls.rows = {
            record["source_locator"]: record
            for record in cls.parsed[SECOND_ROUND]
            if record["source_locator"] in CURRENT_SOURCE
        }

    def test_current_revision_fixture_and_ten_raw_rows_are_exact(self):
        self.assertEqual(
            hashlib.sha256(CURRENT_FIXTURE.read_bytes()).hexdigest(),
            EXPECTED_FIXTURE_SHA256,
        )
        self.assertEqual(self.fixture["revid"], CURRENT_REVISION)
        self.assertEqual(set(self.rows), set(CURRENT_SOURCE))

        for locator, expected in CURRENT_SOURCE.items():
            with self.subTest(locator=locator):
                key = exact_factual_key(
                    self.rows[locator],
                    sample_scope="reported",
                )
                actual = (
                    key.pollster_identity,
                    key.fieldwork_start,
                    key.fieldwork_end,
                    key.sample_size,
                    tuple(key.candidates),
                )
                self.assertEqual(actual, expected)

    def test_source_can_adopt_reviewed_matchup_samples(self):
        fixture = json.loads(json.dumps(self.fixture))
        document = lxml_html.fromstring(fixture["text"])
        replacements = {
            "FR-R7r2": 776,
            "FR-R8r2": 795,
            "FR-R10r4": 812,
            "FR-R10r5": 803,
        }
        replaced = set()

        for family_locator, table in _french_runoff_table_plan(
            document.xpath("//table")
        ):
            rows = table.xpath(".//tr[td]")
            for row_index, row in enumerate(rows):
                locator = f"{family_locator}r{row_index}"
                if locator not in replacements:
                    continue

                cells = row.xpath("./td")
                if len(cells) < 3:
                    raise AssertionError(
                        f"{locator} lacks the expected sample cell"
                    )

                cells[2].clear()
                cells[2].text = str(replacements[locator])
                replaced.add(locator)

        self.assertEqual(replaced, set(replacements))

        fixture["text"] = lxml_html.tostring(
            document,
            encoding="unicode",
        )
        fixture["revid"] += 1

        result = reconcile_french_production_source(
            fixture,
            read_previous_first(),
            read_previous_second(),
        )

        after = {
            event["event_id"]: event
            for event in result.second_round_events
        }

        for event_id, sample_size in RETAINED_SAMPLE_CORRECTIONS.items():
            with self.subTest(event_id=event_id):
                self.assertEqual(
                    after[event_id]["sample_size"],
                    sample_size,
                )

        self.assertEqual(
            result.report["second_round_evidence_reconciliations"],
            {
                "retain_existing": 4,
                "correct_retained_sample": 5,
                "supersede_event": 1,
            },
        )

    def test_one_ifop_event_is_explicitly_superseded(self):
        previous_first = read_previous_first()
        previous_second = read_previous_second()

        result = reconcile_french_production_source(
            self.fixture,
            previous_first,
            previous_second,
        )

        before = {
            event["event_id"]: event
            for event in previous_second
        }
        after = {
            event["event_id"]: event
            for event in result.second_round_events
        }

        row = self.rows["FR-R4r14"]

        self.assertEqual(row["source_url"], COMMISSION_IFOP_HEXAGONE)

        hypothesis = (
            "Second round — "
            + " vs ".join(candidate["name"] for candidate in row["candidates"])
        )

        replacement_id = make_event_id(
            row["pollster"],
            row["fieldwork_start"],
            row["fieldwork_end"],
            hypothesis,
            row["source_url"],
            round_name=SECOND_ROUND,
        )

        self.assertEqual(
            set(before) - set(after),
            {SUPERSEDED_IFOP_EVENT_ID},
        )
        self.assertNotIn(SUPERSEDED_IFOP_EVENT_ID, after)
        self.assertIn(replacement_id, after)

        replacement = after[replacement_id]

        self.assertEqual(replacement["pollster"], "Ifop")
        self.assertEqual(
            (
                replacement["fieldwork_start"],
                replacement["fieldwork_end"],
            ),
            ("2025-04-29", "2025-04-30"),
        )
        self.assertEqual(replacement["sample_size"], 1838)
        self.assertEqual(replacement["source_url"], COMMISSION_IFOP_HEXAGONE)
        self.assertEqual(replacement["candidates"], row["candidates"])

    def test_production_integration_accepts_only_reviewed_supersession(self):
        previous_first = read_previous_first()
        previous_second = read_previous_second()

        _first, second, report, _official = integrate_french_migration_source(
            self.fixture,
            previous_first,
            previous_second,
            [],
        )

        before_ids = {
            event["event_id"]
            for event in previous_second
        }
        after_ids = {
            event["event_id"]
            for event in second
        }

        row = self.rows["FR-R4r14"]

        hypothesis = (
            "Second round — "
            + " vs ".join(
                candidate["name"]
                for candidate in row["candidates"]
            )
        )

        replacement_id = make_event_id(
            row["pollster"],
            row["fieldwork_start"],
            row["fieldwork_end"],
            hypothesis,
            row["source_url"],
            round_name=SECOND_ROUND,
        )

        self.assertEqual(
            before_ids - after_ids,
            {SUPERSEDED_IFOP_EVENT_ID},
        )

        added_ids = after_ids - before_ids
        self.assertIn(replacement_id, added_ids)

        direct = reconcile_french_production_source(
            self.fixture,
            previous_first,
            previous_second,
        )
        direct_ids = {
            event["event_id"]
            for event in direct.second_round_events
        }

        self.assertEqual(after_ids, direct_ids)

        self.assertEqual(
            report["superseded_second_round_event_ids"],
            [SUPERSEDED_IFOP_EVENT_ID],
        )
        self.assertEqual(
            report["second_round_evidence_reconciliations"],
            {
                "retain_existing": 4,
                "correct_retained_sample": 5,
                "supersede_event": 1,
            },
        )


    def test_production_integration_rejects_unknown_superseded_event_id(self):
        from unittest.mock import patch

        previous_first = read_previous_first()
        previous_second = read_previous_second()

        fake = reconcile_french_production_source(
            self.fixture,
            previous_first,
            previous_second,
        )
        fake.report["superseded_second_round_event_ids"] = ["0" * 64]

        with patch(
            "rehearse_fr_poll_migration.reconcile_french_production_source",
            return_value=fake,
        ):
            with self.assertRaisesRegex(
                ValueError,
                "reported unknown superseded second-round event IDs",
            ):
                integrate_french_migration_source(
                    self.fixture,
                    previous_first,
                    previous_second,
                    [],
                )

    def test_production_integration_rejects_superseded_event_still_retained(self):
        from unittest.mock import patch

        previous_first = read_previous_first()
        previous_second = read_previous_second()

        fake = reconcile_french_production_source(
            self.fixture,
            previous_first,
            previous_second,
        )

        previous_ids = {
            event["event_id"]
            for event in previous_second
        }
        final_ids = {
            event["event_id"]
            for event in fake.second_round_events
        }
        retained_id = sorted(previous_ids & final_ids)[0]

        fake.report["superseded_second_round_event_ids"] = [retained_id]

        with patch(
            "rehearse_fr_poll_migration.reconcile_french_production_source",
            return_value=fake,
        ):
            with self.assertRaisesRegex(
                ValueError,
                "retained an event reported as superseded",
            ):
                integrate_french_migration_source(
                    self.fixture,
                    previous_first,
                    previous_second,
                    [],
                )

    def test_historical_fixture_accepts_exact_registered_successor_after_supersession(self):
        previous_first = json.loads(
            PRE_EXPANSION_FIRST_ROUND.read_text(encoding="utf-8")
        )
        payload = json.loads(
            (ROOT / "second_round_polls.json").read_text(encoding="utf-8")
        )
        previous_second = payload["events"]

        historical_fixture = load_mediawiki_fixture(
            FRENCH_FIXTURE,
            238906992,
        )

        result = reconcile_french_production_source(
            historical_fixture,
            previous_first,
            previous_second,
        )

        after = {
            event["event_id"]: event
            for event in result.second_round_events
        }

        self.assertNotIn(SUPERSEDED_IFOP_EVENT_ID, after)
        self.assertIn(REPLACEMENT_IFOP_EVENT_ID, after)

    def test_historical_fixture_rejects_missing_registered_successor(self):
        previous_first = json.loads(
            PRE_EXPANSION_FIRST_ROUND.read_text(encoding="utf-8")
        )
        payload = json.loads(
            (ROOT / "second_round_polls.json").read_text(encoding="utf-8")
        )
        previous_second = [
            event
            for event in payload["events"]
            if event["event_id"] != REPLACEMENT_IFOP_EVENT_ID
        ]

        historical_fixture = load_mediawiki_fixture(
            FRENCH_FIXTURE,
            238906992,
        )

        with self.assertRaisesRegex(
            RehearsalError,
            "reviewed mapping supersession replacement is absent",
        ):
            reconcile_french_production_source(
                historical_fixture,
                previous_first,
                previous_second,
            )

    def test_historical_fixture_rejects_mutated_registered_successor(self):
        previous_first = json.loads(
            PRE_EXPANSION_FIRST_ROUND.read_text(encoding="utf-8")
        )
        payload = json.loads(
            (ROOT / "second_round_polls.json").read_text(encoding="utf-8")
        )
        previous_second = json.loads(json.dumps(payload["events"]))

        replacement = next(
            event
            for event in previous_second
            if event["event_id"] == REPLACEMENT_IFOP_EVENT_ID
        )
        replacement["sample_size"] = 1839

        historical_fixture = load_mediawiki_fixture(
            FRENCH_FIXTURE,
            238906992,
        )

        with self.assertRaisesRegex(
            RehearsalError,
            "reviewed mapping supersession replacement facts changed",
        ):
            reconcile_french_production_source(
                historical_fixture,
                previous_first,
                previous_second,
            )

    def test_current_evidence_application_is_idempotent_on_second_pass(self):
        previous_first = read_previous_first()
        previous_second = read_previous_second()

        first = reconcile_french_production_source(
            self.fixture,
            previous_first,
            previous_second,
        )

        second = reconcile_french_production_source(
            self.fixture,
            first.first_round_events,
            first.second_round_events,
        )

        first_first = {
            event["event_id"]: event
            for event in first.first_round_events
        }
        second_first = {
            event["event_id"]: event
            for event in second.first_round_events
        }
        first_second = {
            event["event_id"]: event
            for event in first.second_round_events
        }
        second_second = {
            event["event_id"]: event
            for event in second.second_round_events
        }

        self.assertEqual(second_first, first_first)
        self.assertEqual(second_second, first_second)
        self.assertEqual(
            second.report["superseded_second_round_event_ids"],
            [],
        )

    def test_historical_fixture_post_evidence_replay_is_exact_noop_for_all_ten_records(self):
        previous_first = json.loads(
            PRE_EXPANSION_FIRST_ROUND.read_text(encoding="utf-8")
        )
        payload = json.loads(
            (ROOT / "second_round_polls.json").read_text(encoding="utf-8")
        )
        previous_second = payload["events"]

        historical_fixture = load_mediawiki_fixture(
            FRENCH_FIXTURE,
            238906992,
        )

        result = reconcile_french_production_source(
            historical_fixture,
            previous_first,
            previous_second,
        )

        before_first = {
            event["event_id"]: event
            for event in previous_first
        }
        after_first = {
            event["event_id"]: event
            for event in result.first_round_events
        }
        before_second = {
            event["event_id"]: event
            for event in previous_second
        }
        after_second = {
            event["event_id"]: event
            for event in result.second_round_events
        }

        self.assertEqual(after_first, before_first)
        self.assertEqual(after_second, before_second)
        self.assertEqual(
            result.report["second_round_evidence_already_applied"],
            {
                "retain_existing": 4,
                "correct_retained_sample": 5,
                "supersede_event": 1,
            },
        )
        self.assertEqual(
            result.report["superseded_second_round_event_ids"],
            [],
        )

    def test_historical_fixture_rejects_mixed_pre_and_post_evidence_state(self):
        previous_first = json.loads(
            PRE_EXPANSION_FIRST_ROUND.read_text(encoding="utf-8")
        )
        payload = json.loads(
            (ROOT / "second_round_polls.json").read_text(encoding="utf-8")
        )
        previous_second = json.loads(json.dumps(payload["events"]))

        pre_transition = {
            event["event_id"]: event
            for event in read_previous_second()
        }

        corrected_id = (
            "f7a3b8a301038c0e4233e412894d9c43e1ebf44e9a68243a145cdc2b8f4c3436"
        )

        previous_second = [
            pre_transition[corrected_id]
            if event["event_id"] == corrected_id
            else event
            for event in previous_second
        ]

        historical_fixture = load_mediawiki_fixture(
            FRENCH_FIXTURE,
            238906992,
        )

        with self.assertRaisesRegex(
            RehearsalError,
            "mixed second-round evidence lifecycle state",
        ):
            reconcile_french_production_source(
                historical_fixture,
                previous_first,
                previous_second,
            )

    def test_historical_fixture_rejects_both_superseded_and_replacement_ids(self):
        previous_first = json.loads(
            PRE_EXPANSION_FIRST_ROUND.read_text(encoding="utf-8")
        )
        payload = json.loads(
            (ROOT / "second_round_polls.json").read_text(encoding="utf-8")
        )
        previous_second = json.loads(json.dumps(payload["events"]))

        old_event = next(
            event
            for event in read_previous_second()
            if event["event_id"] == SUPERSEDED_IFOP_EVENT_ID
        )
        previous_second.append(old_event)

        historical_fixture = load_mediawiki_fixture(
            FRENCH_FIXTURE,
            238906992,
        )

        with self.assertRaisesRegex(
            RehearsalError,
            "second-round evidence supersession contains both old and replacement event IDs",
        ):
            reconcile_french_production_source(
                historical_fixture,
                previous_first,
                previous_second,
            )

    def test_historical_fixture_rejects_mutated_corrected_event_facts(self):
        previous_first = json.loads(
            PRE_EXPANSION_FIRST_ROUND.read_text(encoding="utf-8")
        )
        payload = json.loads(
            (ROOT / "second_round_polls.json").read_text(encoding="utf-8")
        )
        previous_second = json.loads(json.dumps(payload["events"]))

        corrected_id = (
            "f7a3b8a301038c0e4233e412894d9c43e1ebf44e9a68243a145cdc2b8f4c3436"
        )
        corrected = next(
            event
            for event in previous_second
            if event["event_id"] == corrected_id
        )
        corrected["sample_size"] = 813

        historical_fixture = load_mediawiki_fixture(
            FRENCH_FIXTURE,
            238906992,
        )

        with self.assertRaisesRegex(
            RehearsalError,
            "second-round evidence corrected event facts changed",
        ):
            reconcile_french_production_source(
                historical_fixture,
                previous_first,
                previous_second,
            )

    def test_historical_fixture_rejects_mutated_replacement_provenance(self):
        previous_first = json.loads(
            PRE_EXPANSION_FIRST_ROUND.read_text(encoding="utf-8")
        )
        payload = json.loads(
            (ROOT / "second_round_polls.json").read_text(encoding="utf-8")
        )
        previous_second = json.loads(json.dumps(payload["events"]))

        replacement = next(
            event
            for event in previous_second
            if event["event_id"] == REPLACEMENT_IFOP_EVENT_ID
        )
        replacement["migration_source_locator"] = "FR-R4r999"

        historical_fixture = load_mediawiki_fixture(
            FRENCH_FIXTURE,
            238906992,
        )

        with self.assertRaisesRegex(
            RehearsalError,
            "second-round evidence replacement provenance changed",
        ):
            reconcile_french_production_source(
                historical_fixture,
                previous_first,
                previous_second,
            )

    def test_five_odoxa_events_only_change_sample_size(self):
        previous_first = read_previous_first()
        previous_second = read_previous_second()

        result = reconcile_french_production_source(
            self.fixture,
            previous_first,
            previous_second,
        )

        before = {
            event["event_id"]: event
            for event in previous_second
        }
        after = {
            event["event_id"]: event
            for event in result.second_round_events
        }

        common_ids = set(before) & set(after)

        changed = {
            event_id
            for event_id in common_ids
            if event_facts(before[event_id]) != event_facts(after[event_id])
        }

        self.assertEqual(
            changed,
            set(RETAINED_SAMPLE_CORRECTIONS),
        )

        for event_id, sample_size in RETAINED_SAMPLE_CORRECTIONS.items():
            with self.subTest(event_id=event_id):
                old = before[event_id]
                new = after[event_id]

                self.assertEqual(new["event_id"], event_id)
                self.assertEqual(new["pollster"], old["pollster"])
                self.assertEqual(
                    new["fieldwork_start"],
                    old["fieldwork_start"],
                )
                self.assertEqual(
                    new["fieldwork_end"],
                    old["fieldwork_end"],
                )
                self.assertEqual(
                    new["candidates"],
                    old["candidates"],
                )
                self.assertEqual(
                    new["source_url"],
                    old["source_url"],
                )
                self.assertEqual(new["sample_size"], sample_size)

        for event_id in SOURCE_DRIFT_ONLY_RETAINED:
            with self.subTest(source_drift_only_event_id=event_id):
                self.assertEqual(
                    event_facts(after[event_id]),
                    event_facts(before[event_id]),
                )


class Notice10393SampleBaseTests(unittest.TestCase):
    revision = 241955474

    @classmethod
    def setUpClass(cls):
        cls.review = json.loads(NOTICE_10393_REVIEW.read_text(encoding="utf-8"))
        fixtures = ROOT / "test_fixtures/fr27_polling"
        raw = gzip.decompress((fixtures / f"fr_mediawiki_{cls.revision}.json.gz").read_bytes())
        if hashlib.sha256(raw).hexdigest() != cls.review["fixture_sha256"]:
            raise AssertionError("Notice 10393 MediaWiki fixture hash changed")
        parsed = json.loads(raw)["parse"]
        if parsed["revid"] != cls.revision or cls.review["revision_id"] != cls.revision:
            raise AssertionError("Notice 10393 revision changed")
        rows = parse_french_frozen_fixture(parsed)
        cls.rows = {
            round_name: [
                row for row in rows[round_name]
                if row["fieldwork_start"] == "2026-11-18" and row["pollster"] == "Harris"
            ]
            for round_name in (FIRST_ROUND, SECOND_ROUND)
        }
        configurations = {
            record["pinned_locator"]: record for record in cls.review["configurations"]
        }
        cls.prior = {FIRST_ROUND: [], SECOND_ROUND: []}
        for round_name, round_rows in cls.rows.items():
            for row in round_rows:
                record = configurations[row["source_locator"]]
                previous = {
                    **row, "event_id": record["event_id"], "source_url": record["previous_source_url"],
                    "sample_size": 2088, "sample_scope": "reported",
                }
                if exact_factual_key(previous) != factual_key_from_dict(
                    record["previous_factual_key"], "pinned historical Notice 10393 ballot"
                ):
                    raise AssertionError("Notice 10393 published facts differ from pinned live scores")
                cls.prior[round_name].append(previous)
        cls.pdf = fixtures / "commission_10393_original.pdf"

    def test_original_document_authenticates_all_configurations_and_sample_bases(self):
        self.assertEqual(hashlib.sha256(self.pdf.read_bytes()).hexdigest(), self.review["document_sha256"])
        reader = PdfReader(self.pdf)
        self.assertEqual(len(reader.pages), 66)
        method = reader.pages[2].extract_text()
        self.assertRegex(method, r"2 088 personnes\s+inscrites sur les listes")
        self.assertRegex(method, r"Toluna Harris Interactive pour M6, RTL et\s+L’Express")
        self.assertRegex(method, r"18 au 19\s+novembre 2026")
        expected = [(38, 1460), (41, 1451), (44, 1453), (50, 1208)]
        bases = {
            record["pdf_page"]: (
                record["respondent_bases"]["expressed_certain_voters"]
                if "respondent_bases" in record else record["sample_size"]
            )
            for record in self.review["configurations"]
        }
        self.assertEqual(list(bases.items()), expected)
        rows_by_locator = {row["source_locator"]: row for rows in self.rows.values() for row in rows}
        for record in self.review["configurations"]:
            page = record["pdf_page"]
            with self.subTest(page=page):
                text = reader.pages[page - 1].extract_text(extraction_mode="layout")
                base = f'{bases[page]:,}'.replace(",", r"\s+")
                self.assertRegex(text, rf"soit\s+{base}\s+personnes")
                self.assertIn("ayant exprimé une intention de vote", text)
                row = rows_by_locator[record["pinned_locator"]]
                for candidate in row["candidates"]:
                    self.assertRegex(
                        text, rf'{re.escape(candidate["name"])}\s+{candidate["score"]}\b',
                    )

    def test_sample_only_correction_is_idempotent_and_does_not_use_locator(self):
        rows = {
            round_name: [{**row, "source_locator": "moved-" + row["source_locator"]} for row in values]
            for round_name, values in self.rows.items()
        }
        first, second, handled, corrected = reconcile_sample_bases(
            rows, self.revision, self.prior[FIRST_ROUND], self.prior[SECOND_ROUND],
        )
        expected_first = [
            {**event, "sample_scope": "registered_voters",
             "respondent_bases": {"expressed_certain_voters": base}}
            for event, base in zip(self.prior[FIRST_ROUND], (1460, 1451, 1453), strict=True)
        ]
        expected_second = [
            {**self.prior[SECOND_ROUND][0], "sample_size": 1208, "sample_scope": "matchup_respondents"}
        ]
        self.assertEqual(len(handled), 4)
        self.assertEqual(len(set(handled.values())), 4)
        self.assertEqual(set(corrected), {event["event_id"] for event in first})
        self.assertEqual((first, second), (expected_first, expected_second))
        self.assertEqual(
            reconcile_sample_bases(rows, self.revision, first, second),
            (first, second, handled, []),
        )
        archived_revision = 241704906
        archived_path = ROOT / f"test_fixtures/fr27_polling/fr_mediawiki_{archived_revision}.json.gz"
        archived = json.loads(gzip.decompress(archived_path.read_bytes()))["parse"]
        self.assertEqual(archived["revid"], archived_revision)
        archived_rows = parse_french_frozen_fixture(archived)
        old_first, old_second, old_handled, old_corrected = reconcile_sample_bases(
            archived_rows, archived_revision, first, second,
        )
        self.assertEqual((old_first, old_second), (first, second))
        self.assertEqual(set(old_handled.values()), set(handled.values()))
        self.assertEqual(old_corrected, [])
        self.assertEqual(
            reconcile_sample_bases(
                {FIRST_ROUND: [], SECOND_ROUND: []}, archived_revision, [], second,
            ),
            ([], second, {}, []),
        )

    def test_commissioner_attribution_accepts_reviewed_labels_for_each_round(self):
        old_first, old_second = self.prior[FIRST_ROUND], self.prior[SECOND_ROUND]
        first, second, original_keys, _ = reconcile_sample_bases(
            self.rows, self.revision, old_first, old_second,
        )
        label = "Harris pour M6, RTL et L'Express"
        source_url = self.review["document_url"]
        rows = {
            FIRST_ROUND: [{**row, "source_url": source_url, "pollster": label}
                          for row in self.rows[FIRST_ROUND]],
            SECOND_ROUND: [{**row, "source_url": source_url, "pollster": "Harris pour M6 et RTL"}
                           for row in self.rows[SECOND_ROUND]],
        }
        before = copy.deepcopy(rows)
        expected = {
            exact_factual_key(row): original_keys[exact_factual_key(old)]
            for round_name, incoming in rows.items()
            for row, old in zip(incoming, self.rows[round_name], strict=True)
        }
        self.assertEqual(
            reconcile_sample_bases(rows, self.revision, first, second),
            (first, second, expected, []),
        )
        self.assertEqual(rows, before)
        for change in (
            {"source_url": self.review["source_url"]},
            {"source_url": "https://example.test/10393.pdf"},
            {"pollster": label.lower()},
            {"sample_size": 2089},
            {"respondent_bases": {"expressed_certain_voters": 1460}},
            {"fieldwork_start": "2026-11-17"},
        ):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "Notice 10393"):
                altered = copy.deepcopy(rows)
                altered[FIRST_ROUND][0].update(change)
                reconcile_sample_bases(altered, self.revision, first, second)
        altered = copy.deepcopy(rows)
        altered[FIRST_ROUND][0]["candidates"][0]["score"] += 1
        with self.assertRaisesRegex(ValueError, "Notice 10393"):
            reconcile_sample_bases(altered, self.revision, first, second)
        for attribution in (label, "Harris pour M6, RTL et L’Express"):
            updated = {**rows, SECOND_ROUND: [{**rows[SECOND_ROUND][0], "pollster": attribution}]}
            result = reconcile_sample_bases(updated, self.revision, first, second)
            self.assertEqual(result[:2], (first, second))
            self.assertEqual(set(result[2].values()), set(original_keys.values()))
        for change in (
            {"pollster": "Harris pour M6 et un autre commanditaire"},
            {"source_url": self.review["source_url"]},
            {"sample_size": 1209},
        ):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "Notice 10393"):
                altered = copy.deepcopy(rows)
                altered[SECOND_ROUND][0].update(change)
                reconcile_sample_bases(altered, self.revision, first, second)
        duplicate = {**rows, FIRST_ROUND: [*rows[FIRST_ROUND], self.rows[FIRST_ROUND][0]]}
        with self.assertRaisesRegex(ValueError, "duplicate source representations"):
            reconcile_sample_bases(duplicate, self.revision, first, second)

    def test_altered_rows_and_duplicates_cannot_enter_the_mapping(self):
        for mutation in ("score", "sample", "provenance", "duplicate", "missing"):
            with self.subTest(mutation=mutation):
                rows = copy.deepcopy(self.rows)
                runoff = rows[SECOND_ROUND][0]
                if mutation == "score":
                    runoff["candidates"][0]["score"] += 1
                elif mutation == "sample":
                    runoff["sample_size"] = 2088
                elif mutation == "provenance":
                    runoff["source_url"] = "https://example.org/another-harris-survey"
                elif mutation == "duplicate":
                    rows[SECOND_ROUND].append({**runoff, "source_locator": "duplicate"})
                else:
                    rows[SECOND_ROUND].clear()
                with self.assertRaisesRegex(ValueError, "Notice 10393"):
                    reconcile_sample_bases(
                        rows, self.revision, self.prior[FIRST_ROUND], self.prior[SECOND_ROUND],
                    )
        duplicate_prior = {**self.prior[SECOND_ROUND][0], "event_id": "f" * 64}
        with self.assertRaisesRegex(ValueError, "retained configurations"):
            reconcile_sample_bases(
                self.rows, self.revision, self.prior[FIRST_ROUND],
                self.prior[SECOND_ROUND] + [duplicate_prior],
            )

    def test_corrected_and_legacy_retained_bases_are_authenticated(self):
        first, second, _, _ = reconcile_sample_bases(
            self.rows, self.revision, self.prior[FIRST_ROUND], self.prior[SECOND_ROUND],
        )
        for label, base in (
            ("missing", {}),
            ("null", {"respondent_bases": None}),
            ("different ballot", {"respondent_bases": {"expressed_certain_voters": 1451}}),
            ("incorrect type", {"respondent_bases": {"expressed_certain_voters": 1460.0}}),
            ("unexpected base", {"respondent_bases": {"expressed_certain_voters": 1460, "adults": 2378}}),
        ):
            corrected = {k: v for k, v in first[0].items() if k != "respondent_bases"}
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, "retained facts"):
                reconcile_sample_bases(
                    self.rows, self.revision, [{**corrected, **base}, *first[1:]], second,
                )
        legacy_with_metadata = {**self.prior[FIRST_ROUND][0], "respondent_bases": first[0]["respondent_bases"]}
        with self.assertRaisesRegex(ValueError, "retained facts"):
            reconcile_sample_bases(
                self.rows, self.revision, [legacy_with_metadata, *self.prior[FIRST_ROUND][1:]], second,
            )

    def test_registry_coverage_requires_the_exact_document_and_all_four_ballots(self):
        first, second, _, _ = reconcile_sample_bases(
            self.rows, self.revision, self.prior[FIRST_ROUND], self.prior[SECOND_ROUND],
        )
        notice = {
            "notice_id": "commission:10393", "institute": "Harris Interactive",
            "listed_date": "2026-11-23", "resolved_url": self.review["document_url"],
            "classification": "eligible", "content_sha256": self.review["document_sha256"],
            "confirmed_rounds": [FIRST_ROUND, SECOND_ROUND],
            "survey_metadata": {"fieldwork_start": "2026-11-18", "fieldwork_end": "2026-11-19"},
        }
        registry = {"notices": [notice]}
        reconcile_notice_coverage(registry, first + second)
        self.assertEqual(notice["coverage"]["state"], "reconciled")
        self.assertEqual(notice["coverage"]["matched_event_ids"],
                         sorted(event["event_id"] for event in first + second))
        reconcile_notice_coverage(registry, first)
        self.assertEqual(notice["coverage"]["state"], "unresolved")
        for base in ({}, {"expressed_certain_voters": 1451}):
            tampered = {**first[0], "respondent_bases": base}
            reconcile_notice_coverage(registry, [tampered, *first[1:], *second])
            self.assertEqual(notice["coverage"]["state"], "unresolved")
        notice["content_sha256"] = "0" * 64
        reconcile_notice_coverage(registry, first + second)
        self.assertEqual(notice["coverage"]["state"], "unresolved")


if __name__ == "__main__":
    unittest.main()
