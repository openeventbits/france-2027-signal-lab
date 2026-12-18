"""Offline Chromium acceptance checks. Intercept every request, including PostHog."""
from pathlib import Path
import argparse
import json
from urllib.parse import urlsplit, unquote

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = "https://france2027.app"
ARTICLE = "/analyses/david-lisnard-electorate/"
ADAPTER = (ROOT / 'assets/fr27-analytics.js').read_text('utf8')
KEY = "fr27_analytics_consent"


def check(browser, path, width, mode, screenshots):
    context = browser.new_context(viewport={"width": width, "height": 844}, service_workers="block")
    page = context.new_page()
    page.set_default_timeout(5000)
    sent, errors, seen = [], [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    sitewide = mode != "default"

    def intercept(route):
        req = route.request
        url = urlsplit(req.url)
        if url.hostname == "eu.i.posthog.com":
            headers = {"Access-Control-Allow-Origin": BASE, "Access-Control-Allow-Headers": "content-type",
                       "Access-Control-Allow-Methods": "POST, OPTIONS"}
            if req.method == "POST":
                if req.headers.get("referer") or req.headers.get("cookie"):
                    errors.append("carrier leaked browser context")
                sent.append(req.post_data_json)
            return route.fulfill(status=200, headers=headers, body="{}")
        if url.netloc != "france2027.app":
            return route.abort()
        seen.append(url.path)
        local = (ROOT / unquote(url.path).lstrip("/")).resolve()
        if ROOT not in local.parents and local != ROOT:
            return route.abort()
        if local.is_dir():
            local = local / "index.html"
        if url.path.endswith("/fr27-analytics.js") and sitewide:
            return route.fulfill(content_type="application/javascript",
                                 body=ADAPTER.replace("const SITEWIDE = false;", "const SITEWIDE = true;"))
        if not local.is_file():
            return route.fulfill(status=404)
        return route.fulfill(path=local)

    context.route("**/*", intercept)
    page.add_init_script("""Object.defineProperty(navigator, "clipboard", {value: {
        writeText: async value => { if(window.failCopy) throw Error("denied"); window.lastCopy = value; }
    }});""")
    if mode == "storage":
        page.add_init_script("Object.defineProperty(window,'localStorage',{get(){throw Error('disabled')}})")
    if mode == "legacy":
        page.add_init_script("if (!localStorage.getItem('fr27_analytics_consent')) localStorage.setItem('fr27_analytics_consent','granted')")
    query = "?utm_source=linkedin&utm_medium=organic_social&utm_campaign=fr27_weekly&utm_content=matched_publishers&utm_term=SECRET&q=SECRET#SECRET"
    page.goto(BASE + path + query, referer="https://www.google.fr/search?q=SECRET", wait_until="load")
    page.wait_for_timeout(220)
    assert not sent and not errors, (path, errors, sent)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), path
    prompt = page.locator("#fr27-analytics-consent")
    if mode == "default" and path != "/":
        assert not prompt.count() and page.evaluate("!window.FR27Analytics")
        context.close()
        return
    assert prompt.is_visible(), path
    if screenshots:
        page.screenshot(path=screenshots / f"{mode}-{width}-{path.strip('/').replace('/','-') or 'home'}.png")
    if width == 390:
        print(path, "prompt height", prompt.bounding_box()["height"])
    actions = prompt.locator("button")
    assert actions.count() == 2 and min(b.bounding_box()["height"] for b in actions.all()) >= 44
    actions.first.press("Enter")
    page.wait_for_timeout(90)
    assert not sent and not prompt.count()
    if mode == "storage":
        page.evaluate("FR27Analytics.setConsent(true)")
        assert not sent and page.evaluate("FR27Analytics.consentStatus() === 'denied'")
        context.close()
        return
    assert page.evaluate("localStorage.getItem('fr27_analytics_consent')") == "denied"
    if path == ARTICLE:
        assert "/poll_explorer.json" not in seen and "/poll_pages_manifest.json" in seen
        count = json.loads((ROOT / "poll_pages_manifest.json").read_text("utf8"))["wave_count"]
        assert page.locator("#fr27-hud-polls-value").text_content() == str(count)
        if screenshots:
            page.screenshot(path=screenshots / f"reading-{width}.png")
    if page.locator("#fr27-app-hud-toggle").get_attribute("aria-expanded") == "false":
        page.locator("#fr27-app-hud-toggle").click()
    page.locator("#fr27-hud-email-toggle").click()
    page.locator("#fr27-analytics-settings").click()
    assert prompt.is_visible()
    actions.last.press("Enter")
    page.wait_for_timeout(160)
    assert [e["event"] for e in sent].count("$pageview") == 1, sent
    view = sent[0]
    props = view["properties"]
    assert props["referrer_group"] == "search" and props["utm_content"] == "matched_publishers"
    assert props["utm_campaign"] == "fr27_weekly" and props["utm_source"] == "linkedin"
    assert not page.evaluate("FR27Analytics.pageview()")
    page.evaluate("""() => {
      FR27Analytics.track('candidate_dossier_open',{candidate_id:'SECRET'});
      FR27Analytics.track('not_allowed',{method:'SECRET'});
      history.replaceState(null,'','?utm_source=SECRET&utm_medium=email&utm_medium=SECRET#SECRET');
      FR27Analytics.track('poll_detail_open',{pollster:'SECRET'});
    }""")
    page.wait_for_timeout(130)
    assert not any("utm_source" in e["properties"] or "utm_medium" in e["properties"]
                   for e in sent if e["event"] == "poll_detail_open")
    if path == ARTICLE:
        chart = page.locator(".chart-actions").first
        for button in chart.locator("[data-chart-copy]").all():
            button.press("Enter")
        page.evaluate("window.failCopy = true")
        chart.locator("[data-chart-copy]").last.press("Enter")
        assert chart.locator("input").is_visible()
        chart.locator("input").press("Escape")
        # Prevent native navigation after the application handler has run.
        page.evaluate("window.addEventListener('click', e=>e.preventDefault())")
        for selector in (".chart-download", ".analysis-article p a[href^=https]", 'a[href^="/candidates/david-lisnard/"]'):
            page.locator(selector).first.evaluate("a => a.click()")
        page.wait_for_timeout(250)
        assert sorted(e["properties"]["method"] for e in sent if e["event"] == "share_action") == [
            "chart_copy", "chart_download", "citation_copy"], sent
        for event in ["outbound_source_click", "evidence_open"]:
            assert sum(e["event"] == event for e in sent) == 1, sent
    assert all(bad not in json.dumps(sent) for bad in ("SECRET", "david-lisnard", "candidate_id", "not_allowed", "https://"))
    assert len({e["distinct_id"] for e in sent}) == 1
    assert sum(e["properties"].get("first_evidence_action", False) for e in sent) == 1
    before = len(sent)
    page.evaluate("FR27Analytics.setConsent(false); FR27Analytics.track('evidence_open')")
    page.reload(wait_until="load")
    page.wait_for_timeout(130)
    assert len(sent) == before and not prompt.count() and not errors, (errors, sent)
    context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        cases = [("/", 390, "default"), (ARTICLE, 390, "default"), (ARTICLE, 390, "legacy"),
                 (ARTICLE, 1440, "enabled"), ("/en/", 320, "enabled"), ("/sondages/", 390, "enabled"),
                 ("/en/candidates/david-lisnard/", 768, "enabled"), ("/en/analysis/", 390, "storage"),
                 ("/agenda/", 390, "enabled"), ("/en/issues/", 1440, "enabled")]
        for case in cases:
            print("Checking", *case, flush=True)
            check(browser, *case, args.screenshots)
        browser.close()
        print(f"{len(cases)} offline Chromium cases passed")


if __name__ == "__main__":
    main()
