import { expect, test } from "@playwright/test";
import { startStaticServer } from "../src/server.mjs";

const dateCopy = {
  fr: "18 avril 2027 — Date annoncée du premier tour, sous réserve du décret de convocation des électeurs.",
  en: "April 18, 2027 — Announced first-round date, pending the official decree convening voters."
};
const typography = [
  "fontFamily", "fontSize", "fontWeight", "lineHeight", "letterSpacing",
  "fontVariantNumeric", "textTransform"
];
let server;

test.beforeAll(async () => {
  server = await startStaticServer();
});

test.afterAll(async () => {
  await server?.close();
});

for (const [locale, date] of Object.entries(dateCopy)) {
  test(`${locale} footer countdown shares metric type and the tooltip in every layer`, async ({ page }) => {
    test.setTimeout(120_000);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.clock.setFixedTime(new Date("2026-12-14T12:00:00Z"));
    await page.goto(new URL(locale === "fr" ? "/" : "/en/", server.url).href, {
      waitUntil: "domcontentloaded"
    });
    const toggle = page.locator("#fr27-app-hud-toggle");
    if (await toggle.getAttribute("aria-expanded") !== "true") await toggle.click();
    const trigger = page.locator("#fr27-hud-countdown-info");
    const tooltip = page.getByRole("tooltip");

    for (const width of [1440, 1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      if (width < 1024) {
        await expect(page.locator("html")).toHaveClass(/\bfr27-tier3-active\b/);
      }
      await expect(trigger).toBeVisible();
      await expect(trigger).toHaveAttribute("data-fr27-tooltip", date);
      await expect(page.locator(".fr27-zone-countdown .fr27-countdown-date")).toHaveCount(0);

      const comparison = await trigger.evaluate((label, properties) => {
        const styles = (element) => {
          const computed = getComputedStyle(element);
          return properties.map((property) => computed[property]);
        };
        const value = document.getElementById("fr27-hud-countdown-days");
        const domains = document.getElementById("fr27-hud-domains-value");
        const domainsLabel = document.getElementById("fr27-hud-domains-info");
        return {
          label: styles(label),
          domainsLabel: styles(domainsLabel),
          value: styles(value),
          domains: styles(domains),
          valueVisible: value.getClientRects().length > 0
        };
      }, typography);
      expect(comparison.label).toEqual(comparison.domainsLabel);
      expect(comparison.valueVisible).toBe(width >= 1024);
      if (comparison.valueVisible) expect(comparison.value).toEqual(comparison.domains);

      await trigger.hover();
      await expect(tooltip).toHaveText(date);
      await expect(trigger).toHaveAttribute("aria-describedby", "fr27-shared-tooltip");
      const box = await tooltip.boundingBox();
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.y).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(width);
      expect(box.y + box.height).toBeLessThanOrEqual(900);

      await page.mouse.move(1, 1);
      await expect(tooltip).toHaveCount(0);
    }

    await trigger.focus();
    await expect(tooltip).toHaveText(date);
    await page.keyboard.press("Escape");
    await expect(tooltip).toHaveCount(0);
    await expect(trigger).toBeFocused();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
  });
}
