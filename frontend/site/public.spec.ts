import { test, expect } from "@playwright/test";
import { settleVisualLayout } from "../tests/visual-layout";

test.beforeEach(async ({ page }) => {
  await page.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1"
    ? route.continue() : route.abort());
});

for (const language of ["en", "zh"] as const) {
  const suffix = language === "zh" ? ".zh.html" : ".html";
  for (const width of [320, 360, 1024, 1440]) {
    test(`${language} public guide and local search at ${width}px`, async ({ page }) => {
      const errors: string[] = [];
      page.on("pageerror", error => errors.push(error.message));
      page.on("response", response => { if (response.status() >= 400) errors.push(response.url()); });
      await page.setViewportSize({ width, height: 940 });
      await page.emulateMedia({ colorScheme: width === 360 ? "dark" : "light" });
      for (const name of ["index", "guide", "quickstart", "webui", "config", "measured", "integrations"]) {
        await page.goto(name + suffix);
        await page.evaluate(async () => { await document.fonts.ready; });
        await expect(page.locator("h1")).toBeVisible();
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
        expect.soft(overflow, name).toBeLessThanOrEqual(1);
        const collisions = await page.locator("header.site a:visible, header.site summary:visible, header.site button:visible").evaluateAll(elements => {
          const boxes = elements.map(element => element.getBoundingClientRect());
          return boxes.some((a, index) => boxes.slice(index + 1).some(b =>
            Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 &&
            Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1));
        });
        expect.soft(collisions, name + " navigation").toBe(false);
        if (name === "index") {
          if (width < 980) {
            const menu = page.locator(".mobile-nav");
            await menu.locator("summary").press("Enter");
            await expect(menu.locator("a:visible")).toHaveCount(8);
            await page.keyboard.press("Escape");
            await expect(menu.locator("summary")).toBeFocused();
          }
          const query = page.locator("#sample-query");
          await expect(query).toBeEnabled();
          await expect(page.locator("#sample-results mark")).toHaveCount(1);
          await page.screenshot({ path: `../artifacts/review/home-${language}-${width}.png` });
          await query.fill("<empty>");
          await expect(page.locator(".sample [role=status]")).toBeVisible();
          await page.locator("[data-clue]").nth(2).press("Enter");
          await expect(page.locator("#sample-results mark")).toHaveCount(2);
          await page.locator("[data-clue]").last().click();
          await expect(page.locator("#sample-results li:visible")).toHaveCount(3);
          await expect(page.locator(".hero .primary")).toHaveAttribute("href", /88lin\/facetmark\/releases/);
          await page.locator(".hero .secondary").click();
          await expect(page).toHaveURL(new RegExp("quickstart" + suffix + "$"));
        } else {
          const toc = page.locator(".toc details");
          if (!await toc.evaluate((node: HTMLDetailsElement) => node.open)) await toc.locator("summary").click();
          const filter = toc.getByRole("searchbox");
          await filter.fill("zz-no-heading");
          await expect(toc.locator(".toc-empty")).toBeVisible();
          await filter.press("Escape");
          const link = toc.locator("li a").first();
          await expect(link).toBeVisible();
          if (name === "guide") {
            await page.screenshot({ path: `../artifacts/review/guide-${language}-${width}.png` });
            const hash = await link.getAttribute("href");
            await filter.press("Enter");
            await expect.poll(() => new URL(page.url()).hash).toBe(hash);
            await page.locator("[data-lang-switch]:visible").first().click();
            await expect.poll(() => new URL(page.url()).hash).toBe(hash);
          }
        }
      }
      expect(errors).toEqual([]);
    });
  }

  for (const theme of ["light", "dark"] as const) {
    test(`workbench illustration from the synthetic app in ${language} ${theme}`, async ({ page }) => {
      await page.setViewportSize({ width: 1440, height: 960 });
      await page.addInitScript(({ language, theme }) => {
        localStorage.setItem("fm-language", language);
        localStorage.setItem("fm-theme", theme);
      }, { language, theme });
      await page.goto("http://127.0.0.1:8791/app");
      await expect(page.locator(".result-row")).toHaveCount(30);
      await settleVisualLayout(page);
      await page.screenshot({ path: `../artifacts/review/library-${language}-${theme}.png` });
      const title = language === "zh" ? "通往北方的慢旅行" : "The slow route north";
      await page.locator(".result-row").filter({ hasText: title }).locator(".bookmark-preview").click();
      await page.mouse.move(0, 0);
      await expect(page.locator(".reader-note-peek")).toContainText(language === "zh" ? "夜车" : "night train");
      await expect(page.locator(".body-text")).toBeVisible();
      await settleVisualLayout(page);
      await page.screenshot({ path: `../artifacts/review/workbench-${language}-${theme}.png` });
    });
  }
}
