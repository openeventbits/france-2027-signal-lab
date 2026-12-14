"""Build the active runoff projection from the intact second-round archive."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from candidate_candidacy_status import (
    active_candidate_ids,
    candidate_registry_by_alias,
    load_candidate_candidacy_status,
)
from candidate_identity import normalized_candidate_key
from live_projection_io import atomic_write
from poll_contract import normalize_identity


ROOT = Path(__file__).resolve().parent


def derive_closest_tested_runoff(events: list[dict]) -> dict:
    """Derive agreement from exact common matchups in the newest valid window."""
    current_events = [
        event for event in events if event["source_scope"] == "current_tested"
    ]
    windows: dict[tuple[str, str], list[dict]] = {}
    for event in current_events:
        window = (event["fieldwork_start"], event["fieldwork_end"])
        windows.setdefault(window, []).append(event)

    selected_window: tuple[str, str] | None = None
    selected_by_pollster: dict[str, dict[str, dict]] = {}
    common_keys: set[str] = set()
    for window in sorted(windows, key=lambda item: (item[1], item[0]), reverse=True):
        by_pollster: dict[str, dict[str, dict]] = {}
        duplicate = False
        for event in windows[window]:
            pollster_events = by_pollster.setdefault(event["pollster"], {})
            if event["matchup_key"] in pollster_events:
                duplicate = True
                break
            pollster_events[event["matchup_key"]] = event
        if duplicate:
            raise ValueError(
                f"duplicate pollster/matchup record in fieldwork window {window}"
            )
        if len(by_pollster) < 2:
            continue
        if any(len(pollster_events) < 2 for pollster_events in by_pollster.values()):
            continue
        intersection = set.intersection(
            *(set(pollster_events) for pollster_events in by_pollster.values())
        )
        if len(intersection) < 2:
            continue
        selected_window = window
        selected_by_pollster = by_pollster
        common_keys = intersection
        break

    if selected_window is None:
        return {
            "status": "insufficient",
            "message": (
                "No recent common testing window has enough pollsters and "
                "matchups."
            ),
            "secondary_message": None,
            "fieldwork_window": None,
            "pollster_count": 0,
            "common_matchup_count": 0,
            "selected_matchup": None,
            "pollsters": [],
            "common_matchups": [],
        }

    pollster_names = sorted(selected_by_pollster, key=normalize_identity)
    closest_keys: dict[str, list[str]] = {}
    for pollster in pollster_names:
        common_events = selected_by_pollster[pollster]
        minimum = min(common_events[key]["margin"] for key in common_keys)
        closest_keys[pollster] = sorted(
            key
            for key in common_keys
            if common_events[key]["margin"] == minimum
        )

    if any(len(keys) > 1 for keys in closest_keys.values()):
        status = "ambiguous"
    elif len({keys[0] for keys in closest_keys.values()}) == 1:
        status = "agree"
    else:
        status = "split"

    selected_key = closest_keys[pollster_names[0]][0] if status == "agree" else None
    if status == "agree" and len(pollster_names) == 2:
        message = "Both pollsters agree this is the closest tested runoff"
    elif status == "agree":
        message = (
            f"All {len(pollster_names)} pollsters agree this is the closest "
            "tested runoff"
        )
    elif status == "split":
        message = "Pollsters identify different closest tested runoffs"
    else:
        message = "At least one pollster has a tie for the closest tested runoff"

    secondary_message = None
    if status == "agree" and selected_key is not None:
        selected_margins = {
            selected_by_pollster[pollster][selected_key]["margin"]
            for pollster in pollster_names
        }
        if len(selected_margins) > 1:
            secondary_message = "Same closest matchup, different distance."

    def result_record(event: dict) -> dict:
        return {
            "event_id": event["event_id"],
            "pollster": event["pollster"],
            "candidates": event["candidates"],
            "margin": event["margin"],
            "source_url": event["source_url"],
        }

    common_matchups: list[dict] = []
    for matchup_key in sorted(common_keys):
        representative = selected_by_pollster[pollster_names[0]][matchup_key]
        common_matchups.append(
            {
                "matchup_key": matchup_key,
                "candidates": [
                    candidate["name"] for candidate in representative["candidates"]
                ],
                "results": [
                    result_record(selected_by_pollster[pollster][matchup_key])
                    for pollster in pollster_names
                ],
            }
        )

    pollsters = []
    for pollster in pollster_names:
        pollsters.append(
            {
                "pollster": pollster,
                "closest_matchups": [
                    {
                        "matchup_key": key,
                        "candidates": [
                            candidate["name"]
                            for candidate in selected_by_pollster[pollster][key][
                                "candidates"
                            ]
                        ],
                        "result": result_record(
                            selected_by_pollster[pollster][key]
                        ),
                    }
                    for key in closest_keys[pollster]
                ],
            }
        )

    selected_matchup = None
    if selected_key is not None:
        representative = selected_by_pollster[pollster_names[0]][selected_key]
        selected_matchup = {
            "matchup_key": selected_key,
            "candidates": [
                candidate["name"] for candidate in representative["candidates"]
            ],
            "results": [
                result_record(selected_by_pollster[pollster][selected_key])
                for pollster in pollster_names
            ],
        }

    return {
        "status": status,
        "message": message,
        "secondary_message": secondary_message,
        "fieldwork_window": {
            "start": selected_window[0],
            "end": selected_window[1],
        },
        "pollster_count": len(pollster_names),
        "common_matchup_count": len(common_keys),
        "selected_matchup": selected_matchup,
        "pollsters": pollsters,
        "common_matchups": common_matchups,
    }


def build_runoff_projection(archive: dict, registry: dict | None = None) -> dict:
    """Select active observations before computing any runoff comparison."""
    if registry is None:
        registry = load_candidate_candidacy_status(ROOT / "candidate_candidacy_status.json")
    active_ids = set(active_candidate_ids(registry))
    active_aliases = {
        alias: record["candidate_id"]
        for alias, record in candidate_registry_by_alias(registry).items()
        if record["candidate_id"] in active_ids
    }
    eligible = []
    for event in archive["events"]:
        participants = {
            active_aliases.get(normalized_candidate_key(candidate["name"]))
            for candidate in event["candidates"]
        }
        if None not in participants and len(participants) == 2:
            eligible.append(event)

    return {
        "schema_version": "1.0",
        "generated_at": archive["generated_at"],
        **derive_closest_tested_runoff(eligible),
        "active_event_ids": sorted(event["event_id"] for event in eligible),
        "source": archive["source"],
        "disclosure": (
            "Uses exact reported scores and margins for common matchups in one "
            "shared fieldwork window. No averages, combined scores, synthetic "
            "margins, win probabilities, or forecasts are calculated."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    archive = json.loads((ROOT / "second_round_polls.json").read_bytes())
    output = ROOT / "closest_tested_runoff.json"
    content = json.dumps(build_runoff_projection(archive), ensure_ascii=False, indent=2) + "\n"
    if args.check:
        if output.read_text(encoding="utf-8") != content:
            raise SystemExit("Active runoff projection is out of date")
    else:
        atomic_write(output, content.encode("utf-8"))


if __name__ == "__main__":
    main()
