import { expect, test } from "@playwright/test";
import { openPage } from "./helpers.js";

const scenes = [
  "ChuntFM and Mixcloud giving a high five",
  "ChuntFM and Mixcloud hugging",
  "Mixcloud giving ChuntFM a peck on the cheek",
  "ChuntFM and Mixcloud shaking hands",
];

test("the logo shows the next scene on every click and returns to the handshake", async ({ page }) => {
  await openPage(page);
  const logo = page.locator("#logo-egg");
  await expect(logo).toHaveAccessibleName("ChuntFM and Mixcloud shaking hands");
  for (const scene of scenes) {
    await logo.click();
    await expect(logo).toHaveAccessibleName(scene);
    await expect(page.locator("#logo-egg-status")).toHaveText(scene);
    await expect(logo.locator("svg")).toHaveCount(1);
  }
});

test("the logo works with Enter and Space and keeps the focus", async ({ page }) => {
  await openPage(page);
  const logo = page.locator("#logo-egg");
  await logo.focus();
  await page.keyboard.press("Enter");
  await expect(logo).toHaveAccessibleName(scenes[0]);
  await page.keyboard.press("Space");
  await expect(logo).toHaveAccessibleName(scenes[1]);
  await expect(logo).toBeFocused();
});

test("a missing scene leaves the logo as it is", async ({ page }) => {
  await page.route("**/img/logo/stage-1.svg", (route) => route.fulfill({ status: 404, body: "" }));
  await openPage(page);
  const logo = page.locator("#logo-egg");
  await logo.click();
  await expect(logo).toHaveAccessibleName("ChuntFM and Mixcloud shaking hands");
  await expect(logo.locator("svg")).toHaveCount(1);
});
