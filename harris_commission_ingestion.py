"""Read the Harris Commission results layout and cross-check both rounds."""

import hashlib
import io
import re
from collections import Counter, defaultdict
from urllib.parse import urlsplit

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from commission_notice_coverage import is_relevant_notice, unresolved_coverage
from commission_notice_discovery import extract_official_fieldwork_dates, fetch_official_url
from fetch_polls import (
    SECOND_ROUND, make_event_id, make_official_event, make_scenario_key,
    parse_decimal, validate_second_round_event,
)
from poll_contract import FIRST_ROUND, MAX_COMPLETE_TOTAL, MIN_COMPLETE_TOTAL, normalize_identity, validate_poll_events
from poll_migration import parse_french_fieldwork, reviewed_candidate_name


POLLSTER = "Toluna Harris Interactive"
ALIASES = {"harris", "harris interactive", "toluna harris interactive", "harris interactive toluna"}
METHOD = "exact_harris_commission_results_and_french_source"
ROUND_BY_ORDINAL = {"1er": FIRST_ROUND, "2nd": SECOND_ROUND}
RESULTS_HEADING = re.compile(r"intention de vote au (1er|2nd) tour de l election presidentielle")
SUMMARY_HEADING = re.compile(
    r"recapitulatif intentions de vote pour le (1er|2nd) tour de l election(?: presidentielle(?: de 2027)?)?"
)
RESULT_ROW = re.compile(r"(.+?) {2,}(\d+(?:[,.]\d+)?) {2,}(?:[+−-]\d+(?:[,.]\d+)?|=)")
COUNT = r"(\d{1,3}(?: \d{3})+|\d+)"


class HarrisEvidenceError(ValueError):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def is_harris_label(value):
    return normalize_identity(value).partition(" pour ")[0] in ALIASES


def _commissioners(value):
    return {normalize_identity(part) for part in re.split(r"[,/&]|\s+et\s+", value, flags=re.I)} - {""}


def official_source_key(url):
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme == "https" and parts.netloc.lower() in {"commission-des-sondages.fr", "www.commission-des-sondages.fr"}:
        return re.sub(r"^/medias/fichiers/add/", "/notices/add/", parts.path)
    return None


def _notice_source_keys(notice):
    return {key for field in ("listed_url", "resolved_url") if (key := official_source_key(notice[field]))}


def _window(event):
    event = event or {}
    return event.get("fieldwork_start"), event.get("fieldwork_end")


def _ballot_key(round_name, event):
    return round_name, tuple(sorted((candidate["name"], candidate["score"]) for candidate in event["candidates"]))


def _parse_detail(lines, plain_text, page, round_name, registered):
    start = next((i for i, line in enumerate(lines) if normalize_identity(line).startswith("evolution ")), None)
    if len(lines) < 2 or not normalize_identity(lines[1]).startswith("hypothese ") or start is None:
        raise HarrisEvidenceError("harris_unrecognized_results_layout")
    rows = []
    for line in lines[start + 1:]:
        if normalize_identity(line).startswith(("intentions de vote", "rappel")):
            break
        match = RESULT_ROW.fullmatch(line)
        if not match:
            raise HarrisEvidenceError("harris_non_numeric_or_ambiguous_score")
        name = reviewed_candidate_name(match[1])
        rows.append({"name": name, "score": parse_decimal(match[2])})
    minimum, maximum = (99, 101) if round_name == SECOND_ROUND else (MIN_COMPLETE_TOTAL, MAX_COMPLETE_TOTAL)
    if len({row["name"] for row in rows}) != len(rows) or not minimum <= sum(row["score"] for row in rows) <= maximum:
        raise HarrisEvidenceError("harris_incomplete_or_duplicate_ballot")
    if (round_name == SECOND_ROUND and len(rows) != 2) or (round_name == FIRST_ROUND and len(rows) < 3):
        raise HarrisEvidenceError("harris_incomplete_or_duplicate_ballot")
    text = " ".join(plain_text.split())
    base = re.search(r"Base\s*:\s*Aux inscrits sur les listes électorales,? certains d’aller voter et ayant exprimé une intention de vote, soit " + COUNT + r" personnes", text)
    if not base or not 0 < (expressed := int(base[1].replace(" ", ""))) <= registered:
        raise HarrisEvidenceError("harris_missing_or_inconsistent_ballot_base")
    return {"page": page, "round": round_name, "candidates": rows, "expressed": expressed}


def parse_harris_results(notice, document):
    """Require an exact official PDF, explicit ballot populations and both summaries."""
    digest = hashlib.sha256(document.content).hexdigest()
    if document.final_url != notice["resolved_url"] or digest != notice.get("content_sha256"):
        raise HarrisEvidenceError("harris_document_changed")
    if not document.content.startswith(b"%PDF-"):
        raise HarrisEvidenceError("harris_unrecognized_results_layout")
    pdf = PdfReader(io.BytesIO(document.content), strict=True)
    cover = pdf.pages[0].extract_text()
    methodology = " ".join(pdf.pages[2].extract_text().split())
    cover_lines = [line.strip() for line in cover.splitlines() if line.strip()]
    if not cover_lines or normalize_identity(cover_lines[0]) != "intentions de vote a l election presidentielle 2027":
        raise HarrisEvidenceError("harris_unrecognized_results_layout")
    attribution = re.search(r"« ([^«»]+?) pour ([^«»]+?) »", methodology)
    cover_client = next((line for line in cover_lines if normalize_identity(line).startswith("etude realisee pour ")), "")
    if (not attribution or not is_harris_label(attribution[1])
            or normalize_identity(cover_client) != "etude realisee pour " + normalize_identity(attribution[2])):
        raise HarrisEvidenceError("harris_commissioner_mismatch")
    dates = extract_official_fieldwork_dates(methodology)
    if not dates or _window(dates) != _window(notice.get("survey_metadata", {})):
        raise HarrisEvidenceError("harris_fieldwork_mismatch")
    cover_dates = [line for line in cover_lines if re.fullmatch(r"\d{1,2} [a-z]+ 20\d{2}", normalize_identity(line))]
    if len(cover_dates) != 1:
        raise HarrisEvidenceError("harris_missing_or_ambiguous_publication_date")
    publication_date, _ = parse_french_fieldwork(cover_dates[0], default_year=None)
    if publication_date < dates["fieldwork_end"]:
        raise HarrisEvidenceError("harris_fieldwork_mismatch")
    sample = re.search(r"Échantillon de " + COUNT + r" personnes inscrites sur les listes électorales, issu d’un échantillon de " + COUNT + r" personnes", methodology)
    if not sample:
        raise HarrisEvidenceError("harris_missing_or_inconsistent_study_base")
    registered, adults = (int(value.replace(" ", "")) for value in sample.groups())
    if not 0 < registered <= adults:
        raise HarrisEvidenceError("harris_missing_or_inconsistent_study_base")

    summaries = {}
    ballots = []
    for page_number, page in enumerate(pdf.pages[3:], 4):
        lines = [line.strip() for line in page.extract_text(extraction_mode="layout").splitlines() if line.strip()]
        if not lines:
            continue
        heading = normalize_identity(lines[0])
        if summary := SUMMARY_HEADING.fullmatch(heading):
            round_name = ROUND_BY_ORDINAL[summary[1]]
            if round_name in summaries:
                raise HarrisEvidenceError("harris_duplicate_results_summary")
            summaries[round_name] = sum(normalize_identity(line).split().count("hypothese") for line in lines[1:])
        elif result := RESULTS_HEADING.fullmatch(heading):
            ballots.append(_parse_detail(lines, page.extract_text(), page_number, ROUND_BY_ORDINAL[result[1]], registered))

    count_by_round = dict(Counter(ballot["round"] for ballot in ballots))
    lineups = {(ballot["round"], frozenset(candidate["name"] for candidate in ballot["candidates"]))
               for ballot in ballots}
    if (set(count_by_round) != set(notice.get("confirmed_rounds", ()))
            or summaries != count_by_round or len(lineups) != len(ballots) or not ballots):
        raise HarrisEvidenceError("harris_incomplete_or_duplicate_ballot")
    return attribution[2], publication_date, registered, adults, ballots


def _crosscheck_rows(notice, source_rows, commissioner, registered, ballots):
    expected = {_ballot_key(ballot["round"], ballot) for ballot in ballots}
    found = set()
    for round_name, row in source_rows:
        attribution = re.split(r"\s+pour\s+", row["pollster"].strip(), maxsplit=1, flags=re.I)
        if (normalize_identity(attribution[0]) not in ALIASES
                or len(attribution) == 2 and _commissioners(attribution[1]) != _commissioners(commissioner)
                or _window(row) != _window(notice["survey_metadata"]) or row["sample_size"] != registered):
            raise HarrisEvidenceError("harris_conflicting_french_attribution_dates_or_sample")
        found.add(_ballot_key(round_name, row))
    if found - expected:
        raise HarrisEvidenceError("harris_conflicting_french_ballot_scores_or_lineup")
    if found != expected:
        raise HarrisEvidenceError("harris_french_corroboration_incomplete")


def _events(notice, commissioner, publication_date, registered, adults, ballots):
    url = notice["resolved_url"]
    start, end = _window(notice["survey_metadata"])
    common = {
        "pollster": POLLSTER, "commissioner": commissioner, "publication_date": publication_date,
        "fieldwork_start": start, "fieldwork_end": end, "sample_size": registered,
        "sample_scope": "registered_voters", "source_url": url,
        "official_notice_id": notice["notice_id"], "official_notice_url": url,
        "official_notice_content_sha256": notice["content_sha256"],
    }
    events = []
    for ballot in ballots:
        round_name, candidates = ballot["round"], ballot["candidates"]
        if round_name == FIRST_ROUND:
            event = make_official_event({
                **common, "poll_commissioner": commissioner, "event_source_url": url,
                "notice_id": notice["notice_id"], "resolved_url": url,
            }, candidates)
        else:
            names = [candidate["name"] for candidate in candidates]
            hypothesis = "Second round — " + " vs ".join(names)
            event = {
                **common, "round": SECOND_ROUND, "candidates": candidates, "hypothesis": hypothesis,
                "event_id": make_event_id(POLLSTER, start, end, hypothesis, url, round_name=round_name),
                "matchup_key": make_scenario_key(names, round_name=round_name),
                "margin": abs(candidates[0]["score"] - candidates[1]["score"]),
                "source_scope": "current_tested", "quality_flags": [],
            }
        event.update(common, official_notice_page=ballot["page"], respondent_bases={
            "adults": adults, "registered_voters": registered, "expressed_certain_voters": ballot["expressed"],
        })
        if round_name == FIRST_ROUND:
            validate_poll_events([event])
        else:
            validate_second_round_event(event)
        events.append(event)
    return events


def pending_harris_notices(registry, previous_registry, first, runoff, reviewed_ids):
    previous = {notice["notice_id"]: notice.get("coverage", {}) for notice in previous_registry["notices"]}
    published = [event for event in [*first, *runoff] if is_harris_label(event["pollster"])]
    latest_fieldwork = max((event["fieldwork_end"] for event in first), default="")
    pending = {}
    for notice in registry["notices"]:
        notice_id = notice["notice_id"]
        if (notice_id in reviewed_ids or not is_relevant_notice(notice)
                or not is_harris_label(notice.get("institute") or "")):
            continue
        prior = previous.get(notice_id, {})
        existing = [event for event in published if event.get("official_notice_id") == notice_id
                    or _window(event) == _window(notice.get("survey_metadata", {}))]
        automatic = any(event.get("official_notice_content_sha256") for event in existing)
        previously_held = prior.get("method", "").startswith("harris_")
        recent_unresolved = (prior.get("method") == "no_exact_published_wave"
                             and (_window(notice.get("survey_metadata", {}))[1] or "") >= latest_fieldwork)
        if automatic or (notice.get("confirmed_rounds") and not existing
                         and (not prior or previously_held or recent_unresolved)):
            pending[notice_id] = notice
    return pending


def harris_source_index(pending):
    index = defaultdict(set)
    for notice_id, notice in pending.items():
        for key in _notice_source_keys(notice):
            index[key].add(notice_id)
    return index


def admit_harris_waves(pending, source_records, first, runoff, *, fetch=fetch_official_url):
    """Isolate uncertain waves and retain the exact admitted objects on replay."""
    source_index = harris_source_index(pending)
    attributed = defaultdict(list)
    for round_name, row in source_records:
        for notice_id in source_index.get(official_source_key(row["source_url"]), ()):
            attributed[notice_id].append((round_name, row))
    wave_counts = Counter(_window(notice.get("survey_metadata", {})) for notice in pending.values())
    additions = []
    decisions = {}
    corpus = [*first, *runoff]
    for notice_id, notice in pending.items():
        window = _window(notice.get("survey_metadata", {}))
        existing = [event for event in corpus if event.get("official_notice_id") == notice_id
                    or is_harris_label(event["pollster"]) and _window(event) == window]
        try:
            if ((all(window) and wave_counts[window] > 1)
                    or any(len(source_index[key]) > 1 for key in _notice_source_keys(notice))):
                raise HarrisEvidenceError("harris_ambiguous_official_wave")
            if existing and any(event.get("official_notice_id") != notice_id for event in existing):
                raise HarrisEvidenceError("harris_conflicting_published_observations")
            if existing and any(event.get("official_notice_content_sha256") != notice.get("content_sha256") for event in existing):
                raise HarrisEvidenceError("harris_document_changed")
            if not existing and not attributed[notice_id]:
                raise HarrisEvidenceError("harris_french_corroboration_incomplete")
            document = fetch(notice["listed_url"], "GET")
            commissioner, publication_date, registered, adults, ballots = parse_harris_results(notice, document)
            expected = _events(notice, commissioner, publication_date, registered, adults, ballots)
            if existing:
                if sorted(existing, key=_order) != sorted(expected, key=_order):
                    raise HarrisEvidenceError("harris_conflicting_published_observations")
            else:
                _crosscheck_rows(notice, attributed[notice_id], commissioner, registered, ballots)
                additions.extend(expected)
        except HarrisEvidenceError as error:
            decisions[notice_id] = unresolved_coverage(error.reason)
        except (OSError, ValueError, IndexError, KeyError, PyPdfError):
            decisions[notice_id] = unresolved_coverage("harris_unrecognized_or_unavailable_document")
        else:
            decisions[notice_id] = {"state": "reconciled", "method": METHOD,
                                    "matched_event_ids": sorted(event["event_id"] for event in expected)}

    def merged(events, round_name):
        new = [event for event in additions if event["round"] == round_name]
        return sorted([*events, *new], key=_order) if new else events

    return merged(first, FIRST_ROUND), merged(runoff, SECOND_ROUND), decisions


def _order(event):
    return (-int(event["fieldwork_end"].replace("-", "")), -int(event["fieldwork_start"].replace("-", "")),
            normalize_identity(event["pollster"]), event.get("scenario_key") or event["matchup_key"], event["event_id"])
