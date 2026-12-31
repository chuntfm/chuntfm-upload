import { expect, test } from "@playwright/test";
import {
  chooseFile, entry, fillDetails, longWav, openPage, openPanel, openWithServer, openWithShows, pressUpload, PUBLISHED
} from "./helpers.js";

// The page creates its audio elements in the script, so they are collected as they are made.
// Also records the size of everything that is decoded as a whole.
test.beforeEach(({ page }) => page.addInitScript(() => {
  window.sounds = [];
  window.plays = 0;
  window.decoded = [];
  window.Audio = new Proxy(window.Audio, {
    construct(target, args) {
      const element = Reflect.construct(target, args);
      window.sounds.push(element);
      return element;
    }
  });
  const { play } = HTMLMediaElement.prototype;
  HTMLMediaElement.prototype.play = function () {
    window.plays += 1;
    return play.call(this);
  };
  // AudioContext inherits decodeAudioData from here.
  const { decodeAudioData } = BaseAudioContext.prototype;
  BaseAudioContext.prototype.decodeAudioData = function (data, ...rest) {
    window.decoded.push(data.byteLength);
    return decodeAudioData.call(this, data, ...rest);
  };
}));

const paused = (page) => page.evaluate(() =>
  [...window.sounds, ...document.querySelectorAll("audio, video")].map((element) => element.paused));

test("nothing plays by itself, and one button stops everything", async ({ page }) => {
  await openPage(page);
  expect((await paused(page)).length).toBeGreaterThan(0);
  expect(await paused(page)).not.toContain(false);
  await chooseFile(page);
  await page.waitForTimeout(500);
  expect(await paused(page)).not.toContain(false);
  expect(await page.evaluate(() => window.plays)).toBe(0);

  await openPanel(page, "sound");
  expect(await page.evaluate(() => window.plays)).toBe(0);
  await page.locator("#play").click();
  await expect(page.locator("#pos-text")).toHaveText(/^0:01/);
  expect(await paused(page)).toContain(false);
  await page.locator("#stop-all").click();
  expect(await paused(page)).not.toContain(false);

  // The same while a jingle plays.
  await page.locator("#jingle-start").selectOption({ index: 1 });
  await page.locator("#preview-start").click();
  await expect.poll(() => paused(page)).toContain(false);
  await page.locator("#stop-all").click();
  await page.waitForTimeout(500);
  expect(await paused(page)).not.toContain(false);
});

// Each way to leave the Sound panel, with the show or a preview playing.
const waysOut = {
  "the panel is closed": (page) => page.locator("#step-edit .close").click(),
  "the other panel is opened": (page) => page.locator("#open-name").click(),
  "another entry is selected": (page) => entry(page, PUBLISHED).click(),
  "Back is pressed": (page) => page.goBack(),
  "the show is checked": async (page) => {
    await page.locator("#recent").selectOption({ index: 1 });
    await page.locator("#to-review").click();
  }
};
for (const [name, leave] of Object.entries(waysOut)) {
  test(`the sound stops when ${name}`, async ({ page }) => {
    await openWithShows(page, "?demo=fast");
    await page.locator("#new-upload").click();
    await chooseFile(page);
    for (const button of ["#play", "#preview-start"]) {
      await openPanel(page, "sound");
      await page.locator(button).click();
      await expect.poll(() => paused(page)).toContain(false);
      await leave(page);
      await expect(page.locator("#step-edit")).toBeHidden();
      expect(await paused(page)).not.toContain(false);
      await page.waitForTimeout(300);
      expect(await paused(page)).not.toContain(false);
      if (!(await page.locator("#step-file").isVisible())) await entry(page, "draft").click();
    }
  });
}

test("Show starts here is confirmed in the live region", async ({ page }) => {
  await openPage(page);
  await chooseFile(page);
  await openPanel(page, "sound");
  await page.locator("#fwd-10").click();
  await page.locator("#set-start").click();
  await expect(page.locator("#live")).toContainText("Show starts at 0:00:10");
  await expect(page.locator("#start")).toHaveValue("0:00:10");
});

test("the player works with the keyboard and shows both times", async ({ page }) => {
  await openPage(page);
  await chooseFile(page);
  await openPanel(page, "sound");
  await expect(page.locator("#pos-text")).toHaveText("0:00");
  await expect(page.locator("#pos-length")).toHaveText("Your file, 0:01:00");
  const steps = { "fwd-10": "0:10", "fwd-1": "0:11", "back-1": "0:10", "fwd-60": "1:00", "back-10": "0:50", "back-60": "0:00" };
  for (const [id, time] of Object.entries(steps)) {
    await page.locator(`#${id}`).focus();
    await page.keyboard.press("Enter");
    await expect(page.locator("#pos-text")).toHaveText(time);
    await expect(page.locator("#pos")).toHaveAttribute("aria-valuetext", `${time} of 1:00`);
  }
  await page.locator("#pos").focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#pos-text")).toHaveText("0:01");
  const play = page.locator("#play");
  await expect(play).toHaveAccessibleName("Play");
  await play.focus();
  await page.keyboard.press("Space");
  await expect(play).toHaveAccessibleName("Pause");
  await expect(page.locator("#play .icon-pause")).toBeVisible();
  await expect(page.locator("#pos-text")).toHaveText("0:03");
  await page.locator("#stop-all").focus();
  await page.keyboard.press("Enter");
  await expect(play).toHaveAccessibleName("Play");
  await expect(page.locator("#play .icon-play")).toBeVisible();
  expect(await paused(page)).not.toContain(false);
});

test("the marks of the kept range follow start and end", async ({ page }) => {
  await openPage(page);
  await chooseFile(page); // 60 seconds
  await openPanel(page, "sound");
  const marks = () => page.evaluate(() => {
    const number = (element, name) => parseFloat(element.getAttribute(name));
    const [from, kept, to] = ["start-handle", "cut-kept", "end-handle"].map((id) => document.getElementById(id));
    return [number(from.parentNode, "x"), number(kept, "x"), number(kept, "width"), number(to.parentNode, "x")]
      .map((value) => Math.round(value * 10) / 10);
  });
  expect(await marks()).toEqual([0, 0, 100, 100]);
  await page.locator("#start").fill("0:15");
  await page.locator("#end").fill("0:45");
  expect(await marks()).toEqual([25, 25, 50, 75]);
  // The thumb stands on the mark of the same time.
  await page.locator("#pos").fill("15");
  await page.locator("#set-start").click();
  const [slider, mark] = await Promise.all(["#pos", "#start-handle line"].map((selector) =>
    page.locator(selector).evaluate((el) => { const box = el.getBoundingClientRect(); return { left: box.left, width: box.width }; })));
  expect(Math.abs(mark.left + mark.width / 2 - (slider.left + 4 + (slider.width - 8) * 0.25))).toBeLessThan(1.5);
  await page.locator("#pos").fill("50");
  await page.locator("#set-end").click();
  await expect(page.locator("#end")).toHaveValue("0:00:50");
  expect((await marks())[3]).toBe(83.3);
  await page.locator("#start").fill("abc");
  await expect(page.locator("#cut-kept")).toHaveAttribute("hidden", "");
  await expect(page.locator("#step-edit [style]")).toHaveCount(0);
});

test("the panel only cuts and adds jingles, and an upload sends nothing else", async ({ page }) => {
  await page.addInitScript(() => {
    window.contexts = 0;
    window.AudioContext = new Proxy(window.AudioContext, {
      construct(target, args) { window.contexts += 1; return Reflect.construct(target, args); }
    });
  });
  const uploads = [];
  await openWithServer(page, (request, path) => {
    if (path === "/api/uploads") uploads.push(request.postDataJSON());
    return { id: "b".repeat(32), state: "waiting", size: 0 };
  });
  await chooseFile(page);
  await openPanel(page, "sound");
  await expect(page.locator(":is([id*=bass], [id*=treble], [id*=loudness])")).toHaveCount(0);
  await expect(page.locator("#step-edit")).not.toContainText(/bass|treble|loudness|dB/i);
  await expect(page.locator("#step-edit input")).toHaveCount(3); // position, start and end
  await expect(page.locator("#edit-summary")).toHaveText("Cut (optional)"); // this server has no jingles
  await page.locator("#play").click();
  await expect(page.locator("#pos-text")).toHaveText("0:01");
  expect(await page.evaluate(() => window.contexts)).toBe(0);
  await page.locator("#start").fill("0:05");
  await fillDetails(page);
  await pressUpload(page);
  await expect.poll(() => uploads.length).toBe(1);
  expect(uploads[0].edit).toEqual({ start: 5, end: null, jingle_start: null, jingle_end: null });
  expect(JSON.stringify(uploads[0])).not.toMatch(/bass|treble|loudness/i);
});

test("the show is never decoded as a whole", async ({ page }) => {
  await openPage(page);
  await chooseFile(page); // 5.3 MB, above the limit of 5 MB
  await openPanel(page, "sound");
  await page.locator("#jingle-start").selectOption({ index: 1 });
  await page.locator("#start").fill("0:30");
  await page.locator("#preview-start").click();
  await expect(page.locator("#edit-message")).toHaveText("The preview of the start is over", { timeout: 30_000 });
  const sizes = await page.evaluate(() => window.decoded);
  expect(sizes.filter((size) => size > 5_000_000)).toEqual([]);
  // The recording itself works.
  await page.evaluate(() => new AudioContext().decodeAudioData(new ArrayBuffer(8)).catch(() => {}));
  expect(await page.evaluate(() => window.decoded.at(-1))).toBe(8);
});

test.describe("phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 3 });

  test("a three hour file stays usable with a slow processor", async ({ page }) => {
    const file = longWav();
    await openPage(page);
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Performance.enable");
    await cdp.send("Emulation.setCPUThrottlingRate", { rate: 4 });

    const begin = Date.now();
    await chooseFile(page, file);
    await openPanel(page, "sound");
    await page.locator("#fwd-60").tap();
    await expect(page.locator("#pos-text")).toHaveText("1:00");
    const waited = Date.now() - begin;
    console.log(`Three hour file: controls responded after ${waited} ms`);
    expect(waited).toBeLessThan(2000);

    await page.locator("#pos").fill("10740");
    await expect(page.locator("#pos-text")).toHaveText("2:59:00");
    await page.locator("#play").tap();
    await expect(page.locator("#pos-text")).toHaveText(/^2:59:0[1-9]$/);
    await page.locator("#stop-all").tap();

    const { metrics } = await cdp.send("Performance.getMetrics");
    const heap = metrics.find(({ name }) => name === "JSHeapUsedSize").value / 1e6;
    console.log(`Three hour file: JavaScript heap ${heap.toFixed(1)} MB`);
    expect(heap).toBeLessThan(150);
    expect(await page.evaluate(() => window.decoded.filter((size) => size > 5_000_000))).toEqual([]);
  });
});
