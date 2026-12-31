// Requests, shows and hosts on the admin page.
import { expect, test } from "@playwright/test";
import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";
import {
  HOST, hostRow, HOSTS, live, login, openHost, openLoggedIn, openRequest, openSection, openWithStation, OVERVIEW, refuse, REQUEST, row, section, states
} from "./admin-helpers.js";
import { ORIGIN } from "./helpers.js";

const { vectors } = JSON.parse(readFileSync(new URL("../fixtures/admin-vectors.json", import.meta.url), "utf8"));
const [{ password, admin_key: key, approval_secret: secret }] = vectors;
const message = (page) => page.locator("#message");
const question = (page) => page.locator("#request-question");
const hostQuestion = (page) => page.locator("#host-question");
const detail = (page, label) => page.locator("#request-details dt").filter({ hasText: label }).locator("+ dd");
const hostMessage = (page) => page.locator("#host-message");

async function openStation(page, answer) {
  const calls = await openWithStation(page, answer, `#${key}`);
  await login(page, password);
  await expect(page.locator("#lock")).toBeVisible();
  return calls;
}

// ---------- Requests ----------

test("requests are listed with what the station needs to decide", async ({ page }) => {
  await openLoggedIn(page);
  await expect(page.locator("#go-requests")).toContainText("3 waiting");
  await openSection(page, "requests");
  await expect(row(page, "Malearic Mondays")).toContainText("sayanne, from Mixcloud, ");
  await expect(row(page, "Fog Horn Hour")).toContainText("Pola, from Mixcloud and the station's restream archive, ");
  await expect(row(page, "Night Bus Tapes")).toContainText("Nachtbus, length 1:58:42, ");
  await openRequest(page, "Fog Horn Hour");
  for (const text of ["Pola", "Mixcloud and the station's restream archive", "/chuntfm/fog-horn-hour-chuntfm-", "43"]) {
    await expect(page.locator("#request-details")).toContainText(text);
  }
  await openRequest(page, "Night Bus Tapes");
  await expect(page.locator("#request-title")).toHaveText("Show to approve");
  await expect(page.locator("#request-details")).toContainText("1:58:42");
  await expect(detail(page, "Goes to")).toHaveText("Mixcloud only");
});

for (const [targets, text] of [[["mixcloud", "archive"], "Mixcloud and restream"], [["mixcloud"], "Mixcloud only"], [["archive"], "Restream only"]]) {
  test(`a show to approve says where it goes: ${text}`, async ({ page }) => {
    const request = { ...REQUEST, kind: "show", mixcloud_key: null, places: null, length: 3600, targets };
    await openStation(page, (step) => (step === "overview" ? { ...OVERVIEW, requests: [request] } : undefined));
    await openRequest(page, "Müde Töne");
    await expect(detail(page, "Goes to")).toHaveText(text);
  });
}

test("a deletion request does not say where the show goes", async ({ page }) => {
  await openLoggedIn(page);
  await openRequest(page, "Fog Horn Hour");
  await expect(detail(page, "Remove from")).toHaveCount(1);
  await expect(detail(page, "Goes to")).toHaveCount(0);
});

test("a deletion from Mixcloud is approved only after a question", async ({ page }) => {
  await openLoggedIn(page);
  await openRequest(page, "Fog Horn Hour");
  await page.locator("#approve").click();
  await expect(question(page)).toContainText(/Delete "Fog Horn Hour @ ChuntFM \S+" from Mixcloud and the station's restream archive\? This cannot be undone\./);
  await expect(page.locator("#request-question-no")).toBeFocused();
  await expect(page.locator("#request-buttons")).toBeHidden();
  await page.locator("#request-question-no").click();
  await expect(question(page)).toBeHidden();
  await expect(page.locator("#approve")).toBeFocused();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Escape");
  await expect(question(page)).toBeHidden();
  await expect(page.locator("#approve")).toBeFocused();
  await page.locator("#approve").click();
  await page.locator("#request-question-yes").click();
  const text = /The deletion of "Fog Horn Hour @ ChuntFM \S+" was approved\. It can take up to an hour\./;
  await expect(message(page)).toHaveText(text);
  await expect(live(page)).toHaveText(text);
  await expect(row(page, "Fog Horn Hour")).toHaveCount(0);
  await expect(page.locator("#requests-title")).toBeFocused();
  await expect(page.locator("#go-requests")).toContainText("2 waiting");
});

test("a waiting show is approved without a question", async ({ page }) => {
  await openLoggedIn(page);
  await openRequest(page, "Night Bus Tapes");
  await page.locator("#approve").click();
  await expect(message(page)).toContainText("was approved. It will be published within about an hour.");
  await expect(page.locator("#show-requests")).toBeHidden();
});

test("after the last decision no requests are waiting", async ({ page }) => {
  await openLoggedIn(page);
  for (const name of ["Fog Horn Hour", "Malearic Mondays", "Night Bus Tapes"]) {
    await openRequest(page, name);
    await page.locator("#refuse").click();
    await expect(message(page)).toContainText("was refused.");
  }
  await expect(page.locator("#requests-empty")).toHaveText("No requests are waiting.");
  await expect(page.locator("#go-requests")).toContainText("None waiting");
});

for (const [decision, reason] of [["approve", null], ["refuse", "Part of a series."]]) {
  test(`the signature fits what was shown: ${decision}`, async ({ page }) => {
    const calls = await openStation(page);
    await openRequest(page, "Müde Töne");
    await page.locator("#reason").fill("  Part of a series. ");
    await page.locator(`#${decision}`).click();
    if (decision === "approve") await page.locator("#request-question-yes").click();
    await expect(message(page)).toBeVisible();
    const { body } = calls.find(({ step }) => step === "decisions");
    expect(Object.keys(body).sort()).toEqual(["decision", "number", "reason", "signature", "time"]);
    expect(body).toMatchObject({ number: 7, decision, reason });
    expect(Math.abs(body.time - Date.now() / 1000)).toBeLessThan(10);
    expect(Number.isInteger(body.time)).toBe(true);
    const text = ["v1", "7", "deletion", REQUEST.name, "/chuntfm/muede-toene/", "archive,mixcloud", "", decision, body.time].join("\n");
    expect(body.signature).toBe(createHmac("sha256", Buffer.from(secret, "hex")).update(text).digest("hex"));
  });
}

test("a deletion only from the archive needs no question", async ({ page }) => {
  const request = { ...REQUEST, places: ["archive"], mixcloud_key: null };
  const calls = await openStation(page, (step) => (step === "overview" ? { ...OVERVIEW, requests: [request] } : undefined));
  await openRequest(page, "Müde Töne");
  await page.locator("#approve").click();
  await expect(message(page)).toContainText("was approved");
  expect(calls.filter(({ step }) => step === "decisions").length).toBe(1);
});

test("a request that is gone leaves the list with an explanation", async ({ page }) => {
  await openLoggedIn(page, "?demo=fast,gone");
  await openRequest(page, "Night Bus Tapes");
  await page.locator("#refuse").click();
  const text = "This request is no longer open. It was already decided, or the host has withdrawn it.";
  await expect(message(page)).toHaveText(text);
  await expect(live(page)).toHaveText(text);
  await expect(row(page, "Night Bus Tapes")).toHaveCount(0);
  await expect(page.locator("#requests-title")).toBeFocused();
});

for (const [name, next, text] of [
  ["was decided elsewhere", [], "This request is no longer open."],
  ["has changed", [{ ...REQUEST, name: "Another show @ ChuntFM 2026-12-21" }], "This request has changed. Please look at it again."]
]) {
  test(`an open request that ${name} is closed, so nothing else can be signed`, async ({ page }) => {
    let requests = [REQUEST];
    await openStation(page, (step) => (step === "overview" ? { ...OVERVIEW, requests } : undefined));
    await openRequest(page, "Müde Töne");
    await page.locator("#approve").click();
    requests = next;
    await page.locator("#section-requests .refresh").click();
    await expect(page.locator("#panel-request")).toBeHidden();
    await expect(message(page)).toContainText(text);
    await expect(live(page)).toContainText(text);
    await expect(next.length ? page.locator("#deletion-list .entry") : page.locator("#requests-title")).toBeFocused();
  });
}

test("the page asks for news every minute and says when an open request is gone", async ({ page }) => {
  await page.clock.install();
  let requests = [REQUEST];
  await openStation(page, (step) => (step === "overview" ? { ...OVERVIEW, requests } : undefined));
  await openRequest(page, "Müde Töne");
  await page.locator("#reason").fill("Typing");
  await page.clock.runFor(61000);
  await expect(page.locator("#reason")).toHaveValue("Typing");
  await expect(page.locator("#reason")).toBeFocused();
  requests = [];
  await page.clock.runFor(61000);
  await expect(message(page)).toContainText("This request is no longer open.");
  await expect(page.locator("#requests-title")).toBeFocused();
});

for (const [name, error, text] of [
  ["second server", refuse(503, "unavailable"), "Error: The second server cannot be reached. Nothing was changed. Please try again later."],
  ["connection", null, "Error: There is no connection to the server. Check your internet connection and try again."]
]) {
  test(`a decision that does not get through stays open: ${name}`, async ({ page }) => {
    await openStation(page, (step) => (step === "decisions" ? error : undefined));
    await openRequest(page, "Müde Töne");
    await page.locator("#approve").click();
    await page.locator("#request-question-yes").click();
    await expect(page.locator("#request-error")).toHaveText(text);
    await expect(live(page)).toHaveText(text);
    await expect(question(page)).toBeHidden();
    await expect(page.locator("#approve")).toBeFocused();
  });
}

// ---------- Shows ----------

test("the shows and the state of the system are listed, only messages can be dismissed, and only published shows have links", async ({ page }) => {
  await openLoggedIn(page);
  await expect(page.locator("#go-shows")).toContainText("6 need attention");
  await openSection(page, "shows");
  const attention = page.locator("#attention-list li");
  await expect(attention).toHaveCount(3);
  await expect(attention.nth(0)).toContainText(/Tape Loops & Tea.*Status: Not published.*Pola, since \d{4}-\d\d-\d\d, \d\d:\d\d.*The audio file could not be read\./);
  await expect(attention.nth(1)).toContainText("Status: Not on Mixcloud");
  await expect(attention.nth(2)).toContainText("The show is not finished after 3 hours.");
  await expect(page.locator("#progress-list li")).toHaveCount(2);
  await expect(page.locator("#system-details")).toContainText("212.0 GB");
  await expect(page.locator("#system-details")).toContainText("Reachable");
  await expect(section(page, "shows").locator("button")).toHaveText(["Refresh", /^Dismiss /, /^Dismiss /, /^Dismiss /]);
  await expect(section(page, "shows").locator("input")).toHaveCount(0);
  await expect(section(page, "shows").locator("a")).toHaveCount(await page.locator("#published-list a").count());
});

test("every state has its words, also an unknown one", async ({ page }) => {
  const shows = ["waiting", "processing", "refused", "failed", "stuck", "deletion_failed", "archive_failed", "keep_out_failed", "check", "new"]
    .map((state) => ({ name: state, host: "Pola", state, since: "2026-12-25T10:00:00Z", reason: null }));
  await openStation(page, (step) => (step === "overview" ? { ...OVERVIEW, shows, counts: { requests: 1, attention: 1 } } : undefined));
  await expect(page.locator("#go-shows")).toContainText("1 needs attention");
  await openSection(page, "shows");
  await expect(page.locator("#attention-list .state")).toHaveText([
    "Status: Not on Mixcloud", "Status: Not published", "Status: Stuck", "Status: Deletion failed", "Status: Not in the archive", "Status: May reach the restream", "Status: Check Mixcloud", "Status: Unknown"
  ]);
  await expect(page.locator("#progress-list .state")).toHaveText(["Status: Waiting", "Status: Processing"]);
  await expect(page.locator("#attention-list li", { hasText: "Not in the archive" })).toContainText("The show is on Mixcloud. The archive step is repeated.");
  await expect(page.locator("#attention-list li", { hasText: "May reach the restream" })).toContainText(
    "The host chose only Mixcloud, and the show is there. The station's nightly job could not be told yet to skip it. This is tried again in every run."
  );
});

const publishedShows = (page) => page.locator("#published-list li");

test("published shows of the demo are listed with the three kinds of places", async ({ page }) => {
  await openLoggedIn(page);
  await openSection(page, "shows");
  await expect(page.locator("#published-shows").getByRole("heading")).toHaveText("Published");
  await expect(publishedShows(page)).toHaveCount(4);
  for (const [index, places, links] of [[0, "Restream only", 0], [1, "Mixcloud only", 1], [2, "Mixcloud and restream", 1]]) {
    await expect(publishedShows(page).nth(index).locator(".hint")).toHaveText(new RegExp(`^.+, uploaded \\d{4}-\\d\\d-\\d\\d, \\d\\d:\\d\\d, ${places}$`));
    await expect(publishedShows(page).nth(index).getByRole("link")).toHaveCount(links);
  }
  await expect(page.locator("#published-shows button")).toHaveCount(0);
});

test("a published show is shown as text, and its link opens a new tab", async ({ page }) => {
  const show = { name: "<b>Müde</b> Töne @ ChuntFM 2026-12-21", host: "Pola", uploaded: "2026-12-25T10:00:00Z", places: ["mixcloud", "archive"], url: "https://example.org/show", length: null };
  let published = [show, { ...show, name: "Wrong address", url: "javascript:alert(1)" }];
  await openStation(page, (step) => (step === "overview" ? { ...OVERVIEW, published } : undefined));
  await expect(page.locator("#go-shows")).not.toContainText("2");
  await openSection(page, "shows");
  await expect(publishedShows(page).locator("b")).toHaveCount(0);
  await expect(publishedShows(page).first().locator(".strong")).toHaveText(show.name);
  const time = await page.evaluate((value) => {
    const date = new Date(value);
    return `${date.toLocaleDateString("sv")}, ${date.toLocaleTimeString("sv").slice(0, 5)}`;
  }, show.uploaded);
  await expect(publishedShows(page).first().locator(".hint")).toHaveText(`Pola, uploaded ${time}, Mixcloud and restream`);
  const link = page.locator("#published-list a");
  await expect(link).toHaveCount(1);
  await expect(link).toHaveAccessibleName(`Open show (new tab) ${show.name}`);
  for (const [name, value] of [["href", show.url], ["target", "_blank"], ["rel", "noreferrer noopener"]]) await expect(link).toHaveAttribute(name, value);
  // The link keeps the focus when the list is loaded again.
  await link.focus();
  published = [{ ...show, name: "New one", url: "https://example.org/new" }, show];
  await section(page, "shows").locator(".refresh").evaluate((button) => button.click());
  await expect(publishedShows(page).first()).toContainText("New one");
  await expect(link.nth(1)).toBeFocused();
});

test("without published shows the group is left out, also with an older server", async ({ page }) => {
  let changes = { published: [] };
  await openStation(page, (step) => (step === "overview" ? { ...OVERVIEW, ...changes } : undefined));
  await openSection(page, "shows");
  await expect(page.locator("#system")).toBeVisible();
  await expect(page.locator("#published-shows")).toBeHidden();
  changes = {};
  await section(page, "shows").locator(".refresh").click();
  await expect(message(page)).toHaveText("The lists are up to date.");
  await expect(page.locator("#published-shows")).toBeHidden();
});

test("an unreachable second server is named", async ({ page }) => {
  await states["shows, second server unreachable"](page);
  await expect(page.locator("#go-shows")).toContainText("7 need attention");
  await expect(page.locator("#problems")).toContainText("The second server cannot be reached. The lists may be out of date.");
  await expect(page.locator("#system-details")).toContainText("Not reachable");
  await expect(page.locator("#system-details")).toContainText("Not known");
});

test("a late daily check is named", async ({ page }) => {
  await openStation(page, (step) => (step === "overview" ? { ...OVERVIEW, system: { ...OVERVIEW.system, problems: ["late_check"] }, counts: { requests: 1, attention: 1 } } : undefined));
  await openSection(page, "shows");
  await expect(page.locator("#problems li")).toHaveText(["The daily check was not completed in the last 36 hours."]);
});

// ---------- Messages from the server ----------

const messages = (page) => page.locator("#messages-list li");
const dismissButton = (page, text) => messages(page).filter({ hasText: text }).getByRole("button", { name: /^Dismiss the message of / });
const MESSAGES = [
  { handle: "1".repeat(64), time: "2026-12-25T10:00:00Z", text: "First line.\n\nSecond <b>line</b>." },
  { handle: "2".repeat(64), time: "2026-12-24T10:00:00Z", text: "Another one." }
];
const withMessages = (list) => ({ ...OVERVIEW, messages: list, counts: { requests: 1, attention: list.length } });

test("messages of the demo are listed and dismissed", async ({ page }) => {
  await openLoggedIn(page);
  await openSection(page, "shows");
  await expect(page.getByRole("heading", { name: "Messages from the server" })).toBeVisible();
  await expect(messages(page)).toHaveCount(3);
  await expect(messages(page).first()).toContainText(/^\d{4}-\d\d-\d\d, \d\d:\d\d"Slow Boat @ ChuntFM \S+" is no longer on Mixcloud\./);
  for (const [text, left] of [["Slow Boat", "5"], ["Tape Loops", "4"], ["restream archive", "3"]]) {
    await dismissButton(page, text).click();
    await expect(message(page)).toHaveText("The message was dismissed.");
    await expect(live(page)).toHaveText("The message was dismissed.");
    await expect(messages(page).filter({ hasText: text })).toHaveCount(0);
    await expect(page.locator("#shows-title")).toBeFocused();
    await expect(page.locator("#go-shows")).toContainText(`${left} need attention`);
  }
  await expect(page.locator("#messages")).toBeHidden();
});

test("a message keeps its lines and is shown as text, and only its handle is sent", async ({ page }) => {
  let list = MESSAGES;
  const calls = await openStation(page, (step) => {
    if (step === "messages/dismiss") list = list.slice(1);
    return step === "overview" ? withMessages(list) : undefined;
  });
  await expect(page.locator("#go-shows")).toContainText("2 need attention");
  await openSection(page, "shows");
  await expect(messages(page).first().locator(".text")).toHaveText(MESSAGES[0].text, { useInnerText: true });
  await expect(messages(page).locator("b")).toHaveCount(0);
  await dismissButton(page, "First line").click();
  await expect(messages(page)).toHaveCount(1);
  await expect(page.locator("#go-shows")).toContainText("1 needs attention");
  const { method, body } = calls.find(({ step }) => step === "messages/dismiss");
  expect([method, body]).toEqual(["POST", { handle: MESSAGES[0].handle }]);
});

test("without messages there is no section, also with an older server", async ({ page }) => {
  let list = [];
  await openStation(page, (step) => (step === "overview" ? withMessages(list) : undefined));
  await openSection(page, "shows");
  await expect(page.locator("#messages")).toBeHidden();
  const { messages: _, ...older } = OVERVIEW;
  await page.route("**/api/admin/overview", (route) => route.fulfill({ json: older }));
  await section(page, "shows").locator(".refresh").click();
  await expect(message(page)).toHaveText("The lists are up to date.");
  await expect(page.locator("#messages")).toBeHidden();
});

test("a message that is gone leaves the list, and one that could not be dismissed stays", async ({ page }) => {
  let error = refuse(503, "unavailable");
  let list = MESSAGES;
  await openStation(page, (step) => (step === "messages/dismiss" ? error : step === "overview" ? withMessages(list) : undefined));
  await openSection(page, "shows");
  await dismissButton(page, "Another").click();
  await expect(message(page)).toHaveText("Error: The second server cannot be reached. Nothing was changed. Please try again later.");
  await expect(messages(page)).toHaveCount(2);
  await expect(dismissButton(page, "Another")).toBeFocused();
  error = refuse(404, "not_found");
  list = MESSAGES.slice(0, 1);
  await dismissButton(page, "Another").click();
  await expect(message(page)).toHaveText("This message was already dismissed.");
  await expect(messages(page)).toHaveCount(1);
});

// ---------- Hosts ----------

test("hosts are a table with headers", async ({ page }) => {
  await states.hosts(page);
  const table = page.getByRole("table", { name: "Hosts" });
  await expect(table.getByRole("columnheader")).toHaveText(["Name", "Mail address", "Link created", "Last upload", "Uploads", "Needs approval"]);
  for (const width of [1440, 1000, 320]) {
    await page.setViewportSize({ width, height: 800 });
    await expect(table.getByRole("row")).toHaveCount(5);
    await expect(table.getByRole("rowheader")).toHaveText(["Kiosk Kollektiv", "Nachtbus", "Pola", "sayanne"]);
    await expect(table.getByRole("row", { name: /Nachtbus/ }).getByRole("cell").last()).toContainText("Yes");
  }
});

test("a host is added", async ({ page }) => {
  await openLoggedIn(page);
  await openSection(page, "hosts");
  await page.locator("#open-add").click();
  await expect(page.locator("#add-title")).toBeFocused();
  await page.locator("#add-name").fill("  DJ   Åse ");
  await page.locator("#add-mail").fill("ase@example.org");
  await page.locator("#add-approval").check();
  await page.locator("#add-host").click();
  await expect(page.locator("#host-title")).toHaveText("DJ Åse");
  await expect(page.locator("#host-title")).toBeFocused();
  await expect(hostMessage(page)).toHaveText("DJ Åse was added. The link is ready.");
  await expect(live(page)).toHaveText("DJ Åse was added. The link is ready.");
  await expect(page.locator("#link-box")).toBeHidden();
  await expect(page.locator("#host-approval")).toBeChecked();
  await expect(page.locator("#go-hosts")).toContainText("5 hosts");
});

test("a name that exists is refused, before and by the server", async ({ page }) => {
  await openLoggedIn(page, "?demo=fast,name-exists");
  await openSection(page, "hosts");
  await page.locator("#open-add").click();
  for (const name of ["Pola", "Someone new"]) {
    await page.locator("#add-name").fill(name);
    await page.locator("#add-host").click();
    await expect(page.locator("#add-name-error")).toHaveText("Error: There is already a host with this name.");
    await expect(page.locator("#add-name")).toBeFocused();
  }
  await page.locator("#add-name").fill("Another");
  await expect(page.locator("#add-name-error")).toBeHidden();
});

test("mail address and approval are changed", async ({ page }) => {
  await openLoggedIn(page);
  await openHost(page, "Pola");
  await page.locator("#host-mail").fill("pola@");
  await page.locator("#save-host").click();
  await expect(page.locator("#host-mail")).toBeFocused();
  await expect(page.locator("#host-mail-error")).toHaveText("Error: Enter a complete mail address, or leave the field empty.");
  await page.locator("#host-mail").fill("");
  await page.locator("#host-approval").check();
  await page.locator("#save-host").click();
  await expect(hostMessage(page)).toHaveText("Saved.");
  await expect(live(page)).toHaveText("Saved.");
  await expect(page.locator("#save-host")).toBeFocused();
  await expect(page.locator("#send-link")).toBeHidden();
  await expect(page.locator("#no-mail")).toBeVisible();
  await expect(page.locator("#hosts-rows tr", { hasText: "Pola" })).toContainText(/None.*Yes/);
});

test("an error of the server stands at its field", async ({ page }) => {
  await openStation(page, (step, body, request) => (request.method() === "PUT" ? { ...refuse(422, "validation"), fields: { mail: "This address does not exist." } } : undefined));
  await openHost(page, "Pola");
  await page.locator("#save-host").click();
  await expect(page.locator("#host-mail-error")).toHaveText("Error: This address does not exist.");
});

test("the link is shown on request and hidden when the panel closes", async ({ page }) => {
  await openLoggedIn(page);
  await openHost(page, "Pola");
  await page.locator("#show-link").click();
  await expect(page.locator("#link-text")).toContainText(`${ORIGIN}/#demo-host-`);
  await expect(page.locator("#show-link")).toHaveText("Hide link");
  await expect(page.locator("#show-link")).toHaveAttribute("aria-expanded", "true");
  await expect(live(page)).toHaveText("The link is shown.");
  await page.locator("#show-link").click();
  await expect(page.locator("#link-text")).toBeEmpty();
  await page.locator("#show-link").click();
  await expect(page.locator("#link-text")).not.toBeEmpty();
  await page.locator("#panel-host .close").click();
  await expect(hostRow(page, "Pola")).toBeFocused();
  await expect(page.locator("#link-text")).toBeEmpty();
  await hostRow(page, "sayanne").click();
  await expect(page.locator("#link-box")).toBeHidden();
});

test("the link is copied without being shown", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await openLoggedIn(page);
  await openHost(page, "Pola");
  await page.locator("#copy-link").click();
  await expect(hostMessage(page)).toHaveText("Link copied. Send it only to this host.");
  await expect(page.locator("#link-box")).toBeHidden();
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  await page.locator("#show-link").click();
  await expect(page.locator("#link-text")).toHaveText(copied);
});

test("a browser that does not copy is explained", async ({ page }) => {
  await page.addInitScript(() => { Clipboard.prototype.write = () => Promise.reject(new Error("no")); });
  await openLoggedIn(page);
  await openHost(page, "Pola");
  await page.locator("#copy-link").click();
  await expect(hostMessage(page)).toHaveText('Error: The browser did not copy the link. Press "Show link" and copy it by hand.');
});

test("a link is renewed after a question", async ({ page }) => {
  await openLoggedIn(page);
  await openHost(page, "Pola");
  await page.locator("#show-link").click();
  await expect(page.locator("#link-text")).not.toBeEmpty();
  const old = await page.locator("#link-text").textContent();
  await page.locator("#renew-link").click();
  await expect(hostQuestion(page)).toContainText("Renew the link of Pola? The old link and the edit links that the host has saved stop working at once.");
  await expect(page.locator("#host-question-no")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("#renew-link")).toBeFocused();
  await expect(page.locator("#link-text")).toHaveText(old);
  await page.locator("#renew-link").click();
  await page.locator("#host-question-yes").click();
  await expect(hostMessage(page)).toHaveText("The link was renewed. Give the new link to Pola.");
  await expect(page.locator("#renew-link")).toBeFocused();
  await expect(page.locator("#link-box")).toBeHidden();
  await page.locator("#show-link").click();
  await expect(page.locator("#link-text")).toContainText("demo-host-");
  await expect(page.locator("#link-text")).not.toHaveText(old);
});

test("a link is revoked after a question, and the host leaves the list", async ({ page }) => {
  await openLoggedIn(page);
  await openHost(page, "Pola");
  await page.locator("#revoke-link").click();
  await expect(hostQuestion(page)).toContainText("Waiting uploads are not published.");
  await page.locator("#host-question-yes").click();
  await expect(message(page)).toHaveText("The link of Pola was revoked. The host was removed from the list.");
  await expect(hostRow(page, "Pola")).toHaveCount(0);
  await expect(page.locator("#hosts-title")).toBeFocused();
});

test("a revoked host stays until waiting uploads could be stopped", async ({ page }) => {
  await states["revoked link"](page);
  await expect(live(page)).toHaveText("The link was revoked. Waiting uploads could not be stopped yet.");
  await expect(page.locator("#revoked-note")).toContainText("Revoke it again");
  await expect(page.locator("#host-buttons button:visible")).toHaveText(["Revoke again"]);
  await expect(page.locator("#revoke-link")).toBeFocused();
});

test("the link is sent to the saved address after a question", async ({ page }) => {
  const calls = await openStation(page, (step) => (step === "hosts/send" ? { mails_left: 0 } : step === "hosts" ? { ...HOSTS, mails_left: 1 } : undefined));
  await openHost(page, "Pola");
  await page.locator("#host-mail").fill("typed-but-not-saved@example.org");
  await page.locator("#send-link").click();
  await expect(hostQuestion(page)).toContainText("Send the link to pola@example.org? 1 of 20 mails is left today.");
  await page.keyboard.press("Escape");
  await expect(page.locator("#send-link")).toBeFocused();
  expect(calls.some(({ step }) => step === "hosts/send")).toBe(false);
  await page.locator("#send-link").click();
  await page.locator("#host-question-yes").click();
  await expect(hostMessage(page)).toHaveText("The link was sent to pola@example.org.");
  expect(calls.find(({ step }) => step === "hosts/send").body).toEqual({ name: "Pola", mail: "pola@example.org" });
  await page.locator("#send-link").click();
  await expect(hostMessage(page)).toHaveText("Error: No more mails can be sent today. Please try again tomorrow.");
  await expect(hostQuestion(page)).toBeHidden();
});

test("the mail limit of the demo and a host without an address", async ({ page }) => {
  await openLoggedIn(page, "?demo=fast,mail-limit");
  await openHost(page, "Pola");
  await page.locator("#send-link").click();
  await expect(hostMessage(page)).toContainText("No more mails can be sent today.");
  await expect(live(page)).toContainText("No more mails can be sent today.");
  await openHost(page, "Kiosk Kollektiv");
  await expect(page.locator("#send-link")).toBeHidden();
  await expect(page.locator("#no-mail")).toHaveText("To send the link by mail, save a mail address first.");
});

test("a host that is gone closes its panel", async ({ page }) => {
  let hosts = [HOST];
  await openStation(page, (step, body, request) => (step === "hosts" && request.method() === "GET" ? { ...HOSTS, hosts }
    : step.startsWith("hosts/") ? refuse(404, "not_found") : undefined));
  await openHost(page, "Pola");
  hosts = [];
  await page.locator("#show-link").click();
  await expect(message(page)).toHaveText("This host is no longer in the list.");
  await expect(page.locator("#hosts-empty")).toHaveText("There are no hosts yet.");
});

test("names from outside are shown as text", async ({ page }) => {
  const evil = '<img src=x onerror="document.title=1">';
  await openStation(page, (step) => (step === "overview" ? { ...OVERVIEW, requests: [{ ...REQUEST, name: evil, host: evil }] } : step === "hosts" ? { ...HOSTS, hosts: [{ ...HOST, name: evil }] } : undefined));
  await openRequest(page, "<img");
  await expect(page.locator("#request-name")).toHaveText(evil);
  await openSection(page, "hosts");
  await expect(page.locator("img")).toHaveCount(0);
});

test("the Back button leads through panel, section and overview", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  await openLoggedIn(page);
  await openRequest(page, "Fog Horn Hour");
  await expect(page.locator("#detail")).toBeHidden();
  await page.goBack();
  await expect(page.locator("#requests-title")).toBeFocused();
  await page.goBack();
  await expect(page.locator("#sections-title")).toBeFocused();
  await page.goForward();
  await expect(page.locator("#requests-title")).toBeFocused();
});
