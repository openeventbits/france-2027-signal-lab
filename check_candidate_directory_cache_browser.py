"""Exercise ordinary browser caching across candidate directory deployments."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
from pathlib import Path
import re
import subprocess
from threading import Thread
from urllib.parse import unquote, urlsplit

from playwright.sync_api import expect, sync_playwright

from candidate_hub import DIRECTORY_ASSETS
from check_candidate_directory_browser import ROOT, PATHS, active_cards, search_journeys


def git_bytes(revision, path):
    return subprocess.check_output(["git", "show", f"{revision}:{path}"], cwd=ROOT)


def without_versions(document):
    return re.sub(rb"(/assets/(?:candidate-hub\.css|candidate-hub\.js|candidate-family-hud\.js))\?v=[a-f0-9]+", rb"\1", document)


class Deployment:
    def __init__(self, previous=None, unversioned=None):
        self.phase = "old"
        self.requests = []
        self.documents = {path: (ROOT / path.lstrip("/") / "index.html").read_bytes() for path in PATHS.values()}
        self.old_documents = {
            path: git_bytes(previous, path.lstrip("/") + "index.html") if previous else without_versions(body)
            for path, body in self.documents.items()
        }
        self.unversioned = {
            path: git_bytes(unversioned, path.lstrip("/") + "index.html") if unversioned else without_versions(body)
            for path, body in self.documents.items()
        }
        self.old_assets = {
            "/assets/" + name: git_bytes(previous, "assets/" + name) if previous else (
                b".candidate-hub-legend ul { list-style-type: disc; }" if name.endswith(".css") else
                b"document.querySelector('[data-candidate-visible-count]').textContent = String(document.querySelectorAll('[data-candidate-card]').length);" if name == "candidate-hub.js" else b""
            )
            for name in DIRECTORY_ASSETS
        }
        if previous:
            self.old_assets["/assets/candidate-hub-directory.js"] = git_bytes(previous, "assets/candidate-hub-directory.js")

    def response(self, request_path):
        url = urlsplit(request_path)
        path = unquote(url.path)
        self.requests.append((self.phase, path, url.query))
        if path in self.documents:
            body = (self.old_documents if self.phase == "old" else
                    self.unversioned if self.phase.startswith("mixed") else self.documents)[path]
            # Revalidate HTML at deployment while assets remain fresh in the real browser cache.
            return body, "text/html; charset=utf-8", "no-cache", 200
        if self.phase == "blocked" and path == "/assets/candidate-hub.js":
            return b"", "text/plain", "no-store", 503
        use_old = self.phase == "old" or (
            self.phase == "mixed-css" and path == "/assets/candidate-hub.css"
        ) or (
            self.phase == "mixed-js" and path == "/assets/candidate-hub.js"
        )
        if use_old and path in self.old_assets:
            body = self.old_assets[path]
        else:
            file = (ROOT / path.lstrip("/")).resolve()
            if not file.is_relative_to(ROOT) or not file.is_file():
                return b"", "text/plain", "no-store", 404
            body = file.read_bytes()
        return body, mimetypes.guess_type(path)[0] or "application/octet-stream", "public, max-age=14400", 200


def run(previous=None, unversioned=None):
    deployment = Deployment(previous, unversioned)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body, content_type, cache, status = deployment.response(self.path)
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", cache)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"

    def visit(page, lang):
        page.goto(base + PATHS[lang], wait_until="load")
        page.locator("[data-candidate-search]").wait_for()
        page.wait_for_timeout(150)

    def disabled(page):
        return page.locator("[data-candidate-search]").is_disabled()

    def list_style(page):
        return page.locator("[data-candidate-legend] ul").evaluate("node => getComputedStyle(node).listStyleType")

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for lang in PATHS:
                for width in (390,1366):
                    context = browser.new_context(viewport={"width":width,"height":844}, has_touch=width<760)
                    page = context.new_page()
                    deployment.phase = "old"
                    visit(page, lang)
                    if previous:
                        expect(page.locator("[data-candidate-search]")).to_be_enabled()
                    deployment.phase = "mixed"
                    page.goto("about:blank")
                    visit(page, lang)
                    assert disabled(page), "unversioned navigation unexpectedly missed the old JS cache"
                    assert page.locator("[data-candidate-visible-count]").inner_text().isdigit()
                    assert list_style(page) != "none"
                    print(lang, width, "warm unversioned mismatch reproduced", flush=True)
                    page.reload(wait_until="load")
                    print(lang, width, "ordinary reload: search disabled =", disabled(page), flush=True)

                    deployment.phase = "fixed"
                    page.goto("about:blank")
                    visit(page, lang)
                    expect(page.locator("[data-candidate-search]")).to_be_enabled()
                    expect(page.locator("[data-candidate-filter-fallback]")).to_be_hidden()
                    assert list_style(page) == "none"
                    for name in DIRECTORY_ASSETS:
                        assert any(phase == "fixed" and path == "/assets/"+name and query.startswith("v=")
                                   for phase,path,query in deployment.requests), name
                    assert page.locator("[data-candidate-card]").first.locator("[data-evidence-state]").count() == 6
                    expect(page.locator("#fr27-app-hud-toggle")).to_have_attribute("aria-expanded","false" if width<760 else "true")
                    toggle = page.locator("[data-candidate-potential-toggle]")
                    toggle.focus()
                    page.keyboard.press("Enter")
                    expect(toggle).to_have_attribute("aria-expanded","true")
                    expect(page.locator(".candidate-hub-open:focus")).to_have_count(1)
                    search_journeys(page, lang)
                    # Ordinary repeat without clearing cache also remains functional.
                    page.goto("about:blank")
                    visit(page,lang)
                    expect(page.locator("[data-candidate-search]")).to_be_enabled()
                    context.close()
                    print(lang,width,"fixed warm-cache navigation passed",flush=True)

                    for phase in ("mixed-css","mixed-js","blocked"):
                        deployment.phase=phase
                        isolated=browser.new_context(viewport={"width":width,"height":844})
                        tab=isolated.new_page()
                        visit(tab,lang)
                        if phase=="mixed-css":
                            assert list_style(tab) != "none" and not disabled(tab)
                        elif phase=="mixed-js":
                            assert disabled(tab)
                        else:
                            expect(tab.locator("[data-candidate-filter-fallback]")).to_be_visible()
                            assert disabled(tab)
                            assert active_cards(tab).count() == tab.locator("[data-candidate-card]").count()
                            expect(tab.locator(".candidate-hub-open").first).to_be_visible()
                        isolated.close()
                    print(lang,width,"independent CSS, JS and blocked-script cases passed",flush=True)
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous-ref", help="Optional exact historical asset and HTML replay")
    parser.add_argument("--unversioned-ref", help="Optional exact historical incompatible HTML")
    args=parser.parse_args()
    run(args.previous_ref,args.unversioned_ref)
