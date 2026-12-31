// Where a show goes: the choice in the form, its way to the server, and what a published show says about it.
import { expect, test } from "@playwright/test";
import {
  check, checkStatus, chooseFile, closePanel, confirmDelete, entry, expectState, fillDetails, KEY, openPage, openPanel, openWithServer,
  openWithShows, pressUpload, PUBLISHED, refuse, selectEntry, shortWav, SHOW, states, upload
} from "./helpers.js";

const ID = "d".repeat(32);
const NAME = `${SHOW} @ ChuntFM 2026-12-21`;
const BOTH = ["mixcloud", "archive"];
const NOTE = "You cannot change this after the upload. Later you can only delete the show from the places you chose.";
const FINAL = "After the upload you cannot change where the show goes, only delete it.";
const HINT = "Jingles and tagged hosts exist only on Mixcloud. These fields are hidden and not sent.";
const ERROR = "Choose Mixcloud, the station's restream, or both.";
const ONLY_MIXCLOUD = "The show is not in the station's restream, as you chose.";
const ONLY_RESTREAM = "The show is in the station's restream and not on Mixcloud, as you chose.";
const group = (page) => page.getByRole("group", { name: "Where should the show go?" });
const box = (page, place) => page.locator(`#target-${place}`);
const row = (page, name) => page.locator("#review > div", { has: page.locator("dt", { hasText: name }) });
const reason = (page) => page.locator("#show-view .reason");
const controls = (page) => page.locator("#show-view :is(button, a):visible");
const stored = (page, name) => page.evaluate((n) => JSON.parse(localStorage.getItem(`chunt-upload:${n}`)), name);

async function choose(page, targets) {
  for (const place of BOTH) await box(page, place).setChecked(targets.includes(place));
}

// A server that takes one upload. sent collects the body of its start.
async function openEmptyServer(page, sent, { answer = { id: ID }, ...config } = {}) {
  let size = 0;
  await openWithServer(page, (request, path) => {
    if (path.startsWith("/api/jingles/")) return refuse(404, "not_found");
    if (request.method() === "POST" && path === "/api/uploads") {
      sent.push(request.postDataJSON());
      return answer;
    }
    if (request.method() === "PUT") return { size: (size = sent[0].size) };
    if (path.endsWith("/finish")) return { state: "waiting" };
    return { id: ID, state: "uploading", size, name: NAME, url: null, places: [], notice: null, reason: null, correction: null };
  }, { config: { jingles: ["ID"], ...config } });
}

test("the group has a legend, a note and two ticked boxes", async ({ page }) => {
  await states.editing(page);
  await expect(group(page)).toBeVisible();
  await expect(page.locator("#targets-note")).toHaveText(NOTE);
  for (const [place, name] of [["mixcloud", "Mixcloud"], ["archive", "The station's restream"]]) {
    await expect(box(page, place)).toBeChecked();
    await expect(box(page, place)).toHaveAccessibleName(name);
    await expect(box(page, place)).toHaveAccessibleDescription(NOTE);
  }
  await expect(page.locator("#targets-hint")).toBeHidden();
});

test("at least one place must be chosen", async ({ page }) => {
  await states["no place"](page);
  await expect(page.locator("#error-summary")).toBeFocused();
  await expect(page.locator("#error-summary li")).toHaveText([ERROR]);
  await expect(page.locator("#target-mixcloud-error")).toHaveText(`Error: ${ERROR}`);
  await expect(box(page, "mixcloud")).toHaveAttribute("aria-invalid", "true");
  for (const place of BOTH) await expect(box(page, place)).toHaveAccessibleDescription(new RegExp(ERROR));
  await page.locator("#error-summary a").click();
  await expect(box(page, "mixcloud")).toBeFocused();
  // Either box repairs it.
  await box(page, "archive").check();
  await expect(page.locator("#target-mixcloud-error")).toBeHidden();
  await expect(box(page, "mixcloud")).not.toHaveAttribute("aria-invalid");
  await check(page);
});

test("without Mixcloud, jingles and hosts are hidden and come back with it", async ({ page }) => {
  await states.editing(page);
  await page.locator("#hosts").fill("no name");
  await openPanel(page, "sound");
  await page.locator("#jingle-start").selectOption({ index: 1 });
  const jingle = await page.locator("#jingle-start").inputValue();
  await closePanel(page);
  await expect(page.locator("#edit-summary")).toHaveText("Jingle before the show");
  await box(page, "mixcloud").uncheck();
  await expect(page.locator("#targets-hint")).toHaveText(HINT);
  await expect(page.locator("#live")).toHaveText(HINT);
  await expect(page.locator("#hosts")).toBeHidden();
  await expect(page.locator("#edit-summary")).toHaveText("Cut (optional)");
  await openPanel(page, "sound");
  await expect(page.locator("#jingles")).toBeHidden();
  await page.locator("#start").fill("0:05");
  await page.locator("#preview-start").click();
  await expect(page.locator("#edit-message")).toHaveText("Playing the preview of the start.");
  await page.locator("#stop-all").click();
  await closePanel(page);
  await expect(page.locator("#edit-summary")).toHaveText("Cut to 0:55");
  // The wrong username is hidden, so it is no error.
  await check(page);
  for (const name of ["Jingles", "Hosts on Mixcloud"]) await expect(row(page, name)).toHaveCount(0);
  await page.locator("#go-form").click();
  await box(page, "mixcloud").check();
  await expect(page.locator("#targets-hint")).toBeHidden();
  await expect(page.locator("#hosts")).toHaveValue("no name");
  await expect(page.locator("#edit-summary")).toHaveText("Cut to 0:55, jingle before the show");
  await openPanel(page, "sound");
  await expect(page.locator("#jingle-start")).toHaveValue(jingle);
});

test("the check page shows the choice and leads back to it", async ({ page }) => {
  await states.editing(page);
  for (const [targets, text] of [[BOTH, "Mixcloud and restream"], [["mixcloud"], "Mixcloud only"], [["archive"], "Restream only"]]) {
    await choose(page, targets);
    await check(page);
    await expect(row(page, "Goes to").locator("dd").first()).toHaveText(text);
    await expect(page.locator("#review-targets")).toHaveText(FINAL);
    await expect(page.locator("#review-targets + .actions > #upload")).toHaveAccessibleDescription(FINAL);
    await page.getByRole("button", { name: "Change where the show goes", exact: true }).click();
    await expect(box(page, "mixcloud")).toBeFocused();
  }
});

test("the choice and the hidden values survive a reload", async ({ page }) => {
  await states.editing(page);
  await page.locator("#hosts").fill("anna");
  await openPanel(page, "sound");
  await page.locator("#jingle-end").selectOption({ index: 1 });
  const jingle = await page.locator("#jingle-end").inputValue();
  await closePanel(page);
  await box(page, "mixcloud").uncheck();
  expect(await stored(page, "draft")).toMatchObject({ targets: ["archive"], hosts: "anna", edit: { "jingle-end": jingle } });
  await page.reload();
  await expect(box(page, "mixcloud")).not.toBeChecked();
  await expect(box(page, "archive")).toBeChecked();
  await expect(page.locator("#targets-hint")).toBeVisible();
  await expect(page.locator("#hosts")).toBeHidden();
  await box(page, "mixcloud").check();
  await expect(page.locator("#hosts")).toHaveValue("anna");
  await expect(page.locator("#jingle-end")).toHaveValue(jingle);
});

test("a draft with nothing but a choice is kept, and one without a choice goes to both", async ({ page }) => {
  await page.addInitScript(() => {
    if (!localStorage.getItem("chunt-upload:draft")) {
      localStorage.setItem("chunt-upload:draft", JSON.stringify({ id: 1, open: true, edit: {}, corrections: {}, show: "Old draft" }));
    }
  });
  await openWithShows(page);
  await selectEntry(page, "draft");
  for (const place of BOTH) await expect(box(page, place)).toBeChecked();
  await page.locator("#show").fill("");
  await box(page, "archive").uncheck();
  await selectEntry(page, PUBLISHED);
  await page.reload();
  await expect(entry(page, "draft")).toBeVisible();
});

for (const [targets, hosts, jingle] of [[BOTH, ["anna"], "ID"], [["mixcloud"], ["anna"], "ID"], [["archive"], [], null]]) {
  test(`the server gets the choice: ${targets.join(" and ")}`, async ({ page }) => {
    const sent = [];
    await openEmptyServer(page, sent);
    await chooseFile(page);
    await fillDetails(page);
    await page.locator("#hosts").fill("anna");
    await openPanel(page, "sound");
    await page.locator("#jingle-start").selectOption("ID");
    await closePanel(page);
    await choose(page, targets);
    await pressUpload(page);
    await expect(page.locator("#progress-title")).toHaveText("Upload complete");
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ targets, hosts, edit: { jingle_start: jingle, jingle_end: null } });
    expect((await stored(page, "uploads"))[0].targets).toEqual(targets);
    // The next upload starts with both places.
    await page.locator("#new-upload").click();
    for (const place of BOTH) await expect(box(page, place)).toBeChecked();
  });
}

test("nothing is shown or sent while the archive is not managed", async ({ page }) => {
  const sent = [];
  await page.addInitScript(() => localStorage.setItem("chunt-upload:draft", JSON.stringify({
    id: 1, open: true, edit: { "jingle-start": "ID" }, corrections: {}, hosts: "anna", targets: ["archive"]
  })));
  await openEmptyServer(page, sent, { manages_archive: false });
  await chooseFile(page);
  await fillDetails(page);
  await expect(page.locator("#step-targets")).toBeHidden();
  await expect(page.locator("#hosts")).toBeVisible();
  await check(page);
  await expect(row(page, "Goes to")).toHaveCount(0);
  await expect(page.locator("#review-targets")).toBeHidden();
  await expect(row(page, "Jingles")).toContainText("Before the show: ID");
  await page.locator("#upload").click();
  await expect(page.locator("#progress-title")).toHaveText("Upload complete");
  expect(sent[0]).not.toHaveProperty("targets");
  expect(sent[0]).toMatchObject({ hosts: ["anna"], edit: { jingle_start: "ID" } });
});

test("a refusal of the server stands at the choice", async ({ page }) => {
  const text = "This choice is not possible at the moment. Select both places.";
  await openEmptyServer(page, [], { answer: { ...refuse(422, "validation", text), fields: { targets: text } } });
  await chooseFile(page);
  await fillDetails(page);
  await choose(page, ["mixcloud"]);
  await pressUpload(page);
  await expect(page.locator("#target-mixcloud-error")).toHaveText(`Error: ${text}`);
  await expect(page.locator('#error-summary a[href="#target-mixcloud"]')).toHaveText(text);
});

test("an unfinished upload continues with its choice", async ({ page }) => {
  await openPage(page, "?demo=fail-part");
  await chooseFile(page);
  await fillDetails(page);
  await choose(page, ["archive"]);
  await pressUpload(page);
  await expect(page.locator("#retry-now")).toBeVisible();
  page.on("dialog", (dialog) => dialog.accept());
  await page.reload();
  await expect(page.locator("#pending-note")).toBeVisible();
  await box(page, "mixcloud").check();
  await page.locator("#file").setInputFiles(shortWav());
  await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 30_000 });
  expect((await stored(page, "uploads"))[0].targets).toEqual(["archive"]);
});

// ---------- Published shows ----------

for (const [targets, text, buttons] of [
  [BOTH, "", ["Open show (new tab)", "Edit details", "Copy edit link", "Delete show"]],
  [["mixcloud"], ONLY_MIXCLOUD, ["Open show (new tab)", "Edit details", "Copy edit link", "Delete show"]],
  [["archive"], ONLY_RESTREAM, ["Copy edit link", "Delete show"]]
]) {
  test(`a show is published and deleted where the host wanted it: ${targets.join(" and ")}`, async ({ page }) => {
    await openPage(page);
    await chooseFile(page);
    await choose(page, targets);
    await upload(page);
    await expect(page.locator("#done-link-text")).toHaveText(targets.includes("mixcloud")
      ? "You can edit the details in every browser with your personal link. To delete this show in another browser, save its edit link. Keep it private."
      : "The details of a show that is not on Mixcloud cannot be edited. To delete this show in another browser, save its edit link. Keep it private.");
    const id = await checkStatus(page);
    await expectState(page, "Published");
    await expect(entry(page, id)).toContainText("Published");
    if (text) {
      await expect(reason(page)).toHaveText(text);
      await expect(page.locator("#live")).toContainText(`Published. ${text}`);
    } else await expect(reason(page)).toBeHidden();
    await expect(controls(page)).toHaveText(buttons);
    await expect(page.locator("#show-details dt", { hasText: "Hosts on Mixcloud" })).toHaveCount(targets.includes("mixcloud") ? 1 : 0);
    await openPanel(page, "delete");
    for (const place of BOTH) await expect(page.locator(`#delete-${place}`)).toBeVisible({ visible: targets.includes(place) });
    await confirmDelete(page, targets);
    await page.locator("#delete-send").click();
    await expectState(page, "Deletion requested");
    await page.locator("#show-view .refresh").click();
    await expectState(page, "Deleted");
  });
}

const show = (changes) => ({
  id: ID, state: "published", name: NAME, url: "https://example.org/show", places: BOTH, targets: BOTH, notice: null, reason: null, correction: null,
  details: { show: SHOW, date: "2026-12-21", name: null, description: "", tags: [], tracklist: [], hosts: [] }, hosts_tagged: [], ...changes
});
for (const [what, changes, word, text, config] of [
  ["meant for both, not in the archive", { places: ["mixcloud"] }, "On Mixcloud, not in the restream", ""],
  ["without the field", { places: ["mixcloud"], targets: undefined }, "On Mixcloud, not in the restream", ""],
  ["refused by Mixcloud", { places: ["archive"], url: null, notice: "mixcloud_refused", reason: "No" }, "Not on Mixcloud", "Mixcloud did not accept this show: No. It is in the station's restream."],
  ["Mixcloud only, deletion refused", { places: ["mixcloud"], targets: ["mixcloud"], notice: "deletion_refused" }, "Published", `The station did not approve the deletion. ${ONLY_MIXCLOUD}`],
  ["Mixcloud only, archive not managed", { places: ["mixcloud"], targets: ["mixcloud"] }, "Published", "", { manages_archive: false }],
  ["restream only, being deleted", { places: ["archive"], targets: ["archive"], url: null, state: "deleting" }, "Deleting", "The station approved the deletion. The show is being removed. This can take up to an hour. The restream changes the next night."],
  ["Mixcloud only, being deleted", { places: ["mixcloud"], targets: ["mixcloud"], state: "deleting" }, "Deleting", "The station approved the deletion. The show is being removed. This can take up to an hour."]
]) {
  test(`status of a show: ${what}`, async ({ page }) => {
    await openWithServer(page, () => show(changes), { config, listed: () => ({ uploads: [] }), uploads: [{ id: ID, name: NAME, state: "waiting" }] });
    await selectEntry(page, ID);
    await expectState(page, word);
    if (text) await expect(reason(page)).toHaveText(text);
    else await expect(reason(page)).toBeHidden();
  });
}

test("the edit link of a show for the restream only opens the show without an error", async ({ page }) => {
  await openWithServer(page, () => show({ places: ["archive"], targets: ["archive"], url: null }), { hash: `#${KEY}/${ID}` });
  await expectState(page, "Published");
  await expect(reason(page)).toHaveText(ONLY_RESTREAM);
  await expect(page.locator("#view-correction")).toBeHidden();
  await expect(page.locator("#error-summary")).toBeHidden();
  await expect(page.locator("#open-delete")).toBeVisible();
});

test("a correction does not offer the choice and leaves that of the draft alone", async ({ page }) => {
  await openWithShows(page, "?demo=fast");
  await page.locator("#new-upload").click();
  await page.locator("#show").fill("New show");
  await box(page, "mixcloud").uncheck();
  await selectEntry(page, PUBLISHED);
  await page.locator("#show-view .edit").click();
  await expect(page.locator("#view-correction")).toBeVisible();
  await expect(page.locator("#step-targets")).toBeHidden();
  await expect(page.locator("#hosts")).toBeVisible();
  await page.locator("#description").fill("New words.");
  await page.locator("#cancel-correction").click();
  await selectEntry(page, "draft");
  await expect(box(page, "mixcloud")).not.toBeChecked();
  await expect(page.locator("#hosts")).toBeHidden();
});

test("the withdrawal of a show for the restream only does not mention Mixcloud", async ({ page }) => {
  await openWithServer(page, () => show({ state: "processing", places: [], targets: ["archive"], url: null }), { uploads: [{ id: ID, name: NAME, state: "waiting" }] });
  await selectEntry(page, ID);
  await expectState(page, "Processing");
  await openPanel(page, "delete");
  await expect(page.locator("#delete-text")).toHaveText("The station tries to stop it. If the show is already in the restream, it stays published and you can delete it there.");
});
