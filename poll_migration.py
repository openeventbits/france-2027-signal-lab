"""Frozen-source migration contract for the FR27 French polling cutover.

This module is intentionally not wired into the production polling fetch.  It
provides the reviewed, source-independent reconciliation key, strict migration
registry validation, frozen MediaWiki fixture parsing, and second-round
continuity helpers needed before the live source is changed.
"""

from __future__ import annotations

import ast
import copy
import io
import json
import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urljoin, urlparse

import pandas as pd
from lxml import html as lxml_html

from fetch_polls import (
    SECOND_ROUND,
    canonical_candidate_name,
    canonical_pollster_name,
    cell_link,
    cell_text,
    candidate_name,
    parse_fieldwork,
    parse_sample_size,
    parse_score,
    parse_wikipedia_first_round_html,
    validate_second_round_event,
)
from poll_contract import FIRST_ROUND, normalize_identity


DEFAULT_MIGRATION_REGISTRY = Path(__file__).with_name(
    "fr27_poll_migration_registry.json"
)
FROZEN_FIXTURE_DIRECTORY = Path(__file__).with_name("test_fixtures") / "fr27_polling"
ENGLISH_FIXTURE = FROZEN_FIXTURE_DIRECTORY / "en_mediawiki_1371070883.json"
FRENCH_FIXTURE = FROZEN_FIXTURE_DIRECTORY / "fr_mediawiki_238906992.json"

AUDITED_FRENCH_RUNOFF_HEADINGS = (
    "hypothese attal le pen",
    "hypothese glucksmann le pen",
    "hypothese melenchon le pen",
    "hypothese philippe le pen",
    "hypothese retailleau le pen",
    "hypothese ruffin le pen",
    "hypothese attal bardella",
    "hypothese glucksmann bardella",
    "hypothese melenchon bardella",
    "hypothese philippe bardella",
    "hypothese retailleau bardella",
)
POST_AUDIT_HOLLANDE_LE_PEN_HEADING = "hypothese hollande le pen"
POST_AUDIT_HOLLANDE_LE_PEN_LOCATOR = "FR-POST-HOLLANDE-LE-PEN"
POST_AUDIT_PHILIPPE_MELENCHON_HEADING = "hypothese philippe melenchon"
POST_AUDIT_PHILIPPE_MELENCHON_LOCATOR = "FR-POST-PHILIPPE-MELENCHON"
POST_AUDIT_LISNARD_LE_PEN_HEADING = "hypothese lisnard le pen"
POST_AUDIT_LISNARD_LE_PEN_LOCATOR = "FR-POST-LISNARD-LE-PEN"
REVIEWED_FRENCH_RUNOFF_HEADING_ALIASES = {
    "hypothese melenchon philippe": POST_AUDIT_PHILIPPE_MELENCHON_HEADING,
}
POST_AUDIT_FRENCH_RUNOFF_FAMILIES = (
    (
        POST_AUDIT_HOLLANDE_LE_PEN_HEADING,
        POST_AUDIT_HOLLANDE_LE_PEN_LOCATOR,
    ),
    (
        POST_AUDIT_PHILIPPE_MELENCHON_HEADING,
        POST_AUDIT_PHILIPPE_MELENCHON_LOCATOR,
    ),
    (POST_AUDIT_LISNARD_LE_PEN_HEADING, POST_AUDIT_LISNARD_LE_PEN_LOCATOR),
)
FRENCH_FIRST_ROUND_SECTION = "sondages concernant le premier tour"
FRENCH_SECOND_ROUND_SECTION = "sondages concernant le second tour"


# Commission notice 10400, published columns on pages 13–16.
_OPINIONWAY_10400_REVISION = 241704906
_OPINIONWAY_10400_URL = (
    "https://www.commission-des-sondages.fr/notices/files/notices/2026/"
    "novembre/10400-pres-iv-vague-5-opinionway-26-novembre.pdf"
)
# The 001B review authenticated the same official PDF at this exact destination.
_OPINIONWAY_10400_REVIEWED_URLS = frozenset({
    _OPINIONWAY_10400_URL,
    "https://www.commission-des-sondages.fr/files/notices/2026/"
    "novembre/10400-pres-iv-vague-5-opinionway-26-novembre.pdf",
})
_OPINIONWAY_10400_POLLSTER_LABELS = frozenset({
    "OpinionWay", "OpinonWay", "OpinionWay pour CNews", "OpinonWay pour CNews",
})
_OPINIONWAY_10400_RUNOFFS = {
    frozenset(scores): scores
    for scores in (
        {"Raphaël Glucksmann": 42, "Marine Le Pen": 58},
        {"Jean-Luc Mélenchon": 31, "Marine Le Pen": 69},
        {"Édouard Philippe": 41, "Marine Le Pen": 59},
        {"David Lisnard": 45, "Marine Le Pen": 55},
    )
}


def canonical_french_runoff_heading(heading: str) -> str:
    """Map one explicitly reviewed presentation-order alias to its family."""

    return REVIEWED_FRENCH_RUNOFF_HEADING_ALIASES.get(heading, heading)

ALLOWED_ROUNDS = {FIRST_ROUND, SECOND_ROUND}
ALLOWED_SAMPLE_SCOPES = {
    "adult_population",
    "matchup_respondents",
    "registered_voters",
    "reported",
    "survey_respondents",
}
ALLOWED_TREATMENTS = {
    "add_new",
    "preserve_historical",
    "retain_id_reviewed_correction",
    "retain_id_source_refresh",
    "skip_fail_closed",
}

GENERIC_CANDIDATE_MARKERS = {
    "autre",
    "autres",
    "candidat",
    "candidat eelv",
    "candidat ens",
    "candidat epr",
    "candidat le",
    "candidat lr",
    "candidat ps dvg",
    "candidat ps pp",
    "candidat rn",
}
AMBIGUOUS_CANDIDATE_LABELS = {
    "bardella le pen",
    "bardella ou le pen",
}

MIGRATION_CANDIDATE_NAMES = (
    "Anne Hidalgo",
    "Bernard Cazeneuve",
    "Bruno Le Maire",
    "Bruno Retailleau",
    "Carole Delga",
    "Cyril Hanouna",
    "David Lisnard",
    "Dominique de Villepin",
    "Emmanuel Macron",
    "Emmanuel Maurel",
    "Fabien Roussel",
    "François Bayrou",
    "François Hollande",
    "François Ruffin",
    "Gabriel Attal",
    "Gérald Darmanin",
    "Jean Castex",
    "Jean Lassalle",
    "Jean-Luc Mélenchon",
    "Jérôme Guedj",
    # Polling identity only: reviewed Commission notice 10260 pp12-13.
    "Karim Bouamrane",
    "Jordan Bardella",
    "Laurent Wauquiez",
    "Marine Le Pen",
    "Marine Tondelier",
    "Michel Barnier",
    "Michel-Édouard Leclerc",
    "Nathalie Arthaud",
    # Hypothetical polling identity only: Elabe 10324 p8 / Ifop 122853 p14.
    "Natacha Polony",
    "Nicolas Dupont-Aignan",
    "Olivier Faure",
    "Philippe Poutou",
    "Philippe de Villiers",
    "Patrick Sébastien",
    "Raphaël Glucksmann",
    "Sandrine Rousseau",
    "Sarah Knafo",
    "Ségolène Royal",
    "Sébastien Lecornu",
    "Teddy Riner",
    "Xavier Bertrand",
    "Yaël Braun-Pivet",
    "Yannick Jadot",
    "Édouard Philippe",
    "Élisabeth Borne",
    "Éric Zemmour",
    "Valérie Pécresse",
)


def _identity_slug(value: str) -> str:
    normalized = normalize_identity(value)
    slug = re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")
    if not slug:
        raise ValueError(f"identity cannot be normalized: {value!r}")
    return slug


_CANDIDATE_ALIASES: dict[str, str] = {}
for _full_name in MIGRATION_CANDIDATE_NAMES:
    _CANDIDATE_ALIASES[normalize_identity(_full_name)] = _full_name
    surname = _full_name.split()[-1]
    surname_key = normalize_identity(surname)
    if surname_key not in _CANDIDATE_ALIASES:
        _CANDIDATE_ALIASES[surname_key] = _full_name

_CANDIDATE_ALIASES.update(
    {
        normalize_identity("Attal"): "Gabriel Attal",
        normalize_identity("Bardella"): "Jordan Bardella",
        normalize_identity("Dupont Aignan"): "Nicolas Dupont-Aignan",
        normalize_identity("de Villepin"): "Dominique de Villepin",
        normalize_identity("de Villiers"): "Philippe de Villiers",
        normalize_identity("Glucksmann"): "Raphaël Glucksmann",
        normalize_identity("Le Pen"): "Marine Le Pen",
        normalize_identity("Leclerc"): "Michel-Édouard Leclerc",
        normalize_identity("Melenchon"): "Jean-Luc Mélenchon",
        normalize_identity("Philippe"): "Édouard Philippe",
        normalize_identity("Hanouna"): "Cyril Hanouna",
        normalize_identity("Riner"): "Teddy Riner",
        normalize_identity("Sébastien"): "Patrick Sébastien",
        normalize_identity("Retailleau"): "Bruno Retailleau",
        normalize_identity("Ruffin"): "François Ruffin",
        normalize_identity("Villepin"): "Dominique de Villepin",
    }
)


def reviewed_candidate_name(value: str) -> str:
    """Resolve only the finite, audited candidate-name set.

    Unlike the general production poll contract, migration reconciliation must
    not accept an unseen label merely because it is syntactically clean.
    """

    # One reviewed non-person ballot option, never an alias to either person.
    from poll_ballot_labels import RN_CONDITIONAL_OPTION

    if value == RN_CONDITIONAL_OPTION:
        return value
    raw = candidate_name(value)
    key = normalize_identity(raw)
    if key in GENERIC_CANDIDATE_MARKERS or key in AMBIGUOUS_CANDIDATE_LABELS:
        raise ValueError(f"candidate is not uniquely identified: {value!r}")
    canonical = _CANDIDATE_ALIASES.get(key)
    if canonical is None:
        canonical = _CANDIDATE_ALIASES.get(
            normalize_identity(canonical_candidate_name(raw))
        )
    if canonical is None:
        raise ValueError(f"unreviewed candidate label: {value!r}")
    return canonical


def candidate_identity(value: str) -> str:
    return _identity_slug(reviewed_candidate_name(value))


def pollster_identity(value: str) -> str:
    cleaned = re.sub(r"\[[^]]*]", "", value).strip()
    normalized = normalize_identity(cleaned)
    reviewed = {
        "cluster 17": "cluster17",
        "cluster17": "cluster17",
        "harris": "harris-interactive",
        "harris interactive": "harris-interactive",
        "harris interactive toluna": "harris-interactive",
        "opinion way": "opinionway",
        "opinionway": "opinionway",
    }.get(normalized)
    return reviewed or _identity_slug(canonical_pollster_name(cleaned))


def _decimal_score(value: object) -> str:
    if isinstance(value, bool):
        raise ValueError(f"score must be numeric: {value!r}")
    try:
        decimal = Decimal(str(value))
    except (InvalidOperation, ValueError) as error:
        raise ValueError(f"score must be an exact decimal: {value!r}") from error
    if not decimal.is_finite() or not Decimal("0") <= decimal <= Decimal("100"):
        raise ValueError(f"score is outside 0..100: {value!r}")
    rendered = format(decimal, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return rendered or "0"


@dataclass(frozen=True, order=True)
class FactualKey:
    round: str
    pollster_identity: str
    fieldwork_start: str
    fieldwork_end: str
    sample_size: int
    sample_scope: str
    candidates: tuple[tuple[str, str], ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "round": self.round,
            "pollster_identity": self.pollster_identity,
            "fieldwork_start": self.fieldwork_start,
            "fieldwork_end": self.fieldwork_end,
            "sample_size": self.sample_size,
            "sample_scope": self.sample_scope,
            "candidates": [
                {"candidate_id": candidate_id, "score": score}
                for candidate_id, score in self.candidates
            ],
        }


@dataclass(frozen=True, order=True)
class ReviewAnchor:
    round: str
    pollster_identity: str
    fieldwork_start: str
    fieldwork_end: str
    candidate_ids: tuple[str, ...]


def _valid_iso_date(value: object, context: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError(f"{context} must use YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(f"{context} must be a valid date") from error
    if parsed.isoformat() != value:
        raise ValueError(f"{context} must use canonical YYYY-MM-DD")
    return value


def exact_factual_key(
    event: dict[str, Any],
    *,
    sample_scope: str | None = None,
    reviewed_pollster: str | None = None,
) -> FactualKey:
    """Return the audited source-independent exact factual key.

    ``source_url`` is intentionally ignored.  Callers must explicitly provide
    sample scope when the event does not carry it; silently guessing the base
    would reintroduce the sample ambiguities found in the audit.
    """

    round_name = event.get("round")
    if round_name not in ALLOWED_ROUNDS:
        raise ValueError(f"unsupported polling round: {round_name!r}")
    start = _valid_iso_date(event.get("fieldwork_start"), "fieldwork_start")
    end = _valid_iso_date(event.get("fieldwork_end"), "fieldwork_end")
    if start > end:
        raise ValueError("fieldwork_start must not exceed fieldwork_end")
    size = event.get("sample_size")
    if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
        raise ValueError("sample_size must be a positive integer")
    scope = sample_scope if sample_scope is not None else event.get("sample_scope")
    if scope not in ALLOWED_SAMPLE_SCOPES:
        raise ValueError(f"unsupported or missing sample_scope: {scope!r}")
    candidates = event.get("candidates")
    if not isinstance(candidates, list):
        raise ValueError("candidates must be a list")
    expected_count = 2 if round_name == SECOND_ROUND else 3
    if len(candidates) < expected_count or (
        round_name == SECOND_ROUND and len(candidates) != 2
    ):
        raise ValueError("factual key has an invalid candidate count")

    normalized_candidates = sorted(
        (
            candidate_identity(str(candidate.get("name", ""))),
            _decimal_score(candidate.get("score")),
        )
        for candidate in candidates
        if isinstance(candidate, dict)
    )
    if len(normalized_candidates) != len(candidates):
        raise ValueError("candidate entries must be objects")
    candidate_ids = [item[0] for item in normalized_candidates]
    if len(candidate_ids) != len(set(candidate_ids)):
        raise ValueError("factual key has duplicate candidate identities")
    reviewed_identity = (
        _identity_slug(reviewed_pollster)
        if reviewed_pollster is not None
        else pollster_identity(str(event.get("pollster", "")))
    )
    return FactualKey(
        round=round_name,
        pollster_identity=reviewed_identity,
        fieldwork_start=start,
        fieldwork_end=end,
        sample_size=size,
        sample_scope=scope,
        candidates=tuple(normalized_candidates),
    )


def review_anchor(
    event: dict[str, Any], *, reviewed_pollster: str | None = None
) -> ReviewAnchor:
    """Return a weak lookup anchor; this value is never an auto-merge key."""

    round_name = event.get("round")
    if round_name not in ALLOWED_ROUNDS:
        raise ValueError(f"unsupported polling round: {round_name!r}")
    start = _valid_iso_date(event.get("fieldwork_start"), "fieldwork_start")
    end = _valid_iso_date(event.get("fieldwork_end"), "fieldwork_end")
    candidates = event.get("candidates")
    if not isinstance(candidates, list) or len(candidates) < 2:
        raise ValueError("review anchor requires candidates")
    candidate_ids = tuple(
        sorted(candidate_identity(str(candidate.get("name", ""))) for candidate in candidates)
    )
    return ReviewAnchor(
        round=round_name,
        pollster_identity=(
            _identity_slug(reviewed_pollster)
            if reviewed_pollster is not None
            else pollster_identity(str(event.get("pollster", "")))
        ),
        fieldwork_start=start,
        fieldwork_end=end,
        candidate_ids=candidate_ids,
    )


def factual_key_from_dict(value: object, context: str) -> FactualKey:
    if not isinstance(value, dict):
        raise ValueError(f"{context} must be an object")
    expected = {
        "round",
        "pollster_identity",
        "fieldwork_start",
        "fieldwork_end",
        "sample_size",
        "sample_scope",
        "candidates",
    }
    if set(value) != expected:
        raise ValueError(
            f"{context} fields must equal {sorted(expected)}; got {sorted(value)}"
        )
    pollster = value["pollster_identity"]
    if not isinstance(pollster, str) or not re.fullmatch(
        r"[a-z0-9]+(?:-[a-z0-9]+)*", pollster
    ):
        raise ValueError(f"{context}.pollster_identity is malformed")
    start = _valid_iso_date(value["fieldwork_start"], f"{context}.fieldwork_start")
    end = _valid_iso_date(value["fieldwork_end"], f"{context}.fieldwork_end")
    if start > end:
        raise ValueError(f"{context} has reversed fieldwork dates")
    size = value["sample_size"]
    if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
        raise ValueError(f"{context}.sample_size must be a positive integer")
    scope = value["sample_scope"]
    if scope not in ALLOWED_SAMPLE_SCOPES:
        raise ValueError(f"{context}.sample_scope is unsupported")
    round_name = value["round"]
    if round_name not in ALLOWED_ROUNDS:
        raise ValueError(f"{context}.round is unsupported")
    raw_candidates = value["candidates"]
    if not isinstance(raw_candidates, list):
        raise ValueError(f"{context}.candidates must be a list")
    candidates: list[tuple[str, str]] = []
    for index, candidate in enumerate(raw_candidates):
        candidate_context = f"{context}.candidates[{index}]"
        if not isinstance(candidate, dict) or set(candidate) != {
            "candidate_id",
            "score",
        }:
            raise ValueError(f"{candidate_context} is malformed")
        candidate_id = candidate["candidate_id"]
        if not isinstance(candidate_id, str) or not re.fullmatch(
            r"[a-z0-9]+(?:-[a-z0-9]+)*", candidate_id
        ):
            raise ValueError(f"{candidate_context}.candidate_id is malformed")
        score = candidate["score"]
        if not isinstance(score, str) or _decimal_score(score) != score:
            raise ValueError(f"{candidate_context}.score is not canonical")
        candidates.append((candidate_id, score))
    if candidates != sorted(candidates):
        raise ValueError(f"{context}.candidates must be deterministically sorted")
    if len({candidate_id for candidate_id, _ in candidates}) != len(candidates):
        raise ValueError(f"{context} has duplicate candidate identities")
    if round_name == SECOND_ROUND and len(candidates) != 2:
        raise ValueError(f"{context} second round must contain exactly two candidates")
    if round_name == FIRST_ROUND and len(candidates) < 3:
        raise ValueError(f"{context} first round must contain at least three candidates")
    return FactualKey(
        round=round_name,
        pollster_identity=pollster,
        fieldwork_start=start,
        fieldwork_end=end,
        sample_size=size,
        sample_scope=scope,
        candidates=tuple(candidates),
    )


def _http_url(value: object, context: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{context} must be an HTTP(S) URL")
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{context} must be an HTTP(S) URL")
    return value


def _validate_source_revision(value: object, context: str) -> None:
    if not isinstance(value, dict) or set(value) != {
        "revision_id",
        "page_url",
        "fixture",
        "fixture_sha256",
    }:
        raise ValueError(f"{context} is malformed")
    if isinstance(value["revision_id"], bool) or not isinstance(value["revision_id"], int):
        raise ValueError(f"{context}.revision_id must be an integer")
    _http_url(value["page_url"], f"{context}.page_url")
    if not isinstance(value["fixture"], str) or not value["fixture"].strip():
        raise ValueError(f"{context}.fixture must be a non-empty path")
    if not isinstance(value["fixture_sha256"], str) or not re.fullmatch(
        r"[0-9a-f]{64}", value["fixture_sha256"]
    ):
        raise ValueError(f"{context}.fixture_sha256 must be lowercase SHA-256")


def _validate_field_decisions(
    decisions: object,
    old_key: FactualKey,
    incoming_key: FactualKey,
    canonical_key: FactualKey,
    context: str,
) -> None:
    if not isinstance(decisions, dict) or not decisions:
        raise ValueError(f"{context} requires non-empty field_decisions")
    allowed = {
        "pollster_identity",
        "fieldwork_start",
        "fieldwork_end",
        "sample_size",
        "sample_scope",
        "candidates",
    }
    for field, decision in decisions.items():
        if field not in allowed:
            raise ValueError(f"{context}.{field} is unsupported")
        if not isinstance(decision, dict) or set(decision) != {
            "old",
            "incoming",
            "canonical",
        }:
            raise ValueError(f"{context}.{field} is malformed")
        old_value = getattr(old_key, field)
        incoming_value = getattr(incoming_key, field)
        canonical_value = getattr(canonical_key, field)
        normalized = {
            "old": old_value,
            "incoming": incoming_value,
            "canonical": canonical_value,
        }
        for side in ("old", "incoming", "canonical"):
            value = decision[side]
            if field == "candidates":
                value = tuple(
                    (item["candidate_id"], item["score"])
                    for item in value
                ) if isinstance(value, list) else value
            if value != normalized[side]:
                raise ValueError(
                    f"{context}.{field}.{side} contradicts its factual key"
                )
        if old_value == incoming_value == canonical_value:
            raise ValueError(f"{context}.{field} does not describe a disagreement")


def validate_migration_registry(payload: object) -> dict[str, Any]:
    """Validate the dedicated migration registry and fail closed on ambiguity."""

    if not isinstance(payload, dict):
        raise ValueError("migration registry must be an object")
    expected_top = {
        "schema_version",
        "source_revisions",
        "acceptance",
        "wave_scoped_pollster_aliases",
        "source_only_identity_migrations",
        "reviewed_reconciliations",
        "persistence_obligations",
        "french_additions",
        "fail_closed",
        "identity_skips",
    }
    if set(payload) != expected_top:
        raise ValueError(
            "migration registry top-level fields are malformed: "
            f"{sorted(set(payload) ^ expected_top)}"
        )
    if payload.get("schema_version") != "1.0":
        raise ValueError("migration registry schema_version must equal 1.0")
    revisions = payload.get("source_revisions")
    if not isinstance(revisions, dict) or set(revisions) != {"english", "french"}:
        raise ValueError("source_revisions must contain English and French")
    for language, revision in revisions.items():
        _validate_source_revision(revision, f"source_revisions.{language}")
    baseline_french_revision = revisions["french"]["revision_id"]

    acceptance = payload.get("acceptance")
    required_acceptance = {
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
    }
    if acceptance != required_acceptance:
        raise ValueError("migration registry acceptance table is not the audited gate")

    aliases = payload.get("wave_scoped_pollster_aliases")
    if not isinstance(aliases, list):
        raise ValueError("wave_scoped_pollster_aliases must be a list")
    alias_scopes: set[tuple[Any, ...]] = set()
    for index, alias in enumerate(aliases):
        context = f"wave_scoped_pollster_aliases[{index}]"
        if not isinstance(alias, dict) or set(alias) != {
            "reported",
            "canonical_identity",
            "fieldwork_start",
            "fieldwork_end",
            "sample_size",
            "evidence_urls",
            "review_reason",
        }:
            raise ValueError(f"{context} is malformed")
        key = (
            normalize_identity(str(alias["reported"])),
            _valid_iso_date(alias["fieldwork_start"], f"{context}.fieldwork_start"),
            _valid_iso_date(alias["fieldwork_end"], f"{context}.fieldwork_end"),
            alias["sample_size"],
        )
        if key in alias_scopes:
            raise ValueError(f"duplicate wave-scoped pollster alias: {key}")
        alias_scopes.add(key)
        if not isinstance(alias["canonical_identity"], str) or not re.fullmatch(
            r"[a-z0-9]+(?:-[a-z0-9]+)*", alias["canonical_identity"]
        ):
            raise ValueError(f"{context}.canonical_identity is malformed")
        if isinstance(alias["sample_size"], bool) or not isinstance(alias["sample_size"], int) or alias["sample_size"] <= 0:
            raise ValueError(f"{context}.sample_size must be positive")
        _validate_evidence(alias, context)

    legacy_ids: set[str] = set()
    retained_by_locator: dict[tuple[int, str], str] = {}
    canonical_to_retained: dict[FactualKey, str] = {}
    mapping_locators: set[tuple[int, str]] = set()
    for section_name, reviewed in (
        ("source_only_identity_migrations", False),
        ("reviewed_reconciliations", True),
    ):
        records = payload.get(section_name)
        if not isinstance(records, list):
            raise ValueError(f"{section_name} must be a list")
        for index, record in enumerate(records):
            context = f"{section_name}[{index}]"
            required = {
                "legacy_event_id",
                "retained_event_id",
                "incoming_source_locator",
                "treatment",
                "old_factual_key",
                "incoming_factual_key",
                "canonical_factual_key",
                "legacy_source_url",
                "incoming_source_url",
                "evidence_urls",
                "review_reason",
            }
            if reviewed:
                required.add("field_decisions")
            if isinstance(record, dict) and "incoming_source_revision" in record:
                required.add("incoming_source_revision")
            if isinstance(record, dict) and "materialize_absent_canonical" in record:
                required.add("materialize_absent_canonical")
            if not isinstance(record, dict) or set(record) != required:
                raise ValueError(f"{context} is malformed")
            legacy_id = record["legacy_event_id"]
            retained_id = record["retained_event_id"]
            for field, value in (
                ("legacy_event_id", legacy_id),
                ("retained_event_id", retained_id),
            ):
                if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                    raise ValueError(f"{context}.{field} must be a SHA-256 identity")
            if legacy_id in legacy_ids:
                raise ValueError(f"duplicate legacy event ID: {legacy_id}")
            legacy_ids.add(legacy_id)
            locator = record["incoming_source_locator"]
            if not isinstance(locator, str) or not re.fullmatch(
                r"FR-(?:T\d+R\d+|R\d+r\d+)", locator
            ):
                raise ValueError(f"{context}.incoming_source_locator is malformed")
            incoming_revision = record.get(
                "incoming_source_revision", baseline_french_revision
            )
            if (
                isinstance(incoming_revision, bool)
                or not isinstance(incoming_revision, int)
                or incoming_revision < baseline_french_revision
            ):
                raise ValueError(
                    f"{context}.incoming_source_revision is malformed"
                )
            locator_scope = (incoming_revision, locator)
            prior_retained = retained_by_locator.get(locator_scope)
            if prior_retained is not None and prior_retained != retained_id:
                raise ValueError(
                    f"incoming mapping {incoming_revision}:{locator} maps to multiple retained IDs"
                )
            if locator_scope in mapping_locators:
                raise ValueError(
                    f"ambiguous source locator: {incoming_revision}:{locator}"
                )
            mapping_locators.add(locator_scope)
            retained_by_locator[locator_scope] = retained_id
            treatment = record["treatment"]
            expected_treatment = (
                "retain_id_reviewed_correction"
                if reviewed
                else "retain_id_source_refresh"
            )
            if treatment not in ALLOWED_TREATMENTS or treatment != expected_treatment:
                raise ValueError(f"{context}.treatment is unsupported")
            old_key = factual_key_from_dict(record["old_factual_key"], f"{context}.old_factual_key")
            incoming_key = factual_key_from_dict(
                record["incoming_factual_key"], f"{context}.incoming_factual_key"
            )
            canonical_key = factual_key_from_dict(
                record["canonical_factual_key"], f"{context}.canonical_factual_key"
            )
            if "materialize_absent_canonical" in record:
                # This opt-in is only for a reviewed post-audit canonical event
                # that never entered tracked production, not historical recovery.
                if (
                    record["materialize_absent_canonical"] is not True
                    or not reviewed
                    or "incoming_source_revision" not in record
                    or incoming_revision <= baseline_french_revision
                    or legacy_id != retained_id
                    or old_key.round != FIRST_ROUND
                    or old_key != canonical_key
                ):
                    raise ValueError(
                        f"{context}.materialize_absent_canonical is unauthorized"
                    )
            if reviewed:
                _validate_field_decisions(
                    record["field_decisions"],
                    old_key,
                    incoming_key,
                    canonical_key,
                    f"{context}.field_decisions",
                )
            elif not (old_key == incoming_key == canonical_key):
                raise ValueError(f"{context} source-only keys must be identical")
            if canonical_key in canonical_to_retained:
                raise ValueError("duplicate canonical mapping")
            canonical_to_retained[canonical_key] = retained_id
            _http_url(record["legacy_source_url"], f"{context}.legacy_source_url")
            _http_url(record["incoming_source_url"], f"{context}.incoming_source_url")
            _validate_evidence(record, context)

    persistence = payload.get("persistence_obligations")
    if not isinstance(persistence, dict) or set(persistence) != {
        "first_round",
        "second_round",
    }:
        raise ValueError("persistence_obligations is malformed")
    persistence_ids: set[str] = set()
    for round_name, expected_count in (("first_round", 44), ("second_round", 2)):
        records = persistence[round_name]
        if not isinstance(records, list) or len(records) != expected_count:
            raise ValueError(f"persistence_obligations.{round_name} has wrong count")
        for index, record in enumerate(records):
            context = f"persistence_obligations.{round_name}[{index}]"
            if not isinstance(record, dict) or set(record) != {
                "event_id",
                "treatment",
                "evidence_urls",
                "review_reason",
            }:
                raise ValueError(f"{context} is malformed")
            event_id = record["event_id"]
            if not isinstance(event_id, str) or not re.fullmatch(r"[0-9a-f]{64}", event_id):
                raise ValueError(f"{context}.event_id is malformed")
            if event_id in persistence_ids:
                raise ValueError(f"duplicate persistence event ID: {event_id}")
            persistence_ids.add(event_id)
            if record["treatment"] != "preserve_historical":
                raise ValueError(f"{context}.treatment is unsupported")
            _validate_evidence(record, context)

    addition_locators: set[str] = set()
    additions = payload.get("french_additions")
    if not isinstance(additions, dict) or set(additions) != {
        "first_round",
        "second_round",
    }:
        raise ValueError("french_additions is malformed")
    for round_name, expected_count in (("first_round", 29), ("second_round", 12)):
        records = additions[round_name]
        if not isinstance(records, list) or len(records) != expected_count:
            raise ValueError(f"french_additions.{round_name} has wrong count")
        for index, record in enumerate(records):
            context = f"french_additions.{round_name}[{index}]"
            if not isinstance(record, dict) or set(record) != {
                "source_locator",
                "treatment",
                "factual_key",
                "source_url",
                "evidence_urls",
                "review_reason",
            }:
                raise ValueError(f"{context} is malformed")
            locator = record["source_locator"]
            if not isinstance(locator, str) or not re.fullmatch(
                r"FR-(?:T\d+R\d+|R\d+r\d+)", locator
            ):
                raise ValueError(f"{context}.source_locator is malformed")
            if (
                locator in addition_locators
                or (baseline_french_revision, locator) in mapping_locators
            ):
                raise ValueError(f"ambiguous source locator: {locator}")
            addition_locators.add(locator)
            if record["treatment"] != "add_new":
                raise ValueError(f"{context}.treatment is unsupported")
            key = factual_key_from_dict(record["factual_key"], f"{context}.factual_key")
            if key.round != round_name:
                raise ValueError(f"{context}.factual_key round contradicts section")
            if key in canonical_to_retained:
                raise ValueError(f"{context}.factual_key duplicates a canonical mapping")
            canonical_to_retained[key] = f"new:{locator}"
            _http_url(record["source_url"], f"{context}.source_url")
            _validate_evidence(record, context)

    fail_closed = payload.get("fail_closed")
    if not isinstance(fail_closed, list) or len(fail_closed) != 8:
        raise ValueError("fail_closed must contain the eight audited rows")
    fail_locators: set[str] = set()
    for index, record in enumerate(fail_closed):
        context = f"fail_closed[{index}]"
        if not isinstance(record, dict) or set(record) != {
            "source_locator",
            "reason_code",
            "treatment",
            "evidence_urls",
            "review_reason",
        }:
            raise ValueError(f"{context} is malformed")
        locator = record["source_locator"]
        if not isinstance(locator, str) or not re.fullmatch(r"FR-T\d+R\d+", locator):
            raise ValueError(f"{context}.source_locator is malformed")
        if (
            locator in fail_locators
            or (baseline_french_revision, locator) in mapping_locators
            or locator in addition_locators
        ):
            raise ValueError(f"ambiguous source locator: {locator}")
        fail_locators.add(locator)
        if record["treatment"] != "skip_fail_closed":
            raise ValueError(f"{context}.treatment is unsupported")
        if record["reason_code"] not in {"censored_score", "unnamed_generic_candidate"}:
            raise ValueError(f"{context}.reason_code is unsupported")
        _validate_evidence(record, context)

    identity_skips = payload.get("identity_skips")
    if not isinstance(identity_skips, list) or len(identity_skips) != 3:
        raise ValueError("identity_skips must contain the three audited ambiguous rows")
    for index, record in enumerate(identity_skips):
        context = f"identity_skips[{index}]"
        if not isinstance(record, dict) or set(record) != {
            "source_locator",
            "reason_code",
            "treatment",
            "evidence_urls",
            "review_reason",
        }:
            raise ValueError(f"{context} is malformed")
        locator = record["source_locator"]
        if not isinstance(locator, str) or not re.fullmatch(r"FR-T\d+R\d+", locator):
            raise ValueError(f"{context}.source_locator is malformed")
        if (
            locator in fail_locators
            or (baseline_french_revision, locator) in mapping_locators
            or locator in addition_locators
        ):
            raise ValueError(f"ambiguous source locator: {locator}")
        fail_locators.add(locator)
        if record["treatment"] != "skip_fail_closed":
            raise ValueError(f"{context}.treatment is unsupported")
        if record["reason_code"] != "ambiguous_candidate_identity":
            raise ValueError(f"{context}.reason_code is unsupported")
        _validate_evidence(record, context)

    if len(payload["source_only_identity_migrations"]) != 102:
        raise ValueError("source-only migration count must equal 102")
    if len(payload["reviewed_reconciliations"]) != 75:
        raise ValueError("reviewed reconciliation count must equal 75")
    return payload


def _validate_evidence(record: dict[str, Any], context: str) -> None:
    reason = record.get("review_reason")
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError(f"{context}.review_reason must be non-empty")
    evidence = record.get("evidence_urls")
    if not isinstance(evidence, list) or not evidence:
        raise ValueError(f"{context}.evidence_urls must be non-empty")
    for index, url in enumerate(evidence):
        _http_url(url, f"{context}.evidence_urls[{index}]")


@lru_cache(maxsize=None)
def load_migration_registry(
    path: Path | str = DEFAULT_MIGRATION_REGISTRY,
) -> dict[str, Any]:
    source = Path(path)
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot load migration registry {source}: {error}") from error
    return validate_migration_registry(payload)


def apply_wave_scoped_pollster_alias(
    pollster: str,
    fieldwork_start: str,
    fieldwork_end: str,
    sample_size: int,
    registry: dict[str, Any],
) -> str:
    matches = [
        alias
        for alias in registry["wave_scoped_pollster_aliases"]
        if normalize_identity(alias["reported"]) == normalize_identity(pollster)
        and alias["fieldwork_start"] == fieldwork_start
        and alias["fieldwork_end"] == fieldwork_end
        and alias["sample_size"] == sample_size
    ]
    if len(matches) > 1:
        raise ValueError("ambiguous wave-scoped pollster alias")
    if not matches:
        return pollster_identity(pollster)
    return matches[0]["canonical_identity"]


def load_mediawiki_fixture(path: Path | str, expected_revision: int) -> dict[str, Any]:
    source = Path(path)
    payload = json.loads(source.read_text(encoding="utf-8"))
    parsed = payload.get("parse") if isinstance(payload, dict) else None
    if not isinstance(parsed, dict):
        raise ValueError(f"frozen fixture {source} lacks parse data")
    if parsed.get("revid") != expected_revision:
        raise ValueError(
            f"frozen fixture {source} has revision {parsed.get('revid')}, "
            f"expected {expected_revision}"
        )
    if not isinstance(parsed.get("text"), str):
        raise ValueError(f"frozen fixture {source} lacks rendered HTML")
    tocdata = parsed.get("tocdata")
    if not isinstance(tocdata, dict) or not isinstance(tocdata.get("sections"), list):
        raise ValueError(f"frozen fixture {source} lacks tocdata sections")
    return parsed


FRENCH_MONTHS = {
    "janvier": 1,
    "fevrier": 2,
    "mars": 3,
    "avril": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "aout": 8,
    "septembre": 9,
    "octobre": 10,
    "novembre": 11,
    "decembre": 12,
}


def parse_french_fieldwork(value: str, *, default_year: int | None) -> tuple[str, str]:
    raw = re.sub(r"\[[^]]*]", "", value)
    raw = raw.replace("–", "-").replace("—", "-").replace("−", "-")
    raw = re.sub(r"\b1er\b", "1", raw, flags=re.IGNORECASE)
    raw = re.sub(r"\s+", " ", raw).strip().casefold()
    normalized = "".join(
        character
        for character in unicodedata.normalize("NFKD", raw)
        if not unicodedata.combining(character)
    )
    normalized = re.sub(r"\s+", " ", normalized).strip()
    year_match = re.search(r"\b(20\d{2})\b", normalized)
    year = int(year_match.group(1)) if year_match else default_year
    if year is None:
        raise ValueError(f"French fieldwork date lacks a year: {value!r}")
    normalized = re.sub(r"\b20\d{2}\b", "", normalized).strip()
    normalized = re.sub(r"^(?:du|le)\s+", "", normalized)
    normalized = normalized.replace(" au ", " - ")
    month_tokens = "|".join(FRENCH_MONTHS)
    across = re.fullmatch(
        rf"(\d{{1,2}})\s+({month_tokens})\s*-\s*(\d{{1,2}})\s+({month_tokens})",
        normalized,
    )
    if across:
        start_day, start_month, end_day, end_month = across.groups()
        start = date(year, FRENCH_MONTHS[start_month], int(start_day))
        end = date(year, FRENCH_MONTHS[end_month], int(end_day))
        if end < start:
            end = end.replace(year=year + 1)
        return start.isoformat(), end.isoformat()
    same_month = re.fullmatch(
        rf"(\d{{1,2}})\s*-\s*(\d{{1,2}})\s+({month_tokens})",
        normalized,
    )
    if same_month:
        start_day, end_day, month = same_month.groups()
        start = date(year, FRENCH_MONTHS[month], int(start_day))
        end = date(year, FRENCH_MONTHS[month], int(end_day))
        return start.isoformat(), end.isoformat()
    single = re.fullmatch(rf"(\d{{1,2}})\s+({month_tokens})", normalized)
    if single:
        day, month = single.groups()
        parsed = date(year, FRENCH_MONTHS[month], int(day))
        return parsed.isoformat(), parsed.isoformat()
    raise ValueError(f"unparsed French fieldwork date: {value!r}")


class _FrenchRunoffSourceYearError(ValueError):
    """A yearless runoff row lacks reviewed source-year evidence."""


def _parse_french_runoff_fieldwork(
    value: str,
    *,
    source_url: str,
    locator: str,
) -> tuple[str, str]:
    """Parse runoff fieldwork, recovering a missing year only from Commission provenance."""

    try:
        return parse_french_fieldwork(
            value,
            default_year=None,
        )
    except ValueError as error:
        if "lacks a year" not in str(error):
            raise

    parsed_url = urlparse(source_url)

    if (
        parsed_url.scheme != "https"
        or parsed_url.netloc
        != "www.commission-des-sondages.fr"
    ):
        raise _FrenchRunoffSourceYearError(
            f"{locator} yearless runoff date lacks "
            "reviewed Commission notice year"
        )

    match = re.match(
        r"^/notices/files/notices/(20\d{2})/",
        parsed_url.path,
    )

    if match is None:
        raise _FrenchRunoffSourceYearError(
            f"{locator} yearless runoff date lacks "
            "reviewed Commission notice year"
        )

    source_year = int(match.group(1))

    return parse_french_fieldwork(
        value,
        default_year=source_year,
    )


def _parse_french_score(value: object) -> float | None:
    """Parse the numeric prefix used by French cells with candidate links."""

    raw = re.sub(r"\[[^]]*]", "", cell_text(value)).strip()
    if normalize_identity(raw) in {"", "nan"} or raw in {"-", "–", "—", "−"}:
        return None
    if re.match(r"^<\s*\d", raw):
        raise ValueError(f"censored score: {raw}")
    match = re.match(r"^(\d+(?:[.,]\d+)?)", raw)
    if not match:
        raise ValueError(f"ambiguous score: {raw}")
    return float(match.group(1).replace(",", "."))


def _decode_pandas_duplicate_linked_header(
    value: object,
) -> tuple[str, str] | None:
    """Recover a linked header leaf mangled by pandas duplicate-column naming."""

    if not isinstance(value, str):
        return None

    match = re.fullmatch(r"(\(.*\))\.([1-9]\d*)", value)
    if not match:
        return None

    try:
        decoded = ast.literal_eval(match.group(1))
    except (SyntaxError, ValueError):
        return None

    if (
        not isinstance(decoded, tuple)
        or len(decoded) != 2
        or not all(isinstance(item, str) for item in decoded)
    ):
        return None

    text, link = decoded
    if not text or not link:
        return None

    return text, link


def _header_value(column: object) -> tuple[str, str | None]:
    # pandas can expose a single linked header as a flat (text, href) pair.
    if (
        isinstance(column, tuple)
        and len(column) == 2
        and isinstance(column[0], str)
        and column[0].strip()
        and isinstance(column[1], str)
        and column[1].startswith(("/", "#", "https://", "http://"))
    ):
        return cell_text(column), cell_link(column)

    levels = column if isinstance(column, tuple) else (column,)
    for level in reversed(levels):
        decoded = _decode_pandas_duplicate_linked_header(level)
        if decoded is not None:
            text, link = decoded
        else:
            text = cell_text(level)
            link = cell_link(level)

        if text and not text.startswith("Unnamed:"):
            return text, link

    return "", None


def _candidate_from_link(link: str | None) -> str | None:
    if not link or "/wiki/" not in link:
        return None
    title = unquote(link.split("/wiki/", 1)[1]).replace("_", " ")
    title = re.sub(r" \(.*\)$", "", title)
    try:
        return reviewed_candidate_name(title)
    except ValueError:
        return None


def _header_candidate(column: object) -> tuple[str | None, bool]:
    text, link = _header_value(column)
    cleaned = candidate_name(text)
    normalized = normalize_identity(cleaned)
    if normalized in {"autre", "autres"}:
        return None, False
    if normalized in GENERIC_CANDIDATE_MARKERS:
        return None, True
    linked = _candidate_from_link(link)
    if linked:
        return linked, False
    try:
        return reviewed_candidate_name(cleaned), False
    except ValueError:
        return None, True


def _row_candidate(value: object, header_name: str | None, generic: bool) -> str:
    raw = cell_text(value)
    row_link = cell_link(value)
    linked = _candidate_from_link(row_link)
    if linked:
        return linked
    if row_link and "/wiki/" in row_link:
        raise ValueError(
            f"unreviewed explicit row candidate link: {row_link!r}"
        )
    if not generic and header_name:
        return header_name
    suffix = re.sub(r"^[<>]?\s*\d+(?:[.,]\d+)?\s*", "", raw).strip()
    if not suffix:
        raise ValueError("unnamed generic candidate")
    return reviewed_candidate_name(suffix)


def _table_default_year(table: object) -> int | None:
    headings = table.xpath("preceding::*[self::h2 or self::h3 or self::h4]")
    for heading in reversed(headings):
        match = re.search(r"\b(20\d{2})\b", heading.text_content())
        if match:
            return int(match.group(1))
        if normalize_identity(heading.text_content()) == "autres":
            return None
    return None


def _preceding_heading(table: object) -> str:
    headings = table.xpath("preceding::*[self::h2 or self::h3 or self::h4 or self::h5 or self::h6]")
    return normalize_identity(headings[-1].text_content()) if headings else ""


def _section_heading(table: object) -> str:
    headings = table.xpath("preceding::h2[1]")
    return normalize_identity(headings[-1].text_content()) if headings else ""


def _reviewed_ineligible_first_round_table(table: object) -> bool:
    """Recognize only the reviewed notice-10292 blank-inclusive companion.

    This alternative measurement stays outside ordinary candidate-only ingestion.
    Unknown or changed tables must still reach the context multiplicity guard.
    """

    if (
        _section_heading(table) != FRENCH_FIRST_ROUND_SECTION
        or _preceding_heading(table) != "autres"
        or "wikitable" not in table.get("class", "").split()
        or table.xpath("ancestor::table | .//table")
    ):
        return False
    expected = {
        "Nathalie Arthaud": 0.5,
        "Jean-Luc Mélenchon": 16,
        "Fabien Roussel": 2,
        "Marine Tondelier": 2.5,
        "Raphaël Glucksmann": 8,
        "Gabriel Attal": 6,
        "Édouard Philippe": 13,
        "Bruno Retailleau": 6,
        "Nicolas Dupont-Aignan": 2,
        "Marine Le Pen": 34,
        "Éric Zemmour": 4,
    }
    # The relocated 10292 PDF is byte-identical to the pinned Commission document
    # (AUDIT-001B). These exact pairs were observed in revisions 241991448,
    # 242065178 and 242115201. The last renders <br> without a text separator.
    pdf_path = "files/notices/2026/octobre/10292-pres-vote-blanc-ifop-6-octobre.pdf"
    commission = "https://www.commission-des-sondages.fr/"
    relocated_url = commission + pdf_path
    source_attributions = {
        (commission + "notices/" + pdf_path, "Ifop"),
        (relocated_url, "Ifop"),
        (relocated_url, "Ifoppour le Parti du vote blanc"),
    }

    def text(cell: object) -> str:
        # Include hidden descendants: they must not conceal changed evidence.
        return re.sub(r"\s+", " ", cell.text_content()).strip()

    def span(cell: object, attribute: str) -> int:
        value = cell.get(attribute, "1")
        if not re.fullmatch(r"[1-9]\d*", value):
            raise ValueError("invalid reviewed companion span")
        return int(value)

    try:
        # XPath unions retain DOM order, unlike concatenating each section's rows.
        # These are physical source rows, never pandas' implied continuation rows.
        rows = table.xpath("./thead/tr | ./tbody/tr | ./tr | ./tfoot/tr")
        if len(rows) != 4 or table.xpath(".//tr") != rows:
            return False
        for container in [table, *table.xpath("./thead | ./tbody | ./tfoot")]:
            if (container.text or "").strip() or any(
                (child.tail or "").strip() for child in container
            ):
                return False
        for child in table:
            if not isinstance(child.tag, str):
                continue
            if child.tag == "caption":
                if text(child) or child.xpath(".//a"):
                    return False
            elif child.tag in {"thead", "tbody", "tfoot"}:
                if any(isinstance(node.tag, str) and node.tag != "tr"
                       for node in child):
                    return False
            elif child.tag != "tr":
                return False

        cells = [row.xpath("./th | ./td") for row in rows]
        widths = [2 if name == "Raphaël Glucksmann" else 1 for name in expected]
        contracts = (
            ("th", [1, 1, 1, *widths, 1], [3, 3, 3, *([1] * 11), 2]),
            ("th", widths, [1] * 11),
            ("td", [*widths, 1], [1] * 12),
            ("td", [1, 1, 1, *widths, 1], [2, 2, 2, *([1] * 12)]),
        )
        for row, row_cells, (tag, colspans, rowspans) in zip(rows, cells, contracts):
            if len(row_cells) != len(colspans):
                return False
            if (row.text or "").strip() or any(
                (cell.tail or "").strip() for cell in row
            ):
                return False
            if any(isinstance(cell.tag, str) and cell.tag not in {"th", "td"}
                   for cell in row):
                return False
            for cell, width, height in zip(row_cells, colspans, rowspans):
                if (cell.tag != tag or span(cell, "colspan") != width
                        or span(cell, "rowspan") != height):
                    return False
        if table.xpath(".//th | .//td") != [cell for row in cells for cell in row]:
            return False

        metadata, names, decorative, polling = cells
        if tuple(normalize_identity(text(cell)) for cell in metadata[:3]) != (
            "sondeur", "dates", "echantillon",
        ) or any(cell.xpath(".//a") for cell in metadata[:3]):
            return False
        if (normalize_identity(text(metadata[-1])) != "vote blanc"
                or metadata[-1].xpath(".//a")):
            return False
        for name, cell in zip(expected, metadata[3:-1]):
            links = cell.xpath(".//a/@href")
            # Revision 242065178 renders a missing portrait as a MediaWiki upload
            # link. Only the exact placeholder in the Mélenchon column is reviewed.
            if (
                name == "Jean-Luc Mélenchon"
                and text(polling[0]) == "Ifop"
                and polling[0].xpath(".//a/@href") == [relocated_url]
                and text(cell) == "Fichier:Jean Luc en mai 2026- 55261894422 (cropped).jpg"
                and links == [
                    "//fr.wikipedia.org/wiki/Aide:Importer_un_fichier?"
                    "wpDestFile=Jean_Luc_en_mai_2026-_55261894422_(cropped).jpg"
                ]
                and len(cell.xpath(
                    "./span[@typeof='mw:Error mw:File']/a[@class='new']"
                    "/span[@class='mw-file-element mw-broken-media']"
                )) == 1
            ):
                continue
            if text(cell) or any(
                not link.startswith(
                    (
                        "/wiki/Fichier:",
                        "https://fr.wikipedia.org/wiki/Fichier:",
                    )
                )
                for link in links
            ):
                return False
        for cell, expected_name in zip(names, expected):
            links = cell.xpath(".//a/@href")
            if (not links or _candidate_from_link(links[0]) != expected_name
                    or reviewed_candidate_name(text(cell)) != expected_name
                    or any(name not in {None, expected_name}
                           for name in map(_candidate_from_link, links))):
                return False
        if any(text(cell) or cell.xpath(".//a") for cell in decorative):
            return False

        source_links = polling[0].xpath(".//a")
        if (len(source_links) != 1 or text(source_links[0]) != "Ifop"
                or (source_links[0].get("href"), text(polling[0])) not in source_attributions
                or any(cell.xpath(".//a") for cell in polling[1:])
                or text(polling[2]) not in {"1 548", "1548"}
                or parse_french_fieldwork(text(polling[1]), default_year=None)
                != ("2026-09-09", "2026-09-11")):
            return False
        for cell, score in zip(polling[3:], [*expected.values(), 6]):
            raw = text(cell)
            if (not re.fullmatch(r"\d+(?:[.,]\d+)?", raw)
                    or parse_score(raw) != score):
                return False
        return True
    except (TypeError, ValueError, IndexError):
        return False


def _french_first_round_table_plan(tables: list[object]) -> list[object]:
    """Select first-round tables by section and validate their local context."""

    selected = [
        table
        for table in tables
        if _section_heading(table) == FRENCH_FIRST_ROUND_SECTION
    ]
    if not selected:
        raise ValueError("French source lacks first-round tables")
    by_context: dict[str, list[object]] = {}
    owned_months = set()
    for table in selected:
        if table.get("role") == "presentation" or {"navbox", "infobox"} & set(table.get("class", "").split()):
            raise ValueError("French first-round presentation table cannot supply poll evidence")
        context = _preceding_heading(table)
        period = re.fullmatch(r"([a-z]+)(?: ([a-z]+))? (20\d{2})", context)
        if not (
            context == "autres"
            or re.fullmatch(r"(?:premier|second) semestre 20\d{2}", context)
            or re.fullmatch(r"annee 20\d{2}", context)
        ):
            # A quarter can be split into smaller, disjoint h5 tables.
            if not period:
                raise ValueError(f"French first-round table has invalid context {context!r}")
            start, end, year = period.groups()
            first = FRENCH_MONTHS.get(start)
            last = FRENCH_MONTHS.get(end or start)
            if (not first or not last or (end and last <= first)
                    or (first - 1) // 3 != (last - 1) // 3):
                raise ValueError(f"French first-round table has invalid context {context!r}")
            months = {(year, month) for month in range(first, last + 1)}
            if months & owned_months:
                raise ValueError("French first-round child periods overlap")
            owned_months.update(months)
            heading = table.xpath("preceding::*[self::h2 or self::h3 or self::h4 or self::h5 or self::h6]")[-1]
            parents = heading.xpath("preceding::*[self::h2 or self::h3 or self::h4]")
            if not parents:
                raise ValueError("French first-round child period lacks heading ancestry")
            parent = parents[-1]
            semester = "premier" if first <= 6 else "second"
            years = parent.xpath("preceding::*[self::h2 or self::h3]")
            if not years:
                raise ValueError("French first-round child period lacks year ancestry")
            year_heading = years[-1]
            if (heading.tag != "h5" or parent.tag != "h4"
                    or normalize_identity(parent.text_content()) != f"{semester} semestre {year}"
                    or year_heading.tag != "h3"
                    or normalize_identity(year_heading.text_content()) != f"annee {year}"):
                raise ValueError("French first-round child period has invalid heading ancestry")
            if any(_preceding_heading(other) == f"{semester} semestre {year}" for other in selected):
                raise ValueError("French first-round mixes parent and child period table ownership")
        by_context.setdefault(context, []).append(table)
    excluded = []
    for context, context_tables in by_context.items():
        if len(context_tables) == 1:
            continue
        reviewed = (
            [table for table in context_tables
             if _reviewed_ineligible_first_round_table(table)]
            if context == "autres" and len(context_tables) == 2 else []
        )
        if len(reviewed) != 1:
            raise ValueError(
                f"French first-round context {context!r} exposes multiple tables"
            )
        excluded.extend(reviewed)
    if any(table.xpath("ancestor::table | .//table") for table in selected):
        raise ValueError("French first-round table is nested")
    # Filter before enumeration: excluded evidence never consumes an FR-T index.
    return [table for table in selected if table not in excluded]


def _validate_french_core_columns(
    frame: object, *, table_label: str, candidate_count: int
) -> None:
    if len(frame.columns) < 3 + candidate_count:
        raise ValueError(
            f"{table_label} lacks {candidate_count} candidate columns"
        )
    observed = tuple(
        normalize_identity(_header_value(column)[0])
        for column in frame.columns[:3]
    )
    if (
        observed[0] != "sondeur"
        or observed[1] not in {"date", "dates"}
        or observed[2] != "echantillon"
    ):
        raise ValueError(
            f"{table_label} has malformed core headers: {observed!r}"
        )


def _column_has_candidate_evidence(frame: object, column_index: int) -> bool:
    for value in frame.iloc[:, column_index]:
        normalized = normalize_identity(cell_text(value))
        if normalized not in {"", "nan"} and normalized not in {"-", "–", "—", "−"}:
            return True
    return False


def _validate_first_round_candidate_headers(
    frame: object, *, table_label: str
) -> None:
    for column_index, column in enumerate(frame.columns[3:], start=3):
        header_name, _generic = _header_candidate(column)
        if header_name:
            continue
        header_text, _header_link = _header_value(column)
        normalized = normalize_identity(candidate_name(header_text))
        if (
            normalized in GENERIC_CANDIDATE_MARKERS
            or not normalized
            or normalized.startswith("unnamed ")
        ):
            continue
        if _column_has_candidate_evidence(frame, column_index):
            raise ValueError(
                f"{table_label} has score-bearing candidate header "
                f"with unknown identity: {header_text!r}"
            )


def _french_runoff_table_plan(tables: list[object]) -> list[tuple[str, object]]:
    """Select reviewed runoff families without tying legacy locators to positions."""

    reviewed_headings = set(AUDITED_FRENCH_RUNOFF_HEADINGS) | {
        heading
        for heading, _locator in POST_AUDIT_FRENCH_RUNOFF_FAMILIES
    }
    by_heading: dict[str, object] = {}
    runoff_tables = [
        table
        for table in tables
        if _section_heading(table) == FRENCH_SECOND_ROUND_SECTION
    ]
    for table in runoff_tables:
        raw_heading = _preceding_heading(table)
        heading = canonical_french_runoff_heading(raw_heading)
        if heading not in reviewed_headings:
            raise ValueError(f"unreviewed French runoff family {raw_heading!r}")
        if heading in by_heading:
            raise ValueError(f"French runoff family {heading!r} exposes multiple tables")
        by_heading[heading] = table

    missing = [
        heading for heading in AUDITED_FRENCH_RUNOFF_HEADINGS if heading not in by_heading
    ]
    if missing:
        raise ValueError(f"French source lacks audited runoff tables: {missing}")

    plan = [
        (f"FR-R{family_index}", by_heading[heading])
        for family_index, heading in enumerate(AUDITED_FRENCH_RUNOFF_HEADINGS, start=1)
    ]
    for heading, locator in reversed(
        POST_AUDIT_FRENCH_RUNOFF_FAMILIES
    ):
        if heading in by_heading:
            plan.insert(
                6,
                (
                    locator,
                    by_heading[heading],
                ),
            )
    return plan


def _frozen_record(
    *,
    locator: str,
    round_name: str,
    pollster: str,
    start: str,
    end: str,
    sample_size: int,
    candidates: list[dict[str, Any]],
    source_url: str,
) -> dict[str, Any]:
    return {
        "source_locator": locator,
        "round": round_name,
        "pollster": canonical_pollster_name(
            re.sub(r"\[[^]]*]", "", pollster).strip()
        ),
        "fieldwork_start": start,
        "fieldwork_end": end,
        "sample_size": sample_size,
        "sample_scope": "reported",
        "candidates": candidates,
        "source_url": source_url,
    }


def _french_table_grids(table: object) -> tuple[list, list]:
    """Expand physical cells using pandas' header/body ordering.

    Header/body sections and leading all-th rows follow read_html's ordering.
    Each grid entry retains the physical cell and its full logical interval;
    equal rendered text alone never establishes a shared source cell.
    """

    table = copy.deepcopy(table)
    if table.xpath(".//table"):
        raise ValueError("nested French polling table")
    for element in table.xpath(".//*[@style]"):
        if "display:none" in element.get("style", "").replace(" ", ""):
            element.drop_tree()
    header_rows = table.xpath("./thead/tr")
    # pandas concatenates tbody rows before root rows, even in malformed HTML.
    body_rows = table.xpath("./tbody/tr") + table.xpath("./tr")
    if not header_rows:
        while body_rows and not body_rows[0].xpath("./td"):
            header_rows.append(body_rows.pop(0))

    def expand(rows: list[object]) -> list[list[tuple[object, int, int]]]:
        grid = []
        carried = {}  # logical column -> (physical cell, start, end, rows left)
        for row in rows:
            logical = {}
            following = {}
            for column, (cell, start, end, remaining) in carried.items():
                logical[column] = (cell, start, end)
                if remaining > 1:
                    following[column] = (cell, start, end, remaining - 1)
            column = 0
            for cell in row.xpath("./th | ./td"):
                while column in logical:
                    column += 1
                width = int(cell.get("colspan") or 1)
                height = int(cell.get("rowspan") or 1)
                if width < 1 or height < 1:
                    raise ValueError("invalid source table span")
                end = column + width
                for position in range(column, end):
                    if position in logical:
                        raise ValueError("overlapping source table spans")
                    logical[position] = (cell, column, end)
                    if height > 1:
                        following[position] = (cell, column, end, height - 1)
                column = end
            # A gap would be compacted by pandas, so it cannot prove positions.
            if sorted(logical) != list(range(len(logical))):
                raise ValueError("non-contiguous source table spans")
            grid.append([logical[position] for position in range(len(logical))])
            carried = following
        # pandas appends rows implied by trailing rowspans within each section.
        while carried:
            grid.append([
                (cell, start, end)
                for _, (cell, start, end, _) in sorted(carried.items())
            ])
            carried = {
                position: (cell, start, end, remaining - 1)
                for position, (cell, start, end, remaining) in carried.items()
                if remaining > 1
            }
        return grid

    headers = expand(header_rows)
    body = expand(body_rows) + expand(table.xpath("./tfoot/tr"))
    return headers, body


def _matching_candidate_colspan_groups(
    table: object,
) -> dict[tuple[int, int], tuple[int, int, int]]:
    headers, body = _french_table_grids(table)
    name_headers = []
    for row in headers:
        for cell, _start, _end in row[3:]:
            links = cell.xpath(".//a/@href")
            header = ((cell.text_content(), links[0] if links else None),)
            if _header_candidate(header)[0]:
                name_headers = row
                break
    groups = {}
    for row_index, row in enumerate(body):
        for column, (cell, start, end) in enumerate(row[3:], start=3):
            if cell.tag != "td" or start < 3 or end - start < 2:
                continue
            if end > len(name_headers):
                continue
            header, header_start, header_end = name_headers[column]
            if (
                header.tag == "th"
                and (header_start, header_end) == (start, end)
                and all(
                    name_headers[position][0] is header
                    for position in range(start, end)
                )
                and all(row[position][0] is cell for position in range(start, end))
            ):
                groups[row_index, column] = (row_index, start, end)
    return groups


def _french_other_candidates(cell: object) -> list[dict[str, Any]]:
    """Read explicitly delimited score/name pairs, consuming the entire cell.

    Each hr-delimited entry must contain exactly one score followed by one
    reviewed name. A candidate link, when present, must agree with that name.
    Whitespace/inline wrappers cannot supply additional facts.
    """
    cell = copy.deepcopy(cell)
    for reference in cell.xpath('.//sup[contains(@class, "reference")]'):
        reference.drop_tree()
    fragments = re.split(r"<hr\b[^>]*>", lxml_html.tostring(cell, encoding="unicode"))
    result = []
    for fragment in fragments:
        entry = lxml_html.fromstring("<div>" + fragment + "</div>")
        raw = " ".join(entry.text_content().split())
        if len(fragments) == 1 and raw in {"", "-", "–", "—", "−", "__"}:
            return []
        if re.match(r"^<\s*\d", raw):
            raise ValueError("censored_score")
        if re.fullmatch(r"\d+(?:[.,]\d+)?\s*%?", raw):
            raise ValueError("unnamed_generic_candidate")
        match = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*%?\s*([^\d%<>]+)", raw)
        if match is None:
            raise ValueError("ambiguous Autres candidate/score pairing")
        links = entry.xpath('.//a/@href')
        label = match[2].strip()
        if links:
            if len(links) != 1:
                raise ValueError("ambiguous Autres candidate links")
            name = _candidate_from_link(links[0])
            if name is None:
                raise ValueError("unnamed_generic_candidate")
            if not normalize_identity(name).endswith(normalize_identity(label)):
                raise ValueError("ambiguous Autres candidate label/link")
        else:
            try:
                name = reviewed_candidate_name(label)
            except ValueError as error:
                raise ValueError("unnamed_generic_candidate") from error
        score = parse_score(match[1])
        if score is None:
            raise ValueError("missing Autres score")
        candidate_id = candidate_identity(name)
        if any(candidate_identity(item["name"]) == candidate_id for item in result):
            raise ValueError("duplicate Autres candidate")
        result.append({"name": name, "score": int(score) if score.is_integer() else score})
    return result


def _apply_reviewed_ifop_10314_arthaud_zero_correction(
    record: dict[str, Any],
) -> dict[str, Any]:
    """Remove only two reviewed spurious Arthaud=0 renderings.

    Notice 10314 contains four first-round configurations.
    Two configurations do not include Nathalie Arthaud, but a later
    French-Wikipedia rendering exposed her as 0 in those rows.

    The two correction fingerprints and two ordinary fingerprints below form
    the closed reviewed source universe. Ordinary rows remain untouched only
    when their complete candidate/score mapping matches.
    Unknown changes in this reviewed source universe fail closed, independently
    of the rendered table/row positions.
    """

    source_url = (
        "https://www.commission-des-sondages.fr/notices/files/"
        "notices/2026/octobre/"
        "10314-pres-climat-politique-post-primaire-"
        "ps-pp-ifop-lci-14-octobre.pdf"
    )

    if record.get("source_url") != source_url:
        return record

    try:
        key = exact_factual_key(
            record,
            sample_scope=record.get(
                "sample_scope",
                "reported",
            ),
        )
    except ValueError:
        return record

    if (
        key.round != FIRST_ROUND
        or key.pollster_identity != "ifop"
        or key.fieldwork_start != "2026-10-12"
        or key.fieldwork_end != "2026-10-14"
        or key.sample_size != 1390
        or key.sample_scope != "reported"
    ):
        return record

    reviewed = (
        {
            "bruno-retailleau": "5",
            "david-lisnard": "6",
            "dominique-de-villepin": "1.5",
            "edouard-philippe": "13",
            "eric-zemmour": "3",
            "fabien-roussel": "2",
            "francois-ruffin": "2",
            "gabriel-attal": "5",
            "jean-luc-melenchon": "16",
            "marine-le-pen": "32",
            "marine-tondelier": "2",
            "nicolas-dupont-aignan": "1",
            "raphael-glucksmann": "11.5",
        },
        {
            "bruno-retailleau": "6.5",
            "edouard-philippe": "14",
            "eric-zemmour": "3",
            "fabien-roussel": "2.5",
            "gabriel-attal": "6",
            "jean-luc-melenchon": "16",
            "marine-le-pen": "34",
            "marine-tondelier": "2",
            "nicolas-dupont-aignan": "2",
            "raphael-glucksmann": "14",
        },
    )

    canonical_keys = [
        tuple(sorted(scenario.items()))
        for scenario in reviewed
    ]

    erroneous_keys = []

    for scenario in reviewed:
        expanded = dict(scenario)
        expanded["nathalie-arthaud"] = "0"

        erroneous_keys.append(
            tuple(sorted(expanded.items()))
        )

    # Source repaired: leave canonical facts untouched.
    if key.candidates in canonical_keys:
        return record

    if key.candidates in erroneous_keys:
        scenario_index = erroneous_keys.index(
            key.candidates
        )

        corrected = copy.deepcopy(record)

        corrected["candidates"] = [
            candidate
            for candidate in corrected["candidates"]
            if candidate_identity(
                candidate["name"]
            ) != "nathalie-arthaud"
        ]

        corrected_key = exact_factual_key(
            corrected,
            sample_scope=corrected.get(
                "sample_scope",
                "reported",
            ),
        )

        if (
            corrected_key.candidates
            != canonical_keys[scenario_index]
        ):
            raise ValueError(
                "reviewed Ifop 10314 correction did not "
                "produce canonical candidate facts"
            )

        return corrected

    # The two other published ballots require exact semantic matches too.
    # A changed correction target can have an ordinary row's candidate names
    # while retaining different scores, so lineup-only acceptance is unsafe.
    ordinary = (
        {
            "bruno-retailleau": "8",
            "eric-zemmour": "3",
            "fabien-roussel": "2.5",
            "gabriel-attal": "13",
            "jean-luc-melenchon": "17",
            "marine-le-pen": "36",
            "marine-tondelier": "2",
            "nathalie-arthaud": "0.5",
            "nicolas-dupont-aignan": "2",
            "raphael-glucksmann": "16",
        },
        {
            "bruno-retailleau": "6.5",
            "edouard-philippe": "18",
            "eric-zemmour": "3",
            "fabien-roussel": "3",
            "jean-luc-melenchon": "16",
            "marine-le-pen": "35",
            "marine-tondelier": "2.5",
            "nathalie-arthaud": "0.5",
            "nicolas-dupont-aignan": "2",
            "raphael-glucksmann": "13.5",
        },
    )
    ordinary_keys = {
        tuple(sorted(scenario.items())) for scenario in ordinary
    }
    if key.candidates in ordinary_keys:
        return record

    raise ValueError(
        "reviewed Ifop 10314 source representation changed"
    )


def _read_french_first_round_table(table: object) -> pd.DataFrame:
    table = copy.deepcopy(table)
    for header in table.xpath(".//th[span[@typeof='mw:File']]"):
        links = header.xpath(".//a[@href]")
        if len(links) < 2:
            continue
        portrait, article = links[:2]
        if (
            portrait.getparent().get("typeof") == "mw:File"
            and portrait.get("class") == "mw-file-description"
            and portrait.get("href").startswith("/wiki/Fichier:")
            and portrait.find("img") is not None
            and not portrait.text_content().strip()
            and header.xpath("./a[@href]") == [article]
            and article.get("href").startswith("/wiki/")
            and _candidate_from_link(article.get("href"))
        ):
            # pandas retains only the first href in a cell. Expose the article
            # link when MediaWiki has placed a decorative portrait before it.
            del portrait.attrib["href"]
    return pd.read_html(
        io.StringIO(lxml_html.tostring(table, encoding="unicode")),
        extract_links="all",
    )[0]


def _review_opinionway_10400_wave(
    revision: int, first_round: list[dict], second_round: list[dict], rejected: list[dict]
) -> None:
    """Validate the authenticated notice by candidate pair and published scores."""
    def matches_metadata(record: dict) -> bool:
        # The notice identifies OpinionWay as the pollster and CNews as its client.
        return (
            record["pollster"] in _OPINIONWAY_10400_POLLSTER_LABELS
            and record["fieldwork_start"] == "2026-11-25"
            and record["fieldwork_end"] == "2026-11-26"
            and record["sample_size"] == 912
        )

    matchups = set()
    for record in second_round:
        if record["source_url"] not in _OPINIONWAY_10400_REVIEWED_URLS:
            continue
        scores = {candidate["name"]: candidate["score"] for candidate in record["candidates"]}
        matchup = frozenset(scores)
        if (
            matchup in matchups or not matches_metadata(record)
            or scores != _OPINIONWAY_10400_RUNOFFS.get(matchup)
        ):
            locator = record["source_locator"]
            raise ValueError(f"{locator}: French runoff contradicts Commission notice 10400")
        matchups.add(matchup)
        record["pollster"] = "OpinionWay"

    if any(record["source_url"] in _OPINIONWAY_10400_REVIEWED_URLS for record in first_round):
        raise ValueError("Commission notice 10400 first-round score is censored")
    if revision >= _OPINIONWAY_10400_REVISION:
        missing = sorted(tuple(sorted(pair)) for pair in _OPINIONWAY_10400_RUNOFFS.keys() - matchups)
        if missing:
            raise ValueError(f"French source lacks reviewed notice 10400 runoffs: {missing}")
        censored = [record for record in rejected if record["source_url"] in _OPINIONWAY_10400_REVIEWED_URLS]
        if (
            len(censored) != 1
            or not matches_metadata(censored[0])
            or censored[0]["reason_code"] != "censored_score"
        ):
            raise ValueError("French source lacks the reviewed censored notice 10400 first round")


def parse_french_frozen_fixture(
    parsed: dict[str, Any], *, allow_reviewed_polony: bool = False,
    allow_reviewed_bouamrane: bool = False,
) -> dict[str, Any]:
    """Parse the two audited French table families from frozen rendered HTML."""

    document = lxml_html.fromstring(parsed["text"])
    tables = document.xpath("//table")
    first_round: list[dict[str, Any]] = []
    second_round: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    for table_index, table in enumerate(_french_first_round_table_plan(tables)):
        frame = _read_french_first_round_table(table)
        table_label = f"French first-round table {table_index} ({_preceding_heading(table)})"
        _validate_french_core_columns(
            frame,
            table_label=table_label,
            candidate_count=3,
        )
        _validate_first_round_candidate_headers(frame, table_label=table_label)
        colspan_groups = _matching_candidate_colspan_groups(table)
        _headers, physical_rows = _french_table_grids(table)
        default_year = _table_default_year(table)
        candidate_columns = [
            (index, *_header_candidate(column))
            for index, column in enumerate(frame.columns[3:], start=3)
        ]
        for row_index, row in frame.iterrows():
            locator = f"FR-T{table_index}R{row_index}"
            pollster = cell_text(row.iloc[0])
            fieldwork = cell_text(row.iloc[1])
            sample_size = parse_sample_size(cell_text(row.iloc[2]))
            source_url = cell_link(row.iloc[0])
            if not pollster or not fieldwork or sample_size is None or not source_url:
                continue
            try:
                start, end = parse_french_fieldwork(fieldwork, default_year=default_year)
            except ValueError:
                continue
            candidates: list[dict[str, Any]] = []
            candidate_links: dict[str, str | None] = {}
            candidate_groups: dict[str, tuple[int, int, int] | None] = {}
            span_values: dict[tuple[int, int, int], tuple[str, int | float]] = {}
            rejection: str | None = None
            for column_index, header_name, generic in candidate_columns:
                if normalize_identity(_header_value(frame.columns[column_index])[0]) in {"autre", "autres"}:
                    if normalize_identity(cell_text(row.iloc[column_index])) in {"", "nan"}:
                        continue
                    try:
                        entries = _french_other_candidates(physical_rows[row_index][column_index][0])
                    except ValueError as error:
                        if str(error) not in {"censored_score", "unnamed_generic_candidate"}:
                            raise ValueError(f"{locator}: {error}") from error
                        rejection = str(error)
                        break
                    if not allow_reviewed_polony and any(
                        entry["name"] == "Natacha Polony" for entry in entries
                    ):
                        rejection = "unnamed_generic_candidate"
                        break
                    # Batch 2 admits two complete official configurations.
                    # Its identity mapping must not alter frozen discovery.
                    if not allow_reviewed_bouamrane and any(
                        entry["name"] == "Karim Bouamrane" for entry in entries
                    ):
                        rejection = "unnamed_generic_candidate"
                        break
                    for entry in entries:
                        identity = candidate_identity(entry["name"])
                        if identity in candidate_links:
                            raise ValueError(f"{locator} has duplicate candidate in Autres")
                        candidates.append(entry)
                        candidate_links[identity] = None
                        candidate_groups[identity] = None
                    continue
                raw_score = cell_text(row.iloc[column_index])
                normalized_score = raw_score.replace(",", ".").strip()
                if normalize_identity(normalized_score) in {"", "nan"} or normalized_score in {"-", "–", "—"}:
                    continue
                if re.match(r"^<\s*\d", normalized_score):
                    rejection = "censored_score"
                    break
                try:
                    score = _parse_french_score(row.iloc[column_index])
                except ValueError:
                    rejection = "censored_score"
                    break
                if score is None:
                    continue
                try:
                    name = _row_candidate(row.iloc[column_index], header_name, generic)
                except ValueError:
                    rejection = "unnamed_generic_candidate"
                    break
                if name == "Natacha Polony" and not allow_reviewed_polony:
                    rejection = "unnamed_generic_candidate"
                    break
                if name == "Karim Bouamrane" and not allow_reviewed_bouamrane:
                    rejection = "unnamed_generic_candidate"
                    break
                candidate_id = candidate_identity(name)
                rendered_score: int | float = (
                    int(score) if score.is_integer() else score
                )
                group = colspan_groups.get((row_index, column_index))
                if group is not None:
                    value = (candidate_id, rendered_score)
                    if group in span_values and span_values[group] != value:
                        raise ValueError(f"{locator} has contradictory duplicate candidates")
                    span_values[group] = value
                existing = next(
                    (
                        item
                        for item in candidates
                        if candidate_identity(item["name"]) == candidate_id
                    ),
                    None,
                )
                row_link = cell_link(row.iloc[column_index])
                if existing is not None:
                    if (
                        existing["score"] == rendered_score
                        and (
                            (row_link and candidate_links[candidate_id] == row_link)
                            or (
                                group is not None
                                and candidate_groups[candidate_id] == group
                            )
                        )
                    ):
                        # Preserve explicit linked-body dedupe; unlinked cells
                        # require matching physical header and body spans.
                        continue
                    raise ValueError(f"{locator} has contradictory duplicate candidates")
                candidates.append({"name": name, "score": rendered_score})
                candidate_links[candidate_id] = row_link
                candidate_groups[candidate_id] = group
            if rejection:
                rejected.append(
                    {
                        "source_locator": locator,
                        "reason_code": rejection,
                        "pollster": canonical_pollster_name(
                            re.sub(r"\[[^]]*]", "", pollster).strip()
                        ),
                        "fieldwork_start": start,
                        "fieldwork_end": end,
                        "sample_size": sample_size,
                        "source_url": urljoin("https://fr.wikipedia.org", source_url),
                    }
                )
                continue
            if len(candidates) < 3:
                continue
            record = _frozen_record(
                locator=locator,
                round_name=FIRST_ROUND,
                pollster=pollster,
                start=start,
                end=end,
                sample_size=sample_size,
                candidates=candidates,
                source_url=urljoin("https://fr.wikipedia.org", source_url),
            )
            first_round.append(
                _apply_reviewed_ifop_10314_arthaud_zero_correction(
                    record
                )
            )

    for family_locator, table in _french_runoff_table_plan(tables):
        if family_locator == POST_AUDIT_LISNARD_LE_PEN_LOCATOR:
            headings = [
                heading for heading in document.xpath("//h3 | //h4 | //h5 | //h6")
                if _section_heading(heading) == FRENCH_SECOND_ROUND_SECTION
                and normalize_identity(heading.text_content()) == POST_AUDIT_LISNARD_LE_PEN_HEADING
            ]
            if len(headings) != 1:
                raise ValueError("French Lisnard–Le Pen runoff family exposes duplicate headings")
        frame = pd.read_html(
            io.StringIO(lxml_html.tostring(table, encoding="unicode")),
            extract_links="all",
        )[0]
        _validate_french_core_columns(
            frame,
            table_label=f"French runoff table {family_locator}",
            candidate_count=2,
        )
        candidate_columns = [
            (index, *_header_candidate(column))
            for index, column in enumerate(frame.columns[3:], start=3)
        ]
        resolved_headers = [name for _, name, generic in candidate_columns if name and not generic]
        if len(candidate_columns) != 2 or len(resolved_headers) != 2:
            raise ValueError(
                f"French runoff table {family_locator} has ambiguous headers"
            )
        if family_locator == POST_AUDIT_LISNARD_LE_PEN_LOCATOR:
            header_labels = [
                reviewed_candidate_name(candidate_name(_header_value(column)[0]))
                for column in frame.columns[3:]
            ]
            if header_labels != resolved_headers or set(resolved_headers) != {
                "David Lisnard", "Marine Le Pen",
            }:
                raise ValueError("French Lisnard–Le Pen runoff table has contradictory candidate identities")
        for row_index, row in frame.iterrows():
            locator = f"{family_locator}r{row_index}"
            pollster = cell_text(row.iloc[0])
            fieldwork = cell_text(row.iloc[1])
            sample_size = parse_sample_size(cell_text(row.iloc[2]))
            source_url = cell_link(row.iloc[0])
            if not pollster or not fieldwork or sample_size is None or not source_url:
                continue
            try:
                start, end = _parse_french_runoff_fieldwork(
                    fieldwork,
                    source_url=source_url,
                    locator=locator,
                )
            except _FrenchRunoffSourceYearError:
                raise
            except ValueError:
                continue
            candidates: list[dict[str, Any]] = []
            for column_index, header_name, generic in candidate_columns:
                if generic or not header_name:
                    raise ValueError(f"{locator} has an unnamed runoff candidate")
                score = _parse_french_score(row.iloc[column_index])
                if score is None:
                    raise ValueError(f"{locator} has a missing runoff score")
                candidates.append({"name": header_name, "score": int(score) if score.is_integer() else score})
            second_round.append(
                _frozen_record(
                    locator=locator,
                    round_name=SECOND_ROUND,
                    pollster=pollster,
                    start=start,
                    end=end,
                    sample_size=sample_size,
                    candidates=candidates,
                    source_url=urljoin("https://fr.wikipedia.org", source_url),
                )
            )

    _review_opinionway_10400_wave(parsed["revid"], first_round, second_round, rejected)
    return {
        "revision_id": parsed["revid"],
        "first_round": first_round,
        "second_round": second_round,
        "rejected": rejected,
    }


def parse_english_frozen_first_round(parsed: dict[str, Any]) -> tuple[list[dict], list[str]]:
    return parse_wikipedia_first_round_html(parsed["text"])


def parse_english_frozen_second_round(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse the frozen English runoff tables without MediaWiki network calls."""

    document = lxml_html.fromstring(parsed["text"])
    events: list[dict[str, Any]] = []
    family_index = 0
    for table in document.xpath("//table"):
        headings = table.xpath("preceding::*[self::h2 or self::h3 or self::h4]")
        heading = headings[-1].text_content().strip() if headings else ""
        if not re.search(r"\s+vs\.?\s+", heading, flags=re.IGNORECASE):
            continue
        family_index += 1
        frame = pd.read_html(
            io.StringIO(lxml_html.tostring(table, encoding="unicode")),
            extract_links="all",
        )[0]
        if len(frame.columns) != 5:
            raise ValueError(f"English runoff table {family_index} has unexpected width")
        candidate_columns = [
            (index, *_header_candidate(column))
            for index, column in enumerate(frame.columns[3:], start=3)
        ]
        if any(generic or not name for _, name, generic in candidate_columns):
            heading_parts = re.split(
                r"\s+vs\.?\s+", heading, maxsplit=1, flags=re.IGNORECASE
            )
            if len(heading_parts) != 2:
                raise ValueError(
                    f"English runoff table {family_index} has ambiguous headers"
                )
            heading_candidates = [
                reviewed_candidate_name(part) for part in heading_parts
            ]
            candidate_columns = [
                (index, heading_candidates[offset], False)
                for offset, (index, _name, _generic) in enumerate(candidate_columns)
            ]
        for row_index, row in frame.iterrows():
            pollster = cell_text(row.iloc[0])
            fieldwork = cell_text(row.iloc[1])
            sample_size = parse_sample_size(cell_text(row.iloc[2]))
            source_url = cell_link(row.iloc[0])
            if normalize_identity(pollster) in {"2022 election", "election"}:
                continue
            if not pollster or not fieldwork or sample_size is None or not source_url:
                continue
            try:
                start, end = parse_fieldwork(fieldwork)
            except ValueError:
                continue
            candidates: list[dict[str, Any]] = []
            for column_index, name, _generic in candidate_columns:
                score = parse_score(cell_text(row.iloc[column_index]))
                if score is None:
                    raise ValueError(
                        f"EN-R{family_index}r{row_index} has a missing runoff score"
                    )
                candidates.append(
                    {
                        "name": name,
                        "score": int(score) if score.is_integer() else score,
                    }
                )
            events.append(
                _frozen_record(
                    locator=f"EN-R{family_index}r{row_index}",
                    round_name=SECOND_ROUND,
                    pollster=pollster,
                    start=start,
                    end=end,
                    sample_size=sample_size,
                    candidates=candidates,
                    source_url=urljoin("https://en.wikipedia.org", source_url),
                )
            )
    return events


def reconcile_runoff_continuity(
    current_events: list[dict[str, Any]],
    registry: dict[str, Any],
) -> dict[str, int]:
    """Return the reviewed future second-round persistence accounting.

    This helper deliberately does not construct replacement production IDs.
    Mapped incoming rows retain the existing validated event, historical rows
    remain present, and only the twelve explicit additions increase the count.
    """

    for event in current_events:
        validate_second_round_event(event)
    current_ids = {event["event_id"] for event in current_events}
    if len(current_ids) != len(current_events):
        raise ValueError("current second-round corpus has duplicate event IDs")
    reviewed = [
        record
        for record in registry["reviewed_reconciliations"]
        if record["old_factual_key"]["round"] == SECOND_ROUND
    ]
    source_only = [
        record
        for record in registry["source_only_identity_migrations"]
        if record["old_factual_key"]["round"] == SECOND_ROUND
    ]
    mapped_ids = {
        record["retained_event_id"] for record in [*reviewed, *source_only]
    }
    if not mapped_ids.issubset(current_ids):
        raise ValueError("runoff registry references a missing retained event ID")
    persistence_ids = {
        record["event_id"]
        for record in registry["persistence_obligations"]["second_round"]
    }
    if not persistence_ids.issubset(current_ids):
        raise ValueError("runoff persistence obligation is absent from current corpus")
    additions = registry["french_additions"]["second_round"]
    return {
        "current_preserved": len(current_ids),
        "reviewed_different_representations": len(reviewed),
        "source_only_reconciliations": len(source_only),
        "english_only_historical_preserved": len(persistence_ids),
        "french_new": len(additions),
        "expected_post_migration": len(current_ids) + len(additions),
    }


def merge_previous_second_round_events(
    fresh_events: list[dict[str, Any]],
    previous_events: list[dict[str, Any]],
    registry: dict[str, Any],
) -> tuple[list[dict[str, Any]], int]:
    """Internal persistence primitive for a future ``--previous-second-round``.

    Mapped legacy records remain authoritative until event identity is changed
    in a later phase.  This function is intentionally not connected to the CLI.
    """

    for event in [*fresh_events, *previous_events]:
        validate_second_round_event(event)
    validate_migration_registry(registry)
    previous_by_id = {event["event_id"]: event for event in previous_events}
    if len(previous_by_id) != len(previous_events):
        raise ValueError("previous second-round corpus has duplicate event IDs")

    locator_to_retained: dict[str, str] = {}
    for record in [
        *registry["source_only_identity_migrations"],
        *registry["reviewed_reconciliations"],
    ]:
        if record["canonical_factual_key"]["round"] != SECOND_ROUND:
            continue
        locator = record["incoming_source_locator"]
        retained_id = record["retained_event_id"]
        if retained_id not in previous_by_id:
            raise ValueError(
                "runoff registry references a retained event absent from "
                "the previous corpus"
            )
        locator_to_retained[locator] = retained_id

    merged_by_id: dict[str, dict[str, Any]] = {}
    reconciled = 0
    seen_locators: set[str] = set()
    for event in fresh_events:
        locator = event.get("migration_source_locator")
        if locator is not None:
            if not isinstance(locator, str) or not locator:
                raise ValueError("migration_source_locator must be non-empty text")
            if locator in seen_locators:
                raise ValueError(
                    f"duplicate fresh migration source locator: {locator}"
                )
            seen_locators.add(locator)
        retained_id = locator_to_retained.get(locator)
        if retained_id is not None:
            # The legacy event remains authoritative in Phase 1 because the
            # production event ID is still source-URL-sensitive.  A locator
            # can reconcile only when the reviewed registry names one retained
            # ID; the weaker review anchor is intentionally not consulted.
            reconciled += 1
            continue
        event_id = event["event_id"]
        if event_id in merged_by_id:
            raise ValueError(f"fresh second-round corpus duplicates {event_id}")
        merged_by_id[event_id] = copy.deepcopy(event)

    for event_id, event in previous_by_id.items():
        merged_by_id.setdefault(event_id, copy.deepcopy(event))
    events = sorted(
        merged_by_id.values(),
        key=lambda event: (
            -int(event["fieldwork_end"].replace("-", "")),
            -int(event["fieldwork_start"].replace("-", "")),
            normalize_identity(event["pollster"]),
            event["matchup_key"],
            event["event_id"],
        ),
    )
    for event in events:
        validate_second_round_event(event)
    return events, reconciled
