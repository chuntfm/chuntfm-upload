import { expect, test } from "@playwright/test";
import { check, chooseFile, closePanel, fillDetails, longWav, openDraft, openPage, openPanel, openWithServer, pressUpload, shortWav } from "./helpers.js";

const HOUR3 = "0:00:39 of 3:00:00";
const fields = (page) => page.evaluate(() => ["start", "end"].map((id) => document.getElementById(id).value));
const handle = (page, id) => page.locator(`#${id}-handle`);
const flag = (page, id) => handle(page, id).locator("rect");

// Keeps every message of the live region, and the audio elements of the page.
test.beforeEach(({ page }) => page.addInitScript(() => {
  window.said = [];
  window.sounds = [];
  window.Audio = new Proxy(window.Audio, {
    construct(target, args) {
      const element = Reflect.construct(target, args);
      window.sounds.push(element);
      return element;
    }
  });
  document.addEventListener("DOMContentLoaded", () => new MutationObserver(() => {
    const { textContent } = document.getElementById("live");
    if (textContent) window.said.push(textContent);
  }).observe(document.getElementById("live"), { childList: true }));
}));

async function openSound(page, path) {
  await openPage(page);
  await chooseFile(page, path);
  await openPanel(page, "sound");
}

// Drags a flag sideways by a share of the bar.
async function drag(page, id, share, { release = true } = {}) {
  await flag(page, id).scrollIntoViewIfNeeded();
  const [box, bar] = [await flag(page, id).boundingBox(), await page.locator(".cut-handles").boundingBox()];
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + (share * bar.width) / 2, y);
  await page.mouse.move(x + share * bar.width, y);
  if (release) await page.mouse.up();
}

function server(page) {
  const sent = [];
  const answer = (request, path) => {
    if (path === "/api/uploads") sent.push(request.postDataJSON());
    return { id: "b".repeat(32), state: "waiting", size: 0 };
  };
  return { sent, answer };
}

test("nothing is cut unless the host sets it", async ({ page }) => {
  const { sent, answer } = server(page);
  await openWithServer(page, answer);
  await chooseFile(page);
  await openPanel(page, "sound");
  expect(await fields(page)).toEqual(["", ""]);
  await expect(page.locator("#start")).toHaveAttribute("placeholder", "Not cut");
  for (const [id, word] of [["start", "Start"], ["end", "End"]]) {
    await expect(handle(page, id).locator("text")).toHaveText(word);
    await expect(handle(page, id)).toHaveAttribute("aria-valuetext", "Not cut");
    await expect(handle(page, id)).not.toHaveClass(/set/);
  }
  await expect(page.locator("#remove-cut")).toBeHidden();
  await fillDetails(page);
  await check(page);
  await expect(page.locator("#review")).toContainText("Not cut");
  await expect(page.locator("#review-cut")).toBeHidden();
  await page.locator("#upload").click();
  await expect.poll(() => sent.length).toBe(1);
  expect(sent[0].edit).toMatchObject({ start: null, end: null });
});

test("a cut that the old page saved is dropped, one of this page comes back", async ({ page }) => {
  await page.addInitScript(() => {
    if (localStorage.getItem("chunt-upload:draft")) return;
    localStorage.setItem("chunt-upload:draft", JSON.stringify({
      id: 1, open: true, edit: { start: "0:00", end: "0:39.1", "jingle-start": "", "jingle-end": "" }, corrections: {}, show: "Old draft",
      file: { name: "60-seconds.wav", size: 5292044 }
    }));
  });
  await openPage(page);
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem("chunt-upload:draft")).file.size)).toBe((await import("node:fs")).statSync(shortWav()).size);
  await chooseFile(page);
  expect(await fields(page)).toEqual(["", ""]);
  await openPanel(page, "sound");
  await page.locator("#end").fill("50");
  await page.reload();
  await openDraft(page);
  await chooseFile(page);
  expect(await fields(page)).toEqual(["", "0:00:50"]);
  // Another file starts without a cut.
  await chooseFile(page, longWav());
  await expect.poll(() => fields(page)).toEqual(["", ""]);
});

for (const [edit, shown] of [[{ start: null, end: null }, ["", ""]], [{ start: 5, end: null }, ["0:00:05", ""]], [{ start: null, end: 39.1 }, ["", "0:00:39.1"]]]) {
  test(`an unfinished upload with ${JSON.stringify(edit)} shows its own cut`, async ({ page }) => {
    let uploading = false;
    await openWithServer(page, (request, path) => {
      if (path === "/api/uploads") return { id: "b".repeat(32) };
      if (path.endsWith("/audio")) return { status: 400, error: "invalid", message: "Refused." };
      uploading = true;
      return { id: "b".repeat(32), state: "uploading", size: 0 };
    });
    await chooseFile(page);
    await openPanel(page, "sound");
    for (const id of ["start", "end"]) await page.locator(`#${id}`).fill(edit[id] === null ? "" : String(edit[id]));
    await fillDetails(page);
    await pressUpload(page);
    await expect(page.locator("#error-summary")).toBeVisible();
    expect(uploading).toBe(true);
    expect(await page.evaluate(() => JSON.parse(localStorage.getItem("chunt-upload:pending")).body.edit)).toMatchObject(edit);
    await page.evaluate(() => { document.getElementById("start").value = "0:00:01"; });
    await page.locator("#go-form").click();
    const file = page.locator("#file");
    // The same file with the same modification time
    await file.evaluate((el) => el.dispatchEvent(new Event("change", { bubbles: true })));
    await expect.poll(() => fields(page)).toEqual(shown);
    // The settings of a started upload are locked.
    await expect(handle(page, "end")).toHaveAttribute("aria-disabled", "true");
  });
}

test("a typed time is rewritten in hours, minutes and seconds", async ({ page }) => {
  await openSound(page, longWav());
  for (const [typed, shown] of [["39", "0:00:39"], ["1:05", "0:01:05"], ["1:02:30", "1:02:30"], ["12.5", "0:00:12.5"], ["abc", "abc"]]) {
    await page.locator("#start").fill(typed);
    await page.locator("#start").blur();
    await expect(page.locator("#start")).toHaveValue(shown);
  }
  await page.locator("#start").fill("39");
  await page.locator("#start").blur();
  await expect(page.locator("#live")).toHaveText("Show starts at 0:00:39");
  await expect(handle(page, "start").locator("text")).toHaveText("Start 0:00:39");
});

test("the handles can be dragged, and at their end of the bar nothing is cut", async ({ page }) => {
  await openSound(page, longWav());
  await page.locator("#fwd-60").click();
  await drag(page, "start", 0.25);
  const [start] = await fields(page);
  expect(start).toMatch(/^0:4[45]:\d\d$/);
  await expect(page.locator("#live")).toHaveText(`Show starts at ${start}`);
  await expect(handle(page, "start").locator("text")).toHaveText(`Start ${start}`);
  await drag(page, "end", -0.25);
  const [, end] = await fields(page);
  expect(end).toMatch(/^2:1[45]:\d\d$/);
  await expect(page.locator("#live")).toHaveText(`Show ends at ${end}`);
  await expect(page.locator("#pos-text")).toHaveText("1:00"); // the position stays
  // The handles cannot pass each other.
  await drag(page, "start", 0.9);
  expect((await fields(page))[1]).toBe(end);
  await expect(page.locator("#step-edit .error:visible")).toHaveCount(0);
  await drag(page, "start", -1);
  await drag(page, "end", 1);
  expect(await fields(page)).toEqual(["", ""]);
  await expect(page.locator("#live")).toHaveText("End not cut");
  await expect(page.locator("#remove-cut")).toBeHidden();
  // A click without a movement sets nothing.
  await flag(page, "end").click();
  await flag(page, "start").click();
  expect(await fields(page)).toEqual(["", ""]);
});

test("the handles work with the keyboard", async ({ page }) => {
  await openSound(page, longWav());
  const start = handle(page, "start");
  const end = handle(page, "end");
  await expect(start).toHaveAccessibleName("Show starts at");
  await expect(end).toHaveAccessibleName("Show ends at");
  await start.focus();
  for (const [key, value] of [["ArrowLeft", ""], ["ArrowRight", "0:00:01"], ["ArrowUp", "0:00:02"], ["Shift+ArrowRight", "0:00:12"], ["PageUp", "0:01:12"], ["PageDown", "0:00:12"], ["ArrowDown", "0:00:11"], ["PageDown", ""]]) {
    await page.keyboard.press(key);
    await expect(page.locator("#start")).toHaveValue(value);
    await expect(start).toHaveAttribute("aria-valuetext", value || "Not cut");
  }
  await end.focus();
  for (const [key, value] of [["ArrowRight", ""], ["ArrowLeft", "2:59:59"], ["Shift+ArrowLeft", "2:59:49"], ["PageDown", "2:58:49"], ["PageUp", "2:59:49"], ["PageUp", ""]]) {
    await page.keyboard.press(key);
    await expect(page.locator("#end")).toHaveValue(value);
  }
  await page.keyboard.press("ArrowLeft");
  await expect(page.locator("#edit-summary")).toHaveText("Cut to 2:59:59");
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem("chunt-upload:draft")).cut)).toEqual({ start: "", end: "2:59:59" });
});

test("Remove cut takes both times away", async ({ page }) => {
  await openSound(page);
  await page.locator("#start").fill("0:05");
  await page.locator("#end").fill("0:50");
  await page.locator("#remove-cut").click();
  expect(await fields(page)).toEqual(["", ""]);
  await expect(page.locator("#remove-cut")).toBeHidden();
  await expect(handle(page, "start")).toBeFocused();
  await expect(page.locator("#live")).toHaveText("Cut removed");
  await expect(page.locator("#edit-summary")).toHaveText("Cut, jingles (optional)");
});

test("a note says when less than half is kept, also before the upload", async ({ page }) => {
  await openSound(page, longWav());
  const note = page.locator("#cut-note");
  for (const [value, isShown] of [["1:30:00", false], ["1:29:59", true], ["2:00:00", false]]) {
    await page.locator("#end").fill(value);
    await page.locator("#end").blur();
    await expect(note).toBeVisible({ visible: isShown });
  }
  await page.locator("#end").fill("39.1");
  await page.locator("#end").blur();
  await expect(note).toHaveText(`This keeps ${HOUR3}.`);
  await expect(page.locator("#edit-message")).toHaveText("Show ends at 0:00:39.1");
  await expect(page.locator("#live")).toHaveText(`Show ends at 0:00:39.1. This keeps ${HOUR3}.`);
  // Announced once, while it stays on screen.
  await page.evaluate(() => { window.said = []; });
  await handle(page, "end").focus();
  await page.keyboard.press("ArrowRight");
  await expect(note).toHaveText("This keeps 0:00:40 of 3:00:00.");
  await page.waitForTimeout(200);
  expect(await page.evaluate(() => window.said)).toEqual([]);
  await fillDetails(page);
  await check(page);
  await expect(page.locator("#review-cut")).toHaveText("This keeps 0:00:40 of 3:00:00.");
  await page.locator("#upload").click();
  await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 30_000 });
});

for (const cut of [["", ""], ["0:00:05", "0:00:50"]]) {
  for (const jingle of [false, true]) {
    test(`previews move nothing${cut[0] && ", with a cut"}${jingle ? ", with jingles" : ""}`, async ({ page }) => {
      await openSound(page);
      for (const [i, id] of ["start", "end"].entries()) if (cut[i]) await page.locator(`#${id}`).fill(cut[i]);
      await page.locator("#fwd-10").click();
      await page.locator("#fwd-1").click();
      if (jingle) for (const id of ["jingle-start", "jingle-end"]) await page.locator(`#${id}`).selectOption({ index: 1 });
      const state = () => page.evaluate(() => [window.sounds[0].currentTime, document.getElementById("pos").value,
        document.getElementById("pos-text").textContent, document.getElementById("start").value, document.getElementById("end").value]);
      const before = [11, "11", "0:11", ...cut];
      expect(await state()).toEqual(before);
      for (const part of ["start", "end"]) {
        // Stopped halfway
        await page.locator(`#preview-${part}`).click();
        await expect.poll(() => page.evaluate(() => window.sounds.slice(1).some((el) => !el.paused && el.currentTime > 0.2))).toBe(true);
        expect(await state()).toEqual(before);
        await page.locator("#stop-all").click();
        expect(await state()).toEqual(before);
        // Until its end
        await page.locator(`#preview-${part}`).click();
        await expect(page.locator("#edit-message")).toHaveText(`The preview of the ${part} is over`, { timeout: 30_000 });
        expect(await state()).toEqual(before);
      }
      // The excerpt ended at the end of the kept range.
      expect(await page.evaluate(() => window.sounds[1].currentTime)).toBeCloseTo(cut[1] ? 50 : 60, 0);
    });
  }
}

// The distance between a jingle and the line of its handle, and whether the block is on the outer side of it
const besideLine = (page, id) => page.evaluate((side) => {
  const block = document.querySelector(`#${side}-jingle rect`).getBoundingClientRect();
  const line = document.querySelector(`#${side}-handle line`).getBoundingClientRect();
  const middle = line.left + line.width / 2;
  return side === "start" ? middle - block.right : block.left - middle;
}, id);

test("a chosen jingle hangs on the outer side of its handle", async ({ page }) => {
  await openSound(page, longWav());
  await expect(page.locator("#pos-length")).toHaveText("Your file, 3:00:00");
  const mark = (id) => page.locator(`#${id}-jingle`);
  for (const id of ["start", "end"]) {
    await expect(mark(id)).toBeHidden();
    await page.locator(`#jingle-${id}`).selectOption({ index: 1 });
    await expect(mark(id)).toBeVisible();
    await expect(mark(id)).toHaveText("Jingle");
    expect(await fields(page)).toEqual(["", ""]); // the cut stays
  }
  await drag(page, "start", 0.25);
  await drag(page, "end", -0.25);
  for (const id of ["start", "end"]) {
    const gap = await besideLine(page, id);
    expect(gap).toBeGreaterThanOrEqual(0);
    expect(gap).toBeLessThan(2.5);
  }
  await page.locator("#jingle-start").selectOption("");
  await expect(mark("start")).toBeHidden();
  await expect(mark("end")).toBeVisible();
  await page.locator("#target-mixcloud").uncheck();
  await expect(mark("end")).toBeHidden();
  await page.locator("#target-mixcloud").check();
  await expect(mark("end")).toBeVisible();
});

test.describe("320 px", () => {
  test.use({ viewport: { width: 320, height: 800 }, hasTouch: true, isMobile: true });

  test("the flags stay inside the bar, are large enough and follow a finger", async ({ page }) => {
    await openSound(page, longWav());
    for (const [start, end] of [["", ""], ["", "0:00:39.5"], ["2:58:00.5", ""], ["1:29:00", "1:31:00"], ["0:10:00", "2:50:00"]]) {
      await page.locator("#start").fill(start);
      await page.locator("#end").fill(end);
      const bar = await page.locator(".cut-handles").boundingBox();
      const boxes = [await flag(page, "start").boundingBox(), await flag(page, "end").boundingBox()];
      for (const box of boxes) {
        expect(box.x).toBeGreaterThan(bar.x - 2);
        expect(box.x + box.width).toBeLessThan(bar.x + bar.width + 2);
        expect(Math.min(box.width, box.height)).toBeGreaterThanOrEqual(24);
      }
      expect(boxes[0].y + boxes[0].height).toBeLessThanOrEqual(boxes[1].y); // never on top of each other
      expect(boxes[1].y + boxes[1].height).toBeLessThanOrEqual((await page.locator("#pos").boundingBox()).y);
    }
    await page.locator("#remove-cut").click();
    // With nothing cut, the jingles hang beside the ends of the bar, inside the panel.
    for (const id of ["start", "end"]) {
      await page.locator(`#jingle-${id}`).selectOption({ index: 1 });
      const block = await page.locator(`#${id}-jingle rect`).boundingBox();
      expect(block.x).toBeGreaterThanOrEqual(0);
      expect(block.x + block.width).toBeLessThanOrEqual(320);
      expect(await besideLine(page, id)).toBeLessThan(2.5);
    }
    await flag(page, "start").scrollIntoViewIfNeeded();
    const box = await flag(page, "start").boundingBox();
    const cdp = await page.context().newCDPSession(page);
    const touch = (type, x, y) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: type === "touchEnd" ? [] : [{ x, y }] });
    const scroll = await page.evaluate(() => scrollY);
    const [x, y] = [box.x + 10, box.y + 10];
    await touch("touchStart", x, y);
    for (let i = 1; i <= 5; i += 1) await touch("touchMove", x + i * 14, y - i * 14);
    await touch("touchEnd");
    await expect(page.locator("#start")).toHaveValue(/^1:0\d:\d\d$/);
    expect(await page.evaluate(() => scrollY)).toBe(scroll);
    // The slider below still works.
    await page.locator("#pos").fill("600");
    await expect(page.locator("#pos-text")).toHaveText("10:00");
    await closePanel(page);
  });
});
