// The list of shows from the server and how it is merged into the list of this browser.
import { createHash } from "node:crypto";
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { TAGS } from "./checks.js";
import {
  chooseFile, confirmDelete, entry, expectState, fillDetails, KEY, openPage, openPanel, openWithServer, openWithShows, OTHER_KEY,
  pressUpload, PUBLISHED, refuse, selectEntry
} from "./helpers.js";

const [NEW, MIDDLE, OLD, OTHER] = ["a", "b", "c", "d"].map((letter) => letter.repeat(32));
const handleOf = (id) => createHash("sha256").update(id).digest("hex");
// A show as the server answers for its ID, and as it is in the list
const show = (id, name, changes = {}) => ({
  id, state: "published", size: 1, name: `${name} @ ChuntFM 2026-12-21`, url: "https://example.org/show", places: ["mixcloud", "archive"],
  notice: null, reason: null, correction: null,
  details: { show: name, date: "2026-12-21", name: null, description: "", tags: [], tracklist: [] }, ...changes
});
const SHOWS = [show(NEW, "New show", { state: "waiting", url: null, places: [] }), show(MIDDLE, "<b>Middle</b> show"), show(OLD, "Old show")];
const listOf = (...shows) => ({ uploads: shows.map(({ id, ...rest }) => ({ handle: handleOf(id), ...rest })) });
const listedEntry = (page, id) => entry(page, handleOf(id));
const names = (page) => page.locator("#uploads-list .name");
const live = (page) => page.locator("#live");
const stored = (page, name) => page.evaluate((n) => JSON.parse(localStorage.getItem(`chunt-upload:${n}`)), name);
const statusOf = (_, path) => SHOWS.find(({ id }) => path.endsWith(id)) ??
  listOf(...SHOWS).uploads.find(({ handle }) => path.endsWith(handle)) ?? refuse(404, "not_found");
// An answer that is sent when release is called
function hold(answer) {
  let release;
  const wait = new Promise((resolve) => { release = resolve; });
  return { listed: () => wait.then(() => answer), release };
}

test("a new browser shows the shows of the personal link", async ({ page }) => {
  await openWithServer(page, statusOf, { listed: () => (listOf(...SHOWS)) });
  await expect(names(page)).toHaveText(["New upload", "New show", "<b>Middle</b> show", "Old show"]);
  await expect(page.locator("#uploads-list b")).toHaveCount(0);
  await expect(page.locator("#uploads-empty")).toBeHidden();
  await expect(listedEntry(page, NEW)).toContainText("Waiting");
  await listedEntry(page, OLD).click();
  await expectState(page, "Published");
  await expect(live(page)).toHaveText("Selected: Old show, 2026-12-21. Status: Published");
  await expect(page.locator("#show-view .edit")).toBeVisible();
  const { violations } = await new AxeBuilder({ page }).withTags(TAGS).analyze();
  expect(violations).toEqual([]);
});

test("known shows are updated, not duplicated, and new ones get their place", async ({ page }) => {
  await openWithServer(page, statusOf, {
    listed: () => (listOf(...SHOWS)),
    uploads: [{ id: OTHER, key: OTHER_KEY, name: "Other show @ ChuntFM 2026-12-21", state: "published" }, { id: MIDDLE, name: SHOWS[1].name, state: "processing" }]
  });
  await expect(names(page)).toHaveText(["New show", "Other show", "<b>Middle</b> show", "Old show"]);
  await expect(entry(page, MIDDLE)).toContainText("Published");
  await expect(live(page)).toHaveText("<b>Middle</b> show @ ChuntFM 2026-12-21: Published.");
  expect((await stored(page, "uploads")).find(({ id }) => id === OTHER).key).toBe(OTHER_KEY);
  await page.reload();
  await expect(names(page)).toHaveText(["New show", "Other show", "<b>Middle</b> show", "Old show"]);
});

for (const [name, answer] of [
  ["no connection", null], ["an error of the server", refuse(503, "unavailable")],
  ["no such request (404)", refuse(404, "not_found")], ["no such request (405)", refuse(405, "not_found")]
]) {
  test(`the stored list stays if the list cannot be loaded: ${name}`, async ({ page }) => {
    let asked = 0;
    const failures = [];
    page.on("pageerror", (error) => failures.push(error.message));
    await openWithServer(page, () => ({ ...SHOWS[1], state: "published" }), {
      listed: () => { asked += 1; return answer; }, uploads: [{ id: MIDDLE, name: SHOWS[1].name, state: "waiting" }]
    });
    // The single request for the open show still works.
    await expect(entry(page, MIDDLE)).toContainText("Published");
    expect(asked).toBe(1);
    await expect(page.locator("#uploads-list li")).toHaveCount(1);
    for (const id of ["error-summary", "unavailable", "link-note", "storage-note"]) await expect(page.locator(`#${id}`)).toBeHidden();
    await expect(live(page)).not.toContainText(/cannot|error|connection/i);
    expect(failures).toEqual([]);
  });
}

test("an edit link of another person does not load the list of that person", async ({ page }) => {
  const keys = [];
  await page.addInitScript((key) => localStorage.setItem("chunt-upload:key", JSON.stringify(key)), KEY);
  await openWithServer(page, (request, path) => (path.endsWith(OTHER) ? show(OTHER, "Other show") : statusOf(request, path)), {
    listed: (request) => {
      keys.push(request.headers()["x-upload-key"]);
      return listOf(...(keys.at(-1) === KEY ? SHOWS : [show("e".repeat(32), "Secret show")]));
    },
    hash: `#${OTHER_KEY}/${OTHER}`
  });
  await expect(page.locator("#correction-title")).toBeVisible();
  await expect(names(page)).toHaveText(["New show", "<b>Middle</b> show", "Old show", "Other show"]);
  expect(keys).toEqual([KEY]);
});

test("no list is loaded if only the key of the edit link is valid", async ({ page }) => {
  let asked = 0;
  await page.addInitScript((key) => localStorage.setItem("chunt-upload:key", JSON.stringify(key)), KEY);
  await openWithServer(page, () => show(OTHER, "Other show"), {
    config: (request, config) => (request.headers()["x-upload-key"] === KEY ? refuse(401, "invalid_key") : config),
    listed: () => { asked += 1; return listOf(...SHOWS); },
    hash: `#${OTHER_KEY}/${OTHER}`
  });
  await expect(page.locator("#correction-title")).toBeVisible();
  await page.waitForTimeout(300);
  await expect(names(page)).toHaveText(["Other show"]);
  expect(asked).toBe(0);
});

test("the list is loaded once the server can be reached again", async ({ page }) => {
  let isBack = false;
  await openWithServer(page, statusOf, {
    config: (_, config) => (isBack ? config : refuse(503, "unavailable")), listed: () => (listOf(...SHOWS))
  });
  await expect(page.locator("#uploads-list li")).toHaveCount(1);
  isBack = true;
  await selectEntry(page, "draft");
  await page.locator("#try-again").click();
  await expect(names(page)).toHaveText(["New upload", "New show", "<b>Middle</b> show", "Old show"]);
});

for (const state of ["uploading", "waiting"]) {
  test(`the list does not disturb a running upload that the server calls ${state}`, async ({ page }) => {
    const list = hold(listOf(show(OTHER, "Malearic Mondays", { state }), SHOWS[2]));
    let answerPart;
    await openWithServer(page, (request, path) => {
      if (path === "/api/uploads") return { id: OTHER };
      if (path.endsWith("/finish")) return { state: "waiting" };
      return { id: OTHER, state: "uploading", size: 0 };
    }, { listed: list.listed });
    await page.route("**/audio?**", (route) => { answerPart = () => route.fulfill({ json: { size: 1e9 } }); });
    await chooseFile(page);
    await fillDetails(page);
    await pressUpload(page);
    await expect.poll(() => Boolean(answerPart)).toBe(true);
    list.release();
    await expect(listedEntry(page, OLD)).toBeVisible();
    await expect(page.locator("#uploads-list li")).toHaveCount(2);
    await expect(entry(page, "draft")).toContainText("Uploading,");
    await expect(page.locator("#progress-title")).toBeFocused();
    await expect(page.locator("#progress-running")).toBeVisible();
    await answerPart();
    await expect(page.locator("#progress-title")).toHaveText("Upload complete");
    await expect(page.locator("#uploads-list li")).toHaveCount(2);
    await expect(entry(page, OTHER)).toContainText("Waiting");
  });
}

test("an unfinished upload of another browser is not listed", async ({ page }) => {
  await openWithServer(page, statusOf, { listed: () => listOf(show(OTHER, "Half a show", { state: "uploading" }), SHOWS[2]) });
  await expect(names(page)).toHaveText(["New upload", "Old show"]);
});

test("a late list does not replace what the host did in the meantime", async ({ page }) => {
  const list = hold(listOf(...SHOWS));
  let isAsked = false;
  // After the deletion was asked for, single requests fail, so that only the list could change the state.
  await openWithServer(page, (request, path) => {
    if (request.method() !== "POST") return isAsked ? refuse(503, "unavailable") : statusOf(request, path);
    isAsked = true;
    return { state: "requested" };
  }, {
    listed: list.listed, uploads: [{ id: MIDDLE, name: SHOWS[1].name, state: "published", places: ["mixcloud", "archive"] }]
  });
  await selectEntry(page, MIDDLE);
  await openPanel(page, "delete");
  await confirmDelete(page);
  await page.locator("#delete-send").click();
  await expectState(page, "Deletion requested");
  list.release();
  await expect(listedEntry(page, OLD)).toBeVisible();
  await expectState(page, "Deletion requested");
});

test("shows that are gone are not added, so a removed entry does not come back", async ({ page }) => {
  const gone = [show(MIDDLE, "Deleted show", { state: "deleted", places: [] }), show(OTHER, "Withdrawn show", { state: "withdrawn", places: [] }), show(NEW, "Gone show", { places: [] })];
  let lists = 0;
  await openWithServer(page, (_, path) => (path.endsWith(handleOf(OLD)) ? listOf(SHOWS[2]).uploads[0] : gone[0]), {
    listed: () => { lists += 1; return listOf(...gone, SHOWS[2]); }, uploads: [{ id: MIDDLE, name: gone[0].name, state: "deleting" }]
  });
  await expect(names(page)).toHaveText(["Deleted show", "Old show"]);
  await selectEntry(page, MIDDLE);
  await expectState(page, "Deleted");
  await page.locator("#forget-show").click();
  await expect(names(page)).toHaveText(["Old show"]);
  await page.reload();
  await expect.poll(() => lists).toBe(2);
  await page.waitForTimeout(300);
  await expect(names(page)).toHaveText(["Old show"]);
});

test("the demo lists its shows again after the list of the browser is lost", async ({ page }) => {
  await openWithShows(page);
  await selectEntry(page, PUBLISHED);
  await page.locator("#show-view .edit").click();
  await page.locator("#send-correction").click();
  await expect(page.locator("#show-view .job")).toContainText("Changes sent.");
  await page.evaluate(() => localStorage.setItem("chunt-upload:uploads", "[]"));
  await page.goto("about:blank");
  await openPage(page, "?demo=");
  await expect(page.locator("#uploads-list li:not([data-id=draft])")).toHaveCount(3);
  await selectEntry(page, handleOf(PUBLISHED));
  await expectState(page, "Published");
  await expect(page.locator("#open-delete")).toBeHidden();
});

const controls = (page) => page.locator("#show-view :is(button, a):visible");

test("a show without a known ID can be opened and edited, but not deleted", async ({ page }) => {
  const calls = [];
  const JOB = "f".repeat(32);
  await openWithServer(page, (request, path) => {
    if (request.method() === "GET") return statusOf(request, path);
    calls.push(path);
    return path.endsWith("/edit") ? { id: JOB } : { state: "waiting" };
  }, { listed: () => listOf(...SHOWS) });
  await listedEntry(page, NEW).click();
  await expectState(page, "Waiting");
  await expect(controls(page)).toHaveText(["Check status"]);
  await listedEntry(page, OLD).click();
  await expect(page.locator("#show-details")).toBeVisible();
  await expect(controls(page)).toHaveText(["Open show (new tab)", "Edit details"]);
  await page.locator("#show-view .edit").click();
  await page.locator("#description").fill("New words.");
  await page.locator("#send-correction").click();
  await expect(live(page)).toContainText("Changes sent.");
  expect(calls).toEqual([`/api/uploads/${handleOf(OLD)}/edit`, `/api/uploads/${JOB}/finish`]);
  expect(await page.evaluate(() => JSON.stringify(localStorage))).not.toContain(OLD);
});

test("a show whose ID this browser has keeps all controls after the list is merged", async ({ page }) => {
  await openWithServer(page, statusOf, { listed: () => listOf(...SHOWS), uploads: [{ id: OLD, name: SHOWS[2].name, state: "waiting" }] });
  await expect(names(page)).toHaveText(["New show", "<b>Middle</b> show", "Old show"]);
  await entry(page, OLD).click();
  await expect(controls(page)).toHaveText(["Open show (new tab)", "Edit details", "Copy edit link", "Delete show"]);
});

test("the edit link of a listed show adds its ID and the deletion, without a second entry", async ({ page }) => {
  await openWithServer(page, statusOf, { listed: () => listOf(...SHOWS) });
  await listedEntry(page, OLD).click();
  await page.locator("#show-view .edit").click();
  await page.locator("#description").fill("Unsent words.");
  await page.goto("about:blank");
  await openPage(page, "", `#${KEY}/${OLD}`);
  await expect(page.locator("#correction-title")).toBeVisible();
  await expect(page.locator("#description")).toHaveValue("Unsent words.");
  await page.locator("#cancel-correction").click();
  await expect(controls(page)).toHaveText(["Open show (new tab)", "Edit details", "Copy edit link", "Delete show"]);
  await expect(page.locator("#uploads-list .name", { hasText: "Old show" })).toHaveCount(1);
  await expect(listedEntry(page, OLD)).toHaveCount(0);
  await page.goto("about:blank");
  await openPage(page, "");
  await expect(names(page)).toHaveCount(3);
  await expect(entry(page, OLD)).toBeVisible();
});

// ---------- Several personal links in one browser ----------

const [BERT_KEY, RENEWED_KEY, BAD_KEY] = ["bert-key-0123456789abcdef", "renewed-key-0123456789abcdef", "wrong-key-0123456789abcdef"];
const BERT_SHOW = show("e".repeat(32), "Bert show");
const hostOf = (request) => ({ [KEY]: "Pola", [RENEWED_KEY]: "Pola", [BERT_KEY]: "Bert" })[request.headers()["x-upload-key"]];

// Pola has three shows and Bert one. The browser has the ID of one of Pola's shows, as after an upload.
async function openWithTwoHosts(page) {
  await page.addInitScript((list) => {
    if (localStorage.getItem("seeded")) return;
    localStorage.setItem("seeded", "yes");
    localStorage.setItem("chunt-upload:uploads", JSON.stringify(list));
  }, [{ id: OLD, name: SHOWS[2].name, state: "published" }]);
  await openWithServer(page, (request, path) => (hostOf(request) === "Pola" ? statusOf(request, path) : refuse(404, "not_found")), {
    config: (request, config) => (hostOf(request) ? { ...config, host: hostOf(request) } : refuse(401, "invalid_key")),
    listed: (request) => listOf(...(hostOf(request) === "Pola" ? SHOWS : [BERT_SHOW]))
  });
  await expect(names(page)).toHaveText(["New show", "<b>Middle</b> show", "Old show"]);
}

test("another personal link shows only its own shows, and the first link gets its list and its draft back", async ({ page }) => {
  await openWithTwoHosts(page);
  await page.locator("#new-upload").click();
  await page.locator("#show").fill("Pola draft");
  await page.locator("#description").click();

  await openPage(page, "", `#${BERT_KEY}`);
  await expect(page.locator("#host-name")).toHaveText("Link for: Bert");
  await expect(names(page)).toHaveText(["New upload", "Bert show"]);
  await expect(page.locator("#show")).toHaveValue("");
  expect((await stored(page, "uploads")).map(({ id }) => id)).toEqual([handleOf(BERT_SHOW.id)]);
  expect(await stored(page, "owner")).toBe("Bert");

  await openPage(page, "", `#${KEY}`);
  await expect(page.locator("#host-name")).toHaveText("Link for: Pola");
  await expect(names(page)).toHaveText(["Pola draft", "New show", "<b>Middle</b> show", "Old show"]);
  await expect(page.locator("#show")).toHaveValue("Pola draft");
  await entry(page, OLD).click();
  await expect(controls(page)).toHaveText(["Open show (new tab)", "Edit details", "Copy edit link", "Delete show"]);
  expect((await stored(page, "others")).map(({ host }) => host)).toEqual(["Bert"]);
});

test("a renewed link of the same host keeps the list of this browser", async ({ page }) => {
  await openWithTwoHosts(page);
  await openPage(page, "", `#${RENEWED_KEY}`);
  await expect(names(page)).toHaveText(["New show", "<b>Middle</b> show", "Old show"]);
  await entry(page, OLD).click();
  await expect(controls(page)).toHaveText(["Open show (new tab)", "Edit details", "Copy edit link", "Delete show"]);
  expect(await stored(page, "others")).toEqual([]);
});

test("a link that is not valid does not lose the list of the host", async ({ page }) => {
  await openWithTwoHosts(page);
  await openPage(page, "", `#${BAD_KEY}`);
  await expect(page.locator("#nokey-title")).toBeVisible();
  await expect(page.locator("#uploads-list li")).toHaveCount(0);
  await openPage(page, "", `#${KEY}`);
  await expect(names(page)).toHaveText(["New show", "<b>Middle</b> show", "Old show"]);
  expect((await stored(page, "uploads")).map(({ id }) => id)).toContain(OLD);
});

test("a show that is only known from an earlier list goes when the server does not list it", async ({ page }) => {
  const left = { id: handleOf(BERT_SHOW.id), name: BERT_SHOW.name, state: "published", places: ["mixcloud"] };
  await openWithServer(page, statusOf, { listed: () => listOf(...SHOWS), uploads: [left, { id: OLD, name: SHOWS[2].name, state: "published" }] });
  await expect(names(page)).toHaveText(["New show", "<b>Middle</b> show", "Old show"]);
  expect((await stored(page, "uploads")).map(({ id }) => id)).not.toContain(left.id);
});
