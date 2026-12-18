// Run from tools/responsive-forensics with node tests/homepage-performance.mjs.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { startStaticServer } from "../src/server.mjs";

const { chromium } = await import(process.env.FR27_PLAYWRIGHT_MODULE || "playwright");
const server = await startStaticServer();
const wire = JSON.parse(readFileSync(new URL("../../../news_wire.json", import.meta.url)));
const history = JSON.parse(readFileSync(new URL("../../../candidate_agenda_history.json", import.meta.url)));
const browser = await chromium.launch({ executablePath: process.env.FR27_CHROMIUM });
try {
  for (const locale of ["fr", "en"]) {
    for (const width of [390, 900, 1440]) {
      const page = await browser.newPage({ viewport: { width, height: 844 }, reducedMotion: "reduce" });
      page.setDefaultTimeout(12000);
      const errors = [];
      page.on("pageerror", error => errors.push(error.message));
      const requests = [];
      page.on("request", request => requests.push(new URL(request.url()).pathname));
      const url = new URL(locale === "fr" ? "/" : "/en/", server.url);
      await page.goto(url.href, { waitUntil: "networkidle" });
      assert.equal(await page.locator("html").getAttribute("data-news-ready"), "true");
      assert.ok(await page.locator("*").count() < 5000);
      assert.equal(await page.locator("#election-news-list article, #candidate-coverage-list article").count(), 0);
      for (const file of ["news_wire", "candidate_agenda_history", "campaign_events", "second_round_polls"]) {
        assert.ok(!requests.includes("/" + file + ".json"), file);
      }
      const media = JSON.parse(await page.locator("#published-media-snapshot").textContent());
      const summary = JSON.parse(await page.locator("#published-dashboard-summary").textContent());
      assert.equal(summary.news.generated_at, wire.generated_at);
      assert.deepEqual(summary.news.counts, wire.counts);
      assert.deepEqual(summary.profiles, history.candidates.map(({ candidate_id, tracking_start, cumulative_profile }) =>
        ({ candidate_id, tracking_start, cumulative_profile })));
      assert.equal(media.electionNewsCount, wire.election_news.length);
      assert.equal(media.candidateWatchCount, wire.candidate_watch.length);
      assert.equal(media.publisherRanking.reduce((sum, row) => sum + row.count, 0), wire.election_news.length);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width);
      const ledger = page.locator(".changes-ledger-scroll");
      const size = await ledger.locator(".changes-ledger-entry").count();
      if (size === 16) {
        await ledger.evaluate(node => { node.scrollTop = node.scrollHeight; });
        await page.waitForFunction(() => document.querySelectorAll(".changes-ledger-entry").length > 16);
      }
      await page.locator('[data-top-media-tab="coverage"]').click();
      await page.locator("[data-election-coverage-open]").click();
      const feed = page.locator("[data-ecm-feed-list]");
      const rows = feed.locator(".ecm-feed-row");
      assert.equal(await rows.count(), media.feedItems.length);
      const search = page.locator("[data-ecm-search]");
      await search.fill(media.feedItems[0].headline);
      assert.ok(await rows.count() >= 1);
      await search.fill("");
      if (width === 390) {
        const more = feed.locator("button").last();
        await page.route("**/news_wire.json", route => route.fulfill({ status: 503 }), { times: 1 });
        await more.click();
        await feed.getByText(/Retry|Réessayer/).waitFor();
        await more.click();
        await page.locator("[data-ecm-candidate]").waitFor();
        await page.locator("[data-ecm-sort]").selectOption("oldest");
        const oldest = [...wire.election_news].sort((a,b) =>
          Date.parse(a.published_at) - Date.parse(b.published_at) || a.id.localeCompare(b.id))[0];
        assert.equal((await rows.first().locator("h4").innerText()).trim(), oldest.headline);
        await feed.locator("button").last().click();
        assert.equal(await rows.count(), 50);
        assert.ok(!(await rows.first().innerText()).includes(oldest.headline));
        await page.locator("[data-ecm-candidate]").selectOption({ index: 1 });
        assert.ok(await rows.count() > 0);
        await page.locator("[data-ecm-candidate]").selectOption({ index: 0 });
        await page.locator("[data-ecm-publisher]").selectOption({ index: 1 });
        assert.ok(await rows.count() > 0);
      }
      await page.keyboard.press("Escape");
      for (const view of ["agenda", "issues", "events", "runoff", "candidates"]) {
        const picker = page.locator("[data-tier3-workspace-control] select, [data-tier2-workspace-control] select");
        if (width < 1024) await picker.selectOption(view);
        else await page.locator("#signal-" + view + "-tab").click();
        const panel = page.locator("#signal-" + view + "-panel");
        await panel.waitFor();
        await page.waitForFunction(id => document.getElementById(id).querySelectorAll("*").length > 50,
          "signal-" + view + "-panel");
        assert.equal(new URL(page.url()).hash, "#signal-" + view);
        assert.equal(await page.locator(".hybrid-panel:not([hidden])").count(), 1);
      }
      assert.equal(requests.filter(path => path === "/campaign_events.json").length, 1);
      assert.equal(requests.filter(path => path === "/second_round_polls.json").length, 1);
      if (width === 900) {
        await page.goto(url.href + "#signal-events", { waitUntil: "networkidle" });
        await page.locator("#signal-events-panel").waitFor();
        await page.locator("#signal-events-panel [data-hybrid-event-id]").first().waitFor({ state: "attached" });
      }
      assert.deepEqual(errors, []);
      console.log(locale, width, "passed");
      await page.close();
    }
  }
} finally {
  await browser.close();
  await server.close();
}
