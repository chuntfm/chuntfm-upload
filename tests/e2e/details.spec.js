// The details of a show in every state.
import { expect, test } from "@playwright/test";
import { expectState, FAILED, openWithServer, openWithShows, PROCESSING, PUBLISHED, selectEntry, SHOW } from "./helpers.js";

const ID = "d".repeat(32);
const NAME = `${SHOW} @ ChuntFM 2026-12-21`;
const BOTH = ["mixcloud", "archive"];
const UPLOADED = "2026-12-22T09:05:00Z";
const terms = (page) => page.locator("#show-details dt");
const value = (page, name) => page.locator("#show-details > div", { has: page.locator("dt", { hasText: name }) }).locator("dd");
const show = (changes) => ({
  id: ID, state: "published", name: NAME, url: null, places: [], targets: BOTH, notice: null, reason: null, correction: null,
  details: { show: SHOW, date: "2026-12-21", name: null, description: "Slow songs.", tags: ["dub"], tracklist: [], hosts: ["anna"] },
  hosts_tagged: null, uploaded: UPLOADED, length: null, ...changes
});
const localTime = (page) => page.evaluate((text) => {
  const date = new Date(text);
  return `${date.toLocaleDateString("sv")}, ${date.toLocaleTimeString("sv").slice(0, 5)}`;
}, UPLOADED);

async function open(page, changes, config) {
  const { uploaded, length, ...rest } = show(changes);
  const answer = changes.isOld ? rest : { ...rest, uploaded, length };
  await openWithServer(page, () => answer, { config, uploads: [{ id: ID, name: NAME, state: "waiting" }] });
  await selectEntry(page, ID);
}

const ALL = ["Date on air", "Uploaded", "Length", "Goes to", "Description", "Tags", "Tracklist", "Hosts on Mixcloud"];
const without = (...names) => ALL.filter((name) => !names.includes(name));
const ONLY = { places: ["mixcloud"], targets: ["mixcloud"], length: 7122 };

for (const [what, changes, word, rows, config] of [
  ["waiting for approval", { state: "approval", length: 7122 }, "Waiting for approval", ALL],
  ["waiting", { state: "waiting" }, "Waiting", without("Length")],
  ["processing", { state: "processing" }, "Processing", without("Length")],
  ["published", { places: BOTH, length: 7122 }, "Published", ALL],
  ["failed", { state: "failed", reason: "Not readable" }, "Not published", without("Length")],
  ["deletion requested", { state: "requested", places: BOTH, length: 7122 }, "Deletion requested", without("Goes to")],
  ["being deleted", { state: "deleting", places: BOTH, length: 7122 }, "Deleting", without("Goes to")],
  ["not finished", { state: "uploading" }, "Not finished", without("Uploaded", "Length")],
  ["Mixcloud only, waiting", { state: "waiting", targets: ["mixcloud"] }, "Waiting", without("Length")],
  ["Mixcloud only, published", ONLY, "Published", without("Goes to")],
  ["restream only, waiting", { state: "waiting", targets: ["archive"] }, "Waiting", without("Length", "Hosts on Mixcloud")],
  ["restream only, published", { ...ONLY, places: ["archive"], targets: ["archive"] }, "Published", without("Goes to", "Hosts on Mixcloud")],
  ["not where the host wanted it", { ...ONLY, targets: BOTH }, "On Mixcloud, not in the restream", without("Goes to")],
  ["archive not managed", { state: "waiting" }, "Waiting", without("Length", "Goes to"), { manages_archive: false }],
  ["older server, waiting", { state: "waiting", isOld: true }, "Waiting", without("Uploaded", "Length")],
  ["older server, published", { places: BOTH, isOld: true }, "Published", without("Uploaded", "Length")]
]) {
  test(`details of a show: ${what}`, async ({ page }) => {
    await open(page, changes, config);
    await expectState(page, word);
    await expect(terms(page)).toHaveText(rows);
    await expect(value(page, "Description")).toHaveText("Slow songs.");
    if (rows.includes("Uploaded")) await expect(value(page, "Uploaded")).toHaveText(await localTime(page));
    if (rows.includes("Length")) await expect(value(page, "Length")).toHaveText("1:58:42");
    if (rows.includes("Goes to")) {
      const { targets = BOTH } = changes;
      await expect(value(page, "Goes to")).toHaveText({ mixcloud: "Mixcloud only", archive: "Restream only" }[targets.join()] ?? "Mixcloud and restream");
    }
  });
}

for (const state of ["deleted", "withdrawn"]) {
  test(`a show that is gone has no details: ${state}`, async ({ page }) => {
    await open(page, { state });
    await expectState(page, state === "deleted" ? "Deleted" : "Withdrawn");
    await expect(page.locator("#show-details")).toBeHidden();
  });
}

test("the length appears once it is known", async ({ page }) => {
  let changes = { state: "processing" };
  await openWithServer(page, () => show(changes), { uploads: [{ id: ID, name: NAME, state: "waiting" }] });
  await selectEntry(page, ID);
  await expect(terms(page)).toHaveText(without("Length"));
  changes = { places: BOTH, length: 7122 };
  await page.locator("#show-view .refresh").click();
  await expect(terms(page)).toHaveText(ALL);
});

test("the demo shows the details of processing, published and failed shows", async ({ page }) => {
  await openWithShows(page);
  for (const id of [PROCESSING, PUBLISHED, FAILED]) {
    await selectEntry(page, id);
    await expect(terms(page)).toHaveText(without("Length"));
    await expect(value(page, "Description")).toHaveText("Slow songs for a slow day.");
  }
});
