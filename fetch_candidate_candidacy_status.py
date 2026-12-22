"""Build the candidacy-status registry from a pinned French Wikipedia revision."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import re
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode, urlsplit
from urllib.request import Request, urlopen

from candidate_candidacy_status import (
    CandidateCandidacyStatusError,
    CuratedCandidacySource,
    parse_candidacy_instant as _canonical_utc_instant,
    load_curated_candidacy_sources as _load_curated_candidacy_sources,
    apply_lifecycle_events as _apply_lifecycle_events,
    active_candidate_ids,
    display_tier_for_status,
    load_candidate_candidacy_status,
    latest_lifecycle_events,
    project_active_monitoring_field,
    project_display_tiers,
    semantic_sha256,
    validate_candidate_candidacy_status,
)
from candidate_conflict_register import (
    conflict_state, conflict_summary, empty_conflict_register, load_conflict_register,
    record_observation, serialize_conflict_register, validate_conflict_register,
)
from candidate_identity import (
    CandidateIdentityError,
    candidate_id,
    candidate_identity_map,
    canonical_candidate_name,
    normalized_candidate_key,
)

API_ENDPOINT = "https://fr.wikipedia.org/w/api.php"
PAGE_TITLE = "Candidatures à l'élection présidentielle française de 2027"
SOCIALIST_PRIMARY_PAGE_TITLE = "Primaire présidentielle socialiste française de 2026"
SOURCE_PUBLISHER = "French Wikipedia"
PAGE_URL = (
    "https://fr.wikipedia.org/wiki/"
    + quote(PAGE_TITLE.replace(" ", "_"), safe="()_-")
)
USER_AGENT = "FR27CandidateUniverse/2.0 (public MediaWiki collector)"
SCHEMA_VERSION = "2.0"
DEFAULT_PREVIOUS_PATH = Path("candidate_candidacy_status.json")
DEFAULT_SOURCES_PATH = Path("candidate_candidacy_sources.json")
DEFAULT_CONFLICTS_PATH = Path("candidate_candidacy_conflicts.json")


class CandidateCandidacyFetchError(ValueError):
    """Raised when a MediaWiki snapshot cannot safely produce a registry."""


@dataclass(frozen=True)
class SectionRule:
    status: str
    display_tier: str
    status_note: str
    structured_kind: str


SECTION_RULES: dict[str, SectionRule] = {
    "Candidats déclarés": SectionRule(
        "declared",
        "main",
        "Listed in the French Wikipedia 2027 election page as a declared candidate.",
        "table",
    ),
    "Candidats déclarés dans le cadre d'une primaire": SectionRule(
        "primary_contender",
        "main",
        "Listed in the French Wikipedia 2027 election page as a primary contender.",
        "table",
    ),
    "Candidats pressentis": SectionRule(
        "active_potential",
        "secondary",
        "Listed in the French Wikipedia 2027 election page as a prospective candidate.",
        "table",
    ),
    "Candidatures retirées": SectionRule(
        "withdrawn",
        "hidden",
        "Listed in the French Wikipedia 2027 election page as a withdrawn candidate.",
        "list",
    ),
    "Candidats pressentis ayant décliné": SectionRule(
        "ruled_out",
        "hidden",
        "Listed in the French Wikipedia 2027 election page as having declined candidacy.",
        "list",
    ),
}

SOCIALIST_PRIMARY_SECTION_RULES: dict[str, SectionRule] = {
    "Candidats officiels": SectionRule(
        "primary_contender",
        "main",
        "Listed in the French Wikipedia 2026 Socialist primary page as an official primary candidate.",
        "table",
    ),
    "Candidatures n'ayant pas abouti": SectionRule(
        "ruled_out",
        "hidden",
        "Listed in the French Wikipedia 2026 Socialist primary page as a candidacy that did not proceed.",
        "list",
    ),
}

_ACTIVE_STATUSES = frozenset(
    {"declared", "primary_contender", "active_potential"}
)
_HEADING_TAGS = frozenset({"h2", "h3", "h4", "h5", "h6"})
_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
_SKIP_TEXT_CLASSES = frozenset(
    {"reference", "cite-bracket", "datasortkey", "mw-editsection"}
)
_AGE_SUFFIX = re.compile(r"\s*\(\s*\d{1,3}\s+ans?\s*\)\s*\Z", re.IGNORECASE)
_REVISION_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")

FetchJson = Callable[[Mapping[str, str]], Any]


@dataclass(frozen=True)
class RevisionSnapshot:
    revision_id: int
    revision_timestamp: str
    page_title: str = PAGE_TITLE

    @property
    def revision_date(self) -> str:
        return self.revision_timestamp[:10]

    @property
    def permanent_url(self) -> str:
        return (
            "https://fr.wikipedia.org/w/index.php?"
            + urlencode({"title": self.page_title, "oldid": self.revision_id})
        )


@dataclass(frozen=True)
class ExtractedCandidate:
    candidate_name: str
    section_title: str
    requested_article_title: str | None
    wikipedia_article: dict[str, Any] | None = None
    source_page_title: str = PAGE_TITLE

    @property
    def has_personal_article(self) -> bool:
        return self.requested_article_title is not None


def section_rule_for_candidate(
    candidate: ExtractedCandidate,
) -> SectionRule:
    """Return source-specific semantics for one extracted candidate."""

    if candidate.source_page_title == PAGE_TITLE:
        rules = SECTION_RULES
    elif candidate.source_page_title == SOCIALIST_PRIMARY_PAGE_TITLE:
        rules = SOCIALIST_PRIMARY_SECTION_RULES
    else:
        _fail(
            "unsupported candidate source page: "
            f"{candidate.source_page_title!r}"
        )

    rule = rules.get(candidate.section_title)
    if rule is None:
        _fail(
            "candidate section is not configured for source page: "
            f"{candidate.section_title!r} on "
            f"{candidate.source_page_title!r}"
        )
    return rule


def effective_rule_for_candidate(
    candidate: ExtractedCandidate,
    previous: Mapping[str, Any] | None,
) -> SectionRule:
    """Apply source precedence while restricting supplemental identity creation."""

    if candidate.source_page_title == SOCIALIST_PRIMARY_PAGE_TITLE:
        if previous is None:
            _fail(
                "supplemental source cannot create a new candidate identity: "
                f"{candidate.candidate_name!r}"
            )
        return section_rule_for_candidate(candidate)

    return section_rule_for_candidate(candidate)


def _utc_instant(value: str) -> datetime:
    try:
        return _canonical_utc_instant(value)
    except CandidateCandidacyStatusError as error:
        raise CandidateCandidacyFetchError(str(error)) from error


def load_curated_candidacy_sources(
    path: str | Path = DEFAULT_SOURCES_PATH,
) -> tuple[CuratedCandidacySource, ...]:
    """Compatibility entry point for the canonical candidacy evidence loader."""
    try:
        return _load_curated_candidacy_sources(path)
    except CandidateCandidacyStatusError as error:
        raise CandidateCandidacyFetchError(str(error)) from error


def apply_lifecycle_events(
    records: list[dict[str, Any]], sources: tuple[CuratedCandidacySource, ...], *, as_of: str,
) -> None:
    """Use the canonical lifecycle projection when reconciling fetched records."""
    try:
        _apply_lifecycle_events(records, sources, as_of=as_of)
    except CandidateCandidacyStatusError as error:
        raise CandidateCandidacyFetchError(str(error)) from error


@dataclass(frozen=True)
class FetchResult:
    revision: RevisionSnapshot
    candidates: tuple[ExtractedCandidate, ...]
    payload: dict[str, Any]
    raw_candidate_count: int
    preserved_candidate_ids: tuple[str, ...]
    new_candidate_ids: tuple[str, ...]
    name_changes: tuple[tuple[str, str, str], ...]
    semantic_changed: bool
    reviewed_identity_repairs: tuple[dict[str, Any], ...] = ()
    conflicts: dict[str, Any] = field(default_factory=empty_conflict_register)
    reviewed_evidence_changed: bool = False


@dataclass
class _HtmlNode:
    tag: str
    attrs: dict[str, str]
    children: list[_HtmlNode | str] = field(default_factory=list)


class _TreeParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _HtmlNode("document", {})
        self._stack = [self.root]

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        node = _HtmlNode(
            tag.casefold(),
            {key.casefold(): value or "" for key, value in attrs},
        )
        self._stack[-1].children.append(node)
        if node.tag not in _VOID_TAGS:
            self._stack.append(node)

    def handle_startendtag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        node = _HtmlNode(
            tag.casefold(),
            {key.casefold(): value or "" for key, value in attrs},
        )
        self._stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        wanted = tag.casefold()
        for index in range(len(self._stack) - 1, 0, -1):
            if self._stack[index].tag == wanted:
                del self._stack[index:]
                return

    def handle_data(self, data: str) -> None:
        self._stack[-1].children.append(data)


@dataclass
class _SectionState:
    semantic_stack: list[tuple[int, str]] = field(default_factory=list)
    found_sections: set[str] = field(default_factory=set)
    candidates: list[ExtractedCandidate] = field(default_factory=list)

    @property
    def owner(self) -> str | None:
        if not self.semantic_stack:
            return None
        return self.semantic_stack[-1][1]


def _fail(message: str) -> None:
    raise CandidateCandidacyFetchError(message)


def _classes(node: _HtmlNode) -> set[str]:
    return set(node.attrs.get("class", "").split())


def _skip_text_node(node: _HtmlNode) -> bool:
    style = re.sub(r"\s+", "", node.attrs.get("style", "")).casefold()
    return (
        node.tag in {"script", "style", "sup"}
        or "display:none" in style
        or bool(_classes(node) & _SKIP_TEXT_CLASSES)
    )


def _text_content(node: _HtmlNode) -> str:
    parts: list[str] = []

    def visit(value: _HtmlNode | str) -> None:
        if isinstance(value, str):
            parts.append(value)
            return
        if _skip_text_node(value):
            return
        for child in value.children:
            visit(child)

    visit(node)
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def _text_before_break(node: _HtmlNode) -> str:
    parts: list[str] = []
    stopped = False
    saw_visible_text = False
    leading_break_seen = False

    def visit(value: _HtmlNode | str) -> None:
        nonlocal stopped, saw_visible_text, leading_break_seen
        if stopped:
            return
        if isinstance(value, str):
            parts.append(value)
            if value.strip():
                saw_visible_text = True
            return
        if value.tag == "br":
            if saw_visible_text or leading_break_seen:
                stopped = True
            else:
                leading_break_seen = True
            return
        if _skip_text_node(value):
            return
        for child in value.children:
            visit(child)

    visit(node)
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def _descendants(node: _HtmlNode, tag: str) -> list[_HtmlNode]:
    found: list[_HtmlNode] = []

    def visit(current: _HtmlNode) -> None:
        for child in current.children:
            if not isinstance(child, _HtmlNode):
                continue
            if child.tag == tag:
                found.append(child)
            visit(child)

    visit(node)
    return found


def _direct_elements(node: _HtmlNode, tags: set[str]) -> list[_HtmlNode]:
    return [
        child
        for child in node.children
        if isinstance(child, _HtmlNode) and child.tag in tags
    ]


def _table_identity_presentation(cell: _HtmlNode) -> _HtmlNode:
    """Keep the leading inline identity, excluding subordinate metadata.

    Only call this after establishing ownership of the candidate column.
    One leading break remains supported; a second makes the identity empty,
    just as in the original br-based presentation contract.
    """
    block_tags = {
        "p", "div", "ul", "ol", "dl", "table", "figure", "blockquote",
        "hr", "h1", "h2", "h3", "h4", "h5", "h6",
    }
    stopped = False
    saw_text = False
    leading_break = False

    def trim(value: _HtmlNode | str) -> _HtmlNode | str | None:
        nonlocal stopped, saw_text, leading_break
        if stopped:
            return None
        if isinstance(value, str):
            saw_text = saw_text or bool(value.strip())
            return value
        if _skip_text_node(value):
            return None
        if value.tag in block_tags:
            stopped = True
            return None
        if value.tag == "br":
            stopped = saw_text or leading_break
            leading_break = True
            return value
        children = []
        for child in value.children:
            kept = trim(child)
            if kept is not None:
                children.append(kept)
        return _HtmlNode(value.tag, value.attrs, children)

    children = []
    for child in cell.children:
        kept = trim(child)
        if kept is not None:
            children.append(kept)
    return _HtmlNode(cell.tag, cell.attrs, children)


def _candidate_name_from_table_cell(cell: _HtmlNode) -> str:
    presentation = _table_identity_presentation(cell)
    raw_name = _AGE_SUFFIX.sub("", _text_before_break(presentation)).strip(" ,;:-")
    identity_links = [
        link for link in _descendants(presentation, "a") if _text_content(link)
    ]
    if len(identity_links) > 1 or (
        identity_links
        and _AGE_SUFFIX.sub("", _text_content(identity_links[0])).strip(" ,;:-")
        != raw_name
    ):
        _fail(f"candidate table contains an ambiguous identity presentation: {raw_name!r}")
    try:
        return canonical_candidate_name(raw_name)
    except CandidateIdentityError as error:
        raise CandidateCandidacyFetchError(
            f"candidate table contains a malformed name: {raw_name!r}"
        ) from error


def _candidate_name_from_list_item(item: _HtmlNode) -> str:
    leading = _text_content(item)
    raw_name = re.split(r"\s*(?:,|\()", leading, maxsplit=1)[0].strip()
    try:
        return canonical_candidate_name(raw_name)
    except CandidateIdentityError as error:
        raise CandidateCandidacyFetchError(
            f"candidate list contains a malformed name: {raw_name!r}"
        ) from error


def _personal_article_title(
    node: _HtmlNode,
    candidate_name: str,
) -> str | None:
    """Return the requested personal article title, never an identity ID."""

    wanted = normalized_candidate_key(candidate_name)
    for link in _descendants(node, "a"):
        href = link.attrs.get("href", "")
        parsed_href = urlsplit(href)
        if "new" in _classes(link) or not parsed_href.path.startswith("/wiki/"):
            continue
        raw_title = unquote(parsed_href.path.removeprefix("/wiki/"))
        requested_title = raw_title.replace("_", " ").strip()
        if not requested_title or ":" in requested_title:
            continue
        link_text = _text_content(link)
        if not link_text:
            continue
        try:
            if normalized_candidate_key(link_text) == wanted:
                return canonical_candidate_name(requested_title)
        except CandidateIdentityError:
            continue
    return None


def _table_rows(table: _HtmlNode) -> list[_HtmlNode]:
    rows: list[_HtmlNode] = []

    def visit(node: _HtmlNode) -> None:
        for child in node.children:
            if not isinstance(child, _HtmlNode):
                continue
            if child.tag == "table":
                continue
            if child.tag == "tr":
                rows.append(child)
            else:
                visit(child)

    visit(table)
    return rows


@dataclass(frozen=True)
class _TableCellPlacement:
    cell: _HtmlNode
    row_index: int
    column_index: int
    rowspan: int
    colspan: int


def _table_grid(table: _HtmlNode) -> list[dict[int, _TableCellPlacement]]:
    """Map physical cells to logical columns, retaining their originating row.

    Candidate tables must form a rectangular grid. A cell cannot cross an
    inherited rowspan, overrun the header width, or extend beyond the table.
    Spans outside this bounded source format fail closed instead of guessing.
    """
    rows = _table_rows(table)
    grid: list[dict[int, _TableCellPlacement]] = []
    active: dict[int, _TableCellPlacement] = {}
    width: int | None = None
    for row_index, row in enumerate(rows):
        occupied = {
            column: placement for column, placement in active.items()
            if placement.row_index + placement.rowspan > row_index
        }
        column = 0
        for cell in _direct_elements(row, {"th", "td"}):
            spans = {}
            for attribute in ("rowspan", "colspan"):
                value = cell.attrs.get(attribute, "1")
                if re.fullmatch(r"[1-9][0-9]*", value) is None or len(value) > 5:
                    _fail(f"candidate table row {row_index} has invalid {attribute}: {value!r}")
                spans[attribute] = int(value)
            rowspan, colspan = spans["rowspan"], spans["colspan"]
            if row_index + rowspan > len(rows) or colspan > 64:
                _fail(f"candidate table row {row_index} has a span outside the supported grid")
            while column in occupied:
                column += 1
            columns = range(column, column + colspan)
            if any(index in occupied for index in columns):
                _fail(f"candidate table row {row_index} has overlapping spans")
            if column + colspan > (width if width is not None else 64):
                _fail(f"candidate table row {row_index} exceeds its logical column width")
            placement = _TableCellPlacement(cell, row_index, column, rowspan, colspan)
            for index in columns:
                occupied[index] = placement
            column += colspan
        if occupied:
            if width is None:
                width = max(occupied) + 1
            if set(occupied) != set(range(width)):
                _fail(f"candidate table row {row_index} has incomplete logical occupancy")
        grid.append(occupied)
        active = occupied
    return grid


def _extract_candidate_table(
    table: _HtmlNode,
    section_title: str,
    source_page_title: str,
) -> list[ExtractedCandidate]:
    rows = _table_rows(table)
    # Ignore noncandidate tables before imposing the candidate-grid contract.
    if not any(
        re.match(r"^Candidat(?:e|s)?\b", _text_content(cell), re.IGNORECASE)
        for row in rows for cell in _direct_elements(row, {"th", "td"})
    ):
        return []
    grid = _table_grid(table)
    candidate_column: int | None = None
    header_index: int | None = None
    for index, logical_row in enumerate(grid):
        headers = []
        for column, placement in logical_row.items():
            if placement.row_index != index or placement.column_index != column:
                continue
            header = _text_content(placement.cell)
            if re.match(r"^Candidat(?:e|s)?\b", header, re.IGNORECASE):
                headers.append(column)
        if len(headers) > 1:
            _fail(f"candidate table in {section_title!r} has ambiguous candidate headers")
        if headers:
            candidate_column = headers[0]
            header_index = index
            break
    if candidate_column is None or header_index is None:
        return []

    extracted: list[ExtractedCandidate] = []
    for row_index in range(header_index + 1, len(grid)):
        logical_row = grid[row_index]
        if not logical_row:
            continue
        placement = logical_row.get(candidate_column)
        if placement is None:
            _fail(
                f"candidate table row in {section_title!r} is missing "
                "its candidate cell"
            )
        if placement.row_index != row_index:
            continue  # This row continues the identity owned by an earlier row.
        cell = placement.cell
        if re.match(
            r"^Candidat(?:e|s)?\b",
            _text_content(cell),
            re.IGNORECASE,
        ):
            continue
        if placement.column_index != candidate_column or placement.colspan != 1:
            _fail(f"candidate table row {row_index} has ambiguous identity-column ownership")
        candidate_name = _candidate_name_from_table_cell(cell)
        extracted.append(
            ExtractedCandidate(
                candidate_name,
                section_title,
                _personal_article_title(_table_identity_presentation(cell), candidate_name),
                source_page_title=source_page_title,
            )
        )
    return extracted


def _extract_candidate_list(
    candidate_list: _HtmlNode,
    section_title: str,
    source_page_title: str,
) -> list[ExtractedCandidate]:
    extracted: list[ExtractedCandidate] = []
    for item in _direct_elements(candidate_list, {"li"}):
        candidate_name = _candidate_name_from_list_item(item)
        extracted.append(
            ExtractedCandidate(
                candidate_name,
                section_title,
                _personal_article_title(item, candidate_name),
                source_page_title=source_page_title,
            )
        )
    return extracted


def _record_heading(
    node: _HtmlNode,
    state: _SectionState,
    section_rules: Mapping[str, SectionRule],
) -> None:
    level = int(node.tag[1])
    title = _text_content(node)
    while state.semantic_stack and state.semantic_stack[-1][0] >= level:
        state.semantic_stack.pop()
    if title not in section_rules:
        return
    if title in state.found_sections:
        _fail(f"required semantic section appears more than once: {title!r}")
    state.found_sections.add(title)
    state.semantic_stack.append((level, title))


def _scan_document(
    node: _HtmlNode,
    state: _SectionState,
    section_rules: Mapping[str, SectionRule],
    source_page_title: str,
) -> None:
    for child in node.children:
        if not isinstance(child, _HtmlNode):
            continue
        if child.tag in _HEADING_TAGS:
            _record_heading(child, state, section_rules)
            continue
        owner = state.owner
        if child.tag == "table":
            if owner is not None and section_rules[owner].structured_kind == "table":
                state.candidates.extend(
                    _extract_candidate_table(
                        child,
                        owner,
                        source_page_title,
                    )
                )
            continue
        if child.tag == "ul":
            if owner is not None and section_rules[owner].structured_kind == "list":
                state.candidates.extend(
                    _extract_candidate_list(
                        child,
                        owner,
                        source_page_title,
                    )
                )
            continue
        _scan_document(
            child,
            state,
            section_rules,
            source_page_title,
        )


def _has_completed_socialist_primary(root: _HtmlNode) -> bool:
    """Recognize the replacement results layout without extracting its rows.

    Results, turnout and totals are not current candidacy evidence. The exact
    section/subsection, caption and two-row header distinguish this reviewed
    layout from a missing or renamed contender section.
    """
    section_count = subsection_count = results_count = 0
    in_section = in_subsection = False

    def visit(node: _HtmlNode) -> None:
        nonlocal section_count, subsection_count, results_count
        nonlocal in_section, in_subsection
        for child in node.children:
            if not isinstance(child, _HtmlNode):
                continue
            if child.tag in _HEADING_TAGS:
                level, title = int(child.tag[1]), _text_content(child)
                if level <= 2:
                    in_section = level == 2 and title in {
                        "Élection primaire",
                        "Primaire et tentatives de primaires",
                    }
                    in_subsection = False
                    section_count += int(in_section)
                elif in_section and level == 3:
                    in_subsection = title == "Primaire socialiste"
                    subsection_count += int(in_subsection)
                continue
            if child.tag == "table":
                if in_section and in_subsection:
                    captions = _direct_elements(child, {"caption"})
                    rows = _table_rows(child)
                    headers = [
                        [_text_content(cell) for cell in _direct_elements(row, {"th", "td"})]
                        for row in rows[:2]
                    ]
                    if (len(captions) == 1
                            and _text_content(captions[0]) == "Résultats définitifs validés par la Haute Autorité"
                            and headers == [["Candidat", "Parti", "Premier tour"], ["Voix", "%"]]):
                        results_count += 1
                continue
            visit(child)

    visit(root)
    return (section_count, subsection_count, results_count) == (1, 1, 1)


def extract_candidates(
    parsed_html: str,
    *,
    section_rules: Mapping[str, SectionRule] = SECTION_RULES,
    source_page_title: str = PAGE_TITLE,
    allow_conflicts: bool = False,
) -> list[ExtractedCandidate]:
    """Extract section-owned candidate records from MediaWiki parse HTML."""

    if not isinstance(parsed_html, str) or not parsed_html.strip():
        _fail("MediaWiki parse text must be non-empty HTML")
    parser = _TreeParser()
    try:
        parser.feed(parsed_html)
        parser.close()
    except Exception as error:
        raise CandidateCandidacyFetchError(
            "MediaWiki parse text is malformed HTML"
        ) from error

    state = _SectionState()
    _scan_document(
        parser.root,
        state,
        section_rules,
        source_page_title,
    )
    missing_sections = sorted(set(section_rules) - state.found_sections)
    primary_section = "Candidats déclarés dans le cadre d'une primaire"
    if (source_page_title == PAGE_TITLE and section_rules is SECTION_RULES
            and primary_section in missing_sections
            and _has_completed_socialist_primary(parser.root)):
        missing_sections.remove(primary_section)
    if missing_sections:
        _fail(f"required semantic sections are missing: {missing_sections}")
    if not state.candidates:
        _fail("no candidates were extracted from required semantic sections")

    identities: dict[str, ExtractedCandidate] = {}
    sections_by_identity: dict[str, set[str]] = {}
    for candidate in state.candidates:
        key = normalized_candidate_key(candidate.candidate_name)
        prior = identities.get(key)
        sections = sections_by_identity.setdefault(key, set())
        if candidate.section_title in sections:
            _fail(f"duplicate candidate identity: {candidate.candidate_name!r}")
        if prior is not None:
            if not allow_conflicts:
                _fail(
                    "candidate appears in conflicting semantic categories: "
                    f"{prior.candidate_name!r} in {prior.section_title!r} and "
                    f"{candidate.section_title!r}"
                )
            if prior.candidate_name != candidate.candidate_name:
                _fail(f"ambiguous names in conflicting semantic categories: {candidate.candidate_name!r}")
        sections.add(candidate.section_title)
        identities.setdefault(key, candidate)

    try:
        candidate_identity_map(
            candidate.candidate_name for candidate in state.candidates
        )
    except CandidateIdentityError as error:
        raise CandidateCandidacyFetchError(
            f"candidate identity collision: {error}"
        ) from error

    if not any(
        section_rules[candidate.section_title].status in _ACTIVE_STATUSES
        for candidate in state.candidates
    ):
        _fail("no active candidates were extracted")
    return state.candidates


def merge_candidate_extractions(
    primary: list[ExtractedCandidate],
    supplemental: list[ExtractedCandidate],
) -> list[ExtractedCandidate]:
    """Merge supplemental candidates without overriding the primary source."""

    merged = list(primary)
    primary_keys = {
        normalized_candidate_key(candidate.candidate_name)
        for candidate in primary
    }
    supplemental_keys: set[str] = set()

    for candidate in supplemental:
        key = normalized_candidate_key(candidate.candidate_name)
        if key in supplemental_keys:
            _fail(
                "duplicate candidate identity in supplemental source: "
                f"{candidate.candidate_name!r}"
            )
        supplemental_keys.add(key)
        if key in primary_keys:
            continue
        merged.append(candidate)

    try:
        candidate_identity_map(
            candidate.candidate_name for candidate in merged
        )
    except CandidateIdentityError as error:
        raise CandidateCandidacyFetchError(
            f"candidate identity collision after source merge: {error}"
        ) from error
    return merged


def _default_fetch_json(params: Mapping[str, str]) -> Any:
    request = Request(
        f"{API_ENDPOINT}?{urlencode(params)}",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    try:
        with urlopen(request, timeout=30) as response:
            return json.load(response)
    except (HTTPError, URLError, OSError, ValueError, json.JSONDecodeError) as error:
        raise CandidateCandidacyFetchError(
            f"MediaWiki API request failed: {error}"
        ) from error


def fetch_current_revision(
    fetch_json: FetchJson = _default_fetch_json,
    *,
    page_title: str = PAGE_TITLE,
) -> RevisionSnapshot:
    """Fetch the latest revision ID and timestamp for the configured page."""

    response = fetch_json(
        {
            "action": "query",
            "format": "json",
            "formatversion": "2",
            "prop": "revisions",
            "rvprop": "ids|timestamp",
            "rvslots": "main",
            "rvlimit": "1",
            "titles": page_title,
        }
    )
    try:
        pages = response["query"]["pages"]
        if not isinstance(pages, list) or len(pages) != 1:
            raise TypeError("query.pages must contain exactly one page")
        page = pages[0]
        if not isinstance(page, dict) or page.get("missing") is True:
            raise TypeError("the configured page is missing")
        revisions = page["revisions"]
        if not isinstance(revisions, list) or len(revisions) != 1:
            raise TypeError("page.revisions must contain exactly one revision")
        revision = revisions[0]
        revision_id = revision["revid"]
        revision_timestamp = revision["timestamp"]
    except (KeyError, TypeError, IndexError) as error:
        raise CandidateCandidacyFetchError(
            f"malformed MediaWiki revision response: {error}"
        ) from error

    if type(revision_id) is not int or revision_id <= 0:
        _fail("MediaWiki revision ID is missing or invalid")
    if not isinstance(revision_timestamp, str) or not _REVISION_TIMESTAMP.fullmatch(
        revision_timestamp
    ):
        _fail("MediaWiki revision timestamp is missing or invalid")
    try:
        parsed_timestamp = datetime.fromisoformat(
            revision_timestamp.replace("Z", "+00:00")
        )
    except ValueError as error:
        raise CandidateCandidacyFetchError(
            "MediaWiki revision timestamp is invalid"
        ) from error
    if parsed_timestamp.tzinfo != timezone.utc:
        _fail("MediaWiki revision timestamp must be UTC")
    return RevisionSnapshot(
        revision_id,
        revision_timestamp,
        page_title=page_title,
    )


def fetch_parsed_revision(
    revision_id: int,
    fetch_json: FetchJson = _default_fetch_json,
    *,
    page_title: str = PAGE_TITLE,
) -> str:
    """Fetch parsed HTML for exactly ``revision_id`` using ``oldid``."""

    response = fetch_json(
        {
            "action": "parse",
            "format": "json",
            "formatversion": "2",
            "oldid": str(revision_id),
            "prop": "text",
            "disabletoc": "1",
        }
    )
    try:
        parsed = response["parse"]
        parsed_revision_id = parsed["revid"]
        parsed_title = parsed["title"]
        parsed_html = parsed["text"]
    except (KeyError, TypeError) as error:
        raise CandidateCandidacyFetchError(
            f"malformed MediaWiki parse response: {error}"
        ) from error
    if parsed_revision_id != revision_id:
        _fail(
            "MediaWiki parse response revision does not match requested oldid: "
            f"expected {revision_id}, got {parsed_revision_id!r}"
        )
    if parsed_title != page_title:
        _fail(
            "MediaWiki parse response title does not match configured page: "
            f"{parsed_title!r}"
        )
    if not isinstance(parsed_html, str) or not parsed_html.strip():
        _fail("MediaWiki parse response text is missing or invalid")
    return parsed_html


def _canonical_article_url(title: str) -> str:
    article_path = quote(title.replace(" ", "_"), safe="()_-")
    return f"https://fr.wikipedia.org/wiki/{article_path}"


def _resolved_article_record(
    page: Any,
    requested_title: str,
) -> dict[str, Any]:
    if not isinstance(page, dict) or page.get("missing") is True:
        raise CandidateCandidacyFetchError(
            f"linked personal article is missing: {requested_title!r}"
        )
    try:
        page_id = page["pageid"]
        namespace = page["ns"]
        canonical_title = page["title"]
    except KeyError as error:
        raise CandidateCandidacyFetchError(
            f"malformed MediaWiki article response for {requested_title!r}: "
            f"{error}"
        ) from error
    if type(page_id) is not int or page_id <= 0:
        _fail(
            f"MediaWiki article page_id is invalid for {requested_title!r}"
        )
    if namespace != 0:
        _fail(
            f"MediaWiki personal article is not in the main namespace: "
            f"{requested_title!r}"
        )
    try:
        title = canonical_candidate_name(canonical_title)
    except CandidateIdentityError as error:
        raise CandidateCandidacyFetchError(
            f"MediaWiki canonical article title is invalid for "
            f"{requested_title!r}: {error}"
        ) from error
    if title != canonical_title:
        _fail(
            f"MediaWiki canonical article title is not normalized: "
            f"{canonical_title!r}"
        )
    return {
        "page_id": page_id,
        "title": title,
        "url": _canonical_article_url(title),
    }


def _resolve_wikipedia_article_batch(
    titles: list[str],
    fetch_json: FetchJson = _default_fetch_json,
) -> dict[str, dict[str, Any]]:
    """Resolve one MediaWiki API batch of canonical requested titles."""

    if not titles:
        return {}
    response = fetch_json(
        {
            "action": "query",
            "format": "json",
            "formatversion": "2",
            "prop": "info",
            "redirects": "1",
            "titles": "|".join(titles),
        }
    )
    try:
        query = response["query"]
        pages = query["pages"]
        normalized = query.get("normalized", [])
        redirects = query.get("redirects", [])
        if not isinstance(pages, list):
            raise TypeError("query.pages must be a list")
        if not isinstance(normalized, list) or not isinstance(redirects, list):
            raise TypeError("query title mappings must be lists")
    except (KeyError, TypeError) as error:
        raise CandidateCandidacyFetchError(
            f"malformed MediaWiki article response: {error}"
        ) from error

    transitions: dict[str, str] = {}
    for context, mappings in (
        ("normalized", normalized),
        ("redirects", redirects),
    ):
        for mapping in mappings:
            try:
                source = canonical_candidate_name(mapping["from"])
                destination = canonical_candidate_name(mapping["to"])
            except (KeyError, TypeError, CandidateIdentityError) as error:
                raise CandidateCandidacyFetchError(
                    f"malformed MediaWiki {context} mapping: {error}"
                ) from error
            prior = transitions.get(source)
            if prior is not None and prior != destination:
                _fail(
                    "conflicting MediaWiki article title mappings for "
                    f"{source!r}"
                )
            transitions[source] = destination

    pages_by_title: dict[str, dict[str, Any]] = {}
    for page in pages:
        article = _resolved_article_record(page, "batch response")
        title = article["title"]
        if title in pages_by_title:
            _fail(f"duplicate MediaWiki article page title: {title!r}")
        pages_by_title[title] = article

    resolved: dict[str, dict[str, Any]] = {}
    for requested_title in titles:
        final_title = requested_title
        seen: set[str] = set()
        while final_title in transitions:
            if final_title in seen:
                _fail(
                    "cyclic MediaWiki article title mapping for "
                    f"{requested_title!r}"
                )
            seen.add(final_title)
            final_title = transitions[final_title]
        article = pages_by_title.get(final_title)
        if article is None:
            _fail(
                "MediaWiki article response did not resolve requested title: "
                f"{requested_title!r}"
            )
        resolved[requested_title] = copy.deepcopy(article)
    return resolved


def resolve_wikipedia_articles(
    requested_titles: list[str],
    fetch_json: FetchJson = _default_fetch_json,
) -> dict[str, dict[str, Any]]:
    """Resolve article identities in API batches without a roster-size limit."""

    titles: list[str] = []
    for requested_title in requested_titles:
        try:
            title = canonical_candidate_name(requested_title)
        except CandidateIdentityError as error:
            raise CandidateCandidacyFetchError(
                "requested Wikipedia article title must be non-empty text"
            ) from error
        if title not in titles:
            titles.append(title)
    resolved: dict[str, dict[str, Any]] = {}
    for start in range(0, len(titles), 50):
        resolved.update(
            _resolve_wikipedia_article_batch(
                titles[start : start + 50],
                fetch_json,
            )
        )
    return resolved


def resolve_wikipedia_article(
    requested_title: str,
    fetch_json: FetchJson = _default_fetch_json,
) -> dict[str, Any]:
    """Resolve one redirect and return stable French Wikipedia page identity."""

    try:
        title = canonical_candidate_name(requested_title)
    except CandidateIdentityError as error:
        raise CandidateCandidacyFetchError(
            "requested Wikipedia article title must be non-empty text"
        ) from error
    return resolve_wikipedia_articles([title], fetch_json)[title]


def resolve_candidate_articles(
    candidates: list[ExtractedCandidate],
    fetch_json: FetchJson = _default_fetch_json,
) -> list[ExtractedCandidate]:
    """Resolve every linked article; unlinked candidates remain valid."""

    requested_titles = [
        candidate.requested_article_title
        for candidate in candidates
        if candidate.requested_article_title is not None
    ]
    article_cache = resolve_wikipedia_articles(requested_titles, fetch_json)
    resolved: list[ExtractedCandidate] = []
    for candidate in candidates:
        requested_title = candidate.requested_article_title
        article = None
        if requested_title is not None:
            article = article_cache[
                canonical_candidate_name(requested_title)
            ]
        resolved.append(
            replace(
                candidate,
                wikipedia_article=copy.deepcopy(article),
            )
        )
    return resolved


def load_previous_registry(path: str | Path) -> dict[str, Any]:
    """Load a required last-good registry for identity reconciliation."""

    previous_path = Path(path)
    if not previous_path.is_file():
        raise CandidateCandidacyFetchError(
            f"previous registry does not exist: {previous_path}; "
            "use --no-previous only for an intentional bootstrap"
        )
    try:
        return load_candidate_candidacy_status(previous_path)
    except (OSError, json.JSONDecodeError, CandidateCandidacyStatusError) as error:
        raise CandidateCandidacyFetchError(
            f"previous registry is unavailable or invalid: {error}"
        ) from error


def _previous_names(candidate: Mapping[str, Any]) -> list[str]:
    value = candidate.get("previous_names", [])
    return list(value) if isinstance(value, list) else []


def _previous_article(candidate: Mapping[str, Any]) -> dict[str, Any] | None:
    value = candidate.get("wikipedia_article")
    return copy.deepcopy(value) if isinstance(value, dict) else None


def reconcile_candidate_identities(
    extracted: list[ExtractedCandidate],
    previous_registry: dict[str, Any] | None,
) -> tuple[dict[str, dict[str, Any] | None], tuple[str, ...], tuple[str, ...]]:
    """Match raw candidates to prior identities without creating records."""

    if previous_registry is None:
        return (
            {candidate.candidate_name: None for candidate in extracted},
            (),
            (),
        )
    try:
        validate_candidate_candidacy_status(previous_registry)
    except CandidateCandidacyStatusError as error:
        raise CandidateCandidacyFetchError(
            f"previous registry is invalid: {error}"
        ) from error

    previous = previous_registry["candidates"]
    by_page_id: dict[int, list[dict[str, Any]]] = {}
    by_current_name: dict[str, list[dict[str, Any]]] = {}
    by_alias: dict[str, list[dict[str, Any]]] = {}
    for candidate in previous:
        article = candidate.get("wikipedia_article")
        if isinstance(article, dict):
            by_page_id.setdefault(article["page_id"], []).append(candidate)
        by_current_name.setdefault(
            normalized_candidate_key(candidate["candidate_name"]),
            [],
        ).append(candidate)
        for previous_name in _previous_names(candidate):
            by_alias.setdefault(
                normalized_candidate_key(previous_name),
                [],
            ).append(candidate)

    matches: dict[str, dict[str, Any] | None] = {}
    matched_previous_ids: set[str] = set()
    preserved: list[str] = []
    for candidate in extracted:
        possible: dict[str, dict[str, Any]] = {}
        article = candidate.wikipedia_article
        if article is not None:
            for match in by_page_id.get(article["page_id"], []):
                possible[match["candidate_id"]] = match
        name_key = normalized_candidate_key(candidate.candidate_name)
        for match in by_current_name.get(name_key, []):
            possible[match["candidate_id"]] = match
        for match in by_alias.get(name_key, []):
            possible[match["candidate_id"]] = match
        if len(possible) > 1:
            _fail(
                "ambiguous previous candidate identity for "
                f"{candidate.candidate_name!r}: {sorted(possible)}"
            )
        match = next(iter(possible.values()), None)
        if match is not None:
            identifier = match["candidate_id"]
            if identifier in matched_previous_ids:
                _fail(
                    "multiple raw candidates reconcile to previous identity: "
                    f"{identifier}"
                )
            matched_previous_ids.add(identifier)
            preserved.append(identifier)
        matches[candidate.candidate_name] = match
    return matches, tuple(sorted(preserved)), tuple(sorted(matched_previous_ids))


def _section_for_previous_status(status: str) -> str | None:
    for title, rule in SECTION_RULES.items():
        if rule.status == status:
            return title
    return None


def validate_extraction_anomalies(
    extracted: list[ExtractedCandidate],
    previous_registry: dict[str, Any] | None,
    matches: Mapping[str, dict[str, Any] | None],
    *, unambiguous: list[ExtractedCandidate] | None = None,
) -> None:
    """Reject catastrophic raw-source losses before retaining absences.

    Explicit moves to withdrawn or ruled-out sections remain matched identities
    and therefore are transitions, not disappearances.
    """

    if not extracted:
        _fail("raw candidate extraction is empty")
    classified = extracted if unambiguous is None else unambiguous
    if not any(
        SECTION_RULES[candidate.section_title].display_tier
        in {"main", "secondary"}
        for candidate in classified
    ):
        _fail("active raw candidate extraction is empty")
    if previous_registry is None:
        return

    previous = previous_registry["candidates"]
    # Identities already marked temporarily_missing were not present in the
    # immediately preceding raw snapshot.  Do not count them again as a fresh
    # loss on every later refresh; only newly absent, previously-present
    # identities belong in the delta guard.
    previously_present = [
        candidate
        for candidate in previous
        if candidate.get("upstream_presence", "present") == "present"
    ]
    matched_ids = {
        match["candidate_id"]
        for match in matches.values()
        if match is not None
    }
    disappeared = [
        candidate
        for candidate in previously_present
        if candidate["candidate_id"] not in matched_ids
    ]
    if len(disappeared) <= 1:
        return

    raw_section_counts = {
        title: sum(candidate.section_title == title for candidate in classified)
        for title in SECTION_RULES
    }
    previous_section_members: dict[str, list[dict[str, Any]]] = {
        title: [] for title in SECTION_RULES
    }
    for candidate in previously_present:
        title = _section_for_previous_status(candidate["status"])
        if title is not None:
            previous_section_members[title].append(candidate)
    for title, members in previous_section_members.items():
        unexplained = [
            candidate
            for candidate in members
            if candidate["candidate_id"] not in matched_ids
        ]
        if len(members) >= 2 and raw_section_counts[title] == 0 and unexplained:
            _fail(
                "configured semantic section unexpectedly became empty: "
                f"{title!r} previously had {len(members)} candidates"
            )

    total_threshold = max(
        2,
        min(3, math.ceil(len(previously_present) * 0.20)),
    )
    if len(disappeared) >= total_threshold:
        _fail(
            "catastrophic unexplained candidate disappearance: "
            f"{len(disappeared)} of {len(previously_present)} previously "
            "present identities"
        )

    previous_active = set(active_candidate_ids(previous_registry))
    disappeared_active = [
        candidate
        for candidate in disappeared
        if candidate["candidate_id"] in previous_active
    ]
    active_threshold = max(
        2,
        min(2, math.ceil(len(previous_active) * 0.15)),
    )
    if len(disappeared_active) >= active_threshold:
        _fail(
            "catastrophic unexplained active-candidate disappearance: "
            f"{len(disappeared_active)} of {len(previous_active)} previous "
            "active identities"
        )


def _status_source_fields(
    revision: RevisionSnapshot,
    rule: SectionRule,
) -> dict[str, str]:
    return {
        "status_as_of": revision.revision_date,
        "source_date": revision.revision_date,
        "source_url": revision.permanent_url,
        "source_title": revision.page_title,
        "source_publisher": SOURCE_PUBLISHER,
        "status_note": rule.status_note,
    }


def _evidence_revision_for_candidate(
    candidate: ExtractedCandidate,
    revision: RevisionSnapshot,
    supplemental_revision: RevisionSnapshot | None,
) -> RevisionSnapshot:
    if candidate.source_page_title == PAGE_TITLE:
        return revision
    if candidate.source_page_title == SOCIALIST_PRIMARY_PAGE_TITLE:
        if (
            supplemental_revision is None
            or supplemental_revision.page_title
            != SOCIALIST_PRIMARY_PAGE_TITLE
        ):
            _fail(
                "supplemental candidate is missing its matching revision: "
                f"{candidate.candidate_name!r}"
            )
        return supplemental_revision
    _fail(
        "unsupported candidate source page: "
        f"{candidate.source_page_title!r}"
    )


def _retained_status_source_fields(
    previous: Mapping[str, Any],
) -> dict[str, str]:
    return {
        field: previous[field]
        for field in (
            "status_as_of",
            "source_date",
            "source_url",
            "source_title",
            "source_publisher",
            "status_note",
        )
    }


def _sorted_previous_names(
    previous: Mapping[str, Any] | None,
    current_name: str,
) -> list[str]:
    names = set(_previous_names(previous or {}))
    if previous is not None and previous["candidate_name"] != current_name:
        names.add(previous["candidate_name"])
    names.discard(current_name)
    return sorted(names, key=lambda name: (name.casefold(), name))


_REVIEWED_PARSER_REVISION = 240211682
_REVIEWED_PARSER_TIMESTAMP = "2026-10-09T11:10:48Z"
_REVIEWED_FALSE_IDENTITIES = {
    "gilles-platret-53-ans-les-republicains": "Gilles Platret (53 ans) Les Républicains",
    "il-annonce-se-presente-le-8-octobre-2026": "Il annonce se présente le 8 octobre 2026",
}


def _reviewed_false_addition_recovery(
    revision: RevisionSnapshot,
    extracted: list[ExtractedCandidate],
    previous_registry: dict[str, Any] | None,
) -> tuple[dict[str, Any] | None, tuple[dict[str, Any], ...]]:
    """Remove only the reviewed parser artifacts after their source reversion.

    This is not an alias or a withdrawal. Validate the original registry and
    require all other previously-present identities to reconcile normally.
    The normal anomaly guard then runs unchanged on the legitimate baseline.
    """
    if previous_registry is None:
        return previous_registry, ()
    try:
        validate_candidate_candidacy_status(previous_registry)
    except CandidateCandidacyStatusError as error:
        raise CandidateCandidacyFetchError(f"previous registry is invalid: {error}") from error
    if previous_registry.get("schema_version") != "2.0":
        return previous_registry, ()
    source = previous_registry["source"]
    if (
        revision.page_title != PAGE_TITLE
        or source["page_title"] != PAGE_TITLE
        or source["revision_id"] != _REVIEWED_PARSER_REVISION
        or source["revision_timestamp"] != _REVIEWED_PARSER_TIMESTAMP
        or revision.revision_id <= _REVIEWED_PARSER_REVISION
        or revision.revision_timestamp <= _REVIEWED_PARSER_TIMESTAMP
    ):
        return previous_registry, ()

    def related(identifier: str, names: list[str]) -> bool:
        return (
            identifier.startswith("gilles-platret")
            or identifier.startswith("il-annonce-se-presente-le-8-octobre-2026")
            or any("platret" in normalized_candidate_key(name).split() for name in names)
        )

    previous_by_id = {row["candidate_id"]: row for row in previous_registry["candidates"]}
    related_previous = {
        row["candidate_id"] for row in previous_registry["candidates"]
        if related(row["candidate_id"], [row["candidate_name"], *row["previous_names"]])
    }
    if related_previous != set(_REVIEWED_FALSE_IDENTITIES):
        return previous_registry, ()
    reviewed_revision = RevisionSnapshot(_REVIEWED_PARSER_REVISION, _REVIEWED_PARSER_TIMESTAMP)
    evidence = _status_source_fields(reviewed_revision, SECTION_RULES["Candidats déclarés"])
    for identifier, name in _REVIEWED_FALSE_IDENTITIES.items():
        expected = {
            "candidate_id": identifier, "candidate_name": name,
            "status": "declared", "display_tier": "main",
            "upstream_presence": "present", "wikipedia_article": None,
            "previous_names": [], **evidence,
        }
        if previous_by_id[identifier] != expected:
            return previous_registry, ()
    if any(
        related(candidate_id(candidate.candidate_name), [candidate.candidate_name])
        for candidate in extracted
    ):
        return previous_registry, ()
    matches, _, _ = reconcile_candidate_identities(extracted, previous_registry)
    matched_ids = {row["candidate_id"] for row in matches.values() if row is not None}
    if any(
        row["candidate_id"] not in matched_ids
        for row in previous_registry["candidates"]
        if row["candidate_id"] not in _REVIEWED_FALSE_IDENTITIES
        and row["upstream_presence"] == "present"
    ):
        return previous_registry, ()
    repaired = copy.deepcopy(previous_registry)
    repaired["candidates"] = [
        row for row in repaired["candidates"]
        if row["candidate_id"] not in _REVIEWED_FALSE_IDENTITIES
    ]
    return repaired, ({
        "type": "remove_parser_artifacts",
        "previous_source_revision": _REVIEWED_PARSER_REVISION,
        "removed_candidate_ids": sorted(_REVIEWED_FALSE_IDENTITIES),
        "replacement_candidate_id": None,
    },)


def _group_source_observations(extracted: list[ExtractedCandidate]):
    """Reconcile only exact-name categories with consistent resolved article identity."""
    groups: dict[str, list[ExtractedCandidate]] = {}
    page_owners: dict[int, str] = {}
    for row in extracted:
        key = normalized_candidate_key(row.candidate_name)
        groups.setdefault(key, []).append(row)
        if row.wikipedia_article is not None:
            page_id = row.wikipedia_article["page_id"]
            owner = page_owners.setdefault(page_id, key)
            if owner != key:
                _fail(f"multiple raw candidates resolve to Wikipedia article {page_id}")
    representatives = []
    for group in groups.values():
        names = {row.candidate_name for row in group}
        pages = {row.wikipedia_article["page_id"] for row in group if row.wikipedia_article}
        if len(names) != 1 or len(pages) > 1:
            _fail(f"ambiguous identity in source observations: {sorted(names)}")
        if len({row.section_title for row in group}) != len(group):
            _fail(f"duplicate candidate identity: {group[0].candidate_name!r}")
        representatives.append(next((row for row in group if row.wikipedia_article), group[0]))
    disputes = [group for group in groups.values() if len(group) > 1]
    # Separate the new ambiguity guard from (and never relax) the existing roster-loss thresholds.
    if (len(disputes) >= max(3, min(5, math.ceil(len(groups) * 0.20)))
            or (len(disputes) >= 2 and len(disputes) * 4 > len(groups))):
        _fail(f"widespread contradictory source classifications: {len(disputes)} identities")
    return representatives, groups


def _revision_evidence(revision: RevisionSnapshot) -> dict[str, Any]:
    return {
        "publisher": SOURCE_PUBLISHER, "page_title": revision.page_title,
        "page_url": "https://fr.wikipedia.org/wiki/" + quote(revision.page_title.replace(" ", "_"), safe="()_-"),
        "revision_id": revision.revision_id, "revision_timestamp": revision.revision_timestamp,
        "revision_url": revision.permanent_url,
    }


def _observations_evidence(group, revision, supplemental_revision):
    return [
        {
            "candidate_name": row.candidate_name, "section": row.section_title,
            "status": section_rule_for_candidate(row).status,
            "requested_article_title": row.requested_article_title,
            "wikipedia_article": copy.deepcopy(row.wikipedia_article),
            "revision": _revision_evidence(_evidence_revision_for_candidate(row, revision, supplemental_revision)),
        }
        for row in sorted(group, key=lambda row: (row.source_page_title, row.section_title))
    ]


def _build_payload_details(
    revision: RevisionSnapshot,
    parsed_html: str,
    *,
    previous_registry: dict[str, Any] | None = None,
    supplemental_candidates: tuple[ExtractedCandidate, ...] = (),
    supplemental_revision: RevisionSnapshot | None = None,
    curated_sources: tuple[CuratedCandidacySource, ...] = (),
    as_of: str | None = None,
    article_resolver: Callable[[str], dict[str, Any]] | None = None,
    article_fetch_json: FetchJson | None = None,
    previous_conflicts: dict[str, Any] | None = None,
) -> tuple[
    dict[str, Any],
    tuple[ExtractedCandidate, ...],
    tuple[str, ...],
    tuple[str, ...],
    tuple[tuple[str, str, str], ...],
    tuple[dict[str, Any], ...],
    dict[str, Any],
]:
    as_of = as_of or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _utc_instant(as_of)
    if revision.revision_timestamp > as_of or (
        supplemental_revision is not None and supplemental_revision.revision_timestamp > as_of
    ):
        _fail("historical rebuild requires source revisions at or before as_of")
    if previous_registry is not None and previous_registry["status_as_of"] > as_of[:10]:
        _fail("historical rebuild requires a last-good registry at or before as_of")
    if previous_registry is not None and (
        previous_registry.get("source", {}).get("revision_timestamp", "") > as_of
    ):
        _fail("historical rebuild requires a last-good registry revision at or before as_of")
    if previous_registry is not None:
        for source in curated_sources:
            if source.effective_at is not None and source.effective_at > as_of:
                if any(
                    row["candidate_id"] == source.candidate_id
                    and row["status"] == source.status
                    and row["source_url"] == source.url
                    for row in previous_registry["candidates"]
                ):
                    _fail("historical rebuild requires a registry from before the lifecycle event")
    isolate_conflicts = previous_conflicts is not None
    conflicts = copy.deepcopy(previous_conflicts) if isolate_conflicts else empty_conflict_register()
    validate_conflict_register(conflicts)
    extracted = extract_candidates(parsed_html, allow_conflicts=isolate_conflicts)
    if supplemental_candidates:
        extracted = merge_candidate_extractions(
            extracted,
            list(supplemental_candidates),
        )
    if article_resolver is not None and article_fetch_json is not None:
        _fail("only one Wikipedia article resolution strategy may be used")
    if article_fetch_json is not None:
        extracted = resolve_candidate_articles(extracted, article_fetch_json)
    elif article_resolver is not None:
        extracted = [
            replace(
                candidate,
                wikipedia_article=(
                    article_resolver(candidate.requested_article_title)
                    if candidate.requested_article_title is not None
                    else None
                ),
            )
            for candidate in extracted
        ]

    raw_extracted = extracted
    extracted, observations = _group_source_observations(raw_extracted)
    previous_registry, reviewed_repairs = _reviewed_false_addition_recovery(
        revision, extracted, previous_registry,
    )
    (
        matches,
        _matched_present,
        _matched_previous,
    ) = reconcile_candidate_identities(extracted, previous_registry)
    unambiguous = [row for row in extracted if len(observations[normalized_candidate_key(row.candidate_name)]) == 1]
    validate_extraction_anomalies(extracted, previous_registry, matches, unambiguous=unambiguous)

    previous_candidates = (
        previous_registry["candidates"] if previous_registry is not None else []
    )
    previous_by_id = {
        candidate["candidate_id"]: candidate
        for candidate in previous_candidates
    }
    preserved = tuple(sorted(previous_by_id))
    used_ids = set(previous_by_id)
    records: list[dict[str, Any]] = []
    new_ids: list[str] = []
    name_changes: list[tuple[str, str, str]] = []
    present_ids: set[str] = set()
    curated_by_id = {
        source.candidate_id: source for source in curated_sources
        if source.effective_at is None and source.status_as_of <= as_of[:10]
    }

    current_observations = {}
    current_revision = _revision_evidence(revision)
    reviewed_events = latest_lifecycle_events(curated_sources, as_of=_utc_instant(as_of))
    open_conflicts = {entry["identity_ref"] for entry in conflicts["conflicts"]
                      if conflict_state(entry) != "resolved_source"}
    pending_by_ref = {entry["identity_ref"]: entry for entry in conflicts["conflicts"]
                      if entry["candidate_id"] is None and conflict_state(entry) != "resolved_source"}
    pending_article_owners = {}
    for ref, entry in pending_by_ref.items():
        for row in entry["history"][-1]["observations"]:
            if row["wikipedia_article"]:
                page_id = row["wikipedia_article"]["page_id"]
                if pending_article_owners.setdefault(page_id, ref) != ref:
                    _fail(f"ambiguous pending identity for Wikipedia article {page_id}")
    for candidate in extracted:
        previous = matches[candidate.candidate_name]
        group = observations[normalized_candidate_key(candidate.candidate_name)]
        identifier = previous["candidate_id"] if previous is not None else candidate_id(candidate.candidate_name)
        if candidate.wikipedia_article:
            owner = pending_article_owners.get(candidate.wikipedia_article["page_id"])
            if owner is not None and owner != identifier:
                _fail(f"pending identity changed without unambiguous reconciliation: {owner}")
        pending = pending_by_ref.get(identifier)
        if pending and normalized_candidate_key(pending["candidate_name"]) != normalized_candidate_key(candidate.candidate_name):
            _fail(f"candidate collides with pending identity: {identifier}")
        if previous is None and identifier in used_ids:
            _fail(f"new candidate ID collides with an existing stable ID: {identifier}")
        current_observations[identifier] = (candidate, group, previous)
        if len(group) > 1:
            if previous is not None:
                article = _previous_article(previous)
                if article and candidate.wikipedia_article and article["page_id"] != candidate.wikipedia_article["page_id"]:
                    _fail(f"conflicting identity evidence for previously verified candidate: {identifier}")
                records.append(copy.deepcopy(previous))
                present_ids.add(identifier)
            # New disputed identities are tracked in the conflict register, never in the roster.
            continue
        rule = effective_rule_for_candidate(candidate, previous)
        evidence_revision = _evidence_revision_for_candidate(
            candidate,
            revision,
            supplemental_revision,
        )
        if previous is None:
            try:
                identifier = candidate_id(candidate.candidate_name)
            except CandidateIdentityError as error:
                raise CandidateCandidacyFetchError(
                    f"candidate identity allocation failed: {error}"
                ) from error
            if identifier in used_ids:
                _fail(
                    "new candidate ID collides with an existing stable ID: "
                    f"{identifier}"
                )
            used_ids.add(identifier)
            new_ids.append(identifier)
            source_fields = _status_source_fields(evidence_revision, rule)
        else:
            identifier = previous["candidate_id"]
            if previous["candidate_name"] != candidate.candidate_name:
                name_changes.append(
                    (
                        identifier,
                        previous["candidate_name"],
                        candidate.candidate_name,
                    )
                )
            if evidence_revision.revision_date < previous["status_as_of"]:
                rule = SectionRule(
                    previous["status"],
                    previous["display_tier"],
                    previous["status_note"],
                    "retained",
                )
                source_fields = _retained_status_source_fields(previous)
            elif (
                previous["status"] != rule.status
                or previous["display_tier"] != rule.display_tier
            ):
                source_fields = _status_source_fields(evidence_revision, rule)
            else:
                source_fields = _retained_status_source_fields(previous)
        curated = curated_by_id.get(identifier)
        freshness_floor = evidence_revision.revision_date
        if previous is not None:
            freshness_floor = max(freshness_floor, previous["status_as_of"])
        if curated is not None and curated.status_as_of < freshness_floor:
            curated = None
        if curated is not None:
            if normalized_candidate_key(curated.candidate_name) != normalized_candidate_key(
                candidate.candidate_name
            ):
                _fail(
                    "curated candidacy source identity does not match reconciled candidate: "
                    f"{identifier}"
                )
            rule = SectionRule(
                curated.status,
                display_tier_for_status(curated.status),
                curated.status_note,
                "curated",
            )
            source_fields = {
                "status_as_of": curated.status_as_of,
                "source_date": curated.source_date,
                "source_url": curated.url,
                "source_title": curated.source_title,
                "source_publisher": curated.publisher,
                "status_note": curated.status_note,
            }

        present_ids.add(identifier)
        article = candidate.wikipedia_article
        if article is None and previous is not None:
            article = _previous_article(previous)
        records.append(
            {
                "candidate_id": identifier,
                "candidate_name": candidate.candidate_name,
                "status": rule.status,
                "display_tier": rule.display_tier,
                "upstream_presence": "present",
                "wikipedia_article": copy.deepcopy(article),
                "previous_names": _sorted_previous_names(
                    previous,
                    candidate.candidate_name,
                ),
                **source_fields,
            }
        )

    for previous in previous_candidates:
        if previous["candidate_id"] in present_ids:
            continue
        if previous["candidate_id"] in open_conflicts:
            records.append(copy.deepcopy(previous))
            continue
        retained = {
            field: copy.deepcopy(previous[field])
            for field in (
                "candidate_id",
                "candidate_name",
                "status",
                "display_tier",
            )
        }
        retained.update(
            {
                "upstream_presence": "temporarily_missing",
                "wikipedia_article": _previous_article(previous),
                "previous_names": sorted(
                    _previous_names(previous),
                    key=lambda name: (name.casefold(), name),
                ),
                **_retained_status_source_fields(previous),
            }
        )
        records.append(retained)

    # A potential-candidacy decision needs a verified baseline and may not silently
    # overwrite a contradictory previous reviewed decision.
    for identifier, review in reviewed_events.items():
        if review.event_type == "potential_candidacy":
            previous = previous_by_id.get(identifier)
            compatible = {review.prior_status, review.status}
            for source in curated_sources:
                if source.candidate_id == identifier and source.effective_at and source.effective_at < review.effective_at:
                    compatible.update((source.prior_status, source.status))
            if previous is not None and previous["status"] not in compatible:
                _fail(f"potential candidacy has an incompatible last verified status: {identifier}")
    apply_lifecycle_events(records, curated_sources, as_of=as_of)
    final_by_id = {record["candidate_id"]: record for record in records}
    if isolate_conflicts:
        for identifier, (candidate, group, previous) in current_observations.items():
            review = reviewed_events.get(identifier)
            # Ordinary Wikipedia editing cannot supersede accepted potential-candidacy evidence.
            # A divergent single category is still surfaced for editorial review.
            statuses = {section_rule_for_candidate(row).status for row in group}
            has_potential_decision = any(source.candidate_id == identifier and source.event_type == "potential_candidacy"
                                         for source in curated_sources)
            editorial_disagreement = (review is not None and (has_potential_decision or identifier in open_conflicts)
                                       and review.status not in statuses)
            if len(group) > 1:
                state = ("resolved_editorial" if review is not None and review.status in statuses else
                         "review_required" if review is not None else "unresolved")
            elif editorial_disagreement:
                state = "review_required"
            else:
                state = "resolved_source"
            record_observation(conflicts, identity_ref=identifier,
                candidate_id=identifier if identifier in final_by_id else None,
                candidate_name=previous["candidate_name"] if previous and len(group) > 1 else candidate.candidate_name,
                revision=current_revision,
                observations=_observations_evidence(group, revision, supplemental_revision),
                previous_verified=previous, state=state,
                reviewed_resolution=json.loads(json.dumps(asdict(review))) if review else None)
        validate_conflict_register(conflicts)
    records.sort(
        key=lambda candidate: (
            candidate["candidate_name"].casefold(),
            candidate["candidate_id"],
        )
    )
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status_as_of": max(
            [revision.revision_date]
            + [record["status_as_of"] for record in records]
        ),
        "source": {
            "publisher": SOURCE_PUBLISHER,
            "page_title": PAGE_TITLE,
            "page_url": PAGE_URL,
            "revision_id": revision.revision_id,
            "revision_timestamp": revision.revision_timestamp,
            "revision_url": revision.permanent_url,
        },
        "candidates": records,
    }
    try:
        validate_candidate_candidacy_status(payload)
    except CandidateCandidacyStatusError as error:
        raise CandidateCandidacyFetchError(
            f"generated candidacy-status contract is invalid: {error}"
        ) from error
    return (
        payload,
        tuple(raw_extracted),
        preserved,
        tuple(sorted(new_ids)),
        tuple(sorted(name_changes)),
        reviewed_repairs,
        conflicts,
    )


def build_payload(
    revision: RevisionSnapshot,
    parsed_html: str,
    *,
    previous_registry: dict[str, Any] | None = None,
    supplemental_candidates: tuple[ExtractedCandidate, ...] = (),
    supplemental_revision: RevisionSnapshot | None = None,
    curated_sources: tuple[CuratedCandidacySource, ...] = (),
    as_of: str | None = None,
    article_resolver: Callable[[str], dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], tuple[ExtractedCandidate, ...]]:
    """Build and validate one deterministic schema-v2 registry payload."""

    payload, extracted, _preserved, _new_ids, _name_changes, _reviewed_repairs, _conflicts = (
        _build_payload_details(
            revision,
            parsed_html,
            previous_registry=previous_registry,
            supplemental_candidates=supplemental_candidates,
            supplemental_revision=supplemental_revision,
            curated_sources=curated_sources,
            as_of=as_of,
            article_resolver=article_resolver,
        )
    )
    return payload, extracted


def fetch_candidate_candidacy_status(
    fetch_json: FetchJson = _default_fetch_json,
    *,
    previous_registry: dict[str, Any] | None = None,
    curated_sources: tuple[CuratedCandidacySource, ...] = (),
    as_of: str | None = None,
    previous_conflicts: dict[str, Any] | None = None,
) -> FetchResult:
    """Fetch metadata, parse its exact revision, and build the registry."""

    revision = fetch_current_revision(fetch_json)
    try:
        parsed_html = fetch_parsed_revision(
            revision.revision_id,
            fetch_json,
        )
        supplemental_revision = fetch_current_revision(
            fetch_json,
            page_title=SOCIALIST_PRIMARY_PAGE_TITLE,
        )
        supplemental_html = fetch_parsed_revision(
            supplemental_revision.revision_id,
            fetch_json,
            page_title=SOCIALIST_PRIMARY_PAGE_TITLE,
        )
        supplemental_candidates = tuple(
            extract_candidates(
                supplemental_html,
                section_rules=SOCIALIST_PRIMARY_SECTION_RULES,
                source_page_title=SOCIALIST_PRIMARY_PAGE_TITLE,
            )
        )
        details = _build_payload_details(
            revision,
            parsed_html,
            previous_registry=previous_registry,
            supplemental_candidates=supplemental_candidates,
            supplemental_revision=supplemental_revision,
            curated_sources=curated_sources,
            as_of=as_of,
            article_fetch_json=fetch_json,
            previous_conflicts=previous_conflicts if previous_conflicts is not None else empty_conflict_register(),
        )
    except (CandidateCandidacyFetchError, CandidateCandidacyStatusError) as error:
        raise CandidateCandidacyFetchError(
            "failed to build Candidate Registry from "
            f"Wikipedia revision {revision.revision_id} "
            f"({revision.revision_timestamp}): {error}"
        ) from error
    payload, candidates, preserved, new_ids, name_changes, reviewed_repairs, conflicts = details
    semantic_changed = (
        previous_registry is None
        or semantic_sha256(payload) != semantic_sha256(previous_registry)
    )
    previous_rows = {row["candidate_id"]: row for row in previous_registry["candidates"]} if previous_registry else {}
    authoritative = latest_lifecycle_events(curated_sources,
        as_of=_utc_instant(as_of or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
    evaluation = _utc_instant(as_of or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    effective_sources = [
        asdict(source) for source in sorted(curated_sources, key=lambda source: source.source_id)
        if (source.effective_at and _utc_instant(source.effective_at) <= evaluation)
        or (source.effective_at is None and source.status_as_of <= evaluation.date().isoformat())
    ]
    evidence_digest = (hashlib.sha256(json.dumps(effective_sources, sort_keys=True, ensure_ascii=False,
                                                separators=(",", ":")).encode("utf-8")).hexdigest()
                       if effective_sources else None)
    inventory_changed = previous_conflicts is not None and previous_conflicts["reviewed_evidence_sha256"] != evidence_digest
    conflicts["reviewed_evidence_sha256"] = evidence_digest
    reviewed_evidence_changed = inventory_changed or any(
        row["candidate_id"] in authoritative and row["candidate_id"] in previous_rows
        and _retained_status_source_fields(row) != _retained_status_source_fields(previous_rows[row["candidate_id"]])
        for row in payload["candidates"]
    )
    return FetchResult(
        revision=revision,
        candidates=candidates,
        payload=payload,
        raw_candidate_count=len(candidates),
        preserved_candidate_ids=preserved,
        new_candidate_ids=new_ids,
        name_changes=name_changes,
        semantic_changed=semantic_changed,
        reviewed_identity_repairs=reviewed_repairs,
        conflicts=conflicts,
        reviewed_evidence_changed=reviewed_evidence_changed,
    )


def serialize_payload(payload: Any) -> str:
    """Validate and serialize a registry deterministically as UTF-8 JSON."""

    try:
        validate_candidate_candidacy_status(payload)
    except CandidateCandidacyStatusError as error:
        raise CandidateCandidacyFetchError(
            f"generated candidacy-status contract is invalid: {error}"
        ) from error
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def write_payload_atomic(payload: Any, output_path: str | Path) -> None:
    """Validate fully, then atomically replace ``output_path``."""

    _write_serialized_atomic(serialize_payload(payload), output_path)


def write_conflicts_atomic(payload: Any, output_path: str | Path) -> None:
    _write_serialized_atomic(serialize_conflict_register(payload), output_path)


def _write_serialized_atomic(serialized: str, output_path: str | Path) -> None:
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            temporary_file.write(serialized)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, destination)
        temporary_path = None
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Generate candidate_candidacy_status.json from an exact French "
            "Wikipedia revision"
        )
    )
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--previous-conflicts", type=Path, default=DEFAULT_CONFLICTS_PATH)
    parser.add_argument("--conflicts-output", type=Path)
    parser.add_argument(
        "--as-of",
        help="UTC lifecycle cutoff (default: current UTC time); historical inputs must precede it",
    )
    parser.add_argument(
        "--sources",
        type=Path,
        default=DEFAULT_SOURCES_PATH,
        help="curated first-party candidacy evidence inventory",
    )
    previous_group = parser.add_mutually_exclusive_group()
    previous_group.add_argument(
        "--previous",
        type=Path,
        default=DEFAULT_PREVIOUS_PATH,
        help=(
            "validated last-good registry used for stable identity and "
            "lifecycle reconciliation"
        ),
    )
    previous_group.add_argument(
        "--no-previous",
        action="store_true",
        help="intentional bootstrap without a prior registry",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)

    previous_registry = (
        None
        if args.no_previous
        else load_previous_registry(args.previous)
    )
    previous_conflicts = (load_conflict_register(args.previous_conflicts)
                          if args.previous_conflicts.exists() else empty_conflict_register())
    result = fetch_candidate_candidacy_status(
        previous_registry=previous_registry,
        previous_conflicts=previous_conflicts,
        curated_sources=load_curated_candidacy_sources(args.sources),
        as_of=args.as_of,
    )
    if args.conflicts_output is None and result.conflicts["conflicts"]:
        _fail("conflict register must be written with the candidate registry; use --conflicts-output")
    if args.conflicts_output is not None:
        write_conflicts_atomic(result.conflicts, args.conflicts_output)
    write_payload_atomic(result.payload, args.output)
    counts: dict[str, int] = {}
    for candidate in result.payload["candidates"]:
        status = candidate["status"]
        counts[status] = counts.get(status, 0) + 1
    projection = project_display_tiers(result.payload)
    active_projection = project_active_monitoring_field(result.payload)
    article_candidates = [
        candidate
        for candidate in result.payload["candidates"]
        if candidate["wikipedia_article"] is not None
    ]
    print(
        json.dumps(
            {
                "revision_id": result.revision.revision_id,
                "revision_timestamp": result.revision.revision_timestamp,
                "raw_candidate_count": result.raw_candidate_count,
                "reconciled_candidate_count": len(
                    result.payload["candidates"]
                ),
                "main_count": projection["counts"]["main"],
                "secondary_count": projection["counts"]["secondary"],
                "hidden_count": projection["counts"]["hidden"],
                "active_count": active_projection["counts"]["active"],
                "temporarily_missing_count": sum(
                    candidate["upstream_presence"] == "temporarily_missing"
                    for candidate in result.payload["candidates"]
                ),
                "status_counts": counts,
                "candidates_with_article_page_id": len(article_candidates),
                "candidates_without_personal_article": [
                    candidate["candidate_name"]
                    for candidate in result.payload["candidates"]
                    if candidate["wikipedia_article"] is None
                ],
                "preserved_candidate_ids": list(
                    result.preserved_candidate_ids
                ),
                "new_candidate_ids": list(result.new_candidate_ids),
                "name_changes": [
                    {
                        "candidate_id": identifier,
                        "previous_name": previous_name,
                        "candidate_name": candidate_name,
                    }
                    for identifier, previous_name, candidate_name
                    in result.name_changes
                ],
                "semantic_changed": result.semantic_changed,
                "reviewed_evidence_changed": result.reviewed_evidence_changed,
                "conflicts": conflict_summary(result.conflicts),
                "reviewed_identity_repairs": list(result.reviewed_identity_repairs),
                "semantic_sha256": semantic_sha256(result.payload),
                "output": str(args.output),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
