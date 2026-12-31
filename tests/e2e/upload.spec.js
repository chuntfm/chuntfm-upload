import { expect, test } from "@playwright/test";
import {
  checkStatus, chooseFile, expectState, fillDetails, KEY, openPage, openPanel, ORIGIN, OTHER_KEY, pressUpload, publish, SHOW, upload
} from "./helpers.js";

const stored = (page, name) => page.evaluate((n) => JSON.parse(localStorage.getItem(`chunt-upload:${n}`)), name);

// ---------- Robustness ----------

test("a part that fails is repeated until the show is published", async ({ page }) => {
  await openPage(page, "?demo=fail-part,fast");
  await chooseFile(page);
  await fillDetails(page);
  await pressUpload(page);
  await expect(page.locator("#progress-text")).toContainText("The connection is lost. The upload continues by itself when it is back.");
  await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 20_000 });
  await checkStatus(page);
  await expectState(page, "Published");
  await expect(page.locator("#uploads-list .state")).toHaveText("Status: Published");
});

test("an unavailable server is explained and the form stays usable", async ({ page }) => {
  await openPage(page, "?demo=unavailable");
  await expect(page.locator("#unavailable")).toContainText("Uploads are not possible at the moment");
  await chooseFile(page);
  await fillDetails(page);
  await expect(page.locator("#name-preview")).toHaveText(`${SHOW} @ ChuntFM 2026-12-21`);
  await pressUpload(page);
  await expect(page.locator("#error-summary")).toContainText("try again later");
  await page.locator("#go-form").click();
  await expect(page.locator("#show")).toHaveValue(SHOW);
  await expect(page.locator("#show")).toBeEditable();
});

test("an invalid key shows the message with the contact address", async ({ page }) => {
  await openPage(page, "?demo=invalid-key");
  await expect(page.locator("#view-nokey")).toBeVisible();
  await expect(page.locator("#view-nokey")).toContainText("no longer valid");
  await expect(page.locator("#view-nokey")).toContainText("mail@chunt.org");
  await expect(page.locator("#key-link")).toBeVisible();
  await expect(page.locator("#step-file")).toBeHidden();
});

test("a failed show gives the reason", async ({ page }) => {
  await openPage(page, "?demo=failed,fast");
  await upload(page);
  await checkStatus(page);
  await expectState(page, "Not published");
  await expect(page.locator("#uploads-list .state")).toHaveText("Status: Not published");
  await expect(page.locator("#show-view .reason")).toContainText("The audio file could not be read.");
});

test("without jingles both jingle fields are hidden", async ({ page }) => {
  await openPage(page, "?demo=no-jingles");
  await chooseFile(page);
  await openPanel(page, "sound");
  await expect(page.locator("#preview-start")).toBeVisible();
  await expect(page.locator("#jingle-start")).toBeHidden();
  await expect(page.locator("#jingle-end")).toBeHidden();
});

// ---------- Links and storage ----------

test("a new personal link replaces the stored key", async ({ page }) => {
  await openPage(page);
  expect(await stored(page, "key")).toBe(KEY);
  await page.goto(`/?demo=fast#${OTHER_KEY}`);
  // The page reloads itself, so reading may fail once.
  await expect(async () => expect(await stored(page, "key")).toBe(OTHER_KEY)).toPass({ timeout: 5000 });
});

test("an edit link keeps the stored key and opens the correction", async ({ page }) => {
  await openPage(page);
  await publish(page);
  const id = await page.locator("#uploads-list li").getAttribute("data-id");
  await page.goto("about:blank");
  await openPage(page, "?demo=fast", `#${OTHER_KEY}/${id}`);
  await expect(page.locator("#view-correction")).toBeVisible();
  await expect(page.locator("#show")).toHaveValue(SHOW);
  expect(await stored(page, "key")).toBe(KEY);
  expect((await stored(page, "uploads")).find((entry) => entry.id === id).key).toBe(OTHER_KEY);
});

test("an edit link stores its key if there is none", async ({ page }) => {
  await openPage(page, "?demo=fast", `#${OTHER_KEY}/${"0".repeat(32)}`);
  expect(await stored(page, "key")).toBe(OTHER_KEY);
});

test("details survive a reload, and the page asks for the audio file again", async ({ page }) => {
  await openPage(page);
  await chooseFile(page);
  await fillDetails(page);
  await openPanel(page, "sound");
  await page.locator("#start").fill("0:05");
  await page.locator("#jingle-end").selectOption({ index: 1 });
  const jingle = await page.locator("#jingle-end").inputValue();
  await page.locator("#description").fill("Two hours of rain.");
  await page.locator("#tags").fill("ambient, dub");
  await page.locator("#hosts").fill("anna_dub, @Bert");
  await page.locator("#tracklist").fill("0:10 A - One");
  await page.reload();
  await expect(page.locator("#reload-note")).toBeVisible();
  await expect(page.locator("#reload-note")).toContainText(/select the audio file \(60-seconds\.wav\) again/i);
  const values = { show: SHOW, date: "2026-12-21", description: "Two hours of rain.", tags: "ambient, dub", hosts: "anna_dub, @Bert", tracklist: "0:10 A - One" };
  for (const [id, value] of Object.entries(values)) await expect(page.locator(`#${id}`)).toHaveValue(value);
  await chooseFile(page);
  await expect(page.locator("#start")).toHaveValue("0:00:05");
  await expect(page.locator("#jingle-end")).toHaveValue(jingle);
});

// ---------- Safety ----------

test("an upload contacts no other server and breaks no security rule", async ({ page }) => {
  const foreign = [];
  page.on("request", (request) => {
    if (new URL(request.url()).origin !== ORIGIN) foreign.push(request.url());
  });
  await page.addInitScript(() => {
    window.violations = [];
    document.addEventListener("securitypolicyviolation", (event) => window.violations.push(`${event.violatedDirective} ${event.blockedURI}`));
  });
  await openPage(page);
  await chooseFile(page);
  await openPanel(page, "sound");
  await page.locator("#jingle-start").selectOption({ index: 1 });
  await page.locator("#preview-start").click();
  await expect(page.locator("#edit-message")).toContainText("Playing the preview");
  await publish(page);
  expect(foreign).toEqual([]);
  expect(await page.evaluate(() => window.violations)).toEqual([]);
});

test("HTML in a schedule title is shown as text", async ({ page }) => {
  const title = '<img src=x onerror="window.attacked = true">';
  await page.route("**/demo/schedule.json", (route) => route.fulfill({ json: [{ title, dateUK: "2026-12-20" }] }));
  await openPage(page);
  await expect(page.locator("#recent option").nth(1)).toHaveText(`${title}, 2026-12-20`);
  await page.locator("#recent").selectOption({ index: 1 });
  await expect(page.locator("#name-preview")).toHaveText(`${title} @ ChuntFM 2026-12-20`);
  await expect(page.locator("#review")).toContainText(title);
  // Also in the list of uploads.
  await chooseFile(page);
  await pressUpload(page);
  await expect(page.locator("#progress-title")).toHaveText("Upload complete");
  await checkStatus(page);
  await expect(page.locator("#uploads-list .name")).toHaveText(title);
  await expect(page.locator("#show-title")).toHaveText(`${title} @ ChuntFM 2026-12-20`);
  await expect(page.locator("img")).toHaveCount(0);
  expect(await page.evaluate(() => window.attacked)).toBeUndefined();
});

// ---------- Errors ----------

test("an empty show field is explained and nothing is lost", async ({ page }) => {
  await openPage(page);
  await chooseFile(page);
  await openPanel(page, "sound");
  await page.locator("#start").fill("0:05");
  await page.locator("#date").fill("2026-12-21");
  await page.locator("#description").fill("Two hours of rain.");
  await page.locator("#to-review").click();

  await expect(page.locator("#error-summary")).toBeFocused();
  await expect(page.locator("#show")).toHaveAttribute("aria-invalid", "true");
  const messages = await page.locator("#show").evaluate((el) =>
    el.getAttribute("aria-describedby").split(" ").map((id) => document.getElementById(id))
      .filter((box) => box?.checkVisibility()).map((box) => box.textContent));
  expect(messages.join(" ")).toContain("Enter the name of your show");

  await expect(page.locator("#start")).toHaveValue("0:00:05");
  await expect(page.locator("#date")).toHaveValue("2026-12-21");
  await expect(page.locator("#description")).toHaveValue("Two hours of rain.");

  await page.locator('#error-summary a[href="#show"]').click();
  await expect(page.locator("#show")).toBeFocused();
});
