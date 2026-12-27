// What the station decides about a show, and what became of it on Mixcloud and in the restream.
import { expect, test } from "@playwright/test";
import {
  checkStatus, confirmDelete, entry, expectState, KEY, openPage, openPanel, openWithServer, openWithShows, OTHER_KEY,
  PROCESSING, PUBLISHED, refuse, selectEntry, SHOW, states, upload
} from "./helpers.js";

const ID = "d".repeat(32);
const NAME = `${SHOW} @ ChuntFM 2026-12-21`;
const live = (page) => page.locator("#live");
const reason = (page) => page.locator("#show-view .reason");
const controls = (page) => page.locator("#show-view :is(button, a):visible");
const checkNow = (page) => page.locator("#show-view .refresh").click();
const details = { show: SHOW, date: "2026-12-21", name: null, description: "", tags: [], tracklist: [] };
const show = (changes = {}) => ({
  id: ID, state: "published", name: NAME, url: "https://example.org/show", places: ["mixcloud", "archive"], notice: null, reason: null, correction: null, details, ...changes
});

async function requestDeletion(page, places) {
  await selectEntry(page, PUBLISHED);
  await openPanel(page, "delete");
  await confirmDelete(page, places);
  await page.locator("#delete-send").click();
}

for (const [query, text] of [
  ["refuse-deletion", "The station did not approve the deletion. Reason: The show is part of a series."],
  ["fail-deletion", "The deletion did not work. Reason: Mixcloud did not answer."]
]) {
  test(`the show is published again with a reason: ${query}`, async ({ page }) => {
    await openWithShows(page, `?demo=${query},fast`);
    await requestDeletion(page);
    await expectState(page, "Deletion requested");
    await checkNow(page);
    await expectState(page, "Published");
    await expect(reason(page)).toHaveText(text);
    await expect(live(page)).toContainText(text);
    await expect(controls(page)).toHaveText(["Open show (new tab)", "Edit details", "Copy edit link", "Delete show"]);
  });
}

test("without the archive of this system, the page offers and mentions only Mixcloud", async ({ page }) => {
  await openWithShows(page, "?demo=no-archive,fast", { places: ["mixcloud"] });
  await expect(entry(page, PUBLISHED)).toContainText("Published");
  await selectEntry(page, PUBLISHED);
  await openPanel(page, "delete");
  await expect(page.locator("#delete-places input:visible")).toHaveCount(1);
  await expect(page.locator("#delete-restream")).toHaveText("The station takes care of the copy in the restream.");
  await confirmDelete(page, ["mixcloud"]);
  await page.locator("#delete-send").click();
  await expect(reason(page)).toHaveText("Deletion requested for Mixcloud. The station has to approve it. Nothing is removed before that.");
  await checkNow(page);
  await expectState(page, "Deleted");
  await expect(page.locator("#detail")).not.toContainText("restream", { useInnerText: true });
});

test("a show that Mixcloud refuses is only in the restream", async ({ page }) => {
  await openPage(page, "?demo=mixcloud-refuses,fast");
  await upload(page);
  await checkStatus(page);
  await expectState(page, "Not on Mixcloud");
  await expect(reason(page)).toHaveText("Mixcloud did not accept this show: This audio is already on Mixcloud. It is in the station's restream.");
  await expect(controls(page)).toHaveText(["Delete show"]);
  await openPanel(page, "delete");
  await expect(page.locator("#delete-archive")).toBeVisible();
  await expect(page.locator("#delete-mixcloud")).toBeHidden();
});

test("a show that needs approval waits for the station", async ({ page }) => {
  await openPage(page, "?demo=needs-approval,");
  await upload(page);
  const sentence = "The station has to approve this show before it is published.";
  await expect(page.locator("#done-note")).toContainText(sentence);
  await expect(page.locator("#progress-box .steps")).toContainText("Approval Now");
  await expect(live(page)).toContainText(sentence);
  await page.locator("#uploads-list .entry").click();
  await expectState(page, "Waiting for approval");
  await expect(page.locator("#show-view .note")).toContainText(sentence);
  await page.waitForTimeout(4000);
  await checkNow(page);
  await expectState(page, "Waiting");
  await expect(page.locator("#show-view .steps li:visible")).toHaveText(["Upload Done", "Processing Now", "Published Next"]);
});

test("a show can be withdrawn while it waits for approval", async ({ page }) => {
  await openPage(page, "?demo=needs-approval,");
  await upload(page);
  await page.locator("#uploads-list .entry").click();
  await openPanel(page, "delete");
  await expect(page.locator("#delete-title")).toHaveText("Withdraw upload");
  await expect(page.locator("#delete-text")).toHaveText("The show will not be published.");
  await confirmDelete(page, []);
  await page.locator("#delete-send").click();
  await expectState(page, "Withdrawing");
});

test("a show that the station refuses is not published", async ({ page }) => {
  await openPage(page, "?demo=refuse-show,fast");
  await upload(page);
  await checkStatus(page);
  await expectState(page, "Not published");
  await expect(reason(page)).toHaveText("The station did not approve this show. Reason: The recording is too quiet.");
  await expect(controls(page)).toHaveText(["Delete show"]);
});

test("a show that got through is published although it was withdrawn", async ({ page }) => {
  await openWithShows(page, "?demo=withdraw-late");
  await selectEntry(page, PROCESSING);
  await openPanel(page, "delete");
  await confirmDelete(page, []);
  await page.locator("#delete-send").click();
  await expectState(page, "Withdrawing");
  await page.waitForTimeout(4000);
  await checkNow(page);
  await expectState(page, "Published");
  await expect(reason(page)).toHaveText("The show was already published when you withdrew it.");
  await expect(live(page)).toContainText("The show was already published when you withdrew it.");
  await expect(page.locator("#open-delete")).toHaveText("Delete show");
});

const AGAIN = "You can upload it again.";
for (const [what, changes, word, text, config] of [
  ["in the restream", { places: ["archive"] }, "Not on Mixcloud", `This show was removed on Mixcloud, but it is still in the station's restream. ${AGAIN}`],
  ["nowhere", { state: "deleted", places: [] }, "Deleted", `This show was removed on Mixcloud, and it is not in the station's restream. ${AGAIN}`],
  ["chosen for Mixcloud only", { state: "deleted", places: [], targets: ["mixcloud"] }, "Deleted", `This show was removed on Mixcloud, and it is not in the station's restream. ${AGAIN}`],
  ["archive not managed", { state: "deleted", places: [] }, "Deleted", `This show was removed on Mixcloud. ${AGAIN}`, { manages_archive: false }]
]) {
  test(`a show that was removed on Mixcloud says so: ${what}`, async ({ page }) => {
    await openWithServer(page, () => show({ url: null, notice: "mixcloud_gone", ...changes }), { config, uploads: [{ id: ID, name: NAME, state: "published" }] });
    await selectEntry(page, ID);
    await expectState(page, word);
    await expect(reason(page)).toHaveText(text);
    await expect(page.locator("#show-view .edit")).toBeHidden();
    await expect(page.locator("#show-view .show-link")).toBeHidden();
    await expect(page.locator("#open-delete")).toBeVisible({ visible: word !== "Deleted" });
  });
}

test("the demo has a show that was removed on Mixcloud", async ({ page }) => {
  await states["removed on Mixcloud"](page);
  await expect(reason(page)).toHaveText(`This show was removed on Mixcloud, but it is still in the station's restream. ${AGAIN}`);
});

// ---------- Corrections ----------

test("a show cannot be edited while a correction waits", async ({ page }) => {
  await openWithShows(page, "?demo=correction-waits");
  await selectEntry(page, PUBLISHED);
  await page.locator("#show-view .edit").click();
  await page.locator("#description").fill("New words.");
  await page.locator("#send-correction").click();
  const text = "Changes sent. You can edit again when they are published. This can take about an hour.";
  await expect(page.locator("#show-view .job")).toHaveText(text);
  await expect(live(page)).toHaveText(text);
  await expect(page.locator("#show-view .edit")).toBeHidden();
  await checkNow(page);
  await expect(live(page)).toContainText("Still published.");
  await expect(page.locator("#show-view .edit")).toBeHidden();
  await page.reload();
  await expect(page.locator("#show-view .edit")).toBeHidden();
  await expect(page.locator("#show-view .job")).toHaveText(text);
});

test("a correction that failed gives its reason", async ({ page }) => {
  await openWithShows(page, "?demo=failed,fast");
  await selectEntry(page, PUBLISHED);
  await page.locator("#show-view .edit").click();
  await page.locator("#send-correction").click();
  await checkNow(page);
  await expect(page.locator("#show-view .job")).toContainText("Your changes were not published. Reason: The audio file could not be read.");
  await expect(live(page)).toContainText("Your changes were not published.");
  await expect(page.locator("#show-view .edit")).toBeVisible();
});

test("a correction of a show that is gone on Mixcloud says so", async ({ page }) => {
  await openWithShows(page, "?demo=gone,fast");
  await selectEntry(page, PUBLISHED);
  await page.locator("#show-view .edit").click();
  await page.locator("#send-correction").click();
  await checkNow(page);
  await expectState(page, "Not on Mixcloud");
  await expect(reason(page)).toHaveText("This show is no longer on Mixcloud.");
  await expect(live(page)).toContainText("Your changes were not published. This show is no longer on Mixcloud.");
  await expect(page.locator("#show-view .edit")).toBeHidden();
});

for (const [error, text] of [
  [refuse(409, "correction_waiting"), "Changes to this show are still waiting. You can edit it again when they are published."],
  [refuse(410, "gone"), "This show is not on Mixcloud, so it cannot be edited."],
  [refuse(429, "limit_reached", "The limit of corrections for today is reached."), "The limit of corrections for today is reached. Write to mail@chunt.org if you need help."]
]) {
  test(`a refused correction is explained: ${error.error}`, async ({ page }) => {
    await openWithServer(page, (request) => (request.method() === "GET" ? show() : error), { uploads: [{ id: ID, name: NAME, state: "published" }] });
    await selectEntry(page, ID);
    await page.locator("#show-view .edit").click();
    await page.locator("#description").fill("New words.");
    await page.locator("#send-correction").click();
    await expect(page.locator("#error-summary")).toBeFocused();
    await expect(page.locator("#error-summary")).toContainText(text);
    await expect(page.locator("#description")).toHaveValue("New words.");
  });
}

test("a correction from another device is seen before editing starts", async ({ page }) => {
  let correction = null;
  await openWithServer(page, () => show({ correction }), { uploads: [{ id: ID, name: NAME, state: "published" }] });
  await selectEntry(page, ID);
  await expect(page.locator("#show-details")).toBeVisible();
  correction = { id: "e".repeat(32), state: "waiting", reason: null, notice: null };
  await page.locator("#show-view .edit").click();
  await expect(page.locator("#error-summary")).toContainText("Changes to this show are still waiting.");
  await expect(page.locator("#show-view .edit")).toBeHidden();
});

test("a deletion of a show that is gone on Mixcloud says so", async ({ page }) => {
  let places = ["mixcloud", "archive"];
  await openWithServer(page, (request) => {
    if (request.method() === "GET") return show({ places, notice: places.length === 1 ? "gone" : null });
    places = ["archive"];
    return refuse(410, "gone");
  }, { uploads: [{ id: ID, name: NAME, state: "published" }] });
  await selectEntry(page, ID);
  await openPanel(page, "delete");
  await confirmDelete(page, ["mixcloud"]);
  await page.locator("#delete-send").click();
  await expect(page.locator("#step-delete")).toBeHidden();
  await expect(page.locator("#show-title")).toBeFocused();
  await expect(live(page)).toContainText("This show is no longer on Mixcloud.");
  await expectState(page, "Not on Mixcloud");
});

// ---------- Links and settings ----------

test("the top bar names the owner of the link", async ({ page }) => {
  await openWithServer(page, () => show(), { config: { host: "<b>A very long name of a host</b> ".repeat(8) } });
  await expect(page.locator("#host-name")).toContainText("Link for: <b>A very long name of a host</b>");
  await expect(page.locator("#host-name b")).toHaveCount(0);
  for (const width of [1440, 768, 375, 320]) {
    await page.setViewportSize({ width, height: 800 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
    const [logo, name] = await Promise.all(["#logo-egg", "#host-name"].map((selector) => page.locator(selector).boundingBox()));
    expect(logo.x + logo.width).toBeLessThanOrEqual(width);
    expect(name.height).toBeLessThan(30);
  }
});

test("an edit link offers the deletion of its show", async ({ page }) => {
  await openPage(page, "?demo=fast");
  await upload(page);
  const id = await checkStatus(page);
  await page.evaluate(() => { for (const name of ["key", "uploads"]) localStorage.removeItem(`chunt-upload:${name}`); });
  await page.goto("about:blank");
  await openPage(page, "?demo=fast", `#${OTHER_KEY}/${id}`);
  await expect(page.locator("#correction-title")).toBeVisible();
  await page.locator("#cancel-correction").click();
  await page.locator("#open-delete").click();
  await confirmDelete(page);
  await page.locator("#delete-send").click();
  await expectState(page, "Deletion requested");
});

test("an edit link that is no longer valid leads to the own list with a notice", async ({ page }) => {
  await page.addInitScript((key) => localStorage.setItem("chunt-upload:key", JSON.stringify(key)), KEY);
  await openWithServer(page, (request) => (request.headers()["x-upload-key"] === KEY ? show() : refuse(401, "invalid_key")), {
    uploads: [{ id: ID, name: NAME, state: "published" }], hash: `#${OTHER_KEY}/${"f".repeat(32)}`
  });
  await expect(page.locator("#link-note")).toHaveText("This edit link is no longer valid.");
  await expect(live(page)).toHaveText("This edit link is no longer valid.");
  await expect(page.locator("#view-nokey")).toBeHidden();
  await expect(page.locator("#uploads-list li")).toHaveCount(1);
  await expect(entry(page, ID)).toContainText("Published");
  await expect(page.locator("#host-name")).toHaveText("Link for: Pola");
  await entry(page, ID).click();
  await expect(page.locator("#show-details")).toBeVisible();
});
