const path = require("node:path");
const { chromium } = require("playwright");

const output = process.env.FR27_OG_OUTPUT;
const url = process.env.FR27_OG_URL;

if (!output || !url) {
  throw new Error("FR27_OG_OUTPUT and FR27_OG_URL are required");
}

const requiredDatasets = [
  "polls",
  "recentChanges",
  "news",
];

async function captureAnalysis(browser) {
  const page = await browser.newPage({ viewport: { width: 1200, height: 630 } });
  const response = await page.goto(url, { waitUntil: "domcontentloaded", timeout: 45_000 });
  if (!response?.ok()) throw new Error("Analysis article preview did not load");

  await page.evaluate(() => {
    const h1 = document.querySelector(".analysis-heading h1");
    const logo = document.querySelector(".fr27-section-icon svg");
    const wordmark = document.querySelector(".candidate-brand-copy strong");
    const canonical = document.querySelector('link[rel="canonical"]')?.href;
    if (!h1 || !logo || !wordmark || !canonical) {
      throw new Error("Analysis cover requires an article and the FR27 masthead");
    }

    const cover = document.createElement("main");
    cover.className = "analysis-cover";
    const brand = document.createElement("div");
    brand.className = "analysis-cover-brand";
    const brandCopy = document.createElement("span");
    brandCopy.className = "candidate-brand-copy";
    brandCopy.append(wordmark.cloneNode(true));
    brand.append(logo.cloneNode(true), brandCopy);

    const article = document.createElement("div");
    article.className = "analysis-cover-article";
    const label = document.createElement("p");
    label.className = "analysis-cover-label";
    label.textContent = document.documentElement.lang === "fr" ? "ANALYSE POLITIQUE" : "POLITICAL ANALYSIS";
    const title = document.createElement("h1");
    title.className = "analysis-cover-title";
    title.textContent = h1.textContent;
    article.append(label, title);

    const domain = document.createElement("p");
    domain.className = "analysis-cover-domain";
    domain.textContent = new URL(canonical).hostname;
    cover.append(brand, article, domain);
    document.body.className = "candidate-page analysis-cover-page";
    document.body.replaceChildren(cover);
  });

  await page.addStyleTag({ path: path.join(__dirname, "analysis-cover.css") });
  await page.evaluate(() => document.fonts.ready);
  const fits = await page.evaluate(() => {
    const title = document.querySelector(".analysis-cover-title");
    const heading = title.getBoundingClientRect();
    const label = document.querySelector(".analysis-cover-label").getBoundingClientRect();
    const domain = document.querySelector(".analysis-cover-domain").getBoundingClientRect();
    return title.scrollWidth <= title.clientWidth && heading.left >= 0 && heading.right <= innerWidth &&
      label.top >= 0 && heading.bottom < domain.top && domain.bottom <= innerHeight &&
      document.documentElement.scrollWidth === innerWidth && document.documentElement.scrollHeight === innerHeight;
  });
  if (!fits) throw new Error("Analysis cover content does not fit the export");
  await page.screenshot({ path: output, type: "png", animations: "disabled" });
  console.log(`Analysis OG cover captured: ${output}`);
}

(async () => {
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.FR27_OG_EXECUTABLE || undefined,
  });

  try {
    if (process.env.FR27_OG_KIND === "analysis") {
      await captureAnalysis(browser);
      return;
    }

    const page = await browser.newPage({
      viewport: {
        width: 1600,
        height: 840,
      },
      deviceScaleFactor: 0.75,
    });

    await page.addInitScript(() => {
      window.__fr27OgDatasets = {};

      document.addEventListener(
        "hybrid:dataset",
        (event) => {
          const name = event?.detail?.name;
          const status = event?.detail?.status;

          if (name && status) {
            window.__fr27OgDatasets[name] = status;
          }
        }
      );
    });

    await page.goto(url, {
      waitUntil: "domcontentloaded",
      timeout: 45_000,
    });

    await page.waitForFunction(
      (required) => {
        const states =
          window.__fr27OgDatasets || {};

        return required.every(
          (name) => states[name] === "loaded"
        );
      },
      requiredDatasets,
      {
        timeout: 45_000,
      }
    );

    await page.waitForFunction(
      () =>
        document.documentElement
          .dataset.ready === "true",
      null,
      {
        timeout: 45_000,
      }
    );

    await page.addStyleTag({
      content: `
        * {
          animation: none !important;
          transition: none !important;
          caret-color: transparent !important;
        }

        html {
          scrollbar-width: none !important;
        }

        ::-webkit-scrollbar {
          display: none !important;
        }
      `,
    });

    await page.evaluate(async () => {
      await document.fonts.ready;

      window.scrollTo({
        top: 20,
        left: 0,
        behavior: "instant",
      });

      await new Promise(
        (resolve) =>
          requestAnimationFrame(
            () => requestAnimationFrame(resolve)
          )
      );

      const visibleImages =
        [...document.images].filter((img) => {
          const rect =
            img.getBoundingClientRect();

          return (
            rect.bottom > 0
            && rect.top < innerHeight
            && rect.right > 0
            && rect.left < innerWidth
          );
        });

      await Promise.all(
        visibleImages.map((img) => {
          if (img.complete) {
            return Promise.resolve();
          }

          return new Promise((resolve) => {
            const finish = () => resolve();

            img.addEventListener(
              "load",
              finish,
              { once: true }
            );

            img.addEventListener(
              "error",
              finish,
              { once: true }
            );

            setTimeout(finish, 2500);
          });
        })
      );
    });

    await page.waitForTimeout(500);

    await page.screenshot({
      path: output,
      type: "png",
      fullPage: false,
      animations: "disabled",
    });

    const dimensions =
      await page.evaluate(() => ({
        width: innerWidth,
        height: innerHeight,
        scrollY,
      }));

    if (
      dimensions.width !== 1600
      || dimensions.height !== 840
      || Math.abs(dimensions.scrollY - 20) > 1
    ) {
      throw new Error(
        `Unexpected capture geometry: ${
          JSON.stringify(dimensions)
        }`
      );
    }

    console.log(
      `OG cover captured: ${output}`
    );
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
