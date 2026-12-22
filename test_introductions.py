"""Contracts for the bilingual introduction and its narrow production writer."""

import json
from pathlib import Path
import copy
from datetime import datetime, timedelta, UTC
import shutil
import tempfile
import unittest
from urllib.parse import urlsplit
from xml.etree import ElementTree

from lxml import html

import build_introductions as intro
import build_route_registry as registry
from analysis_links import article_paths, publications
from candidate_hub import directory_asset_urls, render_hub
from candidate_portraits import load_candidate_portraits
from test_production_publication_queue import production_concurrency

ROOT = intro.ROOT


class CandidateDirectoryIntroductionTests(unittest.TestCase):
    def test_generated_directories_supply_bilingual_introduction_profiles(self):
        portrait = load_candidate_portraits(ROOT / "index.html")["Marine Le Pen"]
        model = {
            "candidates": [
                {
                    "candidate_id": "marine-le-pen",
                    "candidate_name": "Marine Le Pen",
                    "routes": {"fr": "/candidates/marine-le-pen/", "en": "/en/candidates/marine-le-pen/"},
                    "status": "declared",
                    "portrait_path": portrait,
                    "availability": {},
                },
                {
                    "candidate_id": "zoe-abel",
                    "candidate_name": "Zoë Abel",
                    "routes": {"fr": "/candidates/zoe-abel/", "en": "/en/candidates/zoe-abel/"},
                    "status": "active_potential",
                    "portrait_path": None,
                    "availability": {},
                },
            ],
            "count": 2,
            "statuses": ["declared", "active_potential"],
            "status_counts": {"declared": 1, "active_potential": 1, "party_selected": 0, "primary_contender": 0},
        }
        for lang, path in (("fr", "/candidates/"), ("en", "/en/candidates/")):
            with self.subTest(lang=lang):
                directory = html.fromstring(render_hub(
                    model, lang=lang, favicon_markup="", og_image="",
                    hud_metrics={"domains": 0}, asset_urls=directory_asset_urls(ROOT),
                ))
                markup = intro.candidate_profile_links(directory, ROOT, path)
                profiles = html.fromstring("<ul>" + "".join(markup) + "</ul>").xpath("./li/a")
                self.assertEqual(
                    [profile.get("href") for profile in profiles],
                    [intro.live + path + slug + "/" for slug in ("zoe-abel", "marine-le-pen")],
                )
                self.assertEqual([profile.xpath("./text()") for profile in profiles], [["Zoë Abel"], ["Marine Le Pen"]])
                self.assertEqual(profiles[0].xpath('./span[@class="initials"]/text()'), ["ZA"])
                self.assertEqual(
                    profiles[1].xpath("./img/@src"), [f"/assets/candidates/thumbs/{Path(portrait).stem}-192.webp"]
                )

    def test_rejects_missing_duplicate_and_invalid_dossier_links(self):
        valid = '<a class="candidate-hub-open" href="/candidates/example/">Open</a>'
        for links in (
            "",
            '<a class="candidate-hub-open">Open</a>',
            valid + '<a class="candidate-hub-open">Open</a>',
            valid * 2,
            valid.replace("/candidates/", "/en/candidates/"),
            valid.replace("/example/", "/another-candidate/"),
            valid.replace("/example/", "/example/?copy=1"),
            valid.replace("/candidates/", "https://example.com/candidates/"),
        ):
            with self.subTest(links=links):
                directory = html.fromstring(
                    '<article data-candidate-card data-candidate-id="example" '
                    f'data-candidate-name="Example Candidate"><h2>Example Candidate</h2>{links}</article>'
                )
                with self.assertRaisesRegex(ValueError, "exactly one candidate dossier link to /candidates/example/"):
                    intro.candidate_profile_links(directory, ROOT, "/candidates/")


class IntroductionTests(unittest.TestCase):
    def test_pair_and_sources(self):
        self.assertEqual(intro.build(check=True), [])
        census = json.loads((ROOT / "route_registry.json").read_text("utf8"))
        by_path = {row["path"]: row for row in census["routes"]}
        core = ElementTree.parse(ROOT / "sitemap-core.xml")
        locations = [el.text for el in core.findall(".//{*}loc")]
        self.assertEqual(intro.ROUTES, {"fr": "/home/", "en": "/en/home/"})
        profiles = []
        for lang, path in intro.ROUTES.items():
            prefix = "/en" if lang == "en" else ""
            dashboard = prefix + "/"
            self.assertEqual(by_path[dashboard]["route_id"], "home:" + lang)
            self.assertEqual(by_path[path]["route_id"], "introduction:" + lang)
            self.assertEqual(locations.count(intro.canonical(lang)), 1)
            for other in ("candidates", "sondages", "analyses" if lang == "fr" else "analysis"):
                source = ROOT / by_path[prefix + "/" + other + "/"]["source_file"]
                hub = html.fromstring(source.read_text("utf8"))
                links = hub.xpath("//a[@href=$path]", path=path)
                self.assertEqual(len(links), 3)
                self.assertEqual(sum(a.get("class") == "candidate-brand" for a in links), 1)
                self.assertEqual(sum(a.text_content().strip().upper() in ("HOME", "ACCUEIL") for a in links), 1)
                self.assertEqual(sum("France 2027 Signal Lab →" in a.text_content() for a in links), 1)
            document = (ROOT / by_path[path]["source_file"]).read_text("utf8")
            self.assertNotRegex(document.lower(), r"noindex|localhost|127\.0\.0\.1|fr27|posthog")
            doc = html.fromstring(document)
            self.assertEqual(doc.xpath("//script[@src]/@src"), ["/assets/intro/intro.js"])
            self.assertEqual(doc.xpath('//a[@class="primary"]/@href'), [intro.live + dashboard])
            self.assertEqual(doc.xpath('//nav[@class="languages"]/a/@href'), list(intro.ROUTES.values()))
            canonical = intro.canonical(lang)
            self.assertEqual(doc.xpath('//link[@rel="canonical"]/@href'), [canonical])
            self.assertEqual(doc.xpath('//meta[@property="og:url"]/@content'), [canonical])
            self.assertEqual(
                json.loads(doc.xpath('//script[@type="application/ld+json"]/text()')[0])["url"], canonical
            )
            for key in ("fr", "en", "x-default"):
                target = intro.canonical("fr" if key == "x-default" else key)
                self.assertEqual(doc.xpath("//link[@hreflang=$key]/@href", key=key), [target])
            png = intro.live + f"/assets/intro/share-{lang}.png"
            for query in ('@property="og:image"', '@name="twitter:image"'):
                self.assertEqual(doc.xpath(f"//meta[{query}]/@content"), [png])
            self.assertEqual(doc.xpath('//meta[@property="og:image:width"]/@content'), ["1200"])
            self.assertEqual(doc.xpath('//meta[@property="og:image:height"]/@content'), ["630"])
            self.assertEqual(
                doc.xpath('//link[@type="application/rss+xml"]/@href'),
                [doc.xpath('//a[@class="rss"]/@href')[0]],
            )
            for href in doc.xpath("//a/@href|//img/@src|//script/@src|//link/@href"):
                url = urlsplit(href)
                if href.startswith("#"):
                    self.assertIsNotNone(doc.get_element_by_id(url.fragment))
                elif url.hostname in (None, "france2027.app") and url.scheme != "mailto":
                    if url.path.endswith("/"):
                        self.assertIn(url.path, by_path)
                        target = ROOT / by_path[url.path]["source_file"]
                    else:
                        target = ROOT / url.path.lstrip("/")
                    self.assertTrue(target.is_file(), href)
            links = doc.xpath('//ul[@class="profiles"]/li/a')
            profiles.append([urlsplit(a.get("href")).path.split("/")[-2] for a in links])
            stories = doc.xpath('//section[@class="research"]//li/a')
            published = publications(ROOT)[:2]
            self.assertEqual(len(stories), len(published))
            for item, record in zip(stories, published):
                self.assertEqual(item.get("href"), intro.live + article_paths(record)[lang])
                self.assertEqual(item.xpath("./span/text()"), [record["editions"][lang]["title"]])
                self.assertTrue(
                    record["editions"][lang]["subtitle"].startswith(item.xpath("./p/text()")[0])
                )
        self.assertEqual(*profiles)
        self.assertEqual(len(profiles[0]), len(set(profiles[0])))
        script = (ROOT / "assets/intro/intro.js").read_text("utf8")
        self.assertNotRegex(
            script, r"fetch\(|XMLHttpRequest|localStorage|sessionStorage|document.cookie|sendBeacon"
        )
        self.assertIn("const SITEWIDE = false;", (ROOT / "assets/fr27-analytics.js").read_text("utf8"))

    def test_surname(self):
        self.assertEqual(intro.surname("Marine Le Pen")[0], "le pen")
        self.assertEqual(intro.surname("Dominique de Villepin")[0], "villepin")
        self.assertEqual(intro.surname("Aurore Bergé")[0], "berge")

    def test_selective_publication_preserves_census(self):
        baseline = json.loads(registry.REGISTRY_PATH.read_text("utf8"))
        effective = max(r["lastmod"] for r in baseline["routes"])
        for selective in (False, True):
            self.assertEqual(
                registry.build_registry(effective_date=effective, candidate_and_core_only=selective),
                baseline,
            )

    def test_writer(self):
        workflow = (ROOT / ".github/workflows/publish-introductions.yml").read_text("utf8")
        self.assertEqual(len(production_concurrency(workflow)), 1)
        for contract in (
            "workflow_dispatch:",
            "workflow_run:",
            "schedule:",
            "branches: [main]",
            "github.event.workflow_run.conclusion == 'success'",
            "github.event.workflow_run.head_repository.full_name == github.repository",
            "ref: main",
            "git fetch origin main",
            "git push origin HEAD:main",
            "git diff --cached --quiet",
            "steps.publish.outputs.pushed",
            "/pages/builds",
            "build_introductions.py --check",
            "build_route_registry.py --check",
            "build_sitemaps.py --check",
        ):
            self.assertIn(contract, workflow)
        producers = workflow.split("workflows:")[1].split("types:")[0]
        self.assertNotIn("Publish introductions", producers)
        for job in [
            "Update polls",
            "Publish issue family",
            "Publish agenda family",
            "Publish candidate family",
            "Update candidate universe",
        ]:
            self.assertIn(job, producers)
        allowed = set(
            workflow.split("git add -- ")[1].split("git diff --cached")[0].replace("\\", "").split()
        )
        self.assertEqual(
            allowed,
            {
                "home/index.html",
                "en/home/index.html",
                "assets/intro/share-fr.png",
                "assets/intro/share-en.png",
                "assets/intro/cards.json",
                "route_registry.json",
                "sitemap.xml",
                "sitemap-core.xml",
            },
        )
        self.assertNotIn("--force", workflow)

    def test_simulated_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.simulate(Path(tmp))

    def simulate(self, root):
        def write(name, value):
            (root / name).write_text(json.dumps(value, ensure_ascii=False), "utf8")

        def read(name):
            return json.loads((ROOT / name).read_text("utf8"))

        def build():
            return [html.fromstring(body) for body in intro.documents(root, today).values()]

        def block(page, n):
            return page.get_element_by_id("days-" + str(n))

        def peak(page, n):
            return block(page, n).xpath('.//*[@class="peak"]')[0].text_content()

        def counts(page):
            return page.xpath('//*[@class="stats"]//span[@class="number"]/text()')

        def total(page, n):
            return "".join(x for x in block(page, n).xpath(".//b")[0].text_content() if x.isdigit())

        def bar(page, idx):
            return block(page, 90).xpath(".//i")[idx]

        today = datetime.now(UTC).date()
        published = "content/analysis/publications.json"
        coverage = "issue_coverage_history.json"
        for name in [
            "agenda_pages_manifest.json",
            "issue_pages_manifest.json",
            "candidates/index.html",
            "en/candidates/index.html",
            "poll_explorer.json",
            published,
            coverage,
            "home/index.html",
            "en/home/index.html",
        ]:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, root / name)
        shutil.copytree(ROOT / "assets/intro", root / "assets/intro")
        shutil.copytree(ROOT / "assets/candidates/thumbs", root / "assets/candidates/thumbs")
        self.assertEqual(intro.build(root, check=True, today=today), [])
        (root / "home/index.html").write_text("stale", encoding="utf8")
        with self.assertRaisesRegex(ValueError, "home/index.html"):
            intro.build(root, check=True, today=today)
        self.assertEqual((root / "home/index.html").read_text("utf8"), "stale")
        self.assertEqual(intro.build(root, today=today), ["home/index.html"])
        self.assertEqual(intro.build(root, today=today), [])
        d = read(coverage)
        end = today - timedelta(days=1)
        start = end - timedelta(days=89)
        d["period"].update(start_date=str(start), end_date=str(today), current_utc_day_excluded=False)
        ds = [
            {"date": str(start + timedelta(days=i)), "item_count": 1, "publisher_count": 1}
            for i in range(91)
        ]
        d["corpus"]["daily"] = ds
        ds[90]["item_count"] = 5000
        ds[0]["item_count"] = ds[31]["item_count"] = 970
        ds[62]["item_count"] = 777
        ds[87].update(item_count=0, publisher_count=0)
        ds[85].pop("publisher_count")
        ds[83].pop("item_count")
        del ds[75]
        write(coverage, d)
        seeded = build()
        for p in seeded:
            assert total(p, 90) == str(90 - 2 - 1 + 969 * 2 + 776)
            assert total(p, 30) == str(30 - 2 - 1 + 776)
            assert "970" in peak(p, 90) and "777" in peak(p, 30)
            assert str((start + timedelta(days=31)).day) + " " in peak(p, 90) and (
                " et le " in peak(p, 90) or " and " in peak(p, 90)
            )
            assert bar(p, 75).get("class") == bar(p, 83).get("class") == "missing"
            assert bar(p, 87).get("class") == "zero" and "0 articles" in bar(p, 87).get("data-label")
            assert bar(p, 85).get("data-label").endswith("1 article")
            assert "5000" not in peak(p, 90) and bar(p, 89).get("data-label").startswith(
                str(end.day) + " "
            )
        ds[:] = [dict(date=str(end), item_count=0, publisher_count=0)]
        write(coverage, d)
        for p in build():
            assert total(p, 90) == "0" and bar(p, -1).get("class") == "zero"
            assert "pic" not in peak(p, 90).lower() and "peak" not in peak(p, 90).lower()
        ds.clear()
        write(coverage, d)
        for p in build():
            assert total(p, 30) == "" and bar(p, -1).get("class") == "missing"
        # Move the input's final complete date forward one day and add an article and wave.
        d = read(coverage)
        d["period"].update(start_date=str(start), end_date=str(end - timedelta(days=1)))
        d["corpus"]["daily"] = [
            dict(date=str(start + timedelta(days=i)), item_count=2, publisher_count=1) for i in range(89)
        ]
        write(coverage, d)
        older = build()
        d["period"].update(end_date=str(end))
        d["corpus"]["daily"].append(dict(date=str(end), item_count=854, publisher_count=12))
        write(coverage, d)
        stories = read(published)
        record = copy.deepcopy(stories[0])
        record.update(id="test-next", published_on=str(today + timedelta(days=180)), modified_on=None)
        for lang, ed in record["editions"].items():
            ed.update(
                title="Test " + lang, slug="test-" + lang, subtitle="Test excerpt. Second sentence."
            )
        write(published, [*stories, record])
        polls = read("poll_explorer.json")
        wave = copy.deepcopy(polls["waves"][0])
        wave.update(
            wave_id="fixture-wave", pollster="Test", fieldwork_start=str(end), fieldwork_end=str(end)
        )
        polls["waves"].append(wave)
        metrics = polls["default_2027"]["metrics"]
        metrics["wave_count"] += 1
        metrics["scenario_count"] += sum(
            s["election_scope"] != "retrospective_2022_revote" for s in wave["scenarios"]
        )
        write("poll_explorer.json", polls)
        for directory in ("candidates", "en/candidates"):
            path = root / directory / "index.html"
            doc = html.fromstring(path.read_text("utf8"))
            doc.xpath("//*[@data-candidate-card]")[0].drop_tree()
            path.write_text(html.tostring(doc, encoding="unicode"), "utf8")
        agenda = read("agenda_pages_manifest.json")
        next(t for t in agenda["pages"] if t["lifecycle"] == "current")["lifecycle"] = "historical"
        write("agenda_pages_manifest.json", agenda)
        with self.assertRaisesRegex(ValueError, "Stale introduction cards"):
            intro.build(root, check=True, today=today)
        for lang, prev, p in zip(("fr", "en"), older, build()):
            self.assertEqual(int(counts(p)[0]), int(counts(prev)[0]) - 1)
            self.assertEqual(int(counts(p)[3]), int(counts(prev)[3]) - 1)
            assert total(p, 30) == "912" and total(p, 90) == "1032"
            assert bar(prev, -1).get("data-label") != bar(p, -1).get("data-label")
            assert str(end.day) + " " in peak(p, 90) and "854" in peak(p, 30)
            assert int(counts(p)[1]) == int(counts(prev)[1]) + 1
            assert p.xpath('//*[@class="surveys"]//strong/text()')[0] == "Test"
            a = p.xpath('//*[@class="research"]//li/a')[0]
            assert a.get("href").endswith("/test-" + lang + "/")
            assert a.xpath("./p/text()") == ["Test excerpt."]
            assert a.xpath("./time/@datetime") == [record["published_on"]]
