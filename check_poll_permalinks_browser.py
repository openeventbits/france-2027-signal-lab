"""Chromium acceptance for historical polling URLs. Use --live after Pages deploys."""
import argparse
import json
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from check_site_navigation_browser import ROOT, SITE, local_response, visible
from poll_studies import compatibility_routes, load_binding, permalink_reviews

QUERY = "?from=historical&view=study"
POSITIONS = (1, 2, 3, 4, 6, 7, 8, 9, 5, 10)


def navigate(page, url, expected=None):
    response = page.goto(url, wait_until="commit")
    assert response.status == 200, (url, response.status)
    page.wait_for_url(expected or url, wait_until="domcontentloaded")
    assert page.url == (expected or url)


def check_scenario(page, event_id, index):
    anchor = page.locator(f"#scenario-{event_id}")
    assert anchor.evaluate("a => a.closest('details').id") == f"scenario-{index}"
    assert anchor.evaluate("a => a.closest('details').open")
    visible(page, f"#scenario-{index} > summary")


def check_language(page, review, cluster, lang, width):
    legacy = SITE + review[f"page_path_{lang}"]
    canonical = SITE + review[f"canonical_path_{lang}"]
    peer = "fr" if lang == "en" else "en"
    peer_canonical = SITE + review[f"canonical_path_{peer}"]
    navigate(page, canonical)
    canonical_path = urlsplit(canonical).path
    assert page.locator('link[rel="canonical"]').get_attribute("href") == canonical
    assert page.locator('html').get_attribute("lang") == lang
    for fragment in ("", "#scenario-999", "#scenario-%E0%A4%A", "#unrelated"):
        navigate(page, legacy + QUERY + fragment, canonical + QUERY)
    for number, scenario in enumerate(review["scenarios"], 1):
        event_id = scenario["canonical_event_id"]
        destination = canonical + QUERY + "#scenario-" + event_id
        navigate(page, legacy + QUERY + f"#scenario-{number}", destination)
        check_scenario(page, event_id, POSITIONS[number - 1])
    revised = review["scenarios"][8]
    event_id = revised["canonical_event_id"]
    fragment = "#scenario-" + event_id
    navigate(page, canonical)
    navigate(page, legacy + QUERY + "#scenario-" + revised["legacy_event_id"], canonical + QUERY + fragment)
    check_scenario(page, event_id, 5)
    page.go_back(wait_until="domcontentloaded")
    assert urlsplit(page.url).path == canonical_path and not urlsplit(page.url).fragment
    page.go_forward(wait_until="domcontentloaded")
    assert page.url == canonical + QUERY + fragment
    page.locator(f'.candidate-language a[hreflang="{peer}"]').click()
    page.wait_for_url(peer_canonical + QUERY + fragment, wait_until="domcontentloaded")
    assert page.locator('html').get_attribute("lang") == peer
    check_scenario(page, event_id, 5)

    cluster_legacy = SITE + cluster[f"page_path_{lang}"]
    navigate(page, cluster_legacy + "#scenario-1")
    first_link = page.locator("#scenario-1 a")
    cluster_target = first_link.get_attribute("href")
    assert cluster_target.endswith(cluster["legacy_scenario_event_ids"][0])
    first_link.click()
    page.wait_for_url(cluster_target, wait_until="domcontentloaded")
    check_scenario(page, cluster["legacy_scenario_event_ids"][0], 3)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (lang, width)
    print(f"{lang} at {width}px: all 10 bookmarks, missing and invalid fragments, history, language and Cluster17", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    review = next(row for row in permalink_reviews() if row["notice_id"] == "10284")
    # The study route is generated from its wave, rather than hardcoded in the alias data.
    manifest = json.loads((ROOT / "poll_pages_manifest.json").read_bytes())
    route = next(r for r in compatibility_routes(manifest["pages"]) if r["wave_id"] == review["wave_id"])
    review = {**review, **route}
    cluster = load_binding()["compatibility"]
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for width in (390, 1366):
            for lang in ("fr", "en"):
                page = browser.new_page(viewport={"width": width, "height": 820}, reduced_motion="reduce")
                if not args.live:
                    page.route("**/*", local_response)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                check_language(page, review, cluster, lang, width)
                assert not errors, errors
                page.close()

        for lang in ("fr", "en"):
            page = browser.new_page(viewport={"width": 320, "height": 720}, java_script_enabled=False)
            if not args.live:
                page.route("**/*", local_response)
            old = SITE + review[f"page_path_{lang}"]
            canonical = SITE + review[f"canonical_path_{lang}"]
            event_id = review["scenarios"][8]["canonical_event_id"]
            navigate(page, old + "#scenario-9")
            assert page.locator('meta[name="robots"]').get_attribute("content") == "noindex,follow"
            assert page.locator('link[rel="canonical"]').get_attribute("href") == canonical
            assert page.locator("[data-poll-permalink-study]").get_attribute("href") == canonical
            assert page.locator("[data-poll-permalink-target]").count() == 10
            translated = SITE + review["page_path_" + ("en" if lang == "fr" else "fr")]
            assert page.locator('.candidate-language a').evaluate_all("links => links.map(a => a.href)").count(translated) == 1
            page.locator("#scenario-9 a").click()
            page.wait_for_url(canonical + "#scenario-" + event_id, wait_until="domcontentloaded")
            ballot = page.locator("#scenario-5")
            if ballot.get_attribute("open") is None:
                ballot.locator("summary").click()
            assert ballot.locator(f"#scenario-{event_id}").count() == 1
            assert ballot.locator(".poll-detail-scenario-body").is_visible()
            print(f"{lang} at 320px: indexable canonical and usable alias links with JavaScript disabled", flush=True)
            page.close()


if __name__ == "__main__":
    main()
