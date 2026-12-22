// Run from tools/responsive-forensics with node tests/analysis-sharing.mjs.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {repoRoot} from "../src/paths.mjs";
import {startStaticServer} from "../src/server.mjs";
const {chromium} = await import(process.env.FR27_PLAYWRIGHT_MODULE || "playwright");
const browser = await chromium.launch({executablePath: process.env.FR27_CHROMIUM});
const server = await startStaticServer();
const local = s => new URL(s, server.url).href;
const pages = new Map([["david-lisnard", 3], ["david-lisnard-electorate", 3], ["lecornu-budget", 4]]);
const prefix = lang => lang === "fr" ? "/analyses/" : "/en/analysis/";
try {
  for (const lang of ["fr","en"]) {
    for (const width of [358,390,1440]) {
      const page = await browser.newPage({viewport:{width,height:844},reducedMotion:"reduce"});
      const requests = [], errors = [];
      page.setDefaultTimeout(8000);
      page.on("pageerror",e=>errors.push(e.message));
      await page.route("**/*",route=>{
        const url = new URL(route.request().url());
        if (url.origin !== new URL(server.url).origin) return route.abort();
        requests.push(url.pathname);
        return route.continue();
      });
      await page.addInitScript(()=>{
        Object.defineProperty(navigator,"clipboard",{value:{writeText:async value=>{
          if (window.deny) throw Error("Denied for test");
          window.copied=value;
        }}});
      });
      for (const [slug, count] of pages) {
        const url = prefix(lang)+slug+"/";
        const canonical = "https://france2027.app"+url;
        requests.length=0;
        await page.goto(local(url+"?ref=private"), {waitUntil:"load"});
        assert(!requests.some(p=>p.includes("/charts/")), "PNG requested on article load");
        assert.equal(await page.locator('link[rel=canonical]').getAttribute("href"),canonical);
        const charts = page.locator("figure.analysis-figure");
        assert.equal(await charts.count(),count);
        for (let n=0;n<count;n++) {
          const figure = charts.nth(n);
          const hash = "#"+await figure.locator("h3").getAttribute("id");
          const expected = canonical+hash;
          const controls = figure.locator("[data-chart-copy]");
          assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
          await controls.first().focus();
          await page.keyboard.press("Enter");
          assert.equal(await page.evaluate(()=>window.copied),expected);
          await controls.last().click();
          const citation = await page.evaluate(()=>window.copied);
          assert(citation.includes(await figure.locator("h3").textContent()));
          assert(citation.includes(await page.locator(".analysis-heading h1").textContent()));
          assert(citation.endsWith(expected));
          await page.evaluate(()=>window.deny=true);
          await controls.last().click();
          const field=figure.locator("input");
          assert.equal(await field.inputValue(),citation);
          assert(await field.evaluate(el=>document.activeElement===el && el.selectionStart===0 && el.selectionEnd===el.value.length));
          await page.keyboard.press("Escape");
          assert(await controls.last().evaluate(el=>el===document.activeElement));
          await page.evaluate(()=>window.deny=false);
          const link=figure.locator(".chart-download");
          const [download]=await Promise.all([page.waitForEvent("download"),link.click()]);
          const file=path.join(repoRoot,await link.getAttribute("href"));
          assert.equal(download.suggestedFilename(),await link.getAttribute("download"));
          assert(fs.readFileSync(file).equals(fs.readFileSync(await download.path())));
          await page.goto(local(url+hash));
          await page.waitForFunction(()=>document.querySelector(":target")?.getBoundingClientRect().top<180);
          assert(await figure.locator("h3").evaluate(el=>el.matches(":target")&&el.getBoundingClientRect().top>=0));
          const other=lang==="en"?"fr":"en";
          const switcher=page.locator('.candidate-language a[hreflang="'+other+'"]');
          await page.waitForFunction(([other,hash])=>document.querySelector('.candidate-language a[hreflang="'+other+'"]').hash===hash,[other,hash]);
          assert.equal(await switcher.getAttribute("href").then(s=>new URL(s,server.url).pathname),prefix(other)+slug+"/");
          if (n===count-1) {
            await switcher.click();
            await page.waitForURL(local(prefix(other)+slug+"/"+hash));
            assert.equal(await page.locator("h3:target").count(),1);
            await page.goto(local(url));
          }
        }
        await page.locator("[data-analysis-share] [data-copy-link]").click();
        assert.equal(await page.evaluate(()=>window.copied),canonical);
        console.log(lang,width,slug,"passed");
      }
      assert.deepEqual(errors,[]);
      await page.close();
    }
  }
} finally {
  await browser.close();
  await server.close();
}
