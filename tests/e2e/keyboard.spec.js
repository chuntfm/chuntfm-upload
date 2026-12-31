import { expect, test } from "@playwright/test";
import { inspectFocus, tabTo } from "./checks.js";
import { check, chooseFile, expectState, fillDetails, openPage, SHOW } from "./helpers.js";

async function retype(page, text) {
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.type(text);
}

test("complete upload with the keyboard only", async ({ page }) => {
  await openPage(page, "");
  await tabTo(page, ".skip-link");
  await tabTo(page, "#uploads-list .entry");
  await page.keyboard.press("Enter");
  await expect(page.locator("#form-title")).toBeFocused();
  await tabTo(page, "#file");
  await chooseFile(page);

  await tabTo(page, "#open-sound");
  await tabTo(page, "#show");
  await page.keyboard.type(SHOW);
  await tabTo(page, "#date");
  await page.keyboard.type("12122026"); // reads the same with the day or the month first
  await expect(page.locator("#date")).toHaveValue("2026-12-12");

  await tabTo(page, "#open-name");
  await tabTo(page, "#tracklist");
  await tabTo(page, "#open-sound", "Shift+Tab");
  await page.evaluate(() => { window.lastFocus = null; });
  await page.keyboard.press("Enter");
  await expect(page.locator("#edit-title")).toBeFocused();
  await tabTo(page, "#play");
  await page.keyboard.press("Space");
  await expect(page.locator("#play")).toHaveAccessibleName("Pause");
  await tabTo(page, "#stop-all", "Shift+Tab");
  await page.keyboard.press("Enter");
  await expect(page.locator("#play")).toHaveAccessibleName("Play");
  await page.evaluate(() => { window.lastFocus = null; });

  await tabTo(page, "#start");
  await retype(page, "0:05");
  await tabTo(page, "#end");
  await retype(page, "0:50");
  await tabTo(page, "#jingle-start");
  // Going back works as well.
  await tabTo(page, "#end", "Shift+Tab");
  await expect(page.locator("#end")).toHaveValue("0:00:50");
  await page.evaluate(() => { window.lastFocus = null; });

  await tabTo(page, "#step-edit .close", "Shift+Tab");
  await page.keyboard.press("Enter");
  await expect(page.locator("#open-sound")).toBeFocused();
  await page.evaluate(() => { window.lastFocus = null; });
  await tabTo(page, "#to-review");
  await page.keyboard.press("Enter");
  await expect(page.locator("#review-title")).toBeFocused();
  await inspectFocus(page); // the way through the new view starts here
  await expect(page.locator("#review")).toContainText("0:45");
  await tabTo(page, "#upload");
  await page.keyboard.press("Enter");
  await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 20_000 });
  expect(await inspectFocus(page)).toMatchObject({ isBody: false, visible: true });

  await page.waitForTimeout(8500); // the demo publishes after 8 seconds
  await tabTo(page, "#uploads-list .entry", "Shift+Tab");
  await page.keyboard.press("Enter");
  await expect(page.locator("#show-title")).toBeFocused();
  await tabTo(page, "#show-view .refresh");
  await page.keyboard.press("Enter");
  await expectState(page, "Published");
  expect(await inspectFocus(page)).toMatchObject({ isBody: false, visible: true });
});

test("focus is never lost between pressing Upload and the end of the upload", async ({ page }) => {
  await openPage(page, "");
  await chooseFile(page);
  await fillDetails(page);
  await check(page);
  await page.locator("#upload").focus();
  // Notes in every frame which element has the focus.
  await page.evaluate(() => {
    window.focusLog = [];
    const look = () => {
      const el = document.activeElement;
      const name = el.id || el.tagName;
      if (window.focusLog.at(-1) !== name) window.focusLog.push(name);
      requestAnimationFrame(look);
    };
    look();
  });
  await page.keyboard.press("Enter");
  await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 20_000 });
  expect(await page.evaluate(() => window.focusLog)).not.toContain("BODY");
});
