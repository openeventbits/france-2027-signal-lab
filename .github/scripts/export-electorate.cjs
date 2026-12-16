// Run after python analysis_electorate.py, using the OG cover toolchain.
const { chromium } = require("playwright");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

(async () => {
  const dir = path.resolve(__dirname, "../../assets/analysis/david-lisnard-electorate");
  const browser = await chromium.launch({ executablePath: process.env.FR27_OG_EXECUTABLE || undefined });
  try {
    const page = await browser.newPage({ deviceScaleFactor: 4 });
    for (const language of ["en", "fr"]) {
      for (const figure of ["origins", "composition", "runoffs"]) {
        const file = path.join(dir, figure + "." + language);
        await page.goto(pathToFileURL(file + ".svg").href);
        await page.evaluate(() => document.fonts.ready);
        const outside = await page.evaluate(() => {
          const bounds = document.documentElement.getBoundingClientRect();
          return Array.from(document.querySelectorAll("text")).filter(t => {
            const r = t.getBoundingClientRect();
            return r.left < bounds.left || r.right > bounds.right || r.bottom > bounds.bottom;
          }).map(t => t.textContent);
        });
        if (outside.length) throw Error(file + " clipped text " + outside);
        await page.locator("svg").screenshot({ path: file + ".png" });
      }
    }
  } finally {
    await browser.close();
  }
})().catch(err => { console.error(err); process.exitCode = 1; });
