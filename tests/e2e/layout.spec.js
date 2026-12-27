import { expect, test } from "@playwright/test";
import { addTextSpacing, expectNoSidewaysScrolling } from "./checks.js";
import { entry, ORIGIN, openPanel, openWithShows, PUBLISHED, screens, states } from "./helpers.js";

const sizes = {
  "375px": { viewport: { width: 375, height: 800 } },
  "320px": { viewport: { width: 320, height: 640 } },
  "zoom-400": { viewport: { width: 320, height: 256 }, deviceScaleFactor: 4 }
};

for (const [size, options] of Object.entries(sizes)) {
  test.describe(size, () => {
    test.use(options);
    for (const name of ["list with shows", "empty", "editing", "sound panel", "name panel", "errors", "restream only", "no place", "check", "cancel question", "published", "delete errors", "deleted", "withdraw panel", "not on Mixcloud", "published in the restream only", "not in the restream", "waiting for approval", "notes in the list", "correction", "correction, name panel"]) {
      test(`no horizontal scrolling: ${name}`, async ({ page }) => {
        await states[name](page);
        await page.screenshot({ path: `${screens}${size}-${name.replace(/\W+/g, "-")}.png`, fullPage: true, scale: "css" });
        await expectNoSidewaysScrolling(page);
        await addTextSpacing(page);
        expect(await page.locator("#main").evaluate((el) => getComputedStyle(el).letterSpacing)).not.toBe("normal");
        await page.screenshot({ path: `${screens}${size}-${name.replace(/\W+/g, "-")}-spacing.png`, fullPage: true, scale: "css" });
        await expectNoSidewaysScrolling(page);
      });
    }
  });
}

for (const width of [375, 320]) {
  test.describe(`one column at ${width} px`, () => {
    test.use({ viewport: { width, height: 800 } });

    test("the list is the start view and a show opens its own view", async ({ page }) => {
      await openWithShows(page);
      await expect(page.locator("#uploads")).toBeVisible();
      await expect(page.locator("#detail")).toBeHidden();
      await entry(page, PUBLISHED).click();
      await expect(page.locator("#show-title")).toBeFocused();
      await expect(page.locator("#uploads")).toBeHidden();
      await page.locator("#go-back").click();
      await expect(page.locator("#uploads-title")).toBeFocused();
      await expect(page.locator("#detail")).toBeHidden();
    });

    test("a panel takes the place of the show, and Done leads back", async ({ page }) => {
      await states.editing(page);
      for (const [name, panel] of [["sound", "#step-edit"], ["name", "#step-name"]]) {
        await openPanel(page, name);
        await expect(page.locator(`${panel} h2`)).toBeFocused();
        await expect(page.locator("#detail")).toBeHidden();
        await expect(page.locator("#uploads")).toBeHidden();
        await page.locator(`${panel} .panel-done`).click();
        await expect(page.locator(`#open-${name}`)).toBeFocused();
        await expect(page.locator(panel)).toBeHidden();
      }
    });

    test("the main button stays at the bottom and covers no focused field", async ({ page }) => {
      await states.editing(page);
      const covered = (bar) => page.evaluate((selector) => {
        if (document.activeElement.matches('[role="region"]')) return false; // taller than the screen
        const field = document.activeElement.getBoundingClientRect();
        const top = document.querySelector(selector).getBoundingClientRect().top;
        return field.bottom > top + 0.5 || field.top < -0.5;
      }, bar);
      const atBottom = async (bar) => {
        const box = await page.locator(bar).boundingBox();
        expect(Math.abs(box.y + box.height - 800)).toBeLessThan(1);
      };
      await atBottom("#form-actions");
      await page.locator("#go-back").focus();
      for (let i = 0; i < 40; i += 1) {
        await page.keyboard.press("Tab");
        if (await page.evaluate(() => document.activeElement.id === "to-review")) break;
        expect(await covered("#form-actions"), await page.evaluate(() => document.activeElement.id)).toBe(false);
      }
      await expect(page.locator("#to-review")).toBeFocused();
      await openPanel(page, "sound");
      await atBottom("#step-edit .side-foot");
      for (let i = 0; i < 40; i += 1) {
        await page.keyboard.press("Tab");
        if (await page.evaluate(() => document.activeElement.matches(".panel-done"))) break;
        expect(await covered("#step-edit .side-foot"), await page.evaluate(() => document.activeElement.id)).toBe(false);
      }
      await expect(page.locator("#step-edit .panel-done")).toBeFocused();
    });
  });
}

test.describe("three panes", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("list, show and panel are side by side at 1440 px", async ({ page }) => {
    await states["sound panel"](page);
    const [list, middle, panel] = await Promise.all(["#uploads", "#detail", "#step-edit"].map((id) => page.locator(id).boundingBox()));
    expect(middle.x).toBeGreaterThanOrEqual(list.x + list.width);
    expect(panel.x).toBeGreaterThanOrEqual(middle.x + middle.width);
    await expect(page.locator("#go-back")).toBeHidden();
    await page.screenshot({ path: `${screens}1440px-sound-panel.png` });
    await expectNoSidewaysScrolling(page);
    await openPanel(page, "name");
    const name = await page.locator("#step-name").boundingBox();
    expect(name.x).toBe(panel.x);
    await expect(page.locator("#step-edit")).toBeHidden();
    await expect(page.locator("#step-details")).toBeVisible();
  });

  test("the regions scroll by themselves and can be reached with the keyboard", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 560 });
    await states["sound panel"](page);
    for (const selector of [".bar", "#detail", "#step-edit .side-body"]) {
      const region = page.locator(selector);
      await expect(region).toHaveAttribute("role", "region");
      await expect(region).toHaveAttribute("aria-label", /./);
      await region.focus();
      await expect(region).toBeFocused();
    }
    for (const selector of ["#detail", "#step-edit .side-body"]) {
      await page.locator(selector).focus();
      await page.keyboard.press("PageDown");
      await expect.poll(() => page.locator(selector).evaluate((el) => el.scrollTop)).toBeGreaterThan(50);
    }
    expect(await page.evaluate(() => document.documentElement.scrollHeight <= innerHeight)).toBe(true);
    await expect(page.locator("footer")).toBeInViewport();
    await expect(page.locator("#to-review")).toBeInViewport();
  });

  test("labels and fields of the first row stand at the same height", async ({ page }) => {
    await states.editing(page);
    await expect(page.locator("#recent-field")).toBeVisible();
    for (const [a, b] of [['label[for="recent"]', 'label[for="show"]'], ["#recent", "#show"]]) {
      const [first, second] = await Promise.all([a, b].map((selector) => page.locator(selector).boundingBox()));
      expect(first.x).toBeLessThan(second.x);
      expect(Math.abs(first.y - second.y)).toBeLessThan(1);
    }
  });
});

test.describe("1024 px", () => {
  test.use({ viewport: { width: 1024, height: 768 } });
  test("a panel takes the place of the show beside the list", async ({ page }) => {
    await states["name panel"](page);
    await expect(page.locator("#uploads")).toBeVisible();
    await expect(page.locator("#detail")).toBeHidden();
    await page.locator("#step-name .close").click();
    await expect(page.locator("#open-name")).toBeFocused();
  });
  for (const name of ["sound panel", "name panel", "delete errors", "correction, name panel", "check"]) {
    test(`no horizontal scrolling: ${name}`, async ({ page }) => {
      await states[name](page);
      await expect(page.locator("#uploads")).toBeVisible();
      await expectNoSidewaysScrolling(page);
      await addTextSpacing(page);
      await expectNoSidewaysScrolling(page);
    });
  }
});

test("the title bar of a show keeps its order at every width", async ({ page }) => {
  await openWithShows(page);
  await entry(page, PUBLISHED).click();
  for (const long of [false, true]) {
    if (long) {
      await page.evaluate(() => { document.querySelector("#show-title").firstChild.textContent = "Very long name of a show ".repeat(4).trim(); });
    }
    for (const panel of [false, true]) {
      if (panel) await page.locator("#open-delete").click();
      for (const width of [320, 375, 600, 768, 900, 1024, 1279, 1280, 1366, 1440, 1600, 1920]) {
        if (panel && width < 1280) continue; // the panel takes the place of the show
        await page.setViewportSize({ width, height: 800 });
        await expectNoSidewaysScrolling(page);
        const [bar, title, state, buttons] = await Promise.all([".title-bar", "h2", "#show-state", ".buttons"]
          .map((selector) => page.locator(`#show-view ${selector}`).first().boundingBox()));
        const where = `${width} px, panel ${panel}, long ${long}`;
        const middle = (box) => box.y + box.height / 2;
        for (const box of [title, state, buttons]) {
          expect(box.x, where).toBeGreaterThanOrEqual(bar.x);
          expect(box.x + box.width, where).toBeLessThanOrEqual(bar.x + bar.width + 0.5);
        }
        // The actions stand in the row of the name or completely below name and status.
        const below = buttons.y >= Math.max(title.y + title.height, state.y + state.height) - 0.5;
        const sameRow = Math.abs(middle(buttons) - middle(title)) < 1 && buttons.x >= state.x + state.width;
        expect(below || sameRow, where).toBe(true);
        if (width >= 768) expect(Math.abs(middle(state) - middle(title)), where).toBeLessThan(1);
        if (width === 1280 && panel) expect(below).toBe(true);
      }
      if (panel) await page.locator("#step-delete .close").click();
    }
    await page.setViewportSize({ width: 1440, height: 800 });
  }
});

test("the typeface comes from the page itself", async ({ page }) => {
  const fonts = [];
  page.on("request", (request) => { if (request.resourceType() === "font") fonts.push(request.url()); });
  await states.published(page);
  await page.evaluate(() => document.fonts.ready);
  expect(fonts.sort()).toEqual(["Regular", "SemiBold"].map((name) => `${ORIGIN}/fonts/IBMPlexSans-${name}.woff2`));
  expect(await page.evaluate(() => [400, 600].map((weight) => document.fonts.check(`${weight} 14px "IBM Plex Sans"`)))).toEqual([true, true]);
  await expect(page.locator("body")).toHaveCSS("font-family", /^"IBM Plex Sans"/);
});

test("a long status leaves room for the name", async ({ page }) => {
  await states["not in the restream"](page);
  for (const width of [1280, 1366, 1440, 1600, 1920]) {
    await page.setViewportSize({ width, height: 800 });
    await expectNoSidewaysScrolling(page);
    expect((await page.locator("#show-title").boundingBox()).height, `${width} px`).toBeLessThan(80);
  }
});
