// Generate the four landscape social graphics and verify each downloadable SVG.
const { chromium } = require("playwright");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const assert = require("node:assert/strict");

(async () => {
  const dir = path.resolve(__dirname, "../../assets/analysis/presidential-competition");
  const browser = await chromium.launch({ executablePath: process.env.FR27_OG_EXECUTABLE || undefined });
  try {
    const page = await browser.newPage({ deviceScaleFactor: 2 });
    for (const lang of ["en", "fr"]) {
      for (const name of ["f01", "f02", "f03", "f04", "f05", "f04.x", "f05.x"]) {
        const stem = path.join(dir, `${name}.${lang}`);
        await page.goto(pathToFileURL(`${stem}.svg`).href);
        const diagnostics = await page.evaluate(async () => {
          await document.fonts.load("700 16px Inter");
          await document.fonts.ready;
          const root = document.documentElement;
          const bounds = root.getBoundingClientRect();
          return {
            fontLoaded: [...document.fonts].some(font => font.family === "Inter" && font.status === "loaded"),
            outside: [...root.querySelectorAll("text")].filter(text => {
              const box = text.getBoundingClientRect();
              return box.left < bounds.left || box.top < bounds.top || box.right > bounds.right || box.bottom > bounds.bottom;
            }).map(text => text.textContent),
          };
        });
        assert(diagnostics.fontLoaded, `${stem}: Inter did not load`);
        assert.deepEqual(diagnostics.outside, [], `${stem}: clipped text`);
        if (name.includes(".x")) await page.locator("svg").screenshot({ path: `${stem}.png`, animations: "disabled" });
        console.log(`${name}.${lang}: font and SVG bounds verified`);
      }
    }
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
