import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { smallTargets, TAGS } from "./checks.js";
import { chooseFile, openPage, openPanel, screens, states } from "./helpers.js";

const sizes = { "1440 px": { width: 1440, height: 900 }, "768 px": { width: 768, height: 1024 }, "375 px": { width: 375, height: 800 } };

for (const colorScheme of ["light", "dark"]) for (const [size, viewport] of Object.entries(sizes)) {
  test.describe(`axe, ${colorScheme}, ${size}`, () => {
    test.use({ colorScheme, viewport });
    for (const [name, enter] of Object.entries(states)) {
      test(`state: ${name}`, async ({ page }) => {
        await enter(page);
        // At the end of the page the fixed bar with the buttons covers no other control.
        await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
        const result = await new AxeBuilder({ page }).withTags(TAGS).analyze();
        if (["uploading", "cancel question"].includes(name)) await expect(page.locator("#progress-running")).toBeVisible(); // still uploading
        const where = `${colorScheme}, ${size}, ${name}`;
        const found = result.violations.flatMap((rule) =>
          rule.nodes.map((node) => `${rule.id} | ${node.target.join(" ")} | ${rule.help} | ${node.failureSummary}`));
        for (const line of found) console.log(`AXE ${where}: ${line}`);
        for (const rule of result.incomplete) {
          for (const node of rule.nodes) console.log(`AXE UNDECIDED ${where}: ${rule.id} | ${node.target.join(" ")} | ${node.any[0]?.message ?? rule.help}`);
        }
        // The strict contrast rule and the target size rule are off by default in axe. Make sure that they ran.
        const ran = [...result.passes, ...result.violations, ...result.incomplete].map((rule) => rule.id);
        expect(ran).toEqual(expect.arrayContaining(["color-contrast-enhanced", "target-size"]));
        expect(found).toEqual([]);
      });
    }
  });
}

for (const [size, viewport] of Object.entries(sizes)) {
  test.describe(`target size, ${size}`, () => {
    test.use({ viewport });
    for (const [name, enter] of Object.entries(states)) {
      test(`state: ${name}`, async ({ page }) => {
        await enter(page);
        expect(await smallTargets(page)).toEqual([]);
      });
    }
  });
}

test("target size of the skip link when it is focused", async ({ page }) => {
  await openPage(page);
  await page.keyboard.press("Tab");
  await expect(page.locator(".skip-link")).toBeFocused();
  const { width, height } = await page.locator(".skip-link").boundingBox();
  expect(Math.min(width, height)).toBeGreaterThanOrEqual(43.99);
});

test("high-contrast mode keeps a visible focus outline", async ({ page }) => {
  await page.emulateMedia({ forcedColors: "active" });
  await openPage(page);
  await chooseFile(page);
  await openPanel(page, "sound");
  await page.locator("#step-edit .close").focus();
  await page.keyboard.press("Tab");
  await expect(page.locator("#step-edit .side-body")).toBeFocused();
  for (const id of ["stop-all", "back-60", "back-10", "back-1", "play"]) {
    await page.keyboard.press("Tab");
    await expect(page.locator(`#${id}`)).toBeFocused();
  }
  const outline = await page.locator("#play").evaluate((el) => {
    const { outlineStyle, outlineWidth, outlineColor } = getComputedStyle(el, "::before");
    return { outlineStyle, width: parseFloat(outlineWidth), differs: outlineColor !== getComputedStyle(document.body).backgroundColor };
  });
  expect(outline.outlineStyle).not.toBe("none");
  expect(outline.width).toBeGreaterThanOrEqual(2);
  expect(outline.differs).toBe(true);
  await page.screenshot({ path: `${screens}forced-colors-editing.png`, fullPage: true });
});

test("reduced motion: no animations and no transitions", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await states["sound panel"](page);
  const moving = await page.evaluate(() => [
    ...document.getAnimations().map(() => "running animation"),
    ...[...document.querySelectorAll("*")].filter((el) => {
      const { animationName, transitionDuration } = getComputedStyle(el);
      return animationName !== "none" || transitionDuration.split(",").some((time) => parseFloat(time) > 0);
    }).map((el) => el.id || el.tagName)
  ]);
  expect(moving).toEqual([]);
});
