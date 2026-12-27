// Accessibility and layout of the admin page.
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { ADMIN_KEY, live, openLoggedIn, openSection, PASSWORD, states } from "./admin-helpers.js";
import { screens } from "./helpers.js";
import { addTextSpacing, expectNoSidewaysScrolling, inspectFocus, smallTargets, tabTo, TAGS } from "./checks.js";

const sizes = { "1440 px": { width: 1440, height: 900 }, "768 px": { width: 768, height: 1024 }, "375 px": { width: 375, height: 800 } };

for (const colorScheme of ["light", "dark"]) for (const [size, viewport] of Object.entries(sizes)) {
  test.describe(`admin, axe, ${colorScheme}, ${size}`, () => {
    test.use({ colorScheme, viewport });
    for (const [name, enter] of Object.entries(states)) {
      test(`state: ${name}`, async ({ page }) => {
        const messages = [];
        page.on("console", (message) => messages.push(message.text()));
        page.on("pageerror", (error) => messages.push(error.message));
        await enter(page);
        const result = await new AxeBuilder({ page }).withTags(TAGS).analyze();
        const lines = (rules) => rules.flatMap((rule) => rule.nodes.map((node) => `${rule.id} | ${node.target.join(" ")} | ${node.failureSummary ?? rule.help}`));
        for (const line of lines(result.incomplete)) console.log(`AXE UNDECIDED admin, ${colorScheme}, ${size}, ${name}: ${line.split("\n")[0]}`);
        const ran = [...result.passes, ...result.violations, ...result.incomplete].map((rule) => rule.id);
        expect(ran).toEqual(expect.arrayContaining(["color-contrast-enhanced", "target-size"]));
        expect(lines(result.violations)).toEqual([]);
        expect(await smallTargets(page)).toEqual([]);
        expect(messages).toEqual([]);
      });
    }
  });
}

for (const [size, options] of Object.entries({
  "320px": { viewport: { width: 320, height: 640 } },
  "zoom-400": { viewport: { width: 320, height: 256 }, deviceScaleFactor: 4 },
  "1024px": { viewport: { width: 1024, height: 768 } }
})) {
  test.describe(`admin, ${size}`, () => {
    test.use(options);
    for (const [name, enter] of Object.entries(states)) {
      test(`no horizontal scrolling: ${name}`, async ({ page }) => {
        await enter(page);
        await page.screenshot({ path: `${screens}admin-${size}-${name.replace(/\W+/g, "-")}.png`, fullPage: true, scale: "css" });
        await expectNoSidewaysScrolling(page);
        await addTextSpacing(page);
        await expectNoSidewaysScrolling(page);
      });
    }
  });
}

test("the panel stands beside the content from 1280 px and replaces it below", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await states.host(page);
  const [sections, content, panel] = await Promise.all(["#sections", "#detail", "#panel-host"].map((id) => page.locator(id).boundingBox()));
  expect(content.x).toBeGreaterThanOrEqual(sections.x + sections.width);
  expect(panel.x).toBeGreaterThanOrEqual(content.x + content.width);
  await page.setViewportSize({ width: 1279, height: 800 });
  await expect(page.locator("#detail")).toBeHidden();
  await expect(page.locator("#sections")).toBeVisible();
  await page.setViewportSize({ width: 375, height: 800 });
  await expect(page.locator("#sections")).toBeHidden();
  await expect(page.locator("#panel-host")).toBeVisible();
});

test("the skip link leads to what is shown", async ({ page }) => {
  await states.requests(page);
  await page.evaluate(() => { document.activeElement.blur(); });
  await page.locator(".skip-link").focus();
  const { width, height } = await page.locator(".skip-link").boundingBox();
  expect(Math.min(width, height)).toBeGreaterThanOrEqual(43.99);
  await page.keyboard.press("Enter");
  await expect(page.locator("#detail")).toBeFocused();
});

test("high-contrast mode keeps borders, selection and focus visible", async ({ page }) => {
  await page.emulateMedia({ forcedColors: "active" });
  await states.host(page);
  await page.locator("#host-approval").focus();
  await page.keyboard.press("Tab"); // the ring belongs to the keyboard
  await expect(page.locator("#save-host")).toBeFocused();
  const outline = await page.locator("#save-host").evaluate((el) => {
    const { outlineStyle, outlineWidth } = getComputedStyle(el, "::before");
    return { outlineStyle, width: parseFloat(outlineWidth), border: parseFloat(getComputedStyle(el).borderTopWidth) };
  });
  expect(outline.outlineStyle).not.toBe("none");
  expect(outline.width).toBeGreaterThanOrEqual(2);
  expect(outline.border).toBeGreaterThan(0);
  expect(await page.locator("#hosts-rows .selected").evaluate((el) => getComputedStyle(el).outlineStyle)).toBe("solid");
  await page.screenshot({ path: `${screens}admin-forced-colors.png` });
});

test("nothing moves", async ({ page }) => {
  await states["link question"](page);
  expect(await page.evaluate(() => [...document.querySelectorAll("*")].filter((el) => {
    const { animationName, transitionDuration } = getComputedStyle(el);
    return animationName !== "none" || transitionDuration.split(",").some((time) => parseFloat(time) > 0);
  }).length)).toBe(0);
});

const press = (page) => page.keyboard.press("Enter");
const restart = (page) => page.evaluate(() => { window.lastFocus = null; });

for (const width of [1440, 375]) {
  test(`everything with the keyboard only, ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const back = async (name) => {
      await restart(page);
      if (width === 375) {
        await tabTo(page, "#go-back", "Shift+Tab");
        await press(page);
        await expect(page.locator("#sections-title")).toBeFocused();
        await restart(page);
        await tabTo(page, `#go-${name}`);
      } else await tabTo(page, `#go-${name}`, "Shift+Tab");
      await press(page);
      await expect(page.locator(`#${name}-title`)).toBeFocused();
      await restart(page);
    };
    // Login
    await page.goto("/admin/?demo=fast");
    await expect(page.locator("#loading")).toBeHidden();
    await tabTo(page, "#admin-link");
    await page.keyboard.type(ADMIN_KEY);
    await press(page);
    await expect(page.locator("#password")).toBeFocused();
    await page.keyboard.type(PASSWORD);
    await tabTo(page, "#show-password");
    await page.keyboard.press("Space");
    await tabTo(page, "#login");
    await press(page);
    await expect(page.locator("#sections-title")).toBeFocused();
    await restart(page);

    // One refusal with a reason, one approval
    await tabTo(page, "#go-requests");
    await press(page);
    await expect(page.locator("#requests-title")).toBeFocused();
    await restart(page);
    await tabTo(page, "#deletion-list .entry");
    await press(page);
    await expect(page.locator("#request-title")).toBeFocused();
    await restart(page);
    await tabTo(page, "#reason");
    await page.keyboard.type("Please keep it.");
    await tabTo(page, "#refuse");
    await press(page);
    await expect(live(page)).toContainText("was refused");
    await expect(page.locator("#requests-title")).toBeFocused();
    await restart(page);
    await tabTo(page, "#deletion-list .entry");
    await press(page);
    await restart(page);
    await tabTo(page, "#approve");
    await press(page);
    await expect(page.locator("#request-question-no")).toBeFocused();
    await tabTo(page, "#request-question-yes");
    await press(page);
    await expect(live(page)).toContainText("was approved");
    await expect(page.locator("#requests-title")).toBeFocused();

    // Shows
    await back("shows");
    await tabTo(page, "#section-shows .refresh");
    await press(page);
    await expect(live(page)).toHaveText("The lists are up to date.");
    await restart(page);
    await tabTo(page, "#messages-list button");
    await press(page);
    await expect(live(page)).toHaveText("The message was dismissed.");
    await expect(page.locator("#shows-title")).toBeFocused();

    // A new host, its link, a mail, a new link and the end of the link
    await back("hosts");
    await tabTo(page, "#open-add");
    await press(page);
    await expect(page.locator("#add-title")).toBeFocused();
    await restart(page);
    await tabTo(page, "#add-name");
    await page.keyboard.type("New host");
    await tabTo(page, "#add-mail");
    await page.keyboard.type("new@example.org");
    await tabTo(page, "#add-approval");
    await page.keyboard.press("Space");
    await tabTo(page, "#add-host");
    await press(page);
    await expect(page.locator("#host-title")).toHaveText("New host");
    await expect(page.locator("#host-title")).toBeFocused();
    await restart(page);
    await tabTo(page, "#show-link");
    await press(page);
    await expect(page.locator("#link-text")).toBeVisible();
    for (const [button, said] of [["#send-link", "was sent to new@example.org"], ["#renew-link", "The link was renewed."], ["#revoke-link", "was revoked"]]) {
      await restart(page);
      await tabTo(page, button);
      await press(page);
      await expect(page.locator("#host-question-no")).toBeFocused();
      await press(page);
      await expect(page.locator(button)).toBeFocused();
      await press(page);
      await restart(page);
      await tabTo(page, "#host-question-yes");
      await press(page);
      await expect(live(page)).toContainText(said);
      expect(await inspectFocus(page)).toMatchObject({ isBody: false, visible: true });
    }
    await expect(page.locator("#hosts-title")).toBeFocused();
    await restart(page);
    await tabTo(page, "#lock", "Shift+Tab");
    await press(page);
    await expect(page.locator("#password")).toBeFocused();
  });
}

test("focus is never lost while the lists are loaded again", async ({ page }) => {
  await page.clock.install();
  await openLoggedIn(page);
  await openSection(page, "requests");
  await page.locator("#deletion-list .entry").nth(1).focus();
  await page.clock.runFor(61000);
  await expect(page.locator("#deletion-list .entry").nth(1)).toBeFocused();
  await openSection(page, "hosts");
  await page.locator("#hosts-rows button").nth(2).focus();
  await page.clock.runFor(61000);
  await expect(page.locator("#hosts-rows button").nth(2)).toBeFocused();
});
