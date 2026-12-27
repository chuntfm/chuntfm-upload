// Refused files, refused requests, lost answers and a server that cannot be reached.
import { readFileSync, utimesSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import {
  blockStorage, chooseFile, entry, expectState, fillDetails, openDraft, openPage, openPanel, openWithServer, openWithShows, pressUpload, PUBLISHED,
  refuse, SHOW, shortWav, upload
} from "./helpers.js";

const ID = "d".repeat(32);
const NAME = `${SHOW} @ ChuntFM 2026-12-21`;
const live = (page) => page.locator("#live");
const pending = (page) => page.evaluate(() => JSON.parse(localStorage.getItem("chunt-upload:pending")));
const cancel = async (page) => {
  await page.locator("#cancel-upload").click();
  await page.locator("#cancel-upload-yes").click();
};

// A WAV file with silence
function wav(seconds, rate = 8000) {
  const data = Buffer.alloc(44 + seconds * rate);
  data.write("RIFF", 0); data.writeUInt32LE(36 + seconds * rate, 4); data.write("WAVEfmt ", 8);
  data.writeUInt32LE(16, 16); data.writeUInt16LE(1, 20); data.writeUInt16LE(1, 22);
  data.writeUInt32LE(rate, 24); data.writeUInt32LE(rate, 28); data.writeUInt16LE(1, 32); data.writeUInt16LE(8, 34);
  data.write("data", 36); data.writeUInt32LE(seconds * rate, 40); data.fill(128, 44);
  return data;
}

// A server that takes the parts and counts what it was asked
function station({ onStart, onPart, onFinish, onDelete, onStatus } = {}) {
  const calls = [];
  let size = 0;
  const answer = (request, path) => {
    const step = path === "/api/uploads" ? "start" : request.method() === "GET" ? "status" : path.split("/").at(-1);
    calls.push({ step, body: ["start", "delete"].includes(step) ? request.postDataJSON() : null });
    const count = calls.filter((call) => call.step === step).length;
    if (step === "start") return onStart ? onStart(count) : { id: ID };
    if (step === "audio") {
      const refusal = onPart?.(count);
      if (refusal !== undefined) return refusal;
      size = 1e9;
      return { size };
    }
    if (step === "finish") return onFinish ? onFinish(count) : { state: "waiting" };
    if (step === "delete") return onDelete ? onDelete(count) : { state: "withdrawn" };
    return onStatus?.(count) ?? { id: ID, state: "uploading", size: 0, name: NAME };
  };
  return { calls, answer, steps: (step) => calls.filter((call) => call.step === step) };
}

async function startUpload(page, server, options) {
  await openWithServer(page, server.answer, options);
  await chooseFile(page);
  await fillDetails(page);
  await pressUpload(page);
}

// ---------- Files ----------

for (const [name, config, file, text] of [
  ["a refused format", {}, { name: "show.pdf", mimeType: "application/pdf", buffer: Buffer.from("no sound") },
    "This kind of file is not accepted. Select an MP3, WAV, AIFF, FLAC, M4A or Ogg file."],
  ["a file that is too large", { max_file_bytes: 100_000 }, { name: "show.wav", mimeType: "audio/wav", buffer: wav(40) }, "This file is too large (321 KB). At most 100 KB are possible."],
  ["a show that is too long", { max_hours: 0.01 }, { name: "show.wav", mimeType: "audio/wav", buffer: wav(40) }, "This show is too long (0:40)."],
  ["a show that is too short", {}, { name: "show.wav", mimeType: "audio/wav", buffer: wav(20) }, "This show is too short (0:20). At least 30 seconds are needed."]
]) {
  test(`${name} is refused with a reason`, async ({ page }) => {
    const server = station();
    await openWithServer(page, server.answer, { config });
    await openDraft(page);
    await page.locator("#file").setInputFiles(file);
    await expect(page.locator("#file-error")).toContainText(text);
    await expect(live(page)).toContainText(text);
    await fillDetails(page);
    await page.locator("#to-review").click();
    await expect(page.locator("#error-summary li")).toHaveCount(1);
    await expect(page.locator("#error-summary")).toContainText(text);
    expect(server.steps("start")).toEqual([]);
  });
}

test("a cut that leaves too little is refused", async ({ page }) => {
  await openPage(page);
  await chooseFile(page); // 60 seconds
  await fillDetails(page);
  await openPanel(page, "sound");
  await page.locator("#start").fill("0:10");
  await page.locator("#end").fill("0:39");
  await page.locator("#end").blur();
  await expect(page.locator("#end-error")).toHaveText("Error: Only 0:29 would be left. Keep at least 30 seconds.");
  await expect(page.locator("#edit-summary")).toHaveText("Error: check end");
  await page.locator("#to-review").click();
  await expect(page.locator("#error-summary")).toContainText("Keep at least 30 seconds.");
  await page.locator("#end").fill("0:40");
  await page.locator("#to-review").click();
  await expect(page.locator("#review-title")).toBeFocused();
});

test("a file that was changed after it was selected is asked for again", async ({ page }) => {
  const path = join(tmpdir(), `chunt-changed-${process.pid}.wav`);
  writeFileSync(path, readFileSync(shortWav()));
  const server = station();
  await openWithServer(page, server.answer);
  await chooseFile(page, path);
  await fillDetails(page);
  writeFileSync(path, wav(45));
  utimesSync(path, new Date(), new Date(Date.now() + 60_000));
  await pressUpload(page);
  await expect(page.locator("#error-summary")).toBeFocused();
  await expect(page.locator("#file-error")).toHaveText("Error: The audio file can no longer be read. Select it again.");
  expect(server.steps("audio")).toEqual([]);
  // The changed file is another upload. The server is told to discard the first one.
  await page.locator("#file").setInputFiles(path);
  await expect(page.locator("#file-info")).toContainText("0:45");
  await pressUpload(page);
  await expect(page.locator("#progress-title")).toHaveText("Upload complete");
  expect(server.calls.map(({ step }) => step).filter((step) => step !== "status")).toEqual(["start", "delete", "start", "audio", "finish"]);
});

// ---------- Refusals of the server ----------

for (const [name, refusal, text] of [
  ["no space", refuse(507, "no_space", "There is no space for another show at the moment."), "There is no space for another show at the moment. Write to mail@chunt.org"],
  ["the daily limit", refuse(429, "limit_reached", "You have uploaded 5 shows today. Please try again tomorrow."), "Please try again tomorrow. Write to mail@chunt.org"]
]) {
  test(`${name} is explained and the details stay`, async ({ page }) => {
    const server = station({ onStart: () => refusal });
    await startUpload(page, server);
    await expect(page.locator("#error-summary")).toBeFocused();
    await expect(page.locator("#error-summary")).toContainText(text);
    expect(await pending(page)).toBeNull();
    expect(server.steps("start").length).toBe(1);
    await page.locator("#go-form").click();
    await expect(page.locator("#show")).toHaveValue(SHOW);
    await expect(page.locator("#show")).toBeEditable();
  });
}

test("a link that is revoked during the upload stops it", async ({ page }) => {
  const server = station({ onPart: () => refuse(401, "invalid_key") });
  await startUpload(page, server);
  await expect(page.locator("#error-summary")).toBeFocused();
  await expect(page.locator("#error-summary")).toContainText("Your personal link is no longer valid. Your details are saved.");
  expect(server.steps("audio").length).toBe(1);
});

test("the form works without the schedule", async ({ page }) => {
  await openPage(page, "?demo=no-schedule,fast");
  await openDraft(page);
  await expect(page.locator("#schedule-note")).toBeVisible();
  await expect(page.locator("#recent")).toBeHidden();
  await upload(page);
});

test("a server that is lost while a show waits keeps the last status", async ({ page }) => {
  await openWithServer(page, () => refuse(503, "unavailable"), { uploads: [{ id: ID, name: NAME, state: "waiting" }] });
  await entry(page, ID).click();
  await page.locator("#show-view .refresh").click();
  const text = "The status could not be checked. The station's server cannot be reached. Please try again later.";
  await expect(page.locator("#show-view .message")).toHaveText(text);
  await expect(live(page)).toHaveText(text);
  await expectState(page, "Waiting");
});

test("a server that answers with errors is told apart from a lost connection", async ({ page }) => {
  await page.clock.install();
  let isBack = false;
  const server = station({ onPart: () => (isBack ? undefined : refuse(503, "unavailable")) });
  await startUpload(page, server);
  const progress = page.locator("#progress-text");
  await expect(progress).toContainText("The station's server cannot be reached. The upload tries again by itself.");
  await expect(progress).not.toContainText("connection");
  await expect(page.locator("#retry-now")).toBeVisible();
  for (const [seconds, count] of [[5, 2], [15, 3], [45, 4]]) {
    expect(server.steps("audio").length).toBe(count - 1);
    await page.clock.runFor(seconds * 1000 + 100);
    await expect.poll(() => server.steps("audio").length).toBe(count);
  }
  const paused = 'The station\'s server cannot be reached. The upload is paused. Press "Try again now" to continue.';
  await expect(progress).toContainText(paused);
  await page.clock.runFor(200);
  await expect(live(page)).toHaveText(paused);
  await page.clock.runFor(600_000);
  expect(server.steps("audio").length).toBe(4);
  isBack = true;
  await page.locator("#retry-now").click();
  await expect(page.locator("#progress-title")).toHaveText("Upload complete");
  await expect(page.locator("#progress-title")).toBeFocused();
});

// ---------- Lost answers ----------

test("a repeated start has the same reference and one upload is made", async ({ page }) => {
  const server = station({ onStart: (count) => (count < 3 ? null : { id: ID }) });
  await startUpload(page, server);
  await expect(page.locator("#progress-text")).toContainText("The connection is lost.");
  const { body: { reference }, id } = await pending(page);
  expect(id).toBeNull();
  expect(reference).toMatch(/^[\w-]{22,64}$/);
  await page.locator("#retry-now").click();
  await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 20_000 });
  expect(server.steps("start").map(({ body }) => body.reference)).toEqual([reference, reference, reference]);
});

test("the demo finds the upload again after a lost answer", async ({ page }) => {
  await openPage(page, "?demo=lost-start,fast");
  await upload(page);
  expect(await page.evaluate(() => Object.keys(localStorage).filter((name) => name.startsWith("chunt-upload-demo:")).length)).toBe(1);
});

test("an upload whose start was not answered continues after a reload", async ({ page }) => {
  page.on("dialog", (dialog) => dialog.accept());
  let isBack = false;
  const server = station({ onStart: () => (isBack ? { id: ID } : null) });
  await startUpload(page, server);
  await expect(page.locator("#progress-text")).toContainText("The connection is lost.");
  await page.reload();
  isBack = true;
  await chooseFile(page);
  await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 20_000 });
  expect(new Set(server.steps("start").map(({ body }) => body.reference)).size).toBe(1);
});

test("cancelling after a lost start finds the upload and discards it", async ({ page }) => {
  const server = station({ onStart: (count) => (count === 1 ? null : { id: ID }) });
  await startUpload(page, server);
  await expect(page.locator("#progress-text")).toContainText("The connection is lost.");
  await cancel(page);
  await expect.poll(() => server.steps("delete").length).toBe(1);
  expect(server.steps("start").length).toBe(2);
  await expect(page.locator("#form-title")).toBeFocused();
  await expect(page.locator("#cancel-note")).toBeHidden();
  await expect(page.locator("#uploads-list li")).toHaveCount(1);
});

test("Start a new upload instead tells the server", async ({ page }) => {
  page.on("dialog", (dialog) => dialog.accept());
  const server = station({ onPart: () => null });
  await startUpload(page, server);
  await expect(page.locator("#progress-text")).toContainText("The connection is lost.");
  await page.reload();
  await openDraft(page);
  await expect(page.locator("#pending-text")).toContainText("A new upload replaces it.");
  await page.locator("#pending-discard").click();
  await expect.poll(() => server.steps("delete").map(({ body }) => body)).toEqual([{}]);
  await expect(live(page)).toContainText("The unfinished upload was dropped.");
  await expect(page.locator("#pending-note")).toBeHidden();
  await expect(page.locator("#cancel-note")).toBeHidden();
  expect(await pending(page)).toBeNull();
});

// ---------- Cancelling at the moment of completion ----------

for (const [name, onDelete, onStatus, word, text] of [
  ["the status is known", () => refuse(503, "unavailable"), { state: "waiting" }, "Waiting", "The upload was already complete, so it was not cancelled. The show is in your list."],
  ["the show is published", () => refuse(422, "validation"), { state: "published", places: ["mixcloud", "archive"] }, "Published", "The upload was already complete, so it was not cancelled. The show is in your list."],
  ["the server is lost", () => null, null, "Not known yet", "The station could not be told. The upload may already be complete. Your list shows its status as soon as it is known."],
  ["the show is withdrawn", () => ({ state: "deleting" }), { state: "deleting" }, "Withdrawing", "The upload was already complete. The show is being withdrawn. You can follow it in your list."]
]) {
  test(`a show that is complete when it is cancelled stays in the list: ${name}`, async ({ page }) => {
    let isFinishing = false;
    const server = station({
      onFinish: () => { isFinishing = true; return null; },
      onDelete,
      onStatus: () => (isFinishing ? onStatus && { id: ID, name: NAME, size: 1e9, ...onStatus } : { state: "uploading", size: 0 })
    });
    // Without a status, the connection is lost.
    const { answer } = server;
    server.answer = (request, path) => (isFinishing && !onStatus && request.method() === "GET" ? null : answer(request, path));
    await startUpload(page, server);
    await expect(page.locator("#progress-text")).toContainText("The connection is lost.");
    await cancel(page);
    await expect(page.locator("#cancel-note")).toHaveText(text);
    await expect(live(page)).toHaveText(`Upload cancelled. ${text}`);
    await expect(page.locator("#uploads-list li")).toHaveCount(2);
    await expect(entry(page, ID)).toContainText(word);
    await expect(entry(page, "draft")).toContainText("Draft");
    await expect(page.locator("#form-title")).toBeFocused();
  });
}

test("a cancelled upload that was not complete leaves the list", async ({ page }) => {
  await openWithServer(page, () => ({ id: ID, state: "uploading", size: 5, name: NAME }), { uploads: [{ id: ID, name: NAME, state: null, cancelled: true }] });
  await expect(entry(page, ID)).toHaveCount(0);
  await expect(page.locator("#uploads-list li")).toHaveCount(1);
});

// ---------- Saved data ----------

test("a browser that blocks saved data is told once", async ({ page }) => {
  await blockStorage(page);
  await page.addInitScript(() => {
    window.said = [];
    document.addEventListener("readystatechange", () => new MutationObserver(() => window.said.push(document.getElementById("live").textContent))
      .observe(document.getElementById("live"), { childList: true }), { once: true });
  });
  await openPage(page);
  const text = "This browser blocks saved data. Your draft will be gone when you close this page. Copy the edit link of a show if you may want to delete it later.";
  await expect(page.locator("#storage-note")).toHaveText(text);
  await expect(live(page)).toHaveText(text);
  await upload(page);
  expect((await page.evaluate(() => window.said)).filter((said) => said === text).length).toBe(1);
});

test("without this problem nothing is said about saved data", async ({ page }) => {
  await openWithShows(page);
  await expect(page.locator("#storage-note")).toBeHidden();
  await expect(page.locator("#link-note")).toBeHidden();
  await entry(page, PUBLISHED).click();
  await expect(page.locator("#show-title")).toBeFocused();
});
