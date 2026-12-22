// Run after build_analysis_pages.py, then rebuild the pages to publish new PNG links.
// No browser is needed for normal rebuilds. Existing frozen charts are reused.
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { repoRoot } from "./paths.mjs";
import { startStaticServer } from "./server.mjs";
const {chromium} = await import(process.env.FR27_PLAYWRIGHT_MODULE || "playwright");
const records = JSON.parse(fs.readFileSync(path.join(repoRoot, "content/analysis/publications.json")));
const selected = process.env.FR27_ANALYSIS_ID;
const fonts = process.env.FR27_CHART_FONT_DIR;
const localFonts = fonts ? ["DejaVuSans.ttf", "DejaVuSans-Bold.ttf"].map((file, i) =>
  '@font-face{font-family:"DejaVu Sans";font-weight:' + (i ? "700" : "400 600") +
  ';src:url(data:font/ttf;base64,' + fs.readFileSync(path.join(fonts, file)).toString("base64") + ')}'
).join("\n") : "";
const browser = await chromium.launch({executablePath: process.env.FR27_CHROMIUM});
const server = await startStaticServer();
const styles = `
  body.analysis-page { display:block; margin:0; padding:0; background:#071725; }
  .export-chart { box-sizing:border-box; width:800px; border:0; border-radius:0;
    color:#ecf6ff; background:#071725; padding:30px 40px 26px;
    font: 500 18px/1.35 "DejaVu Sans",Arial,sans-serif; }
  .export-brand { display:flex; justify-content:space-between; align-items:center;
    margin-bottom:24px; padding-bottom:16px; border-bottom:1px solid #285069;
    color:#a8c1d6; font-size:15px; font-variant-numeric:tabular-nums; }
  .export-brand strong { border-left:6px solid #4cdfff; padding-left:12px; color:#6ce4ff;
    letter-spacing:1.4px; font-size:17px; }
  .export-chart h3 { line-height:1.15; font-size:31px; letter-spacing:-.8px; text-wrap:balance; }
  .export-chart .analysis-figure-subtitle { margin:9px 0 22px; color:#c3daed; font-size:19px; }
  .export-chart .analysis-table { font-size:18px; line-height:1.35; }
  .export-chart .analysis-table :is(td,th) { padding-block:13px; }
  .export-chart .analysis-table thead th {
    font-size:17px; letter-spacing:0; line-height:1.25; text-transform:none; white-space:normal; }
  .export-chart .analysis-table.analysis-bars-dual th:first-child { width:32%; }
  .export-chart .analysis-bar-cell { grid-template-columns:minmax(0,1fr) 3.3em; }
  .export-chart .analysis-bar { height:13px; background:#112f44; }
  .export-chart .analysis-bar::before { background:#77a4c3; }
  .export-chart .analysis-highlight .analysis-bar::before { background:#46deff; }
  .export-chart .analysis-legend { font-size:18px; font-weight:650; }
  .export-chart .analysis-line { width:96%; }
  .export-chart figcaption { padding-top:16px; font-size:15px; line-height:1.44; color:#bdd2e4; }
  .export-chart figcaption :is(p,a) { font-size:inherit; }
  .export-chart .analysis-source, .export-chart .analysis-source a {
    color:#77deee; text-decoration:none; font-weight:600; }
  .export-chart .analysis-source { margin-top:12px; }
  .export-url { padding-top:15px; margin-top:17px; border-top:1px solid #285069;
    color:#ecf6ff; font-size:15px; font-weight:600; overflow-wrap:anywhere; }
`;
try {
  const page = await browser.newPage({viewport:{width:960,height:1500}, deviceScaleFactor:2});
  await page.route("**/*", route => {
    const req = route.request();
    return new URL(req.url()).origin === new URL(server.url).origin &&
      ["document", "stylesheet", "font"].includes(req.resourceType()) ? route.continue() : route.abort();
  });
  for (const record of records.filter(r => r.published_on && r.figures && (!selected || r.id === selected))) {
    for (const lang of ["fr", "en"]) {
      const url = (lang === "fr" ? "/analyses/" : "/en/analysis/") + record.editions[lang].slug + "/";
      const response = await page.goto(new URL(url, server.url).href);
      assert(response.ok(), url);
      await page.addStyleTag({content:localFonts + styles});
      const outputs = await page.evaluate(() => {
        const cards = [...document.querySelectorAll("figure.analysis-figure")];
        const assets = cards.map(card => {
          const controls = card.querySelector(".chart-actions");
          const link = controls.querySelector(".chart-link").href;
          const header = document.createElement("div");
          header.className = "export-brand";
          const brand = document.createElement("strong");
          brand.textContent = "FRANCE 2027  /  SIGNAL LAB";
          const date = document.createElement("span");
          date.textContent = (document.documentElement.lang === "fr" ? "Publié le " : "Published ") +
            controls.dataset.chartDate;
          header.append(brand, date);
          card.prepend(header);
          card.classList.add("export-chart");
          const footer = document.createElement("div");
          footer.className = "export-url";
          footer.textContent = link.replace(/^https:\/\//, "");
          card.append(footer);
          card.querySelector("details")?.remove();
          controls.remove();
          return controls.dataset.chartAsset;
        });
        document.body.replaceChildren(...cards);
        return assets;
      });
      if (fonts || record.local_fonts) {
        await page.evaluate(async ([dejavu, inter]) => {
          const checks = [];
          if (dejavu) checks.push(document.fonts.load('500 18px "DejaVu Sans"'),
            document.fonts.load('700 18px "DejaVu Sans"'));
          if (inter) checks.push(document.fonts.load("700 16px Inter"));
          const loaded = await Promise.all(checks);
          if (loaded.some(matches => !matches.length)) throw Error("Expected chart font did not load");
          await document.fonts.ready;
        }, [Boolean(fonts), Boolean(record.local_fonts)]);
      }
      assert(outputs.length > 0, url);
      for (const [index, asset] of outputs.entries()) {
        assert.match(asset, /^\/assets\/analysis\/[a-z0-9-]+\/charts\/[a-z0-9-]+\.(fr|en)\.[a-f0-9]{16}\.png$/);
        const file = path.join(repoRoot, asset);
        if (fs.existsSync(file) && !process.argv.includes("--refresh")) continue;
        const card = page.locator(".export-chart").nth(index);
        assert(await card.evaluate(el => el.offsetWidth === 800 && el.scrollWidth === 800 &&
          el.querySelector(".analysis-source a") && el.querySelector(".analysis-source").offsetHeight > 0), asset);
        fs.mkdirSync(path.dirname(file), {recursive:true});
        const png = await card.screenshot({type:"png", animations:"disabled"});
        assert.equal(png.readUInt32BE(16), 1600);
        fs.writeFileSync(file, png);
        console.log(asset, png.length);
      }
    }
  }
} finally {
  await browser.close();
  await server.close();
}
