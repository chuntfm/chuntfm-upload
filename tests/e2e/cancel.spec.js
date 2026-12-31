import { expect, test } from "@playwright/test";
import {
  chooseFile, closePanel, entry, fillDetails, longWav, openPage, openPanel, openWithServer, pressUpload, SHOW, shortWav, states
} from "./helpers.js";

const live = (page) => page.locator("#live");
const ID = "c".repeat(32);
const NOT_TOLD = "The station could not be told. The unfinished upload will expire by itself.";
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");

async function cancel(page) {
  await page.locator("#cancel-upload").click();
  await page.locator("#cancel-upload-yes").click();
}

async function expectDraft(page) {
  await expect(page.locator("#form-title")).toBeFocused();
  await expect(page.locator("#form-title")).toHaveText(SHOW);
  await expect(live(page)).toContainText("Upload cancelled.");
  await expect(entry(page, "draft")).toContainText("Draft");
  await expect(page.locator("#uploads-list li")).toHaveCount(1);
  await expect(page.locator("#pending-note")).toBeHidden();
  expect(await page.evaluate(() => localStorage.getItem("chunt-upload:pending"))).toBeNull();
  await expect(page.locator("#show")).toBeEditable();
}

const demoUploads = (page) => page.evaluate(() => Object.keys(localStorage).filter((name) => name.startsWith("chunt-upload-demo:")).length);

test("a cancelled upload becomes a draft again with all details", async ({ page }) => {
  await openPage(page, "?demo=");
  await chooseFile(page, longWav());
  await fillDetails(page);
  const values = { description: "Two hours of rain.", tags: "ambient, dub", hosts: "anna_dub, @Bert", tracklist: "0:10 A - One" };
  for (const [id, value] of Object.entries(values)) await page.locator(`#${id}`).fill(value);
  await page.locator("#cover").setInputFiles({ name: "cover.png", mimeType: "image/png", buffer: PNG });
  await openPanel(page, "sound");
  await page.locator("#start").fill("0:12");
  await page.locator("#jingle-end").selectOption({ index: 1 });
  await closePanel(page);
  await pressUpload(page);
  await expect(page.locator("#progress-text")).toContainText(/[1-9]\d* percent/);
  expect(await demoUploads(page)).toBe(1);
  await cancel(page);

  await expectDraft(page);
  await expect(live(page)).toHaveText("Upload cancelled.");
  for (const [id, value] of Object.entries({ show: SHOW, date: "2026-12-21", start: "0:00:12", ...values })) {
    await expect(page.locator(`#${id}`)).toHaveValue(value);
  }
  await expect(page.locator("#edit-summary")).toContainText("jingle after the show");
  expect(await page.evaluate(() => ["file", "cover"].map((id) => document.getElementById(id).files[0]?.name))).toEqual(["3-hours.wav", "cover.png"]);
  await expect.poll(() => demoUploads(page)).toBe(0);
  await expect(page.locator("#cancel-note")).toBeHidden();

  // The same draft can be uploaded again.
  await chooseFile(page, shortWav());
  await pressUpload(page);
  await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 20_000 });
});

test("cancelling stops the running part and sends one request", async ({ page }) => {
  const requests = [];
  const failed = [];
  page.on("requestfailed", (request) => { if (request.url().includes("/api/")) failed.push(new URL(request.url()).pathname); });
  await openWithServer(page, (request, path) => {
    if (request.method() !== "GET") requests.push({ path, body: path.endsWith("/audio") ? null : request.postDataJSON() });
    return path === "/api/uploads" ? { id: ID } : { id: ID, state: "uploading", size: 0 };
  });
  // The first part never gets an answer.
  let parts = 0;
  await page.route("**/audio?**", () => { parts += 1; });
  await chooseFile(page);
  await fillDetails(page);
  await pressUpload(page);
  await expect.poll(() => parts).toBe(1);
  await cancel(page);
  await expectDraft(page);
  await expect.poll(() => failed).toEqual([`/api/uploads/${ID}/audio`]);
  await page.waitForTimeout(2500);
  expect(parts).toBe(1);
  expect(requests.slice(1)).toEqual([{ path: `/api/uploads/${ID}/delete`, body: {} }]);
});

test("an upload that is cancelled before it has an id is discarded afterwards", async ({ page }) => {
  const requests = [];
  let answerCreate;
  await openWithServer(page, (request, path) => {
    requests.push(path);
    return {};
  });
  await page.route("**/api/uploads", (route) => { answerCreate = () => route.fulfill({ json: { id: ID } }); });
  await chooseFile(page);
  await fillDetails(page);
  await pressUpload(page);
  await expect.poll(() => Boolean(answerCreate)).toBe(true);
  await cancel(page);
  await expectDraft(page);
  expect(requests).toEqual([]);
  await answerCreate();
  await expect.poll(() => requests).toEqual([`/api/uploads/${ID}/delete`]);
  await page.waitForTimeout(500);
  expect(requests.length).toBe(1);
  await expect(page.locator("#form-title")).toBeVisible();
  expect(await page.evaluate(() => localStorage.getItem("chunt-upload:pending"))).toBeNull();
});

test("Keep uploading continues to the end, and the button is gone then", async ({ page }) => {
  await openPage(page, "?demo=");
  await chooseFile(page);
  await fillDetails(page);
  await pressUpload(page);
  await page.locator("#cancel-upload").focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#cancel-upload-no")).toBeFocused();
  await expect(page.locator("#cancel-upload")).toBeHidden();
  await expect(page.locator("#cancel-upload-confirm")).toContainText("Cancel this upload? The part already sent is discarded. Your details are kept.");
  // The upload goes on while the question is open.
  const before = await page.locator("#progress").evaluate((el) => el.value);
  await expect.poll(() => page.locator("#progress").evaluate((el) => el.value)).toBeGreaterThan(before);
  await page.keyboard.press("Escape");
  await expect(page.locator("#cancel-upload-confirm")).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page.locator("#cancel-upload")).toBeFocused();
  await expect(page.locator("#cancel-upload-confirm")).toBeHidden();
  await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 20_000 });
  await expect(page.locator("#cancel-upload")).toBeHidden();
  await expect(page.locator("#progress-title")).toBeFocused();
});

test("the question closes when the upload is complete", async ({ page }) => {
  await openPage(page, "?demo=");
  await chooseFile(page);
  await fillDetails(page);
  await pressUpload(page);
  await page.locator("#cancel-upload").click();
  await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 20_000 });
  await expect(page.locator("#cancel-upload-confirm")).toBeHidden();
  await expect(page.locator("#progress-title")).toBeFocused();
});

test("an upload can be cancelled while the connection is lost", async ({ page }) => {
  await states.uploading(page);
  await cancel(page);
  await expectDraft(page);
  await expect.poll(() => demoUploads(page)).toBe(0);
  // No message of the stopped upload follows.
  await page.waitForTimeout(3000);
  await expect(live(page)).toHaveText("Upload cancelled.");
  await expect(page.locator("#form-title")).toBeVisible();
});

test("the page says if the station could not be told", async ({ page }) => {
  let calls = 0;
  await openWithServer(page, (request, path) => (path === "/api/uploads" ? { id: ID } : { id: ID, state: "uploading", size: 0 }));
  await page.route("**/audio?**", (route) => route.abort());
  await page.route("**/delete", (route) => { calls += 1; return route.abort(); });
  await chooseFile(page);
  await fillDetails(page);
  await pressUpload(page);
  await expect(page.locator("#progress-text")).toContainText("The connection is lost.");
  await cancel(page);
  await expectDraft(page);
  await expect(page.locator("#cancel-note")).toHaveText(NOT_TOLD);
  await expect(live(page)).toHaveText(`Upload cancelled. ${NOT_TOLD}`);
  await page.waitForTimeout(2500);
  expect(calls).toBe(1);
});

test("the demo shows the failing request as well", async ({ page }) => {
  await openPage(page, "?demo=no-cancel,fail-part");
  await chooseFile(page, longWav());
  await fillDetails(page);
  await pressUpload(page);
  await cancel(page);
  await expect(page.locator("#cancel-note")).toHaveText(NOT_TOLD);
  // The note goes away with the next step.
  await page.locator("#to-review").click();
  await page.locator("#go-form").click();
  await expect(page.locator("#cancel-note")).toBeHidden();
});
