// Hosts on Mixcloud: the field, the way of the usernames to the server, and what Mixcloud made of them.
import { expect, test } from "@playwright/test";
import {
  check, checkStatus, chooseFile, entry, expectState, fillDetails, openPage, openWithServer, openWithShows, pressUpload, PUBLISHED,
  refuse, selectEntry, SHOW, states
} from "./helpers.js";

const ID = "d".repeat(32);
const JOB = "e".repeat(32);
const NAME = `${SHOW} @ ChuntFM 2026-12-21`;
const WHY = "Mixcloud only tags accounts that accepted the station's invitation. Write to mail@chunt.org to get one.";
const AGAIN = 'After it was accepted, press "Edit details" and then "Send changes".';
const field = (page) => page.locator("#hosts");
const note = (page) => page.locator("#hosts-note");
const row = (page, list) => page.locator(`${list} > div`, { has: page.locator("dt", { hasText: "Hosts on Mixcloud" }) });
const value = (page, list = "#show-details") => row(page, list).locator("dd").first();
const stored = (page, name) => page.evaluate((n) => JSON.parse(localStorage.getItem(`chunt-upload:${n}`)), name);

// Opens a published show of a server. sent collects the bodies of the corrections.
async function openShow(page, { hosts, tagged, sent = [], answer = () => ({ id: JOB }), ...changes }) {
  const details = { show: SHOW, date: "2026-12-21", name: null, description: "", tags: [], tracklist: [], ...(hosts && { hosts }) };
  const show = {
    id: ID, state: "published", name: NAME, url: "https://example.org/show", places: ["mixcloud", "archive"], notice: null, reason: null,
    correction: null, details, ...(tagged !== undefined && { hosts_tagged: tagged }), ...changes
  };
  await openWithServer(page, (request, path) => {
    if (request.method() === "GET") return show;
    if (!path.endsWith("/edit")) return { state: "waiting" };
    sent.push(request.postDataJSON());
    return answer();
  }, { uploads: [{ id: ID, name: NAME, state: "published" }] });
  await selectEntry(page, ID);
  await expect(page.locator("#show-details")).toBeVisible();
}

test("the field has a label and a hint, and its errors are announced", async ({ page }) => {
  await states.editing(page);
  await expect(field(page)).toHaveAccessibleName("Hosts on Mixcloud");
  await expect(field(page)).toHaveAccessibleDescription(
    "Up to 2 Mixcloud usernames, separated by a comma. Mixcloud only tags accounts that accepted the station's invitation.");
  for (const [text, problem] of [
    ["a, b, c", "You entered 3 usernames. Remove some, so that at most 2 are left."],
    ["Anna, @anna", 'You entered "anna" twice. Remove one of them.'],
    ["anna bert", '"anna bert" is not a Mixcloud username. Use up to 50 letters from a to z, numbers, hyphens and underscores. Separate two usernames with a comma.']
  ]) {
    await field(page).fill(text);
    await page.locator("#to-review").click();
    await expect(page.locator("#error-summary")).toBeFocused();
    await expect(page.locator("#hosts-error")).toHaveText(`Error: ${problem}`);
    await expect(field(page)).toHaveAttribute("aria-invalid", "true");
    await expect(field(page)).toHaveAccessibleDescription(new RegExp("Error: "));
    await page.locator('#error-summary a[href="#hosts"]').click();
    await expect(field(page)).toBeFocused();
  }
  await field(page).fill("anna");
  await expect(page.locator("#hosts-error")).toBeHidden();
  await check(page);
});

test("the check page shows the cleaned usernames and leads back to the field", async ({ page }) => {
  await states.check(page);
  await expect(value(page, "#review")).toHaveText("None");
  await row(page, "#review").getByRole("button", { name: "Change hosts on Mixcloud", exact: true }).click();
  await expect(field(page)).toBeFocused();
  await field(page).fill(" @anna_dub,, https://www.mixcloud.com/Bert-2/ ");
  await check(page);
  await expect(value(page, "#review")).toHaveText("anna_dub, Bert-2");
});

test("the usernames are part of the draft and of the upload", async ({ page }) => {
  await openPage(page);
  await field(page).fill("@anna_dub, mixcloud.com/new-fog/");
  await page.reload();
  await expect(field(page)).toHaveValue("@anna_dub, mixcloud.com/new-fog/");
  await chooseFile(page);
  await fillDetails(page);
  await pressUpload(page);
  await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 30_000 });
  const id = await checkStatus(page);
  await expectState(page, "Published");
  await expect(value(page)).toHaveText("anna_dub: tagged\nnew-fog: not tagged");
  await expect(note(page)).toHaveText(`${WHY} ${AGAIN}`);
  const demo = await page.evaluate((name) => JSON.parse(localStorage.getItem(`chunt-upload-demo:${name}`)), id);
  expect(demo.details.hosts).toEqual(["anna_dub", "new-fog"]);
  await page.locator("#new-upload").click();
  await expect(field(page)).toHaveValue("");
});

test("a draft with nothing but hosts is kept in the list", async ({ page }) => {
  await openWithShows(page);
  await page.locator("#new-upload").click();
  await field(page).fill("anna");
  await selectEntry(page, PUBLISHED);
  await page.reload();
  await expect(entry(page, "draft")).toBeVisible();
});

for (const [what, options, text, explanation] of [
  ["not checked yet", { hosts: ["anna", "bert"], tagged: null }, "anna: not checked yet\nbert: not checked yet", ""],
  ["all tagged", { hosts: ["anna", "bert"], tagged: ["anna", "bert"] }, "anna: tagged\nbert: tagged", ""],
  ["one not tagged", { hosts: ["anna", "bert"], tagged: ["anna"] }, "anna: tagged\nbert: not tagged", `${WHY} ${AGAIN}`],
  ["no hosts", { hosts: [], tagged: [] }, "None", ""],
  ["an answer without the fields", {}, "None", ""],
  ["not on Mixcloud", { hosts: ["anna"], tagged: null, places: ["archive"], url: null }, "anna", ""],
  ["a correction is waiting", { hosts: ["anna"], tagged: [], correction: { id: JOB, state: "waiting", reason: null, notice: null } }, "anna: not tagged", WHY]
]) {
  test(`a published show displays its hosts: ${what}`, async ({ page }) => {
    await openShow(page, options);
    await expect(value(page)).toHaveText(text);
    if (explanation) await expect(note(page)).toHaveText(explanation);
    else await expect(note(page)).toBeHidden();
  });
}

test("the same details can be sent again when a host is not tagged yet", async ({ page }) => {
  const sent = [];
  await openShow(page, { hosts: ["anna", "bert"], tagged: ["anna"], sent });
  await page.locator("#show-view .edit").click();
  await expect(field(page)).toHaveValue("anna, bert");
  await page.locator("#send-correction").click();
  await expect(page.locator("#show-view .job")).toContainText("Changes sent.");
  expect(sent).toHaveLength(1);
  expect(sent[0].hosts).toEqual(["anna", "bert"]);
});

test("a correction changes and removes the hosts", async ({ page }) => {
  await openWithShows(page, "?demo=fast");
  await selectEntry(page, PUBLISHED);
  for (const [text, result] of [["@Bert", "Bert: tagged"], ["", "None"]]) {
    await page.locator("#show-view .edit").click();
    await field(page).fill(text);
    await page.locator("#send-correction").click();
    await page.locator("#show-view .refresh").click();
    await expect(value(page)).toHaveText(result);
    await expect(note(page)).toBeHidden();
  }
});

test("wrong hosts in a correction are not sent, and a refusal of the server stands at the field", async ({ page }) => {
  const sent = [];
  const answer = () => ({ ...refuse(422, "validation", "No"), fields: { hosts: "You entered the same username twice." } });
  await openShow(page, { hosts: ["anna"], tagged: ["anna"], sent, answer });
  await page.locator("#show-view .edit").click();
  await field(page).fill("a, b, c");
  await page.locator("#send-correction").click();
  await expect(page.locator("#hosts-error")).toContainText("You entered 3 usernames.");
  expect(sent).toHaveLength(0);
  await field(page).fill("anna, bert");
  await page.locator("#send-correction").click();
  await expect(page.locator("#hosts-error")).toHaveText("Error: You entered the same username twice.");
});

test("unsent changes of an older page do not remove the hosts", async ({ page }) => {
  await page.addInitScript((id) => {
    if (localStorage.getItem("chunt-upload:draft")) return;
    const values = { show: "Old name", date: "2026-12-21", name: null, typedName: "", description: "Unsent words.", tags: "", tracklist: "" };
    localStorage.setItem("chunt-upload:draft", JSON.stringify({ id: 1, open: false, edit: {}, corrections: { [id]: values } }));
  }, ID);
  const sent = [];
  await openShow(page, { hosts: ["anna"], tagged: ["anna"], sent });
  await page.locator("#show-view .edit").click();
  await expect(page.locator("#description")).toHaveValue("Unsent words.");
  await expect(field(page)).toHaveValue("anna");
  // Unsent changes of the hosts survive a reload as well.
  await field(page).fill("bert");
  expect((await stored(page, "draft")).corrections[ID].hosts).toBe("bert");
  await page.reload();
  await expect(field(page)).toHaveValue("bert");
  await page.locator("#send-correction").click();
  await expect(page.locator("#show-view .job")).toContainText("Changes sent.");
  expect(sent[0]).toMatchObject({ show: "Old name", description: "Unsent words.", hosts: ["bert"] });
});
