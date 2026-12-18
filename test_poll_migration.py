"""Frozen, offline continuity gates for the FR27 French-source migration."""

from __future__ import annotations

import copy
import gzip
import hashlib
import io
import json
import re
import subprocess
import sys
import unittest
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import build_fr27_poll_migration_registry as registry_builder
import pandas as pd
from lxml import html as lxml_html
from fetch_polls import (
    SECOND_ROUND,
    integrate_french_migration_source,
    make_event_id,
    make_scenario_key,
    validate_second_round_event,
)
from poll_contract import FIRST_ROUND, PollContractError, validate_poll_events
from poll_migration import (
    ENGLISH_FIXTURE,
    FRENCH_FIXTURE,
    POST_AUDIT_HOLLANDE_LE_PEN_LOCATOR,
    POST_AUDIT_PHILIPPE_MELENCHON_LOCATOR,
    _candidate_from_link,
    _french_first_round_table_plan,
    _french_runoff_table_plan,
    _header_candidate,
    _header_value,
    _matching_candidate_colspan_groups,
    _read_french_first_round_table,
    _row_candidate,
    _reviewed_ineligible_first_round_table,
    _preceding_heading,
    _section_heading,
    _validate_first_round_candidate_headers,
    apply_wave_scoped_pollster_alias,
    candidate_identity,
    canonical_french_runoff_heading,
    exact_factual_key,
    load_mediawiki_fixture,
    load_migration_registry,
    merge_previous_second_round_events,
    parse_english_frozen_first_round,
    parse_english_frozen_second_round,
    parse_french_frozen_fixture,
    pollster_identity,
    reconcile_runoff_continuity,
    review_anchor,
    reviewed_candidate_name,
    validate_migration_registry,
)
from rehearse_fr_poll_migration import (
    EVENT_ID_CONTRACT_PROBES,
    PHASE4_PRODUCTION_MODIFICATION_FILES,
    PHASE4_PROTECTED_LOGIC_SHA256,
    REVIEWED_POST_AUDIT_FRENCH_FIXTURE,
    REVIEWED_POST_AUDIT_FRENCH_REVISION,
    RehearsalError,
    SourceDriftError,
    _assert_production_source_structure,
    phase4a_cutover_contract,
    reconcile_french_production_source,
    rehearse_migration,
)


ROOT = Path(__file__).parent
NOTICE_10400_URL = (
    "https://www.commission-des-sondages.fr/notices/files/notices/2026/"
    "novembre/10400-pres-iv-vague-5-opinionway-26-novembre.pdf"
)
PRE_CUTOVER_FIRST_ROUND = (
    ROOT / "test_fixtures/fr27_polling/pre_cutover_first_round_203.json"
)
PRE_CUTOVER_SECOND_ROUND = (
    ROOT / "test_fixtures/fr27_polling/pre_cutover_second_round_38.json"
)
PRE_CUTOVER_COMMISSION_REGISTRY = (
    ROOT / "test_fixtures/fr27_polling/pre_cutover_commission_notice_registry.json"
)


POST_AUDIT_FIRST_ROUND = (
    ROOT / "test_fixtures/fr27_polling/post_audit_first_round_9579b90.json"
)
POST_AUDIT_SECOND_ROUND = (
    ROOT / "test_fixtures/fr27_polling/post_audit_second_round_9579b90.json"
)

def read_json(name: str) -> object:
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def read_pre_cutover_first_round() -> list[dict]:
    payload = json.loads(PRE_CUTOVER_FIRST_ROUND.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise AssertionError("frozen pre-cutover first-round fixture is malformed")
    return payload


def read_pre_cutover_second_round() -> list[dict]:
    payload = json.loads(PRE_CUTOVER_SECOND_ROUND.read_text(encoding="utf-8"))
    events = payload.get("events") if isinstance(payload, dict) else None
    if not isinstance(events, list):
        raise AssertionError("frozen pre-cutover second-round fixture is malformed")
    return events


def read_post_audit_first_round() -> list[dict]:
    payload = json.loads(POST_AUDIT_FIRST_ROUND.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise AssertionError("frozen post-audit first-round fixture is malformed")
    return payload


def read_post_audit_second_round_payload() -> dict:
    payload = json.loads(POST_AUDIT_SECOND_ROUND.read_text(encoding="utf-8"))
    events = payload.get("events") if isinstance(payload, dict) else None
    if not isinstance(events, list):
        raise AssertionError("frozen post-audit second-round fixture is malformed")
    return payload


def read_post_audit_second_round() -> list[dict]:
    return read_post_audit_second_round_payload()["events"]

def rehearse_pre_cutover(parsed: dict):
    return rehearse_migration(
        parsed,
        current_first=read_pre_cutover_first_round(),
        current_second=read_pre_cutover_second_round(),
    )


def post_audit_french_row_fixture() -> dict:
    parsed = copy.deepcopy(load_mediawiki_fixture(FRENCH_FIXTURE, 238906992))
    document = lxml_html.fromstring(parsed["text"])
    rows = document.xpath("//table")[0].xpath(".//tr[td]")
    template = next(
        row
        for row in rows
        if row.xpath("./td")
        and "Verian" in row.xpath("./td")[0].text_content()
    )
    new_row = copy.deepcopy(template)
    cells = new_row.xpath("./td")
    cells[0].clear()
    pollster_link = lxml_html.Element("a")
    pollster_link.set("href", "https://example.test/post-audit-french-poll")
    pollster_link.text = "Ipsos"
    cells[0].append(pollster_link)
    cells[1].clear()
    cells[1].text = "20-21 août"
    cells[2].clear()
    cells[2].text = "1 111"
    template.addprevious(new_row)
    parsed["text"] = lxml_html.tostring(document, encoding="unicode")
    parsed["revid"] = 238906993
    return parsed


def post_audit_hollande_runoff_fixture() -> dict:
    parsed = copy.deepcopy(load_mediawiki_fixture(FRENCH_FIXTURE, 238906992))
    sections = parsed["tocdata"]["sections"]
    ruffin_index = next(
        index
        for index, section in enumerate(sections)
        if section["line"] == "Hypothèse Ruffin – Le Pen"
    )
    sections.insert(
        ruffin_index + 1,
        {
            "tocLevel": 3,
            "hLevel": 4,
            "line": "Hypothèse Hollande – Le Pen",
            "number": "4.1.7",
            "index": "17",
            "anchor": "Hypothèse_Hollande_–_Le_Pen",
        },
    )

    document = lxml_html.fromstring(parsed["text"])
    ruffin_table = document.xpath("//table")[11]
    heading = lxml_html.fragment_fromstring(
        '<div class="mw-heading mw-heading4">'
        '<h4 id="Hypothèse_Hollande_–_Le_Pen">'
        "Hypothèse Hollande – Le Pen"
        "</h4></div>"
    )
    table = lxml_html.fragment_fromstring(
        """
        <table class="wikitable">
          <tbody>
            <tr>
              <th rowspan="3">Sondeur</th>
              <th rowspan="3">Dates</th>
              <th rowspan="3">Échantillon</th>
              <th></th>
              <th></th>
            </tr>
            <tr>
              <th><a href="/wiki/François_Hollande">Hollande</a> (PS)</th>
              <th><a href="/wiki/Marine_Le_Pen">Le Pen</a> (RN)</th>
            </tr>
            <tr><td></td><td></td></tr>
            <tr>
              <td><a href="https://example.test/hollande-le-pen">Ifop</a></td>
              <td>24 - 25 août 2026</td>
              <td>1 598</td>
              <td>46</td>
              <td>54</td>
            </tr>
          </tbody>
        </table>
        """
    )
    ruffin_table.addnext(heading)
    heading.addnext(table)
    parsed["text"] = lxml_html.tostring(document, encoding="unicode")
    parsed["revid"] = 238978513
    return parsed


def post_audit_hollande_reordered_runoff_fixture() -> dict:
    parsed = post_audit_hollande_runoff_fixture()

    sections = parsed["tocdata"]["sections"]
    hollande = next(
        section
        for section in sections
        if section["line"] == "Hypothèse Hollande – Le Pen"
    )
    sections.remove(hollande)
    glucksmann_index = next(
        index
        for index, section in enumerate(sections)
        if section["line"] == "Hypothèse Glucksmann – Le Pen"
    )
    sections.insert(glucksmann_index + 1, hollande)

    document = lxml_html.fromstring(parsed["text"])
    tables = document.xpath("//table")
    glucksmann_table = tables[7]
    hollande_table = tables[12]
    hollande_heading = document.xpath(
        '//h4[@id="Hypothèse_Hollande_–_Le_Pen"]'
    )[0].getparent()

    hollande_heading.getparent().remove(hollande_heading)
    hollande_table.getparent().remove(hollande_table)
    glucksmann_table.addnext(hollande_heading)
    hollande_heading.addnext(hollande_table)

    parsed["text"] = lxml_html.tostring(document, encoding="unicode")
    parsed["revid"] = 239047490
    return parsed


def post_audit_philippe_melenchon_runoff_fixture() -> dict:
    parsed = copy.deepcopy(
        load_mediawiki_fixture(
            REVIEWED_POST_AUDIT_FRENCH_FIXTURE,
            REVIEWED_POST_AUDIT_FRENCH_REVISION,
        )
    )

    sections = parsed["tocdata"]["sections"]
    hollande_index = next(
        index
        for index, section in enumerate(sections)
        if section["line"] == "Hypothèse Hollande – Le Pen"
    )

    sections.insert(
        hollande_index + 1,
        {
            "tocLevel": 3,
            "hLevel": 4,
            "line": "Hypothèse Philippe – Mélenchon",
            "number": "4.1.8",
            "index": "18",
            "anchor": "Hypothèse_Philippe_–_Mélenchon",
        },
    )

    document = lxml_html.fromstring(parsed["text"])

    hollande_heading = document.xpath(
        '//h4[@id="Hypothèse_Hollande_–_Le_Pen"]'
    )[0].getparent()

    hollande_table = hollande_heading.getnext()

    heading = lxml_html.fragment_fromstring(
        '<div class="mw-heading mw-heading4">'
        '<h4 id="Hypothèse_Philippe_–_Mélenchon">'
        "Hypothèse Philippe – Mélenchon"
        "</h4></div>"
    )

    table = lxml_html.fragment_fromstring(
        """
        <table class="wikitable">
          <tbody>
            <tr>
              <th rowspan="3">Sondeur</th>
              <th rowspan="3">Dates</th>
              <th rowspan="3">Échantillon</th>
              <th></th>
              <th></th>
            </tr>
            <tr>
              <th>
                <a href="/wiki/%C3%89douard_Philippe">Philippe</a>
                (HOR)
              </th>
              <th>
                <a href="/wiki/Jean-Luc_M%C3%A9lenchon">Mélenchon</a>
                (LFI)
              </th>
            </tr>
            <tr><td></td><td></td></tr>
            <tr>
              <td>
                <a href="https://www.commission-des-sondages.fr/notices/files/notices/2026/septembre/10270-pres-iv-yougov-huffpost-23-septembre.pdf">
                  YouGov
                </a>
              </td>
              <td>17 - 21 septembre</td>
              <td>1 103</td>
              <td>61</td>
              <td>39</td>
            </tr>
          </tbody>
        </table>
        """
    )

    hollande_table.addnext(heading)
    heading.addnext(table)

    parsed["text"] = lxml_html.tostring(
        document,
        encoding="unicode",
    )

    # Keep this synthetic fixture immediately after the reviewed
    # post-audit baseline.  Live-source validation below exercises
    # the actual current revision independently.
    parsed["revid"] = REVIEWED_POST_AUDIT_FRENCH_REVISION + 1

    return parsed


def post_audit_melenchon_philippe_runoff_fixture() -> dict:
    parsed = post_audit_philippe_melenchon_runoff_fixture()
    section = next(
        section
        for section in parsed["tocdata"]["sections"]
        if section["line"] == "Hypothèse Philippe – Mélenchon"
    )
    section["line"] = "Hypothèse Mélenchon – Philippe"
    section["anchor"] = "Hypothèse_Mélenchon_–_Philippe"

    document = lxml_html.fromstring(parsed["text"])
    heading = document.xpath(
        '//h4[@id="Hypothèse_Philippe_–_Mélenchon"]'
    )[0]
    heading.set("id", "Hypothèse_Mélenchon_–_Philippe")
    heading.text = "Hypothèse Mélenchon – Philippe"
    table = heading.getparent().getnext()

    candidate_header_row = table.xpath(".//tr")[1]
    candidate_headers = candidate_header_row.xpath("./th")
    for header in candidate_headers:
        candidate_header_row.remove(header)
    for header in reversed(candidate_headers):
        candidate_header_row.append(header)

    data_row = table.xpath(".//tr")[3]
    score_cells = data_row.xpath("./td")[3:]
    for cell in score_cells:
        data_row.remove(cell)
    for cell in reversed(score_cells):
        data_row.append(cell)

    parsed["text"] = lxml_html.tostring(document, encoding="unicode")
    return parsed


def minimal_named_candidate_fixture(order: tuple[str, ...]) -> dict:
    parsed = copy.deepcopy(
        load_mediawiki_fixture(
            REVIEWED_POST_AUDIT_FRENCH_FIXTURE,
            REVIEWED_POST_AUDIT_FRENCH_REVISION,
        )
    )
    document = lxml_html.fromstring(parsed["text"])
    candidates = {
        "Ruffin": ("/wiki/Fran%C3%A7ois_Ruffin", "6"),
        "Attal": ("/wiki/Gabriel_Attal", "14"),
        "Le Pen": ("/wiki/Marine_Le_Pen", "35"),
        "Lisnard": ("/wiki/David_Lisnard", "3"),
    }
    image_headers = "".join("<th></th>" for _candidate in order)
    name_headers = "".join(
        f'<th><a href="{candidates[name][0]}">{name}</a></th>'
        for name in order
    )
    score_cells = "".join(f"<td>{candidates[name][1]}</td>" for name in order)
    replacement = lxml_html.fragment_fromstring(
        "<table class='wikitable'><tbody>"
        "<tr><th rowspan='2'>Sondeur</th><th rowspan='2'>Dates</th>"
        "<th rowspan='2'>Échantillon</th>"
        f"{image_headers}</tr><tr>{name_headers}</tr>"
        "<tr><td><a href='https://example.test/structural-layout'>Ipsos</a></td>"
        f"<td>1 - 2 septembre</td><td>1 234</td>{score_cells}</tr>"
        "</tbody></table>"
    )
    original = document.xpath("//table")[0]
    original.getparent().replace(original, replacement)
    parsed["text"] = lxml_html.tostring(document, encoding="unicode")
    parsed["revid"] += 1
    return parsed


def added_unused_named_candidate_fixture() -> dict:
    parsed = copy.deepcopy(
        load_mediawiki_fixture(
            REVIEWED_POST_AUDIT_FRENCH_FIXTURE,
            REVIEWED_POST_AUDIT_FRENCH_REVISION,
        )
    )
    document = lxml_html.fromstring(parsed["text"])
    table = document.xpath("//table")[0]
    header_rows = [
        row
        for row in table.xpath("./thead/tr | ./tbody/tr | ./tr")
        if not row.xpath("./td")
    ]
    named_count = len(header_rows[1].xpath("./th"))
    image_header = lxml_html.Element("th")
    candidate_header = lxml_html.Element("th")
    candidate_link = lxml_html.Element("a", href="/wiki/David_Lisnard")
    candidate_link.text = "Lisnard (LR)"
    candidate_header.append(candidate_link)
    other_header = header_rows[0].xpath("./th")[-1]
    other_header.addprevious(image_header)
    header_rows[1].append(candidate_header)
    for row in table.xpath(".//tr[td]"):
        if len(row.xpath("./td")) >= 3 + named_count:
            row.insert(3 + named_count, lxml_html.Element("td"))
    parsed["text"] = lxml_html.tostring(document, encoding="unicode")
    parsed["revid"] += 1
    return parsed


def key_dict(record: dict, field: str = "canonical_factual_key") -> dict:
    return record[field]


def reviewed_records(
    registry: dict, *, start: str, pollster: str, round_name: str = FIRST_ROUND
) -> list[dict]:
    return [
        record
        for record in registry["reviewed_reconciliations"]
        if key_dict(record)["round"] == round_name
        and key_dict(record)["fieldwork_start"] == start
        and key_dict(record)["pollster_identity"] == pollster
    ]


def production_runoff(record: dict, *, pollster: str | None = None) -> dict:
    candidates = copy.deepcopy(record["candidates"])
    display_pollster = pollster or record["pollster"]
    hypothesis = " vs. ".join(candidate["name"] for candidate in candidates)
    event = {
        "round": SECOND_ROUND,
        "pollster": display_pollster,
        "fieldwork_start": record["fieldwork_start"],
        "fieldwork_end": record["fieldwork_end"],
        "hypothesis": hypothesis,
        "source_url": record["source_url"],
        "source_scope": "current_tested",
        "candidates": candidates,
        "migration_source_locator": record["source_locator"],
    }
    event["matchup_key"] = make_scenario_key(
        [candidate["name"] for candidate in candidates], round_name=SECOND_ROUND
    )
    event["event_id"] = make_event_id(
        display_pollster,
        event["fieldwork_start"],
        event["fieldwork_end"],
        hypothesis,
        event["source_url"],
        round_name=SECOND_ROUND,
    )
    event["margin"] = abs(candidates[0]["score"] - candidates[1]["score"])
    validate_second_round_event(event)
    return event


def reviewed_blank_companion_table() -> object:
    """Compact rendered equivalent of the companion restored in 240197367.

    Keep the reviewed colspan and trailing metadata rowspan, without portraits.
    """

    candidates = (
        ("Nathalie Arthaud", "0,5"), ("Jean-Luc Mélenchon", "16"),
        ("Fabien Roussel", "2"), ("Marine Tondelier", "2,5"),
        ("Raphaël Glucksmann", "8"), ("Gabriel Attal", "6"),
        ("Édouard Philippe", "13"), ("Bruno Retailleau", "6"),
        ("Nicolas Dupont-Aignan", "2"), ("Marine Le Pen", "34"),
        ("Éric Zemmour", "4"),
    )
    image_headers = []
    name_headers = []
    colors = []
    scores = []
    for name, score in candidates:
        span = ' colspan="2"' if name == "Raphaël Glucksmann" else ""
        image_headers.append(f"<th{span}></th>")
        name_headers.append(
            f'<th{span}><a href="/wiki/{name.replace(" ", "_")}">{name}</a></th>'
        )
        colors.append(f"<td{span}></td>")
        scores.append(f"<td{span}>{score}</td>")
    return lxml_html.fromstring(
        '<table class="wikitable"><tbody><tr>'
        '<th rowspan="3">Sondeur</th><th rowspan="3">Dates</th>'
        '<th rowspan="3">Échantillon</th>'
        + "".join(image_headers) + '<th rowspan="2">Vote blanc</th></tr><tr>'
        + "".join(name_headers) + '</tr><tr>' + "".join(colors)
        + '<td></td></tr><tr><td rowspan="2"><a href="https://www.commission-des-sondages.fr/'
        'notices/files/notices/2026/octobre/10292-pres-vote-blanc-ifop-6-octobre.pdf">'
        'Ifop</a></td><td rowspan="2">9-11 septembre 2026</td>'
        '<td rowspan="2">1 548</td>' + "".join(scores)
        + '<td>6</td></tr></tbody></table>'
    )


class FrozenFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.en = load_mediawiki_fixture(ENGLISH_FIXTURE, 1371070883)
        cls.fr = load_mediawiki_fixture(FRENCH_FIXTURE, 238906992)
        cls.reviewed_post_audit_fr = load_mediawiki_fixture(
            REVIEWED_POST_AUDIT_FRENCH_FIXTURE,
            REVIEWED_POST_AUDIT_FRENCH_REVISION,
        )
        cls.reviewed_degraded_fr = load_mediawiki_fixture(
            registry_builder.REVIEWED_DEGRADED_FRENCH_FIXTURE,
            registry_builder.REVIEWED_DEGRADED_FRENCH_REVISION,
        )
        cls.en_first, cls.en_skipped = parse_english_frozen_first_round(cls.en)
        cls.en_second = parse_english_frozen_second_round(cls.en)
        cls.fr_parsed = parse_french_frozen_fixture(cls.fr)

    def autres_document(self, *, companion: bool = True) -> tuple[object, object]:
        document = lxml_html.fromstring(self.fr["text"])
        ordinary = next(
            table for table in document.xpath("//table")
            if _section_heading(table) == "sondages concernant le premier tour"
            and _preceding_heading(table) == "autres"
        )
        if companion:
            wrapper = lxml_html.fromstring(
                '<div class="NavFrame"><div class="NavHead">'
                'Sondages comptant le vote blanc comme un vote exprimé</div>'
                '<div class="NavContent"></div></div>'
            )
            wrapper[-1].append(reviewed_blank_companion_table())
            ordinary.getparent().getparent().addprevious(wrapper)
        return document, ordinary

    def assert_autres_multiplicity(self, document: object) -> None:
        with self.assertRaisesRegex(
            ValueError, "French first-round context 'autres' exposes multiple tables",
        ):
            _french_first_round_table_plan(document.xpath("//table"))

    def test_single_autres_table_and_reviewed_companion_have_identical_records(self) -> None:
        document, ordinary = self.autres_document()
        companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
        self.assertTrue(_reviewed_ineligible_first_round_table(companion))
        planned = _french_first_round_table_plan(document.xpath("//table"))
        self.assertIn(ordinary, planned)
        self.assertNotIn(companion, planned)
        parsed = {**self.fr, "text": lxml_html.tostring(document, encoding="unicode")}
        actual = parse_french_frozen_fixture(parsed)
        self.assertEqual(actual, self.fr_parsed)
        self.assertFalse(any(
            "10292-pres-vote-blanc" in row["source_url"]
            for row in actual[FIRST_ROUND]
        ))
        events = rehearse_pre_cutover(parsed).first_round_events
        self.assertFalse(any(
            "10292-pres-vote-blanc" in event["source_url"] for event in events
        ))

    def test_relocated_10292_companion_leaves_the_parsed_rows_identical(self) -> None:
        for attribution in ("", "<br><small><i>pour le Parti du vote blanc</i></small>"):
            with self.subTest(attribution=attribution):
                document, ordinary = self.autres_document()
                companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
                cell = companion.xpath("./tbody/tr")[-1][0]
                link = cell[0]
                link.set("href", link.get("href").replace("/notices/files/", "/files/", 1))
                cell.extend(lxml_html.fragments_fromstring(attribution))
                self.assertTrue(_reviewed_ineligible_first_round_table(companion))
                self.assertNotIn(companion, _french_first_round_table_plan(document.xpath("//table")))
                parsed = {**self.fr, "text": lxml_html.tostring(document, encoding="unicode")}
                self.assertEqual(parse_french_frozen_fixture(parsed), self.fr_parsed)

    def test_relocated_10292_companion_recognizes_only_the_observed_missing_portrait(self) -> None:
        document, ordinary = self.autres_document()
        companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
        rows = companion.xpath("./tbody/tr")
        link = rows[-1][0][0]
        old = link.get("href")
        relocated = old.replace("/notices/files/", "/files/", 1)
        link.set("href", relocated)
        portrait = lxml_html.fragment_fromstring(
            '<span typeof="mw:Error mw:File"><a class="new" '
            'href="//fr.wikipedia.org/wiki/Aide:Importer_un_fichier?'
            'wpDestFile=Jean_Luc_en_mai_2026-_55261894422_(cropped).jpg">'
            '<span class="mw-file-element mw-broken-media">'
            'Fichier:Jean Luc en mai 2026- 55261894422 (cropped).jpg</span></a></span>'
        )
        rows[0][4].append(portrait)
        self.assertTrue(_reviewed_ineligible_first_round_table(companion))
        self.assertEqual(
            parse_french_frozen_fixture({**self.fr, "text": lxml_html.tostring(document, encoding="unicode")}),
            self.fr_parsed,
        )
        link.set("href", old)
        self.assert_autres_multiplicity(document)
        link.set("href", relocated)
        portrait[0].set("href", "//fr.wikipedia.org/wiki/Aide:Importer_un_fichier?wpDestFile=other.jpg")
        self.assert_autres_multiplicity(document)

    def test_relocated_10292_companion_rejects_unreviewed_attribution_and_base(self) -> None:
        for mutation in ("commissioner", "legacy_with_commissioner", "anchor", "base", "score", "third_table"):
            with self.subTest(mutation=mutation):
                document, ordinary = self.autres_document()
                companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
                row = companion.xpath("./tbody/tr")[-1]
                cell = row[0]
                link = cell[0]
                if mutation != "legacy_with_commissioner":
                    link.set("href", link.get("href").replace("/notices/files/", "/files/", 1))
                commissioner = "un autre parti" if mutation == "commissioner" else "le Parti du vote blanc"
                cell.extend(lxml_html.fragments_fromstring(f"<br><small><i>pour {commissioner}</i></small>"))
                if mutation == "anchor":
                    link.text = ""
                    cell.text = "Ifop"
                elif mutation == "base":
                    row[2].text = "1 548 adultes"
                elif mutation == "score":
                    row[-1].text = "7"
                elif mutation == "third_table":
                    companion.addnext(copy.deepcopy(ordinary))
                self.assert_autres_multiplicity(document)

    def test_reviewed_companion_preserves_ordinary_and_subsequent_locators(self) -> None:
        document, ordinary = self.autres_document(companion=False)
        wrapper = ordinary.getparent().getparent()
        subsequent = copy.deepcopy(wrapper)
        heading = lxml_html.Element("h3")
        heading.text = "Année 2021"
        wrapper.addnext(subsequent)
        wrapper.addnext(heading)
        baseline = parse_french_frozen_fixture({
            **self.fr, "text": lxml_html.tostring(document, encoding="unicode"),
        })
        for placement in ("before", "after"):
            with self.subTest(placement=placement):
                added = lxml_html.Element("div", attrib={"class": "NavFrame"})
                content = lxml_html.Element("div", attrib={"class": "NavContent"})
                added.append(content)
                content.append(reviewed_blank_companion_table())
                if placement == "before":
                    wrapper.addprevious(added)
                else:
                    wrapper.addnext(added)
                actual = parse_french_frozen_fixture({
                    **self.fr, "text": lxml_html.tostring(document, encoding="unicode"),
                })
                self.assertEqual(actual, baseline)
                added.getparent().remove(added)

    def test_reviewed_companion_changed_scores_fail_closed(self) -> None:
        for index in range(3, 15):
            with self.subTest(physical_column=index):
                document, ordinary = self.autres_document()
                companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
                companion.xpath("./tbody/tr")[-1][index].text = "7"
                self.assert_autres_multiplicity(document)

    def test_reviewed_companion_changed_metadata_fails_closed(self) -> None:
        for mutation in ("pollster", "date", "sample", "url"):
            with self.subTest(mutation=mutation):
                document, ordinary = self.autres_document()
                companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
                row = companion.xpath("./tbody/tr")[-1]
                if mutation == "pollster":
                    row[0][0].text = "Ipsos"
                elif mutation == "date":
                    row[1].text = "9-12 septembre 2026"
                elif mutation == "sample":
                    row[2].text = "1 549"
                else:
                    row[0][0].set("href", "https://example.test/10292")
                self.assert_autres_multiplicity(document)

    def test_reviewed_companion_changed_candidate_identity_fails_closed(self) -> None:
        document, ordinary = self.autres_document()
        companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
        companion.xpath("./tbody/tr")[1][0][0].set("href", "/wiki/Philippe_Poutou")
        self.assert_autres_multiplicity(document)

    def test_reviewed_companion_changed_or_removed_blank_header_fails_closed(self) -> None:
        for replacement in ("Autres", "", "Unknown response", None):
            with self.subTest(replacement=replacement):
                document, ordinary = self.autres_document()
                companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
                row = companion.xpath("./tbody/tr")[0]
                if replacement is None:
                    row.remove(row[-1])
                else:
                    row[-1].text = replacement
                self.assert_autres_multiplicity(document)

    def test_reviewed_companion_extra_column_fails_closed(self) -> None:
        document, ordinary = self.autres_document()
        companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
        column = lxml_html.Element("th", rowspan="3")
        column.text = "Unknown response"
        companion.xpath("./tbody/tr")[0].append(column)
        value = lxml_html.Element("td")
        value.text = "5"
        companion.xpath("./tbody/tr")[-1].append(value)
        self.assert_autres_multiplicity(document)

    def test_reviewed_companion_extra_substantive_row_fails_closed(self) -> None:
        for hidden in (False, True):
            with self.subTest(hidden=hidden):
                document, ordinary = self.autres_document()
                companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
                row = copy.deepcopy(companion.xpath("./tbody/tr")[-1])
                for cell in row.xpath("./td[@rowspan]"):
                    del cell.attrib["rowspan"]
                if hidden:
                    row.set("style", "display:none")
                companion.xpath("./tbody")[0].append(row)
                self.assert_autres_multiplicity(document)

    def test_unknown_or_second_ordinary_autres_table_fails_closed(self) -> None:
        for additional in ("unknown", "ordinary"):
            with self.subTest(additional=additional):
                document, ordinary = self.autres_document(companion=False)
                table = (lxml_html.fromstring("<table><tr><td>Unknown</td></tr></table>")
                         if additional == "unknown" else copy.deepcopy(ordinary))
                ordinary.addprevious(table)
                self.assert_autres_multiplicity(document)

    def test_two_reviewed_companions_and_third_autres_table_fail_closed(self) -> None:
        for retain_ordinary in (False, True):
            with self.subTest(retain_ordinary=retain_ordinary):
                document, ordinary = self.autres_document()
                companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
                companion.addnext(copy.deepcopy(companion))
                if not retain_ordinary:
                    ordinary.getparent().remove(ordinary)
                self.assert_autres_multiplicity(document)

    def test_reviewed_companion_under_other_context_fails_closed(self) -> None:
        document, ordinary = self.autres_document()
        heading = ordinary.xpath("preceding::h3[1]")[0]
        heading.text = "Année 2021"
        with self.assertRaisesRegex(
            ValueError, "French first-round context 'annee 2021' exposes multiple tables",
        ):
            _french_first_round_table_plan(document.xpath("//table"))

    def test_reviewed_companion_alone_remains_candidate_header_rejected(self) -> None:
        document, ordinary = self.autres_document()
        ordinary.getparent().remove(ordinary)
        with self.assertRaisesRegex(ValueError, "unknown identity: 'Vote blanc'"):
            parse_french_frozen_fixture({
                **self.fr, "text": lxml_html.tostring(document, encoding="unicode"),
            })

    def test_reviewed_companion_nested_table_fails_closed(self) -> None:
        document, ordinary = self.autres_document()
        companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
        companion.xpath("./tbody/tr")[-1][-1].append(
            lxml_html.fromstring("<table><tr><td>6</td></tr></table>")
        )
        self.assert_autres_multiplicity(document)

    def test_reviewed_companion_unspanned_duplicate_candidate_fails_closed(self) -> None:
        document, ordinary = self.autres_document()
        companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
        for cell in companion.xpath('.//*[@colspan="2"]'):
            del cell.attrib["colspan"]
            cell.addnext(copy.deepcopy(cell))
        self.assert_autres_multiplicity(document)

    def test_reviewed_companion_fingerprint_does_not_use_pandas(self) -> None:
        document, ordinary = self.autres_document()
        companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
        with patch("poll_migration.pd.read_html", side_effect=AssertionError("pandas called")):
            self.assertTrue(_reviewed_ineligible_first_round_table(companion))

    def test_reviewed_companion_dom_spans_fail_closed(self) -> None:
        spans = (
            *((0, index, "rowspan", "3") for index in range(3)),
            *((3, index, "rowspan", "2") for index in range(3)),
            (0, 14, "rowspan", "2"),
            (1, 4, "colspan", "2"),
            (3, 7, "colspan", "2"),
            (0, 7, "colspan", "2"),
            (2, 4, "colspan", "2"),
        )
        for row_index, cell_index, attribute, expected in spans:
            for replacement in (None, "1", "4", "0", "-1", "invalid"):
                with self.subTest(row=row_index, cell=cell_index,
                                  attribute=attribute, replacement=replacement):
                    document, ordinary = self.autres_document()
                    companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
                    cell = companion.xpath("./tbody/tr")[row_index][cell_index]
                    self.assertEqual(cell.get(attribute), expected)
                    if replacement is None:
                        del cell.attrib[attribute]
                    else:
                        cell.set(attribute, replacement)
                    self.assertFalse(_reviewed_ineligible_first_round_table(companion))
                    self.assert_autres_multiplicity(document)

    def test_reviewed_companion_dom_rows_and_cells_fail_closed(self) -> None:
        mutations = (
            "extra decorative cell", "decorative text", "hidden decorative text",
            "decorative link", "empty fifth row", "hidden empty fifth row",
            "candidate order", "score order", "extra header", "missing header",
            "core header label", "core header order", "extra score", "missing score",
            "candidate label", "unknown candidate link", "additional candidate link",
            "span on another candidate", "unexpected row child", "text outside rows",
            "unexpected section child", "section DOM order",
        )
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                document, ordinary = self.autres_document()
                companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
                rows = companion.xpath("./tbody/tr")
                if mutation == "extra decorative cell":
                    rows[2].append(lxml_html.Element("td"))
                elif mutation == "decorative text":
                    rows[2][0].text = "0,5"
                elif mutation == "hidden decorative text":
                    hidden = lxml_html.Element("span", style="display:none")
                    hidden.text = "Ifop 1548"
                    rows[2][0].append(hidden)
                elif mutation == "decorative link":
                    rows[2][0].append(lxml_html.Element("a", href="/wiki/Nathalie_Arthaud"))
                elif mutation in {"empty fifth row", "hidden empty fifth row"}:
                    row = lxml_html.Element("tr")
                    if mutation == "hidden empty fifth row":
                        row.set("style", "display:none")
                    companion[0].append(row)
                elif mutation == "candidate order":
                    rows[1].insert(0, rows[1][1])
                elif mutation == "score order":
                    rows[3].insert(3, rows[3][4])
                elif mutation == "extra header":
                    rows[1].append(copy.deepcopy(rows[1][0]))
                elif mutation == "missing header":
                    rows[1].remove(rows[1][0])
                elif mutation == "core header label":
                    rows[0][1].text = "Date"
                elif mutation == "core header order":
                    rows[0].insert(0, rows[0][1])
                elif mutation == "extra score":
                    rows[3].append(copy.deepcopy(rows[3][-1]))
                elif mutation == "missing score":
                    rows[3].remove(rows[3][-1])
                elif mutation == "candidate label":
                    rows[1][0][0].text = "Philippe Poutou"
                elif mutation == "unknown candidate link":
                    rows[1][0][0].set("href", "/wiki/Unknown_candidate")
                elif mutation == "additional candidate link":
                    rows[1][0].append(lxml_html.Element("a", href="/wiki/Philippe_Poutou"))
                elif mutation == "span on another candidate":
                    rows[1][0].set("colspan", "2")
                    rows[3][3].set("colspan", "2")
                elif mutation == "unexpected row child":
                    rows[2].append(lxml_html.Element("div"))
                elif mutation == "text outside rows":
                    companion[0].text = "extra result 6"
                elif mutation == "unexpected section child":
                    companion[0].append(lxml_html.Element("div"))
                else:
                    # DOM order must win over a header/body/footer concatenation.
                    footer = lxml_html.Element("tfoot")
                    footer.append(rows[3])
                    companion.insert(0, footer)
                self.assertFalse(_reviewed_ineligible_first_round_table(companion))
                self.assert_autres_multiplicity(document)

    def _ifop_10314_expanded_row(self):
        return {
            "source_locator": "FR-T0R4",
            "round": "first_round",
            "pollster": "Ifop",
            "fieldwork_start": "2026-10-12",
            "fieldwork_end": "2026-10-14",
            "sample_size": 1390,
            "sample_scope": "reported",
            "source_url": (
                "https://www.commission-des-sondages.fr/"
                "notices/files/notices/2026/octobre/"
                "10314-pres-climat-politique-post-primaire-"
                "ps-pp-ifop-lci-14-octobre.pdf"
            ),
            "candidates": [
                {"name": "Nathalie Arthaud", "score": 0},
                {"name": "Jean-Luc Mélenchon", "score": 16},
                {"name": "Fabien Roussel", "score": 2},
                {"name": "Marine Tondelier", "score": 2},
                {"name": "Raphaël Glucksmann", "score": 11.5},
                {"name": "Gabriel Attal", "score": 5},
                {"name": "Édouard Philippe", "score": 13},
                {"name": "Bruno Retailleau", "score": 5},
                {"name": "Nicolas Dupont-Aignan", "score": 1},
                {"name": "Marine Le Pen", "score": 32},
                {"name": "Éric Zemmour", "score": 3},
                {"name": "David Lisnard", "score": 6},
                {"name": "François Ruffin", "score": 2},
                {"name": "Dominique de Villepin", "score": 1.5},
            ],
        }

    def test_reviewed_ifop_10314_arthaud_zero_is_removed(
        self,
    ) -> None:
        from poll_migration import (
            _apply_reviewed_ifop_10314_arthaud_zero_correction,
        )

        incoming = self._ifop_10314_expanded_row()

        corrected = (
            _apply_reviewed_ifop_10314_arthaud_zero_correction(
                incoming
            )
        )

        self.assertEqual(len(incoming["candidates"]), 14)
        self.assertEqual(len(corrected["candidates"]), 13)

        self.assertNotIn(
            "Nathalie Arthaud",
            {
                candidate["name"]
                for candidate in corrected["candidates"]
            },
        )

        # A repaired Wikipedia representation self-deactivates.
        repaired = self._ifop_10314_expanded_row()
        repaired["candidates"] = [
            candidate
            for candidate in repaired["candidates"]
            if candidate["name"] != "Nathalie Arthaud"
        ]

        self.assertEqual(
            _apply_reviewed_ifop_10314_arthaud_zero_correction(
                repaired
            ),
            repaired,
        )

    def test_reviewed_ifop_10314_second_arthaud_zero_is_removed(
        self,
    ) -> None:
        from poll_migration import (
            _apply_reviewed_ifop_10314_arthaud_zero_correction,
        )

        incoming = {
            "source_locator": "FR-T0R7",
            "round": "first_round",
            "pollster": "Ifop",
            "fieldwork_start": "2026-10-12",
            "fieldwork_end": "2026-10-14",
            "sample_size": 1390,
            "sample_scope": "reported",
            "source_url": (
                "https://www.commission-des-sondages.fr/"
                "notices/files/notices/2026/octobre/"
                "10314-pres-climat-politique-post-primaire-"
                "ps-pp-ifop-lci-14-octobre.pdf"
            ),
            "candidates": [
                {"name": "Nathalie Arthaud", "score": 0},
                {"name": "Jean-Luc Mélenchon", "score": 16},
                {"name": "Fabien Roussel", "score": 2.5},
                {"name": "Marine Tondelier", "score": 2},
                {"name": "Raphaël Glucksmann", "score": 14},
                {"name": "Gabriel Attal", "score": 6},
                {"name": "Édouard Philippe", "score": 14},
                {"name": "Bruno Retailleau", "score": 6.5},
                {"name": "Nicolas Dupont-Aignan", "score": 2},
                {"name": "Marine Le Pen", "score": 34},
                {"name": "Éric Zemmour", "score": 3},
            ],
        }

        corrected = (
            _apply_reviewed_ifop_10314_arthaud_zero_correction(
                incoming
            )
        )

        self.assertEqual(
            len(corrected["candidates"]),
            10,
        )

        self.assertNotIn(
            "Nathalie Arthaud",
            {
                candidate["name"]
                for candidate in corrected["candidates"]
            },
        )

        changed = {
            **incoming,
            "candidates": [
                dict(candidate)
                for candidate in incoming["candidates"]
            ],
        }

        next(
            candidate
            for candidate in changed["candidates"]
            if candidate["name"] == "Raphaël Glucksmann"
        )["score"] = 14.5

        with self.assertRaisesRegex(
            ValueError,
            "reviewed Ifop 10314",
        ):
            _apply_reviewed_ifop_10314_arthaud_zero_correction(
                changed
            )

    def test_reviewed_ifop_10314_near_match_fails_closed(
        self,
    ) -> None:
        from poll_migration import (
            _apply_reviewed_ifop_10314_arthaud_zero_correction,
        )

        changed = self._ifop_10314_expanded_row()

        next(
            candidate
            for candidate in changed["candidates"]
            if candidate["name"] == "Raphaël Glucksmann"
        )["score"] = 12

        with self.assertRaisesRegex(
            ValueError,
            "reviewed Ifop 10314",
        ):
            _apply_reviewed_ifop_10314_arthaud_zero_correction(
                changed
            )

        # The adapter is never generalized to unrelated provenance.
        unrelated = self._ifop_10314_expanded_row()
        unrelated["source_url"] = "https://example.org/unreviewed.pdf"

        self.assertEqual(
            _apply_reviewed_ifop_10314_arthaud_zero_correction(
                unrelated
            ),
            unrelated,
        )

    def test_reviewed_companion_portrait_link_renderings_are_accepted(
        self,
    ) -> None:
        for prefix in (
            "/wiki/Fichier:",
            "https://fr.wikipedia.org/wiki/Fichier:",
        ):
            with self.subTest(prefix=prefix):
                document, ordinary = self.autres_document()
                companion = (
                    ordinary.getparent()
                    .getparent()
                    .getprevious()
                    .xpath(".//table")[0]
                )

                metadata = companion.xpath("./tbody/tr")[0]

                for index, cell in enumerate(metadata[3:-1]):
                    link = lxml_html.Element("a")
                    link.set(
                        "href",
                        f"{prefix}Reviewed_portrait_{index}.jpg",
                    )
                    cell.append(link)

                self.assertTrue(
                    _reviewed_ineligible_first_round_table(companion)
                )

                planned = _french_first_round_table_plan(
                    document.xpath("//table")
                )

                self.assertIn(ordinary, planned)
                self.assertNotIn(companion, planned)

    def test_reviewed_companion_portrait_link_other_host_fails_closed(
        self,
    ) -> None:
        document, ordinary = self.autres_document()
        companion = (
            ordinary.getparent()
            .getparent()
            .getprevious()
            .xpath(".//table")[0]
        )

        metadata = companion.xpath("./tbody/tr")[0]

        link = lxml_html.Element("a")
        link.set(
            "href",
            "https://en.wikipedia.org/wiki/"
            "Fichier:Reviewed_portrait.jpg",
        )
        metadata[3].append(link)

        self.assertFalse(
            _reviewed_ineligible_first_round_table(companion)
        )
        self.assert_autres_multiplicity(document)

    def test_reviewed_companion_dom_semantic_presentation_is_accepted(self) -> None:
        document, ordinary = self.autres_document()
        companion = ordinary.getparent().getparent().getprevious().xpath(".//table")[0]
        rows = companion.xpath("./tbody/tr")
        rows[3][1].text = "du 9 au 11 septembre 2026"
        rows[3][2].text = "1\xa0548"
        rows[3][3].text = "0.5"
        for cell in rows[1]:
            name = cell[0].text
            cell[0].text = name.split(" ", 1)[1]
            party = lxml_html.Element("a", href="/wiki/Party")
            party.text = "(Party)"
            cell.append(party)
        caption = lxml_html.Element("caption")
        companion.insert(0, caption)
        header = lxml_html.Element("thead")
        header.extend(rows[:2])
        companion.insert(1, header)
        footer = lxml_html.Element("tfoot")
        footer.append(rows[3])
        companion.append(footer)
        with patch("poll_migration.pd.read_html", side_effect=AssertionError("pandas called")):
            self.assertTrue(_reviewed_ineligible_first_round_table(companion))

    def test_pandas_duplicate_linked_header_is_normalized(self) -> None:
        image_link = "/wiki/Fichier:Ensemble_2024_B.png"
        candidate_link = (
            "/wiki/Ensemble_pour_la_R%C3%A9publique_(France)"
        )

        pandas_2_header = (
            ("", image_link),
            ("Candidat EPR", candidate_link),
        )
        pandas_3_header = (
            ("", image_link),
            repr(("Candidat EPR", candidate_link)) + ".1",
        )

        expected = ("Candidat EPR", candidate_link)

        self.assertEqual(_header_value(pandas_2_header), expected)
        self.assertEqual(_header_value(pandas_3_header), expected)

        self.assertEqual(_header_candidate(pandas_2_header), (None, True))
        self.assertEqual(_header_candidate(pandas_3_header), (None, True))

    @staticmethod
    def _portrait_header_frame(file_href: str, label_html: str) -> pd.DataFrame:
        # Inline portrait, article, and party markup from revision 241460275.
        table = lxml_html.fromstring(f"""
            <table><tbody>
            <tr><th rowspan="2">Sondeur</th><th rowspan="2">Date</th>
            <th rowspan="2">Échantillon</th><th scope="col">
            <span typeof="mw:File"><a href="{file_href}"
            class="mw-file-description"><img alt="Nathalie Arthaud"
            class="mw-file-element"></a></span><br>{label_html}</th></tr>
            <tr><td></td></tr>
            <tr><td>Example</td><td>12 novembre</td><td>952</td><td>1</td></tr>
            </tbody></table>
        """)
        return _read_french_first_round_table(table)

    def test_inline_portraits_keep_reviewed_candidate_article_links(self) -> None:
        arthaud_file = "/wiki/Fichier:Nathalie_Arthaud_(LO)_19-05-2024.jpg"
        flat_header = ("Arthaud (LO)", arthaud_file)
        self.assertEqual(_header_value(flat_header), flat_header)
        self.assertEqual(_header_candidate(flat_header), ("Nathalie Arthaud", False))
        self.assertIsNone(_candidate_from_link(arthaud_file))

        cases = (
            (arthaud_file, "/wiki/Nathalie_Arthaud", "Nathalie Arthaud",
             'Arthaud</a><br><small>(<a href="/wiki/Lutte_ouvri%C3%A8re">LO</a>)</small>'),
            ("/wiki/Fichier:1720448398743_20240708_GLUCKSMANN_Raphael_FR_006.jpg",
             "/wiki/Rapha%C3%ABl_Glucksmann", "Raphaël Glucksmann",
             'Glucksmann</a><sup class="reference"><a href="#cite_note-SaufPrécision-8">[c]</a></sup>'
             '<br><small>(<a href="/wiki/Place_publique_(parti_politique)">PP</a>)</small>'
             '<sup class="reference"><a href="#cite_note-SaufPrécision-8">[c]</a></sup>'),
        )
        for file_href, article_href, name, label_html in cases:
            with self.subTest(candidate=name):
                frame = self._portrait_header_frame(
                    file_href, f'<a href="{article_href}">{label_html}',
                )
                self.assertEqual(_header_value(frame.columns[3])[1], article_href)
                self.assertEqual(_header_candidate(frame.columns[3]), (name, False))
                _validate_first_round_candidate_headers(frame, table_label="inline portrait")

    def test_portrait_filenames_cannot_identify_score_bearing_headers(self) -> None:
        for file_href in (
            "/wiki/Fichier:Unknown_person.jpg",
            "/wiki/Fichier:Nathalie_Arthaud.jpg%ZZ",
            "/wiki/Fichier:Nathalie_Arthaud_(LO)_19-05-2024.jpg",
            "/wiki/Fichier:Nathalie_Arthaud_et_Jordan_Bardella.jpg",
        ):
            with self.subTest(file_href=file_href):
                self.assertIsNone(_candidate_from_link(file_href))
                frame = self._portrait_header_frame(file_href, "Portrait sans nom")
                with self.assertRaisesRegex(ValueError, "unknown identity"):
                    _validate_first_round_candidate_headers(frame, table_label="inline portrait")

    def test_named_column_row_link_overrides_header_candidate(self) -> None:
        substitutions = (
            (
                ("3 Royal (PS)", "/wiki/S%C3%A9gol%C3%A8ne_Royal"),
                "Ségolène Royal",
            ),
            (
                ("3 Guedj (PS)", "/wiki/J%C3%A9r%C3%B4me_Guedj"),
                "Jérôme Guedj",
            ),
            (
                ("1 Maurel (GRS)", "/wiki/Emmanuel_Maurel"),
                "Emmanuel Maurel",
            ),
        )

        for value, expected in substitutions:
            with self.subTest(expected=expected):
                self.assertEqual(
                    _row_candidate(
                        value,
                        "Raphaël Glucksmann",
                        False,
                    ),
                    expected,
                )

    def test_unreviewed_explicit_row_candidate_link_fails_closed(self) -> None:
        with self.assertRaisesRegex(
            ValueError,
            "unreviewed explicit row candidate link",
        ):
            _row_candidate(
                (
                    "3 Mystery Candidate",
                    "/wiki/Mystery_Candidate",
                ),
                "Raphaël Glucksmann",
                False,
            )

    def test_pandas_duplicate_unknown_header_remains_fail_closed(self) -> None:
        unknown_header = (
            "('Mystery Candidate', '/wiki/Mystery_Candidate').1"
        )
        frame = pd.DataFrame(
            [["Example", "1 janvier", "1000", "12"]],
            columns=[
                "Sondeur",
                "Dates",
                "Échantillon",
                unknown_header,
            ],
        )

        with self.assertRaisesRegex(ValueError, "unknown identity"):
            _validate_first_round_candidate_headers(
                frame,
                table_label="synthetic pandas duplicate",
            )

        self.assertEqual(
            _header_value("Mystery Candidate.1"),
            ("Mystery Candidate.1", None),
        )

        self.assertEqual(
            _header_value("('Mystery Candidate',).1"),
            ("('Mystery Candidate',).1", None),
        )

    def test_fixtures_are_the_exact_audited_revisions(self) -> None:
        expected = {
            ENGLISH_FIXTURE: "d6f0cfcb0cf33edc04a13e38c0171d917a61b985d49a1f5d863a4027838b2f0a",
            FRENCH_FIXTURE: "62bcad0a3f951a352f7acdb35bdfb5da85bb1aaae3912c61c2d2bc03e197744f",
            REVIEWED_POST_AUDIT_FRENCH_FIXTURE: "907745569947c525a7361f148ad89377fef0799bee9460b5ce91ebc9a8154dec",
            registry_builder.REVIEWED_DEGRADED_FRENCH_FIXTURE: "9c7a74feb4dc91b06e86eebd7f9a2a18b0b0ab469ce406e96e3c5a5ec207070e",
            PRE_CUTOVER_FIRST_ROUND: "57d1fbdd08a1133dd7e907e7be71cf572e700a6d010a1f0b5fd070893211b913",
            PRE_CUTOVER_SECOND_ROUND: "063176c7af66e29c3380dcc5c5e22d2af632ab564b7f79e160678bb7f08f0d34",
            PRE_CUTOVER_COMMISSION_REGISTRY: "bad7e3924f82b60d6972d24537ace73071a73c049fb4b155df7d8cb392f992d9",
        }
        for path, digest in expected.items():
            with self.subTest(path=path.name):
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)

    def test_frozen_parsers_cover_both_rounds_without_live_wikipedia(self) -> None:
        self.assertEqual((len(self.en_first), len(self.en_skipped)), (200, 3))
        self.assertEqual(len(self.en_second), 38)
        self.assertEqual(len(self.fr_parsed["first_round"]), 191)
        self.assertEqual(len(self.fr_parsed["second_round"]), 48)
        self.assertEqual(len(self.fr_parsed["rejected"]), 8)

        reviewed_source_rejections = [
            message
            for message in self.en_skipped
            if "rejected after official-source review" in message
        ]

        self.assertEqual(len(reviewed_source_rejections), 2)

        self.assertTrue(
            any(
                "Harris Interactive 22 Mar 2026" in message
                and "100-point published total" in message
                for message in reviewed_source_rejections
            )
        )

        self.assertTrue(
            any(
                "Ifop/Hexagone" in message
                and "Dominique de Villepin" in message
                for message in reviewed_source_rejections
            )
        )

        censored = [
            message
            for message in self.en_skipped
            if "censored score" in message
        ]
        self.assertEqual(len(censored), 1)
        self.assertIn("OpinionWay", censored[0])

    def test_french_section_structure_and_all_eleven_runoff_families(self) -> None:
        headings = [section["line"] for section in self.fr["tocdata"]["sections"]]
        self.assertIn("Sondages concernant le premier tour", headings)
        self.assertIn("Sondages concernant le second tour", headings)
        hypotheses = [heading for heading in headings if heading.startswith("Hypothèse ")]
        self.assertEqual(len(hypotheses), 11)
        family_counts = Counter(
            record["source_locator"].split("r", 1)[0]
            for record in self.fr_parsed["second_round"]
        )
        self.assertEqual(
            family_counts,
            Counter(
                {
                    "FR-R1": 8,
                    "FR-R2": 1,
                    "FR-R3": 7,
                    "FR-R4": 10,
                    "FR-R5": 1,
                    "FR-R6": 1,
                    "FR-R7": 4,
                    "FR-R8": 2,
                    "FR-R9": 4,
                    "FR-R10": 8,
                    "FR-R11": 2,
                }
            ),
        )

    def test_reviewed_post_audit_fixture_preserves_history_and_runoffs(self) -> None:
        previous_first = read_post_audit_first_round()
        previous_second_payload = read_post_audit_second_round_payload()
        self.assertIsInstance(previous_first, list)
        self.assertIsInstance(previous_second_payload, dict)
        previous_second = previous_second_payload["events"]

        result = reconcile_french_production_source(
            self.reviewed_post_audit_fr,
            previous_first,
            previous_second,
        )

        previous_first_ids = {event["event_id"] for event in previous_first}
        previous_second_ids = {event["event_id"] for event in previous_second}
        self.assertLessEqual(
            previous_first_ids,
            {event["event_id"] for event in result.first_round_events},
        )
        self.assertEqual(
            previous_second_ids,
            {event["event_id"] for event in result.second_round_events},
        )
        self.assertEqual(
            result.report["normal_post_audit_additions"],
            {FIRST_ROUND: 4, SECOND_ROUND: 0},
        )
        self.assertEqual(result.report["unexplained_historical_losses"], 0)
        self.assertEqual(result.report["duplicate_canonical_factual_identities"], 0)
        self.assertEqual(result.report["duplicate_runoff_factual_identities"], 0)
        self.assertEqual(
            {event["event_id"]: event for event in result.second_round_events},
            {event["event_id"]: event for event in previous_second},
        )

    def test_degraded_lisnard_rows_reconcile_to_exact_reviewed_events(self) -> None:
        previous_first = read_post_audit_first_round()
        previous_second = read_post_audit_second_round()
        result = reconcile_french_production_source(
            self.reviewed_degraded_fr,
            previous_first,
            previous_second,
        )
        reviewed_ids = {
            "4810851ea958b928b63298fa94fb082afc6cc7d449b2aad41f023953bb1aac36": 4,
            "cc9225fa3a6e2b9fa3f2c0b75f728272b99ab0cf667d9f2334cdf78dda342978": 3.5,
        }
        reconciled = {
            event["event_id"]: event
            for event in result.first_round_events
            if event["event_id"] in reviewed_ids
        }
        self.assertEqual(set(reconciled), set(reviewed_ids))
        for event_id, lisnard_score in reviewed_ids.items():
            candidates = {
                candidate_identity(candidate["name"]): candidate["score"]
                for candidate in reconciled[event_id]["candidates"]
            }
            self.assertEqual(candidates["david-lisnard"], lisnard_score)
        self.assertEqual(
            result.report["reviewed_canonical_introduced"],
            {FIRST_ROUND: 2, SECOND_ROUND: 0},
        )
        self.assertEqual(
            result.report["normal_post_audit_additions"][SECOND_ROUND], 3
        )

    def test_degraded_fixture_adds_only_the_three_reviewed_new_runoff_facts(self) -> None:
        previous_first = read_post_audit_first_round()
        previous_second = read_post_audit_second_round()
        previous_ids = {event["event_id"] for event in previous_second}
        result = reconcile_french_production_source(
            self.reviewed_degraded_fr,
            previous_first,
            previous_second,
        )
        new_events = [
            event
            for event in result.second_round_events
            if event["event_id"] not in previous_ids
        ]
        self.assertEqual(
            {event["event_id"] for event in new_events},
            {
                "3cf2a8414561f964ef70f4ca8e6118d724ebb34ed3adaf36a6f99166f1fd6957",
                "85510b0870b1333b5423563811ca0b69882ed41ed1c0c05f5d7168fc2a497a70",
                "84f4d19c27e09b4ee2f120edc667e03b7339c85ab5dcb6ed689d27d955dfe668",
            },
        )
        self.assertEqual(
            {
                tuple(
                    sorted(
                        (
                            candidate_identity(candidate["name"]),
                            candidate["score"],
                        )
                        for candidate in event["candidates"]
                    )
                )
                for event in new_events
            },
            {
                (("gabriel-attal", 45), ("marine-le-pen", 55)),
                (("jean-luc-melenchon", 34), ("marine-le-pen", 66)),
                (("edouard-philippe", 48), ("marine-le-pen", 52)),
            },
        )

    def test_historical_reviewed_mapping_cannot_materialize_absent_event(self) -> None:
        retained_event_id = (
            "035e82b69d7b2e548034706a79901084561ce25ce2d0e96a096c7771559e1c6f"
        )
        previous_first = read_post_audit_first_round()
        self.assertIn(
            retained_event_id,
            {event["event_id"] for event in previous_first},
        )
        previous_without_retained = [
            event
            for event in previous_first
            if event["event_id"] != retained_event_id
        ]
        with self.assertRaisesRegex(
            RehearsalError,
            "reviewed mapping references an absent retained event ID",
        ):
            reconcile_french_production_source(
                self.reviewed_degraded_fr,
                previous_without_retained,
                read_post_audit_second_round(),
            )

    def test_similar_unreviewed_candidate_omission_still_fails(self) -> None:
        parsed = copy.deepcopy(self.reviewed_degraded_fr)
        document = lxml_html.fromstring(parsed["text"])
        cluster_row = next(
            row
            for row in document.xpath("//table")[0].xpath(".//tr[td]")
            if "Ruffin" in row.text_content() and "Lisnard" in row.text_content()
        )
        candidate_headers = [
            header
            for header in document.xpath("//table")[0]
            .xpath(".//tr[th]")[-1]
            .xpath("./th")
        ]
        zemmour_index = next(
            index
            for index, header in enumerate(candidate_headers)
            if "Zemmour" in header.text_content()
        )
        cluster_row.xpath("./td")[zemmour_index].clear()
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        parsed["revid"] += 1
        with self.assertRaisesRegex(
            SourceDriftError,
            "semantic/evidence drift: reviewed first_round factual identities",
        ):
            reconcile_french_production_source(
                parsed,
                read_post_audit_first_round(),
                read_post_audit_second_round(),
            )

    def test_reviewed_degraded_mapping_requires_exact_provenance(self) -> None:
        parsed = copy.deepcopy(self.reviewed_degraded_fr)
        document = lxml_html.fromstring(parsed["text"])
        source_link = document.xpath(
            '//a[contains(@href, "10251-pres-iv-cluster-17")]'
        )[0]
        source_link.set("href", "https://example.test/unreviewed-source-refresh")
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        parsed["revid"] += 1
        with self.assertRaisesRegex(
            SourceDriftError,
            "semantic/evidence drift: reviewed first_round provenance changed",
        ):
            reconcile_french_production_source(
                parsed,
                read_post_audit_first_round(),
                read_post_audit_second_round(),
            )

    def test_live_candidat_le_header_requires_row_candidate_identity(self) -> None:
        # MediaWiki oldid 241955474, captured from the French polling page.
        fixture = ROOT / "test_fixtures/fr27_polling/fr_mediawiki_241955474.json.gz"
        raw = gzip.decompress(fixture.read_bytes())
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "ab6827ef55e8acbeaedd100513cd9a6833dc38c7991e6faf9b11630d0b540b6c",
        )
        parsed = json.loads(raw)["parse"]
        self.assertEqual(parsed["revid"], 241955474)
        baseline = parse_french_frozen_fixture(parsed)
        by_locator = {row["source_locator"]: row for row in baseline[FIRST_ROUND]}
        october = [by_locator[f"FR-T5R{index}"] for index in range(1, 6)]
        self.assertEqual(
            [next(candidate["score"] for candidate in row["candidates"]
                  if candidate["name"] == "Marine Tondelier") for row in october],
            [1, 2, 2, 2, 2],
        )
        for row in october:
            self.assertEqual(
                (row["fieldwork_start"], row["fieldwork_end"], row["sample_size"]),
                ("2023-10-24", "2023-10-25", 1084),
            )
            self.assertEqual(
                row["source_url"],
                "https://www.ifopgroup.com/wp-content/uploads/2023/10/119940-rapport.pdf",
            )
        self.assertIn({"name": "Yannick Jadot", "score": 5}, by_locator["FR-T5R6"]["candidates"])
        self.assertIn({"name": "Sandrine Rousseau", "score": 2}, by_locator["FR-T5R14"]["candidates"])

        document = lxml_html.fromstring(parsed["text"])
        table = _french_first_round_table_plan(document.xpath("//table"))[5]
        cell = table.xpath(".//td[.//a[@href='/wiki/Marine_Tondelier']]")[0]
        original_cell = copy.deepcopy(cell)
        cell.clear()
        cell.text = "1"
        unidentified = parse_french_frozen_fixture(
            {**parsed, "text": lxml_html.tostring(document, encoding="unicode")}
        )
        self.assertEqual(
            unidentified[FIRST_ROUND],
            [row for row in baseline[FIRST_ROUND] if row["source_locator"] != "FR-T5R1"],
        )
        self.assertEqual(
            [row["reason_code"] for row in unidentified["rejected"]
             if row["source_locator"] == "FR-T5R1"],
            ["unnamed_generic_candidate"],
        )

        cell.getparent().replace(cell, original_cell)
        label = table.xpath(".//th//a[@href='/wiki/Les_%C3%89cologistes']")[0]
        label.text = "XYZ"
        with self.assertRaisesRegex(ValueError, "unknown identity: 'Candidat XYZ'"):
            parse_french_frozen_fixture(
                {**parsed, "text": lxml_html.tostring(document, encoding="unicode")}
            )

    def test_reviewed_generic_headers_require_explicit_row_candidate_links(self) -> None:
        parsed = copy.deepcopy(self.reviewed_post_audit_fr)
        baseline = parse_french_frozen_fixture(parsed)
        document = lxml_html.fromstring(parsed["text"])
        generic_table = document.xpath("//table")[2]
        linked_candidate = next(
            link
            for link in generic_table.xpath(".//td//a")
            if "Rapha%C3%ABl_Glucksmann" in link.get("href", "")
        )
        linked_candidate.getparent().remove(linked_candidate)
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        parsed["revid"] += 1

        changed = parse_french_frozen_fixture(parsed)

        self.assertEqual(len(changed["first_round"]), len(baseline["first_round"]) - 1)
        self.assertEqual(len(changed["rejected"]), len(baseline["rejected"]) + 1)
        new_rejections = {
            (record["pollster"], record["fieldwork_start"], record["reason_code"])
            for record in changed["rejected"]
        } - {
            (record["pollster"], record["fieldwork_start"], record["reason_code"])
            for record in baseline["rejected"]
        }
        self.assertEqual(len(new_rejections), 1)
        self.assertEqual(next(iter(new_rejections))[2], "unnamed_generic_candidate")
        with self.assertRaisesRegex(
            SourceDriftError,
            "semantic/evidence drift: reviewed first_round factual identities",
        ):
            reconcile_french_production_source(
                parsed,
                read_post_audit_first_round(),
                read_post_audit_second_round(),
            )

    def test_named_first_round_candidate_columns_can_reorder(self) -> None:
        expected = {
            "François Ruffin": 6,
            "Gabriel Attal": 14,
            "Marine Le Pen": 35,
        }
        for order in (
            ("Ruffin", "Attal", "Le Pen"),
            ("Le Pen", "Ruffin", "Attal"),
        ):
            with self.subTest(order=order):
                parsed = _assert_production_source_structure(
                    minimal_named_candidate_fixture(order)
                )
                record = next(
                    record
                    for record in parsed[FIRST_ROUND]
                    if record["source_url"]
                    == "https://example.test/structural-layout"
                )
                self.assertEqual(
                    {
                        candidate["name"]: candidate["score"]
                        for candidate in record["candidates"]
                    },
                    expected,
                )

    def test_named_first_round_candidate_column_can_be_added(self) -> None:
        parsed = _assert_production_source_structure(
            minimal_named_candidate_fixture(
                ("Ruffin", "Attal", "Le Pen", "Lisnard")
            )
        )
        record = next(
            record
            for record in parsed[FIRST_ROUND]
            if record["source_url"] == "https://example.test/structural-layout"
        )
        self.assertEqual(
            {candidate["name"] for candidate in record["candidates"]},
            {"François Ruffin", "Gabriel Attal", "Marine Le Pen", "David Lisnard"},
        )

    def test_unused_named_first_round_candidate_column_can_be_added_or_removed(self) -> None:
        previous_first = read_post_audit_first_round()
        previous_second = read_post_audit_second_round()
        added = added_unused_named_candidate_fixture()
        result = reconcile_french_production_source(
            added,
            previous_first,
            previous_second,
        )
        self.assertEqual(result.report["normal_post_audit_additions"], {
            FIRST_ROUND: 4,
            SECOND_ROUND: 0,
        })

        document = lxml_html.fromstring(added["text"])
        table = document.xpath("//table")[0]
        header_rows = [
            row
            for row in table.xpath("./thead/tr | ./tbody/tr | ./tr")
            if not row.xpath("./td")
        ]
        candidate_headers = header_rows[1].xpath("./th")
        removed_index = next(
            index
            for index, header in enumerate(candidate_headers)
            if "Lisnard" in header.text_content()
        )
        image_headers = header_rows[0].xpath("./th")
        header_rows[0].remove(image_headers[removed_index + 3])
        header_rows[1].remove(candidate_headers[removed_index])
        for row in table.xpath(".//tr[td]"):
            cells = row.xpath("./td")
            if len(cells) > removed_index + 3:
                row.remove(cells[removed_index + 3])
        added["text"] = lxml_html.tostring(document, encoding="unicode")
        added["revid"] += 1
        removed = reconcile_french_production_source(
            added,
            previous_first,
            previous_second,
        )
        self.assertEqual(
            removed.report["normal_post_audit_additions"],
            {FIRST_ROUND: 4, SECOND_ROUND: 0},
        )

    def test_linked_candidate_header_presentation_can_change(self) -> None:
        parsed = copy.deepcopy(self.reviewed_post_audit_fr)
        document = lxml_html.fromstring(parsed["text"])
        ruffin_header = next(
            header
            for header in document.xpath("//table")[0].xpath(".//th")
            if "Ruffin" in header.text_content()
        )
        ruffin_header.xpath(".//a")[0].text = "Présentation Ruffin"
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        parsed["revid"] += 1
        result = reconcile_french_production_source(
            parsed,
            read_post_audit_first_round(),
            read_post_audit_second_round(),
        )
        self.assertEqual(
            result.report["normal_post_audit_additions"],
            {FIRST_ROUND: 4, SECOND_ROUND: 0},
        )

    def test_unknown_score_bearing_candidate_header_fails_structurally(self) -> None:
        parsed = copy.deepcopy(self.reviewed_post_audit_fr)
        document = lxml_html.fromstring(parsed["text"])
        ruffin_header = next(
            header
            for header in document.xpath("//table")[0].xpath(".//th")
            if "Ruffin" in header.text_content()
        )
        ruffin_header.clear()
        ruffin_header.text = "Candidat inconnu"
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        parsed["revid"] += 1
        with self.assertRaisesRegex(
            SourceDriftError,
            "structural validation failed: .*unknown identity",
        ):
            reconcile_french_production_source(
                parsed,
                read_post_audit_first_round(),
                read_post_audit_second_round(),
            )

    def test_duplicate_candidate_identity_fails_structurally(self) -> None:
        parsed = copy.deepcopy(self.reviewed_post_audit_fr)
        document = lxml_html.fromstring(parsed["text"])
        table = document.xpath("//table")[0]
        ruffin_header = next(
            header for header in table.xpath(".//th") if "Ruffin" in header.text_content()
        )
        tondelier_header = next(
            header for header in table.xpath(".//th") if "Tondelier" in header.text_content()
        )
        ruffin_link = ruffin_header.xpath(".//a")[0]
        tondelier_link = tondelier_header.xpath(".//a")[0]
        ruffin_link.set("href", tondelier_link.get("href"))
        ruffin_link.text = tondelier_link.text
        header_rows = [
            row
            for row in table.xpath("./thead/tr | ./tbody/tr | ./tr")
            if not row.xpath("./td")
        ]
        candidate_headers = header_rows[1].xpath("./th")
        tondelier_index = candidate_headers.index(tondelier_header)
        ruffin_index = candidate_headers.index(ruffin_header)
        poll_row = next(
            row
            for row in table.xpath(".//tr[td]")
            if len(row.xpath("./td")) > ruffin_index + 3
            and row.xpath("./td[1]//a[@href]")
        )
        poll_row.xpath("./td")[tondelier_index + 3].text = "1"
        poll_row.xpath("./td")[ruffin_index + 3].text = "1"
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        parsed["revid"] += 1
        with self.assertRaisesRegex(
            SourceDriftError,
            "structural validation failed: .*duplicate candidates",
        ):
            reconcile_french_production_source(
                parsed,
                read_post_audit_first_round(),
                read_post_audit_second_round(),
            )

    def test_core_header_and_first_round_context_corruption_fail_structurally(self) -> None:
        for mutation in ("core", "context"):
            with self.subTest(mutation=mutation):
                parsed = copy.deepcopy(self.reviewed_post_audit_fr)
                document = lxml_html.fromstring(parsed["text"])
                table = document.xpath("//table")[0]
                if mutation == "core":
                    table.xpath(".//th")[0].text = "Organisation"
                    message = "malformed core headers"
                else:
                    headings = table.xpath(
                        "preceding::*[self::h2 or self::h3 or self::h4]"
                    )
                    headings[-1].text = "Données sans contexte électoral"
                    message = "invalid context"
                parsed["text"] = lxml_html.tostring(document, encoding="unicode")
                parsed["revid"] += 1
                with self.assertRaisesRegex(SourceDriftError, message):
                    reconcile_french_production_source(
                        parsed,
                        read_post_audit_first_round(),
                        read_post_audit_second_round(),
                    )

    def test_candidate_colspan_ambiguity_fails_closed(self) -> None:
        parsed = copy.deepcopy(self.reviewed_post_audit_fr)
        document = lxml_html.fromstring(parsed["text"])
        ruffin_header = next(
            header
            for header in document.xpath("//table")[0].xpath(".//th")
            if "Ruffin" in header.text_content()
        )
        ruffin_header.set("colspan", "2")
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        parsed["revid"] += 1
        with self.assertRaises(SourceDriftError):
            reconcile_french_production_source(
                parsed,
                read_post_audit_first_round(),
                read_post_audit_second_round(),
            )

    @staticmethod
    def _candidate_colspan_fixture(
        *, header_width: int = 2, body_width: int = 2, thead: bool = False
    ) -> dict:
        candidate_headers = (
            f'<th colspan="{header_width}"><a href="/wiki/Raphaël_Glucksmann">Raphaël Glucksmann</a></th>'
            if header_width > 1
            else '<th><a href="/wiki/Raphaël_Glucksmann">Raphaël Glucksmann</a></th><th>Édouard Philippe</th>'
        )
        scores = (
            f'<td colspan="{body_width}">11</td>'
            if body_width > 1
            else '<td>11</td><td>11</td>'
        )
        headers = (
            '<tr><th rowspan="2">Sondeur</th><th rowspan="2">Date</th>'
            '<th rowspan="2">Échantillon</th>'
            f'<th colspan="{max(header_width, 2)}"><img alt="portrait"></th>'
            '<th></th><th></th></tr>'
            f'<tr>{candidate_headers}<th>Jean-Luc Mélenchon</th>'
            '<th>Marine Le Pen</th></tr>'
        )
        rows = (
            '<tr><td rowspan="2"><a href="https://example.test/notice">Ifop</a></td>'
            '<td rowspan="2">25–29 septembre 2026</td>'
            f'<td rowspan="2">1597</td>{scores}<td>20</td><td>30</td></tr>'
            f'<tr>{scores}<td>21</td><td>31</td></tr>'
        )
        contents = (
            f'<thead>{headers}</thead><tbody>{rows}</tbody>'
            if thead else f'<tbody>{headers}{rows}</tbody>'
        )
        return {
            "revid": 1,
            "text": '<h2>Sondages concernant le premier tour</h2>'
            f'<h3>Second semestre 2026</h3><table>{contents}</table>',
        }

    def test_matched_candidate_header_body_colspan_collapses(self) -> None:
        for width, thead in ((2, False), (2, True), (3, False)):
            with self.subTest(width=width, thead=thead):
                fixture = self._candidate_colspan_fixture(
                    header_width=width, body_width=width, thead=thead
                )
                table = lxml_html.fromstring(fixture["text"]).xpath("//table")[0]
                self.assertEqual(
                    _matching_candidate_colspan_groups(table),
                    {(row, column): (row, 3, 3 + width)
                     for row in range(2) for column in range(3, 3 + width)},
                )
                with patch("poll_migration._french_runoff_table_plan", return_value=[]):
                    records = parse_french_frozen_fixture(fixture)["first_round"]
                self.assertEqual(len(records), 2)
                for record in records:
                    self.assertEqual(len(record["candidates"]), 3)
                    self.assertEqual(
                        record["candidates"][0],
                        {"name": "Raphaël Glucksmann", "score": 11},
                    )

    def test_header_only_candidate_colspan_fails_closed(self) -> None:
        fixture = self._candidate_colspan_fixture(body_width=1)
        table = lxml_html.fromstring(fixture["text"]).xpath("//table")[0]
        self.assertEqual(_matching_candidate_colspan_groups(table), {})
        with patch("poll_migration._french_runoff_table_plan", return_value=[]):
            with self.assertRaisesRegex(ValueError, "contradictory duplicate candidates"):
                parse_french_frozen_fixture(fixture)

    def test_body_only_candidate_colspan_preserves_distinct_candidates(self) -> None:
        fixture = self._candidate_colspan_fixture(header_width=1)
        table = lxml_html.fromstring(fixture["text"]).xpath("//table")[0]
        self.assertEqual(_matching_candidate_colspan_groups(table), {})
        with patch("poll_migration._french_runoff_table_plan", return_value=[]):
            records = parse_french_frozen_fixture(fixture)["first_round"]
        self.assertEqual(len(records[0]["candidates"]), 4)
        self.assertEqual(
            [item["name"] for item in records[0]["candidates"][:2]],
            ["Raphaël Glucksmann", "Édouard Philippe"],
        )

    def test_matched_candidate_colspan_conflicting_values_fail_closed(self) -> None:
        fixture = self._candidate_colspan_fixture()
        read_html = pd.read_html
        for conflict in ("score", "identity"):
            with self.subTest(conflict=conflict):
                def conflicting_frame(*args, **kwargs):
                    frames = read_html(*args, **kwargs)
                    frame = frames[0]
                    if conflict == "score":
                        frame.iat[0, 4] = ("12", None)
                    else:
                        columns = list(frame.columns)
                        columns[4] = (*columns[4][:-1], ("Édouard Philippe", None))
                        frame.columns = pd.MultiIndex.from_tuples(columns)
                    return frames

                with patch("poll_migration.pd.read_html", side_effect=conflicting_frame):
                    with self.assertRaisesRegex(ValueError, "contradictory duplicate candidates"):
                        parse_french_frozen_fixture(fixture)

    def test_candidate_colspan_different_span_boundaries_fail_closed(self) -> None:
        fixture = self._candidate_colspan_fixture(header_width=3, body_width=2)
        table = lxml_html.fromstring(fixture["text"]).xpath("//table")[0]
        self.assertEqual(_matching_candidate_colspan_groups(table), {})
        with self.assertRaisesRegex(ValueError, "contradictory duplicate candidates"):
            parse_french_frozen_fixture(fixture)

    def test_reviewed_factual_change_fails_semantically(self) -> None:
        parsed = copy.deepcopy(self.reviewed_post_audit_fr)
        document = lxml_html.fromstring(parsed["text"])
        row = next(
            row
            for row in document.xpath("//table")[0].xpath(".//tr[td]")
            if len(row.xpath("./td")) > 6 and row.xpath("./td[1]//a[@href]")
        )
        score_cell = next(
            cell
            for cell in row.xpath("./td")[3:]
            if cell.text_content().strip().replace(",", ".").replace(" ", "")
            in {"1", "1.0"}
        )
        score_cell.text = "1,5"
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        parsed["revid"] += 1
        with self.assertRaisesRegex(
            SourceDriftError,
            "semantic/evidence drift: reviewed first_round factual identities",
        ):
            reconcile_french_production_source(
                parsed,
                read_post_audit_first_round(),
                read_post_audit_second_round(),
            )

    def test_reviewed_source_provenance_change_fails_semantically(self) -> None:
        parsed = copy.deepcopy(self.reviewed_post_audit_fr)
        document = lxml_html.fromstring(parsed["text"])
        row = next(
            row
            for row in document.xpath("//table")[0].xpath(".//tr[td]")
            if len(row.xpath("./td")) > 6 and row.xpath("./td[1]//a[@href]")
        )
        pollster_link = row.xpath("./td[1]//a")[0]
        pollster_link.set("href", "https://example.test/changed-provenance")
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        parsed["revid"] += 1
        with self.assertRaisesRegex(
            SourceDriftError,
            "semantic/evidence drift: reviewed first_round provenance changed",
        ):
            reconcile_french_production_source(
                parsed,
                read_post_audit_first_round(),
                read_post_audit_second_round(),
            )

    def test_reviewed_cluster_source_refresh_preserves_exact_facts(self) -> None:
        parsed = copy.deepcopy(self.reviewed_post_audit_fr)
        document = lxml_html.fromstring(parsed["text"])
        source_links = document.xpath('//a[contains(@href, "37HISKBJDRBZZFYP2EYB7PDIXA")]')
        self.assertEqual(len(source_links), 1)
        source_links[0].set(
            "href",
            "https://www.commission-des-sondages.fr/notices/files/notices/"
            "2026/septembre/10251-pres-iv-cluster-17-le-point-5-septembre.pdf",
        )
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        parsed["revid"] += 1
        result = reconcile_french_production_source(
            parsed,
            read_post_audit_first_round(),
            read_post_audit_second_round(),
        )
        self.assertEqual(
            result.report["normal_post_audit_additions"],
            {FIRST_ROUND: 4, SECOND_ROUND: 0},
        )

    def test_reviewed_fail_closed_source_refresh_keeps_row_rejected(self) -> None:
        parsed = copy.deepcopy(self.reviewed_post_audit_fr)
        document = lxml_html.fromstring(parsed["text"])
        source_link = document.xpath('//a[contains(@href, "_905503")]')[0]
        source_link.set(
            "href",
            "https://www.commission-des-sondages.fr/notices/files/notices/"
            "2024/septembre/9889a-pres-iv-opinionway-challenges-18-septembre.pdf",
        )
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        parsed["revid"] += 1
        result = reconcile_french_production_source(
            parsed,
            read_post_audit_first_round(),
            read_post_audit_second_round(),
        )
        self.assertEqual(result.report["skips"]["fail_closed_rows"], 8)

        source_link.set(
            "href",
            "https://www.commission-des-sondages.fr/notices/files/notices/"
            "2024/septembre/unreviewed-source.pdf",
        )
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        parsed["revid"] += 1
        with self.assertRaisesRegex(
            SourceDriftError,
            "reviewed fail-closed row identity/provenance changed",
        ):
            reconcile_french_production_source(
                parsed,
                read_post_audit_first_round(),
                read_post_audit_second_round(),
            )

    def test_known_hollande_family_preserves_audited_runoff_locators(self) -> None:
        parsed = parse_french_frozen_fixture(post_audit_hollande_runoff_fixture())
        baseline = {
            record["source_locator"]: record
            for record in self.fr_parsed["second_round"]
        }
        incoming = {
            record["source_locator"]: record for record in parsed["second_round"]
        }
        for locator, record in baseline.items():
            with self.subTest(locator=locator):
                self.assertEqual(incoming[locator], record)

        new_locator = f"{POST_AUDIT_HOLLANDE_LE_PEN_LOCATOR}r1"
        self.assertEqual(set(incoming) - set(baseline), {new_locator})
        self.assertEqual(
            incoming[new_locator]["candidates"],
            [
                {"name": "François Hollande", "score": 46},
                {"name": "Marine Le Pen", "score": 54},
            ],
        )

    def test_known_hollande_family_is_a_normal_post_audit_addition(self) -> None:
        previous_first = read_pre_cutover_first_round()
        previous_second = read_pre_cutover_second_round()
        result = reconcile_french_production_source(
            post_audit_hollande_runoff_fixture(),
            previous_first,
            previous_second,
        )
        self.assertEqual(
            (len(result.first_round_events), len(result.second_round_events)),
            (232, 51),
        )
        self.assertEqual(
            result.report["normal_post_audit_additions"],
            {FIRST_ROUND: 0, SECOND_ROUND: 1},
        )
        previous_second_ids = {event["event_id"] for event in previous_second}
        self.assertTrue(
            previous_second_ids
            <= {event["event_id"] for event in result.second_round_events}
        )
        new_locator = f"{POST_AUDIT_HOLLANDE_LE_PEN_LOCATOR}r1"
        added = [
            event
            for event in result.second_round_events
            if event.get("migration_source_locator") == new_locator
        ]
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["migration_source_locator"], new_locator)

    def test_hollande_family_accepts_reviewed_live_reordering(self) -> None:
        previous_first = read_pre_cutover_first_round()
        previous_second = read_pre_cutover_second_round()

        result = reconcile_french_production_source(
            post_audit_hollande_reordered_runoff_fixture(),
            previous_first,
            previous_second,
        )

        self.assertEqual(
            (len(result.first_round_events), len(result.second_round_events)),
            (232, 51),
        )
        self.assertEqual(
            result.report["normal_post_audit_additions"],
            {FIRST_ROUND: 0, SECOND_ROUND: 1},
        )
        new_locator = f"{POST_AUDIT_HOLLANDE_LE_PEN_LOCATOR}r1"
        added = [
            event
            for event in result.second_round_events
            if event.get("migration_source_locator") == new_locator
        ]
        self.assertEqual(len(added), 1)

    def test_notice_10400_extracts_documented_wave_and_preserves_family_locators(self):
        source = self.notice_10400_source()
        self.assertEqual(source["revid"], 241704906)
        self.assertEqual(source["pageid"], 15568607)

        def families(parsed):
            tables = lxml_html.fromstring(parsed["text"]).xpath("//table")
            return {
                locator: canonical_french_runoff_heading(_preceding_heading(table))
                for locator, table in _french_runoff_table_plan(tables)
            }

        previous = families(self.fr)
        current = families(source)
        self.assertEqual({locator: current[locator] for locator in previous}, previous)
        self.assertEqual(
            {locator: heading for locator, heading in current.items()
             if locator not in previous},
            {
                "FR-POST-HOLLANDE-LE-PEN": "hypothese hollande le pen",
                "FR-POST-PHILIPPE-MELENCHON": "hypothese philippe melenchon",
                "FR-POST-LISNARD-LE-PEN": "hypothese lisnard le pen",
            },
        )
        rows = _assert_production_source_structure(source)
        runoffs = [row for row in rows[SECOND_ROUND] if row["source_url"] == NOTICE_10400_URL]
        self.assertEqual(len(runoffs), 4)
        self.assertEqual(
            {row["source_locator"]: {c["name"]: c["score"] for c in row["candidates"]}
             for row in runoffs},
            {
                "FR-POST-LISNARD-LE-PENr1": {"David Lisnard": 45, "Marine Le Pen": 55},
                "FR-R2r1": {"Raphaël Glucksmann": 42, "Marine Le Pen": 58},
                "FR-R3r1": {"Jean-Luc Mélenchon": 31, "Marine Le Pen": 69},
                "FR-R4r1": {"Édouard Philippe": 41, "Marine Le Pen": 59},
            },
        )
        for row in runoffs:
            self.assertEqual(
                (row["pollster"], row["fieldwork_start"], row["fieldwork_end"],
                 row["sample_size"], row["sample_scope"]),
                ("OpinionWay", "2026-11-25", "2026-11-26", 912, "reported"),
            )
        self.assertFalse(any(row["source_url"] == NOTICE_10400_URL for row in rows[FIRST_ROUND]))
        self.assertEqual(
            [row for row in rows["rejected"] if row["source_url"] == NOTICE_10400_URL],
            [{
                "source_locator": "FR-T0R1", "reason_code": "censored_score",
                "pollster": "OpinonWay", "fieldwork_start": "2026-11-25",
                "fieldwork_end": "2026-11-26", "sample_size": 912,
                "source_url": NOTICE_10400_URL,
            }],
        )

    def test_notice_10400_accepts_exact_relocation_and_mixed_links_without_rewriting(self):
        from public_poll_citations import load_reviews

        review = next(r for r in load_reviews() if r["notice_id"] == "commission:10400")
        relocated = review["official_url"]
        self.assertEqual(review["historical_url"], NOTICE_10400_URL)
        self.assertEqual(review["document_sha256"],
                         "0b74da87d845aa1320aacc32e455cf74b7a9e28b01b0c1401647ee29e370d943")
        source = self.notice_10400_source()
        baseline = _assert_production_source_structure(source)
        for mixed in (False, True):
            with self.subTest(mixed=mixed):
                document = lxml_html.fromstring(source["text"])
                anchors = document.xpath("//a[@href=$source]", source=NOTICE_10400_URL)
                self.assertEqual(len(anchors), 5)
                for index, anchor in enumerate(anchors):
                    if not mixed or index % 2 == 0:
                        anchor.set("href", relocated)
                    if _section_heading(anchor) == "sondages concernant le second tour":
                        anchor.addnext(lxml_html.fragment_fromstring("<small> pour CNews</small>"))
                if not mixed:
                    first_link = next(a for a in anchors if _section_heading(a) ==
                                      "sondages concernant le premier tour")
                    first_link.text = "OpinionWay"
                    first_link.addnext(lxml_html.fragment_fromstring("<small> pour CNews</small>"))
                parsed = {**source, "text": lxml_html.tostring(document, encoding="unicode")}
                actual = _assert_production_source_structure(parsed)
                expected = copy.deepcopy(baseline)
                if not mixed:
                    censored = next(row for row in expected["rejected"] if row["source_url"] == NOTICE_10400_URL)
                    censored["pollster"] = "OpinionWay pour CNews"
                for family in (SECOND_ROUND, "rejected"):
                    for row in expected[family]:
                        if row["source_url"] == NOTICE_10400_URL:
                            corresponding = next(row2 for row2 in actual[family]
                                                 if row2["source_locator"] == row["source_locator"])
                            self.assertIn(corresponding["source_url"], (NOTICE_10400_URL, relocated))
                            row["source_url"] = corresponding["source_url"]
                links = [row["source_url"] for family in (SECOND_ROUND, "rejected") for row in actual[family]
                         if row["source_url"] in (NOTICE_10400_URL, relocated)]
                self.assertEqual(links.count(relocated), 3 if mixed else 5)
                self.assertEqual(actual, expected)

    def test_notice_10400_runoff_review_uses_candidate_pairs_and_preserves_locators(self):
        from poll_migration import _review_opinionway_10400_wave

        source = self.notice_10400_source()
        baseline = _assert_production_source_structure(source)
        runoffs = [row for row in baseline[SECOND_ROUND] if row["source_url"] == NOTICE_10400_URL]
        censored = [row for row in baseline["rejected"] if row["source_url"] == NOTICE_10400_URL]
        locators = [row["source_locator"] for row in reversed(runoffs)]
        for row, locator in zip(runoffs, locators):
            row.update(source_locator=locator, pollster="OpinonWay pour CNews")
            row["candidates"].reverse()
        censored[0]["pollster"] = "OpinionWay pour CNews"

        _review_opinionway_10400_wave(source["revid"], [], runoffs, censored)

        self.assertEqual([row["source_locator"] for row in runoffs], locators)
        self.assertEqual({row["pollster"] for row in runoffs}, {"OpinionWay"})
        self.assertEqual({row["source_url"] for row in runoffs + censored}, {NOTICE_10400_URL})

    def test_notice_10400_relocated_guards_remain_fail_closed(self):
        from poll_migration import _review_opinionway_10400_wave
        from public_poll_citations import load_reviews

        review = next(r for r in load_reviews() if r["notice_id"] == "commission:10400")
        source = self.notice_10400_source()
        baseline = _assert_production_source_structure(source)
        relocated = review["official_url"]
        for mutation, error in (
            ("duplicate across both URLs", "contradicts Commission notice 10400"),
            ("unrelated URL", "lacks reviewed notice 10400 runoffs"),
            ("altered scores", "contradicts Commission notice 10400"),
            ("changed sample", "contradicts Commission notice 10400"),
            ("changed dates", "contradicts Commission notice 10400"),
            ("changed pollster", "contradicts Commission notice 10400"),
            ("changed candidate", "contradicts Commission notice 10400"),
            ("wrong runoff commissioner", "contradicts Commission notice 10400"),
            ("unreviewed commissioner", "lacks the reviewed censored"),
            ("missing censored", "lacks the reviewed censored"),
            ("duplicate censored", "lacks the reviewed censored"),
            ("unrelated censored", "lacks the reviewed censored"),
            ("numerical first round", "first-round score is censored"),
        ):
            with self.subTest(mutation=mutation):
                runoff = [copy.deepcopy(row) for row in baseline[SECOND_ROUND]
                          if row["source_url"] == NOTICE_10400_URL]
                censored = [copy.deepcopy(row) for row in baseline["rejected"]
                            if row["source_url"] == NOTICE_10400_URL]
                for row in runoff + censored:
                    row["source_url"] = relocated
                first = []
                if mutation == "duplicate across both URLs":
                    runoff.append({**runoff[0], "source_url": NOTICE_10400_URL})
                elif mutation == "unrelated URL":
                    runoff[0]["source_url"] = relocated + "?unreviewed"
                elif mutation == "altered scores":
                    runoff[0]["candidates"][0]["score"] += 1
                elif mutation == "changed sample":
                    runoff[0]["sample_size"] += 1
                elif mutation == "changed dates":
                    runoff[0]["fieldwork_start"] = "2026-11-24"
                elif mutation == "changed pollster":
                    runoff[0]["pollster"] = "Ifop"
                elif mutation == "changed candidate":
                    runoff[0]["candidates"][0]["name"] = "François Hollande"
                elif mutation == "wrong runoff commissioner":
                    runoff[0]["pollster"] = "OpinonWay pour un autre média"
                elif mutation == "unreviewed commissioner":
                    censored[0]["pollster"] = "OpinionWay pour un autre média"
                elif mutation == "missing censored":
                    censored.clear()
                elif mutation == "duplicate censored":
                    censored.append({**censored[0], "source_url": NOTICE_10400_URL})
                elif mutation == "unrelated censored":
                    censored[0]["source_url"] = "https://example.test/10400.pdf"
                else:
                    first = [censored[0].copy()]
                with self.assertRaisesRegex(ValueError, error):
                    _review_opinionway_10400_wave(source["revid"], first, runoff, censored)

    def test_notice_10400_replay_preserves_all_previous_objects_and_is_deterministic(self):
        source = self.notice_10400_source()
        previous_first, previous_second = self.notice_10400_previous()

        def integrate(first, second):
            return integrate_french_migration_source(
                source, first, second, [], retain_published_history=True,
            )

        replay = integrate(previous_first, previous_second)
        self.assertEqual(integrate(previous_first, previous_second), replay)
        first, second, report, _counts = replay
        self.assertEqual(report["unexplained_historical_losses"], 0)
        self.assertEqual(report["normal_post_audit_additions"], {FIRST_ROUND: 0, SECOND_ROUND: 4})
        self.assertEqual((len(first), len(second)), (387, 127))
        self.assertCountEqual(
            [event["event_id"] for event in first],
            [event["event_id"] for event in previous_first],
        )
        for before, after in ((previous_first, first), (previous_second, second)):
            by_id = {event["event_id"]: event for event in after}
            self.assertEqual(len(by_id), len(after))
            self.assertEqual([by_id[event["event_id"]] for event in before], before)
        old_ids = {event["event_id"] for event in previous_second}
        self.assertEqual(
            {event["migration_source_locator"]: event["event_id"]
             for event in second if event["event_id"] not in old_ids},
            {
                "FR-POST-LISNARD-LE-PENr1": "79b589c857b147047c5fb742b61abfbc60d96cb8c393a6202d471abfe72b1fda",
                "FR-R2r1": "fae9a4da1e518bfa8b84fd4ffe73e1d127ce64837933f19f290c2032d62596e6",
                "FR-R3r1": "49bc30a98a9d4d5d55c14f3d3ff35b9f29b1bdb31552ca5d311ffaa96c04e25e",
                "FR-R4r1": "ab8f43fbb5436da370e6f2f9421e199d5f22f7b4fa4cfda69e51e72b1fcf3dbd",
            },
        )
        self.assertEqual(integrate(first, second)[:2], (first, second))

    def test_notice_10400_runoff_structure_and_evidence_mutations_fail_closed(self):
        for mutation, error in (
            ("unknown family", "unreviewed French runoff family"),
            ("duplicate heading", "duplicate headings"),
            ("duplicate table", "exposes multiple tables"),
            ("wrong candidate link", "contradictory candidate identities"),
            ("wrong scores", "contradicts Commission notice 10400"),
            ("different source", "lacks reviewed notice 10400 runoffs"),
            ("wrong pollster", "contradicts Commission notice 10400"),
            ("wrong sample", "contradicts Commission notice 10400"),
            ("wrong fieldwork", "contradicts Commission notice 10400"),
            ("missing score", "missing runoff score"),
            ("missing row", "lacks reviewed notice 10400 runoffs"),
            ("missing family", "lacks reviewed notice 10400 runoffs"),
        ):
            with self.subTest(mutation=mutation):
                source = self.notice_10400_source()
                document = lxml_html.fromstring(source["text"])
                heading = document.get_element_by_id("Hypothèse_Lisnard_–_Le_Pen")
                table = next(
                    element for element in document.xpath("//table")
                    if _preceding_heading(element) == "hypothese lisnard le pen"
                )
                source_link = table.xpath(".//a[@href=$source]", source=NOTICE_10400_URL)[0]
                row = source_link.xpath("ancestor::tr[1]")[0]
                cells = row.xpath("./th | ./td")
                if mutation == "unknown family":
                    heading.text = "Hypothèse Lisnard – Attal"
                elif mutation == "duplicate heading":
                    heading.addprevious(copy.deepcopy(heading))
                elif mutation == "duplicate table":
                    table.addnext(copy.deepcopy(table))
                elif mutation == "wrong candidate link":
                    link = table.xpath(".//th//a[contains(@href, 'David_Lisnard')]")[-1]
                    link.set("href", "/wiki/Gabriel_Attal")
                elif mutation == "wrong scores":
                    cells[3].text, cells[4].text = "46", "54"
                elif mutation == "different source":
                    source_link.set("href", "https://example.com/another-survey.pdf")
                elif mutation == "wrong pollster":
                    source_link.text = "Elabe"
                elif mutation == "wrong sample":
                    cells[2].text = "913"
                elif mutation == "wrong fieldwork":
                    cells[1].text = "24-26 novembre 2026"
                elif mutation == "missing score":
                    cells[3].text = "—"
                elif mutation == "missing row":
                    row.getparent().remove(row)
                else:
                    table.getparent().remove(table)
                source["text"] = lxml_html.tostring(document, encoding="unicode")
                with self.assertRaisesRegex(SourceDriftError, error):
                    _assert_production_source_structure(source)

    def test_notice_10400_censored_first_round_cannot_be_replaced_by_exact_scores(self):
        source = self.notice_10400_source()
        document = lxml_html.fromstring(source["text"])
        row = next(
            link.xpath("ancestor::tr[1]")[0]
            for link in document.xpath("//a[@href=$source]", source=NOTICE_10400_URL)
            if _section_heading(link) == "sondages concernant le premier tour"
        )
        others = row.xpath("./td")[-1]
        others.clear()
        others.text = "2 Riner"
        source["text"] = lxml_html.tostring(document, encoding="unicode")
        with self.assertRaisesRegex(SourceDriftError, "first-round score is censored"):
            _assert_production_source_structure(source)

    def test_notice_10400_does_not_admit_a_changed_historical_runoff(self):
        source = self.notice_10400_source()
        document = lxml_html.fromstring(source["text"])
        historical = document.xpath("//a[contains(@href, '10393-pres-iv-vague-10')]")
        row = next(
            link.xpath("ancestor::tr[1]")[0] for link in historical
            if _preceding_heading(link) == "hypothese melenchon le pen"
        )
        cells = row.xpath("./td")
        for cell, score in zip(cells[3:5], ("36", "64"), strict=True):
            cell.clear(keep_tail=True)
            cell.text = score
        source["text"] = lxml_html.tostring(document, encoding="unicode")
        previous_first, previous_second = self.notice_10400_previous()
        with self.assertRaisesRegex(
            RehearsalError, "unregistered French row shares a review anchor",
        ):
            integrate_french_migration_source(
                source, previous_first, previous_second, [], retain_published_history=True,
            )

    @staticmethod
    def read_notice_10400_fixture(name, sha256):
        raw = gzip.decompress((ROOT / "test_fixtures/fr27_polling" / name).read_bytes())
        if hashlib.sha256(raw).hexdigest() != sha256:
            raise AssertionError(f"Frozen notice 10400 evidence changed: {name}")
        return json.loads(raw)

    def notice_10400_source(self):
        return self.read_notice_10400_fixture(
            "fr_mediawiki_241704906.json.gz",
            "e76862e67512e915c040b1fe5940b06cce7738ca260a593c22ed3f61c4501a5e",
        )["parse"]

    def notice_10400_previous(self):
        baseline = self.read_notice_10400_fixture(
            "notice_10400_previous_387_123.json.gz",
            "71f9ef2046eabc889b18ac49efd41a4e72357e7d5d30e6f4cfbff73d39dc05c6",
        )
        return baseline["first_round"], baseline["second_round"]

    def test_known_philippe_melenchon_family_is_a_normal_post_audit_addition(
        self,
    ) -> None:
        parsed = parse_french_frozen_fixture(
            post_audit_philippe_melenchon_runoff_fixture()
        )

        new_locator = (
            f"{POST_AUDIT_PHILIPPE_MELENCHON_LOCATOR}r1"
        )

        records = {
            record["source_locator"]: record
            for record in parsed["second_round"]
        }

        self.assertIn(new_locator, records)

        record = records[new_locator]

        self.assertEqual(record["pollster"], "YouGov")
        self.assertEqual(record["fieldwork_start"], "2026-09-17")
        self.assertEqual(record["fieldwork_end"], "2026-09-21")
        self.assertEqual(record["sample_size"], 1103)

        self.assertEqual(
            record["candidates"],
            [
                {"name": "Édouard Philippe", "score": 61},
                {"name": "Jean-Luc Mélenchon", "score": 39},
            ],
        )

        self.assertEqual(
            record["source_url"],
            (
                "https://www.commission-des-sondages.fr/notices/files/"
                "notices/2026/septembre/"
                "10270-pres-iv-yougov-huffpost-23-septembre.pdf"
            ),
        )

        baseline = reconcile_french_production_source(
            self.reviewed_post_audit_fr,
            read_post_audit_first_round(),
            read_post_audit_second_round(),
        )

        result = reconcile_french_production_source(
            post_audit_philippe_melenchon_runoff_fixture(),
            read_post_audit_first_round(),
            read_post_audit_second_round(),
        )

        self.assertEqual(
            len(result.first_round_events),
            len(baseline.first_round_events),
        )

        self.assertEqual(
            len(result.second_round_events),
            len(baseline.second_round_events) + 1,
        )

        self.assertEqual(
            result.report["normal_post_audit_additions"][FIRST_ROUND],
            baseline.report["normal_post_audit_additions"][FIRST_ROUND],
        )

        self.assertEqual(
            result.report["normal_post_audit_additions"][SECOND_ROUND],
            baseline.report["normal_post_audit_additions"][SECOND_ROUND] + 1,
        )

        baseline_second_ids = {
            event["event_id"]
            for event in baseline.second_round_events
        }

        result_second_ids = {
            event["event_id"]
            for event in result.second_round_events
        }

        self.assertLessEqual(
            baseline_second_ids,
            result_second_ids,
        )

        added = [
            event
            for event in result.second_round_events
            if event.get("migration_source_locator") == new_locator
        ]

        self.assertEqual(len(added), 1)

        self.assertEqual(
            added[0]["matchup_key"],
            make_scenario_key(
                [
                    "Édouard Philippe",
                    "Jean-Luc Mélenchon",
                ],
                round_name=SECOND_ROUND,
            ),
        )

    def test_reviewed_philippe_melenchon_heading_orders_share_identity(
        self,
    ) -> None:
        canonical_source = post_audit_philippe_melenchon_runoff_fixture()
        reversed_source = post_audit_melenchon_philippe_runoff_fixture()
        locator = f"{POST_AUDIT_PHILIPPE_MELENCHON_LOCATOR}r1"

        canonical_record = next(
            record
            for record in parse_french_frozen_fixture(canonical_source)[
                "second_round"
            ]
            if record["source_locator"] == locator
        )
        reversed_record = next(
            record
            for record in parse_french_frozen_fixture(reversed_source)[
                "second_round"
            ]
            if record["source_locator"] == locator
        )

        self.assertEqual(
            exact_factual_key(canonical_record),
            exact_factual_key(reversed_record),
        )
        self.assertEqual(
            {
                candidate["name"]: candidate["score"]
                for candidate in reversed_record["candidates"]
            },
            {"Jean-Luc Mélenchon": 39, "Édouard Philippe": 61},
        )
        self.assertEqual(reversed_record["pollster"], "YouGov")
        self.assertEqual(reversed_record["fieldwork_start"], "2026-09-17")
        self.assertEqual(reversed_record["fieldwork_end"], "2026-09-21")
        self.assertEqual(reversed_record["sample_size"], 1103)
        self.assertTrue(reversed_record["source_url"].endswith(
            "/10270-pres-iv-yougov-huffpost-23-septembre.pdf"
        ))

        canonical_result = reconcile_french_production_source(
            canonical_source,
            read_post_audit_first_round(),
            read_post_audit_second_round(),
        )
        canonical_event = next(
            event
            for event in canonical_result.second_round_events
            if event.get("migration_source_locator") == locator
        )
        self.assertEqual(
            canonical_event["event_id"],
            "f6df923b62a79fa7df1d65b9a8223650eb172610c1282b09587fbbbf440b7721",
        )
        historical_ids = {
            event["event_id"] for event in canonical_result.second_round_events
        }

        reversed_result = reconcile_french_production_source(
            reversed_source,
            canonical_result.first_round_events,
            canonical_result.second_round_events,
        )
        reversed_ids = {
            event["event_id"] for event in reversed_result.second_round_events
        }
        matching_events = [
            event
            for event in reversed_result.second_round_events
            if event["pollster"] == "YouGov"
            and event["fieldwork_start"] == "2026-09-17"
            and event["fieldwork_end"] == "2026-09-21"
            and event["sample_size"] == 1103
            and {
                candidate["name"]: candidate["score"]
                for candidate in event["candidates"]
            }
            == {"Jean-Luc Mélenchon": 39, "Édouard Philippe": 61}
        ]

        self.assertEqual(reversed_ids, historical_ids)
        self.assertEqual(len(matching_events), 1)
        self.assertEqual(matching_events[0], canonical_event)

        repeated = reconcile_french_production_source(
            reversed_source,
            reversed_result.first_round_events,
            reversed_result.second_round_events,
        )
        self.assertEqual(
            repeated.first_round_events,
            reversed_result.first_round_events,
        )
        self.assertEqual(
            repeated.second_round_events,
            reversed_result.second_round_events,
        )

    def test_runoff_families_and_candidate_headers_remain_strict(self) -> None:
        previous_first = read_pre_cutover_first_round()
        previous_second = read_pre_cutover_second_round()

        unknown_family = post_audit_hollande_runoff_fixture()
        document = lxml_html.fromstring(unknown_family["text"])
        heading = document.xpath('//h4[@id="Hypothèse_Hollande_–_Le_Pen"]')[0]
        heading.text = "Hypothèse inconnue – Le Pen"
        unknown_family["text"] = lxml_html.tostring(document, encoding="unicode")
        with self.subTest(drift="family"), self.assertRaisesRegex(
            SourceDriftError, "unreviewed French runoff family"
        ):
            reconcile_french_production_source(
                unknown_family,
                previous_first,
                previous_second,
            )

        mutated = post_audit_hollande_runoff_fixture()
        document = lxml_html.fromstring(mutated["text"])
        hollande_header = document.xpath("//table")[12].xpath(".//tr[2]/th[1]")[0]
        hollande_header.clear()
        hollande_header.text = "Candidat PS"
        mutated["text"] = lxml_html.tostring(document, encoding="unicode")
        with self.subTest(drift="candidate"), self.assertRaisesRegex(
            SourceDriftError, "runoff table .* ambiguous headers"
        ):
            reconcile_french_production_source(
                mutated,
                previous_first,
                previous_second,
            )

        yearless_without_source_year = (
            post_audit_philippe_melenchon_runoff_fixture()
        )
        document = lxml_html.fromstring(
            yearless_without_source_year["text"]
        )

        heading = document.xpath(
            '//h4[@id="Hypothèse_Philippe_–_Mélenchon"]'
        )[0].getparent()

        table = heading.getnext()

        source_link = next(
            link
            for link in table.xpath(".//a[@href]")
            if "10270-pres-iv-yougov-huffpost-23-septembre.pdf"
            in link.get("href", "")
        )

        source_link.set(
            "href",
            "https://example.test/yearless-yougov",
        )

        yearless_without_source_year["text"] = (
            lxml_html.tostring(
                document,
                encoding="unicode",
            )
        )

        with (
            self.subTest(drift="yearless runoff source year"),
            self.assertRaisesRegex(
                ValueError,
                (
                    "yearless runoff date lacks "
                    "reviewed Commission notice year"
                ),
            ),
        ):
            parse_french_frozen_fixture(
                yearless_without_source_year
            )

        missing_table = post_audit_hollande_runoff_fixture()
        document = lxml_html.fromstring(missing_table["text"])
        table = next(
            table
            for table in document.xpath("//table")
            if "Ruffin" in " ".join(
                header.text_content() for header in table.xpath(".//th")
            )
            and "Le Pen" in " ".join(
                header.text_content() for header in table.xpath(".//th")
            )
        )
        table.getparent().remove(table)
        missing_table["text"] = lxml_html.tostring(document, encoding="unicode")
        with self.subTest(drift="missing table"), self.assertRaisesRegex(
            SourceDriftError, "lacks audited runoff tables"
        ):
            reconcile_french_production_source(
                missing_table,
                previous_first,
                previous_second,
            )

    def test_header_reference_marker_does_not_change_semantic_schema(self) -> None:
        parsed = copy.deepcopy(self.fr)
        document = lxml_html.fromstring(parsed["text"])
        attal_header = next(
            header
            for header in document.xpath("//table")[0].xpath(".//th")
            if "Attal" in header.text_content()
        )
        reference = lxml_html.Element("sup", {"class": "reference"})
        reference.text = "c"
        attal_header.append(reference)
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        parsed["revid"] += 1
        result = reconcile_french_production_source(
            parsed,
            read_pre_cutover_first_round(),
            read_pre_cutover_second_round(),
        )
        self.assertEqual(
            (len(result.first_round_events), len(result.second_round_events)),
            (232, 50),
        )

    def test_august_harris_first_round_wave_is_frozen(self) -> None:
        wave = [
            record
            for record in self.fr_parsed["first_round"]
            if record["fieldwork_start"] == "2026-08-18"
            and record["fieldwork_end"] == "2026-08-19"
        ]
        self.assertEqual(len(wave), 5)
        self.assertEqual({record["sample_size"] for record in wave}, {1764})
        self.assertEqual(
            {record["source_locator"] for record in wave},
            {"FR-T0R2", "FR-T0R3", "FR-T0R4", "FR-T0R5", "FR-T0R6"},
        )

    def test_august_harris_runoffs_are_exact(self) -> None:
        expected = {
            "FR-R1r1": {"Gabriel Attal": 43, "Marine Le Pen": 57},
            "FR-R3r1": {"Jean-Luc Mélenchon": 32, "Marine Le Pen": 68},
            "FR-R4r1": {"Édouard Philippe": 45, "Marine Le Pen": 55},
        }
        records = {
            record["source_locator"]: record
            for record in self.fr_parsed["second_round"]
        }
        for locator, scores in expected.items():
            with self.subTest(locator=locator):
                record = records[locator]
                self.assertEqual(record["fieldwork_start"], "2026-08-18")
                self.assertEqual(record["fieldwork_end"], "2026-08-19")
                self.assertEqual(record["sample_size"], 1764)
                self.assertEqual(
                    {item["name"]: item["score"] for item in record["candidates"]},
                    scores,
                )

    def test_eight_parser_level_fail_closed_rows_are_exact(self) -> None:
        rejected = {
            record["source_locator"]: record["reason_code"]
            for record in self.fr_parsed["rejected"]
        }
        self.assertEqual(
            rejected,
            {
                "FR-T0R14": "censored_score",
                "FR-T2R46": "unnamed_generic_candidate",
                "FR-T2R47": "unnamed_generic_candidate",
                "FR-T2R48": "unnamed_generic_candidate",
                "FR-T3R5": "censored_score",
                "FR-T3R7": "censored_score",
                "FR-T3R9": "censored_score",
                "FR-T3R10": "censored_score",
            },
        )


    def current_source(self):
        return load_mediawiki_fixture((ROOT / "test_fixtures/fr27_polling") / "fr_mediawiki_240287946.json", 240287946)

    def test_split_quarter_table_ownership(self):
        fixture = (ROOT / "test_fixtures/fr27_polling/fr_split_quarter.html").read_text("utf8")

        def plan(source):
            tree = lxml_html.fromstring(source)
            return [_preceding_heading(table) for table in
                    _french_first_round_table_plan(tree.xpath("//table"))]

        self.assertEqual(plan(fixture), [
            "decembre 2026", "octobre novembre 2026", "juillet septembre 2026",
        ])
        spring = (fixture.replace("2026", "2027").replace("Second", "Premier")
                  .replace("Décembre", "Juin").replace("Octobre-novembre", "Avril-mai")
                  .replace("Juillet-septembre", "Janvier-mars"))
        self.assertEqual(plan(spring), ["juin 2027", "avril mai 2027", "janvier mars 2027"])
        for invalid in ("Décembre", "Novembre-octobre", "Octobre-décembre",
                        "Septembre-octobre", "Juin", "Octobre-octobre", "Fin novembre"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                plan(fixture.replace("Octobre-novembre", invalid))
        with self.assertRaises(ValueError):
            plan(fixture.replace("Décembre 2026", "Décembre 2025"))

    def test_current_fixture_bytes_and_h5_leaf_ownership(self):
        parsed = self.current_source()
        self.assertEqual(hashlib.sha256(((ROOT / "test_fixtures/fr27_polling") / "fr_mediawiki_240287946.json").read_bytes()).hexdigest(),
                         "957320e5b203d5f25e96a9be8b0918a8da17dd965057d9f8f15f111846b126e6")
        tree = lxml_html.fromstring(parsed["text"])
        tables = _french_first_round_table_plan(tree.xpath("//table"))
        self.assertEqual([_preceding_heading(t) for t in tables[:2]],
                         ["octobre decembre 2026", "juillet septembre 2026"])
        rows = parse_french_frozen_fixture(parsed)
        self.assertEqual((len(rows[FIRST_ROUND]), len(rows[SECOND_ROUND]), len(rows["rejected"])), (256, 79, 13))
        self.assertFalse(any(r["source_locator"].startswith("FR-T0") for r in rows[FIRST_ROUND] + rows["rejected"]))
        self.assertEqual(sum(r["source_locator"].startswith("FR-T1") for r in rows[FIRST_ROUND]), 86)
        self.assertEqual(sum(r["source_locator"].startswith("FR-T1") for r in rows["rejected"]), 6)

    def test_current_child_heading_mutations_cannot_broaden_acceptance(self):
        for mutation in ("remove", "remove_first", "rename", "promote", "duplicate", "wrong_parent", "nested", "presentation", "presentation_only"):
            with self.subTest(mutation=mutation):
                parsed = self.current_source()
                tree = lxml_html.fromstring(parsed["text"])
                tables = _french_first_round_table_plan(tree.xpath("//table"))
                heading = tables[1].xpath("preceding::h5[1]")[0]
                if mutation == "remove_first":
                    first = tables[0].xpath("preceding::h5[1]")[0]
                    first.getparent().remove(first)
                elif mutation == "remove": heading.getparent().remove(heading)
                elif mutation == "rename": heading.text = "Unreviewed period"
                elif mutation == "promote": heading.tag = "h4"
                elif mutation == "wrong_parent": heading.xpath("preceding::h4[1]")[0].text = "Premier semestre 2026"
                elif mutation == "duplicate": tables[1].addnext(copy.deepcopy(tables[1]))
                elif mutation == "presentation_only": tables[1].set("role", "presentation")
                elif mutation == "nested": tables[1].xpath(".//td")[0].append(lxml_html.fromstring("<table><tr><td>2</td></tr></table>"))
                else: tables[1].addnext(lxml_html.fromstring("<table><tr><td>Presentation</td></tr></table>"))
                parsed["text"] = lxml_html.tostring(tree, encoding="unicode")
                with self.assertRaises(ValueError): parse_french_frozen_fixture(parsed)

    def test_historical_fixture_acceptance_and_rejection_semantics(self):
        for revision, counts in ((238906992, (191,48,8)), (239248634,(209,63,8)),
                (239255702,(218,66,8)), (239587014,(231,71,13)),
                (240128358,(256,79,14)), (240131611,(256,79,14))):
            with self.subTest(revision=revision):
                rows = parse_french_frozen_fixture(load_mediawiki_fixture((ROOT / "test_fixtures/fr27_polling") / f"fr_mediawiki_{revision}.json", revision))
                self.assertEqual(tuple(len(rows[k]) for k in (FIRST_ROUND,SECOND_ROUND,"rejected")),counts)

    def test_structured_autres_explicit_pairing_and_document_order(self):
        from poll_migration import _french_other_candidates
        for entries in (("2<br><a href='/wiki/Fran%C3%A7ois_Ruffin'>Ruffin</a>", "1<br><a href='/wiki/Xavier_Bertrand'>Bertrand</a>"),
                        ("1 Bertrand", "2 Ruffin")):
            result = _french_other_candidates(lxml_html.fromstring("<td>"+"<hr>".join(entries)+"</td>"))
            self.assertEqual(sorted((c["name"],c["score"]) for c in result), [("François Ruffin",2),("Xavier Bertrand",1)])
            self.assertEqual(result[0]["score"], 2 if entries[0].startswith("2") else 1)

    def test_structured_autres_malformed_entries_fail_closed(self):
        from poll_migration import _french_other_candidates
        for content in ("Ruffin 2", "2 Ruffin 1 Bertrand", "2 1 Ruffin Bertrand", "Ruffin",
                        "2", "2 Ruffin<hr>1", "2 Ruffin<hr>Bertrand", "2 Ruffin<hr>",
                        "2 Ruffin<hr>2 Ruffin", "2 Ruffin wins a primary",
                        "2<a href='/wiki/Fran%C3%A7ois_Ruffin'>Ruffin</a><a href='/wiki/Xavier_Bertrand'>Bertrand</a>",
                        "2<a href='/wiki/Xavier_Bertrand'>Ruffin</a>"):
            with self.subTest(content=content), self.assertRaises(ValueError):
                _french_other_candidates(lxml_html.fromstring("<td>"+content+"</td>"))

    def test_dedicated_candidate_and_autres_duplicate_fails_closed(self):
        parsed = self.current_source()
        tree = lxml_html.fromstring(parsed["text"])
        table = _french_first_round_table_plan(tree.xpath("//table"))[1]
        row = next(r for r in table.xpath(".//tr[td]") if "3,5Lisnard" in r.text_content())
        row.xpath("./td")[-1].append(lxml_html.fromstring("<span><hr>2<a href='/wiki/Nathalie_Arthaud'>Arthaud</a></span>"))
        parsed["text"] = lxml_html.tostring(tree,encoding="unicode")
        with self.assertRaisesRegex(ValueError,"duplicate candidate in Autres"): parse_french_frozen_fixture(parsed)

    def test_current_and_previous_complete_source_maps_and_runoffs_match(self):
        previous = parse_french_frozen_fixture(load_mediawiki_fixture((ROOT / "test_fixtures/fr27_polling") / "fr_mediawiki_240131611.json",240131611))
        current = parse_french_frozen_fixture(self.current_source())
        self.assertEqual([{k:v for k,v in r.items() if k != "source_locator"} for r in previous[SECOND_ROUND]],
                         [{k:v for k,v in r.items() if k != "source_locator"} for r in current[SECOND_ROUND]])
        self.assertEqual({exact_factual_key(r) for r in previous[FIRST_ROUND]},
                         {exact_factual_key(r) for r in current[FIRST_ROUND]})
        for locator, count in (("FR-T1R10",14),("FR-T1R21",16),("FR-T1R58",12)):
            self.assertEqual(len(next(r for r in current[FIRST_ROUND] if r["source_locator"]==locator)["candidates"]),count)


    def test_historical_row_metadata_rejections_and_runoffs_match_before_repair(self):
        # Digests captured from HEAD before changing either parser path.
        expected = {238906992: ('9088091621c700bac648d4eb086f7df14b6b250b9ff347d0c6fcad7e276a9a4d', 'f3a0954e3486df007da457cf0c1aeaa09f793cad51aa86deefe079ec4646a723', '554034cf648a4fd1e00afd4c9e53872efdd3ba220c70494dd729c8edbc8a8403'), 239248634: ('7cadee6e62268b21b46594ca1c5d500c24599941909cb7fe7e31054997d22bea', 'a0999858a0c1212167310e5ecde7f251aa23280e328b141fcf691fe55460addd', '8d3ce4012a6e9bac38d3c8b004fcee7e518cb2da1b411603a149b86c8d8d8cb7'), 239255702: ('2b130aeb92bfda3d288709b3526b7a4f28fa1ee97b05afa6fa4cbfbb2998effa', '37a963f0a1f2fa239495291c22f1753ec6b6bc400dd43d845be80f531739cf45', '301227ecf90400a968012bedbb95e93d99e72115be8455e0f2d2cec6bac1d807'), 239587014: ('87d4e7c2f065a50e2105b9e21560ecf4f9aae03c0849e743823fd23e2c9c7c28', 'bceb40aabca7fe46a6f5f40e88c57fad4a43019be190e42eb824a87865125b1f', '52e8894754edd0d0e02c2889772195edca4bc4b55cfe4d632f2a3af3bf7824d3'), 240128358: ('59cd9e04a43b9ca58f3b2de6d4d5fc9696799e127f857427256d1c4152d2bbe6', '277342308519796b1b7ddb401941d323313dab35d1afb909c6e473b378855132', '80395151befc7b6c6324d3540ee672c9c45fdb38a3ebdc2041589f9e53e48ba6'), 240131611: ('59cd9e04a43b9ca58f3b2de6d4d5fc9696799e127f857427256d1c4152d2bbe6', '277342308519796b1b7ddb401941d323313dab35d1afb909c6e473b378855132', '80395151befc7b6c6324d3540ee672c9c45fdb38a3ebdc2041589f9e53e48ba6')}
        def digest(value):
            return hashlib.sha256(json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        for revision, fingerprints in expected.items():
            with self.subTest(revision=revision):
                rows=parse_french_frozen_fixture(load_mediawiki_fixture((ROOT / "test_fixtures/fr27_polling") / f"fr_mediawiki_{revision}.json",revision))
                observed=(digest([{k:v for k,v in r.items() if k!="candidates"} for r in rows[FIRST_ROUND]]),
                          digest(rows["rejected"]),digest(rows[SECOND_ROUND]))
                self.assertEqual(observed,fingerprints)

    def test_reordered_autres_dom_entries_preserve_complete_factual_keys(self):
        parsed=self.current_source()
        before=parse_french_frozen_fixture(parsed)
        tree=lxml_html.fromstring(parsed["text"])
        cell=next(c for c in tree.xpath("//td[.//hr]") if "Bertrand" in c.text_content())
        inner=(cell.text or "")+"".join(lxml_html.tostring(c,encoding="unicode") for c in cell)
        entries=re.split(r"<hr\b[^>]*>",inner)
        replacement=lxml_html.fromstring("<td>"+"<hr>".join(reversed(entries))+"</td>")
        cell.getparent().replace(cell,replacement)
        parsed["text"]=lxml_html.tostring(tree,encoding="unicode")
        after=parse_french_frozen_fixture(parsed)
        self.assertEqual({exact_factual_key(r) for r in before[FIRST_ROUND]},
                         {exact_factual_key(r) for r in after[FIRST_ROUND]})
        row=next(r for r in after[FIRST_ROUND] if r["source_locator"]=="FR-T1R21")
        self.assertEqual([c["name"] for c in row["candidates"][-4:]],
                         ["Xavier Bertrand","Dominique de Villepin","François Ruffin","David Lisnard"])


    def _ifop_10314_source(self, revision=240408882):
        return load_mediawiki_fixture(
            ROOT / f"test_fixtures/fr27_polling/fr_mediawiki_{revision}.json",
            revision,
        )

    def _ifop_10314_semantics(self, parsed):
        return [
            {key: value for key, value in row.items() if key != "source_locator"}
            for row in parse_french_frozen_fixture(parsed)[FIRST_ROUND]
            if "10314-pres-" in row["source_url"]
        ]

    def _ifop_10314_dom_rows(self, document):
        first = document.xpath(
            '//a[contains(@href,"10314-pres-")]/ancestor::tr[1]'
        )[0]
        return [first, *list(first.itersiblings("tr"))[:3]]

    def test_ifop_10314_historical_and_live_revisions_preserve_reviewed_facts(self):
        # Captured from the successful old parser BEFORE the identity fix.
        expected_digest = "016c29648f45b03bd630628f1f587d8361340a4fb091b34d5f0d6478ce1fd2ee"
        for revision in (240408882, 240418689):
            with self.subTest(revision=revision):
                rows = self._ifop_10314_semantics(self._ifop_10314_source(revision))
                self.assertEqual(len(rows), 4)
                encoded = json.dumps(
                    rows, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                ).encode()
                self.assertEqual(hashlib.sha256(encoded).hexdigest(), expected_digest)

    def test_ifop_10314_real_cnews_insertion_changes_no_ifop_facts(self):
        parsed = self._ifop_10314_source()
        expected = self._ifop_10314_semantics(parsed)
        document = lxml_html.fromstring(parsed["text"])
        live_document = lxml_html.fromstring(self._ifop_10314_source(240418689)["text"])
        cnews = live_document.xpath(
            '//a[contains(@href,"10319-pres-iv-opinionway-cnews")]/ancestor::tr[1]'
        )[0]
        presitrack = document.xpath(
            '//a[contains(@href,"Vague%203")]/ancestor::tr[1]'
        )[0]
        presitrack.addprevious(copy.deepcopy(cnews))
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        self.assertEqual(self._ifop_10314_semantics(parsed), expected)

    def test_ifop_10314_moving_source_block_preserves_corrections(self):
        parsed = self._ifop_10314_source()
        expected = self._ifop_10314_semantics(parsed)
        document = lxml_html.fromstring(parsed["text"])
        rows = self._ifop_10314_dom_rows(document)
        # Move the complete rowspan-owned source block after all unrelated rows.
        parent = rows[0].getparent()
        for row in rows:
            parent.append(row)
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        self.assertEqual(self._ifop_10314_semantics(parsed), expected)
        locators = [r["source_locator"] for r in parse_french_frozen_fixture(parsed)[FIRST_ROUND]
                    if "10314-pres-" in r["source_url"]]
        self.assertNotIn("FR-T0R4", locators)
        self.assertNotIn("FR-T0R7", locators)

    def test_ifop_10314_ordinary_ballots_ignore_all_locators(self):
        from poll_migration import _apply_reviewed_ifop_10314_arthaud_zero_correction
        rows = self._ifop_10314_semantics(self._ifop_10314_source())
        for row in rows[1:3]:
            for locator in ("FR-T0R4", "FR-T0R6", "FR-T0R7", "FR-T42R999"):
                with self.subTest(locator=locator, candidates=row["candidates"]):
                    record = {**copy.deepcopy(row), "source_locator": locator}
                    self.assertEqual(
                        _apply_reviewed_ifop_10314_arthaud_zero_correction(record), record,
                    )

    def test_ifop_10314_changed_targets_fail_after_position_shift(self):
        for target_index in (0, 3):
            for change in ("score", "arthaud", "lineup"):
                with self.subTest(target=target_index, change=change):
                    parsed = self._ifop_10314_source(240418689)
                    document = lxml_html.fromstring(parsed["text"])
                    row = self._ifop_10314_dom_rows(document)[target_index]
                    offset = 3 if target_index == 0 else 0
                    # Mutate real source cells, then run the entire parser.
                    column = {"score": 4, "arthaud": 0, "lineup": 2}[change]
                    cell = row.xpath("./td")[offset + column]
                    cell.clear()
                    cell.text = {"score": "12", "arthaud": "0,5", "lineup": "—"}[change]
                    parsed["text"] = lxml_html.tostring(document, encoding="unicode")
                    with self.assertRaisesRegex(ValueError, "reviewed Ifop 10314 source representation changed"):
                        parse_french_frozen_fixture(parsed)

    def test_ifop_10314_unknown_same_source_lineup_still_fails_closed(self):
        parsed = self._ifop_10314_source()
        document = lxml_html.fromstring(parsed["text"])
        ordinary = self._ifop_10314_dom_rows(document)[1]
        cell = ordinary.xpath("./td")[2]  # Roussel is no longer tested.
        cell.clear()
        cell.text = "—"
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        with self.assertRaisesRegex(ValueError, "reviewed Ifop 10314 source representation changed"):
            parse_french_frozen_fixture(parsed)

    def test_ifop_10314_attal_removal_from_second_target_fails_closed(self):
        for revision in (240408882, 240418689):
            with self.subTest(revision=revision):
                parsed = self._ifop_10314_source(revision)
                document = lxml_html.fromstring(parsed["text"])
                target = self._ifop_10314_dom_rows(document)[3]
                cell = target.xpath("./td")[5]  # Attal; keep the source Arthaud=0.
                cell.clear()
                cell.text = "—"
                parsed["text"] = lxml_html.tostring(document, encoding="unicode")
                with self.assertRaisesRegex(ValueError, "reviewed Ifop 10314 source representation changed"):
                    parse_french_frozen_fixture(parsed)

    def test_ifop_10314_symmetric_target_to_ordinary_collisions_fail_closed(self):
        for target_index, centrist_column in ((3, 6), (0, 5), (0, 6)):
            with self.subTest(target=target_index, centrist=centrist_column):
                parsed = self._ifop_10314_source(240418689)
                document = lxml_html.fromstring(parsed["text"])
                target = self._ifop_10314_dom_rows(document)[target_index]
                cells = target.xpath("./td")
                offset = 3 if target_index == 0 else 0
                if target_index == 0:
                    # Remove the three explicitly listed extras, so this target
                    # too collapses to an ordinary candidate-name set.
                    cells[-1].clear()
                    cells[-1].text = "—"
                cells[offset + centrist_column].clear()
                cells[offset + centrist_column].text = "—"
                parsed["text"] = lxml_html.tostring(document, encoding="unicode")
                with self.assertRaisesRegex(ValueError, "reviewed Ifop 10314 source representation changed"):
                    parse_french_frozen_fixture(parsed)

    def test_ifop_10314_ordinary_semantic_mutations_fail_closed(self):
        for ordinary_index in (1, 2):
            for change in ("score", "remove", "add", "substitute"):
                with self.subTest(ordinary=ordinary_index, change=change):
                    parsed = self._ifop_10314_source(240418689)
                    document = lxml_html.fromstring(parsed["text"])
                    cells = self._ifop_10314_dom_rows(document)[ordinary_index].xpath("./td")
                    if change in {"score", "remove", "substitute"}:
                        cell = cells[4 if change == "score" else 2]
                        cell.clear()
                        cell.text = "12" if change == "score" else "—"
                    if change in {"add", "substitute"}:
                        cell = cells[-1]
                        cell.clear()
                        cell.text = "1 "
                        link = lxml_html.Element("a", href="/wiki/David_Lisnard")
                        link.text = "Lisnard"
                        cell.append(link)
                    parsed["text"] = lxml_html.tostring(document, encoding="unicode")
                    with self.assertRaisesRegex(ValueError, "reviewed Ifop 10314 source representation changed"):
                        parse_french_frozen_fixture(parsed)

    def test_ifop_10314_repaired_source_keeps_exact_corrected_output(self):
        parsed = self._ifop_10314_source(240418689)
        expected = self._ifop_10314_semantics(parsed)
        document = lxml_html.fromstring(parsed["text"])
        rows = self._ifop_10314_dom_rows(document)
        for target_index, column in ((0, 3), (3, 0)):
            cell = rows[target_index].xpath("./td")[column]
            cell.clear()
            cell.text = "—"
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        self.assertEqual(self._ifop_10314_semantics(parsed), expected)

    def test_ifop_10314_fingerprints_ignore_candidate_presentation_order(self):
        from poll_migration import _apply_reviewed_ifop_10314_arthaud_zero_correction
        records = self._ifop_10314_semantics(self._ifop_10314_source())
        records.append(self._ifop_10314_expanded_row())
        for record in records:
            with self.subTest(candidates=record["candidates"]):
                reordered = copy.deepcopy(record)
                reordered["candidates"].reverse()
                before = _apply_reviewed_ifop_10314_arthaud_zero_correction(record)
                after = _apply_reviewed_ifop_10314_arthaud_zero_correction(reordered)
                self.assertEqual(exact_factual_key(before), exact_factual_key(after))

    def test_ifop_10314_unrelated_provenance_cannot_receive_correction(self):
        from poll_migration import _apply_reviewed_ifop_10314_arthaud_zero_correction
        changes = (
            {"source_url": "https://example.org/10314.pdf"},
            {"pollster": "OpinionWay"},
            {"fieldwork_start": "2026-10-11"},
            {"fieldwork_end": "2026-10-15"},
            {"sample_size": 1391},
            {"sample_scope": "registered"},
        )
        for fields in changes:
            with self.subTest(fields=fields):
                record = {**self._ifop_10314_expanded_row(), **fields}
                self.assertEqual(
                    _apply_reviewed_ifop_10314_arthaud_zero_correction(record), record,
                )

    def test_ifop_10314_replay_keeps_censored_ballots_and_other_records_exact(self):
        old = parse_french_frozen_fixture(self._ifop_10314_source())
        new = parse_french_frozen_fixture(self._ifop_10314_source(240418689))
        for round_name in (FIRST_ROUND, SECOND_ROUND):
            self.assertEqual(
                {exact_factual_key(row) for row in old[round_name]},
                {exact_factual_key(row) for row in new[round_name]},
            )
        self.assertEqual((len(new[FIRST_ROUND]), len(new[SECOND_ROUND])), (269, 86))
        self.assertEqual(len(old["rejected"]), 14)
        self.assertEqual(len(new["rejected"]), 15)
        self.assertEqual(sum(r["reason_code"] == "censored_score" for r in new["rejected"]), 10)
        cnews = [r for r in new["rejected"] if "10319-pres-" in r["source_url"]]
        self.assertEqual(len(cnews), 1)
        self.assertEqual(cnews[0]["reason_code"], "censored_score")


class RegistryBuilderTests(unittest.TestCase):
    def test_generation_is_deterministic_and_matches_committed_bytes(self) -> None:
        first = registry_builder.canonical_registry_bytes(
            registry_builder.build_registry()
        )
        second = registry_builder.canonical_registry_bytes(
            registry_builder.build_registry()
        )
        self.assertEqual(first, second)
        self.assertEqual(
            first,
            (ROOT / "fr27_poll_migration_registry.json").read_bytes(),
        )

    def test_help_and_check_are_read_only_cli_operations(self) -> None:
        registry_path = ROOT / "fr27_poll_migration_registry.json"
        builder_path = ROOT / "build_fr27_poll_migration_registry.py"
        before = registry_path.read_bytes()
        before_stat = registry_path.stat()
        for option in ("--help", "--check"):
            with self.subTest(option=option):
                result = subprocess.run(
                    [sys.executable, "-B", str(builder_path), option],
                    cwd=ROOT,
                    check=False,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(registry_path.read_bytes(), before)
                self.assertEqual(registry_path.stat().st_mtime_ns, before_stat.st_mtime_ns)
                if option == "--help":
                    self.assertIn("--check", result.stdout)
                else:
                    self.assertIn("Registry check passed", result.stdout)

    def test_check_reports_stale_registry_without_rewriting_it(self) -> None:
        class StaleReadOnlyOutput:
            name = "stale-registry.json"

            def __init__(self) -> None:
                self.read_count = 0

            def read_bytes(self) -> bytes:
                self.read_count += 1
                return b"stale\r\n"

            def __str__(self) -> str:
                return self.name

        stale = StaleReadOnlyOutput()
        with patch.object(registry_builder, "OUTPUT", stale):
            with redirect_stdout(io.StringIO()) as output:
                result = registry_builder.main(["--check"])
        self.assertEqual(result, 1)
        self.assertEqual(stale.read_count, 1)
        self.assertIn("is stale", output.getvalue())


class CutoverRehearsalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.parsed = load_mediawiki_fixture(FRENCH_FIXTURE, 238906992)

    def test_frozen_rehearsal_proves_audited_accounting_without_writes(self) -> None:
        production_paths = (ROOT / "polls.json", ROOT / "second_round_polls.json")
        before = {path: path.read_bytes() for path in production_paths}
        result = rehearse_pre_cutover(copy.deepcopy(self.parsed))
        after = {path: path.read_bytes() for path in production_paths}
        self.assertEqual(after, before)
        self.assertEqual(
            result.report,
            {
                "status": "passed",
                "source_revision": 238906992,
                "audited_source_revision": 238906992,
                "parsed": {"first_round": 191, "second_round": 48},
                "reconciled": {"first_round": 232, "second_round": 50},
                "retained_ids": {"first_round": 203, "second_round": 38},
                "new_additions": {"first_round": 29, "second_round": 12},
                "source_only_migrations": {
                    "first_round": 90,
                    "second_round": 12,
                },
                "reviewed_reconciliations": {
                    "first_round": 59,
                    "second_round": 14,
                },
                "exact_common": {"first_round": 10, "second_round": 10},
                "skips": {
                    "fail_closed_rows": 8,
                    "ambiguous_identity_rows": 3,
                },
                "unexplained_historical_losses": 0,
                "unresolved_accepted_ambiguities": 0,
                "duplicate_canonical_factual_identities": 0,
                "source_structure_drift": [],
                "august_harris_18_19_runoffs_verified": 3,
            },
        )

    def test_frozen_cli_uses_pre_cutover_corpora(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(ROOT / "rehearse_fr_poll_migration.py"),
                "--frozen",
            ],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(
            report["retained_ids"],
            {"first_round": 203, "second_round": 38},
        )
        self.assertEqual(
            report["reconciled"],
            {"first_round": 232, "second_round": 50},
        )
        self.assertEqual(report["source_structure_drift"], [])

    def test_rehearsal_retains_every_current_id_and_adds_only_audited_rows(self) -> None:
        result = rehearse_pre_cutover(copy.deepcopy(self.parsed))
        current_first = read_pre_cutover_first_round()
        current_second = read_pre_cutover_second_round()
        current_first_ids = {event["event_id"] for event in current_first}
        current_second_ids = {event["event_id"] for event in current_second}
        rehearsed_first_ids = {
            event["event_id"] for event in result.first_round_events
        }
        rehearsed_second_ids = {
            event["event_id"] for event in result.second_round_events
        }
        self.assertTrue(current_first_ids <= rehearsed_first_ids)
        self.assertTrue(current_second_ids <= rehearsed_second_ids)
        first_additions = [
            event
            for event in result.first_round_events
            if event.get("rehearsal_only")
        ]
        second_additions = [
            event
            for event in result.second_round_events
            if event.get("rehearsal_only")
        ]
        self.assertEqual((len(first_additions), len(second_additions)), (29, 12))
        self.assertEqual(
            {event["migration_source_locator"] for event in first_additions},
            {
                record["source_locator"]
                for record in load_migration_registry()["french_additions"][FIRST_ROUND]
            },
        )
        self.assertEqual(
            {event["migration_source_locator"] for event in second_additions},
            {
                record["source_locator"]
                for record in load_migration_registry()["french_additions"][SECOND_ROUND]
            },
        )

    def test_rehearsal_verifies_august_harris_runoffs_exactly(self) -> None:
        result = rehearse_pre_cutover(copy.deepcopy(self.parsed))
        august = {
            event["migration_source_locator"]: {
                candidate["name"]: candidate["score"]
                for candidate in event["candidates"]
            }
            for event in result.second_round_events
            if event.get("migration_source_locator")
            in {"FR-R1r1", "FR-R3r1", "FR-R4r1"}
        }
        self.assertEqual(
            august,
            {
                "FR-R1r1": {"Gabriel Attal": 43, "Marine Le Pen": 57},
                "FR-R3r1": {"Jean-Luc Mélenchon": 32, "Marine Le Pen": 68},
                "FR-R4r1": {"Édouard Philippe": 45, "Marine Le Pen": 55},
            },
        )

    def test_unreviewed_source_structure_drift_fails_closed(self) -> None:
        changed = copy.deepcopy(self.parsed)
        document = lxml_html.fromstring(changed["text"])
        section = next(
            heading
            for heading in document.xpath("//h2")
            if "second tour" in heading.text_content()
        )
        section.text = "Sondages de second tour non audités"
        changed["text"] = lxml_html.tostring(document, encoding="unicode")
        with self.assertRaisesRegex(SourceDriftError, "lacks audited runoff tables"):
            rehearse_migration(changed)

    def test_cutover_keeps_the_scheduled_source_and_integration_boundary_explicit(
        self,
    ) -> None:
        contract = phase4a_cutover_contract()
        self.assertEqual(contract["phase"], "cutover")
        self.assertEqual(contract["production_source"], "french_wikipedia_scheduled")
        self.assertEqual(
            tuple(contract["phase4_production_modification_files"]),
            PHASE4_PRODUCTION_MODIFICATION_FILES,
        )
        self.assertEqual(
            contract["phase4_protected_logic_files"],
            list(PHASE4_PROTECTED_LOGIC_SHA256),
        )
        self.assertEqual(contract["make_event_id_probes"], EVENT_ID_CONTRACT_PROBES)
        self.assertEqual(
            contract["audited_cutover_counts"],
            {
                "retained_first_round_ids": 203,
                "retained_second_round_ids": 38,
                "new_first_round": 29,
                "new_second_round": 12,
                "reconciled_first_round": 232,
                "reconciled_second_round": 50,
            },
        )

        workflow_path = ROOT / ".github/workflows/update-polls.yml"
        real_read_text = Path.read_text

        def read_without_previous_second_round(
            path: Path, *args: object, **kwargs: object
        ) -> str:
            content = real_read_text(path, *args, **kwargs)
            if path == workflow_path:
                return content.replace(
                    "--previous-second-round second_round_polls.json",
                    "",
                )
            return content

        with (
            patch.object(Path, "read_text", new=read_without_previous_second_round),
            self.assertRaisesRegex(
                RehearsalError,
                "current polling workflow contract changed",
            ),
        ):
            phase4a_cutover_contract()

    def test_valid_post_audit_french_body_row_is_normally_ingested(self) -> None:
        parsed = post_audit_french_row_fixture()
        previous_first = read_pre_cutover_first_round()
        previous_second = read_pre_cutover_second_round()
        result = reconcile_french_production_source(
            parsed,
            previous_first,
            previous_second,
        )
        self.assertEqual(
            (len(result.first_round_events), len(result.second_round_events)),
            (233, 50),
        )
        self.assertEqual(
            result.report["audited_additions_introduced"],
            {FIRST_ROUND: 29, SECOND_ROUND: 12},
        )
        self.assertEqual(
            result.report["normal_post_audit_additions"],
            {FIRST_ROUND: 1, SECOND_ROUND: 0},
        )
        added = [
            event
            for event in result.first_round_events
            if event["source_url"]
            == "https://example.test/post-audit-french-poll"
        ]
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["pollster"], "Ipsos")

    def test_post_audit_table_header_mutation_still_fails_closed(self) -> None:
        parsed = post_audit_french_row_fixture()
        document = lxml_html.fromstring(parsed["text"])
        header = document.xpath("//table")[0].xpath(".//th")[0]
        header.text = header.text_content() + " schema mutation"
        parsed["text"] = lxml_html.tostring(document, encoding="unicode")
        with self.assertRaisesRegex(SourceDriftError, "malformed core headers"):
            reconcile_french_production_source(
                parsed,
                read_pre_cutover_first_round(),
                read_pre_cutover_second_round(),
            )

    def test_make_event_id_remains_source_sensitive_while_factual_key_does_not(
        self,
    ) -> None:
        event = {
            "round": FIRST_ROUND,
            "pollster": "Harris Interactive",
            "fieldwork_start": "2026-08-18",
            "fieldwork_end": "2026-08-19",
            "sample_size": 1764,
            "sample_scope": "registered_voters",
            "source_url": "https://example.test/english",
            "candidates": [
                {"name": "Gabriel Attal", "score": 14},
                {"name": "Marine Le Pen", "score": 38},
                {"name": "Jean-Luc Mélenchon", "score": 17},
            ],
        }
        migrated = copy.deepcopy(event)
        migrated["source_url"] = "https://example.test/french"
        self.assertEqual(exact_factual_key(event), exact_factual_key(migrated))
        first_id = make_event_id(
            event["pollster"],
            event["fieldwork_start"],
            event["fieldwork_end"],
            "source transition probe",
            event["source_url"],
        )
        migrated_id = make_event_id(
            migrated["pollster"],
            migrated["fieldwork_start"],
            migrated["fieldwork_end"],
            "source transition probe",
            migrated["source_url"],
        )
        self.assertNotEqual(first_id, migrated_id)

    def test_future_fifty_event_runoff_state_has_no_duplicate_factual_matchups(
        self,
    ) -> None:
        result = rehearse_pre_cutover(copy.deepcopy(self.parsed))
        keys = [
            exact_factual_key(
                event, sample_scope=event.get("sample_scope", "reported")
            )
            for event in result.second_round_events
        ]
        self.assertEqual(len(keys), 50)
        self.assertEqual(len(set(keys)), 50)
        current_ids = {
            event["event_id"]
            for event in read_pre_cutover_second_round()
        }
        self.assertTrue(
            current_ids
            <= {event["event_id"] for event in result.second_round_events}
        )

    def test_production_validators_reject_mutated_rehearsal_events(self) -> None:
        result = rehearse_pre_cutover(copy.deepcopy(self.parsed))
        first = copy.deepcopy(result.first_round_events[-1])
        first["candidates"][0]["score"] = -1
        with self.assertRaises(PollContractError):
            validate_poll_events([first])
        second = copy.deepcopy(result.second_round_events[-1])
        second["candidates"].append(copy.deepcopy(second["candidates"][0]))
        with self.assertRaisesRegex(ValueError, "exactly two candidates"):
            validate_second_round_event(second)


class RegistryAcceptanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.registry = load_migration_registry()
        cls.current_first = read_pre_cutover_first_round()
        cls.current_second = read_pre_cutover_second_round()

    def test_exact_audited_acceptance_table(self) -> None:
        self.assertEqual(
            self.registry["acceptance"],
            {
                "current_first_round_preserved": 203,
                "current_second_round_preserved": 38,
                "french_new_first_round": 29,
                "french_new_second_round": 12,
                "source_only_migrations": 102,
                "reviewed_reconciliation_mappings": 75,
                "unexplained_historical_losses": 0,
                "unresolved_accepted_identity_ambiguities": 0,
                "duplicate_canonical_factual_identities": 0,
                "fail_closed_french_rows": 8,
            },
        )

    def test_registry_mapping_counts_and_round_splits(self) -> None:
        source_only = Counter(
            key_dict(record)["round"]
            for record in self.registry["source_only_identity_migrations"]
        )
        reviewed = Counter(
            key_dict(record)["round"]
            for record in self.registry["reviewed_reconciliations"]
        )
        self.assertEqual(source_only, Counter({FIRST_ROUND: 90, SECOND_ROUND: 12}))
        self.assertEqual(reviewed, Counter({FIRST_ROUND: 61, SECOND_ROUND: 14}))
        self.assertEqual(
            [len(self.registry["french_additions"][round_name]) for round_name in (FIRST_ROUND, SECOND_ROUND)],
            [29, 12],
        )

    def test_all_current_event_ids_are_explicitly_preserved(self) -> None:
        mapped = {
            record["retained_event_id"]
            for section in (
                "source_only_identity_migrations",
                "reviewed_reconciliations",
            )
            for record in self.registry[section]
        }
        persisted = {
            round_name: {
                record["event_id"]
                for record in self.registry["persistence_obligations"][round_name]
            }
            for round_name in (FIRST_ROUND, SECOND_ROUND)
        }
        current = {
            FIRST_ROUND: {record["event_id"] for record in self.current_first},
            SECOND_ROUND: {record["event_id"] for record in self.current_second},
        }
        for round_name, exact_same_source_count in (
            (FIRST_ROUND, 10),
            (SECOND_ROUND, 10),
        ):
            round_mapped = {
                record["retained_event_id"]
                for section in (
                    "source_only_identity_migrations",
                    "reviewed_reconciliations",
                )
                for record in self.registry[section]
                if key_dict(record)["round"] == round_name
                and "incoming_source_revision" not in record
            }
            self.assertTrue(round_mapped <= current[round_name])
            self.assertTrue(persisted[round_name] <= current[round_name])
            common_same_source = current[round_name] - round_mapped - persisted[round_name]
            self.assertEqual(len(common_same_source), exact_same_source_count)
            self.assertEqual(
                round_mapped | persisted[round_name] | common_same_source,
                current[round_name],
            )
        self.assertEqual((len(current[FIRST_ROUND]), len(current[SECOND_ROUND])), (203, 38))

    def test_no_duplicate_canonical_factual_identities(self) -> None:
        keys = [
            json.dumps(record["canonical_factual_key"], sort_keys=True)
            for section in (
                "source_only_identity_migrations",
                "reviewed_reconciliations",
            )
            for record in self.registry[section]
        ] + [
            json.dumps(record["factual_key"], sort_keys=True)
            for round_name in (FIRST_ROUND, SECOND_ROUND)
            for record in self.registry["french_additions"][round_name]
        ]
        self.assertEqual(len(keys), len(set(keys)))

    def test_ambiguous_bardella_le_pen_rows_are_explicit_skips(self) -> None:
        self.assertEqual(
            {record["source_locator"] for record in self.registry["identity_skips"]},
            {"FR-T1R9", "FR-T1R10", "FR-T1R11"},
        )
        self.assertTrue(
            all(
                record["reason_code"] == "ambiguous_candidate_identity"
                for record in self.registry["identity_skips"]
            )
        )


class ReviewedDecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.registry = load_migration_registry()

    def assert_sample_decision(
        self, start: str, pollster: str, old: int, incoming: int, canonical: int
    ) -> None:
        records = reviewed_records(self.registry, start=start, pollster=pollster)
        self.assertGreater(len(records), 0)
        for record in records:
            with self.subTest(locator=record["incoming_source_locator"]):
                self.assertEqual(key_dict(record, "old_factual_key")["sample_size"], old)
                self.assertEqual(key_dict(record, "incoming_factual_key")["sample_size"], incoming)
                self.assertEqual(key_dict(record)["sample_size"], canonical)
                self.assertTrue(record["evidence_urls"])

    def test_focused_reviewed_sample_decisions(self) -> None:
        for decision in (
            ("2026-07-07", "harris-interactive", 1582, 1592, 1592),
            ("2026-05-26", "ifop", 1368, 1501, 1368),
            ("2026-03-25", "odoxa", 1005, 1299, 1299),
            ("2025-09-30", "cluster17", 1534, 1531, 1451),
            ("2025-09-24", "ifop", 1210, 1127, 1127),
            ("2023-10-24", "ifop", 1179, 1084, 1084),
            ("2023-04-12", "opinionway", 1038, 965, 965),
            ("2022-11-04", "cluster17", 2151, 2096, 2096),
            ("2022-10-25", "ifop", 1125, 1126, 1126),
        ):
            with self.subTest(start=decision[0], pollster=decision[1]):
                self.assert_sample_decision(*decision)

    def test_ifop_march_2025_date_correction_is_reviewed(self) -> None:
        records = reviewed_records(self.registry, start="2025-03-26", pollster="ifop")
        self.assertEqual(len(records), 3)
        for record in records:
            self.assertEqual(
                (key_dict(record, "incoming_factual_key")["fieldwork_start"], key_dict(record, "incoming_factual_key")["fieldwork_end"]),
                ("2025-03-21", "2025-03-26"),
            )
            self.assertEqual(
                (key_dict(record)["fieldwork_start"], key_dict(record)["fieldwork_end"]),
                ("2025-03-26", "2025-03-27"),
            )

    def test_all_ten_reviewed_candidate_decisions_are_explicit(self) -> None:
        records = [
            record
            for record in self.registry["reviewed_reconciliations"]
            if "candidates" in record.get("field_decisions", {})
        ]
        self.assertEqual(len(records), 10)
        expected_locators = {
            "FR-T3R23",
            "FR-T4R18",
            "FR-T4R16",
            "FR-T0R9",
            "FR-T2R3",
            "FR-T0R8",
            "FR-T4R17",
            "FR-T4R15",
            "FR-T0R12",
            "FR-T0R17",
        }
        self.assertEqual(
            {record["incoming_source_locator"] for record in records},
            expected_locators,
        )
        for record in records:
            decision = record["field_decisions"]["candidates"]
            self.assertNotEqual(decision["old"], decision["incoming"])
            self.assertIn(decision["canonical"], (decision["old"], decision["incoming"]))
            self.assertEqual(decision["canonical"], key_dict(record)["candidates"])

    def test_post_audit_lisnard_reconciliations_are_exact_and_revision_scoped(self) -> None:
        records = [
            record
            for record in self.registry["reviewed_reconciliations"]
            if record.get("incoming_source_revision") == 239255702
        ]
        self.assertEqual(
            {
                (
                    record["retained_event_id"],
                    record["incoming_source_locator"],
                )
                for record in records
            },
            {
                (
                    "4810851ea958b928b63298fa94fb082afc6cc7d449b2aad41f023953bb1aac36",
                    "FR-T0R12",
                ),
                (
                    "cc9225fa3a6e2b9fa3f2c0b75f728272b99ab0cf667d9f2334cdf78dda342978",
                    "FR-T0R17",
                ),
            },
        )
        self.assertEqual(
            [
                record
                for record in self.registry["reviewed_reconciliations"]
                if record.get("materialize_absent_canonical") is True
            ],
            records,
        )
        for record in records:
            self.assertIs(record["materialize_absent_canonical"], True)
            decision = record["field_decisions"]["candidates"]
            self.assertEqual(decision["old"], decision["canonical"])
            self.assertNotEqual(decision["incoming"], decision["canonical"])
            self.assertIn(
                {"candidate_id": "david-lisnard", "score": "4"}
                if record["incoming_source_locator"] == "FR-T0R12"
                else {"candidate_id": "david-lisnard", "score": "3.5"},
                decision["canonical"],
            )
            self.assertNotIn("david-lisnard", {
                candidate["candidate_id"] for candidate in decision["incoming"]
            })
            self.assertTrue(record["evidence_urls"])

    def test_ifop_hexagone_alias_is_wave_scoped_only(self) -> None:
        self.assertEqual(
            apply_wave_scoped_pollster_alias(
                "Ifop", "2025-04-11", "2025-04-18", 9128, self.registry
            ),
            "ifop-hexagone",
        )
        self.assertEqual(
            apply_wave_scoped_pollster_alias(
                "Ifop", "2025-04-11", "2025-04-18", 9127, self.registry
            ),
            "ifop",
        )
        self.assertEqual(
            apply_wave_scoped_pollster_alias(
                "Ifop", "2026-05-26", "2026-05-28", 1368, self.registry
            ),
            "ifop",
        )


class FactualIdentityTests(unittest.TestCase):
    def sample_event(self) -> dict:
        return {
            "round": SECOND_ROUND,
            "pollster": "Harris Interactive / Toluna",
            "fieldwork_start": "2026-08-18",
            "fieldwork_end": "2026-08-19",
            "sample_size": 1764,
            "sample_scope": "registered_voters",
            "source_url": "https://example.test/english",
            "candidates": [
                {"name": "Marine Le Pen", "score": 57.0},
                {"name": "Attal", "score": 43},
            ],
        }

    def test_exact_key_is_source_independent_and_score_exact(self) -> None:
        event = self.sample_event()
        changed_source = copy.deepcopy(event)
        changed_source["source_url"] = "https://example.test/french"
        changed_order = copy.deepcopy(changed_source)
        changed_order["candidates"].reverse()
        self.assertEqual(exact_factual_key(event), exact_factual_key(changed_source))
        self.assertEqual(exact_factual_key(event), exact_factual_key(changed_order))
        self.assertEqual(
            exact_factual_key(event).candidates,
            (("gabriel-attal", "43"), ("marine-le-pen", "57")),
        )
        changed_score = copy.deepcopy(event)
        changed_score["candidates"][0]["score"] = 56.9
        self.assertNotEqual(exact_factual_key(event), exact_factual_key(changed_score))

    def test_sample_scope_is_mandatory_and_part_of_the_key(self) -> None:
        event = self.sample_event()
        event.pop("sample_scope")
        with self.assertRaisesRegex(ValueError, "sample_scope"):
            exact_factual_key(event)
        registered = exact_factual_key(event, sample_scope="registered_voters")
        reported = exact_factual_key(event, sample_scope="reported")
        self.assertNotEqual(registered, reported)

    def test_review_anchor_is_only_a_weaker_lookup_aid(self) -> None:
        first = self.sample_event()
        second = copy.deepcopy(first)
        second["sample_size"] = 999
        second["candidates"][0]["score"] = 60
        second["candidates"][1]["score"] = 40
        self.assertEqual(review_anchor(first), review_anchor(second))
        self.assertNotEqual(exact_factual_key(first), exact_factual_key(second))

    def test_generic_ambiguous_and_unseen_candidates_remain_rejected(self) -> None:
        labels = (
            "Candidat RN",
            "Bardella / Le Pen",
            "Candidat PS / PP",
            "Candidat EPR",
            "Candidat LR",
            "Autre(s)",
            "Entirely Unseen Candidate",
        )
        for label in labels:
            with self.subTest(label=label), self.assertRaises(ValueError):
                reviewed_candidate_name(label)


class RegistryValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.registry = load_migration_registry()

    def mutated(self) -> dict:
        return copy.deepcopy(self.registry)

    def test_duplicate_legacy_ids_fail_closed(self) -> None:
        payload = self.mutated()
        payload["source_only_identity_migrations"][1]["legacy_event_id"] = payload[
            "source_only_identity_migrations"
        ][0]["legacy_event_id"]
        with self.assertRaisesRegex(ValueError, "duplicate legacy event ID"):
            validate_migration_registry(payload)

    def test_duplicate_canonical_mappings_fail_closed(self) -> None:
        payload = self.mutated()
        records = payload["source_only_identity_migrations"]
        records[1]["old_factual_key"] = copy.deepcopy(records[0]["old_factual_key"])
        records[1]["incoming_factual_key"] = copy.deepcopy(records[0]["incoming_factual_key"])
        records[1]["canonical_factual_key"] = copy.deepcopy(records[0]["canonical_factual_key"])
        with self.assertRaisesRegex(ValueError, "duplicate canonical mapping"):
            validate_migration_registry(payload)

    def test_malformed_factual_key_fails_closed(self) -> None:
        payload = self.mutated()
        payload["source_only_identity_migrations"][0]["canonical_factual_key"][
            "sample_size"
        ] = "1000"
        with self.assertRaisesRegex(ValueError, "sample_size"):
            validate_migration_registry(payload)

    def test_unsupported_treatment_fails_closed(self) -> None:
        payload = self.mutated()
        payload["source_only_identity_migrations"][0]["treatment"] = "guess"
        with self.assertRaisesRegex(ValueError, "treatment is unsupported"):
            validate_migration_registry(payload)

    def test_reviewed_correction_without_evidence_fails_closed(self) -> None:
        payload = self.mutated()
        payload["reviewed_reconciliations"][0]["evidence_urls"] = []
        with self.assertRaisesRegex(ValueError, "evidence_urls"):
            validate_migration_registry(payload)

    def test_contradictory_field_decision_fails_closed(self) -> None:
        payload = self.mutated()
        record = next(
            item
            for item in payload["reviewed_reconciliations"]
            if "sample_size" in item["field_decisions"]
        )
        record["field_decisions"]["sample_size"]["canonical"] = 1
        with self.assertRaisesRegex(ValueError, "contradicts its factual key"):
            validate_migration_registry(payload)

    def test_ambiguous_source_locator_fails_closed(self) -> None:
        payload = self.mutated()
        records = payload["source_only_identity_migrations"]
        records[1]["incoming_source_locator"] = records[0]["incoming_source_locator"]
        records[1]["retained_event_id"] = records[0]["retained_event_id"]
        with self.assertRaisesRegex(ValueError, "ambiguous source locator"):
            validate_migration_registry(payload)

    def test_incoming_mapping_to_multiple_retained_ids_fails_closed(self) -> None:
        payload = self.mutated()
        records = payload["source_only_identity_migrations"]
        records[1]["incoming_source_locator"] = records[0]["incoming_source_locator"]
        self.assertNotEqual(records[1]["retained_event_id"], records[0]["retained_event_id"])
        with self.assertRaisesRegex(ValueError, "multiple retained IDs"):
            validate_migration_registry(payload)

    def test_historical_mapping_cannot_gain_materialization_permission(self) -> None:
        payload = self.mutated()
        record = next(
            item
            for item in payload["reviewed_reconciliations"]
            if "incoming_source_revision" not in item
        )
        record["materialize_absent_canonical"] = True
        with self.assertRaisesRegex(
            ValueError, "materialize_absent_canonical is unauthorized"
        ):
            validate_migration_registry(payload)


class RunoffPersistenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.registry = load_migration_registry()
        cls.current = read_pre_cutover_second_round()
        cls.fr = parse_french_frozen_fixture(
            load_mediawiki_fixture(FRENCH_FIXTURE, 238906992)
        )["second_round"]

    def test_audited_runoff_continuity_accounting(self) -> None:
        self.assertEqual(
            reconcile_runoff_continuity(self.current, self.registry),
            {
                "current_preserved": 38,
                "reviewed_different_representations": 14,
                "source_only_reconciliations": 12,
                "english_only_historical_preserved": 2,
                "french_new": 12,
                "expected_post_migration": 50,
            },
        )

    def test_future_previous_second_round_merge_preserves_ids_without_duplicates(self) -> None:
        current_by_id = {event["event_id"]: event for event in self.current}
        mapping_records = [
            record
            for section in (
                "source_only_identity_migrations",
                "reviewed_reconciliations",
            )
            for record in self.registry[section]
            if key_dict(record)["round"] == SECOND_ROUND
        ]
        mapped_by_locator = {
            record["incoming_source_locator"]: record for record in mapping_records
        }
        additions = {
            record["source_locator"]: record
            for record in self.registry["french_additions"][SECOND_ROUND]
        }
        current_by_reported_key = {
            exact_factual_key(event, sample_scope="reported"): event
            for event in self.current
        }
        fresh: list[dict] = []
        for frozen in self.fr:
            locator = frozen["source_locator"]
            if locator in mapped_by_locator or locator in additions:
                fresh.append(production_runoff(frozen))
                continue
            current = current_by_reported_key[exact_factual_key(frozen)]
            exact = copy.deepcopy(current)
            exact["migration_source_locator"] = locator
            fresh.append(exact)

        self.assertEqual(len(fresh), 48)
        merged, reconciled = merge_previous_second_round_events(
            fresh, self.current, self.registry
        )
        merged_ids = {event["event_id"] for event in merged}
        self.assertEqual(reconciled, 26)
        self.assertEqual(len(merged), 50)
        self.assertEqual(len(merged_ids), 50)
        self.assertTrue(set(current_by_id) <= merged_ids)
        self.assertEqual(
            sum(
                production_runoff(frozen)["event_id"] in merged_ids
                for frozen in self.fr
                if frozen["source_locator"] in additions
            ),
            12,
        )
        historical_ids = {
            record["event_id"]
            for record in self.registry["persistence_obligations"][SECOND_ROUND]
        }
        self.assertEqual(len(historical_ids), 2)
        self.assertTrue(historical_ids <= merged_ids)

    def test_review_anchor_never_reconciles_without_an_explicit_locator(self) -> None:
        old = self.current[0]
        unregistered = copy.deepcopy(old)
        unregistered["hypothesis"] += " explicit-unregistered-copy"
        unregistered["event_id"] = make_event_id(
            unregistered["pollster"],
            unregistered["fieldwork_start"],
            unregistered["fieldwork_end"],
            unregistered["hypothesis"],
            unregistered["source_url"],
            round_name=SECOND_ROUND,
        )
        validate_second_round_event(unregistered)
        merged, reconciled = merge_previous_second_round_events(
            [unregistered], self.current, self.registry
        )
        self.assertEqual(reconciled, 0)
        self.assertEqual(len(merged), 39)


if __name__ == "__main__":
    unittest.main()
