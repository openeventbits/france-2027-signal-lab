from pathlib import Path
from playwright.sync_api import sync_playwright
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from threading import Thread
from urllib.parse import urlsplit
import argparse
import json
from datetime import datetime, UTC
from build_introductions import canonical, media_window, ROUTES, live
from analysis_links import publications

parser = argparse.ArgumentParser(
    description="Check bilingual introductions in Chromium from the repository root."
)
parser.add_argument("--live", action="store_true")
parser.add_argument("--screens", type=Path, required=True)
args = parser.parse_args()
screens = args.screens
screens.mkdir(parents=True, exist_ok=True)
if args.live:
    preview = live
else:

    class Local(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def list_directory(self, path):
            self.send_error(404)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Local)
    Thread(target=server.serve_forever, daemon=True).start()
    preview = f"http://127.0.0.1:{server.server_port}"


def data(file):
    return json.loads(Path(file + ".json").read_text("utf8"))


daily = media_window(data("issue_coverage_history"), datetime.now(UTC).date())
polls = data("poll_explorer")
latest = sorted(
    (
        w
        for w in polls["waves"]
        if any(s["election_scope"] != "retrospective_2022_revote" for s in w["scenarios"])
    ),
    key=lambda w: w["fieldwork_end"],
    reverse=True,
)
analysis = publications(Path.cwd())
# Audit text colours in the rendered page against their first solid background.
geometry = """() => {
 const problems=[], root=document.documentElement;
 function fail(el,why){problems.push([el.className||el.tagName,why])}
 if(root.scrollWidth!==innerWidth)fail(root,'overflow');
 function lum(str) {
    let [r,g,b]=str.match(/[\\d.]+/g).map(num=>{let c=Number(num)/255;return c<=.04045 ? c/12.92 : ((c+.055)/1.055)**2.4});
    return .2126*r+.7152*g+.0722*b;
 }
 let min=100, small=100;
 for(const el of document.querySelectorAll('body *:not(svg,svg *)')) {
   const r=el.getBoundingClientRect(), s=getComputedStyle(el);
   if(!r.width || !r.height || !el.checkVisibility() || el.closest('.sr,.skip,[aria-hidden=true]')) continue;
   if (r.right>innerWidth+.4 || r.left<-.4) fail(el,'outside');
   if (el.matches('a,button,input,summary')) {
     small=Math.min(small,r.width,r.height);
     if (r.height<40||r.width<36) fail(el, ['small',r.width,r.height]);
   }
   if (Array.from(el.childNodes).some(n=>n.nodeType===3 && n.nodeValue.trim())) {
      let node=el;
      while(node && getComputedStyle(node).backgroundColor==='rgba(0, 0, 0, 0)') node=node.parentElement;
      if(!node) continue;
      let bg=getComputedStyle(node).backgroundColor;
      if(el.matches('[aria-pressed],[aria-current]')) bg=getComputedStyle(el,'::before').backgroundColor;
      if (bg.startsWith('rgba')) {
        const [r,g,b,alpha]=bg.match(/[\\d.]+/g).map(Number);
        let ancestor=node.parentElement;
        while (ancestor && getComputedStyle(ancestor).backgroundColor==='rgba(0, 0, 0, 0)') ancestor=ancestor.parentElement;
        const base=getComputedStyle(ancestor).backgroundColor.match(/[\\d.]+/g).map(Number);
        bg='rgb('+[r,g,b].map((c,i)=>Math.round(c*alpha+base[i]*(1-alpha))).join(',')+')';
      }
      let a=lum(bg),b=lum(s.color);
      let ratio=(Math.max(a,b)+.05)/(Math.min(a,b)+.05);
      min=Math.min(min,ratio);
      if(ratio<4.5) fail(el,['contrast',ratio]);
   }
 }
 for(const sel of ['.mast','.head','.chart-head','.stats','.actions','.chart-foot','.references','.shortcuts','.news li a','.directory li a','.dates','footer .wrap']) {
   for (const el of document.querySelectorAll(sel)) {
     const boxes=(sel==='.chart-foot' ? [...el.querySelectorAll(':scope > span, summary')] : [...el.children]).map(c=>c.getBoundingClientRect()).filter(r=>r.width*r.height>1);
     for (let i=0;i<boxes.length;i++) for (let j=0;j<i;j++){
        let a=boxes[i],b=boxes[j];
        if(Math.min(a.right,b.right)-Math.max(a.left,b.left)>1 && Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>1) fail(el,'overlap');
     }
   }
 }
 return [problems,min.toFixed(2),small];
}"""
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for w, ht in [
        (1920, 1080),
        (1440, 900),
        (390, 844),
        (768, 1024),
        (1024, 768),
        (320, 680),
        (1366, 768),
    ]:
        for lang in ["fr", "en"]:
            mobile = w <= 768
            page = browser.new_page(
                viewport={"width": w, "height": ht}, is_mobile=mobile, has_touch=mobile
            )
            page.set_default_timeout(4000)
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)))
            page.on(
                "response",
                lambda r: (
                    errors.append(r.url)
                    if r.status >= 400 or (not args.live and urlsplit(r.url).hostname != "127.0.0.1")
                    else None
                ),
            )
            page.add_init_script(
                """window.shifts=0; new PerformanceObserver(list=>{for(let s of list.getEntries())if(!s.hadRecentInput)window.shifts+=s.value}).observe({type:'layout-shift',buffered:true})"""
            )
            base = preview + ROUTES[lang]
            res = page.goto(base)
            assert (
                res.ok
                and res.url == base
                and "noindex" not in res.headers.get("x-robots-tag", "").lower()
            )
            page.wait_for_timeout(120)
            loc = page.locator
            assert not loc("meta[name=robots][content*=noindex]").count()
            assert loc("h1").count() == 1 and "2027" in loc("h1").inner_text()
            assert loc("html").get_attribute("lang") == lang
            assert json.loads(loc('script[type="application/ld+json"]').text_content())[
                "url"
            ] == canonical(lang)
            assert loc("link[hreflang]").count() == 3
            assert "fr27" not in loc("body").inner_text().lower()
            assert not page.evaluate("Boolean(window.FR27Analytics)")
            assert not any(
                "posthog" in u or u.endswith(".json")
                for u in page.evaluate("performance.getEntriesByType('resource').map(e=>e.name)")
            )
            assert loc(".primary").get_attribute("href") == "https://france2027.app/" + (
                "en/" if lang == "en" else ""
            )
            assert loc(".primary").bounding_box()["y"] + 53 < ht
            assert page.evaluate(
                "new Set([...document.querySelectorAll('[id]')].map(e=>e.id)).size===document.querySelectorAll('[id]').length"
            )
            assert page.evaluate(
                "Array.from(document.links).every(e=>e.innerText?.trim()||e.textContent.trim()||e.ariaLabel)"
            )
            stats = page.evaluate(
                """[performance.getEntriesByType('navigation')[0],...performance.getEntriesByType('resource')].reduce((t,r)=>[t[0]+1,t[1]+r.encodedBodySize],[0,0])"""
            )
            report = page.evaluate(geometry)
            assert loc("link[rel=canonical]").get_attribute("href") == canonical(lang)
            assert page.evaluate(
                "Math.round(document.querySelector('h1').offsetHeight / parseFloat(getComputedStyle(document.querySelector('h1')).lineHeight))===2"
            ), (w, lang, "headline wrap")
            assert loc(".rss").first.get_attribute("href") == loc(
                'link[type="application/rss+xml"]'
            ).get_attribute("href")
            assert [e.get_attribute("href") for e in loc(".stats a").all()] == [
                e.get_attribute("href") for e in loc("#main-nav a").all()
            ][:4]
            assert page.evaluate(
                "Array.from(document.querySelectorAll('.stats a')).every(e=>document.getElementById(e.getAttribute('aria-describedby')).textContent.length>20)"
            )
            assert len(set(loc(".profiles a").all_text_contents())) == len(loc(".profiles a").all())
            assert not report[0], (lang, w, report)
            print(
                lang,
                w,
                "initial",
                stats,
                "contrast/min-target",
                report[1:],
                "CLS",
                page.evaluate("window.shifts"),
                flush=True,
            )
            assert page.evaluate("window.shifts") < 0.01
            if not args.live:
                assert stats[0] == 3, stats
                # Published content varies. Enforce the approved initial budget
                # separately from local server timing and compressed wire bytes.
                assert stats[1] <= 60000, stats
            assert page.evaluate(
                "Array.from(document.querySelectorAll('svg.i use')).every(u=>document.getElementById(u.getAttribute('href').slice(1)))"
            )
            assert [int(x) for x in loc(".stats .number").all_text_contents()] == [
                loc(".profiles a").count(),
                len(latest),
                *[el.locator("a").count() for el in loc(".topics").all()],
            ]
            for i, wave in enumerate(latest[:3]):
                a = loc(".surveys li a").nth(i)
                assert a.get_attribute("href").endswith(wave["page_path_" + lang])
                assert a.locator("strong").text_content() == wave["pollster"]
                assert (
                    str(
                        sum(s["election_scope"] != "retrospective_2022_revote" for s in wave["scenarios"])
                    )
                    in a.locator(":scope > span").last.text_content()
                )
            for i, a in enumerate(loc(".research li a").all()):
                ed = analysis[i]["editions"][lang]
                assert (
                    ed["subtitle"].startswith(a.locator("p").inner_text()) and a.locator("p").inner_text()
                )
                assert a.get_attribute("href").endswith("/" + ed["slug"] + "/")
                assert a.locator("time").get_attribute("datetime") == analysis[i]["published_on"]
                assert a.locator("span").inner_text() == analysis[i]["editions"][lang]["title"]
                assert a.locator("span").evaluate(
                    """s=>{
                  const r=document.createRange(), t=s.firstChild;
                  if(!t.data.endsWith(' ?'))return true;
                  r.setStart(t,t.length-3);r.setEnd(t,t.length);
                  return r.getClientRects().length===1;
                }"""
                ), (lang, w, "isolated punctuation")
            page.screenshot(path=screens / f"{lang}-{w}-top.png")
            page.screenshot(path=screens / f"{lang}-{w}-full.png", full_page=True)
            page.keyboard.press("Tab")
            assert loc(".skip").evaluate(
                "e=>e===document.activeElement && getComputedStyle(e).outlineStyle==='solid'"
            )
            if mobile:
                loc(".toggle").focus()
                page.keyboard.press("Enter")
                assert loc("#main-nav").is_visible()
                page.keyboard.press("Tab")
                assert loc("#main-nav a").first.evaluate("e=>e===document.activeElement")
                page.keyboard.press("Escape")
                assert not loc("#main-nav").is_visible()
            else:
                assert loc("#main-nav").is_visible()
            for n in [30, 90]:
                button = loc(f"[aria-controls=days-{n}]")
                if mobile:
                    button.tap()
                else:
                    button.click()
                assert button.get_attribute("aria-pressed") == "true"
                fig = loc(f"#days-{n}")
                assert fig.is_visible()
                count = fig.locator(".units b").text_content()
                assert int("".join(i for i in count if i.isdigit()) or "0") == sum(
                    i.get("item_count") or 0 for i in daily[-n:]
                )
                pixel = fig.locator(".bars").evaluate("e=>e.clientHeight")
                bars = fig.locator(".bars i").evaluate_all(
                    "els=>els.map(e=>[e.dataset.label,e.getBoundingClientRect().height/e.parentElement.getBoundingClientRect().height*100])"
                )
                assert len(bars) == n
                limit = int(fig.locator(".scale b").last.inner_text())
                for (text, height), d in zip(bars, daily[-n:]):
                    if d.get("item_count") is None:
                        assert height == 0 and (
                            "missing" in text.lower() or "manquantes" in text or "unavailable" in text
                        )
                        continue
                    assert int("".join(c for c in text.split(" · ")[1] if c.isdigit())) == d["item_count"]
                    assert abs(height * limit / 100 - d["item_count"]) < limit * 0.016 / pixel
                    if d.get("publisher_count") is not None:
                        assert (
                            int("".join(c for c in text.split(" · ")[2] if c.isdigit()))
                            == d["publisher_count"]
                        )
                peak = max(daily[-n:], key=lambda d: d.get("item_count") or 0)
                if peak.get("item_count"):
                    label = fig.locator(".peak").inner_text().replace(",", "").replace("\xa0", "")
                    assert str(peak["item_count"]) in label and str(int(peak["date"][-2:])) + " " in label
                fig.locator("summary").press("Enter")
                assert fig.locator(".note").is_visible() and fig.locator(".note a").get_attribute(
                    "href"
                ).endswith("/issue_coverage_history.json")
                assert not page.evaluate(geometry)[0], page.evaluate(geometry)
                fig.locator("summary").press("Enter")
                slider = fig.locator("input")
                if mobile:
                    slider.tap()
                else:
                    slider.hover()
                assert fig.locator(".tooltip").is_visible()
                if n == 30 and w == 390 and lang == "fr":
                    page.wait_for_timeout(3450)
                    assert not fig.locator(".tooltip").is_visible(), "touch timeout"
                if n == 30 and w == 1440:
                    page.mouse.move(0, 0)
                    assert not fig.locator(".tooltip").is_visible(), "pointer leave"
                slider.focus()
                for k, idx in [("Home", 0), ("ArrowRight", 1), ("End", n - 1)]:
                    slider.press(k)
                    assert slider.get_attribute("aria-valuetext") == bars[idx][0]
                    assert fig.locator(".tooltip").inner_text() == bars[idx][0]
                if n == 90 and w in (390, 1440):
                    slider.press("End")
                    for j in range(n - 1 - daily[-n:].index(peak)):
                        slider.press("ArrowLeft")
                    assert fig.locator(".tooltip").inner_text() == bars[daily[-n:].index(peak)][0]
                    page.locator(".media").screenshot(path=screens / f"{lang}-{w}-chart.png")
                slider.press("Escape")
                assert not fig.locator(".tooltip").is_visible()
            for i, details in enumerate(loc(".directory details").all()):
                key = details.locator("summary")
                key.press("Enter")
                assert details.locator("ul").is_visible()
                assert not page.evaluate(geometry)[0], (w, lang, i, page.evaluate(geometry))
                if i == 0:
                    page.evaluate(
                        """async()=>{await Promise.all(Array.from(document.images).map(img=>{img.loading='eager';return img.decode()}))}"""
                    )
                    assert page.evaluate(
                        "Array.from(document.images).every(e=>e.complete&&e.naturalWidth>0 && e.hasAttribute('alt'))"
                    )
                    if w in [1440, 390]:
                        key.evaluate("e=>e.blur()")
                        page.mouse.move(1, 1)
                        page.evaluate("document.querySelector('.browse').scrollIntoView()")
                        page.screenshot(path=screens / f"{lang}-{w}-directory.png")
                key.press("Space")
                assert not details.locator("ul").is_visible()
            loc(".corrections summary").press("Enter")
            assert loc(".corrections p").is_visible() and loc(".corrections a").get_attribute(
                "href"
            ).endswith("#issues")
            assert not page.evaluate(geometry)[0], page.evaluate(geometry)
            loc(".corrections summary").press("Space")
            if loc(".approach").is_visible():
                loc(".approach").click()
                assert page.url == base + "#method"
            loc("footer .brand").click()
            assert page.url == base + "#top"
            other = "en" if lang == "fr" else "fr"
            loc(f".languages a[lang={other}]").click()
            assert page.url == preview + ROUTES[other] and loc("html").get_attribute("lang") == other
            assert not errors, errors
            page.close()
    for lang in ROUTES:
        page = browser.new_page(java_script_enabled=False, viewport={"width": 320, "height": 680})
        page.goto(preview + ROUTES[lang])
        assert (
            page.locator("#main-nav").is_visible()
            and page.locator(".primary").is_visible()
            and page.locator(".switch").is_hidden()
        )
        assert page.locator("body").evaluate("e=>e.scrollWidth") == 320
        page.close()
    browser.close()
    print("All checks passed")
