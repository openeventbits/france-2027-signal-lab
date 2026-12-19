// Run with node tests/reader-paths.mjs from tools/responsive-forensics.
import assert from "node:assert/strict";
import { startStaticServer } from "../src/server.mjs";
const { chromium } = await import(process.env.FR27_PLAYWRIGHT_MODULE || "playwright");
const server = await startStaticServer();
const browser = await chromium.launch({ executablePath: process.env.FR27_CHROMIUM });
try {
  for (const lang of ["fr", "en"]) {
    const prefix = lang === "fr" ? "" : "/en";
    for (const width of [358, 390, 1440]) {
      const page = await browser.newPage({
        viewport: { width, height: 844 }, deviceScaleFactor: width === 390 ? 2 : 1,
        reducedMotion: "reduce"
      });
      page.setDefaultTimeout(9000);
      const errors = [], png = [];
      page.on("pageerror", error => errors.push(error.message));
      await page.route("**/*", route => {
        const url = new URL(route.request().url());
        if (url.origin !== new URL(server.url).origin) return route.abort();
        if (/^\/assets\/candidates\/.*\.png$/.test(url.pathname)) png.push(url.pathname);
        return route.continue();
      });
      await page.addInitScript(() => {
        Object.defineProperty(navigator, "clipboard", {value: {writeText: async value => {
          if (window.denyCopy) throw Error("Denied for test");
          window.copied = value;
        }}});
      });
      const visit = async path => {
        await page.goto(new URL(path, server.url).href, {waitUntil: "networkidle"});
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width, path);
        // Analysis starts with the bottom bar collapsed on narrow screens.
        const handle = page.locator(".analysis-page #fr27-app-hud-toggle");
        if (await handle.count() && await handle.getAttribute("aria-expanded") === "false") {
          await handle.click();
          assert.equal(await handle.getAttribute("aria-expanded"), "true");
        }
        for (const kind of ["contact", "info"]) {
          const panel = page.locator("#fr27-hud-" + kind + "-popover");
          assert(await panel.evaluate(el => el.inert));
          const toggle = page.locator('[aria-controls="fr27-hud-' + kind + '-popover"]');
          await toggle.click();
          assert(!await panel.evaluate(el => el.inert));
          await page.keyboard.press("Escape");
          assert(await panel.evaluate(el => el.inert));
          assert(await toggle.evaluate(el => el === document.activeElement));
        }
      };
      await visit(prefix + "/");
      const feature = page.locator(".fr27-feature a");
      const story = await feature.getAttribute("href");
      assert(story.startsWith(lang === "fr" ? "/analyses/" : "/en/analysis/"));
      assert(await feature.isVisible());
      const source = page.locator("#race-source");
      const copy = page.locator(".fr27-copy-poll");
      const readLink = () => source.evaluate(el => el.href);
      const first = await readLink();
      assert.match(first, /#scenario-\d+$/);
      await copy.click();
      assert.equal(await page.evaluate(() => window.copied), first);
      await page.locator("#race-poll-tabs button").nth(1).click();
      assert.notEqual(await readLink(), first);
      await copy.click();
      assert.equal(await page.evaluate(() => window.copied), await readLink());
      await page.evaluate(() => { window.denyCopy = true; });
      await copy.click();
      const manual = page.locator(".fr27-poll-link");
      assert.equal(await manual.inputValue(), await readLink());
      assert(await manual.isVisible());
      await page.keyboard.press("Escape");
      assert(!await manual.isVisible());
      await visit(prefix + "/sondages/");
      const latest = page.locator(".fr27-recent-polls a:not([href^='#'])");
      assert.equal(await latest.count(), 3);
      assert(await latest.last().evaluate(el => el.getBoundingClientRect().bottom < innerHeight));
      await visit(prefix + "/candidates/");
      const faces = page.locator(".candidate-hub-portrait img:visible");
      await faces.last().scrollIntoViewIfNeeded();
      await faces.last().evaluate(el => el.decode());
      assert(await faces.last().evaluate(el => el.currentSrc.endsWith(".webp")));
      assert.deepEqual(png, []);
      await visit(prefix + "/candidates/david-lisnard/");
      const links = await page.locator(".fr27-reading a").evaluateAll(els => els.map(e => e.pathname));
      assert(links.length >= 2);
      await visit(links[0]);
      assert(await page.locator('.fr27-reading a[href="' + links[1] + '"]').count());
      assert(await page.locator('.fr27-reading a[href="' + prefix + '/candidates/david-lisnard/#polling"]').count());
      assert(await page.locator('.fr27-reading a[href^="' + prefix + '/sondages/"]').count());
      const archive = lang === "fr" ? "/analyses/" : "/en/analysis/";
      assert.equal(await page.locator(".analysis-return").getAttribute("href"), archive);
      await visit(archive);
      assert.equal(await page.locator(".analysis-entry a").first().getAttribute("href"), story);
      assert.equal(await page.locator(".analysis-rss").getAttribute("href"), archive + "feed.xml");
      assert.deepEqual(errors, []);
      await page.close();
      console.log(lang, width, "passed");
    }
  }
} finally {
  await browser.close();
  await server.close();
}
