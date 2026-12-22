"""Exercise the generated candidate directories in Chromium or WebKit."""
import argparse

from playwright.sync_api import expect, sync_playwright

from check_site_navigation_browser import ROOT, SITE, local_response

CLOCK = "2026-12-22T05:30:00Z"
WIDTHS = (320, 390, 768, 1024, 1366, 1440, 1920)
PATHS = {"fr": "/candidates/", "en": "/en/candidates/"}


def load(page, language):
    page.route("**/*", local_response)
    page.clock.set_fixed_time(CLOCK)
    page.goto(SITE + PATHS[language], wait_until="networkidle")


def active_cards(page):
    return page.locator("[data-candidate-card]:visible")


def assert_open_space(page, locator):
    locator.evaluate("e => e.focus()")
    page.wait_for_function("""() => {
      const focus = document.activeElement.getBoundingClientRect();
      const dock = document.querySelector('#candidate-app-hud').getBoundingClientRect();
      const toggle = document.querySelector('#fr27-app-hud-toggle').getBoundingClientRect();
      return focus.top >= -1 && focus.bottom <= Math.min(dock.top, toggle.top) + 1;
    }""")


def search_journeys(page, language):
    search = page.locator("[data-candidate-search]")
    category = page.locator("select[data-candidate-status]")
    status = page.locator("[data-candidate-visible-count]")
    reset = page.locator("[data-candidate-reset]")
    for query, expected in (
        ("Jean-Luc Mélenchon", "Jean-Luc Mélenchon"),
        ("JEAN   LUC  MELENCHON", "Jean-Luc Mélenchon"),
        ("melenchon jean luc", "Jean-Luc Mélenchon"),
        ("melench", "Jean-Luc Mélenchon"),
        ("dupont aignan", "Nicolas Dupont-Aignan"),
        ("Aignan Dupont", "Nicolas Dupont-Aignan"),
    ):
        search.fill(query)
        expect(active_cards(page)).to_have_count(1)
        expect(active_cards(page).locator("h2")).to_have_text(expected)
        expect(status).to_have_text("1 profil correspondant" if language == "fr" else "1 matching profile")
        name = f"Ouvrir le dossier de {expected}" if language == "fr" else f"Open {expected}’s dossier"
        expect(active_cards(page).get_by_role("link", name=name, exact=True)).to_have_count(1)

    search.fill("a")
    assert active_cards(page).count() > 8
    count = active_cards(page).count()
    expect(status).to_have_text(f"{count} profils correspondants" if language == "fr" else f"{count} matching profiles")
    expect(page.locator("[data-candidate-potential-toggle]")).to_be_hidden()
    category.select_option("declared")
    assert 0 < active_cards(page).count() < count
    assert all(s == "declared" for s in active_cards(page).evaluate_all("cards => cards.map(c => c.dataset.candidateStatus)"))

    search.fill("xyz-nom-sans-resultat")
    expect(active_cards(page)).to_have_count(0)
    expect(status).to_contain_text("Aucun profil ne correspond" if language == "fr" else "No matching profiles")
    reset.click()
    expect(search).to_be_focused()
    expect(search).to_have_value("")
    expect(category).to_have_value("")
    expect(status).to_have_text("")

    archive = page.locator("[data-candidate-archive-directory]")
    category.select_option("archived")
    expect(archive).to_be_visible()
    expect(active_cards(page)).to_have_count(0)
    archived_name = archive.locator("li a").first.inner_text()
    search.fill(archived_name)
    expect(archive.locator("li:visible")).to_have_count(1)
    expect(archive.get_by_role("link", name=archived_name, exact=False)).to_have_count(1)
    reset.click()
    expect(archive).to_be_hidden()


def verify_layout(page, language, width, touch):
    load(page, language)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    search = page.locator("[data-candidate-search]")
    expect(page.locator("[data-candidate-filter-fallback]")).to_be_hidden()
    if language == "fr":
        expect(search).to_have_attribute("placeholder", "Nom ou prénom")
        expect(search).to_have_accessible_name("Rechercher une candidature")
    dock = page.locator("#candidate-app-hud")
    dock_toggle = dock.locator("#fr27-app-hud-toggle")
    dock_content = dock.locator(".fr27-app-hud-content")
    dashboard = dock.locator(".fr27-dashboard-cta")
    compact = width <= 767
    expect(dock_toggle).to_have_attribute("aria-expanded", "false" if compact else "true")
    expect(dock_content).to_have_attribute("aria-hidden", "true" if compact else "false")
    if compact:
        expect(dock_toggle).to_have_accessible_name(
            "Afficher le tableau de bord et les outils" if language == "fr" else "Show dashboard and tools")
        assert dock_toggle.evaluate("""button => {
          const rect = button.getBoundingClientRect();
          return rect.height >= 44 && rect.top >= 0 && rect.bottom <= innerHeight + 1 &&
            getComputedStyle(button, '::after').content.includes(button.dataset.mobileToolbarCaption);
        }""")
        assert dock_content.evaluate("element => element.inert")
        if touch:
            dock_toggle.tap()
        else:
            dock_toggle.focus()
            page.keyboard.press("Enter")
        expect(dock_toggle).to_have_attribute("aria-expanded", "true")
        expect(dashboard).to_be_in_viewport()
        assert dashboard.get_attribute("href") == SITE + ("/" if language == "fr" else "/en/")
        assert not dock_content.evaluate("element => element.inert")
        dashboard.focus()
        page.keyboard.press("Escape")
        expect(dock_toggle).to_have_attribute("aria-expanded", "false")
        expect(dock_toggle).to_be_focused()

    limit = 20 if width >= 1350 else 12 if width >= 760 else 8
    toggle = page.locator("[data-candidate-potential-toggle]")
    all_cards = page.locator("[data-candidate-card]")
    expect(active_cards(page)).to_have_count(limit)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.locator(".candidate-hub-metric").count() == 5
    assert all_cards.first.locator(".candidate-hub-open").bounding_box()["height"] >= 44
    assert page.locator("select[data-candidate-status]").evaluate("""select => {
      const style = getComputedStyle(select);
      const canvas = document.createElement('canvas').getContext('2d');
      canvas.font = style.fontSize + ' ' + style.fontFamily;
      return [...select.options].every(option => canvas.measureText(option.text).width + 32 <= select.clientWidth);
    }""")
    assert page.locator(".candidate-hub-metric span").evaluate_all(
        "labels => labels.every(e => e.scrollWidth <= e.clientWidth + 1)"
    )
    first_link = all_cards.nth(limit).locator(".candidate-hub-open")
    if touch:
        toggle.tap()
    else:
        toggle.focus()
        page.keyboard.press("Enter")
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(active_cards(page)).to_have_count(all_cards.count())
    expect(first_link).to_be_focused()
    if width in (390, 1366):
        page.wait_for_function("""() => {
          const target = document.activeElement.getBoundingClientRect();
          return target.bottom < document.querySelector('#candidate-app-hud').getBoundingClientRect().top;
        }""")
    page.keyboard.press("Tab")
    expect(all_cards.nth(limit + 1).locator(".candidate-hub-open")).to_be_focused()

    resized = 1366 if width < 760 else 390
    page.set_viewport_size({"width": resized, "height": 820})
    expect(active_cards(page)).to_have_count(all_cards.count())
    assert_open_space(page, all_cards.last.locator(".candidate-hub-open"))
    assert_open_space(page, toggle)
    page.keyboard.press("Enter")
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(toggle).to_be_focused()
    expect(active_cards(page)).to_have_count(20 if resized >= 1350 else 8)
    page.set_viewport_size({"width": width, "height": 768 if width == 1366 else 844})
    expect(active_cards(page)).to_have_count(limit)

    if width in (320, 390, 1366):
        category = page.locator("select[data-candidate-status]")
        category.focus()
        for index in range(limit):
            page.keyboard.press("Tab")
            link = all_cards.nth(index).locator(".candidate-hub-open")
            expect(link).to_be_focused()
            page.wait_for_function("""() => {
              const focus = document.activeElement.getBoundingClientRect();
              const dock = document.querySelector('#candidate-app-hud').getBoundingClientRect();
              return focus.top >= -1 && focus.bottom <= dock.top + 1;
            }""")
        page.keyboard.press("Tab")
        expect(toggle).to_be_focused()

    if width in (390, 1366):
        search_journeys(page, language)
        peer = "fr" if language == "en" else "en"
        page.locator(f'.candidate-language a[hreflang="{peer}"]').click()
        expect(page.locator("html")).to_have_attribute("lang", peer)
        assert page.url == SITE + PATHS[peer]
    assert not errors, errors
    print(f"{language} {width}px passed", flush=True)


def apostrophes(browser):
    page = browser.new_page()
    page.route("**/*", local_response)
    source = (ROOT / "candidates/index.html").read_text("utf8")
    # No name in the synchronized roster contains an apostrophe.
    fixture = source.replace(
        'data-candidate-name="Jean-Luc Mélenchon"', 'data-candidate-name="Anne D’Exemple"', 1
    )
    assert fixture != source
    page.route(SITE + PATHS["fr"], lambda route: route.fulfill(
        body=fixture, content_type="text/html; charset=UTF-8"
    ))
    page.goto(SITE + PATHS["fr"])
    for query in ("Anne D’Exemple", "Anne D'Exemple", "d exemple ANNE", "anne   d-exemple"):
        page.locator("[data-candidate-search]").fill(query)
        expect(active_cards(page)).to_have_count(1)
        expect(active_cards(page)).to_have_attribute("data-candidate-name", "Anne D’Exemple")
    page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=("chromium", "webkit"), default="chromium")
    parser.add_argument("--widths", nargs="+", type=int, default=WIDTHS)
    args = parser.parse_args()
    with sync_playwright() as playwright:
        browser = getattr(playwright, args.engine).launch()
        for lang in PATHS:
            for width in args.widths:
                page = browser.new_page(viewport={"width": width, "height": 768 if width == 1366 else 844},
                                        has_touch=width < 760, reduced_motion="reduce")
                verify_layout(page, lang, width, touch=width < 760)
                page.close()

            page = browser.new_page(viewport={"width": 320, "height": 740}, java_script_enabled=False)
            load(page, lang)
            expect(active_cards(page)).to_have_count(page.locator("[data-candidate-card]").count())
            expect(page.locator("[data-candidate-archive-directory]")).to_be_visible()
            expect(page.locator("[data-candidate-search]")).to_be_disabled()
            expect(page.locator("[data-candidate-filter-fallback]")).to_be_visible()
            expect(page.locator("[data-candidate-potential-toggle]")).to_be_hidden()
            assert active_cards(page).last.get_by_role("link").get_attribute("href").startswith(PATHS[lang])
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.close()
            print(f"{lang} 320px with JavaScript disabled passed", flush=True)

        # 1366 × 768 device at 200% zoom gives a 683 × 384 CSS viewport.
        for lang in PATHS:
            page = browser.new_page(viewport={"width": 683, "height": 384}, device_scale_factor=2)
            load(page, lang)
            search = page.locator("[data-candidate-search]")
            search.fill("dupont aignan")
            expect(active_cards(page)).to_have_count(1)
            assert_open_space(page, active_cards(page).locator(".candidate-hub-open"))
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.close()
            print(f"{lang} at 200% zoom-equivalent viewport passed", flush=True)

        apostrophes(browser)
        print("Straight and typographic apostrophe fixtures passed", flush=True)
        browser.close()


if __name__ == "__main__":
    main()
