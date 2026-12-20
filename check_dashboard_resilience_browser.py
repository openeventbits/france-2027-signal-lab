"""Chromium dashboard failure matrix. --live intercepts only this test browser."""
import argparse
import hashlib
import json
import re
import subprocess
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from check_site_navigation_browser import ROOT, SITE, VIEWS, local_response, visible
from public_poll_citations import public_evidence_source, reviewed_citations, UNAVAILABLE_EVIDENCE

WIDTHS = (390, 1366, 320, 768, 1440)
FAULTS = ("malformed", "truncated", "404", "503", "interrupt", "different", "combined", "checksum", "older-cache")
VERSIONS = ("newer-archive", "persistent", "unconfirmed-newer", "invalid-version")
REFRESH = {"fr": "Actualiser la page", "en": "Refresh page"}
HISTORICAL_COMMIT = "16b9c5a9d"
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


def open_archive(page):
    coverage = page.locator('[data-top-media-tab="coverage"]')
    if coverage.is_visible():
        coverage.click()
    page.locator("[data-election-coverage-open]").click()


def archive(page, lang, failed, requests):
    open_archive(page)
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


def historical_publication():
    def read(name):
        return subprocess.check_output(["git", "show", f"{HISTORICAL_COMMIT}:{name}"]).decode("utf8")

    wire = read("news_wire.json").replace("\r\n", "\n")
    digest = hashlib.sha256(wire.encode("utf8")).hexdigest()
    manifest = json.loads(read("publication_manifest.json"))
    assert manifest["lanes"]["news"]["sha256"] == digest
    snapshots = {}
    for root in ("/", "/en/"):
        html = read(root[1:] + "index.html")
        snapshots[root] = {
            key: re.search(r'id="' + key + r'">(.*?)</script>', html, re.S).group(1)
            for key in ("published-dashboard-summary", "published-media-snapshot")
        }
        assert json.loads(snapshots[root]["published-dashboard-summary"])["news"]["generated_at"] == json.loads(wire)["generated_at"]
    return wire, digest, snapshots


def publication_recovery(page, lang, case, requests):
    # Choose a current scenario and runoff history when the dataset supports it.
    scenario = page.locator("#hypothesis-select")
    if scenario.is_visible() and scenario.locator("option").count() > 1:
        scenario.select_option(index=1)
    event = page.evaluate("activeRaceEvent().event_id")
    runoff = page.locator("[data-hybrid-runoff-history]")
    if runoff.is_visible() and runoff.locator("option").count() > 1:
        runoff.select_option(index=1)
    history = page.evaluate("hybridDashboard.captureRefreshSelection().selectedRunoffHistoryKey")
    url = page.url
    open_archive(page)
    feed = page.locator("[data-ecm-feed-list]")
    rows = feed.locator(".ecm-feed-row")
    initial = rows.all_text_contents()
    assert initial
    feed.locator("button").last.click()
    confirmed = case == "newer-archive"
    if not confirmed:
        retry = feed.get_by_text(re.compile(RETRY[lang]))
        retry.wait_for()
        assert rows.all_text_contents() == initial and len(requests) == 1
        retry.click()
    refresh = feed.get_by_role("button", name=REFRESH[lang], exact=True)
    refresh.wait_for(timeout=55000)
    expected = 1 if confirmed else 2
    assert len(requests) == expected and rows.all_text_contents() == initial
    assert page.evaluate("dashboardState.loadState.news") == "loaded"
    message = feed.locator('[role="status"]').all_text_contents()
    expected_message = ("Les données ont été actualisées." if lang == "fr" else "The data has been updated.") if confirmed else (
        "n’a pas pu être vérifiée" if lang == "fr" else "could not be verified")
    assert any(expected_message in text for text in message), message
    # Reopening the modal must not enable another large archive download.
    page.keyboard.press("Escape")
    open_archive(page)
    refresh.wait_for()
    assert not feed.get_by_text(re.compile(RETRY[lang])).count()
    assert len(requests) == expected
    with page.expect_navigation(wait_until="load", timeout=60000):
        refresh.click()
    assert page.url == url
    assert page.locator("html").get_attribute("lang") == lang
    page.wait_for_function("()=>document.documentElement.dataset.ready==='true'")
    assert page.evaluate("activeRaceEvent().event_id") == event
    assert page.evaluate("hybridDashboard.captureRefreshSelection().selectedRunoffHistoryKey") == history
    assert page.locator("#signal-runoff-panel").is_visible()
    assert page.evaluate("!history.state?.newsRefreshSelection")
    open_archive(page)
    page.locator("[data-ecm-feed-list] button").last.click()
    page.locator("[data-ecm-candidate]").wait_for(timeout=55000)
    assert page.evaluate("async()=> (await FR27ElectionArchive()).length === dashboardState.news.counts.election_news")
    assert len(requests) == expected + 1
    page.keyboard.press("Escape")


def exercise(browser, live, lang, width, case, ledger, wire, historical=None):
    print(lang, width, case, flush=True)
    root = "/" if lang == "fr" else "/en/"
    page = browser.new_page(viewport={"width": width, "height": 768}, reduced_motion="reduce")
    page.set_default_timeout(12000)
    errors, requests = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("request", lambda req: requests.append("wire") if urlsplit(req.url).path == "/news_wire.json" else None)

    document_requests = 0

    def simulate(route):
        nonlocal document_requests
        path = urlsplit(route.request.url).path
        if path == root:
            document_requests += 1
            if document_requests == 1 and case in ("newer-archive", "unconfirmed-newer"):
                html = (route.fetch().text() if live else (ROOT / root[1:] / "index.html").read_text("utf8"))
                for key, contents in historical[2][root].items():
                    html, count = re.subn(r'(id="' + key + r'">).*?(</script>)',
                                          lambda m: m[1] + contents + m[2], html, flags=re.S)
                    assert count == 1
                html, count = re.subn(r'data-news-sha256="[0-9a-f]{64}"',
                                      f'data-news-sha256="{historical[1]}"', html)
                assert count == 1
                return route.fulfill(body=html, content_type="text/html; charset=utf-8")
        if path == "/publication_manifest.json" and case == "unconfirmed-newer" and document_requests == 1:
            return route.fulfill(status=503)
        if path == "/news_wire.json" and document_requests == 1:
            if case in ("persistent", "invalid-version") or (case == "older-cache" and len(requests) == 1):
                return route.fulfill(body=historical[0], content_type="application/json")
            if case == "checksum" and len(requests) == 1:
                return route.fulfill(body=wire + " ", content_type="application/json")
        if path == "/assets/public-poll-citations.js" and case in ("blocked", "combined"):
            return route.abort()
        if path[1:] == BLOCK.get(case):
            return route.fulfill(status=503)
        if path == "/recent_changes.json" and case == "empty":
            return route.fulfill(json=dict(ledger, items=[], newest_trusted_change_at=None, oldest_trusted_change_at=None))
        if path == root and document_requests == 1 and case in ("invalid", "missing", "invalid-version"):
            html = (route.fetch().text() if live else (ROOT / root[1:] / "index.html").read_text("utf8"))
            html, n = re.subn(r'id="published-dashboard-summary">.*?</script>',
                              ('id="published-dashboard-summary">{</script>' if case in ("invalid", "invalid-version") else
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
    if case == "invalid-version":
        assert len(requests) == 1
        assert page.evaluate("dashboardState.loadState.news") == "error"
        status = page.locator("#top-media-pulse-status")
        status.get_by_role("button", name=RETRY[lang], exact=True).click()
        refresh = status.get_by_role("button", name=REFRESH[lang], exact=True)
        refresh.wait_for(timeout=55000)
        assert len(requests) == 2
        url = page.url
        with page.expect_navigation(wait_until="load", timeout=60000):
            refresh.click()
        page.wait_for_function("()=>typeof dashboardState!=='undefined' && dashboardState.loadState.news==='loaded'")
        assert page.url == url and page.locator("html").get_attribute("lang") == lang
        assert len(requests) == 2
        open_archive(page)
        page.locator("[data-ecm-feed-list] button").last.click()
        page.locator("[data-ecm-candidate]").wait_for(timeout=55000)
        assert len(requests) == 3
        page.keyboard.press("Escape")
        requests.clear()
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
    if case in VERSIONS and case != "invalid-version":
        publication_recovery(page, lang, case, requests)
    elif case in FAULTS or case == "normal":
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
        cases = args.cases or ("normal", "blocked", "delayed", "incomplete", *FAULTS, *VERSIONS,
                               "invalid", "missing", "renderer", "empty", *BLOCK)
        historical = historical_publication() if set(cases) & {*VERSIONS, "older-cache"} else None
        for fault in cases:
            for code in ([args.lang] if args.lang else ("fr", "en")):
                for w in ([args.width] if args.width else WIDTHS if fault in ("normal", "blocked", *VERSIONS) else (390, 1366) if fault in FAULTS else (390,)):
                    exercise(browser, args.live, code, w, fault, ledger, wire, historical)
        browser.close()
    print("Dashboard resilience checks passed")
