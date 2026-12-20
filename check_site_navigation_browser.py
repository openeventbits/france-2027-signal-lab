"""Chromium navigation acceptance tests. Run locally, or --live after publication."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import TimeoutError as BrowserTimeout, sync_playwright
from analysis_links import archive_paths, article_paths, publications
from fr27_section_launcher import FAMILIES
from introduction_links import ROUTES

ROOT = Path(__file__).resolve().parent
SITE = "https://france2027.app"
REGISTRY = json.loads((ROOT / "route_registry.json").read_text("utf8"))
LATEST = next(r for r in publications(ROOT) if r["published_on"])
VIEWS = ("candidates", "agenda", "events", "issues", "runoff")


def local_response(route):
    url = urlsplit(route.request.url)
    if url.hostname != "france2027.app":
        return route.abort()
    path = (ROOT / url.path.lstrip("/")).resolve()
    if path.is_dir():
        path /= "index.html"
    if path.is_relative_to(ROOT) and path.is_file():
        return route.fulfill(path=path)
    return route.fulfill(status=404, body="")


def visible(page, selector):
    try:
        page.wait_for_function("""sel => {
            const el=document.querySelector(sel);
            const r=el?.getBoundingClientRect();
            return el?.checkVisibility() && r.height>0 && r.top>=-1 && r.top<innerHeight-100;
        }""", arg=selector, timeout=5000)
    except BrowserTimeout:
        raise AssertionError((page.url, selector, page.locator(selector).bounding_box(), page.evaluate("scrollY"))) from None
    return round(page.locator(selector).bounding_box()["y"])


def check_language(page, lang):
    assert page.locator("html").get_attribute("lang") == lang
    assert page.locator(".dashboard-brand").evaluate("a=>a.pathname") == ROUTES[lang]
    fr = lang == "fr"
    root = "/" if fr else "/en/"
    assert urlsplit(page.url).path == root
    assert page.locator('link[rel="canonical"]').get_attribute("href") == SITE + root
    assert page.locator('meta[property="og:url"]').get_attribute("content") == SITE + root
    assert page.locator('meta[name="twitter:title"]').get_attribute("content") == page.title()
    for sel in ('meta[name="description"]', 'meta[property="og:description"]', 'meta[name="twitter:description"]'):
        assert page.locator(sel).get_attribute("content").startswith("Sondages" if fr else "Source-linked")
    assert page.locator("#fr27-section-menu").get_attribute("aria-label") == ("Sections du site" if fr else "Site sections")
    for family, a, b in FAMILIES:
        label, path = a if fr else b
        link = page.locator(f'[data-section-family="{family}"]')
        assert link.text_content().strip().upper() == label and link.evaluate("a=>a.pathname") == path
        if family in ("polls", "analysis"):
            assert page.locator(f'.fr27-destinations a[href="{path}"],.fr27-destinations a[href="{SITE}{path}"]').inner_text().upper() == label
    article = page.locator(".fr27-feature a")
    assert article.text_content() == LATEST["editions"][lang]["title"]
    assert article.evaluate("a=>a.pathname") == article_paths(LATEST)[lang]
    assert ("avr." if fr else "Apr") in page.locator(".masthead-countdown-date").inner_text()
    assert page.locator("#election-date-status").text_content().startswith("Premier" if fr else "First")
    assert page.locator(".fr27-copy-poll").text_content() == ("Copier le lien" if fr else "Copy link")
    if page.locator("#fr27-consent-label").count():
        assert page.locator("#fr27-consent-label").inner_text() == ("Statistiques facultatives" if fr else "Optional analytics")
    assert "navigation.hub_" not in page.locator("body").text_content()


def exercise(browser, lang, width, height, args):
    mobile = width <= 768
    ctx = browser.new_context(viewport={"width": width, "height": height}, is_mobile=mobile,
                              has_touch=mobile, reduced_motion="reduce")
    if not args.live:
        ctx.route("**/*", local_response)
    page = ctx.new_page()
    page.set_default_timeout(12000)
    loc = page.locator
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("response", lambda r: errors.append((r.status, r.url)) if r.status >= 400 else None)
    other = "en" if lang == "fr" else "fr"
    root = "/" if lang == "fr" else "/en/"
    home = ROUTES[lang]
    prefix = f"{lang}-{width}"

    def goto(path):
        response = page.goto(SITE + path, wait_until="load", timeout=35000)
        if response:
            assert response.status == 200 and not response.request.redirected_from, path

    def follow(selector, path):
        link = loc(selector).first
        assert link.evaluate("a=>a.href") == SITE + path, (selector, link.evaluate("a=>a.href"), path)
        link.click()
        page.wait_for_url(lambda url: url.split("#")[0] == SITE + path.split("#")[0])
        page.wait_for_load_state("load")

    def switch(code):
        loc(f'[data-fr27-language="{code}"]').click()
        check_language(page, code)

    def capture(name):
        if args.screens and width in (390, 1440):
            page.screenshot(path=args.screens / f"{prefix}-{name}.png")

    goto(home)
    capture("home")
    if loc(".toggle").is_visible():
        toggle = loc(".toggle")
        toggle.tap() if mobile else toggle.click()
        assert toggle.get_attribute("aria-expanded") == "true"
        loc("#main-nav a").last.focus()
        page.keyboard.press("Tab")
        assert not loc("#main-nav").is_visible()
        assert toggle.get_attribute("aria-expanded") == "false"
        toggle.press("Enter")
        loc("#main-nav a").first.press("Escape")
        assert toggle.evaluate("e=>e===document.activeElement") and not loc("#main-nav").is_visible()
    definitions = loc(".indicator-definitions summary")
    definitions.tap() if mobile else definitions.press("Enter")
    assert loc("#def-polls").is_visible() and "2022" in loc("#def-polls").text_content()
    definitions.press("Space")
    follow(".primary", root)
    page.wait_for_timeout(350)
    assert page.evaluate("scrollY") == 0, page.url
    check_language(page, lang)
    capture("dashboard")
    follow(".dashboard-brand", home)
    loc(".directory summary").first.click()
    profile = loc(".profiles a").first.evaluate("a=>a.pathname")
    follow(".profiles a", profile)
    follow(".candidate-brand", home)
    poll = loc(".surveys li a").first.evaluate("a=>a.pathname")
    follow(".surveys li a", poll)
    follow(".poll-detail-breadcrumb a", home)
    follow(".research li a", article_paths(LATEST)[lang])
    if loc("body.fr27-app-hud-collapsed").count():
        loc("#fr27-app-hud-toggle").click()
    follow(".fr27-dashboard-cta", root)
    assert page.evaluate("scrollY") == 0
    switch(other)
    follow(".dashboard-brand", ROUTES[other])
    goto(root)
    switch(other)
    loc(".fr27-section-launcher-trigger").click()
    assert loc("#fr27-section-menu").is_visible()
    follow('[data-section-family="analysis"]', archive_paths()[other])
    assert loc("html").get_attribute("lang") == other
    goto(root)
    switch(other)
    follow(".fr27-feature a", article_paths(LATEST)[other])
    assert loc("html").get_attribute("lang") == other

    # Retain the selected evidence and the loaded document through locale history.
    goto(root + "?source=nav%20test#signal-issues")
    visible(page, "#signal-issues-panel")
    page.evaluate("window.navTest=1;window.scrollTo(0,0)")
    select = loc("#hypothesis-select")
    if select.is_visible() and select.locator("option").count() > 1:
        select.select_option(index=1)
    selected = select.input_value()
    evidence = loc("#race-source").evaluate("a=>a.hash")
    switch(other)
    switch(lang)
    for method, code in [(page.go_back, other), (page.go_forward, lang)]:
        method()
        check_language(page, code)
        assert page.evaluate("window.navTest===1")
        assert page.url.endswith("?source=nav%20test#signal-issues"), page.url
        assert loc("#signal-issues-panel").is_visible()
        assert select.input_value() == selected and loc("#race-source").evaluate("a=>a.hash") == evidence
    switch(other)
    page.reload()
    check_language(page, other)
    follow(".dashboard-brand", ROUTES[other])
    positions = {}
    for view in (*VIEWS, "changes"):
        fragment = "#what-changed-title" if view == "changes" else "#signal-" + view
        if view in ("events", "runoff", "changes"):
            goto(home)
            follow(f'.shortcuts a[href$="{fragment}"]', root + fragment)
        else:
            page.goto("about:blank")
            goto(root + fragment)
        target = fragment if view == "changes" else fragment + "-panel"
        visible(page, target)
        page.wait_for_timeout(450)
        assert page.url == SITE + root + fragment, page.url
        assert loc(target).inner_text().strip()
        positions[view] = visible(page, target)
        if view != "changes":
            assert loc(fragment + "-tab").get_attribute("aria-selected") == "true"
        if view in ("events", "runoff"):
            capture(view)
    goto(home)
    follow('a[href$="#poll-coverage"]', root + "sondages/#poll-coverage")
    assert loc("#poll-coverage").evaluate("e=>e.open")
    visible(page, "#poll-coverage summary")
    visible(page, "#poll-coverage p")
    capture("coverage")
    page.goto("about:blank")
    goto(root + "sondages/")
    assert not loc("#poll-coverage").evaluate("e=>e.open")
    assert ("SÉRIE COMPARABLE" if lang == "fr" else "COMPARABLE SERIES") in loc("body").text_content()
    if width in (390, 1440):
        for family in ("issues", "agenda"):
            for kind in ("hub", "history-hub", family.rstrip("s") + "-detail", family.rstrip("s") + "-history-detail"):
                path = next(r["path"] for r in REGISTRY["routes"] if r["family"] == family and r["kind"] == kind and r["language"] == lang)
                goto(path)
                assert loc(".candidate-brand").evaluate("a=>a.pathname") == home
                assert loc("h1").first.is_visible()
        for kind in ("candidate-archive", "poll-source-evidence"):
            goto(next(r["path"] for r in REGISTRY["routes"] if r["kind"] == kind and r["language"] == lang))
            follow(".candidate-brand", home)
        goto("/?lang=" + lang + "&keep=1#what-changed-title")
        page.wait_for_url(SITE + root + "?keep=1#what-changed-title")
        visible(page, "#what-changed-title")
        check_language(page, lang)
        page.goto("about:blank")
        goto(root + "#unrelated-anchor")
        assert page.url.endswith("#unrelated-anchor") and page.evaluate("scrollY") == 0
    assert not errors, errors[:6]
    print(prefix, positions, "passed", flush=True)
    ctx.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--screens", type=Path)
    parser.add_argument("--width", type=int)
    parser.add_argument("--lang", choices=ROUTES)
    args = parser.parse_args()
    if args.screens:
        args.screens.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for w, h in [(390, 844), (1440, 900), (320, 680), (768, 1024), (1366, 768)]:
            if args.width and args.width != w:
                continue
            for lang in ROUTES:
                if not args.lang or args.lang == lang:
                    exercise(browser, lang, w, h, args)
        browser.close()
