"""Chromium dashboard failure matrix. --live intercepts only this test browser."""
import argparse
import json
import re
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from check_site_navigation_browser import ROOT, SITE, VIEWS, local_response, visible
from public_poll_citations import public_evidence_source, reviewed_citations, UNAVAILABLE_EVIDENCE

WIDTHS = (390, 1366, 320, 768, 1440)
FAULTS = ("malformed", "truncated", "404", "503", "interrupt", "different", "combined")
BLOCK = {
    "recent": "recent_changes.json", "polls": "polls.json", "runoff": "closest_tested_runoff.json",
    "history": "second_round_polls.json", "claims": "claims_under_scrutiny.json",
}
RETRY = {"fr": "Réessayer", "en": "Retry"}


def select(page, key):
    tab = page.locator(f"#signal-{key}-tab")
    if tab.is_visible():
        tab.click()
    else:
        page.locator("[data-tier3-workspace-control] select, [data-tier2-workspace-control] select").select_option(key)
    panel = page.locator(f"#signal-{key}-panel")
    panel.wait_for()
    page.wait_for_function("""key=>document.getElementById('signal-'+key+'-panel').innerText.trim()
        && document.getElementById('signal-'+key+'-tab').getAttribute('aria-selected')==='true'""", arg=key)
    assert page.url.endswith("#signal-" + key)


def archive(page, lang, failed, requests):
    page.locator('[data-top-media-tab="coverage"]').click()
    page.locator("[data-election-coverage-open]").click()
    feed = page.locator("[data-ecm-feed-list]")
    rows = feed.locator(".ecm-feed-row")
    initial = rows.all_text_contents()
    assert initial and len(initial) == page.evaluate("dashboardState.news.summary.feedItems.length")
    more = feed.locator("button").last
    more.click()
    if not failed:
        assert page.evaluate("requestNewsDetails() === requestNewsDetails()")
    if failed:
        retry = feed.get_by_text(re.compile(RETRY[lang]))
        retry.wait_for()
        assert requests == ["wire"] and rows.all_text_contents() == initial
        assert page.evaluate("dashboardState.loadState.news") == "loaded"
        retry.click()
    page.locator("[data-ecm-candidate]").wait_for(timeout=55000)
    assert page.evaluate("async()=> (await FR27ElectionArchive()).length === dashboardState.news.counts.election_news")
    assert len(requests) == 1 + int(failed)
    page.keyboard.press("Escape")


def exercise(browser, live, lang, width, case, ledger, wire):
    print(lang, width, case, flush=True)
    root = "/" if lang == "fr" else "/en/"
    page = browser.new_page(viewport={"width": width, "height": 768}, reduced_motion="reduce")
    page.set_default_timeout(12000)
    errors, requests = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("request", lambda req: requests.append("wire") if urlsplit(req.url).path == "/news_wire.json" else None)

    def simulate(route):
        path = urlsplit(route.request.url).path
        if path == "/assets/public-poll-citations.js" and case in ("blocked", "combined"):
            return route.abort()
        if path[1:] == BLOCK.get(case):
            return route.fulfill(status=503)
        if path == "/recent_changes.json" and case == "empty":
            return route.fulfill(json=dict(ledger, items=[], newest_trusted_change_at=None, oldest_trusted_change_at=None))
        if path == root and case in ("invalid", "missing"):
            html = (route.fetch().text() if live else (ROOT / root[1:] / "index.html").read_text("utf8"))
            html, n = re.subn(r'id="published-dashboard-summary">.*?</script>',
                              ('id="published-dashboard-summary">{</script>' if case == "invalid" else
                               'id="omitted"></script>'), html, flags=re.S)
            assert n == 1
            return route.fulfill(body=html, content_type="text/html; charset=utf-8")
        if path == "/assets/hybrid-dashboard.js" and case == "renderer":
            source = (route.fetch().text() if live else (ROOT / path[1:]).read_text("utf8"))
            start = "function renderRunoffPanel(model) {"
            assert start in source
            return route.fulfill(body=source.replace(start, start + ' if(!window.restored) throw Error("FAULT_TOKEN");'),
                                 content_type="application/javascript")
        if path == "/news_wire.json" and len(requests) == 1:
            if case in ("malformed", "combined", "invalid"):
                return route.fulfill(body='{"FAULT_TOKEN":,}', content_type="application/json")
            if case in ("truncated", "different"):
                body = wire[:len(wire)//2] if case == "truncated" else wire.replace('"generated_at": "', '"generated_at": "2000-', 1)
                return route.fulfill(body=body, content_type="application/json")
            if case in ("404", "503"):
                return route.fulfill(status=int(case))
            if case == "interrupt":
                return route.abort("connectionreset")
        return route.continue_() if live else local_response(route)

    if not live or case != "normal":
        page.route("**/*", simulate)
    if case in ("incomplete", "delayed"):
        page.add_init_script("window.fr27PublicPollEvidenceSource = null; window.fr27RunoffDocument = {};")
    response = page.goto(SITE + root + "?check=1#signal-runoff", wait_until="load", timeout=45000)
    assert response.status == 200 and page.locator("html").get_attribute("lang") == lang
    page.wait_for_function("""()=>['polls','recentChanges','claims','runoff','news'].every(
        key=>dashboardState.loadState[key]!=='loading')""", timeout=55000)
    if case == "delayed":
        page.evaluate("window.fr27PublicPollEvidenceSource = () => null; window.fr27RunoffDocument = () => null")
        page.evaluate("document.dispatchEvent(new CustomEvent('hybrid:dataset',{detail:{name:'runoff'}}))")
    if case == "invalid":
        assert page.evaluate("dashboardState.loadState.news") == "error"
        button = page.locator("#top-media-pulse-status button")
        assert button.inner_text() == RETRY[lang]
        button.click()
        page.wait_for_function("()=>dashboardState.loadState.news==='loaded'", timeout=55000)
    if case in ("invalid", "missing"):
        assert len(requests) == (2 if case == "invalid" else 1)
    else:
        assert not requests
    assert page.evaluate("dashboardState.loadState.news") == "loaded"
    if case == "renderer":
        page.locator("#signal-runoff-panel [data-panel-failure]").wait_for()
        select(page, "agenda")
        page.evaluate("window.restored=true")
        select(page, "runoff")
        page.locator(".hybrid-runoff-workspace").wait_for()
        for _ in range(2):
            page.evaluate("""()=>{window.restored=false;
                document.dispatchEvent(new CustomEvent('hybrid:dataset',{detail:{name:'runoff'}}))}""")
            assert page.locator(".hybrid-runoff-workspace").is_visible()
            assert page.locator("#signal-runoff-panel [data-panel-failure]").count() == 1
    if case != "runoff":
        page.locator(".hybrid-runoff-workspace").wait_for()
    else:
        page.locator(".hybrid-runoff-local-state").wait_for()
    if case in ("normal", "blocked", "combined"):
        visible(page, "#signal-runoff-panel")
    if case == "history":
        page.wait_for_function("()=>hybridDashboard.buildRunoffViewModel().archive?.state==='unavailable'")
    assert page.locator("html").get_attribute("data-polling-evidence-ready") == ("error" if case == "polls" else "true")
    if case in ("claims", "polls", "runoff"):
        selector = {"claims": "#claim-wire-scroll", "polls": "#pe-error-state", "runoff": "#closest-runoff-hero"}[case]
        assert ("indisponible" if lang == "fr" else "unavailable") in page.locator(selector).text_content()
    if case == "polls":
        assert page.locator("html").get_attribute("data-ready") == "snapshot"
    if case in BLOCK:
        key = dict(recent="recentChanges", history=None).get(case, case)
        if key:
            assert page.evaluate("key=>dashboardState.loadState[key]", key) == "error"
    summary = page.locator("#changes-ledger-summary").inner_text()
    if case == "recent":
        assert page.locator("#what-changed-list").get_attribute("data-fr27-semantic-snapshot") == "true"
        assert page.locator("#what-changed-list").inner_text().strip() and not summary.startswith("0 ")
    else:
        expected = [] if case == "empty" else [
            [item["id"], url] for item in ledger["items"]
            if (url := public_evidence_source(item["primary_source"]["url"], item["id"]))]
        assert page.evaluate("deriveRecentChangeLedger().entries.map(e=>[e.id,e.sourceUrl])") == expected
        assert summary.startswith(str(len(expected)) + " "), summary
        assert bool(page.locator("#what-changed-list article").count()) == bool(expected)
    pairs = [[src, ids[0]] for src, _, ids in reviewed_citations()] + [[src, ""] for src in UNAVAILABLE_EVIDENCE]
    assert page.evaluate("pairs=>pairs.map(p=>fr27PublicPollEvidenceSource(...p))", pairs) == [
        public_evidence_source(*pair) for pair in pairs]
    if case in ("normal", "blocked", "combined"):
        for key in VIEWS:
            select(page, key)
        other = "en" if lang == "fr" else "fr"
        page.locator(f'[data-fr27-language="{other}"]').click()
        assert page.locator("html").get_attribute("lang") == other
        for method, code in [(page.go_back, lang), (page.go_forward, other)]:
            method()
            assert page.locator("html").get_attribute("lang") == code
            assert page.url.endswith("?check=1#signal-runoff")
            assert page.locator(".hybrid-runoff-workspace").is_visible()
        page.go_back()
    if case in FAULTS or (case == "normal" and width == 390):
        archive(page, lang, case in FAULTS, requests)
    assert not errors, errors
    assert not re.search(r"FAULT_TOKEN|is not defined|SyntaxError|Unexpected token|JSON at position|returned HTTP|"
                         r"TypeError|workspace could not render|errorMessage|fr27PublicPollEvidenceSource",
                         page.evaluate("""()=>[...document.querySelectorAll("body *:not(script,style)")].flatMap(
                            e=>[...e.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent)).join(" ")"""))
    page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--lang", choices=("fr", "en"))
    parser.add_argument("--width", type=int)
    args = parser.parse_args()
    ledger = json.loads((ROOT / "recent_changes.json").read_text("utf8"))
    wire = (ROOT / "news_wire.json").read_text("utf8")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for fault in args.cases or ("normal", "blocked", "delayed", "incomplete", *FAULTS,
                                   "invalid", "missing", "renderer", "empty", *BLOCK):
            for code in ([args.lang] if args.lang else ("fr", "en")):
                for w in ([args.width] if args.width else WIDTHS if fault in ("normal", "blocked") else (390,)):
                    exercise(browser, args.live, code, w, fault, ledger, wire)
        browser.close()
    print("Dashboard resilience checks passed")
