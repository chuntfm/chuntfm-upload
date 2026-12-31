import { expect, test } from "@playwright/test";
import {
  check, checkStatus, chooseFile, closePanel, entry, expectState, FAILED, fillDetails, KEY, longWav, openPage, openPanel, openWithShows, ORIGIN,
  pressUpload, PROCESSING, PUBLISHED, selectEntry, SHOW, states, upload
} from "./helpers.js";

const live = (page) => page.locator("#live");
const address = (query) => `${ORIGIN}/${query}#${KEY}`;
const cover = { name: "kitchen.png", mimeType: "image/png", buffer: Buffer.from("not a real image") };
const coverName = (page) => page.locator("#cover").evaluate((el) => el.files[0]?.name);

// ---------- Selecting ----------

test("selecting an entry shows it, moves the focus, marks the entry and announces it", async ({ page }) => {
  await openWithShows(page);
  for (const [id, title, word] of [
    [PUBLISHED, `${SHOW} @ ChuntFM 2026-12-21`, "Published"],
    [FAILED, "Tape Loops & Tea @ ChuntFM 2026-12-11", "Not published"],
    [PROCESSING, "Fog Horn Hour @ ChuntFM 2026-12-18", "Processing"]
  ]) {
    await entry(page, id).click();
    await expect(page.locator("#show-title")).toHaveText(title);
    await expect(page.locator("#show-title")).toBeFocused();
    await expectState(page, word);
    await expect(page.locator("#uploads-list [aria-current]")).toHaveCount(1);
    await expect(entry(page, id)).toHaveAttribute("aria-current", "true");
    await expect(live(page)).toHaveText(`Selected: ${title.replace(" @ ChuntFM", ",")}. Status: ${word}`);
  }
  await page.locator("#new-upload").click();
  await expect(page.locator("#form-title")).toBeFocused();
  await expect(entry(page, "draft")).toHaveAttribute("aria-current", "true");
  await expect(page.locator("#new-upload")).toBeHidden();
});

test("details, audio file and cover survive switching entries, panels and views", async ({ page }) => {
  await openWithShows(page);
  await page.locator("#new-upload").click();
  await chooseFile(page);
  await fillDetails(page);
  await openPanel(page, "sound");
  await page.locator("#start").fill("0:05");
  await page.locator("#cover").setInputFiles(cover);
  await page.locator("#description").fill("Two hours of rain.");
  await expect(page.locator("#edit-summary")).toHaveText("Cut to 0:55");
  await expect(entry(page, "draft")).toContainText(SHOW);

  // Also through a correction, which uses the same fields, and keeps its own entries.
  await entry(page, PUBLISHED).click();
  await page.locator("#show-view .edit").click();
  await expect(page.locator("#correction-title")).toBeFocused();
  await expect(page.locator("#description")).toHaveValue("Slow songs for a slow day.");
  expect(await coverName(page)).toBeUndefined();
  await page.locator("#description").fill("Corrected text.");

  await entry(page, "draft").click();
  await expect(page.locator("#show")).toHaveValue(SHOW);
  await expect(page.locator("#description")).toHaveValue("Two hours of rain.");
  await expect(page.locator("#start")).toHaveValue("0:00:05");
  expect(await coverName(page)).toBe("kitchen.png");
  expect(await page.locator("#file").evaluate((el) => el.files[0]?.name)).toBe("60-seconds.wav");
  await check(page);
  await expect(page.locator("#review")).toContainText("60-seconds.wav");
  await expect(page.locator("#review")).toContainText("kitchen.png");
  await expect(page.locator("#review")).toContainText("0:55 (before cutting 1:00)");
  await expect(page.locator("#review")).toContainText("Cut from 0:05 to 1:00");

  await entry(page, PUBLISHED).click();
  await page.locator("#show-view .edit").click();
  await expect(page.locator("#description")).toHaveValue("Corrected text.");
  await expect(page.locator("#correction-text")).toContainText("Your unsent changes were restored.");
  await page.locator("#cancel-correction").click();
  await expect(page.locator("#show-title")).toBeFocused();
  await page.locator("#show-view .edit").click();
  await expect(page.locator("#description")).toHaveValue("Slow songs for a slow day.");
});

// ---------- Panels ----------

test("panels: focus, aria-expanded, only one open", async ({ page }) => {
  await states.editing(page);
  const sound = page.locator("#open-sound");
  const name = page.locator("#open-name");
  await expect(sound).toHaveAttribute("aria-expanded", "false");
  await expect(sound).toHaveAttribute("aria-controls", "step-edit");
  await expect(name).toHaveAttribute("aria-controls", "step-name");
  await sound.click();
  await expect(page.locator("#edit-title")).toBeFocused();
  await expect(sound).toHaveAttribute("aria-expanded", "true");
  await name.click();
  await expect(page.locator("#name-title")).toBeFocused();
  await expect(name).toHaveAttribute("aria-expanded", "true");
  await expect(sound).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator("#step-edit")).toBeHidden();
  await page.locator("#step-name .close").click();
  await expect(name).toBeFocused();
  await expect(name).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator("#step-name")).toBeHidden();
  // Changing between the panels added no extra step.
  await sound.click();
  await name.click();
  await page.goBack();
  await expect(page.locator(".side:visible")).toHaveCount(0);
  await expect(name).toBeFocused();
});

test("Sound is off with a reason until a file is chosen", async ({ page }) => {
  await states.empty(page);
  await expect(page.locator("#open-sound")).toBeDisabled();
  await expect(page.locator("#edit-summary")).toHaveText("Choose a file first. Then cut it or add jingles.");
  await chooseFile(page);
  await expect(page.locator("#edit-summary")).toHaveText("Cut, jingles (optional)");
  await openPanel(page, "sound");
  await page.locator("#end").fill("0:50");
  await page.locator("#jingle-start").selectOption({ index: 1 });
  await expect(page.locator("#edit-summary")).toHaveText("Cut to 0:50, jingle before the show");
});

test("the check view leads to every field and back", async ({ page }) => {
  await states.check(page);
  await expect(page.locator("#review-title")).toBeFocused();
  for (const field of ["show", "file", "start", "jingle-start", "target-mixcloud", "cover", "description", "tags", "hosts", "tracklist"]) {
    await page.locator(`#review button[data-target="${field}"]`).click();
    await expect(page.locator(`#${field}`)).toBeFocused();
    await check(page);
  }
});

test("errors in both panels: the first opens, the links lead to the others", async ({ page }) => {
  await states.editing(page);
  await openPanel(page, "sound");
  await page.locator("#start").fill("abc");
  await openPanel(page, "name");
  await page.locator("#custom-name-on").check();
  await page.locator("#custom-name").fill("");
  await page.locator("#step-name .close").click();
  await page.locator("#tags").fill("a, b, c, d, e, f");
  await expect(page.locator("#edit-summary")).toHaveText("Error: check start");
  await expect(page.locator("#name-summary")).toHaveText("Error: check the complete name");
  await expect(page.locator(".option.has-error")).toHaveCount(2);
  await page.locator("#to-review").click();
  await expect(page.locator("#error-summary")).toBeFocused();
  await expect(page.locator("#custom-name-error")).toBeVisible();
  await page.locator('#error-summary a[href="#tags"]').click();
  await expect(page.locator("#tags")).toBeFocused();
  await page.locator('#error-summary a[href="#start"]').click();
  await expect(page.locator("#start")).toBeFocused();
  await expect(page.locator("#step-name")).toBeHidden();
  await page.locator('#error-summary a[href="#custom-name"]').click();
  await expect(page.locator("#custom-name")).toBeFocused();
});

test.describe("errors on the phone", () => {
  test.use({ viewport: { width: 375, height: 800 } });
  test("the summary stays visible and its links open and close the panel", async ({ page }) => {
    await states.errors(page);
    await expect(page.locator("#error-summary")).toBeFocused();
    await expect(page.locator(".side:visible")).toHaveCount(0);
    await page.locator('#error-summary a[href="#start"]').click();
    await expect(page.locator("#start")).toBeFocused();
    await expect(page.locator("#detail")).toBeHidden();
    await page.locator("#step-edit .panel-done").click();
    await page.locator('#error-summary a[href="#tracklist"]').click();
    await expect(page.locator("#tracklist")).toBeFocused();
  });
});

// ---------- Published name ----------

const STANDARD = `${SHOW} @ ChuntFM 2026-12-21`;

test("picking a recent show fills name, date and published name", async ({ page }) => {
  await states.empty(page);
  const option = await page.locator("#recent option").nth(1).textContent();
  const [, title, date] = /^(.*), (\d{4}-\d\d-\d\d)$/.exec(option);
  await page.locator("#recent").selectOption({ index: 1 });
  await expect(page.locator("#show")).toHaveValue(title);
  await expect(page.locator("#date")).toHaveValue(date);
  await expect(page.locator("#name-preview")).toHaveText(`${title} @ ChuntFM ${date}`);
  await expect(page.locator("#name-count")).toHaveText(`${[...`${title} @ ChuntFM ${date}`].length} of 100 characters`);
});

test("the complete name has a maximum length", async ({ page }) => {
  await states.editing(page);
  await page.locator("#show").fill("x".repeat(91));
  await expect(page.locator("#name-count")).toHaveText("112 of 100 characters");
  await page.locator("#to-review").click();
  await expect(page.locator("#show-error")).toHaveText("Error: The name has 112 characters. Shorten it to 100.");
  await expect(page.locator('#error-summary a[href="#show"]')).toHaveText("The name has 112 characters. Shorten it to 100.");
  await page.locator("#show").fill("x".repeat(79));
  await check(page);
});

for (const width of [1440, 375]) {
  test.describe(`different name at ${width} px`, () => {
    test.use({ viewport: { width, height: 800 } });

    test("is typed, checked, uploaded and shown", async ({ page }) => {
      await states.editing(page);
      await expect(page.locator("#name-preview")).toHaveText(STANDARD);
      await openPanel(page, "name");
      await expect(page.locator("#name-title")).toBeFocused();
      await expect(page.locator("#custom-name")).toBeHidden();
      await page.locator("#custom-name-on").check();
      await expect(page.locator("#custom-name")).toHaveValue(STANDARD);
      await expect(page.locator("#custom-name-count")).toHaveText(`${STANDARD.length} of 100 characters`);
      await page.locator("#custom-name").fill("y".repeat(101));
      await closePanel(page);
      await expect(page.locator("#open-name")).toBeFocused();
      await page.locator("#to-review").click();
      await page.locator('#error-summary a[href="#custom-name"]').click();
      await expect(page.locator("#custom-name")).toBeFocused();
      await expect(page.locator("#custom-name-error")).toHaveText("Error: The name has 101 characters. Shorten it to 100.");
      await page.locator("#custom-name").fill("New Year Marathon, part 1");
      await closePanel(page);
      await expect(page.locator("#name-preview")).toHaveText("New Year Marathon, part 1");
      await expect(page.locator("#name-summary")).toHaveText("Different name in use");

      await check(page);
      await expect(page.locator("#review div").first()).toContainText("New Year Marathon, part 1");
      await expect(page.locator("#review")).toContainText(`${SHOW}, 2026-12-21`);
      await page.locator('#review button[data-target="custom-name"]').click();
      await expect(page.locator("#custom-name")).toBeFocused();
      await check(page);
      await page.locator("#upload").click();
      await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 30_000 });
      await expect(page.locator("#progress-name")).toHaveText("New Year Marathon, part 1");
      await checkStatus(page);
      await expectState(page, "Published");
      await expect(page.locator("#show-title")).toHaveText("New Year Marathon, part 1");
      await expect(page.locator("#uploads-list .name")).toHaveText("New Year Marathon, part 1");

      // Back to the standard name in a correction.
      await page.locator("#show-view .edit").click();
      await openPanel(page, "name");
      await expect(page.locator("#custom-name-on")).toBeChecked();
      await expect(page.locator("#custom-name")).toHaveValue("New Year Marathon, part 1");
      await page.locator("#custom-name-on").uncheck();
      await closePanel(page);
      await page.locator("#send-correction").click();
      await expect(page.locator("#show-view .job")).toBeVisible();
      await page.locator("#show-view .refresh").click();
      await expect(page.locator("#show-title")).toHaveText(STANDARD);
    });
  });
}

test("without the tick the standard name returns and the typed name is kept", async ({ page }) => {
  await states.editing(page);
  await openPanel(page, "name");
  await page.locator("#custom-name-on").check();
  await page.locator("#custom-name").fill("Special");
  const draftName = () => page.evaluate(() => JSON.parse(localStorage.getItem("chunt-upload:draft")).name);
  expect(await draftName()).toBe("Special");
  await page.locator("#custom-name-on").uncheck();
  await expect(page.locator("#custom-name")).toBeHidden();
  await expect(page.locator("#name-preview")).toHaveText(STANDARD);
  expect(await draftName()).toBeNull();
  await page.reload();
  await openPanel(page, "name");
  await expect(page.locator("#custom-name-on")).not.toBeChecked();
  await page.locator("#custom-name-on").check();
  await expect(page.locator("#custom-name")).toHaveValue("Special");
});

// ---------- Back button ----------

for (const width of [1440, 375]) {
  test.describe(`Back button at ${width} px`, () => {
    test.use({ viewport: { width, height: 800 } });

    test("leads through panel, check view, entries and list without changing the address", async ({ page }) => {
      const same = () => expect(page).toHaveURL(address("?demo="));
      await openWithShows(page);
      await entry(page, PUBLISHED).click();
      await expect(page.locator("#show-title")).toBeFocused();
      await same();
      if (width < 1000) await page.locator("#go-back").click();
      await page.locator("#new-upload").click();
      await chooseFile(page);
      await fillDetails(page);
      await openPanel(page, "sound");
      await same();
      await page.goBack();
      await expect(page.locator("#step-edit")).toBeHidden();
      await expect(page.locator("#open-sound")).toBeFocused();
      await same();
      await page.goForward();
      await expect(page.locator("#edit-title")).toBeFocused();
      await closePanel(page);
      await check(page);
      await same();

      await page.goBack();
      await expect(page.locator("#form-title")).toBeFocused();
      await expect(page.locator("#show")).toHaveValue(SHOW);
      // The closed panel leaves no extra step.
      await page.goBack();
      if (width < 1000) {
        await expect(page.locator("#uploads-title")).toBeFocused();
        await page.goBack();
      }
      await expect(page.locator("#show-title")).toBeFocused();
      await expect(entry(page, PUBLISHED)).toHaveAttribute("aria-current", "true");
      await same();
      await page.goBack();
      await expect(page.locator("#uploads-title")).toBeFocused();
      if (width < 1000) await expect(page.locator("#detail")).toBeHidden();
      await same();
    });

    test("leads to the list after an upload has started, never into its form", async ({ page }) => {
      await openPage(page, "?demo=fail-part");
      await entry(page, "draft").click();
      await chooseFile(page);
      await fillDetails(page);
      await openPanel(page, "sound");
      await pressUpload(page);
      await expect(page.locator("#progress-title")).toBeFocused();
      await page.goBack();
      await expect(page.locator("#uploads-title")).toBeFocused();
      await expect(entry(page, "draft")).toContainText("Uploading,");
      for (const id of ["#step-file", "#step-details", "#review-box"]) await expect(page.locator(id)).toBeHidden();
      await expect(page).toHaveURL(address("?demo=fail-part"));
      await entry(page, "draft").click();
      await expect(page.locator("#progress-title")).toBeFocused();
      await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 20_000 });
      await page.goBack();
      await expect(page.locator("#uploads-title")).toBeFocused();
      for (const id of ["#step-file", "#step-details", "#review-box"]) await expect(page.locator(id)).toBeHidden();
    });
  });
}

// ---------- Upload in the list ----------

test("the draft entry shows the progress and becomes a normal entry", async ({ page }) => {
  await openPage(page, "?demo=");
  await chooseFile(page);
  await expect(entry(page, "draft")).toContainText("Draft");
  await fillDetails(page);
  await page.evaluate(() => {
    window.words = [];
    window.said = [];
    const watch = (selector, list) => new MutationObserver(() => {
      const text = document.querySelector(selector).textContent;
      if (text && list.at(-1) !== text) list.push(text);
    }).observe(document.querySelector(selector), { subtree: true, childList: true, characterData: true });
    watch("#uploads-list .word", window.words);
    watch("#live", window.said);
  });
  await pressUpload(page);
  await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 20_000 });
  const { words, said } = await page.evaluate(() => ({ words: window.words, said: window.said }));
  expect(words.filter((word) => /^Uploading, \d+ percent$/.test(word)).length).toBeGreaterThan(3);
  expect(words.at(-1)).toBe("Waiting");
  const percents = said.filter((text) => text.includes("percent"));
  expect(percents.length).toBeGreaterThan(2);
  for (const text of percents) expect(text).toMatch(/^\d*0 percent uploaded$/);

  await expect(entry(page, "draft")).toHaveCount(0);
  await expect(page.locator("#uploads-list li")).toHaveCount(1);
  await expect(page.locator("#uploads-list .entry")).toHaveAttribute("aria-current", "true");
  await expect(page.locator("#new-upload")).toBeVisible();
  await page.locator("#new-upload").click();
  await expect(page.locator("#show")).toHaveValue("");
  await expect(page.locator("#file-info")).toHaveText("");
});

test("another show can be selected while an upload runs", async ({ page }) => {
  await openWithShows(page, "?demo=");
  await page.locator("#new-upload").click();
  await chooseFile(page);
  await fillDetails(page);
  await pressUpload(page);
  await entry(page, PUBLISHED).click();
  await expect(page.locator("#show-title")).toBeFocused();
  await page.locator("#show-view .edit").click();
  await expect(page.locator("#error-summary")).toContainText("An upload is running");
  await expect(page.locator("#uploads-list li")).toHaveCount(4);
  await expect(page.locator("#uploads-list .word").first()).toHaveText("Waiting", { timeout: 20_000 });
  await expect(page.locator("#show-title")).toHaveText(`${SHOW} @ ChuntFM 2026-12-21`);
  await expect(entry(page, PUBLISHED)).toHaveAttribute("aria-current", "true");
});

test("an unfinished upload continues after a reload", async ({ page }) => {
  page.on("dialog", (dialog) => dialog.accept());
  await openPage(page, "?demo=");
  await chooseFile(page, longWav());
  await fillDetails(page);
  await pressUpload(page);
  await expect(page.locator("#progress")).not.toHaveAttribute("value", "0");
  const before = await page.locator("#progress").evaluate((el) => el.value);
  await page.reload();
  await expect(page.locator("#pending-note")).toContainText("Select the same file again (3-hours.wav)");
  await page.locator("#file").setInputFiles(longWav());
  await expect(page.locator("#progress-title")).toBeFocused();
  await expect.poll(() => page.locator("#progress").evaluate((el) => el.value)).toBeGreaterThanOrEqual(before);
  await expect(entry(page, "draft")).toContainText("Uploading,");
  await expect(page.locator("#progress-name")).toHaveText(`${SHOW} @ ChuntFM 2026-12-21`);
});

test("an upload that stops in the background gives its reason when the draft is opened", async ({ page }) => {
  await openWithShows(page, "?demo=");
  await page.locator("#new-upload").click();
  await chooseFile(page, longWav());
  await fillDetails(page);
  await pressUpload(page);
  await expect(page.locator("#progress-text")).toContainText(/[1-9]\d* percent/);
  await entry(page, PUBLISHED).click();
  // The server forgets the upload.
  await page.evaluate(() => localStorage.removeItem(`chunt-upload-demo:${JSON.parse(localStorage.getItem("chunt-upload:pending")).id}`));
  await expect(entry(page, "draft")).toContainText("Draft");
  await expect(live(page)).toContainText("The upload stopped.");
  await expect(page.locator("#show-title")).toBeVisible();
  await expect(page.locator("#error-summary")).toBeHidden();
  await entry(page, "draft").click();
  await expect(page.locator("#error-summary")).toBeFocused();
  await expect(page.locator("#error-summary")).toContainText("no longer exists on the server");
  await expect(page.locator("#show")).toHaveValue(SHOW);
  await pressUpload(page);
  await expect(page.locator("#progress-title")).toBeFocused();
});

test("a file that the browser cannot play is uploaded without sound settings", async ({ page }) => {
  await openPage(page);
  await page.locator("#file").setInputFiles({ name: "show.mp3", mimeType: "audio/mpeg", buffer: Buffer.from("no sound") });
  await expect(page.locator("#file-info")).toContainText("cannot play this file");
  await expect(page.locator("#open-sound")).toBeDisabled();
  await fillDetails(page);
  await pressUpload(page);
  await expect(page.locator("#progress-title")).toHaveText("Upload complete");
});

test("a browser that blocks storage can still upload", async ({ page }) => {
  await page.addInitScript(() => {
    const { setItem } = Storage.prototype;
    Storage.prototype.setItem = function (name, value) {
      if (name.startsWith("chunt-upload:")) throw new DOMException("blocked", "QuotaExceededError");
      setItem.call(this, name, value);
    };
  });
  await openPage(page);
  await upload(page);
  await expect(page.locator("#uploads-list .entry")).toContainText(SHOW);
  await page.locator("#uploads-list .entry").click();
  await expect(page.locator("#show-title")).toBeFocused();
});

test("a reload keeps the view and the address", async ({ page }) => {
  await openWithShows(page);
  await entry(page, FAILED).click();
  await page.reload();
  await expect(page.locator("#show-title")).toHaveText("Tape Loops & Tea @ ChuntFM 2026-12-11");
  await expect(page).toHaveURL(address("?demo="));
  await page.goBack();
  await expect(page.locator("#uploads-title")).toBeFocused();
});

// ---------- Steps ----------

test("the three steps follow the real status", async ({ page }) => {
  const steps = (box) => page.locator(`${box} .steps li:visible`);
  const expectSteps = async (box, texts, now) => {
    await expect(steps(box)).toHaveText(texts);
    await expect(page.locator(`${box} .steps [aria-current="step"]`)).toHaveText(texts[now]);
  };
  await states.uploading(page);
  await expectSteps("#progress-box", ["Upload Now", "Processing Next", "Published Next"], 0);
  await expect(page.locator("#done-note")).toBeHidden();
  await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 60_000 });
  await expectSteps("#progress-box", ["Upload Done", "Processing Now", "Published Next"], 1);
  await expect(page.locator("#done-note")).toContainText("You can close this page.");
  await selectEntry(page, await page.locator("#uploads-list li").first().getAttribute("data-id"));
  await expectSteps("#show-view", ["Upload Done", "Processing Now", "Published Next"], 1);
  await expect(page.locator("#show-view .note")).toContainText("You can close this page.");
});

test("a published and a failed show have no steps, and a failed show can only be deleted", async ({ page }) => {
  await states.failed(page);
  await expect(page.locator("#show-view .reason")).toBeVisible();
  await expect(page.locator("#show-view .steps")).toBeHidden();
  await expect(page.locator("#show-view button:visible")).toHaveText(["Delete show"]);
  await selectEntry(page, PUBLISHED);
  await expect(page.locator("#show-view .steps")).toBeHidden();
});

// ---------- Corrections and links ----------

test("a correction with a new cover is sent and shown", async ({ page }) => {
  await openWithShows(page, "?demo=fast");
  await selectEntry(page, PUBLISHED);
  await page.locator("#show-view .edit").click();
  await page.locator("#cover").setInputFiles(cover);
  await page.locator("#description").fill("Corrected text.");
  await page.locator("#send-correction").click();
  await expect(page.locator("#show-title")).toBeFocused();
  await expect(page.locator("#show-view .job")).toHaveText("Changes sent. You can edit again when they are published. This can take about an hour.");
  await expect(live(page)).toHaveText("Changes sent. You can edit again when they are published. This can take about an hour.");
  await page.locator("#show-view .refresh").click();
  await expect(page.locator("#show-view .job")).toHaveText("Your changes were published.");
  await expect(page.locator("#show-details")).toContainText("Corrected text.");
  await expect(page.locator("#show-title")).toBeFocused();
});

test("the edit link is copied from the result and from the show", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await openPage(page);
  await upload(page);
  const id = await page.locator("#uploads-list li").getAttribute("data-id");
  for (const [button, message] of [["#done-copy", "#done-message"], ["#show-view .copy-link", "#show-view .message"]]) {
    if (button !== "#done-copy") await selectEntry(page, id);
    await page.evaluate(() => navigator.clipboard.writeText(""));
    await page.locator(button).click();
    await expect(page.locator(message)).toHaveText("Edit link copied. Save it in a private place.");
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(`${ORIGIN}/#${KEY}/${id}`);
  }
});

test("fixed texts and the artwork link", async ({ page }) => {
  await states.editing(page);
  await expect(page.locator("footer")).toHaveText("Problems? Discuss here: mail@chunt.org");
  await expect(page.locator("footer a")).toHaveAttribute("href", "mailto:mail@chunt.org");
  const artwork = page.locator("#artwork-link");
  await expect(artwork).toHaveAttribute("href", "https://tag.chunt.org/artwork-generator");
  await expect(artwork).toHaveAttribute("target", "_blank");
  await expect(artwork).toHaveAttribute("rel", "noreferrer noopener");
  await expect(artwork).toContainText("new tab");
});

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false });
  test("a notice says what to do", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator("noscript p")).toBeVisible();
    await expect(page.locator("noscript p")).toHaveText(
      "This page needs JavaScript. Please switch it on in your browser. Problems? Discuss here: mail@chunt.org");
  });
});
