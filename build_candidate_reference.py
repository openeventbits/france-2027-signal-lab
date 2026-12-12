"""Build the fixed Marine Le Pen candidate-page reference projection.

This is intentionally a one-candidate reference builder, not a general page
generator.  It validates the authoritative FR27 artifacts, selects bounded
Marine-specific evidence, and writes the checked-in projection.  News Wire is
read only at build time and is never a browser dependency.
"""

from __future__ import annotations

import argparse
import html
import re
from html.parser import HTMLParser
import json
import os
import shutil
import tempfile
from collections import Counter
from datetime import date, datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any, Iterable

from fr27_section_launcher import install_section_launcher
from candidate_public_signal_trend import load_histories as load_signal_histories, render_movement, method_note

from build_candidate_signals import validate_candidate_signals
from public_poll_citations import public_source
from build_poll_pages import PollPageError, validate_explorer
from campaign_events_contract import validate_campaign_events_artifact
from candidate_agenda_history_contract import validate_candidate_agenda_history
from candidate_attention_contract import validate_candidate_attention
from candidate_polymarket import (
    candidate_record, validate_candidate_polymarket, validate_candidate_polymarket_projection,
    validate_mapping as validate_polymarket_mapping,
)
from candidate_youtube import (
    candidate_projection as youtube_projection, validate_candidate_youtube,
    validate_candidate_youtube_projection,
)
from candidate_bluesky import (
    candidate_projection as bluesky_projection, validate_candidate_bluesky,
    validate_candidate_bluesky_projection,
)
from candidate_candidacy_status import (
    active_candidate_records,
    validate_candidate_candidacy_status,
)
from candidate_identity import normalized_candidate_key
from candidate_portraits import resolve_candidate_portrait
from candidate_page_contract import (
    is_archived_candidacy_status,
    project_candidate_page_index,
    project_candidate_page_lifecycle,
)
from candidate_visibility_history_contract import (
    validate_candidate_visibility_history,
)
from fetch_claims_under_scrutiny import validate_public_bundle
from fetch_polls import validate_second_round_event
from generate_recent_changes import validate_recent_changes
from poll_contract import validate_poll_events


CANDIDATE_ID = "marine-le-pen"
SCHEMA_VERSION = "1.0"
ROOT = Path(__file__).resolve().parent
PUBLIC_ORIGIN = "https://france2027.app"
FR27_FAVICON_MARKUP = '<link rel="icon" type="image/svg+xml" href="data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAzMiAzMiI+PHJlY3QgeD0iMSIgeT0iMSIgd2lkdGg9IjMwIiBoZWlnaHQ9IjMwIiByeD0iOCIgZmlsbD0iIzA3MTUyMiIvPjxwYXRoIGQ9Ik02IDE2QTEwIDEwIDAgMCAxIDE2IDZNMjYgMTZBMTAgMTAgMCAwIDEgMTYgMjYiIGZpbGw9Im5vbmUiIHN0cm9rZT0iIzI2OGNmZiIgc3Ryb2tlLXdpZHRoPSIyIiBzdHJva2UtbGluZWNhcD0icm91bmQiLz48cGF0aCBkPSJNMTAgMTZBNiA2IDAgMCAxIDE2IDEwTTIyIDE2QTYgNiAwIDAgMSAxNiAyMiIgZmlsbD0ibm9uZSIgc3Ryb2tlPSIjMzVkNWZmIiBzdHJva2Utd2lkdGg9IjIiIHN0cm9rZS1saW5lY2FwPSJyb3VuZCIvPjxjaXJjbGUgY3g9IjE2IiBjeT0iMTYiIHI9IjIuNSIgZmlsbD0iIzM1ZDVmZiIvPjwvc3ZnPg==">'
DEFAULT_OG_IMAGE = 'https://france2027.app/assets/og-cover.png?v=20260919-053105'
OUTPUT_PATH = ROOT / "candidates" / CANDIDATE_ID / "data.json"
HTML_OUTPUT_PATH = ROOT / "candidates" / CANDIDATE_ID / "index.html"
HTML_OUTPUT_PATH_EN = ROOT / "en" / "candidates" / CANDIDATE_ID / "index.html"

MAX_RECENT_CHANGES = 6
MAX_RUNOFF_MATCHUPS = 8
MAX_RUNOFF_EVENTS_PER_MATCHUP = 3
MAX_TOP_PUBLISHERS = 10
MAX_STORY_CLUSTERS = 8
MAX_LATEST_COVERAGE = 12
MAX_LATEST_NEWS = 5
MAX_SCRUTINY_REVIEWS = 12
MAX_UPCOMING_EVENTS = 6
MAX_RECENT_EVENTS = 8
MAX_AGENDA_TOPICS = 4
MAX_RELATED_CANDIDATES = 8

SOURCE_FILES = {
    "candidate_signals": "candidate_signals.json",
    "candidate_visibility_history": "candidate_visibility_history.json",
    "candidate_agenda_history": "candidate_agenda_history.json",
    "candidate_attention": "candidate_attention.json",
    "candidate_polymarket": "candidate_polymarket.json",
    "polymarket_candidate_markets": "polymarket_candidate_markets.json",
    "candidate_youtube": "candidate_youtube.json",
    "youtube_candidate_channels": "youtube_candidate_channels.json",
    "candidate_bluesky": "candidate_bluesky.json",
    "bluesky_candidate_accounts": "bluesky_candidate_accounts.json",
    "candidate_candidacy_status": "candidate_candidacy_status.json",
    "claims_under_scrutiny": "claims_under_scrutiny.json",
    "recent_changes": "recent_changes.json",
    "campaign_events": "campaign_events.json",
    "polls": "polls.json",
    "second_round_polls": "second_round_polls.json",
    "news_wire": "news_wire.json",
    "publication_manifest": "publication_manifest.json",
}


class CandidateReferenceError(ValueError):
    """Raised when the fixed reference cannot be derived safely."""


def _load(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def load_sources(root: Path = ROOT) -> dict[str, Any]:
    return {key: _load(root / filename) for key, filename in SOURCE_FILES.items()}


def _one(items: Iterable[dict[str, Any]], *, field: str, value: str) -> dict[str, Any]:
    matches = [item for item in items if item.get(field) == value]
    if len(matches) != 1:
        raise CandidateReferenceError(
            f"expected exactly one {field}={value!r}; found {len(matches)}"
        )
    return matches[0]


def build_poll_wave_link_index(explorer: Any) -> dict[tuple[Any, ...], dict[str, Any]]:
    try:
        waves = validate_explorer(explorer)
    except (AttributeError, KeyError, PollPageError, TypeError, ValueError) as error:
        raise CandidateReferenceError(
            f"invalid poll_explorer.json: {error}"
        ) from error

    index: dict[tuple[Any, ...], dict[str, Any]] = {}
    seen_identities: set[tuple[Any, ...]] = set()
    for wave_index, wave in enumerate(waves):
        context = f"poll_explorer.json waves[{wave_index}]"
        pollster = wave.get("pollster")
        if not isinstance(pollster, str) or not pollster.strip():
            raise CandidateReferenceError(f"{context} has an invalid pollster")

        parsed_dates = []
        for field in ("fieldwork_start", "fieldwork_end"):
            value = wave.get(field)
            if not isinstance(value, str):
                raise CandidateReferenceError(f"{context}.{field} is not an ISO date")
            try:
                parsed_dates.append(date.fromisoformat(value))
            except ValueError as error:
                raise CandidateReferenceError(
                    f"{context}.{field} is not a valid ISO date: {value!r}"
                ) from error
        if parsed_dates[0] > parsed_dates[1]:
            raise CandidateReferenceError(f"{context} has reversed fieldwork dates")

        sample_size = wave.get("sample_size")
        if (
            isinstance(sample_size, bool)
            or not isinstance(sample_size, int)
            or sample_size < 1
        ):
            raise CandidateReferenceError(
                f"{context}.sample_size must be a positive integer"
            )

        candidate_ids = wave.get("candidate_ids")
        if (
            not isinstance(candidate_ids, list)
            or any(
                not isinstance(candidate_id, str) or not candidate_id.strip()
                for candidate_id in candidate_ids
            )
        ):
            raise CandidateReferenceError(
                f"{context}.candidate_ids must be a list of non-empty strings"
            )
        if not candidate_ids:
            scenario_candidates = [
                candidate
                for scenario in wave.get("scenarios", [])
                if isinstance(scenario, dict)
                for candidate in scenario.get("candidates", [])
                if isinstance(candidate, dict)
            ]
            ballot_only = bool(scenario_candidates) and all(
                candidate.get("identity_type") == "ballot_label"
                for candidate in scenario_candidates
            )
            if not ballot_only:
                raise CandidateReferenceError(
                    f"{context}.candidate_ids must be non-empty for a person wave"
                )

        path_fr = wave.get("page_path_fr")
        path_en = wave.get("page_path_en")
        if not isinstance(path_fr, str) or not path_fr.startswith("/sondages/"):
            raise CandidateReferenceError(f"{context}.page_path_fr is invalid")
        if not isinstance(path_en, str) or not path_en.startswith("/en/sondages/"):
            raise CandidateReferenceError(f"{context}.page_path_en is invalid")

        key = (
            pollster,
            wave["fieldwork_start"],
            wave["fieldwork_end"],
            sample_size,
        )
        if key in seen_identities:
            raise CandidateReferenceError(
                f"duplicate poll-wave package identity: {key!r}"
            )
        seen_identities.add(key)
        if not candidate_ids:
            continue
        index[key] = wave
    return index


def load_poll_wave_link_index(
    root: Path = ROOT,
) -> dict[tuple[Any, ...], dict[str, Any]]:
    path = root / "poll_explorer.json"
    try:
        explorer = _load(path)
    except FileNotFoundError as error:
        raise CandidateReferenceError(
            f"poll explorer source is missing: {path}"
        ) from error
    except OSError as error:
        raise CandidateReferenceError(
            f"could not read poll explorer source {path}: {error}"
        ) from error
    except json.JSONDecodeError as error:
        raise CandidateReferenceError(
            "malformed poll explorer JSON at "
            f"{path}: line {error.lineno}, column {error.colno}"
        ) from error
    return build_poll_wave_link_index(explorer)


def _poll_history_wave_key(observation: dict[str, Any]) -> tuple[Any, ...]:
    return (
        observation.get("pollster"),
        observation.get("fieldwork_start"),
        observation.get("fieldwork_end"),
        observation.get("sample_size"),
    )


def _resolve_poll_history_wave(
    observation: dict[str, Any],
    poll_wave_index: dict[tuple[Any, ...], dict[str, Any]],
    *,
    candidate_id: str,
) -> dict[str, Any]:
    key = _poll_history_wave_key(observation)
    try:
        wave = poll_wave_index[key]
    except KeyError as error:
        raise CandidateReferenceError(
            f"candidate {candidate_id!r} poll-history observation "
            f"does not resolve to a published poll wave: {key!r}"
        ) from error
    if candidate_id not in wave["candidate_ids"]:
        raise CandidateReferenceError(
            f"candidate {candidate_id!r} is absent from matched poll wave "
            f"{wave.get('wave_id')!r} for identity {key!r}"
        )
    return wave


def _render_poll_history_link_directory(
    payload: dict[str, Any],
    poll_wave_index: dict[tuple[Any, ...], dict[str, Any]],
    *,
    lang: str,
) -> str:
    observations = payload["polling"]["first_round_history"].get("observations", [])
    rows = []
    candidate_id = payload.get("candidate_id")
    if observations and (not isinstance(candidate_id, str) or not candidate_id):
        raise CandidateReferenceError(
            "candidate poll-history observations require a candidate_id"
        )
    for observation in reversed(observations):
        wave = _resolve_poll_history_wave(
            observation,
            poll_wave_index,
            candidate_id=candidate_id,
        )
        href = wave["page_path_fr"] if lang == "fr" else wave["page_path_en"]
        pollster = str(observation.get("pollster") or "—")
        date_label = _poll_wave_date_label(
            observation.get("fieldwork_start"),
            observation.get("fieldwork_end"),
            lang=lang,
        )
        separator = chr(0x00B7)
        link_label = f"{pollster} {separator} {date_label}" if date_label else pollster
        rows.append(
            '<li><a class="candidate-poll-history-wave-link" '
            f'href="{_h(href)}">{_h(link_label)}</a></li>'
        )
    label = "Vagues de sondage publiées" if lang == "fr" else "Published poll waves"
    return f'<details class="candidate-poll-history-directory"><summary>{_h(label)} · {len(rows)}</summary><ol>{"".join(rows)}</ol></details>' if rows else ""

def validate_sources(sources: dict[str, Any], root: Path = ROOT) -> None:
    status = sources["candidate_candidacy_status"]
    signals = sources["candidate_signals"]
    polls = sources["polls"]
    news = sources["news_wire"]
    claims = sources["claims_under_scrutiny"]

    validate_candidate_candidacy_status(status)
    validate_candidate_bluesky(
        sources["candidate_bluesky"], mapping=sources["bluesky_candidate_accounts"],
        candidate_ids={row["candidate_id"] for row in status["candidates"]},
    )
    validate_candidate_youtube(
        sources["candidate_youtube"], mapping=sources["youtube_candidate_channels"],
        candidate_ids={row["candidate_id"] for row in status["candidates"]},
    )
    validate_candidate_polymarket(
        sources["candidate_polymarket"],
        mapping=sources["polymarket_candidate_markets"],
    )
    validate_polymarket_mapping(sources["polymarket_candidate_markets"],
                               {row["candidate_id"] for row in status["candidates"]})
    validate_candidate_signals(
        signals,
        polls=polls,
        news=news,
        claims=claims,
        candidacy_status=status,
    )
    active = active_candidate_records(status)
    validate_candidate_visibility_history(
        sources["candidate_visibility_history"], expected_candidates=status["candidates"]
    )
    validate_candidate_agenda_history(
        sources["candidate_agenda_history"], expected_candidates=status["candidates"]
    )
    validate_candidate_attention(
        sources["candidate_attention"], expected_candidates=active
    )
    validate_public_bundle(claims, candidacy_payload=status)
    validate_recent_changes(sources["recent_changes"])
    validate_campaign_events_artifact(
        sources["campaign_events"],
        candidate_registry_path=root / "candidate_candidacy_status.json",
        source_registry_path=root / "campaign_event_sources.json",
    )
    validate_poll_events(polls)
    runoff = sources["second_round_polls"]
    if runoff.get("schema_version") != "1.0" or not isinstance(runoff.get("events"), list):
        raise CandidateReferenceError("second_round_polls has an unsupported contract")
    for event in runoff["events"]:
        validate_second_round_event(event)



def derive_hud_metrics(sources: dict[str, Any]) -> dict[str, int]:
    """Derive the static domain metric from the dashboard source contract."""

    source_network = sources["publication_manifest"].get("source_network")
    if not isinstance(source_network, dict):
        raise CandidateReferenceError("publication_manifest source_network is missing")
    domains = source_network.get("approved_publisher_domains")
    if not isinstance(domains, int) or isinstance(domains, bool) or domains < 0:
        raise CandidateReferenceError(
            "publication_manifest approved_publisher_domains is invalid"
        )

    return {"domains": domains}


def _event_date(value: dict[str, Any]) -> date:
    return date.fromisoformat(value["scheduled_start"][:10])


def _event_reference_date() -> date:
    """Use the transaction pin, or choose the current Paris generation date."""

    pinned = os.environ.get("CANDIDATE_EVENT_REFERENCE_DATE")
    if pinned is not None:
        return _parse_event_reference_date(pinned)

    return datetime.now(
        ZoneInfo("Europe/Paris")
    ).date()


def _parse_event_reference_date(value: str) -> date:
    """Require the exact civil-date representation stored in a snapshot."""
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise CandidateReferenceError("invalid event reference date") from error
    if parsed.isoformat() != value:
        raise CandidateReferenceError("event reference date must use YYYY-MM-DD")
    return parsed


def snapshot_event_reference_date(
    site_root: Path, candidate_ids: Iterable[str],
) -> date:
    """Read one unanimous represented date; never infer it from the clock."""
    dates = set()
    for candidate_id in candidate_ids:
        path = site_root / "candidates" / candidate_id / "data.json"
        try:
            value = _load(path)["events"]["reference_date"]
            dates.add(_parse_event_reference_date(value))
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise CandidateReferenceError(
                f"invalid candidate snapshot event reference date: {path}"
            ) from error
    if len(dates) != 1:
        raise CandidateReferenceError(
            "candidate snapshot must have one unanimous event reference date"
        )
    return dates.pop()


def _event_projection(event: dict[str, Any], lane: str) -> dict[str, Any]:
    evidence = event.get("evidence") or []
    first_source = evidence[0] if evidence else None
    return {
        "event_id": event["event_id"],
        "lane": lane,
        "event_type": event["event_type"],
        "title": event["title"],
        "scheduled_start": event["scheduled_start"],
        "time_precision": event["time_precision"],
        "timezone": event["timezone"],
        "organization": event.get("organization"),
        "location_name": event.get("location_name"),
        "locality": event.get("locality"),
        "status": event["status"],
        "evidence_status": event["evidence_status"],
        "source": (
            {
                "url": first_source["source_url"],
                "publisher": first_source["source_publisher"],
                "type": first_source["source_type"],
            }
            if first_source
            else None
        ),
    }


def _candidate_registry_by_alias(
    candidacy_payload: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Resolve canonical and retained previous names to registry records."""

    records_by_alias: dict[str, dict[str, Any]] = {}

    for candidate in candidacy_payload["candidates"]:
        identity_names = [
            candidate["candidate_name"],
            *candidate.get("previous_names", []),
        ]

        for identity_name in identity_names:
            alias_key = normalized_candidate_key(identity_name)
            owner = records_by_alias.get(alias_key)

            if (
                owner is not None
                and owner["candidate_id"] != candidate["candidate_id"]
            ):
                raise CandidateReferenceError(
                    "candidate identity alias collision while projecting runoffs: "
                    f"{identity_name!r}"
                )

            records_by_alias[alias_key] = candidate

    return records_by_alias


def _runoff_projection(
    events: list[dict[str, Any]],
    *,
    candidate_id: str,
    candidacy_payload: dict[str, Any],
    active_candidate_ids: set[str],
    root: Path,
) -> list[dict[str, Any]]:
    """Project raw runoff evidence through the current candidate universe."""

    registry_by_alias = _candidate_registry_by_alias(candidacy_payload)
    grouped: dict[str, dict[str, Any]] = {}

    for event in events:
        resolved = []

        for entry in event["candidates"]:
            candidate_record = registry_by_alias.get(
                normalized_candidate_key(entry["name"])
            )
            if candidate_record is not None:
                resolved.append((entry, candidate_record))

        candidate_entries = [
            (entry, record)
            for entry, record in resolved
            if record["candidate_id"] == candidate_id
        ]

        if len(candidate_entries) != 1:
            continue

        opponent_entries = [
            (entry, record)
            for entry, record in resolved
            if record["candidate_id"] != candidate_id
        ]

        if len(opponent_entries) != 1:
            continue

        candidate_entry, _candidate_record = candidate_entries[0]
        opponent_entry, opponent_record = opponent_entries[0]
        opponent_id = opponent_record["candidate_id"]

        # Current dossier presentation reuses the canonical active-monitoring
        # predicate. Raw second-round polling remains untouched.
        if opponent_id not in active_candidate_ids:
            continue

        bucket = grouped.setdefault(
            opponent_id,
            {
                "opponent_id": opponent_id,
                "opponent": opponent_record["candidate_name"],
                "opponent_portrait_path": _projection_portrait_path(
                    opponent_record["candidate_name"],
                    root,
                ),
                "observations": [],
            },
        )

        bucket["observations"].append(
            {
                "event_id": event["event_id"],
                "pollster": event["pollster"],
                "fieldwork_start": event["fieldwork_start"],
                "fieldwork_end": event["fieldwork_end"],
                "sample_size": event["sample_size"],
                "candidate_score": candidate_entry["score"],
                "opponent_score": opponent_entry["score"],
                "source_url": event["source_url"],
            }
        )

    matchups: list[dict[str, Any]] = []

    for bucket in grouped.values():
        ordered = sorted(
            bucket["observations"],
            key=lambda item: (
                item["fieldwork_end"],
                item["event_id"],
            ),
            reverse=True,
        )

        matchups.append(
            {
                "opponent_id": bucket["opponent_id"],
                "opponent": bucket["opponent"],
                "opponent_portrait_path": (
                    bucket["opponent_portrait_path"]
                ),
                "observation_count": len(ordered),
                "latest_fieldwork_end": ordered[0]["fieldwork_end"],
                "observations": ordered[
                    :MAX_RUNOFF_EVENTS_PER_MATCHUP
                ],
            }
        )

    return sorted(
        matchups,
        key=lambda item: (
            item["latest_fieldwork_end"],
            item["opponent"],
        ),
        reverse=True,
    )[:MAX_RUNOFF_MATCHUPS]


def _topic_projection(profile: dict[str, Any]) -> dict[str, Any]:
    topics = []
    for topic in profile["topics"]:
        count = topic.get("association_count", topic.get("count"))
        topics.append({"id": topic["id"], "count": count, "share": topic["share"]})
    return {
        "profile_mode": profile["profile_mode"],
        "period_start": profile["period_start"],
        "period_end": profile["period_end"],
        "day_count": profile.get("day_count", profile.get("window_days")),
        "association_count": profile["association_count"],
        "topics": topics,
    }


def _topic_ids_by_displayed_share(
    profile: dict[str, Any],
) -> list[str]:
    """Sort by displayed percentage; preserve canonical taxonomy order on ties."""

    canonical_order = {
        topic["id"]: index
        for index, topic in enumerate(profile["topics"])
    }

    return [
        topic["id"]
        for topic in sorted(
            profile["topics"],
            key=lambda topic: (
                -round(float(topic["share"]) * 100, 1),
                canonical_order[topic["id"]],
            ),
        )
    ]


def _projection_portrait_path(candidate_name: str, root: Path) -> str | None:
    """Resolve a verified portrait through the root dashboard registry."""

    portrait_path = resolve_candidate_portrait(
        candidate_name,
        index_path=root / "index.html",
    )

    if portrait_path is None:
        return None

    portrait_file = root / portrait_path.lstrip("/")

    if not portrait_file.is_file():
        return None

    return portrait_path


def _related_candidate_projection(
    candidacy_payload: dict[str, Any],
    current_candidate_id: str,
    root: Path,
    *,
    limit: int = MAX_RELATED_CANDIDATES,
) -> list[dict[str, Any]]:
    """Select declared candidacies after the current profile alphabetically.

    The canonical candidate-page index supplies the neutral alphabetical
    ordering. Starting immediately after the current profile, the sequence
    wraps once and retains only records whose factual status is ``declared``.
    The current profile is never returned.
    """

    index = project_candidate_page_index(candidacy_payload)
    candidates = index["candidates"]

    if len(candidates) <= 1 or limit <= 0:
        return []

    ids = [
        candidate["candidate_id"]
        for candidate in candidates
    ]

    if current_candidate_id in ids:
        current_index = ids.index(current_candidate_id)
        rotated = (
            candidates[current_index + 1:]
            + candidates[:current_index]
        )
    else:
        # Retained archive dossiers are outside the active page index. Their
        # related links still draw only from current declared candidacies.
        rotated = candidates

    eligible = [
        candidate
        for candidate in rotated
        if (
            candidate["status"] == "declared"
            and candidate["candidate_id"] != current_candidate_id
        )
    ]

    selected = eligible[:limit]

    return [
        {
            "candidate_id": candidate["candidate_id"],
            "candidate_name": candidate["candidate_name"],
            "status": candidate["status"],
            "routes": dict(candidate["routes"]),
            "portrait_path": _projection_portrait_path(
                candidate["candidate_name"],
                root,
            ),
        }
        for candidate in selected
    ]


def _agenda_daily_topic_count(
    day: dict[str, Any],
    topic_id: str,
) -> int:
    """Return one daily topic count across policy/campaign taxonomies."""

    for bucket_name in ("policy_counts", "campaign_counts"):
        bucket = day.get(bucket_name)
        if isinstance(bucket, dict) and topic_id in bucket:
            value = bucket[topic_id]
            if not isinstance(value, int) or isinstance(value, bool):
                raise CandidateReferenceError(
                    f"agenda daily count for {topic_id!r} is invalid"
                )
            return value

    return 0


def _resolve_featured_poll_observation(
    signals_payload: dict[str, Any],
    signals: dict[str, Any],
) -> dict[str, Any] | None:
    """Resolve current polling evidence from the featured poll package.

    Poll history is chronological and is not an authority for selecting
    the Race-at-a-Glance current package. Multiple packages can share the
    latest fieldwork-end date, so the history tail is not necessarily the
    featured package.
    """

    polling = signals["polling"]

    if polling["evidence_state"] != "reported":
        return None

    poll_history = signals["poll_history"]
    poll_observations = poll_history.get("observations", [])

    if not poll_observations:
        raise CandidateReferenceError(
            "reported polling state has no candidate poll-history observation"
        )

    featured_package = signals_payload.get(
        "featured_polling_package"
    )

    if not isinstance(featured_package, dict):
        raise CandidateReferenceError(
            "featured polling package identity is unavailable"
        )

    featured_package_key = featured_package.get(
        "package_key"
    )

    if (
        not isinstance(featured_package_key, str)
        or not featured_package_key.strip()
    ):
        raise CandidateReferenceError(
            "featured polling package identity is unavailable"
        )

    matches = [
        observation
        for observation in poll_observations
        if observation.get("package_key")
        == featured_package_key
    ]

    if len(matches) != 1:
        raise CandidateReferenceError(
            "featured polling package does not resolve to exactly "
            "one candidate poll-history observation"
        )

    current_poll_observation = matches[0]

    if (
        current_poll_observation["range_min"]
        != polling["range_min"]
        or current_poll_observation["range_max"]
        != polling["range_max"]
        or current_poll_observation["hypothesis_count"]
        != polling["hypothesis_count"]
    ):
        raise CandidateReferenceError(
            "current polling state does not reconcile to "
            "featured candidate observation"
        )

    return current_poll_observation


def build_projection(
    sources: dict[str, Any],
    root: Path = ROOT,
    *,
    candidate_id: str = CANDIDATE_ID,
    event_reference_date: date | None = None,
    _sources_validated: bool = False,
    _allow_archived: bool = False,
    _attention_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not _sources_validated:
        validate_sources(sources, root)
    status_payload = sources["candidate_candidacy_status"]

    active_candidates = active_candidate_records(status_payload)
    active_ids = {
        candidate["candidate_id"]
        for candidate in active_candidates
    }
    candidate_status = _one(
        status_payload["candidates"], field="candidate_id", value=candidate_id
    )
    archived = is_archived_candidacy_status(
        candidate_status["status"]
    )

    if candidate_id not in active_ids and not (
        _allow_archived and archived
    ):
        raise CandidateReferenceError(
            f"candidate {candidate_id!r} is not in the active monitoring field"
        )

    candidate_name = candidate_status["candidate_name"]
    signals_payload = sources["candidate_signals"]
    signals = _one(signals_payload["candidates"], field="candidate_id", value=candidate_id)
    visibility = _one(
        sources["candidate_visibility_history"]["candidates"],
        field="candidate_id",
        value=candidate_id,
    )
    agenda = _one(
        sources["candidate_agenda_history"]["candidates"],
        field="candidate_id",
        value=candidate_id,
    )
    attention = next(
        (
            item
            for item in sources["candidate_attention"]["candidates"]
            if item.get("candidate_id") == candidate_id
        ),
        None,
    )

    if attention is None:
        if not archived or _attention_snapshot is None:
            raise CandidateReferenceError(
                f"candidate attention is unavailable for {candidate_id!r}"
            )
        attention = _attention_snapshot

    polling = signals["polling"]

    current_poll_observation = (
        _resolve_featured_poll_observation(
            signals_payload,
            signals,
        )
    )

    poll_fieldwork_start = (
        current_poll_observation["fieldwork_start"]
        if current_poll_observation
        else None
    )
    poll_fieldwork_end = (
        current_poll_observation["fieldwork_end"]
        if current_poll_observation
        else None
    )
    poll_pollster = (
        current_poll_observation["pollster"]
        if current_poll_observation
        else None
    )
    poll_sample_size = (
        current_poll_observation["sample_size"]
        if current_poll_observation
        else None
    )
    poll_source_urls = (
        current_poll_observation["source_urls"]
        if current_poll_observation
        else []
    )

    news = sources["news_wire"]
    period = news["candidate_visibility"]["current_period"]
    candidate_metric = next(
        (
            item
            for item in period["candidate_metrics"]
            if item.get("candidate") == candidate_name
        ),
        None,
    )
    current_records = [
        item
        for item in news["candidate_watch"]
        if candidate_name in item.get("candidates", [])
        and item.get("coverage_scope") in news["candidate_visibility"]["primary_scopes"]
        and period["start_date"] <= item["published_at"][:10] <= period["end_date"]
    ]
    current_records.sort(key=lambda item: (item["published_at"], item["id"]), reverse=True)

    latest_news_records = [
        item
        for item in news["candidate_watch"]
        if candidate_name in item.get("candidates", [])
        and item.get("coverage_scope")
        in news["candidate_visibility"]["primary_scopes"]
    ]
    latest_news_records.sort(
        key=lambda item: (
            item["published_at"],
            item["id"],
        ),
        reverse=True,
    )
    publisher_counts = Counter(item["publisher"] for item in current_records)

    signal_media = signals["campaign_attention"]
    signal_record_count = signal_media.get("record_count")
    signal_publisher_count = signal_media.get("publisher_count")

    if signal_record_count is None:
        if current_records:
            raise CandidateReferenceError(
                "Candidate Signals has no current media count but records were projected"
            )
    elif len(current_records) != signal_record_count:
        raise CandidateReferenceError(
            "projected campaign/election records do not reconcile to Candidate Signals"
        )

    if candidate_metric is None:
        if current_records:
            raise CandidateReferenceError(
                "News Wire candidate metric is missing for projected current records"
            )
    else:
        metric_record_count = candidate_metric.get("record_count")
        if (
            signal_record_count is not None
            and metric_record_count != signal_record_count
        ):
            raise CandidateReferenceError(
                "News Wire candidate metric does not reconcile to Candidate Signals"
            )

    if signal_publisher_count is None:
        if publisher_counts:
            raise CandidateReferenceError(
                "Candidate Signals has no publisher count but publishers were projected"
            )
    elif len(publisher_counts) != signal_publisher_count:
        raise CandidateReferenceError(
            "projected publisher count does not reconcile to Candidate Signals"
        )

    claims = [
        review
        for review in sources["claims_under_scrutiny"]["reviews"]
        if any(
            association["candidate_id"] == candidate_id
            for association in review.get("candidate_associations", [])
        )
    ]
    claims.sort(key=lambda item: (item["review_date"], item["id"]), reverse=True)
    review_projection = []
    for review in claims[:MAX_SCRUTINY_REVIEWS]:
        relationship = next(
            association["relationship"]
            for association in review["candidate_associations"]
            if association["candidate_id"] == candidate_id
        )
        review_projection.append(
            {
                "id": review["id"],
                "review_url": review["review_url"],
                "publisher_name": review["publisher_name"],
                "review_date": review["review_date"],
                "claim_text": review["claim_text"],
                "claimant": review["claimant"],
                "rating": review["rating"],
                "relationship": relationship,
            }
        )

    changes = [
        item
        for item in sources["recent_changes"]["items"]
        if candidate_id in item.get("candidate_ids", [])
    ][:MAX_RECENT_CHANGES]
    change_projection = [
        {
            "id": item["id"],
            "category": item["category"],
            "headline": item["headline"],
            "summary": item["summary"],
            "trusted_change_at": item["trusted_change_at"],
            "source": item["primary_source"],
        }
        for item in changes
    ]

    event_payload = sources["campaign_events"]
    all_events: list[tuple[str, dict[str, Any]]] = []
    for lane in ("campaign_events", "institutional_milestones", "event_watch"):
        all_events.extend(
            (lane, event)
            for event in event_payload[lane]
            if candidate_id in event.get("candidate_ids", [])
        )
    if event_reference_date is None:
        reference_date = _event_reference_date()
    elif type(event_reference_date) is date:
        reference_date = event_reference_date
    else:
        raise CandidateReferenceError("event_reference_date must be a civil date")
    upcoming = sorted(
        (
            _event_projection(event, lane)
            for lane, event in all_events
            if _event_date(event) >= reference_date and event["status"] != "cancelled"
        ),
        key=lambda item: (item["scheduled_start"], item["event_id"]),
    )[:MAX_UPCOMING_EVENTS]
    recent = sorted(
        (
            _event_projection(event, lane)
            for lane, event in all_events
            if _event_date(event) < reference_date
        ),
        key=lambda item: (item["scheduled_start"], item["event_id"]),
        reverse=True,
    )[:MAX_RECENT_EVENTS]
    next_or_recent = upcoming[0] if upcoming else (recent[0] if recent else None)

    current_agenda = _topic_projection(signals["agenda_profile"])
    cumulative_agenda = _topic_projection(agenda["cumulative_profile"])
    top_topic_ids = [
        item["id"]
        for item in sorted(
            cumulative_agenda["topics"],
            key=lambda item: (item["count"], item["id"]),
            reverse=True,
        )
        if item["count"] > 0
    ][:MAX_AGENDA_TOPICS]
    agenda_evolution = [
        {
            "date": day["date"],
            "counts": {
                topic_id: _agenda_daily_topic_count(day, topic_id)
                for topic_id in top_topic_ids
            },
        }
        for day in agenda["daily_series"]
    ]

    media = signals["campaign_attention"]
    top_publishers = [
        {"publisher": publisher, "record_count": count, "share": round(count / len(current_records), 3)}
        for publisher, count in sorted(
            publisher_counts.items(), key=lambda item: (-item[1], item[0].casefold())
        )[:MAX_TOP_PUBLISHERS]
    ]
    top_clusters = [
        {
            "cluster_id": item["cluster_id"],
            "label": item["label"],
            "record_count": item["record_count"],
            "share": item["share"],
            "publisher_count": item["publisher_count"],
            "active_day_count": item["active_day_count"],
        }
        for item in (
            (candidate_metric or {}).get("story_clusters") or []
        )[:MAX_STORY_CLUSTERS]
    ]
    coverage = [
        {
            "id": item["id"],
            "publisher": item["publisher"],
            "published_at": item["published_at"],
            "headline": item["headline"],
            "url": item["url"],
            "coverage_scope": item["coverage_scope"],
        }
        for item in current_records[:MAX_LATEST_COVERAGE]
    ]

    latest_news = [
        {
            "id": item["id"],
            "publisher": item["publisher"],
            "published_at": item["published_at"],
            "headline": item["headline"],
            "url": item["url"],
            "coverage_scope": item["coverage_scope"],
        }
        for item in latest_news_records[:MAX_LATEST_NEWS]
    ]

    source_generated = {
        name: payload.get("generated_at")
        for name, payload in sources.items()
        if isinstance(payload, dict) and payload.get("generated_at")
    }
    projection = {
        "schema_version": SCHEMA_VERSION,
        "candidate_id": candidate_id,
        "candidate": {
            "candidate_id": candidate_id,
            "candidate_name": candidate_name,
            "status": candidate_status["status"],
            "display_tier": candidate_status["display_tier"],
            "status_as_of": candidate_status["status_as_of"],
            "portrait_path": _projection_portrait_path(candidate_name, root),
        },
        "related_candidates": _related_candidate_projection(
            status_payload,
            candidate_id,
            root,
        ),
        "dossier": {
            "polling": {
                "evidence_state": polling["evidence_state"],
                "range_min": polling["range_min"],
                "range_max": polling["range_max"],
                "hypothesis_count": polling["hypothesis_count"],
                "fieldwork_start": poll_fieldwork_start,
                "fieldwork_end": poll_fieldwork_end,
                "pollster": poll_pollster,
                "sample_size": poll_sample_size,
                "source_urls": poll_source_urls,
            },
            "media_pulse": media,
        },
        "now": {
            "latest_development": signals["latest_development"],
            "latest_news": latest_news,
            "next_or_recent_event": next_or_recent,
            "recent_changes": change_projection,
        },
        "polling": {
            "current": {
                "evidence_state": polling["evidence_state"],
                "range_min": polling["range_min"],
                "range_max": polling["range_max"],
                "hypothesis_count": polling["hypothesis_count"],
                "fieldwork_start": poll_fieldwork_start,
                "fieldwork_end": poll_fieldwork_end,
                "pollster": poll_pollster,
                "sample_size": poll_sample_size,
                "source_urls": poll_source_urls,
            },
            "first_round_history": signals["poll_history"],
            "tested_runoffs": _runoff_projection(
                sources["second_round_polls"]["events"],
                candidate_id=candidate_id,
                candidacy_payload=status_payload,
                active_candidate_ids=active_ids,
                root=root,
            ),
        },
        "media": {
            "summary": media,
            "period": {"start_date": period["start_date"], "end_date": period["end_date"]},
            "recent_history": visibility["campaign_attention"]["daily_series"],
            "top_publishers": top_publishers,
            "top_story_clusters": top_clusters,
            "latest_coverage": coverage,
            "available_record_count": len(current_records),
        },
        "agenda": {
            "current": current_agenda,
            "since_tracking": cumulative_agenda,
            "evolution_topic_ids": top_topic_ids,
            "evolution": agenda_evolution,
        },
        "accountability": {
            "reviews": review_projection,
            "review_count": len(claims),
            "candidacy_evidence": {
                "status": candidate_status["status"],
                "status_as_of": candidate_status["status_as_of"],
                "source_date": candidate_status["source_date"],
                "source_url": candidate_status["source_url"],
                "source_title": candidate_status["source_title"],
                "source_publisher": candidate_status["source_publisher"],
                "status_note": candidate_status["status_note"],
            },
        },
        "youtube": youtube_projection(sources["candidate_youtube"], candidate_id),
        "bluesky": bluesky_projection(sources["candidate_bluesky"], candidate_id),
        "polymarket": {
            **candidate_record(sources["candidate_polymarket"], candidate_id),
            "provider": "polymarket",
            "event_id": sources["candidate_polymarket"]["event_id"],
            "observed_at": sources["candidate_polymarket"]["observed_at"],
            "stale_after_hours": sources["candidate_polymarket"]["stale_after_hours"],
        },
        "attention": {
            key: attention[key]
            for key in (
                "evidence_state",
                "wikipedia_article",
                "latest_7_views",
                "previous_7_views",
                "change_7_pct",
                "latest_28_views",
                "previous_28_views",
                "change_28_pct",
                "latest_7_peak_date",
                "latest_7_peak_views",
                "period_peak_date",
                "period_peak_views",
                "interpretation_flag",
                "daily_series",
            )
        },
        "events": {"reference_date": reference_date.isoformat(), "upcoming": upcoming, "recent": recent},
        "freshness": {
            "candidate_signal_evidence_dates": signals_payload["evidence_dates"],
            "source_generated_at": source_generated,
            "media_period_end": period["end_date"],
            "agenda_data_as_of": sources["candidate_agenda_history"]["tracking"]["data_as_of"],
            "attention_period_end": sources["candidate_attention"]["period"]["end_date"],
        },
        "bounds": {
            "recent_changes": MAX_RECENT_CHANGES,
            "latest_news": MAX_LATEST_NEWS,
            "runoff_matchups": MAX_RUNOFF_MATCHUPS,
            "runoff_events_per_matchup": MAX_RUNOFF_EVENTS_PER_MATCHUP,
            "top_publishers": MAX_TOP_PUBLISHERS,
            "story_clusters": MAX_STORY_CLUSTERS,
            "latest_coverage": MAX_LATEST_COVERAGE,
            "scrutiny_reviews": MAX_SCRUTINY_REVIEWS,
            "upcoming_events": MAX_UPCOMING_EVENTS,
            "recent_events": MAX_RECENT_EVENTS,
            "agenda_topics": MAX_AGENDA_TOPICS,
            "related_candidates": MAX_RELATED_CANDIDATES,
        },
    }
    validate_projection(
        projection,
        candidate_id=candidate_id,
    )
    return projection


def validate_projection(
    payload: Any,
    *,
    candidate_id: str | None = None,
) -> None:
    if not isinstance(payload, dict) or payload.get("schema_version") != SCHEMA_VERSION:
        raise CandidateReferenceError("projection schema_version is invalid")
    if "polymarket" in payload:
        validate_candidate_polymarket_projection(payload["polymarket"], payload.get("candidate_id"))
    if "youtube" in payload:
        validate_candidate_youtube_projection(payload["youtube"], payload.get("candidate_id"))
    if "bluesky" in payload:
        validate_candidate_bluesky_projection(payload["bluesky"], payload.get("candidate_id"))

    projected_candidate_id = payload.get("candidate_id")
    if not isinstance(projected_candidate_id, str) or not projected_candidate_id:
        raise CandidateReferenceError("projection candidate_id is invalid")

    if candidate_id is not None and projected_candidate_id != candidate_id:
        raise CandidateReferenceError(
            "projection candidate_id does not match requested candidate"
        )

    candidate = payload.get("candidate", {})
    if candidate.get("candidate_id") != projected_candidate_id:
        raise CandidateReferenceError("projection candidate identity is invalid")

    active_tier = candidate.get("display_tier") in {
        "main",
        "secondary",
    }
    archived_status = is_archived_candidacy_status(
        candidate.get("status", "")
    )

    if not active_tier and not archived_status:
        raise CandidateReferenceError(
            "projection candidate is outside the active or archive lifecycle"
        )

    related_candidates = payload.get(
        "related_candidates"
    )

    if not isinstance(related_candidates, list):
        raise CandidateReferenceError(
            "projection related candidates are invalid"
        )

    related_ids = [
        item.get("candidate_id")
        for item in related_candidates
    ]

    if projected_candidate_id in related_ids:
        raise CandidateReferenceError(
            "projection related candidates contain the current candidate"
        )

    if len(related_ids) != len(set(related_ids)):
        raise CandidateReferenceError(
            "projection related candidates contain duplicates"
        )

    for item in related_candidates:
        candidate_id_value = item.get("candidate_id")
        routes = item.get("routes")

        if (
            not isinstance(candidate_id_value, str)
            or not isinstance(routes, dict)
            or routes.get("fr")
            != f"/candidates/{candidate_id_value}/"
            or routes.get("en")
            != f"/en/candidates/{candidate_id_value}/"
        ):
            raise CandidateReferenceError(
                "projection related candidate route is invalid"
            )

    current = payload["polling"]["current"]

    if projected_candidate_id == CANDIDATE_ID:
        if candidate.get("status") != "declared":
            raise CandidateReferenceError(
                "Marine reference candidacy status drifted"
            )

    media = payload["media"]
    media_record_count = payload["dossier"]["media_pulse"].get("record_count")

    if media_record_count is None:
        if media["available_record_count"] != 0:
            raise CandidateReferenceError(
                "projection Media Pulse empty state has current records"
            )
    elif media["available_record_count"] != media_record_count:
        raise CandidateReferenceError(
            "projection Media Pulse record count is inconsistent"
        )

    if len(media["recent_history"]) != 29:
        raise CandidateReferenceError("projection media history must contain 29 complete days")
    bounds = payload["bounds"]
    bounded = {
        "recent_changes": len(payload["now"]["recent_changes"]),
        "latest_news": len(payload["now"]["latest_news"]),
        "runoff_matchups": len(payload["polling"]["tested_runoffs"]),
        "top_publishers": len(media["top_publishers"]),
        "story_clusters": len(media["top_story_clusters"]),
        "latest_coverage": len(media["latest_coverage"]),
        "scrutiny_reviews": len(payload["accountability"]["reviews"]),
        "upcoming_events": len(payload["events"]["upcoming"]),
        "recent_events": len(payload["events"]["recent"]),
        "related_candidates": len(payload["related_candidates"]),
    }
    for key, actual in bounded.items():
        if actual > bounds[key]:
            raise CandidateReferenceError(f"projection {key} exceeds its bound")
    for matchup in payload["polling"]["tested_runoffs"]:
        if len(matchup["observations"]) > bounds["runoff_events_per_matchup"]:
            raise CandidateReferenceError("runoff matchup exceeds observation bound")


def serialize_projection(payload: dict[str, Any]) -> bytes:
    validate_projection(payload)
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


TOPIC_LABELS_FR = {
    "economy_public_finances": "Économie et finances publiques",
    "work_purchasing_power_pensions": "Travail, pouvoir d’achat et retraites",
    "immigration_identity_secularism": "Immigration, identité et laïcité",
    "security_justice": "Sécurité et justice",
    "health_education_public_services": "Santé, éducation et services publics",
    "climate_energy_agriculture": "Climat, énergie et agriculture",
    "europe_defence_foreign_affairs": "Europe, défense et affaires étrangères",
    "institutions_democracy_territories": "Institutions, démocratie et territoires",
}

CATEGORY_LABELS_FR = {
    "campaign": "CAMPAGNE",
    "fact_check": "VÉRIFICATION",
    "legal": "JURIDIQUE",
    "polling": "SONDAGE",
    "runoff": "SECOND TOUR",
}

EVENT_TYPE_LABELS_FR = {
    "campaign_launch": "LANCEMENT DE CAMPAGNE",
    "candidate_visit": "DÉPLACEMENT",
    "debate": "DÉBAT",
    "other": "AUTRE",
    "public_meeting": "RÉUNION PUBLIQUE",
    "rally": "MEETING",
}

SCOPE_LABELS_FR = {
    "campaign": "CAMPAGNE",
    "election": "ÉLECTION",
    "general": "GÉNÉRAL",
}

MONTHS_FR = (
    "janv.", "févr.", "mars", "avr.", "mai", "juin",
    "juil.", "août", "sept.", "oct.", "nov.", "déc.",
)


MONTHS_EN = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)


def _h(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _fr_date(value: str | None) -> str:
    if not value:
        return "Date non publiée"
    parsed = date.fromisoformat(value[:10])
    return f"{parsed.day} {MONTHS_FR[parsed.month - 1]} {parsed.year}"



def _poll_wave_date_label(
    fieldwork_start: str | None,
    fieldwork_end: str | None,
    *,
    lang: str,
) -> str:
    if not fieldwork_start or not fieldwork_end:
        return ""

    start = date.fromisoformat(fieldwork_start[:10])
    end = date.fromisoformat(fieldwork_end[:10])
    months = MONTHS_FR if lang == "fr" else MONTHS_EN
    dash = chr(0x2013)

    if start == end:
        return f"{start.day} {months[start.month - 1]} {start.year}"

    if start.year == end.year and start.month == end.month:
        return f"{start.day}{dash}{end.day} {months[end.month - 1]} {end.year}"

    if start.year == end.year:
        return (
            f"{start.day} {months[start.month - 1]}{dash}"
            f"{end.day} {months[end.month - 1]} {end.year}"
        )

    return (
        f"{start.day} {months[start.month - 1]} {start.year}{dash}"
        f"{end.day} {months[end.month - 1]} {end.year}"
    )


def _number(value: int | float) -> str:
    if isinstance(value, float) and not value.is_integer():
        return f"{value:g}".replace(".", ",")
    return f"{int(value):,}".replace(",", " ")


def _hypothesis_text(count: int) -> str:
    return f"{_number(count)} hypothèse" + ("" if count == 1 else "s")


def _percent(value: float, digits: int = 1) -> str:
    return f"{value * 100:.{digits}f}".replace(".", ",") + "%"


def _source_link(url: str, label: str = "Source ↗") -> str:
    return (
        f'<a class="candidate-source-link" href="{_h(url)}" '
        f'target="_blank" rel="noopener noreferrer">{_h(label)}</a>'
    )


def _archive_items(items: list[str], *, initial: int, label: str) -> str:
    rendered = []
    for index, item in enumerate(items):
        hidden = " hidden data-archive-extra" if index >= initial else ""
        rendered.append(f'<li{hidden}>{item}</li>')
    button = ""
    if len(items) > initial:
        button = (
            '<button class="candidate-archive-toggle" type="button" lang="fr" '
            f'data-archive-toggle aria-expanded="false">Afficher plus de {_h(label)}</button>'
        )
    return (
        f'<div class="candidate-archive" data-archive data-collapsed-label="Afficher plus de {_h(label)}" '
        f'data-expanded-label="Réduire"><ol class="candidate-evidence-list">'
        + "".join(rendered)
        + f"</ol>{button}</div>"
    )


def _agenda_count_label(count: int, singular: str, plural: str) -> str:
    return f'{_number(count)} {singular if count == 1 else plural}'


CAMPAIGN_TOPIC_LABELS_FR = {
    "legal_eligibility": "ÉLIGIBILITÉ JURIDIQUE",
    "selection_strategy": "PRIMAIRES & STRATÉGIE DE PARTI",
    "candidacies_endorsements": "CANDIDATURES & SOUTIENS",
    "rules_calendar": "RÈGLES & CALENDRIER",
    "positioning_integrity": "POSITIONNEMENT & COHÉRENCE",
    "polls_race": "SONDAGES & DYNAMIQUE DE COURSE",
}


def _candidate_topic_label_fr(topic: dict[str, Any]) -> str:
    """Resolve every supported policy or campaign agenda topic."""

    topic_id = topic["id"]

    if topic_id in TOPIC_LABELS_FR:
        return TOPIC_LABELS_FR[topic_id]

    if topic_id in CAMPAIGN_TOPIC_LABELS_FR:
        return CAMPAIGN_TOPIC_LABELS_FR[topic_id]

    raise CandidateReferenceError(
        f"unsupported candidate agenda topic id: {topic_id!r}"
    )


def _render_topic_profile(
    profile: dict[str, Any],
    topic_ids: list[str],
    period_label: str,
    tooltip_prefix: str,
) -> str:
    topics_by_id = {topic["id"]: topic for topic in profile["topics"]}
    rows = []

    for topic_id in topic_ids:
        topic = topics_by_id[topic_id]
        label = _candidate_topic_label_fr(topic)
        tooltip_id = f'agenda-topic-{tooltip_prefix}-{topic_id}-note'
        share = _percent(topic["share"])
        association_count = _agenda_count_label(
            topic["count"], "association", "associations"
        )

        rows.append(
            '<li class="candidate-topic-row" tabindex="0" '
            f'data-topic-id="{_h(topic_id)}" '
            f'aria-describedby="{tooltip_id}" '
            f'aria-label="{_h(label)}. Part du profil : {share}. '
            f'{association_count}. Période : {period_label}.">'
            '<div class="candidate-topic-heading">'
            f'<span>{_h(label)}</span>'
            f'<strong>{share}</strong>'
            '</div>'
            '<span class="candidate-topic-track" aria-hidden="true">'
            f'<span class="candidate-topic-bar" style="--topic-share:{topic["share"]}"></span>'
            '</span>'
            f'<span class="candidate-chart-tooltip candidate-topic-tooltip" id="{tooltip_id}" role="tooltip">'
            f'<strong>{_h(label)}</strong>'
            f'<span>Part du profil : {share}</span>'
            f'<span>Associations : {_number(topic["count"])}</span>'
            f'<span>Période : {period_label}</span>'
            '</span>'
            '</li>'
        )

    return '<ul class="candidate-topic-list">' + "".join(rows) + '</ul>'

def _candidate_status_label_fr(
    status: str,
    *,
    reference_candidate: bool = False,
) -> str:
    """Return a neutral display label for an active candidacy status."""

    # Preserve the frozen Marine reference presentation.
    if reference_candidate and status == "declared":
        return "DÉCLARÉE"

    labels = {
        "declared": "CANDIDATURE DÉCLARÉE",
        "party_selected": "CANDIDATURE SÉLECTIONNÉE PAR UN PARTI",
        "primary_contender": "CANDIDATURE EN SÉLECTION",
        "active_potential": "CANDIDATURE POTENTIELLE",
        "conditional": "CANDIDATURE CONDITIONNELLE",
    }

    try:
        return labels[status]
    except KeyError as exc:
        raise CandidateReferenceError(
            f"unsupported active candidacy status: {status!r}"
        ) from exc


def _archived_candidate_status_label_fr(status: str) -> str:
    """Label retained dossiers without treating hidden statuses as active."""

    labels = {
        "ruled_out": "DOSSIER ARCHIVÉ · CANDIDATURE ÉCARTÉE",
        "withdrawn": "DOSSIER ARCHIVÉ · CANDIDATURE RETIRÉE",
        "primary_eliminated": "DOSSIER ARCHIVÉ · ÉLIMINATION EN PRIMAIRE",
        "historical_poll_only": "DOSSIER ARCHIVÉ · SONDAGES HISTORIQUES UNIQUEMENT",
    }
    try:
        return labels[status]
    except KeyError as exc:
        raise CandidateReferenceError(
            f"unsupported archived candidacy status: {status!r}"
        ) from exc


def _candidate_initials(candidate_name: str) -> str:
    parts = [
        part
        for part in candidate_name.replace("-", " ").split()
        if part
    ]

    return "".join(
        part[0]
        for part in parts[:2]
    ).upper()


def _candidate_portrait_html(
    candidate: dict[str, Any],
) -> str:
    """Render the projected portrait or a safe initials fallback."""

    candidate_name = candidate["candidate_name"]
    portrait_path = candidate.get("portrait_path")

    if portrait_path:
        return (
            '<img class="candidate-portrait" '
            f'src="{_h(portrait_path)}" '
            f'alt="Portrait illustré de {_h(candidate_name)}" '
            'width="160" height="160">'
        )

    return (
        '<div class="candidate-portrait candidate-portrait-fallback" '
        'role="img" '
        f'aria-label="Portrait non disponible pour {_h(candidate_name)}">'
        '<span aria-hidden="true">'
        f'{_h(_candidate_initials(candidate_name))}'
        '</span>'
        '</div>'
    )


def _candidate_empty_state(
    title: str,
    detail: str,
) -> str:
    return (
        '<div class="candidate-empty-state">'
        f'<strong>{_h(title)}</strong>'
        f'<span>{_h(detail)}</span>'
        '</div>'
    )


def _candidate_related_portrait_html(
    candidate: dict[str, Any],
) -> str:
    candidate_name = candidate["candidate_name"]
    portrait_path = candidate.get("portrait_path")

    if portrait_path:
        return (
            '<span class="candidate-related-portrait">'
            '<img '
            f'src="{_h(portrait_path)}" '
            f'alt="Portrait illustré de {_h(candidate_name)}" '
            'width="52" height="52">'
            '</span>'
        )

    return (
        '<span class="candidate-related-portrait '
        'candidate-related-portrait-fallback" '
        'role="img" '
        f'aria-label="Portrait non disponible pour {_h(candidate_name)}">'
        '<span aria-hidden="true">'
        f'{_h(_candidate_initials(candidate_name))}'
        '</span>'
        '</span>'
    )


def _render_related_candidates(
    candidates: list[dict[str, Any]],
    current_status: str,
) -> str:
    if not candidates:
        return ""

    title = (
        "AUTRES CANDIDATURES DÉCLARÉES"
        if current_status == "declared"
        else "CANDIDATURES DÉCLARÉES"
    )

    cards: list[str] = []

    for candidate in candidates:
        cards.append(
            '<a class="candidate-related-card" '
            f'href="{_h(candidate["routes"]["fr"])}">'
            f'{_candidate_related_portrait_html(candidate)}'
            '<span class="candidate-related-copy">'
            '<span class="candidate-related-name">'
            f'{_h(candidate["candidate_name"])}'
            '</span>'
            '</span>'
            '<span class="candidate-related-open">'
            'OUVRIR LE PROFIL →'
            '</span>'
            '</a>'
        )

    return (
        '<section class="candidate-section candidate-related" '
        'id="related-candidates" '
        'aria-labelledby="related-candidates-title">'
        '<div class="candidate-related-panel-head">'
        '<div>'
        '<div class="candidate-related-eyebrow">'
        'POURSUIVRE L’EXPLORATION'
        '</div>'
        '<h2 id="related-candidates-title">'
        f'{title}'
        '</h2>'
        '</div>'
        '</div>'
        '<div class="candidate-related-grid">'
        f'{"".join(cards)}'
        '</div>'
        '<div class="candidate-related-footer">'
        '<a class="candidate-related-all" '
        'href="/candidates/">'
        'VOIR TOUS LES CANDIDATS →'
        '</a>'
        '</div>'
        '</section>'
    )


def _render_candidate_structure_html(
    payload: dict[str, Any], hud_metrics: dict[str, int] | None = None
) -> bytes:
    if hud_metrics is None:
        hud_metrics = derive_hud_metrics(load_sources(ROOT))
    """Render the fixed French reference page from the validated projection."""

    validate_projection(payload)
    candidate = payload["candidate"]
    dossier = payload["dossier"]
    current_poll = payload["polling"]["current"]
    media = payload["media"]

    attention = payload["attention"]

    candidate_name = candidate["candidate_name"]

    attention_state = attention["evidence_state"]

    if attention_state == "observed":
        attention_available = True

        attention_definition = (
            "Pages vues de l’article Wikipédia en français. "
            "Ce signal ne mesure pas le soutien."
        )

        attention_summary_body = (
            '<div class="candidate-stat-grid is-large">'
            f'<div><strong>{_number(attention["latest_7_views"])}</strong>'
            '<span>7 derniers jours</span></div>'
            f'<div><strong>{_number(attention["latest_28_views"])}</strong>'
            '<span>28 derniers jours</span></div>'
            f'<div><strong>{_number(attention["latest_7_peak_views"])}</strong>'
            '<span>pic sur 7 jours</span></div>'
            f'<div><strong>{_number(attention["period_peak_views"])}</strong>'
            '<span>pic de période</span></div>'
            '</div>'
            + _source_link(
                attention["wikipedia_article"]["url"],
                "Ouvrir l’article Wikipédia ↗",
            )
        )

        attention_history_meta = (
            f'{len(attention["daily_series"])} jours'
        )

        attention_history_body = (
            '<div class="candidate-chart" '
            'data-chart="attention-history" '
            'role="img" '
            'aria-label="Pages vues quotidiennes de l’article '
            f'Wikipédia de {_h(candidate_name)}">'
            '<p class="candidate-chart-fallback">'
            f'Historique du '
            f'{_fr_date(attention["daily_series"][0]["date"])} '
            f'au {_fr_date(attention["daily_series"][-1]["date"])}.'
            '</p>'
            '</div>'
        )

    elif attention_state == "unavailable_no_personal_article":
        attention_available = False

        attention_definition = (
            "Aucun article Wikipédia en français dédié n’est "
            "disponible pour cette candidature dans le suivi publié. "
            "Aucune métrique de pages vues n’est donc affichée."
        )

        attention_summary_body = _candidate_empty_state(
            "Attention Wikipédia indisponible",
            (
                "Aucun article Wikipédia en français dédié n’est "
                "disponible pour cette candidature dans le suivi "
                "publié. Les métriques de pages vues ne sont donc "
                "pas calculées."
            ),
        )

        attention_history_meta = "aucune série"

        attention_history_body = _candidate_empty_state(
            "Historique indisponible",
            (
                "Aucune série de pages vues n’est publiée sans "
                "article Wikipédia en français dédié."
            ),
        )

    else:
        raise CandidateReferenceError(
            "unsupported Wikipedia attention evidence state: "
            f"{attention_state!r}"
        )

    reference_candidate = candidate["candidate_id"] == CANDIDATE_ID

    archived = is_archived_candidacy_status(candidate["status"])
    if archived:
        status_label = _archived_candidate_status_label_fr(candidate["status"])
    else:
        status_label = _candidate_status_label_fr(
            candidate["status"],
            reference_candidate=reference_candidate,
        )

    portrait_html = _candidate_portrait_html(candidate)

    hypothesis_count = current_poll.get("hypothesis_count")

    if reference_candidate and hypothesis_count == 5:
        poll_tested_phrase = "les cinq hypothèses testées"
    elif hypothesis_count == 1:
        poll_tested_phrase = "l’hypothèse testée"
    elif isinstance(hypothesis_count, int):
        poll_tested_phrase = (
            f"les {_number(hypothesis_count)} hypothèses testées"
        )
    else:
        poll_tested_phrase = "les hypothèses testées"

    if reference_candidate:
        agenda_definition = (
            "Thèmes associés à Marine Le Pen dans la couverture suivie. "
            "Ils décrivent la composition de la couverture médiatique, "
            "pas les priorités ou positions de la candidate."
        )

        scrutiny_by_copy = (
            "affirmation attribuée à Marine Le Pen"
        )

        scrutiny_about_copy = (
            "Marine Le Pen est mentionnée ; l’affirmation est "
            "attribuée à une autre personne"
        )

        candidacy_copy = (
            "Cette source documente l’annonce publique de candidature "
            "enregistrée par France 2027 Signal Lab."
        )

        events_definition = (
            "Événements de campagne publiés associés à Marine Le Pen."
        )

    else:
        agenda_definition = (
            "Thèmes associés à cette candidature dans la couverture "
            "suivie. Ils décrivent la composition de la couverture "
            "médiatique, pas les priorités ou positions de la personne "
            "suivie."
        )

        scrutiny_by_copy = (
            "affirmation enregistrée comme attribuée à cette candidature"
        )

        scrutiny_about_copy = (
            "cette candidature est mentionnée ; l’affirmation est "
            "attribuée à une autre personne"
        )

        candidacy_copy = (
            "Cette source documente le statut de candidature enregistré "
            "par France 2027 Signal Lab."
        )

        events_definition = (
            "Événements de campagne publiés associés à cette candidature."
        )
    if archived:
        candidacy_copy = (
            "Ce dossier est conservé comme archive. Cette source documente "
            "le statut inactif enregistré par France 2027 Signal Lab."
        )

    poll_reported = (
        current_poll["evidence_state"] == "reported"
    )

    if poll_reported:
        poll_range = (
            f'{_number(current_poll["range_min"])}–'
            f'{_number(current_poll["range_max"])}%'
        )
        poll_hypotheses = _hypothesis_text(
            current_poll["hypothesis_count"]
        )
        poll_headline = f"{poll_range} · {poll_hypotheses}"

        poll_metric_meta = (
            f'{_h(current_poll["pollster"])} · terrain du '
            f'{_fr_date(current_poll["fieldwork_start"])} au '
            f'{_fr_date(current_poll["fieldwork_end"])}'
        )

        current_source_key = json.dumps(
            _poll_history_wave_key(current_poll), ensure_ascii=False, separators=(",", ":")
        )
        current_poll_body = (
            '<div class="candidate-poll-readout">'
            f'<strong>{poll_range}</strong>'
            f'<span>{poll_hypotheses}</span>'
            '</div>'
            '<p>Fourchette des scores publiés pour '
            f'{_h(candidate_name)} dans {poll_tested_phrase} '
            'lors de la dernière vague. France 2027 Signal Lab '
            'n’en calcule pas de moyenne.</p>'
            '<dl class="candidate-compact-facts">'
            f'<div><dt>Institut</dt><dd>'
            f'{_h(current_poll["pollster"])}</dd></div>'
            f'<div><dt>Échantillon</dt><dd>'
            f'{_number(current_poll["sample_size"])}</dd></div>'
            f'<div><dt>Terrain</dt><dd>'
            f'{_fr_date(current_poll["fieldwork_start"])} — '
            f'{_fr_date(current_poll["fieldwork_end"])}</dd></div>'
            '</dl>'
            + _source_link(
                public_source(current_poll["source_urls"][0], current_source_key),
                "Voir la source du sondage ↗",
            )
        )

    else:
        poll_range = "—"
        poll_hypotheses = (
            "aucune observation dans la dernière vague"
        )
        poll_headline = "NON OBSERVÉ"

        poll_metric_meta = (
            "aucune observation dans la dernière vague"
        )

        current_poll_body = _candidate_empty_state(
            "Non observé dans la dernière vague",
            (
                "Aucun score n’est publié pour cette candidature "
                "dans la dernière vague de référence. "
                "Les observations historiques restent disponibles "
                "lorsqu’elles existent."
            ),
        )

    media_summary = media["summary"]
    dossier_media = dossier["media_pulse"]

    media_reported = (
        media_summary["evidence_state"] == "reported"
    )

    if media_reported:
        dossier_media_share = _percent(
            dossier_media["share"]
        )

        dossier_media_records = _number(
            dossier_media["record_count"]
        )

        dossier_media_publishers = _number(
            dossier_media["publisher_count"]
        )

        dossier_media_articles_meta = (
            f'articles · '
            f'{_number(dossier_media["active_day_count"])} jours actifs'
        )

        dossier_media_publishers_meta = (
            "sur la fenêtre courante de 7 jours"
        )

        media_summary_body = (
            '<div class="candidate-media-readout">'
            f'<strong>{_percent(media_summary["share"])}</strong>'
            '<span>PART DE LA COUVERTURE ÉLECTION + CAMPAGNE</span>'
            '</div>'
            f'<p>Part des articles associés à {_h(candidate_name)} '
            'dans les périmètres « élection » et « campagne ».</p>'
            '<div class="candidate-stat-grid">'
            f'<div><strong>{_number(media_summary["record_count"])}</strong>'
            '<span>articles</span></div>'
            f'<div><strong>{_number(media_summary["publisher_count"])}</strong>'
            '<span>éditeurs</span></div>'
            f'<div><strong>{_number(media_summary["story_cluster_count"])}</strong>'
            '<span>groupes narratifs</span></div>'
            f'<div><strong>{_number(media_summary["active_day_count"])}</strong>'
            '<span>jours actifs</span></div>'
            '</div>'
        )

        media_structure_body = (
            '<div class="candidate-media-structure">'
            '<section class="candidate-media-structure-module '
            'candidate-media-scope-module">'
            '<h4>PÉRIMÈTRE</h4>'
            '<div class="candidate-media-scope-grid">'
            '<div class="candidate-media-scope-item '
            'candidate-media-scope-election">'
            '<div class="candidate-media-scope-head">'
            '<span>ÉLECTION</span>'
            f'<strong>{_percent(media_summary["scope_shares"]["election"])}</strong>'
            '</div>'
            '<span class="candidate-media-scope-meta">'
            f'{_number(media_summary["scope_counts"]["election"])} articles'
            '</span>'
            '<span class="candidate-media-structure-track" aria-hidden="true">'
            '<span style="--structure-share:'
            f'{media_summary["scope_shares"]["election"]}'
            '"></span>'
            '</span>'
            '</div>'
            '<div class="candidate-media-scope-item '
            'candidate-media-scope-campaign">'
            '<div class="candidate-media-scope-head">'
            '<span>CAMPAGNE</span>'
            f'<strong>{_percent(media_summary["scope_shares"]["campaign"])}</strong>'
            '</div>'
            '<span class="candidate-media-scope-meta">'
            f'{_number(media_summary["scope_counts"]["campaign"])} articles'
            '</span>'
            '<span class="candidate-media-structure-track" aria-hidden="true">'
            '<span style="--structure-share:'
            f'{media_summary["scope_shares"]["campaign"]}'
            '"></span>'
            '</span>'
            '</div>'
            '</div>'
            '</section>'
            '<div class="candidate-media-structure-lower">'
            '<section class="candidate-media-structure-module">'
            '<h4>PLACEMENT DE LA MENTION</h4>'
            '<div class="candidate-media-mention-grid">'
            '<div><span>Dans le titre</span>'
            f'<strong>{_number(media_summary["headline_match_count"])}</strong>'
            '</div>'
            '<div><span>Résumé uniquement</span>'
            f'<strong>{_number(media_summary["summary_only_match_count"])}</strong>'
            '</div>'
            '</div>'
            '</section>'
            '<section class="candidate-media-structure-module '
            'candidate-media-concentration">'
            '<h4>PREMIER ÉDITEUR</h4>'
            '<div class="candidate-media-leading-publisher '
            'candidate-media-leading-publisher-only">'
            f'<strong>{_h(media_summary["concentration"]["leading_publisher"])}</strong>'
            '</div>'
            '</section>'
            '</div>'
            '</div>'
        )

    else:
        dossier_media_share = "NON OBSERVÉ"
        dossier_media_records = "—"
        dossier_media_publishers = "—"

        dossier_media_articles_meta = (
            "non observé dans la fenêtre courante"
        )

        dossier_media_publishers_meta = (
            "non observé dans la fenêtre courante"
        )

        media_summary_body = _candidate_empty_state(
            "Non observé dans la fenêtre courante",
            (
                "Aucun article associé à cette candidature n’est "
                "disponible dans la fenêtre courante."
            ),
        )

        media_structure_body = _candidate_empty_state(
            "Structure de couverture indisponible",
            (
                "La structure de couverture nécessite au moins un "
                "article associé dans la fenêtre courante."
            ),
        )

    change_items = []
    for item in payload["now"]["recent_changes"]:
        change_items.append(
            '<article class="candidate-ledger-item">'
            f'<div class="candidate-kicker">{_h(CATEGORY_LABELS_FR.get(item["category"], item["category"].replace("_", " ").upper()))}</div>'
            f'<h4>{_h(item["headline"])}</h4>'
            '<div class="candidate-meta">'
            f'<time datetime="{_h(item["trusted_change_at"])}">{_fr_date(item["trusted_change_at"])}</time>'
            f'{_source_link(item["source"]["url"], item["source"]["name"] + " ↗")}'
            "</div></article>"
        )

    runoff_matchups = payload["polling"]["tested_runoffs"]

    runoff_visible_count = sum(
        len(matchup["observations"]) for matchup in runoff_matchups
    )
    runoff_opponent_count = len(runoff_matchups)

    runoff_header_meta = (
        f'{_number(runoff_opponent_count)} adversaire'
        f'{"s" if runoff_opponent_count != 1 else ""}'
        f' · {_number(runoff_visible_count)} observation'
        f'{"s" if runoff_visible_count != 1 else ""} affichée'
        f'{"s" if runoff_visible_count != 1 else ""}'
    )

    runoff_groups = []

    for matchup in runoff_matchups:
        observations = matchup["observations"]
        visible_count = len(observations)
        total_count = matchup["observation_count"]

        if total_count > visible_count:
            group_meta = (
                f'{_number(total_count)} tests au total · '
                f'{_number(visible_count)} plus récents affichés'
            )
        else:
            group_meta = (
                f'{_number(total_count)} test'
                f'{"s" if total_count != 1 else ""} au total'
            )

        observation_cards = []

        for observation in observations:
            candidate_score = observation["candidate_score"]
            opponent_score = observation["opponent_score"]

            observation_cards.append(
                '<article class="candidate-runoff-card">'
                '<div class="candidate-runoff-card-head">'
                f'<strong>{_h(observation["pollster"])}</strong>'
                f'<span>{_fr_date(observation["fieldwork_start"])}'
                f' — {_fr_date(observation["fieldwork_end"])}</span>'
                '</div>'
                f'<div class="candidate-runoff-sample">Échantillon : '
                f'{_number(observation["sample_size"])}</div>'
                '<div class="candidate-runoff-split" '
                f'aria-label="{_h(candidate["candidate_name"])} '
                f'{_number(candidate_score)} %, '
                f'{_h(matchup["opponent"])} '
                f'{_number(opponent_score)} %">'
                f'<span class="candidate-runoff-score candidate-runoff-score-candidate">'
                f'{_number(candidate_score)}%</span>'
                '<span class="candidate-runoff-track" '
                f'style="--candidate-share:{candidate_score}%;" '
                'aria-hidden="true"></span>'
                f'<span class="candidate-runoff-score candidate-runoff-score-opponent">'
                f'{_number(opponent_score)}%</span>'
                '</div>'
                f'{_source_link(public_source(observation["source_url"], observation["event_id"]))}'
                '</article>'
            )

        opponent_portrait = matchup.get("opponent_portrait_path")
        opponent_initials = _candidate_initials(matchup["opponent"])

        if opponent_portrait:
            opponent_portrait_html = (
                '<span class="candidate-runoff-opponent-portrait" aria-hidden="true">'
                f'<span>{_h(opponent_initials)}</span>'
                f'<img src="{_h(opponent_portrait)}" alt="" '
                'loading="lazy" decoding="async" onerror="this.remove()">'
                '</span>'
            )
        else:
            opponent_portrait_html = (
                '<span class="candidate-runoff-opponent-portrait" aria-hidden="true">'
                f'<span>{_h(opponent_initials)}</span>'
                '</span>'
            )

        runoff_groups.append(
            '<section class="candidate-runoff-group" '
            f'data-opponent-id="{_h(matchup["opponent_id"])}">'
            '<div class="candidate-runoff-group-head">'
            f'{opponent_portrait_html}'
            '<div class="candidate-runoff-group-copy">'
            f'<h4>{_h(matchup["opponent"])}</h4>'
            f'<span>{_h(group_meta)}</span>'
            '</div>'
            '</div>'
            '<div class="candidate-runoff-side-labels" aria-hidden="true">'
            f'<span>{_h(candidate["candidate_name"])}</span>'
            f'<span>{_h(matchup["opponent"])}</span>'
            '</div>'
            f'<div class="candidate-runoff-card-grid">{"".join(observation_cards)}</div>'
            '</section>'
        )

    runoff_groups_html = (
        "".join(runoff_groups)
        if runoff_groups
        else _candidate_empty_state(
            "Aucun duel de second tour observé",
            (
                "Aucune configuration de second tour associée à cette "
                "candidature n’est publiée dans le corpus suivi."
            ),
        )
    )

    publisher_items = [
        '<div class="candidate-ranked-copy">'
        f'<strong>{_h(item["publisher"])}</strong>'
        f'<span>{_number(item["record_count"])} articles · {_percent(item["share"])}</span>'
        '</div><span class="candidate-ranked-bar" aria-hidden="true">'
        f'<span style="--rank-share:{item["share"]}"></span></span>'
        for item in media["top_publishers"]
    ]
    cluster_items = [
        '<div class="candidate-cluster-copy">'
        f'<strong>{_h(item["label"])}</strong>'
        f'<span>{_number(item["record_count"])} articles · {_number(item["publisher_count"])} éditeurs</span>'
        "</div>"
        for item in media["top_story_clusters"]
    ]
    def render_coverage_item(item: dict[str, Any]) -> str:
        return (
            '<article class="candidate-coverage-item">'
            f'<div class="candidate-kicker">{_h(SCOPE_LABELS_FR.get(item["coverage_scope"], item["coverage_scope"].upper()))} · {_h(item["publisher"])}</div>'
            f'<h4><a href="{_h(item["url"])}" target="_blank" rel="noopener noreferrer">{_h(item["headline"])}</a></h4>'
            f'<time datetime="{_h(item["published_at"])}">{_fr_date(item["published_at"])}</time>'
            "</article>"
        )

    coverage_items = [render_coverage_item(item) for item in media["latest_coverage"]]
    publisher_list_html = (
        '<ol class="candidate-ranked-list">'
        + "".join(
            f'<li>{item}</li>'
            for item in publisher_items
        )
        + '</ol>'
        if publisher_items
        else _candidate_empty_state(
            "Aucun éditeur observé",
            (
                "Aucun éditeur n’est disponible sans article associé "
                "dans la fenêtre courante."
            ),
        )
    )

    cluster_list_html = (
        "".join(cluster_items)
        if cluster_items
        else _candidate_empty_state(
            "Aucun groupe narratif observé",
            (
                "Aucun groupe narratif n’est disponible sans article "
                "associé dans la fenêtre courante."
            ),
        )
    )

    coverage_list_html = (
        "".join(coverage_items)
        if coverage_items
        else _candidate_empty_state(
            "Aucune couverture récente",
            (
                "Aucun article récent associé n’est disponible dans "
                "la fenêtre courante."
            ),
        )
    )

    actualite_coverage_items = [
        render_coverage_item(item)
        for item in payload["now"]["latest_news"]
    ]
    actualite_article_count = len(actualite_coverage_items)
    actualite_article_label = (
        f"{actualite_article_count} article"
        + ("" if actualite_article_count == 1 else "s")
    )
    actualite_coverage_html = (
        '<ol class="candidate-evidence-list">'
        + "".join(f"<li>{item}</li>" for item in actualite_coverage_items)
        + "</ol>"
        if actualite_coverage_items
        else '<div class="candidate-empty-state"><strong>Aucun article publié</strong><span>Les derniers articles associés à la candidate apparaîtront ici.</span></div>'
    )

    review_items = []
    for review in payload["accountability"]["reviews"]:
        relationship_label = "PAR" if review["relationship"] == "by" else "À PROPOS"
        review_items.append(
            '<article class="candidate-review-item">'
            f'<div class="candidate-review-tag is-{_h(review["relationship"])}">{relationship_label}</div>'
            f'<h4>{_h(review["claim_text"])}</h4>'
            f'<p class="candidate-review-rating">{_h(review["rating"])}</p>'
            '<div class="candidate-meta">'
            f'<span>{_h(review["publisher_name"])}</span>'
            f'<time datetime="{_h(review["review_date"])}">{_fr_date(review["review_date"])}</time>'
            f'{_source_link(review["review_url"])}'
            "</div></article>"
        )

    scrutiny_reviews_html = (
        '<ol class="candidate-evidence-list">'
        + "".join(
            f"<li>{item}</li>"
            for item in review_items
        )
        + "</ol>"
        if review_items
        else _candidate_empty_state(
            "Aucune vérification associée",
            (
                "Aucune vérification publiée n’est associée à cette "
                "candidature dans le corpus suivi."
            ),
        )
    )

    def render_event(event: dict[str, Any]) -> str:
        place = " · ".join(
            part for part in (event.get("location_name"), event.get("locality")) if part
        )
        source = event.get("source")
        return (
            '<article class="candidate-event-item">'
            f'<time datetime="{_h(event["scheduled_start"])}">{_fr_date(event["scheduled_start"])}</time>'
            f'<div><div class="candidate-kicker">{_h(EVENT_TYPE_LABELS_FR.get(event["event_type"], event["event_type"].replace("_", " ").upper()))}</div>'
            f'<h4>{_h(event["title"])}</h4>'
            f'<p>{_h(place or event.get("organization") or "Lieu non publié")}</p></div>'
            + (_source_link(source["url"], source["publisher"] + " ↗") if source else "")
            + "</article>"
        )

    actualite_upcoming_events = payload["events"]["upcoming"][:5]
    actualite_recent_events = payload["events"]["recent"][
        : 5 - len(actualite_upcoming_events)
    ]
    actualite_events = actualite_upcoming_events + actualite_recent_events
    actualite_event_meta_parts = []
    if actualite_upcoming_events:
        actualite_event_meta_parts.append(f"{len(actualite_upcoming_events)} à venir")
    if actualite_recent_events:
        recent_count = len(actualite_recent_events)
        actualite_event_meta_parts.append(
            f"{recent_count} récent" + ("" if recent_count == 1 else "s")
        )
    actualite_event_meta = " · ".join(actualite_event_meta_parts)
    actualite_events_html = (
        '<div class="candidate-actualite-event-feed">'
        + "".join(render_event(item) for item in actualite_events)
        + "</div>"
        if actualite_events
        else '<div class="candidate-empty-state"><strong>Aucun événement publié</strong><span>Les événements vérifiés apparaîtront ici dès qu’ils seront disponibles.</span></div>'
    )
    upcoming_html = "".join(render_event(item) for item in payload["events"]["upcoming"])
    recent_html = "".join(render_event(item) for item in payload["events"]["recent"])
    if not upcoming_html:
        upcoming_html = '<div class="candidate-empty-state"><strong>Aucun événement à venir vérifié</strong><span>Les événements apparaîtront ici dès publication d’une source admissible.</span></div>'
    if not recent_html:
        recent_html = '<div class="candidate-empty-state"><strong>Aucun événement récent</strong><span>Aucune activité récente n’est disponible dans l’archive publiée.</span></div>'

    evidence = payload["accountability"]["candidacy_evidence"]
    agenda_current = payload["agenda"]["current"]
    agenda_cumulative = payload["agenda"]["since_tracking"]
    agenda_current_topic_order = _topic_ids_by_displayed_share(
        agenda_current
    )
    agenda_cumulative_topic_order = _topic_ids_by_displayed_share(
        agenda_cumulative
    )
    agenda_current_period = _agenda_count_label(
        agenda_current["day_count"], "dernier jour", "derniers jours"
    )
    agenda_current_topics = (
        _render_topic_profile(
            agenda_current,
            agenda_current_topic_order,
            agenda_current_period,
            "current",
        )
        if agenda_current["association_count"]
        else _candidate_empty_state(
            "Aucune activité thématique observée",
            (
                "Aucune association thématique n’est observée pour cette "
                "candidature dans la fenêtre courante."
            ),
        )
    )
    agenda_cumulative_topics = (
        _render_topic_profile(
            agenda_cumulative,
            agenda_cumulative_topic_order,
            "depuis le début du suivi",
            "cumulative",
        )
        if agenda_cumulative["association_count"]
        else _candidate_empty_state(
            "Aucune activité thématique observée",
            (
                "Aucune association thématique n’est observée pour cette "
                "candidature depuis le début du suivi publié."
            ),
        )
    )
    agenda_current_meta = (
        _agenda_count_label(
            agenda_current["association_count"], "association", "associations"
        )
        + " · "
        + _agenda_count_label(agenda_current["day_count"], "jour", "jours")
    )
    agenda_cumulative_meta = (
        _agenda_count_label(
            agenda_cumulative["association_count"], "association", "associations"
        )
        + " · "
        + _agenda_count_label(agenda_cumulative["day_count"], "jour", "jours")
        + " · "
        + agenda_cumulative["period_start"]
        + " → "
        + agenda_cumulative["period_end"]
    )
    poll_history = payload["polling"]["first_round_history"]
    chart_has_reviewed_source = any(
        public_source(url, point["package_key"]) != url
        for point in poll_history.get("observations", [])
        for url in point["source_urls"]
    )
    citation_script = (
        '<script src="/assets/public-poll-citations.js" defer></script>\n  '
        if chart_has_reviewed_source else ""
    )
    poll_history_body = (
        '<div class="candidate-chart candidate-poll-history-chart" '
        'data-chart="poll-history" role="group" '
        f'aria-label="Historique des scores publiés au premier tour de {_h(candidate_name)}">'
        '<p class="candidate-chart-fallback">Du '
        f'{_fr_date(poll_history["period_start"])} au '
        f'{_fr_date(poll_history["period_end"])}. '
        'Activez JavaScript pour la visualisation interactive.</p></div>'
        if poll_history["observation_count"]
        else _candidate_empty_state(
            "Aucun historique de premier tour observé",
            (
                "Aucune observation de premier tour associée à cette "
                "candidature n’est publiée dans le corpus suivi."
            ),
        )
    )
    agenda_history_body = (
        '<div class="candidate-chart candidate-agenda-history-chart" '
        'data-chart="agenda-history" role="group" '
        f'aria-label="Évolution quotidienne des thèmes associés à {_h(candidate_name)}">'
        '<p class="candidate-chart-fallback">Série quotidienne du '
        f'{_fr_date(agenda_cumulative["period_start"])} au '
        f'{_fr_date(agenda_cumulative["period_end"])}.</p></div>'
        if agenda_cumulative["association_count"]
        else _candidate_empty_state(
            "Historique thématique indisponible",
            (
                "Aucune série thématique n’est affichée sans association "
                "observée depuis le début du suivi publié."
            ),
        )
    )
    related_candidates_section = _render_related_candidates(
        payload["related_candidates"],
        candidate["status"],
    )
    from candidate_hub import render_candidate_hud

    candidate_hud = render_candidate_hud("fr", hud_metrics["domains"])

    document = f'''<!doctype html>
<html lang="fr" data-page-candidate-id="{CANDIDATE_ID}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex,nofollow">
  <meta name="description" content="Dossier sourcé de Marine Le Pen pour l’élection présidentielle française de 2027 : sondages, couverture médiatique, agenda, vérifications et attention publique.">
  <meta name="theme-color" content="#050b14">
  <meta name="color-scheme" content="dark">
  <title>Marine Le Pen — France 2027 Signal Lab</title>
  <link rel="stylesheet" href="/assets/fr27-ui.css">
  <link rel="stylesheet" href="/assets/candidate-page-shell.css">
  <link rel="stylesheet" href="/assets/candidate-page.css">
  <script src="/assets/fr27-ui.js" defer></script>
  {citation_script}<script src="/assets/candidate-page.js" defer></script>
  <script src="/assets/candidate-family-hud.js" defer></script>
</head>
<body class="candidate-page">
  <main class="candidate-shell">
    <header class="candidate-masthead" aria-label="France 2027 Signal Lab">
      <a class="candidate-brand" href="/" aria-label="France 2027 Signal Lab — accueil">
        <span class="candidate-mark" aria-hidden="true"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" focusable="false"><rect x="1" y="1" width="30" height="30" rx="8" fill="#071522"/><path d="M6 16A10 10 0 0 1 16 6M26 16A10 10 0 0 1 16 26" fill="none" stroke="#268cff" stroke-width="2" stroke-linecap="round"/><path d="M10 16A6 6 0 0 1 16 10M22 16A6 6 0 0 1 16 22" fill="none" stroke="#35d5ff" stroke-width="2" stroke-linecap="round"/><circle cx="16" cy="16" r="2.5" fill="#35d5ff"/></svg></span>
        <span class="candidate-brand-copy"><strong>FRANCE 2027 <em>SIGNAL LAB</em></strong><small>Signaux sourcés de la présidentielle française.</small></span>
      </a>
      <div class="candidate-masthead-tools">
        <nav class="candidate-language" aria-label="Langue de l’interface"><a href="/candidates/marine-le-pen/" lang="fr" hreflang="fr" aria-label="Français" aria-current="page">FR</a><span aria-hidden="true">|</span><a href="/en/" lang="en" hreflang="en" aria-label="English" title="Tableau de bord anglais">EN</a></nav>
        <div class="candidate-countdown" data-countdown aria-label="Compte à rebours avant le premier tour">
          <span class="candidate-countdown-icon" aria-hidden="true"><svg viewBox="0 0 24 24" focusable="false"><rect x="4" y="6" width="16" height="14" rx="2"></rect><path d="M8 3v5M16 3v5M4 10h16"></path><path d="M8 14h2M12 14h2M16 14h1M8 17h2M12 17h2"></path></svg></span>
          <div class="candidate-countdown-copy"><strong class="candidate-countdown-value">—</strong><div class="candidate-countdown-text"><div class="candidate-countdown-line"><span class="candidate-countdown-unit">jours</span><span class="candidate-countdown-label">avant le premier tour</span></div><div class="candidate-countdown-date"><span>18 avr. 2027</span><span class="candidate-tooltip-mark" aria-hidden="true">i</span></div></div></div>
        </div>
      </div>
    </header>

    <nav class="candidate-breadcrumb" aria-label="Fil d’Ariane"><a href="/candidates/">CANDIDATS</a><span aria-hidden="true">/</span><span aria-current="page">{_h(candidate_name.upper())}</span></nav>

    <section class="candidate-dossier" aria-labelledby="candidate-name">
      {portrait_html}
      <div class="candidate-dossier-copy">
        <div class="candidate-eyebrow">DOSSIER CANDIDAT</div>
        <div class="candidate-name-row"><h1 id="candidate-name">{_h(candidate["candidate_name"])}</h1><span class="candidate-section-info-wrap candidate-name-info-wrap"><button class="candidate-section-info" type="button" aria-label="Informations sur ce dossier" aria-describedby="candidate-dossier-note">i</button><span class="candidate-section-tooltip" id="candidate-dossier-note" role="tooltip">Synthèse descriptive des données publiées par France 2027 Signal Lab. Aucune moyenne · aucune prévision · aucun conseil de vote.</span></span></div>
        <div class="candidate-status-row"><span class="candidate-status">{_h(status_label)}</span><span>Statut vérifié au {_fr_date(candidate["status_as_of"])}</span></div>
      </div>
      <dl class="candidate-dossier-metrics">
        <div><dt>DONNÉES DE SONDAGE</dt><dd>{poll_headline}</dd><small>{poll_metric_meta}</small></div>
        <div><dt>MEDIA PULSE</dt><dd>{dossier_media_share}</dd><small>part de la couverture élection + campagne, pas un indicateur de soutien</small></div>
        <div><dt>ARTICLES</dt><dd>{dossier_media_records}</dd><small>{dossier_media_articles_meta}</small></div>
        <div><dt>ÉDITEURS</dt><dd>{dossier_media_publishers}</dd><small>{dossier_media_publishers_meta}</small></div>
      </dl>
    </section>

    <nav class="candidate-local-nav" aria-label="Sections du dossier">
      <a href="#now">ACTUALITÉ</a><a href="#polling">SONDAGES</a><a href="#media">MÉDIAS</a><a href="#agenda">AGENDA</a><a href="#scrutiny">VÉRIFICATIONS</a><a href="#attention">ATTENTION</a><a href="#events">ÉVÉNEMENTS</a>
    </nav>

    <section class="candidate-section" id="now" aria-labelledby="now-title">
      <header class="candidate-section-head"><div class="candidate-section-title-row"><h2 id="now-title">ACTUALITÉ</h2><span class="candidate-section-info-wrap"><button class="candidate-section-info" type="button" aria-label="Contexte de cette section" aria-describedby="now-note">i</button><span class="candidate-section-tooltip" id="now-note" role="tooltip">Derniers articles, événements et changements sourcés.</span></span></div></header>
      <div class="candidate-now-grid">
        <article class="candidate-panel candidate-latest-news"><div class="candidate-panel-head"><h3>DERNIÈRES ACTUALITÉS</h3><span>{actualite_article_label}</span></div><div class="candidate-panel-body">{actualite_coverage_html}</div></article>
        <article class="candidate-panel candidate-actualite-events"><div class="candidate-panel-head"><h3>ÉVÉNEMENTS</h3>{f'<span>{actualite_event_meta}</span>' if actualite_event_meta else ''}</div><div class="candidate-panel-body">{actualite_events_html}</div></article>
        <article class="candidate-panel candidate-recent-changes"><div class="candidate-panel-head"><h3>CE QUI A CHANGÉ</h3><span>{len(change_items)} éléments</span></div><div class="candidate-panel-body"><div class="candidate-ledger">{"".join(change_items)}</div></div></article>
      </div>
    </section>

    <section class="candidate-section" id="polling" aria-labelledby="polling-title">
      <header class="candidate-section-head"><div class="candidate-section-title-row"><h2 id="polling-title">SONDAGES</h2><span class="candidate-section-info-wrap"><button class="candidate-section-info" type="button" aria-label="Contexte de cette section" aria-describedby="polling-note">i</button><span class="candidate-section-tooltip" id="polling-note" role="tooltip">Scores publiés par hypothèse. Aucune moyenne, aucun lissage ni interpolation.</span></span></div></header>
      <div class="candidate-polling-grid">
        <article class="candidate-panel candidate-current-poll"><div class="candidate-panel-head"><h3>DERNIÈRE VAGUE</h3></div><div class="candidate-panel-body">{current_poll_body}</div></article>
        <article class="candidate-panel candidate-chart-panel candidate-poll-history-panel"><div class="candidate-panel-head"><div class="candidate-panel-title-row"><h3>HISTORIQUE DES SONDAGES · 1ER TOUR</h3><span class="candidate-section-info-wrap candidate-panel-info-wrap"><button class="candidate-section-info" type="button" aria-label="Informations sur l’historique des sondages du premier tour" aria-describedby="poll-history-note">i</button><span class="candidate-section-tooltip" id="poll-history-note" role="tooltip">Chaque marque représente une observation de sondage de premier tour regroupée par institut, dates de terrain et taille d’échantillon. Un point indique le score exact de l’hypothèse sélectionnée lorsqu’il existe. Une barre verticale indique la fourchette publiée entre hypothèses. La position horizontale suit la date de fin de terrain. Aucune moyenne, aucun lissage ni interpolation.</span></span></div><span>{_number(poll_history["observation_count"])} observations</span></div><div class="candidate-panel-body">{poll_history_body}</div></article>
      </div>
      <article class="candidate-panel candidate-runoff-panel"><div class="candidate-panel-head candidate-runoff-panel-head"><div class="candidate-panel-title-row"><h3>DUELS DE SECOND TOUR TESTÉS</h3><span class="candidate-section-info-wrap candidate-panel-info-wrap"><button class="candidate-section-info" type="button" aria-label="Informations sur les duels de second tour testés" aria-describedby="runoff-history-note">i</button><span class="candidate-section-tooltip" id="runoff-history-note" role="tooltip">Pour chaque duel, France 2027 Signal Lab affiche au maximum les trois observations les plus récentes, classées par fin de terrain. Les observations plus anciennes restent dans le corpus source. Aucune moyenne ni interpolation n’est calculée.</span></span></div><span>{runoff_header_meta}</span></div><div class="candidate-panel-body candidate-runoff-groups">{runoff_groups_html}</div></article>
    </section>

    <section class="candidate-section" id="media" aria-labelledby="media-title">
      <header class="candidate-section-head"><div class="candidate-section-title-row"><h2 id="media-title">MEDIA PULSE &amp; COUVERTURE</h2><span class="candidate-section-info-wrap"><button class="candidate-section-info" type="button" aria-label="Contexte de cette section" aria-describedby="media-note">i</button><span class="candidate-section-tooltip" id="media-note" role="tooltip">Visibilité dans la couverture suivie : volume, éditeurs, composition et concentration.</span></span></div></header>
      <div class="candidate-media-grid">
        <article class="candidate-panel candidate-media-summary"><div class="candidate-panel-head"><div class="candidate-panel-title-row"><h3>MEDIA PULSE</h3><span class="candidate-section-info-wrap candidate-panel-info-wrap"><button class="candidate-section-info" type="button" aria-label="Définition de Media Pulse" aria-describedby="media-pulse-note">i</button><span class="candidate-section-tooltip" id="media-pulse-note" role="tooltip">Media Pulse mesure la part des articles associés à {_h(candidate_name)} dans les périmètres « élection » et « campagne ». Il ne mesure ni soutien, ni approbation, ni sentiment, ni intention de vote.</span></span></div><span>7 derniers jours publiés</span></div><div class="candidate-panel-body">{media_summary_body}</div></article>
        <article class="candidate-panel candidate-chart-panel candidate-media-history-panel"><div class="candidate-panel-head"><div class="candidate-panel-title-row"><h3>TENDANCE RÉCENTE DE COUVERTURE</h3><span class="candidate-section-info-wrap candidate-panel-info-wrap"><button class="candidate-section-info" type="button" aria-label="Informations sur la tendance récente de couverture" aria-describedby="media-history-note">i</button><span class="candidate-section-tooltip" id="media-history-note" role="tooltip">Part quotidienne des articles du périmètre « élection + campagne » associés à {_h(candidate_name)}. La série couvre 29 jours UTC complets et ne mesure ni soutien, ni approbation, ni sentiment, ni intention de vote.</span></span></div><span>29 jours complets · UTC</span></div><div class="candidate-panel-body"><div class="candidate-chart candidate-media-history-chart" data-chart="media-history" role="group" aria-label="Historique récent de la part quotidienne de couverture de {_h(candidate_name)}"><p class="candidate-chart-fallback">Historique publié du {_fr_date(media["recent_history"][0]["date"])} au {_fr_date(media["recent_history"][-1]["date"])}.</p></div></div></article>
        <article class="candidate-panel candidate-media-structure-panel"><div class="candidate-panel-head"><h3>STRUCTURE DE LA COUVERTURE</h3></div><div class="candidate-panel-body">{media_structure_body}</div></article>
        <article class="candidate-panel candidate-publishers-panel"><div class="candidate-panel-head"><h3>PRINCIPAUX ÉDITEURS</h3><span>{len(publisher_items)} éditeurs</span></div><div class="candidate-panel-body">{publisher_list_html}</div></article>
        <article class="candidate-panel candidate-story-clusters-panel"><div class="candidate-panel-head"><h3>PRINCIPAUX GROUPES NARRATIFS</h3><span>{len(cluster_items)} groupes</span></div><div class="candidate-panel-body candidate-scroll-feed">{cluster_list_html}</div></article>
        <article class="candidate-panel candidate-latest-coverage"><div class="candidate-panel-head"><h3>DERNIÈRE COUVERTURE</h3><span>{len(coverage_items)} articles</span></div><div class="candidate-panel-body candidate-scroll-feed">{coverage_list_html}</div></article>
      </div>
    </section>

    <section class="candidate-section" id="agenda" aria-labelledby="agenda-title">
      <header class="candidate-section-head"><div class="candidate-section-title-row"><h2 id="agenda-title">AGENDA &amp; ENJEUX</h2><span class="candidate-section-info-wrap"><button class="candidate-section-info" type="button" aria-label="Contexte de cette section" aria-describedby="agenda-note">i</button><span class="candidate-section-tooltip" id="agenda-note" role="tooltip">{_h(agenda_definition)}</span></span></div></header>
      <div class="candidate-agenda-grid">
        <article class="candidate-panel candidate-agenda-profile candidate-agenda-profile-current"><div class="candidate-panel-head"><h3>PROFIL THÉMATIQUE · 30 J</h3><span>{agenda_current_meta}</span></div><div class="candidate-panel-body">{agenda_current_topics}</div></article>
        <article class="candidate-panel candidate-agenda-profile candidate-agenda-profile-cumulative"><div class="candidate-panel-head"><h3>PROFIL THÉMATIQUE · DEPUIS LE DÉBUT</h3><span>{agenda_cumulative_meta}</span></div><div class="candidate-panel-body">{agenda_cumulative_topics}</div></article>
        <article class="candidate-panel candidate-chart-panel candidate-agenda-history-panel"><div class="candidate-panel-head"><div class="candidate-panel-title-row"><h3>ÉVOLUTION DES THÈMES</h3><span class="candidate-section-info-wrap candidate-panel-info-wrap"><button class="candidate-section-info" type="button" aria-label="Informations sur l’évolution des thèmes" aria-describedby="agenda-history-note">i</button><span class="candidate-section-tooltip" id="agenda-history-note" role="tooltip">Comptages quotidiens des associations thématiques, sans moyenne, lissage ni interpolation.</span></span></div><span>{len(payload["agenda"]["evolution_topic_ids"])} thèmes principaux</span></div><div class="candidate-panel-body">{agenda_history_body}</div></article>
      </div>
    </section>

    <section class="candidate-section" id="scrutiny" aria-labelledby="scrutiny-title">
      <header class="candidate-section-head"><div class="candidate-section-title-row"><h2 id="scrutiny-title">VÉRIFICATIONS</h2><span class="candidate-section-info-wrap"><button class="candidate-section-info" type="button" aria-label="Contexte de cette section" aria-describedby="scrutiny-note">i</button><span class="candidate-section-tooltip" id="scrutiny-note" role="tooltip">Vérifications publiées et source confirmant le statut de candidature.</span></span></div></header>
      <div class="candidate-accountability-grid">
        <article class="candidate-panel"><div class="candidate-panel-head"><h3>AFFIRMATIONS SOUS EXAMEN</h3><span>{payload["accountability"]["review_count"]} vérifications</span></div><div class="candidate-panel-body"><div class="candidate-scrutiny-key"><span><b>PAR</b> — {_h(scrutiny_by_copy)}</span><span><b>À PROPOS</b> — {_h(scrutiny_about_copy)}</span></div>{scrutiny_reviews_html}<p class="candidate-method-note">Le nombre de vérifications publiées ne mesure pas l’exactitude globale d’une personnalité politique.</p></div></article>
        <article class="candidate-panel"><div class="candidate-panel-head"><h3>STATUT DE CANDIDATURE</h3><span>{_h(status_label)}</span></div><div class="candidate-panel-body"><div class="candidate-evidence-status"><span aria-hidden="true"></span><strong>Statut confirmé</strong></div><h4>{_h(evidence["source_title"])}</h4><p>{_h(candidacy_copy)}</p><dl class="candidate-compact-facts"><div><dt>Source</dt><dd>{_h(evidence["source_publisher"])}</dd></div><div><dt>Date de la source</dt><dd>{_fr_date(evidence["source_date"])}</dd></div><div><dt>Statut vérifié au</dt><dd>{_fr_date(evidence["status_as_of"])}</dd></div></dl>{_source_link(evidence["source_url"], "Ouvrir la source ↗")}</div></article>
      </div>
    </section>

    <section class="candidate-section" id="attention" aria-labelledby="attention-title">
      <header class="candidate-section-head"><div class="candidate-section-title-row"><h2 id="attention-title">ATTENTION PUBLIQUE</h2><span class="candidate-section-info-wrap"><button class="candidate-section-info" type="button" aria-label="Contexte de cette section" aria-describedby="attention-note">i</button><span class="candidate-section-tooltip" id="attention-note" role="tooltip">{_h(attention_definition)}</span></span></div></header>
      <div class="candidate-attention-grid">
        <article class="candidate-panel"><div class="candidate-panel-head"><div class="candidate-panel-title-row"><h3>PAGES VUES WIKIPÉDIA</h3><span class="candidate-section-info-wrap candidate-panel-info-wrap"><button class="candidate-section-info" type="button" aria-label="Informations sur les pages vues Wikipédia" aria-describedby="attention-summary-note">i</button><span class="candidate-section-tooltip" id="attention-summary-note" role="tooltip">Les pages vues Wikipédia mesurent la consultation de l’article. Elles ne mesurent ni soutien, ni sentiment, ni approbation, ni intention de vote.</span></span></div><span>pages vues</span></div><div class="candidate-panel-body">{attention_summary_body}</div></article>
        <article class="candidate-panel candidate-chart-panel"><div class="candidate-panel-head"><div class="candidate-panel-title-row"><h3>HISTORIQUE DES PAGES VUES</h3><span class="candidate-section-info-wrap candidate-panel-info-wrap"><button class="candidate-section-info" type="button" aria-label="Informations sur l’historique des pages vues" aria-describedby="attention-history-note">i</button><span class="candidate-section-tooltip" id="attention-history-note" role="tooltip">Pages vues quotidiennes de l’article Wikipédia en français. Des visites répétées peuvent être incluses.</span></span></div><span>{attention_history_meta}</span></div><div class="candidate-panel-body">{attention_history_body}</div></article>
      </div>
    </section>
    <!-- candidate-public-signals -->

    <section class="candidate-section" id="events" aria-labelledby="events-title">
      <header class="candidate-section-head"><div class="candidate-section-title-row"><h2 id="events-title">ÉVÉNEMENTS</h2><span class="candidate-section-info-wrap"><button class="candidate-section-info" type="button" aria-label="Contexte de cette section" aria-describedby="events-note">i</button><span class="candidate-section-tooltip" id="events-note" role="tooltip">{_h(events_definition)}</span></span></div></header>
      <div class="candidate-events-grid"><article class="candidate-panel"><div class="candidate-panel-head"><h3>ÉVÉNEMENTS À VENIR</h3><span>au {_fr_date(payload["events"]["reference_date"])}</span></div><div class="candidate-panel-body candidate-event-list">{upcoming_html}</div></article><article class="candidate-panel"><div class="candidate-panel-head"><h3>ÉVÉNEMENTS RÉCENTS</h3><span>historique récent</span></div><div class="candidate-panel-body candidate-event-list">{recent_html}</div></article></div>
    </section>

    {related_candidates_section}

    {candidate_hud}
  </main>
  <script id="candidate-reference-metadata" type="application/json">{{"candidate_id":"{CANDIDATE_ID}","data_url":"/candidates/marine-le-pen/data.json","schema_version":"{SCHEMA_VERSION}"}}</script>
</body>
</html>
'''
    return document.encode("utf-8")



# ----------------------------------------------------------------------
# Candidate-page localization contract.
#
# The factual projection is language-neutral. The locked French renderer
# remains the structural source; English presentation is derived only from
# known interface text and attributes. Source-originated h4 content and
# published fact-check ratings remain in their original language.
# ----------------------------------------------------------------------

CANDIDATE_LOCALES = {
    "fr": {
        "lang": "fr",
        "locale_tag": "fr-FR",
        "canonical": "https://france2027.app/candidates/marine-le-pen/",
        "peer": "/en/candidates/marine-le-pen/",
        "home": "/",
        "dashboard": "https://france2027.app/",
        "title": "Marine Le Pen — France 2027 Signal Lab",
        "description": (
            "Dossier sourcé de Marine Le Pen pour l’élection présidentielle "
            "française de 2027 : sondages, couverture médiatique, agenda, "
            "vérifications et attention publique."
        ),
    },
    "en": {
        "lang": "en",
        "locale_tag": "en-GB",
        "canonical": "https://france2027.app/en/candidates/marine-le-pen/",
        "peer": "/candidates/marine-le-pen/",
        "home": "/en/",
        "dashboard": "https://france2027.app/en/",
        "title": "Marine Le Pen — Candidate Dossier | France 2027 Signal Lab",
        "description": (
            "Source-linked Marine Le Pen candidate dossier for France's 2027 "
            "presidential election: polls, media coverage, agenda, scrutiny and "
            "public attention. No averages, no forecast, no voting advice."
        ),
    },
}


_CANDIDATE_TEXT_EN = {
    "Signaux sourcés de la présidentielle française.": "Source-linked signals from the French presidential race.",
    "CANDIDATS": "CANDIDATES",
    "DOSSIER CANDIDAT": "CANDIDATE DOSSIER",
    "DÉCLARÉE": "DECLARED",
    "ACTUALITÉ": "NEWS",
    "SONDAGES": "POLLS",
    "MÉDIAS": "MEDIA",
    "AGENDA": "AGENDA",
    "VÉRIFICATIONS": "SCRUTINY",
    "ATTENTION": "ATTENTION",
    "SIGNAUX PUBLICS": "PUBLIC SIGNALS",
    "ÉVÉNEMENTS": "EVENTS",
    "DERNIÈRES ACTUALITÉS": "LATEST NEWS",
    "CE QUI A CHANGÉ": "WHAT CHANGED",
    "DERNIÈRE VAGUE": "LATEST WAVE",
    "HISTORIQUE DES SONDAGES · 1ER TOUR": "FIRST-ROUND POLL HISTORY",
    "DUELS DE SECOND TOUR TESTÉS": "TESTED RUNOFFS",
    "MEDIA PULSE & COUVERTURE": "MEDIA PULSE & COVERAGE",
    "MEDIA PULSE": "MEDIA PULSE",
    "STRUCTURE DE LA COUVERTURE": "COVERAGE STRUCTURE",
    "PÉRIMÈTRE": "SCOPE",
    "ÉLECTION": "ELECTION",
    "CAMPAGNE": "CAMPAIGN",
    "PLACEMENT DE LA MENTION": "MENTION PLACEMENT",
    "Dans le titre": "In headline",
    "Résumé uniquement": "Summary only",
    "PREMIER ÉDITEUR": "TOP PUBLISHER",
    "PRINCIPAUX ÉDITEURS": "TOP PUBLISHERS",
    "PRINCIPAUX GROUPES NARRATIFS": "TOP STORY CLUSTERS",
    "DERNIÈRE COUVERTURE": "LATEST COVERAGE",
    "AGENDA & ENJEUX": "AGENDA & ISSUES",
    "PROFIL THÉMATIQUE · 30 J": "TOPIC PROFILE · 30D",
    "PROFIL THÉMATIQUE · DEPUIS LE DÉBUT": "TOPIC PROFILE · SINCE START",
    "ÉVOLUTION DES THÈMES": "TOPIC EVOLUTION",
    "AFFIRMATIONS SOUS EXAMEN": "CLAIMS UNDER SCRUTINY",
    "STATUT DE CANDIDATURE": "CANDIDACY STATUS",
    "PAR": "BY",
    "À PROPOS": "ABOUT",
    "Statut confirmé": "Status confirmed",
    "ATTENTION PUBLIQUE": "PUBLIC ATTENTION",
    "PAGES VUES WIKIPÉDIA": "WIKIPEDIA PAGEVIEWS",
    "HISTORIQUE DES PAGES VUES": "PAGEVIEW HISTORY",
    "pages vues": "pageviews",
    "ÉVÉNEMENTS À VENIR": "UPCOMING EVENTS",
    "ÉVÉNEMENTS RÉCENTS": "RECENT EVENTS",
    "historique récent": "recent history",
    "POURSUIVRE L’EXPLORATION": "CONTINUE EXPLORING",
    "AUTRES CANDIDATURES DÉCLARÉES": "OTHER DECLARED CANDIDATES",
    "CANDIDATURES DÉCLARÉES": "DECLARED CANDIDATES",
    "OUVRIR LE PROFIL →": "OPEN PROFILE →",
    "VOIR TOUS LES CANDIDATS →": "VIEW ALL CANDIDATES →",
    "SOURCES & MÉTHODOLOGIE": "SOURCES & METHODOLOGY",
    "DÉFINITIONS": "DEFINITIONS",
    "Données de sondage": "Polling data",
    "Attention Wikipédia": "Wikipedia attention",
    "PAR / À PROPOS": "BY / ABOUT",
    "FRAÎCHEUR DES DONNÉES": "DATA FRESHNESS",
    "Sondages": "Polls",
    "Couverture": "Coverage",
    "Vérifications": "Scrutiny",
    "Candidature": "Candidacy",
    "COMPTE À REBOURS": "COUNTDOWN",
    "JOURS": "DAYS",
    "DOMAINES": "DOMAINS",
    "TABLEAU DE BORD": "DASHBOARD",
    "OUVRIR LE MONITEUR ↗": "OPEN THE MONITOR ↗",
    "CONTACT": "CONTACT",
    "EMAIL": "EMAIL",
    "COPIER L’ADRESSE": "COPY ADDRESS",
    "INTERFACE PUBLIQUE DE SUIVI": "PUBLIC MONITORING INTERFACE",
    "DONNÉES PUBLIQUES": "PUBLIC DATA",
    "LIÉES AUX SOURCES": "SOURCE-LINKED",
    "DESCRIPTIF": "DESCRIPTIVE",
    "AUCUNE MOYENNE DE SONDAGES": "NO POLLING AVERAGE",
    "AUCUNE PRÉVISION": "NO FORECAST",
    "AUCUN CONSEIL DE VOTE": "NO VOTING ADVICE",
    "DROITS & LICENCES": "RIGHTS & LICENCES",
    "DÉTAILS ↗": "DETAILS ↗",
    "ARTICLES": "ARTICLES",
    "ÉDITEURS": "PUBLISHERS",
    "DÉPLACEMENT": "VISIT",
    "DÉBAT": "DEBATE",
    "LANCEMENT DE CAMPAGNE": "CAMPAIGN LAUNCH",
    "AUTRE": "OTHER",
    "VÉRIFICATION": "SCRUTINY",
    "Institut": "Pollster",
    "Échantillon": "Sample",
    "Terrain": "Fieldwork",
    "Source": "Source",
    "Date de la source": "Source date",
    "Statut vérifié au": "Status verified as of",
    "Réduire": "Show less",
    "Économie et finances publiques": "Economy and public finances",
    "Travail, pouvoir d’achat et retraites": "Work, purchasing power and pensions",
    "Immigration, identité et laïcité": "Immigration, identity and secularism",
    "Sécurité et justice": "Security and justice",
    "Santé, éducation et services publics": "Health, education and public services",
    "Climat, énergie et agriculture": "Climate, energy and agriculture",
    "Europe, défense et affaires étrangères": "Europe, defence and foreign affairs",
    "Institutions, démocratie et territoires": "Institutions, democracy and territories",

    "Derniers articles, événements et changements sourcés.":
        "Latest source-linked articles, events and changes.",
    "Scores publiés par hypothèse. Aucune moyenne, aucun lissage ni interpolation.":
        "Published scores by hypothesis. No average, smoothing or interpolation.",
    "Visibilité dans la couverture suivie : volume, éditeurs, composition et concentration.":
        "Visibility in monitored coverage: volume, publishers, composition and concentration.",
    "Thèmes associés à Marine Le Pen dans la couverture suivie. Ils décrivent la composition de la couverture médiatique, pas les priorités ou positions de la candidate.":
        "Topics associated with Marine Le Pen in monitored coverage. They describe the composition of media coverage, not the candidate's priorities or positions.",
    "Vérifications publiées et source confirmant le statut de candidature.":
        "Published reviews and the source confirming candidacy status.",
    "Pages vues de l’article Wikipédia en français. Ce signal ne mesure pas le soutien.":
        "Pageviews of the French-language Wikipedia article. This signal does not measure support.",
    "Événements de campagne publiés associés à Marine Le Pen.":
        "Published campaign events associated with Marine Le Pen.",
    "Définitions, périmètres, sources et dates de mise à jour.":
        "Definitions, scope, sources and update dates.",

    "Fourchette des scores publiés pour Marine Le Pen dans les cinq hypothèses testées lors de la dernière vague. France 2027 Signal Lab n’en calcule pas de moyenne.":
        "Range of published Marine Le Pen scores across the five hypotheses tested in the latest wave. France 2027 Signal Lab does not calculate an average.",
    "Chaque marque représente une observation de sondage de premier tour regroupée par institut, dates de terrain et taille d’échantillon. Un point indique le score exact de l’hypothèse sélectionnée lorsqu’il existe. Une barre verticale indique la fourchette publiée entre hypothèses. La position horizontale suit la date de fin de terrain. Aucune moyenne, aucun lissage ni interpolation.":
        "Each mark represents a first-round poll observation grouped by pollster, fieldwork dates and sample size. A point shows the exact selected-hypothesis score when available. A vertical bar shows the published range across hypotheses. Horizontal position follows the fieldwork end date. No average, smoothing or interpolation.",
    "Pour chaque duel, France 2027 Signal Lab affiche au maximum les trois observations les plus récentes, classées par fin de terrain. Les observations plus anciennes restent dans le corpus source. Aucune moyenne ni interpolation n’est calculée.":
        "For each runoff, France 2027 Signal Lab shows at most the three most recent observations, ordered by fieldwork end date. Older observations remain in the source corpus. No average or interpolation is calculated.",
    "Uniquement les configurations effectivement testées et publiées. Aucune moyenne n’est calculée.":
        "Only configurations that were actually tested and published. No average is calculated.",

    "Media Pulse mesure la part des articles associés à Marine Le Pen dans les périmètres « élection » et « campagne ». Il ne mesure ni soutien, ni approbation, ni sentiment, ni intention de vote.":
        "Media Pulse measures Marine Le Pen's share of associated articles within the election and campaign scopes. It does not measure support, approval, sentiment or voting intention.",
    "PART DE LA COUVERTURE ÉLECTION + CAMPAGNE":
        "SHARE OF ELECTION + CAMPAIGN COVERAGE",
    "Part des articles associés à Marine Le Pen dans les périmètres « élection » et « campagne ».":
        "Share of articles associated with Marine Le Pen within the election and campaign scopes.",
    "Part quotidienne des articles du périmètre « élection + campagne » associés à Marine Le Pen. La série couvre 29 jours UTC complets et ne mesure ni soutien, ni approbation, ni sentiment, ni intention de vote.":
        "Daily share of election + campaign articles associated with Marine Le Pen. The series covers 29 complete UTC days and does not measure support, approval, sentiment or voting intention.",

    "Comptages quotidiens des associations thématiques, sans moyenne, lissage ni interpolation.":
        "Daily counts of topic associations, with no average, smoothing or interpolation.",
    "Le nombre de vérifications publiées ne mesure pas l’exactitude globale d’une personnalité politique.":
        "The number of published reviews does not measure a political figure's overall accuracy.",
    "Cette source documente l’annonce publique de candidature enregistrée par France 2027 Signal Lab.":
        "This source documents the public candidacy announcement recorded by France 2027 Signal Lab.",
    "Les pages vues Wikipédia mesurent la consultation de l’article. Elles ne mesurent ni soutien, ni sentiment, ni approbation, ni intention de vote.":
        "Wikipedia pageviews measure visits to the article. They do not measure support, sentiment, approval or voting intention.",
    "Pages vues quotidiennes de l’article Wikipédia en français. Des visites répétées peuvent être incluses.":
        "Daily pageviews of the French-language Wikipedia article. Repeat visits may be included.",

    "Fourchette des scores publiés dans les différentes hypothèses d’une même vague. Aucune moyenne n’est calculée.":
        "Range of published scores across the different hypotheses in the same wave. No average is calculated.",
    "Part de la couverture « élection + campagne » associée à la candidate. Ce n’est pas une mesure d’opinion ou de soutien.":
        "Share of election + campaign coverage associated with the candidate. It is not a measure of opinion or support.",
    "Pages vues de l’article français. Ce n’est pas une mesure de soutien, de sentiment ou d’intention de vote.":
        "Pageviews of the French-language article. This is not a measure of support, sentiment or voting intention.",
    "PAR désigne l’auteur enregistré de l’affirmation. À PROPOS désigne une candidate mentionnée dans une affirmation attribuée à autrui.":
        "BY identifies the recorded author of the claim. ABOUT identifies a candidate mentioned in a claim attributed to someone else.",
    "Données de France 2027 Signal Lab validées aux dates indiquées ci-dessus. Aucune moyenne · aucune prévision · aucun conseil de vote.":
        "France 2027 Signal Lab data validated as of the dates shown above. No average · no forecast · no voting advice.",

    "Aucun article publié": "No published articles",
    "Les derniers articles associés à la candidate apparaîtront ici.":
        "The latest articles associated with the candidate will appear here.",
    "Aucun événement publié": "No published events",
    "Les événements vérifiés apparaîtront ici dès qu’ils seront disponibles.":
        "Verified events will appear here when available.",
    "Aucun événement à venir vérifié": "No verified upcoming events",
    "Les événements apparaîtront ici dès publication d’une source admissible.":
        "Events will appear here when an eligible source is published.",
    "Aucun événement récent": "No recent events",
    "Aucune activité récente n’est disponible dans l’archive publiée.":
        "No recent activity is available in the published archive.",
    "Lieu non publié": "Location not published",

    "Voir la source du sondage ↗": "View poll source ↗",
    "Ouvrir la source ↗": "Open source ↗",
    "Ouvrir l’article Wikipédia ↗": "Open Wikipedia article ↗",

    "Domaines éditeurs approuvés configurés dans l’univers de sources FR27. Il s’agit du registre surveillé, pas du nombre d’éditeurs représentés dans les actualités électorales retenues.":
        "Approved publisher domains configured in the FR27 source universe. This is the monitored source registry, not the number of publishers represented in accepted election news.",
    "Paquets de sondages de premier tour distincts dans le corpus chargé, et non instituts. Les hypothèses partageant institut, dates de terrain et taille d’échantillon comptent pour un paquet.":
        "Distinct first-round poll packages in the loaded poll corpus, not pollsters. Reported hypotheses sharing the same pollster, fieldwork dates and sample size count as one poll package.",
    "Suivi sourcé de la présidentielle française de 2027 à partir de sondages, d’éléments de campagne, de médias et de données d’attention publique.":
        "Source-linked monitoring of France's 2027 presidential election using polls, campaign activity, media coverage and public-attention data.",
    "Projet indépendant · aucune affiliation avec les candidats, partis, instituts de sondage, éditeurs ou autorités publiques suivis.":
        "Independent project · no affiliation with the monitored candidates, parties, pollsters, publishers or public authorities.",
    "Les portraits des candidates et candidats sont des illustrations générées par IA à des fins d’identification visuelle.":
        "Candidate portraits are AI-generated illustrations used for visual identification.",
    "Données descriptives issues de sources publiques. Aucune moyenne. Aucune prévision. Aucun conseil de vote.":
        "Descriptive data from public sources. No average. No forecast. No voting advice.",
}


_CANDIDATE_TEXT_EN.update({
    "avant le premier tour": "before the first round",
    "Synthèse descriptive des données publiées par France 2027 Signal Lab. Aucune moyenne · aucune prévision · aucun conseil de vote.": (
        "Descriptive summary of data published by France 2027 Signal Lab. "
        "No average · no forecast · no voting advice."
    ),
    "DONNÉES DE SONDAGE": "POLLING DATA",
    "part de la couverture élection + campagne, pas un indicateur de soutien": (
        "share of election + campaign coverage, not a measure of support"
    ),
    "éditeurs": "publishers",
    "groupes narratifs": "story clusters",
    "jours actifs": "active days",
    "TENDANCE RÉCENTE DE COUVERTURE": "RECENT COVERAGE TREND",
})


_CANDIDATE_ATTR_EN = {
    "France 2027 Signal Lab — accueil": "France 2027 Signal Lab — home",
    "Langue de l’interface": "Interface language",
    "Compte à rebours avant le premier tour": "First-round election countdown",
    "Fil d’Ariane": "Breadcrumb",
    "Informations sur ce dossier": "Information about this dossier",
    "Portrait illustré de Marine Le Pen": "Illustrated portrait of Marine Le Pen",
    "Sections du dossier": "Dossier sections",
    "Contexte de cette section": "Section context",
    "Informations sur l’historique des sondages du premier tour": "First-round poll history information",
    "Informations sur les duels de second tour testés": "Tested runoff information",
    "Définition de Media Pulse": "Media Pulse definition",
    "Informations sur la tendance récente de couverture": "Recent coverage trend information",
    "Informations sur l’évolution des thèmes": "Topic evolution information",
    "Informations sur les pages vues Wikipédia": "Wikipedia pageview information",
    "Informations sur l’historique des pages vues": "Pageview history information",
    "Informations sur la fraîcheur des données": "Data freshness information",
    "Dock système France 2027 Signal Lab": "France 2027 Signal Lab system dock",
    "Heure de Paris": "Paris time",
    "Compte à rebours électoral": "Election countdown",
    "Univers de sources et sondages": "Source and polling universe",
    "Tableau de bord principal": "Main dashboard",
    "Ouvrir le dépôt GitHub": "Open the GitHub repository",
    "Voir le dépôt": "View repository",
    "Contacter France 2027 Signal Lab": "Contact France 2027 Signal Lab",
    "À propos de France 2027 Signal Lab": "About France 2027 Signal Lab",
    "Informations sur le projet": "Project information",
    "Ouvrir les détails des droits et licences dans un nouvel onglet":
        "Open rights and licensing details in a new tab",
    "Réduire le dock système": "Collapse system dock",
    "Développer le dock système": "Expand system dock",
    "Afficher plus de vérifications": "Show more reviews",
    "Réduire": "Show less",
}


_CANDIDATE_ATTR_EN.update({
    "Historique des scores publiés au premier tour de Marine Le Pen": (
        "History of Marine Le Pen's published first-round scores"
    ),
    "Historique récent de la part quotidienne de couverture de Marine Le Pen": (
        "Recent history of Marine Le Pen's daily coverage share"
    ),
})


_MONTHS_EN = {
    "janv.": "Jan",
    "févr.": "Feb",
    "mars": "Mar",
    "avr.": "Apr",
    "mai": "May",
    "juin": "Jun",
    "juil.": "Jul",
    "août": "Aug",
    "sept.": "Sep",
    "oct.": "Oct",
    "nov.": "Nov",
    "déc.": "Dec",
}


def _candidate_date_en(value: str) -> str:
    result = value
    for fr_month, en_month in _MONTHS_EN.items():
        result = re.sub(
            rf"\b(\d{{1,2}})\s+{re.escape(fr_month)}\s+(\d{{4}})\b",
            rf"\1 {en_month} \2",
            result,
        )
    result = result.replace("18 AVR 2027", "18 APR 2027")
    return result


_CANDIDATE_TEXT_EN.update({
    "CANDIDATURE DÉCLARÉE": "DECLARED CANDIDACY",
    "CANDIDATURE SÉLECTIONNÉE PAR UN PARTI": "PARTY-SELECTED CANDIDACY",
    "CANDIDATURE EN SÉLECTION": "CANDIDACY IN SELECTION",
    "CANDIDATURE POTENTIELLE": "POTENTIAL CANDIDACY",
    "CANDIDATURE CONDITIONNELLE": "CONDITIONAL CANDIDACY",
    "DOSSIER ARCHIVÉ · CANDIDATURE ÉCARTÉE": "ARCHIVED DOSSIER · CANDIDACY RULED OUT",
    "DOSSIER ARCHIVÉ · CANDIDATURE RETIRÉE": "ARCHIVED DOSSIER · CANDIDACY WITHDRAWN",
    "DOSSIER ARCHIVÉ · ÉLIMINATION EN PRIMAIRE": "ARCHIVED DOSSIER · ELIMINATED IN PRIMARY",
    "DOSSIER ARCHIVÉ · SONDAGES HISTORIQUES UNIQUEMENT": "ARCHIVED DOSSIER · HISTORICAL POLLS ONLY",
    "Ce dossier est conservé comme archive. Cette source documente le statut inactif enregistré par France 2027 Signal Lab.": (
        "This dossier is retained as an archive. This source documents "
        "the inactive status recorded by France 2027 Signal Lab."
    ),
    "Thèmes associés à cette candidature dans la couverture suivie. Ils décrivent la composition de la couverture médiatique, pas les priorités ou positions de la personne suivie.": (
        "Topics associated with this candidacy in monitored coverage. "
        "They describe the composition of media coverage, not the "
        "monitored person's priorities or positions."
    ),
    "affirmation enregistrée comme attribuée à cette candidature": (
        "claim recorded as attributed to this candidacy"
    ),
    "cette candidature est mentionnée ; l’affirmation est attribuée à une autre personne": (
        "this candidacy is mentioned; the claim is attributed to another person"
    ),
    "Cette source documente le statut de candidature enregistré par France 2027 Signal Lab.": (
        "This source documents the candidacy status recorded by "
        "France 2027 Signal Lab."
    ),
    "Événements de campagne publiés associés à cette candidature.": (
        "Published campaign events associated with this candidacy."
    ),
})


_CANDIDATE_TEXT_EN.update({
    "NON OBSERVÉ": "NOT OBSERVED",
    "aucune observation dans la dernière vague": (
        "no observation in the latest wave"
    ),
    "Non observé dans la dernière vague": (
        "Not observed in the latest wave"
    ),
    "Aucun score n’est publié pour cette candidature dans la dernière vague de référence. Les observations historiques restent disponibles lorsqu’elles existent.": (
        "No score is published for this candidacy in the latest "
        "reference wave. Published historical observations remain "
        "available when they exist."
    ),
    "ÉLIGIBILITÉ JURIDIQUE": "LEGAL ELIGIBILITY",
    "PRIMAIRES & STRATÉGIE DE PARTI": (
        "PRIMARIES & PARTY STRATEGY"
    ),
    "CANDIDATURES & SOUTIENS": (
        "CANDIDACIES & ENDORSEMENTS"
    ),
    "RÈGLES & CALENDRIER": "RULES & CALENDAR",
    "POSITIONNEMENT & COHÉRENCE": (
        "POSITIONING & INTEGRITY"
    ),
    "SONDAGES & DYNAMIQUE DE COURSE": (
        "POLLING & RACE NARRATIVES"
    ),
    "Aucun historique de premier tour observé": (
        "No first-round history observed"
    ),
    "Aucune observation de premier tour associée à cette candidature n’est publiée dans le corpus suivi.": (
        "No first-round observation associated with this candidacy "
        "is published in the monitored corpus."
    ),
    "Aucun duel de second tour observé": (
        "No runoff observed"
    ),
    "Aucune configuration de second tour associée à cette candidature n’est publiée dans le corpus suivi.": (
        "No runoff configuration associated with this candidacy "
        "is published in the monitored corpus."
    ),
    "Aucune activité thématique observée": (
        "No thematic activity observed"
    ),
    "Aucune association thématique n’est observée pour cette candidature dans la fenêtre courante.": (
        "No thematic association is observed for this candidacy "
        "in the current window."
    ),
    "Aucune association thématique n’est observée pour cette candidature depuis le début du suivi publié.": (
        "No thematic association is observed for this candidacy "
        "since the start of published monitoring."
    ),
    "Historique thématique indisponible": (
        "Thematic history unavailable"
    ),
    "Aucune série thématique n’est affichée sans association observée depuis le début du suivi publié.": (
        "No thematic series is displayed without an observed "
        "association since the start of published monitoring."
    ),
    "Aucune vérification associée": (
        "No associated review"
    ),
    "Aucune vérification publiée n’est associée à cette candidature dans le corpus suivi.": (
        "No published review is associated with this candidacy "
        "in the monitored corpus."
    ),
})


_CANDIDATE_TEXT_EN.update({
    "non observé dans la fenêtre courante": (
        "not observed in the current window"
    ),
    "Non observé dans la fenêtre courante": (
        "Not observed in the current window"
    ),
    "Aucun article associé à cette candidature n’est disponible dans la fenêtre courante.": (
        "No article associated with this candidacy is available "
        "in the current window."
    ),
    "Structure de couverture indisponible": (
        "Coverage structure unavailable"
    ),
    "La structure de couverture nécessite au moins un article associé dans la fenêtre courante.": (
        "Coverage structure requires at least one associated article "
        "in the current window."
    ),
    "Aucun éditeur observé": "No publisher observed",
    "Aucun éditeur n’est disponible sans article associé dans la fenêtre courante.": (
        "No publisher is available without an associated article "
        "in the current window."
    ),
    "Aucun groupe narratif observé": (
        "No story cluster observed"
    ),
    "Aucun groupe narratif n’est disponible sans article associé dans la fenêtre courante.": (
        "No story cluster is available without an associated article "
        "in the current window."
    ),
    "Aucune couverture récente": "No recent coverage",
    "Aucun article récent associé n’est disponible dans la fenêtre courante.": (
        "No recent associated article is available "
        "in the current window."
    ),
})


_CANDIDATE_TEXT_EN.update({
    "Attention Wikipédia indisponible": (
        "Wikipedia attention unavailable"
    ),
    "Aucun article Wikipédia en français dédié n’est disponible pour cette candidature dans le suivi publié. Les métriques de pages vues ne sont donc pas calculées.": (
        "No dedicated French-language Wikipedia article is available "
        "for this candidacy in the published monitoring data. "
        "Pageview metrics are therefore not calculated."
    ),
    "Aucun article Wikipédia en français dédié n’est disponible pour cette candidature dans le suivi publié. Aucune métrique de pages vues n’est donc affichée.": (
        "No dedicated French-language Wikipedia article is available "
        "for this candidacy in the published monitoring data. "
        "No pageview metric is therefore displayed."
    ),
    "Historique indisponible": (
        "History unavailable"
    ),
    "Aucune série de pages vues n’est publiée sans article Wikipédia en français dédié.": (
        "No pageview series is published without a dedicated "
        "French-language Wikipedia article."
    ),
    "aucune série": "no series",
})


def _candidate_dynamic_en(value: str) -> str:
    text = _candidate_date_en(value)
    text = re.sub(r"(?<=\d)\u202f(?=\d)", ",", text)
    text = re.sub(r"(?<=\d),(?=\d{1,2}%\b)", ".", text)

    rules = (
        (
            r"^Portrait illustré de (.+)$",
            r"Illustrated portrait of \1",
        ),
        (
            r"^Portrait non disponible pour (.+)$",
            r"Portrait unavailable for \1",
        ),
        (
            r"^Fourchette des scores publiés pour (.+) dans .+ lors de la dernière vague\. France 2027 Signal Lab n’en calcule pas de moyenne\.$",
            r"Range of published scores for \1 across the hypotheses tested in the latest wave. France 2027 Signal Lab does not calculate an average.",
        ),
        (
            r"^Historique des scores publiés au premier tour de (.+)$",
            r"History of \1's published first-round scores",
        ),
        (
            r"^Media Pulse mesure la part des articles associés à (.+) dans les périmètres « élection » et « campagne »\. Il ne mesure ni soutien, ni approbation, ni sentiment, ni intention de vote\.$",
            r"Media Pulse measures the share of articles associated with \1 in the election and campaign scopes. It does not measure support, approval, sentiment or voting intention.",
        ),
        (
            r"^Part des articles associés à (.+) dans les périmètres « élection » et « campagne »\.$",
            r"Share of articles associated with \1 in the election and campaign scopes.",
        ),
        (
            r"^Part quotidienne des articles du périmètre « élection \+ campagne » associés à (.+)\. La série couvre 29 jours UTC complets et ne mesure ni soutien, ni approbation, ni sentiment, ni intention de vote\.$",
            r"Daily share of election + campaign articles associated with \1. The series covers 29 complete UTC days and does not measure support, approval, sentiment or voting intention.",
        ),
        (
            r"^Historique récent de la part quotidienne de couverture de (.+)$",
            r"Recent history of \1's daily coverage share",
        ),
        (
            r"^Évolution quotidienne des thèmes associés à (.+)$",
            r"Daily evolution of topics associated with \1",
        ),
        (
            r"^Pages vues quotidiennes de l’article Wikipédia de (.+)$",
            r"Daily pageviews of \1's French Wikipedia article",
        ),
        (r"^Statut vérifié au (.+)$", r"Status verified as of \1"),
        (r"^(\d+) hypothèse$", r"\1 hypothesis"),
        (r"^(\d+) hypothèses$", r"\1 hypotheses"),
        (r"^(\d+) vague$", r"\1 wave"),
        (r"^(\d+) vagues$", r"\1 waves"),
        (r"^(\d+) élément$", r"\1 item"),
        (r"^(\d+) éléments$", r"\1 items"),
        (r"^(\d+) éditeur$", r"\1 publisher"),
        (r"^(\d+) éditeurs$", r"\1 publishers"),
        (r"^(\d+) groupe$", r"\1 cluster"),
        (r"^(\d+) groupes$", r"\1 clusters"),
        (r"^(\d+) thème principal$", r"\1 main topic"),
        (r"^(\d+) thèmes principaux$", r"\1 main topics"),
        (r"^(\d+) vérification$", r"\1 review"),
        (r"^(\d+) vérifications$", r"\1 reviews"),
        (r"^(\d+) jour$", r"\1 day"),
        (r"^(\d+) jours$", r"\1 days"),
        (r"^(\d+) jours actifs$", r"\1 active days"),
        (r"^(\d+) derniers jours$", r"last \1 days"),
        (r"^(\d+) derniers jours publiés$", r"last \1 published days"),
        (r"^(\d+) jours complets · UTC$", r"\1 complete days · UTC"),
        (r"^(\d+) observation$", r"\1 observation"),
        (r"^(\d+) observations$", r"\1 observations"),
        (r"^(\d+) adversaire$", r"\1 opponent"),
        (r"^(\d+) adversaires$", r"\1 opponents"),
        (
            r"^(\d+) adversaire · (\d+) observation affichée$",
            r"\1 opponent · \2 observation shown",
        ),
        (
            r"^(\d+) adversaire · (\d+) observations affichées$",
            r"\1 opponent · \2 observations shown",
        ),
        (
            r"^(\d+) adversaires · (\d+) observation affichée$",
            r"\1 opponents · \2 observation shown",
        ),
        (
            r"^(\d+) adversaires · (\d+) observations affichées$",
            r"\1 opponents · \2 observations shown",
        ),
        (r"^(\d+) test au total$", r"\1 test total"),
        (r"^(\d+) tests au total$", r"\1 tests total"),
        (
            r"^(\d+) tests au total · (\d+) plus récents affichés$",
            r"\1 tests total · \2 most recent shown",
        ),
        (r"^Échantillon : (.+)$", r"Sample: \1"),
        (r"^(\d+) association$", r"\1 association"),
        (r"^(\d+) associations$", r"\1 associations"),
        (r"^(\d+) événement$", r"\1 event"),
        (r"^(\d+) événements$", r"\1 events"),
        (r"^(\d+) article$", r"\1 article"),
        (r"^(\d+) articles$", r"\1 articles"),
        (r"^(\d+) articles · (\d+) éditeur$", r"\1 articles · \2 publisher"),
        (r"^(\d+) articles · (\d+) éditeurs$", r"\1 articles · \2 publishers"),
        (r"^au (.+)$", r"as of \1"),
        (r"^Du (.+) au (.+)\.$", r"From \1 to \2."),
        (
            r"^articles · (\d+) jours actifs$",
            r"articles · \1 active days",
        ),
        (
            r"^Historique publié du (.+) au (.+)\.$",
            r"Published history from \1 to \2.",
        ),
        (r"^Historique du (.+) au (.+)\.$", r"History from \1 to \2."),
        (r"^Série quotidienne du (.+) au (.+)\.$", r"Daily series from \1 to \2."),
    )

    for pattern, replacement in rules:
        text = re.sub(pattern, replacement, text)

    return text


# === EN COMPOSITIONAL UI COMPLETION ===
_CANDIDATE_TEXT_EN.update({
    "jours": "days",
    "CAMPAGNE": "CAMPAIGN",
    "ÉLECTION": "ELECTION",
    "pic sur 7 jours": "7-day peak",
    "pic de période": "period peak",
})

_CANDIDATE_ATTR_EN.update({
    "Page candidat en français": "French candidate page",
    "FR27 sur X · @fr27signal": "FR27 on X · @fr27signal",
    "Pages vues quotidiennes de l’article Wikipédia de Marine Le Pen":
        "Daily pageviews of Marine Le Pen's French Wikipedia article",
    "Liens utilitaires": "Utility links",
})


def _candidate_date_fragment_en(value: str) -> str:
    months = (
        ("janv.", "Jan"),
        ("févr.", "Feb"),
        ("mars", "Mar"),
        ("avr.", "Apr"),
        ("mai", "May"),
        ("juin", "Jun"),
        ("juil.", "Jul"),
        ("août", "Aug"),
        ("sept.", "Sep"),
        ("oct.", "Oct"),
        ("nov.", "Nov"),
        ("déc.", "Dec"),
    )

    translated = value
    for source, target in months:
        translated = translated.replace(
            f" {source} ",
            f" {target} ",
        )

    return translated


def _candidate_period_en(value: str) -> str | None:
    if value == "depuis le début du suivi":
        return "since tracking began"

    match = re.fullmatch(r"(\d+) derniers jours", value)
    if match:
        return f"last {match.group(1)} days"

    match = re.fullmatch(r"(\d+) dernier jour", value)
    if match:
        return f"last {match.group(1)} day"

    return None


def _candidate_product_ui_en(value: str) -> str | None:
    """Translate generated compositional UI strings on the English route."""

    if value == "sur la fenêtre courante de 7 jours":
        return "in the current 7-day window"

    match = re.fullmatch(r"(.+) · (\d+) hypothèse(?:s)?", value)
    if match:
        count = int(match.group(2))
        noun = "hypothesis" if count == 1 else "hypotheses"
        localized = re.sub(r"(?<=\d),(?=\d)", ".", match.group(1))
        return f"{localized} · {count} {noun}"

    match = re.fullmatch(r"(.+) · terrain du (.+) au (.+)", value)
    if match:
        start = _candidate_date_fragment_en(match.group(2))
        end = _candidate_date_fragment_en(match.group(3))
        return (
            f"{match.group(1)} · fieldwork from "
            f"{start} to {end}"
        )

    match = re.fullmatch(
        r"(\d+) à venir · (\d+) récent(?:s)?",
        value,
    )
    if match:
        return f"{match.group(1)} upcoming · {match.group(2)} recent"

    match = re.fullmatch(r"(\d+) (à venir|récents?)", value)
    if match:
        label = "upcoming" if match.group(2) == "à venir" else "recent"
        return f"{match.group(1)} {label}"

    if value.startswith("Période : "):
        period = _candidate_period_en(value.removeprefix("Période : "))
        if period is not None:
            return f"Period: {period}"

    match = re.fullmatch(
        r"(.+)\. Part du profil : ([0-9]+,[0-9]+%)\. "
        r"(\d+) association(?:s)?\. Période : (.+)\.",
        value,
    )
    if match:
        topic, share, count_raw, period_raw = match.groups()
        topic_en = _CANDIDATE_TEXT_EN.get(topic)
        period_en = _candidate_period_en(period_raw)

        if topic_en is not None and period_en is not None:
            count = int(count_raw)
            association_label = (
                "association" if count == 1 else "associations"
            )
            share_en = share.replace(",", ".")
            return (
                f"{topic_en}. Profile share: {share_en}. "
                f"{count} {association_label}. Period: {period_en}."
            )

    match = re.fullmatch(r"Part du profil : ([0-9]+),([0-9]+)%", value)
    if match:
        return f"Profile share: {match.group(1)}.{match.group(2)}%"

    match = re.fullmatch(r"Associations : (\d+)", value)
    if match:
        return f"Associations: {match.group(1)}"

    match = re.fullmatch(
        r"(\d+) association(?:s)? · (\d+) jours",
        value,
    )
    if match:
        association_count = int(match.group(1))
        day_count = int(match.group(2))
        association_label = (
            "association" if association_count == 1 else "associations"
        )
        day_label = "day" if day_count == 1 else "days"
        return (
            f"{association_count} {association_label} · "
            f"{day_count} {day_label}"
        )

    match = re.fullmatch(r"(\d+),(\d+)%", value)
    if match:
        return f"{match.group(1)}.{match.group(2)}%"

    return None


def _candidate_translate_en(value: str, *, protected: bool = False) -> str:
    if protected:
        return value

    if value in _CANDIDATE_TEXT_EN:
        return _CANDIDATE_TEXT_EN[value]

    product_ui = _candidate_product_ui_en(value)
    if product_ui is not None:
        return product_ui

    translated = _candidate_dynamic_en(value)

    # Small compositional interface fragments only.
    translated = translated.replace(" · éditeurs", " · publishers")
    translated = translated.replace(" · jours actifs", " · active days")
    translated = translated.replace("CAMPAGNE · ", "CAMPAIGN · ")
    translated = translated.replace("ÉLECTION · ", "ELECTION · ")

    # Dynamic Agenda metadata can append an exact tracking range.
    # Localize jour/jours when the day count is one component of
    # a longer compositional interface string.
    translated = re.sub(
        r" · (\d+) jour(?= · |$)",
        r" · \1 day",
        translated,
    )
    translated = re.sub(
        r" · (\d+) jours(?= · |$)",
        r" · \1 days",
        translated,
    )

    # Scrutiny explanatory copy follows an inline relationship label.
    translated = translated.replace(
        "— affirmation attribuée à Marine Le Pen",
        "— claim attributed to Marine Le Pen",
    )
    translated = translated.replace(
        "— Marine Le Pen est mentionnée ; l’affirmation est attribuée à une autre personne",
        "— Marine Le Pen is mentioned; the claim is attributed to another person",
    )
    translated = translated.replace(
        "— affirmation enregistrée comme attribuée à cette candidature",
        "— claim recorded as attributed to this candidacy",
    )
    translated = translated.replace(
        "— cette candidature est mentionnée ; l’affirmation est attribuée à une autre personne",
        "— this candidacy is mentioned; the claim is attributed to another person",
    )
    translated = translated.replace(
        "Activez JavaScript pour la visualisation interactive.",
        "Enable JavaScript for the interactive visualization.",
    )

    # English-route numeric punctuation for unprotected UI strings.
    translated = re.sub(r"(?<=\d),(?=\d+%)", ".", translated)

    # Correct singular forms in generated compositional metadata.
    translated = re.sub(r"\b1 publishers\b", "1 publisher", translated)
    translated = re.sub(r"\b1 clusters\b", "1 cluster", translated)
    translated = re.sub(r"\b1 articles\b", "1 article", translated)
    translated = re.sub(r"\b1 active days\b", "1 active day", translated)

    return translated


class _CandidateEnglishHTMLParser(HTMLParser):
    _PROTECTED_CLASSES = {
        "candidate-review-rating",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.stack: list[tuple[str, bool]] = []

    def _is_protected(self) -> bool:
        return any(protected for _, protected in self.stack)

    @staticmethod
    def _render_attrs(attrs: list[tuple[str, str | None]]) -> str:
        rendered: list[str] = []

        for key, value in attrs:
            if value is None:
                rendered.append(f" {key}")
                continue

            if key in {
                "aria-label",
                "title",
                "data-fr27-tooltip",
                "data-collapsed-label",
                "data-expanded-label",
                "alt",
            }:
                value = _CANDIDATE_ATTR_EN.get(
                    value,
                    _candidate_translate_en(value),
                )

            rendered.append(
                f' {key}="{html.escape(value, quote=True)}"'
            )

        return "".join(rendered)

    def handle_decl(self, decl: str) -> None:
        self.parts.append(f"<!{decl}>")

    def handle_comment(self, data: str) -> None:
        self.parts.append(f"<!--{data}-->")

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        classes = ""
        for key, value in attrs:
            if key == "class" and value:
                classes = value
                break

        protected = (
            tag in {"script", "style", "h4"}
            or bool(set(classes.split()) & self._PROTECTED_CLASSES)
            or self._is_protected()
        )

        if tag == "h4":
            attrs = list(attrs)
            if not any(key == "lang" for key, _ in attrs):
                attrs.append(("lang", "fr"))

        self.parts.append(f"<{tag}{self._render_attrs(attrs)}>")
        self.stack.append((tag, protected))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.parts.append(f"<{tag}{self._render_attrs(attrs)}/>")

    def handle_endtag(self, tag: str) -> None:
        self.parts.append(f"</{tag}>")
        if self.stack:
            self.stack.pop()

    def handle_data(self, data: str) -> None:
        if self._is_protected():
            self.parts.append(data)
            return

        match = re.fullmatch(r"(\s*)(.*?)(\s*)", data, re.DOTALL)
        if not match:
            self.parts.append(data)
            return

        leading, core, trailing = match.groups()
        translated = _candidate_translate_en(core)
        self.parts.append(
            leading + html.escape(translated, quote=False) + trailing
        )


def _candidate_locale_contract(
    payload: dict[str, Any],
    lang: str,
) -> dict[str, str]:
    """Return deterministic search/navigation metadata for one candidate route."""

    candidate = payload["candidate"]
    candidate_id = candidate["candidate_id"]
    candidate_name = candidate["candidate_name"]

    fr_path = f"/candidates/{candidate_id}/"
    en_path = f"/en/candidates/{candidate_id}/"

    if lang == "fr":
        return {
            "lang": "fr",
            "locale_tag": "fr-FR",
            "og_locale": "fr_FR",
            "canonical": f"{PUBLIC_ORIGIN}{fr_path}",
            "fr_path": fr_path,
            "en_path": en_path,
            "title": f"{candidate_name} \u2014 France 2027 Signal Lab",
            "description": (
                f"Dossier sourc\u00e9 de {candidate_name} pour l\u2019\u00e9lection "
                "pr\u00e9sidentielle fran\u00e7aise de 2027 : sondages, couverture "
                "m\u00e9diatique, agenda, v\u00e9rifications et attention publique."
            ),
        }

    if lang == "en":
        return {
            "lang": "en",
            "locale_tag": "en-GB",
            "og_locale": "en_GB",
            "canonical": f"{PUBLIC_ORIGIN}{en_path}",
            "fr_path": fr_path,
            "en_path": en_path,
            "title": (
                f"{candidate_name} \u2014 Candidate Dossier | "
                "France 2027 Signal Lab"
            ),
            "description": (
                f"Source-linked {candidate_name} candidate dossier for France's "
                "2027 presidential election: polls, media coverage, agenda, "
                "scrutiny and public attention. No averages, no forecast, "
                "no voting advice."
            ),
        }

    raise CandidateReferenceError(
        f"unsupported candidate locale: {lang}"
    )


def _candidate_apply_language_shell(
    document: str,
    lang: str,
    payload: dict[str, Any],
) -> str:
    locale = _candidate_locale_contract(payload, lang)

    candidate_id = payload["candidate"]["candidate_id"]
    candidate_name = payload["candidate"]["candidate_name"]

    document, count = re.subn(
        r'<html lang="fr" data-page-candidate-id="[^"]+">',
        (
            f'<html lang="{locale["lang"]}" '
            f'data-page-candidate-id="{html.escape(candidate_id, quote=True)}">'
        ),
        document,
        count=1,
    )
    if count != 1:
        raise CandidateReferenceError(
            "candidate HTML lang shell drifted"
        )

    document, count = re.subn(
        r'<meta name="robots" content="[^"]*">',
        (
            '<meta name="robots" '
            'content="index,follow,max-image-preview:large">'
        ),
        document,
        count=1,
    )
    if count != 1:
        raise CandidateReferenceError(
            "candidate robots shell drifted"
        )

    document, count = re.subn(
        r'<meta name="description" content="[^"]*">',
        (
            '<meta name="description" content="'
            + html.escape(locale["description"], quote=True)
            + '">'
        ),
        document,
        count=1,
    )
    if count != 1:
        raise CandidateReferenceError(
            "candidate meta description shell drifted"
        )

    document, count = re.subn(
        r"<title>.*?</title>",
        f'<title>{html.escape(locale["title"])}</title>',
        document,
        count=1,
    )
    if count != 1:
        raise CandidateReferenceError(
            "candidate title shell drifted"
        )

    fr_url = f'{PUBLIC_ORIGIN}{locale["fr_path"]}'
    en_url = f'{PUBLIC_ORIGIN}{locale["en_path"]}'

    alternate_locale = (
        "en_GB"
        if locale["og_locale"] == "fr_FR"
        else "fr_FR"
    )

    seo = "\n".join(
        (
            f'<link rel="canonical" href="{locale["canonical"]}">',
            f'<link rel="alternate" hreflang="fr" href="{fr_url}">',
            f'<link rel="alternate" hreflang="en" href="{en_url}">',
            f'<link rel="alternate" hreflang="x-default" href="{fr_url}">',
            FR27_FAVICON_MARKUP,
            '<meta name="application-name" content="France 2027 Signal Lab">',
            '<meta property="og:type" content="website">',
            '<meta property="og:site_name" content="France 2027 Signal Lab">',
            (
                '<meta property="og:title" content="'
                + html.escape(locale["title"], quote=True)
                + '">'
            ),
            (
                '<meta property="og:description" content="'
                + html.escape(locale["description"], quote=True)
                + '">'
            ),
            (
                '<meta property="og:url" content="'
                + html.escape(locale["canonical"], quote=True)
                + '">'
            ),
            (
                '<meta property="og:locale" content="'
                + locale["og_locale"]
                + '">'
            ),
            (
                '<meta property="og:locale:alternate" content="'
                + alternate_locale
                + '">'
            ),
            (
                '<meta property="og:image" content="'
                + html.escape(DEFAULT_OG_IMAGE, quote=True)
                + '">'
            ),
            (
                '<meta property="og:image:alt" '
                'content="France 2027 Signal Lab">'
            ),
            '<meta name="twitter:card" content="summary_large_image">',
            (
                '<meta name="twitter:title" content="'
                + html.escape(locale["title"], quote=True)
                + '">'
            ),
            (
                '<meta name="twitter:description" content="'
                + html.escape(locale["description"], quote=True)
                + '">'
            ),
            (
                '<meta name="twitter:image" content="'
                + html.escape(DEFAULT_OG_IMAGE, quote=True)
                + '">'
            ),
        )
    )

    description_match = re.search(
        r'<meta name="description" content="[^"]*">',
        document,
    )
    if not description_match:
        raise CandidateReferenceError(
            "candidate description insertion point drifted"
        )

    document = (
        document[:description_match.end()]
        + "\n"
        + seo
        + document[description_match.end():]
    )

    if lang == "fr":
        language_nav = (
            '<nav class="candidate-language" '
            'aria-label="Langue de l\u2019interface">'
            f'<a href="{locale["fr_path"]}" lang="fr" hreflang="fr" '
            'aria-label="Fran\u00e7ais" aria-current="page">FR</a>'
            '<span aria-hidden="true">|</span>'
            f'<a href="{locale["en_path"]}" '
            'data-candidate-language-peer '
            f'data-candidate-peer-base="{locale["en_path"]}" '
            'lang="en" hreflang="en" aria-label="English" '
            'title="English candidate page">EN</a>'
            '</nav>'
        )
    else:
        language_nav = (
            '<nav class="candidate-language" '
            'aria-label="Interface language">'
            f'<a href="{locale["fr_path"]}" '
            'data-candidate-language-peer '
            f'data-candidate-peer-base="{locale["fr_path"]}" '
            'lang="fr" hreflang="fr" aria-label="Fran\u00e7ais" '
            'title="Page candidat en fran\u00e7ais">FR</a>'
            '<span aria-hidden="true">|</span>'
            f'<a href="{locale["en_path"]}" lang="en" hreflang="en" '
            'aria-label="English" aria-current="page">EN</a>'
            '</nav>'
        )

    document, count = re.subn(
        r'<nav class="candidate-language".*?</nav>',
        language_nav,
        document,
        count=1,
        flags=re.DOTALL,
    )
    if count != 1:
        raise CandidateReferenceError(
            "candidate language navigation drifted"
        )

    metadata = json.dumps(
        {
            "candidate_id": candidate_id,
            "data_url": f"/candidates/{candidate_id}/data.json",
            "schema_version": SCHEMA_VERSION,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )

    document, count = re.subn(
        (
            r'<script id="candidate-reference-metadata" '
            r'type="application/json">.*?</script>'
        ),
        (
            '<script id="candidate-reference-metadata" '
            f'type="application/json">{metadata}</script>'
        ),
        document,
        count=1,
        flags=re.DOTALL,
    )
    if count != 1:
        raise CandidateReferenceError(
            "candidate reference metadata drifted"
        )

    # Keep the visible proper name synchronized with the projection.
    document, count = re.subn(
        r'<h1 id="candidate-name">.*?</h1>',
        (
            '<h1 id="candidate-name">'
            + html.escape(candidate_name)
            + '</h1>'
        ),
        document,
        count=1,
    )
    if count != 1:
        raise CandidateReferenceError(
            "candidate visible identity drifted"
        )

    if lang == "en":
        document = document.replace(
            '<a class="candidate-brand" href="/"',
            '<a class="candidate-brand" href="/en/"',
            1,
        )
        document = document.replace(
            '<a class="fr27-dashboard-cta" '
            'href="https://france2027.app/">',
            '<a class="fr27-dashboard-cta" '
            'href="https://france2027.app/en/">',
            1,
        )

        document, breadcrumb_count = re.subn(
            (
                r'(<nav class="candidate-breadcrumb"[^>]*>'
                r'<a href=")/candidates/(")'
            ),
            r'\1/en/candidates/\2',
            document,
            count=1,
        )

        if breadcrumb_count != 1:
            raise CandidateReferenceError(
                "English candidate breadcrumb route drifted"
            )

        document = re.sub(
            (
                r'(<a class="candidate-related-card" '
                r'href=")/candidates/'
            ),
            r'\1/en/candidates/',
            document,
        )

        document = document.replace(
            (
                '<a class="candidate-related-all" '
                'href="/candidates/">'
            ),
            (
                '<a class="candidate-related-all" '
                'href="/en/candidates/">'
            ),
            1,
        )

    return document


def _public_signal_number(value: int, lang: str) -> str:
    return f"{value:,}".replace(",", "\u202f") if lang == "fr" else f"{value:,}"


def _public_signal_source(url: Any, provider: str, label: str) -> str:
    """Only existing provider URLs become links; unavailable states invent none."""
    from urllib.parse import urlsplit
    if not isinstance(url, str):
        return ""
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return ""
    hosts, prefix = {
        "polymarket": ({"polymarket.com"}, "/event/"),
        "youtube": ({"www.youtube.com"}, "/channel/"),
        "bluesky": ({"bsky.app"}, "/profile/"),
    }[provider]
    if (parsed.scheme != "https" or parsed.hostname not in hosts or parsed.username
            or parsed.password or port not in (None, 443) or not parsed.path.startswith(prefix)):
        return ""
    return _source_link(url, label)


def _public_signal_freshness(row: dict, provider: str, lang: str) -> str:
    observed = row.get("observed_at")
    if not observed:
        return ""
    fr = lang == "fr"
    instant = datetime.fromisoformat(observed.replace("Z", "+00:00"))
    display = instant.strftime("%d/%m/%Y %H:%M UTC" if fr else "%d %b %Y %H:%M UTC")
    hook = ' data-polymarket-freshness' if provider == "polymarket" else ' data-public-signal-freshness'
    return (
        f'<span>{"Collecte FR27" if fr else "FR27 observation"} : '
        f'<time datetime="{_h(observed)}">{_h(display)}</time>. '
        f'<span{hook} data-observed-at="{_h(observed)}" '
        f'data-stale-after-hours="{row.get("stale_after_hours", 48)}" aria-live="polite">'
        f'{"Fraîcheur à vérifier (48 h)" if fr else "Check freshness (48h)"}</span></span>'
    )


def _candidate_info_tooltip(note_id: str, label: str, body: str, *, panel: bool = False) -> str:
    """Use the existing candidate section/panel info markup and its shared CSS behavior."""
    classes = "candidate-section-info-wrap" + (" candidate-panel-info-wrap" if panel else "")
    return (
        f'<span class="{classes}"><button class="candidate-section-info" type="button" '
        f'aria-label="{_h(label)}" aria-describedby="{_h(note_id)}">i</button>'
        f'<span class="candidate-section-tooltip" id="{_h(note_id)}" role="tooltip">{body}</span></span>'
    )


def _public_signal_card(provider: str, *, name: str, subtitle: str, value: str,
                        unit: str, support: str, method: str, source: str,
                        freshness: str, lang: str, unavailable: bool = False, trend: str = "") -> str:
    heading_id = "polymarket-label" if provider == "polymarket" else f"public-signal-{provider}-title"
    state = "unavailable" if unavailable else "observed"
    info = _candidate_info_tooltip(f"public-signal-{provider}-note",
        ("Méthode et provenance — " if lang == "fr" else "Method and provenance — ") + name,
        _h(method + method_note(provider, lang)) + ("<br><br>" + freshness if freshness else ""), panel=True)
    unit_html = f'<p class="candidate-public-signal-unit">{_h(unit)}</p>' if not unavailable else ""
    support_html = f'<p class="candidate-public-signal-support">{_h(support)}</p>' if support else ""
    return (
        f'<article class="candidate-panel candidate-public-signal" data-provider="{provider}" data-state="{state}" '
        f'aria-labelledby="{heading_id}">'
        f'<header class="candidate-panel-head"><div class="candidate-panel-title-row">'
        f'<h3 id="{heading_id}">{_h(name)}</h3>{info}</div></header>'
        '<div class="candidate-panel-body">'
        f'<p class="candidate-public-signal-subtitle">{_h(subtitle)}</p>'
        f'<p class="candidate-public-signal-value"><strong>{_h(value)}</strong></p>'
        f'{unit_html}{trend}{support_html}{source}</div></article>'
    )


def render_polymarket(payload: dict[str, Any], lang: str, histories=None) -> str:
    """The prediction-market peer card; percentages remain source probabilities."""
    row = payload.get("polymarket") or {}
    fr = lang == "fr"
    probability = row.get("implied_probability")
    available = row.get("status") == "observed" and type(probability) in (float, int)
    formatted = f"{probability * 100:.1f}" if available else ""
    value = ((formatted.replace(".", ",") + "\u00a0%" if fr else formatted + "%")
             if available else ("Indisponible" if fr else "Unavailable"))
    method = (
        "Vainqueur de l’élection, second tour inclus. Marché prédictif — ne constitue ni une intention de vote ni une prévision FR27. "
        "Valeur tierce, non calculée par FR27. Les participants ne sont pas un échantillon représentatif "
        "des électeurs français. La liquidité et les conditions de négociation peuvent influencer les prix. "
        "FR27 ne combine pas ce signal avec les sondages, Wikipédia, les médias, l’agenda ou d’autres "
        "éléments dans un score synthétique. Une absence ne signifie pas 0%."
        if fr else
        "Election winner, including any runoff. Prediction market — not voting intention and not an FR27 forecast. Third-party value, not "
        "calculated by FR27. Participants are not a representative sample of French voters. Liquidity "
        "and trading conditions may influence prices. FR27 does not combine this signal with polling, "
        "Wikipedia, media, agenda or other evidence into a synthetic score. Absence does not mean 0%."
    )
    return _public_signal_card("polymarket", name="Polymarket",
        subtitle="Marché prédictif" if fr else "Prediction market", value=value,
        unit="Probabilité implicite" if fr else "Implied probability",
        support="",
        method=method,
        source=_public_signal_source(row.get("source_url"), "polymarket", "Polymarket ↗") if available else "",
        freshness=_public_signal_freshness(row, "polymarket", lang), lang=lang, unavailable=not available,
        trend=render_movement("polymarket", payload.get("candidate_id"), row, histories, lang))


def render_public_signals(payload: dict[str, Any], lang: str, histories=None) -> str:
    """Three independent measures, adjacent to the unchanged Wikipedia section."""
    fr = lang == "fr"
    youtube = payload.get("youtube") or {}
    yt_observed = youtube.get("status") == "observed"
    hidden = yt_observed and youtube.get("hidden_subscriber_count") is True
    yt_value = (_public_signal_number(youtube["subscriber_count"], lang) if yt_observed and not hidden and youtube.get("subscriber_count") is not None
                else ("Abonnés masqués" if fr else "Subscribers hidden") if hidden
                else ("Chaîne officielle non établie" if fr else "Official channel not established")
                if youtube.get("status") in (None, "unavailable_no_channel")
                else ("Chaîne indisponible" if fr else "Channel unavailable"))
    yt_support = ""
    if yt_observed:
        if youtube.get("recent_window_complete") is True and youtube.get("uploads_last_7d") is not None:
            uploads = youtube["uploads_last_7d"]
            activity_label = (" vidéo publiée sur 7 j" if uploads == 1 else " vidéos publiées sur 7 j") if fr else (
                " upload in 7d" if uploads == 1 else " uploads in 7d")
            yt_support = _public_signal_number(uploads, lang) + activity_label
        elif youtube.get("recent_window_complete") is False:
            yt_support = "Activité récente partielle" if fr else "Recent activity incomplete"
    yt_card = _public_signal_card("youtube", name="YouTube",
        subtitle="Audience de la chaîne" if fr else "Channel audience", value=yt_value,
        unit="Abonnés" if fr else "Subscribers", support=yt_support,
        method=("Chaîne personnelle ou de campagne vérifiée à partir de sources officielles et identifiée par un ID stable. "
                "Abonnés de la chaîne officielle, pas un soutien électoral. YouTube arrondit le nombre d’abonnés "
                "à la baisse à trois chiffres significatifs. Les vidéos publiées dans les sept jours précédant la collecte "
                "sont comptées selon leur date de publication, bornes incluses, uniquement si la liste complète est vérifiée. "
                "Une activité partielle ne fournit pas de compte exact."
                if fr else "Reviewed personal/campaign channel established from first-party sources and pinned to a stable channel ID. "
                "Official-channel subscribers, not electoral support. YouTube rounds subscriber "
                "counts down to three significant figures. Uploads use video publication times within the seven days "
                "before observation, including both boundaries, only when the full playlist is verified. "
                "Incomplete activity does not provide an exact count."),
        source=_public_signal_source(youtube.get("channel_url"), "youtube",
            "Chaîne YouTube ↗" if fr else "YouTube channel ↗") if yt_observed else "",
        freshness=_public_signal_freshness(youtube, "youtube", lang), lang=lang, unavailable=not yt_observed or hidden or youtube.get("subscriber_count") is None,
        trend=render_movement("youtube", payload.get("candidate_id"), youtube, histories, lang))
    bluesky = payload.get("bluesky") or {}
    bsky_observed = bluesky.get("status") == "observed"
    bsky_value = (_public_signal_number(bluesky["followers_count"], lang) if bsky_observed else
        ("Données publiques non affichées" if fr else "Public data not displayed")
        if bluesky.get("status") == "unavailable_public_web_opt_out" else
        ("Compte indisponible" if fr else "Account unavailable")
        if bluesky.get("status") == "unavailable_account_missing" else
        ("Compte officiel non établi" if fr else "Official account not established"))
    bsky_card = _public_signal_card("bluesky", name="Bluesky",
        subtitle="Audience du compte" if fr else "Account audience", value=bsky_value,
        unit="Abonnés" if fr else "Followers", support="@" + bluesky["handle"] if bsky_observed else "",
        method=("Compte personnel ou de campagne vérifié à partir de sources officielles. "
                "Le DID identifie durablement le compte ; le handle peut changer. "
                "Abonnés du compte officiel sur Bluesky, pas des électeurs ou une mesure de soutien. "
                "Les préférences de non-affichage public sont respectées."
                if fr else "Reviewed personal/campaign account established from first-party sources. "
                "The DID is the persistent identity; the handle may change. "
                "Official-account followers on Bluesky, not voters or a measure of support. "
                "Public-web visibility opt-outs are respected."),
        source=_public_signal_source(bluesky.get("profile_url"), "bluesky",
            "Profil Bluesky ↗" if fr else "Bluesky profile ↗") if bsky_observed else "",
        freshness=_public_signal_freshness(bluesky, "bluesky", lang), lang=lang, unavailable=not bsky_observed,
        trend=render_movement("bluesky", payload.get("candidate_id"), bluesky, histories, lang))
    explanation = (
        "Ces indicateurs proviennent de sources indépendantes et ne mesurent pas la même chose. "
        "Ils ne constituent ni un score de popularité ni une intention de vote."
        if fr else "These indicators come from independent sources and do not measure the same thing. "
        "They are neither a popularity score nor voting intention."
    )
    info = _candidate_info_tooltip("public-signals-note",
        "Informations sur les signaux publics" if fr else "Public signals information", _h(explanation))
    return (
        '<section class="candidate-section candidate-public-signals" id="public-signals" aria-labelledby="public-signals-title">'
        '<header class="candidate-section-head"><div class="candidate-section-title-row">'
        f'<h2 id="public-signals-title">{"SIGNAUX PUBLICS" if fr else "PUBLIC SIGNALS"}</h2>{info}'
        '</div></header>'
        f'<div class="candidate-public-signals-grid">{render_polymarket(payload, lang, histories)}{yt_card}{bsky_card}</div>'
        '</section>'
    )


def render_html(
    payload: dict[str, Any],
    hud_metrics: dict[str, int] | None = None,
    *,
    lang: str = "fr",
    poll_wave_index: dict[tuple[Any, ...], dict[str, Any]] | None = None,
    root: Path = ROOT,
    signal_histories=None,
) -> bytes:
    if lang not in CANDIDATE_LOCALES:
        raise CandidateReferenceError(
            f"unsupported candidate locale: {lang}"
        )
    if signal_histories is None:
        signal_histories = load_signal_histories(root)
    if hud_metrics is None:
        hud_metrics = derive_hud_metrics(load_sources(ROOT))

    raw = _render_candidate_structure_html(
        payload,
        hud_metrics,
    ).decode("utf-8")

    raw = _candidate_apply_language_shell(
        raw,
        lang,
        payload,
    )

    if poll_wave_index is None:
        poll_wave_index = load_poll_wave_link_index(root)

    poll_history_directory = _render_poll_history_link_directory(
        payload,
        poll_wave_index,
        lang=lang,
    )

    if poll_history_directory:
        panel_marker = (
            '<article class="candidate-panel candidate-chart-panel '
            'candidate-poll-history-panel">'
        )
        panel_start = raw.find(panel_marker)
        body_start = raw.find(
            '<div class="candidate-panel-body">',
            panel_start,
        )
        body_end = raw.find("</div></article>", body_start)

        if panel_start < 0 or body_start < 0 or body_end < 0:
            raise CandidateReferenceError(
                "candidate poll-history directory insertion failed"
            )

        raw = (
            raw[:body_end]
            + poll_history_directory
            + raw[body_end:]
        )

    if lang == "fr":
        raw = raw.replace("<!-- candidate-public-signals -->", render_public_signals(payload, lang, signal_histories))
        return install_section_launcher(raw, lang).encode("utf-8")

    parser = _CandidateEnglishHTMLParser()
    parser.feed(raw)
    parser.close()
    rendered = "".join(parser.parts)

    # HTMLParser lowercases attribute names; SVG viewBox is case-sensitive.
    rendered = rendered.replace(
        " viewbox=",
        " viewBox=",
    )

    from candidate_hub import render_candidate_hud

    rendered, replacement_count = re.subn(
        r'<footer id="candidate-app-hud".*?</footer>',
        render_candidate_hud("en", hud_metrics["domains"]),
        rendered,
        count=1,
        flags=re.DOTALL,
    )
    if replacement_count != 1:
        raise CandidateReferenceError("candidate HUD replacement failed")

    # Source-originated h4 content remains in its published language.
    # These three h4 elements are product-interface labels.
    interface_h4 = {
        "P\u00c9RIM\u00c8TRE": "SCOPE",
        "PLACEMENT DE LA MENTION": "MENTION PLACEMENT",
        "PREMIER \u00c9DITEUR": "TOP PUBLISHER",
    }

    for fr_label, en_label in interface_h4.items():
        rendered = rendered.replace(
            f'<h4 lang="fr">{fr_label}</h4>',
            f"<h4>{en_label}</h4>",
        )

    candidate_id = payload["candidate"]["candidate_id"]
    expected_data_url = (
        f'"data_url":"/candidates/{candidate_id}/data.json"'
    )

    if expected_data_url not in rendered:
        raise CandidateReferenceError(
            "English candidate data URL drifted"
        )

    rendered = rendered.replace("<!-- candidate-public-signals -->", render_public_signals(payload, lang, signal_histories))
    return install_section_launcher(rendered, lang).encode("utf-8")


def build_all_active_artifacts(
    sources: dict[str, Any],
    root: Path = ROOT,
    *,
    site_root: Path | None = None,
    event_reference_date: date | None = None,
) -> dict[Path, bytes]:
    """Build current dossiers, retained archives and both generated hubs."""

    from candidate_hub import build_hub_model, render_hub

    validate_sources(sources, root)
    site_root = site_root or root
    if event_reference_date is None:
        event_reference_date = _event_reference_date()
    registry = sources["candidate_candidacy_status"]
    lifecycle = project_candidate_page_lifecycle(
        registry,
        site_root,
    )
    active_records = active_candidate_records(registry)
    active_projections = [
        build_projection(
            sources,
            root,
            candidate_id=record["candidate_id"],
            event_reference_date=event_reference_date,
            _sources_validated=True,
        )
        for record in active_records
    ]
    records_by_id = {
        record["candidate_id"]: record
        for record in registry["candidates"]
    }
    archived_projections = []

    for candidate_id in lifecycle["retained_archived_ids"]:
        data_path = (
            site_root
            / "candidates"
            / candidate_id
            / "data.json"
        )
        prior = json.loads(
            data_path.read_text(encoding="utf-8")
        )
        attention_snapshot = prior.get("attention")

        if not isinstance(attention_snapshot, dict):
            raise CandidateReferenceError(
                "retained archive lacks an attention snapshot: "
                f"{candidate_id}"
            )

        archived_projections.append(
            build_projection(
                sources,
                root,
                candidate_id=records_by_id[candidate_id][
                    "candidate_id"
                ],
                _sources_validated=True,
                _allow_archived=True,
                event_reference_date=event_reference_date,
                _attention_snapshot=attention_snapshot,
            )
        )

    projections = [
        *active_projections,
        *archived_projections,
    ]
    hud_metrics = derive_hud_metrics(sources)
    poll_wave_index = load_poll_wave_link_index(root)
    artifacts: dict[Path, bytes] = {}
    signal_histories = load_signal_histories(root)

    for projection in projections:
        candidate_id = projection["candidate_id"]
        artifacts[Path("candidates") / candidate_id / "data.json"] = (
            serialize_projection(projection)
        )
        artifacts[Path("candidates") / candidate_id / "index.html"] = render_html(
            projection,
            hud_metrics,
            lang="fr",
            poll_wave_index=poll_wave_index,
            root=root, signal_histories=signal_histories,
        )
        artifacts[
            Path("en") / "candidates" / candidate_id / "index.html"
        ] = render_html(
            projection,
            hud_metrics,
            lang="en",
            poll_wave_index=poll_wave_index,
            root=root, signal_histories=signal_histories,
        )

    hub_model = build_hub_model(
        registry,
        active_projections,
        sources["candidate_signals"],
        archived_projections=archived_projections,
    )
    artifacts[Path("candidates") / "index.html"] = render_hub(
        hub_model,
        lang="fr",
        favicon_markup=FR27_FAVICON_MARKUP,
        og_image=DEFAULT_OG_IMAGE,
        hud_metrics=hud_metrics,
    )
    artifacts[Path("en") / "candidates" / "index.html"] = render_hub(
        hub_model,
        lang="en",
        favicon_markup=FR27_FAVICON_MARKUP,
        og_image=DEFAULT_OG_IMAGE,
        hud_metrics=hud_metrics,
    )
    return artifacts


def prune_candidate_dossier_directories(
    output_root: Path,
    candidate_ids: Iterable[str],
) -> None:
    """Remove only lifecycle-classified candidate dossier directories."""

    output_root = output_root.resolve()
    parents = (
        (output_root / "candidates").resolve(),
        (output_root / "en" / "candidates").resolve(),
    )

    for candidate_id in candidate_ids:
        if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", candidate_id):
            raise CandidateReferenceError(
                f"unsafe candidate directory identifier: {candidate_id!r}"
            )

        for parent in parents:
            target = (parent / candidate_id).resolve()

            if target.parent != parent:
                raise CandidateReferenceError(
                    f"unsafe candidate directory target: {target}"
                )

            if target.exists():
                shutil.rmtree(target)
                print(f"pruned {target}")



def _newline_equivalent(left: bytes, right: bytes) -> bool:
    """Compare generated text while ignoring CRLF/LF checkout conversion."""
    return left.replace(b"\r\n", b"\n") == right.replace(b"\r\n", b"\n")


def atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH)
    parser.add_argument("--html-output", type=Path, default=HTML_OUTPUT_PATH)
    parser.add_argument("--html-output-en", type=Path, default=HTML_OUTPUT_PATH_EN)
    parser.add_argument(
        "--all-active",
        action="store_true",
        help="generate every active FR/EN dossier plus both Candidates hubs",
    )
    parser.add_argument(
        "--site-output-root",
        type=Path,
        help="destination root for --all-active (defaults to --root)",
    )
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--event-reference-date", type=_parse_event_reference_date,
        help="Paris civil date pinned for a new candidate publication transaction",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    event_reference_date = args.event_reference_date
    pinned = os.environ.get("CANDIDATE_EVENT_REFERENCE_DATE")
    if event_reference_date is None and pinned is not None:
        event_reference_date = _parse_event_reference_date(pinned)
    sources = load_sources(args.root)

    if args.all_active:
        output_root = args.site_output_root or args.root
        if not output_root.is_absolute():
            output_root = args.root / output_root
        lifecycle = project_candidate_page_lifecycle(
            sources["candidate_candidacy_status"],
            output_root,
        )
        if args.check:
            represented = snapshot_event_reference_date(
                output_root, lifecycle["published_ids"],
            )
            if event_reference_date is not None and represented != event_reference_date:
                raise CandidateReferenceError("candidate snapshot event reference date mismatch")
            event_reference_date = represented
        artifacts = build_all_active_artifacts(
            sources,
            args.root,
            site_root=output_root,
            event_reference_date=event_reference_date,
        )

        if args.check:
            if lifecycle["prunable_ids"]:
                raise SystemExit(
                    "stale candidate dossier directories: "
                    + ", ".join(lifecycle["prunable_ids"])
                )

            for relative_path, content in artifacts.items():
                target = output_root / relative_path
                if (
                    not target.exists()
                    or not _newline_equivalent(target.read_bytes(), content)
                ):
                    raise SystemExit(f"stale generated candidate artifact: {target}")
            active_count = len(
                active_candidate_records(sources["candidate_candidacy_status"])
            )
            archived_count = len(
                lifecycle["retained_archived_ids"]
            )
            print(
                "all-active candidate artifacts are current: "
                f"{active_count} FR + {active_count} EN dossiers, "
                f"{archived_count} retained archive dossiers and 2 hubs"
            )
            return 0

        prune_candidate_dossier_directories(
            output_root,
            lifecycle["prunable_ids"],
        )

        for relative_path, content in artifacts.items():
            target = output_root / relative_path
            # Preserve unchanged projection bytes (including checkout newlines)
            # during presentation-only builds.
            if target.exists() and _newline_equivalent(target.read_bytes(), content):
                continue
            atomic_write(target, content)
            print(f"wrote {target}")
        return 0

    output = args.output if args.output.is_absolute() else args.root / args.output
    if args.check:
        represented = _parse_event_reference_date(_load(output)["events"]["reference_date"])
        if event_reference_date is not None and represented != event_reference_date:
            raise CandidateReferenceError("candidate snapshot event reference date mismatch")
        event_reference_date = represented
    serialized = serialize_projection(build_projection(
        sources, args.root, event_reference_date=event_reference_date,
    ))
    projection = json.loads(serialized)
    hud_metrics = derive_hud_metrics(sources)
    poll_wave_index = load_poll_wave_link_index(args.root)
    signal_histories = load_signal_histories(args.root)
    rendered_html = render_html(
        projection,
        hud_metrics,
        lang="fr",
        poll_wave_index=poll_wave_index,
        root=args.root, signal_histories=signal_histories,
    )
    rendered_html_en = render_html(
        projection,
        hud_metrics,
        lang="en",
        poll_wave_index=poll_wave_index,
        root=args.root, signal_histories=signal_histories,
    )
    html_output = (
        args.html_output if args.html_output.is_absolute() else args.root / args.html_output
    )
    html_output_en = (
        args.html_output_en
        if args.html_output_en.is_absolute()
        else args.root / args.html_output_en
    )
    if args.check:
        if not output.exists() or output.read_bytes() != serialized:
            raise SystemExit(f"stale candidate reference projection: {output}")
        if (
            not html_output.exists()
            or not _newline_equivalent(html_output.read_bytes(), rendered_html)
        ):
            raise SystemExit(f"stale candidate reference HTML: {html_output}")
        if (
            not html_output_en.exists()
            or not _newline_equivalent(html_output_en.read_bytes(), rendered_html_en)
        ):
            raise SystemExit(f"stale English candidate reference HTML: {html_output_en}")
        print(f"candidate reference projection and bilingual HTML are current: {output}")
        return 0
    atomic_write(output, serialized)
    atomic_write(html_output, rendered_html)
    atomic_write(html_output_en, rendered_html_en)
    print(f"wrote {output}")
    print(f"wrote {html_output}")
    print(f"wrote {html_output_en}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
