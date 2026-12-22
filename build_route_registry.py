from __future__ import annotations

import argparse
import hashlib
import html as html_module
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any
from introduction_links import ROUTES as INTRODUCTIONS
from poll_source_tables import published_source_pages
from poll_studies import compatibility_routes

from agenda_page_contract import AgendaPageContractError, validate_agenda_manifest
from candidate_page_contract import project_candidate_route_index
from issue_page_contract import IssuePageContractError, validate_issue_manifest


ROOT = Path(__file__).resolve().parent
REGISTRY_PATH = ROOT / "route_registry.json"
POLL_MANIFEST_PATH = ROOT / "poll_pages_manifest.json"
CANDIDATE_REGISTRY_PATH = ROOT / "candidate_candidacy_status.json"
ISSUE_MANIFEST_PATH = ROOT / "issue_pages_manifest.json"
AGENDA_MANIFEST_PATH = ROOT / "agenda_pages_manifest.json"

SCHEMA_VERSION = "1.0"
BASE_URL = "https://france2027.app"


class RouteRegistryError(ValueError):
    pass


def _load_json(path: Path | str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile(
        mode="wb",
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as handle:
        temporary = Path(handle.name)
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())

    try:
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _validate_date(value: str) -> str:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise RouteRegistryError(
            f"Invalid effective date: {value!r}"
        )
    return value


def _canonical_url(path: str) -> str:
    if not path.startswith("/"):
        raise RouteRegistryError(
            f"Canonical route must begin with '/': {path!r}"
        )
    return f"{BASE_URL}{path}"


def _source_file(path: str) -> Path:
    if path == "/":
        return Path("index.html")

    return Path(path.strip("/")) / "index.html"


def _extract_title(document: str) -> str:
    match = re.search(
        r"<title>(.*?)</title>",
        document,
        flags=re.IGNORECASE | re.DOTALL,
    )

    if match is None:
        raise RouteRegistryError(
            "Registered page has no <title>."
        )

    title = html_module.unescape(
        re.sub(r"\s+", " ", match.group(1)).strip()
    )

    if not title:
        raise RouteRegistryError(
            "Registered page has an empty <title>."
        )

    return title


def _extract_description(document: str) -> str:
    patterns = (
        r'<meta\s+name="description"\s+content="([^"]+)"',
        r'<meta\s+content="([^"]+)"\s+name="description"',
    )

    for pattern in patterns:
        match = re.search(
            pattern,
            document,
            flags=re.IGNORECASE | re.DOTALL,
        )

        if match is not None:
            description = html_module.unescape(
                re.sub(r"\s+", " ", match.group(1)).strip()
            )

            if description:
                return description

    raise RouteRegistryError(
        "Registered page has no non-empty meta description."
    )


def _validate_canonical(
    document: str,
    expected_url: str,
    *,
    source_file: Path,
) -> None:
    pattern = re.compile(
        r'<link\s+rel="canonical"\s+href="([^"]+)"',
        flags=re.IGNORECASE,
    )

    matches = pattern.findall(document)

    if matches != [expected_url]:
        raise RouteRegistryError(
            f"{source_file.as_posix()}: canonical mismatch; "
            f"expected exactly {expected_url!r}, got {matches!r}"
        )


def _semantic_html_bytes(data: bytes) -> bytes:
    """
    Hash meaningful page content without global HUD counters whose
    updates should not make every historical route appear modified.
    """

    from social_preview import semantic_head
    text = semantic_head(data.decode("utf-8").replace("\r\n", "\n"))

    patterns = (
        (
            r'(<strong\s+id="fr27-hud-polls-value">)'
            r'.*?'
            r'(</strong>)',
            r"\g<1>__POLL_COUNT__\g<2>",
        ),
        (
            r'(<strong\s+id="fr27-hud-domains-value">)'
            r'.*?'
            r'(</strong>)',
            r"\g<1>__DOMAIN_COUNT__\g<2>",
        ),
    )

    for pattern, replacement in patterns:
        text = re.sub(
            pattern,
            replacement,
            text,
            flags=re.IGNORECASE | re.DOTALL,
        )

    text = re.sub(
        r'https://france2027\.app/assets/og-cover\.png'
        r'(?:\?v=[^"&<\s]+)?',
        (
            "https://france2027.app/assets/"
            "og-cover.png?v=__OG_VERSION__"
        ),
        text,
        flags=re.IGNORECASE,
    )

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # A shared consent script does not represent an editorial update.
    text = text.replace('  <script src="/assets/fr27-analytics.js" defer></script>\n', '')
    # This shared launcher row adds a destination without modifying existing
    # page content. Keep their stored semantic hashes and sitemap dates stable.
    text = re.sub(
        r'^ *<a class="fr27-section-row"[^>]*data-section-family="analysis"[^>]*>[^\n]*</a>\n',
        "",
        text,
        flags=re.MULTILINE,
    )

    return text.encode("utf-8")


def _content_hash(path: Path) -> str:
    return hashlib.sha256(
        _semantic_html_bytes(path.read_bytes())
    ).hexdigest()


def _semantic_json_bytes(path: Path) -> bytes:
    """
    Canonicalize JSON so formatting, indentation and object-key ordering
    do not alter a route's semantic content hash.
    """

    payload = json.loads(
        path.read_text(encoding="utf-8")
    )

    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _semantic_text_bytes(path: Path) -> bytes:
    """
    Normalize line endings for semantic text dependencies.
    """

    text = path.read_text(encoding="utf-8")

    text = (
        text
        .replace("\r\n", "\n")
        .replace("\r", "\n")
    )

    return text.encode("utf-8")


def _polling_hub_content_hash(
    *,
    root: Path,
    source_path: Path,
) -> str:
    """
    Polling Lab hub content is rendered from both its HTML shell and
    published explorer/runtime dependencies.

    CSS is intentionally excluded: cosmetic changes must not advance
    sitemap lastmod.
    """

    explorer_path = root / "poll_explorer.json"
    runtime_path = root / "assets" / "polling-lab.js"

    for dependency in (
        explorer_path,
        runtime_path,
    ):
        if not dependency.exists():
            raise RouteRegistryError(
                "Polling Lab semantic dependency missing: "
                f"{dependency.relative_to(root).as_posix()}"
            )

    components = (
        (
            "html",
            _semantic_html_bytes(
                source_path.read_bytes()
            ),
        ),
        (
            "poll_explorer",
            _semantic_json_bytes(
                explorer_path
            ),
        ),
        (
            "polling_lab_js",
            _semantic_text_bytes(
                runtime_path
            ),
        ),
    )

    digest = hashlib.sha256()

    for label, content in components:
        encoded_label = label.encode("utf-8")

        digest.update(
            len(encoded_label).to_bytes(
                4,
                byteorder="big",
            )
        )
        digest.update(encoded_label)

        digest.update(
            len(content).to_bytes(
                8,
                byteorder="big",
            )
        )
        digest.update(content)

    return digest.hexdigest()


def _candidate_detail_content_hash(
    *,
    root: Path,
    source_path: Path,
    candidate_id: str,
) -> str:
    """Hash rendered detail HTML plus its canonical published projection.

    CSS is intentionally excluded so cosmetic-only changes do not advance a
    candidate route's semantic ``lastmod``.
    """

    data_path = (
        root
        / "candidates"
        / candidate_id
        / "data.json"
    )

    if not data_path.exists():
        raise RouteRegistryError(
            "Candidate semantic dependency missing: "
            f"{data_path.relative_to(root).as_posix()}"
        )

    components = (
        (
            "html",
            _semantic_html_bytes(source_path.read_bytes()),
        ),
        (
            "candidate_projection",
            _semantic_json_bytes(data_path),
        ),
    )
    digest = hashlib.sha256()

    for label, content in components:
        encoded_label = label.encode("utf-8")
        digest.update(
            len(encoded_label).to_bytes(4, byteorder="big")
        )
        digest.update(encoded_label)
        digest.update(
            len(content).to_bytes(8, byteorder="big")
        )
        digest.update(content)

    return digest.hexdigest()


def _route_content_hash(
    *,
    route: dict[str, Any],
    root: Path,
    source_path: Path,
) -> str:
    if (
        route.get("family") == "polls"
        and route.get("kind") == "hub"
    ):
        return _polling_hub_content_hash(
            root=root,
            source_path=source_path,
        )

    if (
        route.get("family") == "candidates"
        and route.get("kind")
        in {"candidate-detail", "candidate-archive"}
    ):
        return _candidate_detail_content_hash(
            root=root,
            source_path=source_path,
            candidate_id=route["entity_id"],
        )

    return _content_hash(source_path)


def _route_pair(
    *,
    route_key: str,
    family: str,
    kind: str,
    entity_id: str,
    path_fr: str,
    path_en: str,
) -> list[dict[str, Any]]:
    return [
        {
            "route_id": f"{route_key}:fr",
            "route_key": route_key,
            "family": family,
            "kind": kind,
            "entity_id": entity_id,
            "language": "fr",
            "path": path_fr,
            "alternate_fr": path_fr,
            "alternate_en": path_en,
            "x_default": path_fr,
        },
        {
            "route_id": f"{route_key}:en",
            "route_key": route_key,
            "family": family,
            "kind": kind,
            "entity_id": entity_id,
            "language": "en",
            "path": path_en,
            "alternate_fr": path_fr,
            "alternate_en": path_en,
            "x_default": path_fr,
        },
    ]


def discover_routes(
    poll_manifest: dict[str, Any],
    candidate_registry: dict[str, Any] | None = None,
    *,
    root: Path = ROOT,
    issue_manifest: dict[str, Any] | None = None,
    agenda_manifest: dict[str, Any] | None = None,
    candidate_and_core_only: bool = False,
    core_only: bool = False,
) -> list[dict[str, Any]]:
    routes: list[dict[str, Any]] = []

    routes.extend(
        _route_pair(
            route_key="home",
            family="core",
            kind="home",
            entity_id="home",
            path_fr="/",
            path_en="/en/",
        )
    )

    # Core pairs are regenerated in both full and candidate-only transactions.
    routes.extend(
        _route_pair(
            route_key="introduction",
            family="core",
            kind="introduction",
            entity_id="introduction",
            path_fr=INTRODUCTIONS["fr"],
            path_en=INTRODUCTIONS["en"],
        )
    )

    if core_only:
        return routes

    routes.extend(
        _route_pair(
            route_key="candidates",
            family="candidates",
            kind="hub",
            entity_id="candidates",
            path_fr="/candidates/",
            path_en="/en/candidates/",
        )
    )

    if candidate_registry is None:
        candidate_registry = _load_json(
            root / "candidate_candidacy_status.json"
        )

    candidate_index = project_candidate_route_index(
        candidate_registry,
        root,
    )

    for candidate in candidate_index["candidates"]:
        candidate_id = candidate["candidate_id"]
        routes.extend(
            _route_pair(
                route_key=f"candidate:{candidate_id}",
                family="candidates",
                kind=(
                    "candidate-detail"
                    if candidate["lifecycle"] == "active"
                    else "candidate-archive"
                ),
                entity_id=candidate_id,
                path_fr=candidate["routes"]["fr"],
                path_en=candidate["routes"]["en"],
            )
        )

    if candidate_and_core_only:
        return routes

    from build_analysis_pages import CONTENT as ANALYSIS_CONTENT, archive_paths, article_paths, publications

    if (root / ANALYSIS_CONTENT / "publications.json").is_file():
        archive = archive_paths()
        routes.extend(_route_pair(
            route_key="analysis", family="analysis", kind="hub", entity_id="analysis",
            path_fr=archive["fr"], path_en=archive["en"],
        ))
        for publication in publications(root):
            paths = article_paths(publication)
            routes.extend(_route_pair(
                route_key=f"analysis:{publication['id']}", family="analysis",
                kind="analysis-article", entity_id=publication["id"],
                path_fr=paths["fr"], path_en=paths["en"],
            ))

    routes.extend(
        _route_pair(
            route_key="polling-lab",
            family="polls",
            kind="hub",
            entity_id="polling-lab",
            path_fr="/sondages/",
            path_en="/en/sondages/",
        )
    )

    pages = poll_manifest.get("pages")

    if not isinstance(pages, list):
        raise RouteRegistryError(
            "poll_pages_manifest.json has no pages array."
        )

    for page in pages:
        if not isinstance(page, dict):
            raise RouteRegistryError(
                "Malformed poll page manifest entry."
            )

        wave_id = page.get("wave_id")
        path_fr = page.get("page_path_fr")
        path_en = page.get("page_path_en")

        if not all(
            isinstance(value, str) and value
            for value in (wave_id, path_fr, path_en)
        ):
            raise RouteRegistryError(
                "Poll page manifest entry lacks route identity."
            )

        routes.extend(
            _route_pair(
                route_key=f"poll-wave:{wave_id}",
                family="polls",
                kind="poll-wave",
                entity_id=wave_id,
                path_fr=path_fr,
                path_en=path_en,
            )
        )

    source_pages = poll_manifest.get("source_pages", [])
    if "source_pages" in poll_manifest and source_pages != published_source_pages():
        raise RouteRegistryError("Unreviewed source-evidence routes in poll manifest")
    for page in source_pages:
        routes.extend(_route_pair(
            route_key=f"poll-source:{page['source_table_id']}",
            family="polls", kind="poll-source-evidence",
            entity_id=page["source_table_id"],
            path_fr=page["page_path_fr"], path_en=page["page_path_en"],
        ))

    if issue_manifest is None:
        issue_manifest = _load_json(
            root / "issue_pages_manifest.json"
        )

    validate_issue_manifest(issue_manifest)

    hubs = issue_manifest["hubs"]
    routes.extend(
        _route_pair(
            route_key="issues-lab",
            family="issues",
            kind="hub",
            entity_id="issues-lab",
            path_fr=hubs["fr"],
            path_en=hubs["en"],
        )
    )

    history_hubs = issue_manifest.get("history_hubs")

    if not isinstance(history_hubs, dict):
        raise RouteRegistryError(
            "Issue manifest has no historical hub pair."
        )

    routes.extend(
        _route_pair(
            route_key="issues-history",
            family="issues",
            kind="history-hub",
            entity_id="issues-history",
            path_fr=history_hubs["fr"],
            path_en=history_hubs["en"],
        )
    )

    for page in issue_manifest["pages"]:
        issue_id = page["issue_id"]

        routes.extend(
            _route_pair(
                route_key=f"issue:{issue_id}",
                family="issues",
                kind="issue-detail",
                entity_id=issue_id,
                path_fr=page["page_path_fr"],
                path_en=page["page_path_en"],
            )
        )

        routes.extend(
            _route_pair(
                route_key=f"issue-history:{issue_id}",
                family="issues",
                kind="issue-history-detail",
                entity_id=issue_id,
                path_fr=page["history_page_path_fr"],
                path_en=page["history_page_path_en"],
            )
        )

    if agenda_manifest is None:
        agenda_manifest = _load_json(
            root / "agenda_pages_manifest.json"
        )

    validate_agenda_manifest(agenda_manifest)

    agenda_hubs = agenda_manifest["hubs"]
    routes.extend(
        _route_pair(
            route_key="agenda-lab",
            family="agenda",
            kind="hub",
            entity_id="agenda-lab",
            path_fr=agenda_hubs["fr"],
            path_en=agenda_hubs["en"],
        )
    )

    agenda_history_hubs = agenda_manifest["history_hubs"]
    routes.extend(
        _route_pair(
            route_key="agenda-history",
            family="agenda",
            kind="history-hub",
            entity_id="agenda-history",
            path_fr=agenda_history_hubs["fr"],
            path_en=agenda_history_hubs["en"],
        )
    )

    for page in agenda_manifest["pages"]:
        topic_id = page["topic_id"]

        routes.extend(
            _route_pair(
                route_key=f"agenda:{topic_id}",
                family="agenda",
                kind="agenda-detail",
                entity_id=topic_id,
                path_fr=page["page_path_fr"],
                path_en=page["page_path_en"],
            )
        )

        routes.extend(
            _route_pair(
                route_key=f"agenda-history:{topic_id}",
                family="agenda",
                kind="agenda-history-detail",
                entity_id=topic_id,
                path_fr=page["history_page_path_fr"],
                path_en=page["history_page_path_en"],
            )
        )

    return routes


def _snapshot_route(route: dict[str, Any], root: Path) -> dict[str, Any]:
    relative_source = _source_file(route["path"])
    absolute_source = root / relative_source
    if not absolute_source.exists():
        raise RouteRegistryError(f"Registered page missing: {relative_source.as_posix()}")

    canonical_url = _canonical_url(route["path"])
    document = absolute_source.read_text(encoding="utf-8")
    _validate_canonical(document, canonical_url, source_file=relative_source)

    return {
        **route,
        "canonical_url": canonical_url,
        "alternate_url_fr": _canonical_url(route["alternate_fr"]),
        "alternate_url_en": _canonical_url(route["alternate_en"]),
        "x_default_url": _canonical_url(route["x_default"]),
        "source_file": relative_source.as_posix(),
        "title": _extract_title(document),
        "description": _extract_description(document),
        "content_sha256": _route_content_hash(
            route=route, root=root, source_path=absolute_source,
        ),
    }


def current_snapshot(
    *,
    root: Path,
    poll_manifest_path: Path,
    candidate_registry_path: Path = CANDIDATE_REGISTRY_PATH,
    issue_manifest_path: Path = ISSUE_MANIFEST_PATH,
    agenda_manifest_path: Path = AGENDA_MANIFEST_PATH,
    candidate_and_core_only: bool = False,
    core_only: bool = False,
) -> list[dict[str, Any]]:
    partial = candidate_and_core_only or core_only
    poll_manifest = {} if partial else _load_json(poll_manifest_path)
    candidate_registry = None if core_only else _load_json(candidate_registry_path)
    issue_manifest = None if partial else _load_json(issue_manifest_path)
    agenda_manifest = None if partial else _load_json(agenda_manifest_path)
    routes = discover_routes(
        poll_manifest,
        candidate_registry,
        root=root,
        issue_manifest=issue_manifest,
        agenda_manifest=agenda_manifest,
        candidate_and_core_only=candidate_and_core_only,
        core_only=core_only,
    )

    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    snapshot: list[dict[str, Any]] = []

    for route in routes:
        route_id = route["route_id"]

        if route_id in seen_ids:
            raise RouteRegistryError(
                f"Duplicate route id: {route_id}"
            )
        seen_ids.add(route_id)

        canonical_url = _canonical_url(route["path"])

        if canonical_url in seen_urls:
            raise RouteRegistryError(
                f"Duplicate canonical URL: {canonical_url}"
            )
        seen_urls.add(canonical_url)

        snapshot.append(_snapshot_route(route, root))

    snapshot.sort(
        key=lambda item: (
            item["family"],
            item["route_key"],
            item["language"],
        )
    )

    return snapshot


def compatibility_snapshot(*, root, poll_manifest_path):
    """Audit legacy files separately; canonical route/search counts exclude them."""
    manifest = _load_json(poll_manifest_path)
    expected = compatibility_routes(manifest.get("pages", []))
    if manifest.get("compatibility_pages", []) != expected:
        raise RouteRegistryError("Reviewed poll compatibility routes changed")
    records = []
    for page in expected:
        for language in ("fr", "en"):
            relative = _source_file(page[f"page_path_{language}"])
            source = root / relative
            document = source.read_text(encoding="utf-8")
            target = _canonical_url(page[f"canonical_path_{language}"])
            _validate_canonical(document, target, source_file=relative)
            if '<meta name="robots" content="noindex,follow">' not in document:
                raise RouteRegistryError("Poll compatibility page must not be indexed")
            event_ids = page.get("canonical_scenario_event_ids", page["legacy_scenario_event_ids"])
            if "canonical_scenario_event_ids" in page:
                target_file = root / _source_file(page[f"canonical_path_{language}"])
                canonical_document = target_file.read_text(encoding="utf-8")
                if any(f'id="scenario-{event_id}"' not in canonical_document for event_id in event_ids):
                    raise RouteRegistryError("Canonical polling permalink anchor missing")
            for event_id in event_ids:
                if f'{target}#scenario-{event_id}' not in document:
                    raise RouteRegistryError("Poll compatibility scenario destination missing")
            records.append({"path": page[f"page_path_{language}"],
                            "canonical_url": target, "language": language,
                            "source_file": relative.as_posix(),
                            "content_sha256": hashlib.sha256(document.encode()).hexdigest()})
    return records


def build_registry(
    *,
    root: Path = ROOT,
    poll_manifest_path: Path = POLL_MANIFEST_PATH,
    candidate_registry_path: Path = CANDIDATE_REGISTRY_PATH,
    issue_manifest_path: Path = ISSUE_MANIFEST_PATH,
    agenda_manifest_path: Path = AGENDA_MANIFEST_PATH,
    existing_registry_path: Path = REGISTRY_PATH,
    effective_date: str,
    candidate_and_core_only: bool = False,
    core_only: bool = False,
) -> dict[str, Any]:
    effective_date = _validate_date(effective_date)
    refreshed_families = {"core"} if core_only else (
        {"core", "candidates"} if candidate_and_core_only else None
    )

    snapshot = current_snapshot(
        root=root,
        poll_manifest_path=poll_manifest_path,
        candidate_registry_path=candidate_registry_path,
        issue_manifest_path=issue_manifest_path,
        agenda_manifest_path=agenda_manifest_path,
        candidate_and_core_only=candidate_and_core_only,
        core_only=core_only,
    )

    previous_by_id: dict[str, dict[str, Any]] = {}
    previous = {}
    if refreshed_families and not existing_registry_path.exists():
        raise RouteRegistryError("partial refresh requires the existing published route registry")

    if existing_registry_path.exists():
        previous = _load_json(existing_registry_path)

        for item in previous.get("routes", []):
            if isinstance(item, dict):
                route_id = item.get("route_id")
                if isinstance(route_id, str):
                    previous_by_id[route_id] = item

    routes: list[dict[str, Any]] = []

    for item in snapshot:
        prior = previous_by_id.get(item["route_id"])

        preserve = (
            prior is not None
            and prior.get("content_sha256")
            == item["content_sha256"]
            and prior.get("canonical_url")
            == item["canonical_url"]
        )

        if preserve:
            lastmod = prior.get("lastmod")

            if not isinstance(lastmod, str):
                raise RouteRegistryError(
                    f"Prior route lacks lastmod: "
                    f"{item['route_id']}"
                )

            _validate_date(lastmod)
        else:
            lastmod = effective_date

        item["lastmod"] = lastmod
        routes.append(item)

    if refreshed_families:
        routes.extend(row for row in previous_by_id.values() if row["family"] not in refreshed_families)
        routes.sort(key=lambda row: (row["family"], row["route_key"], row["language"]))
        if (len({row["route_id"] for row in routes}) != len(routes)
            or len({row["canonical_url"] for row in routes}) != len(routes)):
            raise RouteRegistryError("refreshed route collisions with preserved route families")
    family_counts: dict[str, int] = {}

    for item in routes:
        family = item["family"]
        family_counts[family] = (
            family_counts.get(family, 0) + 1
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "compatibility_pages": (
            previous.get("compatibility_pages", []) if refreshed_families
            else compatibility_snapshot(root=root, poll_manifest_path=poll_manifest_path)
        ),
        "route_count": len(routes),
        "family_counts": dict(
            sorted(family_counts.items())
        ),
        "routes": routes,
    }


def serialize_registry(
    payload: dict[str, Any],
) -> bytes:
    return (
        json.dumps(
            payload,
            ensure_ascii=False,
            indent=2,
            separators=(",", ": "),
        )
        + "\n"
    ).encode("utf-8")


def check_candidate_routes(*, root: Path = ROOT, include_core: bool = False) -> list[str]:
    """Read-only dependency gate during downstream regeneration."""
    registry = _load_json(root / REGISTRY_PATH.name)
    if registry.get("schema_version") != SCHEMA_VERSION:
        return ["candidate route registry schema mismatch"]
    families = {"candidates", "core"} if include_core else {"candidates"}
    expected = [row for row in current_snapshot(
        root=root,
        poll_manifest_path=root / POLL_MANIFEST_PATH.name,
        candidate_registry_path=root / CANDIDATE_REGISTRY_PATH.name,
        issue_manifest_path=root / ISSUE_MANIFEST_PATH.name,
        agenda_manifest_path=root / AGENDA_MANIFEST_PATH.name,
        candidate_and_core_only=True,
    ) if row["family"] in families]
    return _check_partial_routes(registry, expected, families, census_name="candidate")


def _check_partial_routes(registry, expected, families, *, census_name):
    stored = [row for row in registry["routes"] if row["family"] in families]
    by_id = {row["route_id"]: row for row in stored}
    if len(by_id) != len(stored) or set(by_id) != {row["route_id"] for row in expected}:
        return [f"{census_name} route census is out of date"]
    return [
        f"out of date: {row['route_id']} ({field})"
        for row in expected for field, value in row.items()
        if by_id[row["route_id"]].get(field) != value
    ]


def check_core_routes(*, root: Path = ROOT, registry_path: Path = REGISTRY_PATH) -> list[str]:
    """Validate core and last published dossier routes during candidate ingestion."""
    registry = _load_json(registry_path)
    if registry.get("schema_version") != SCHEMA_VERSION:
        return ["route registry schema version mismatch"]

    core = current_snapshot(root=root, poll_manifest_path=root / POLL_MANIFEST_PATH.name, core_only=True)
    candidates = [
        _snapshot_route(route, root)
        for route in registry["routes"]
        if route["family"] == "candidates"
    ]
    return _check_partial_routes(registry, core + candidates, {"core", "candidates"},
                                 census_name="core/published candidate")


def check_registry(
    *,
    root: Path = ROOT,
    poll_manifest_path: Path = POLL_MANIFEST_PATH,
    candidate_registry_path: Path = CANDIDATE_REGISTRY_PATH,
    issue_manifest_path: Path = ISSUE_MANIFEST_PATH,
    agenda_manifest_path: Path = AGENDA_MANIFEST_PATH,
    registry_path: Path = REGISTRY_PATH,
) -> list[str]:
    if not registry_path.exists():
        return ["route_registry.json is missing"]

    registry = _load_json(registry_path)

    if registry.get("schema_version") != SCHEMA_VERSION:
        return ["route registry schema version mismatch"]

    snapshot = current_snapshot(
        root=root,
        poll_manifest_path=poll_manifest_path,
        candidate_registry_path=candidate_registry_path,
        issue_manifest_path=issue_manifest_path,
        agenda_manifest_path=agenda_manifest_path,
    )

    registered = registry.get("routes")

    if not isinstance(registered, list):
        return ["route registry routes array missing"]

    current_by_id = {
        item["route_id"]: item for item in snapshot
    }

    registered_by_id = {
        item.get("route_id"): item
        for item in registered
        if isinstance(item, dict)
        and isinstance(item.get("route_id"), str)
    }

    errors: list[str] = []

    if registry.get("compatibility_pages", []) != compatibility_snapshot(root=root, poll_manifest_path=poll_manifest_path):
        errors.append("out of date: compatibility pages")

    if set(current_by_id) != set(registered_by_id):
        missing = sorted(
            set(current_by_id) - set(registered_by_id)
        )
        stale = sorted(
            set(registered_by_id) - set(current_by_id)
        )

        for route_id in missing:
            errors.append(
                f"missing route: {route_id}"
            )

        for route_id in stale:
            errors.append(
                f"stale route: {route_id}"
            )

    comparable_fields = (
        "route_key",
        "family",
        "kind",
        "entity_id",
        "language",
        "path",
        "canonical_url",
        "alternate_url_fr",
        "alternate_url_en",
        "x_default_url",
        "source_file",
        "title",
        "description",
        "content_sha256",
    )

    for route_id in sorted(
        set(current_by_id) & set(registered_by_id)
    ):
        current = current_by_id[route_id]
        stored = registered_by_id[route_id]

        for field in comparable_fields:
            if stored.get(field) != current.get(field):
                errors.append(
                    f"out of date: {route_id} ({field})"
                )

        lastmod = stored.get("lastmod")

        if (
            not isinstance(lastmod, str)
            or not re.fullmatch(
                r"\d{4}-\d{2}-\d{2}",
                lastmod,
            )
        ):
            errors.append(
                f"invalid lastmod: {route_id}"
            )

    if registry.get("route_count") != len(registered):
        errors.append(
            "route_count does not match routes array"
        )

    expected_family_counts: dict[str, int] = {}

    for item in registered:
        if not isinstance(item, dict):
            continue

        family = item.get("family")

        if isinstance(family, str):
            expected_family_counts[family] = (
                expected_family_counts.get(family, 0)
                + 1
            )

    if registry.get("family_counts") != dict(
        sorted(expected_family_counts.items())
    ):
        errors.append(
            "family_counts do not match routes array"
        )

    return errors


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Build the canonical FR27 public route registry"
        )
    )

    parser.add_argument(
        "--poll-manifest",
        type=Path,
        default=POLL_MANIFEST_PATH,
    )

    parser.add_argument(
        "--candidate-registry",
        type=Path,
        default=CANDIDATE_REGISTRY_PATH,
    )

    parser.add_argument(
        "--issue-manifest",
        type=Path,
        default=ISSUE_MANIFEST_PATH,
    )

    parser.add_argument(
        "--agenda-manifest",
        type=Path,
        default=AGENDA_MANIFEST_PATH,
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=REGISTRY_PATH,
    )

    parser.add_argument(
        "--effective-date",
    )

    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--candidate-and-core-only", action="store_true")
    scope.add_argument(
        "--core-only", action="store_true",
        help="refresh core routes while preserving the last published dossier routes",
    )

    parser.add_argument(
        "--check",
        action="store_true",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)

    try:
        if arguments.check:
            if arguments.core_only:
                errors = check_core_routes(root=ROOT, registry_path=arguments.output)
            elif arguments.candidate_and_core_only:
                errors = check_candidate_routes(include_core=True)
            else:
                errors = check_registry(
                    root=ROOT,
                    poll_manifest_path=arguments.poll_manifest,
                    candidate_registry_path=arguments.candidate_registry,
                    issue_manifest_path=arguments.issue_manifest,
                    agenda_manifest_path=arguments.agenda_manifest,
                    registry_path=arguments.output,
                )

            if errors:
                for error in errors:
                    print(
                        f"route registry check: {error}"
                    )
                return 1

            payload = _load_json(arguments.output)

            print(
                "route registry check clean: "
                f"{payload['route_count']} routes"
            )
            return 0

        if not arguments.effective_date:
            raise RouteRegistryError(
                "--effective-date YYYY-MM-DD is required "
                "when writing the registry"
            )

        payload = build_registry(
            root=ROOT,
            poll_manifest_path=arguments.poll_manifest,
            candidate_registry_path=arguments.candidate_registry,
            issue_manifest_path=arguments.issue_manifest,
            agenda_manifest_path=arguments.agenda_manifest,
            existing_registry_path=arguments.output,
            effective_date=arguments.effective_date,
            candidate_and_core_only=arguments.candidate_and_core_only,
            core_only=arguments.core_only,
        )

        _atomic_write(
            arguments.output,
            serialize_registry(payload),
        )

    except (
        AgendaPageContractError,
        IssuePageContractError,
        RouteRegistryError,
        OSError,
        json.JSONDecodeError,
    ) as error:
        print(f"route registry error: {error}")
        return 1

    print(
        "built route registry: "
        f"{payload['route_count']} routes "
        f"across {len(payload['family_counts'])} families"
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
