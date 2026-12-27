import { expect, test } from "@playwright/test";
import {
  confirmDelete, entry, expectState, FAILED, openPanel, openWithServer, openWithShows, OTHER_KEY, PROCESSING, PUBLISHED, selectEntry, SHOW, states
} from "./helpers.js";

const live = (page) => page.locator("#live");
const send = (page) => page.locator("#delete-send").click();
const removal = (page, id) => page.evaluate((show) => JSON.parse(localStorage.getItem(`chunt-upload-demo:${show}`)).removal ?? null, id);
const NAME = `${SHOW} @ ChuntFM 2026-12-21`;

test("a published show is deleted from both places", async ({ page }) => {
  await states["delete panel"](page);
  await expect(page.locator("#delete-title")).toBeFocused();
  await expect(page.locator("#delete-title")).toHaveText("Delete show");
  await expect(page.locator("#delete-send")).toHaveText("Request deletion");
  await expect(page.locator("#delete-name")).toHaveText(NAME);
  for (const place of ["mixcloud", "archive"]) await expect(page.locator(`#delete-${place}`)).not.toBeChecked();
  await expect(page.locator("#delete-text")).toHaveText("The station has to approve the deletion. Nothing is removed before that.");
  await confirmDelete(page, ["mixcloud", "archive"], " Delete ");
  await send(page);

  const text = "Deletion requested for Mixcloud and the station's restream archive. The station has to approve it. Nothing is removed before that.";
  await expect(page.locator("#show-title")).toBeFocused();
  await expect(live(page)).toHaveText(text);
  await expect(page.locator("#show-view .reason")).toHaveText(text);
  await expectState(page, "Deletion requested");
  await expect(entry(page, PUBLISHED)).toContainText("Deletion requested");
  await expect(page.locator("#step-delete")).toBeHidden();
  await expect(page.locator("#show-view :is(button, a):visible")).toHaveText(["Open show (new tab)", "Check status", "Copy edit link"]);
  expect(await removal(page, PUBLISHED)).toMatchObject({ places: ["mixcloud", "archive"], withdraw: false });

  // The station of the demo approves after 4 seconds, the deletion takes 4 more.
  await page.waitForTimeout(4000);
  await page.locator("#show-view .refresh").click();
  await expectState(page, "Deleting");
  await expect(page.locator("#show-view .reason")).toHaveText("The station approved the deletion. The show is being removed from Mixcloud and the station's restream archive. This can take up to an hour. The restream changes the next night.");
  await expect(page.locator("#show-view :is(button, a):visible")).toHaveText(["Check status"]);
  await page.waitForTimeout(4000);
  await page.locator("#show-view .refresh").click();
  await expectState(page, "Deleted");
  await expect(page.locator("#show-view .reason")).toHaveText("Removed from Mixcloud and the station's restream archive.");
  await expect(live(page)).toContainText("Deleted. Removed from Mixcloud");
  await expect(page.locator("#show-title")).toBeFocused();
  await expect(page.locator("#show-view :is(button, a):visible")).toHaveText(["Remove from this list"]);
  await page.reload();
  await expectState(page, "Deleted");
});

for (const [place, name, label, controls, left] of [
  ["mixcloud", "Mixcloud", "Not on Mixcloud", ["Delete show"], "archive"],
  ["archive", "the station's restream archive", "On Mixcloud, not in the restream", ["Open show (new tab)", "Edit details", "Copy edit link", "Delete show"], "mixcloud"]
]) {
  test(`a show is removed only from ${name}`, async ({ page }) => {
    await openWithShows(page, "?demo=fast");
    await selectEntry(page, PUBLISHED);
    // A line from an earlier status check must not stay next to the new state.
    await page.evaluate(() => {
      const line = document.getElementById("show-message");
      line.textContent = "Status checked. Published.";
      line.hidden = false;
    });
    await openPanel(page, "delete");
    await confirmDelete(page, [place]);
    await send(page);
    await expect(page.locator("#show-view .reason")).toContainText(`Deletion requested for ${name}. The`);
    await expect(page.locator("#show-message")).toBeHidden();
    expect((await removal(page, PUBLISHED)).places).toEqual([place]);
    await page.locator("#show-view .refresh").click();
    await expectState(page, label);
    await expect(entry(page, PUBLISHED)).toContainText(label);
    await expect(page.locator("#show-view .reason")).toHaveText(`Removed from ${name}.${left === "archive" ? " Still in the station's restream." : ""}`);
    await expect(page.locator("#show-view :is(button, a):visible")).toHaveText(controls);
    // The panel offers only what is left.
    await openPanel(page, "delete");
    await expect(page.locator("#delete-places input:visible")).toHaveCount(1);
    await page.locator("#delete-confirm").fill("DELETE");
    await send(page);
    await expect(page.locator("#delete-places-error")).toHaveText("Error: Tick the box.");
    await expect(page.locator(`#delete-${left}`)).toBeFocused();
    await page.locator(`#delete-${left}`).check();
    await send(page);
    await page.locator("#show-view .refresh").click();
    await expectState(page, "Deleted");
  });
}

test("nothing is sent before a place is ticked and the word is right", async ({ page }) => {
  await states["delete panel"](page);
  await send(page);
  await expect(page.locator("#delete-places-error")).toHaveText("Error: Tick at least one.");
  await expect(page.locator("#delete-confirm-error")).toHaveText("Error: Type the word DELETE.");
  await expect(page.locator("#delete-mixcloud")).toBeFocused();
  await page.locator("#delete-archive").check();
  await expect(page.locator("#delete-places-error")).toBeHidden();
  for (const word of ["yes", "", "DELET", "DELETE it"]) {
    await page.locator("#delete-confirm").fill(word);
    await expect(page.locator("#delete-confirm-error")).toBeHidden();
    await send(page);
    await expect(page.locator("#delete-confirm")).toBeFocused();
    await expect(page.locator("#delete-confirm")).toHaveAttribute("aria-invalid", "true");
  }
  await page.locator("#delete-confirm").fill("DELETE");
  await page.locator("#delete-archive").uncheck();
  await send(page);
  await expect(page.locator("#delete-mixcloud")).toBeFocused();
  // Enter in the text field sends nothing either.
  await page.locator("#delete-archive").check();
  await page.locator("#delete-confirm").press("Enter");
  await page.waitForTimeout(400);
  expect(await removal(page, PUBLISHED)).toBeNull();
  await expectState(page, "Published");
});

for (const button of ["#delete-cancel", "#step-delete .close"]) {
  test(`${button} deletes nothing, returns the focus and empties the panel`, async ({ page }) => {
    await states["delete panel"](page);
    await confirmDelete(page);
    await page.locator(button).click();
    await expect(page.locator("#open-delete")).toBeFocused();
    await expect(page.locator("#open-delete")).toHaveAttribute("aria-expanded", "false");
    expect(await removal(page, PUBLISHED)).toBeNull();
    await page.locator("#open-delete").click();
    await expect(page.locator("#delete-confirm")).toHaveValue("");
    await expect(page.locator("#delete-mixcloud")).not.toBeChecked();
    await page.goBack();
    await expect(page.locator("#step-delete")).toBeHidden();
    await expect(page.locator("#open-delete")).toBeFocused();
  });
}

for (const [query, text] of [
  ["no-delete", "Error: This show cannot be deleted with this link."],
  ["delete-limit", "Error: You cannot delete more shows today. Please try again tomorrow."]
]) {
  test(`a refused deletion is explained: ${query}`, async ({ page }) => {
    await openWithShows(page, `?demo=${query}`);
    await selectEntry(page, PUBLISHED);
    await openPanel(page, "delete");
    await confirmDelete(page);
    await send(page);
    await expect(page.locator("#delete-error")).toHaveText(text);
    await expect(live(page)).toHaveText(text);
    await expect(page.locator("#delete-send")).toBeFocused();
    await expect(page.locator("#delete-confirm")).toHaveValue("DELETE");
    await expect(entry(page, PUBLISHED)).toContainText("Published");
  });
}

test("a show that is not published yet is withdrawn", async ({ page }) => {
  await states.processing(page);
  await expect(page.locator("#open-delete")).toHaveText("Withdraw upload");
  await openPanel(page, "delete");
  await expect(page.locator("#delete-title")).toHaveText("Withdraw upload");
  await expect(page.locator("#delete-text")).toHaveText("The station tries to stop it. If the show is already on Mixcloud, it stays published and you can delete it there.");
  await expect(page.locator("#step-delete .close")).toHaveAccessibleName("Close without withdrawing");
  await expect(page.locator("#delete-places")).toBeHidden();
  await confirmDelete(page, []);
  await send(page);
  await expectState(page, "Withdrawing");
  await expect(live(page)).toHaveText("Withdrawal requested. The station tries to stop the show. This can take up to an hour.");
  expect(await removal(page, PROCESSING)).toMatchObject({ places: [], withdraw: true });
  await page.waitForTimeout(4000);
  await page.locator("#show-view .refresh").click();
  await expectState(page, "Withdrawn");
  await expect(page.locator("#show-view .reason")).toHaveText("The show was not published.");
  await expect(page.locator("#show-view :is(button, a):visible")).toHaveText(["Remove from this list"]);
});

for (const [name, notice] of [["the station checks", false], ["the request is sent", true]]) {
  test(`the withdraw panel closes if the show was published in the meantime: ${name}`, async ({ page }) => {
    await states.processing(page);
    await openPanel(page, "delete");
    await confirmDelete(page, []);
    await page.waitForTimeout(4500); // published by now, but the page does not know it yet
    if (notice) await send(page);
    else await page.locator("#show-view .refresh").click();
    const text = 'The status has changed to "Published". The panel was closed and nothing was removed.';
    await expect(live(page)).toHaveText(text);
    await expect(page.locator("#show-view .message")).toHaveText(text);
    await expect(page.locator("#step-delete")).toBeHidden();
    await expect(page.locator("#show-title")).toBeFocused();
    await expectState(page, "Published");
    expect(await removal(page, PROCESSING)).toBeNull();
    await openPanel(page, "delete");
    await expect(page.locator("#delete-title")).toHaveText("Delete show");
    await expect(page.locator("#step-delete .close")).toHaveAccessibleName("Close without deleting");
    await expect(page.locator("#delete-confirm")).toHaveValue("");
  });
}

test("a failed show is deleted and removed from the list", async ({ page }) => {
  await openWithShows(page, "?demo=fast");
  await selectEntry(page, FAILED);
  await openPanel(page, "delete");
  await expect(page.locator("#delete-text")).toHaveText("This show was not published. The upload will be deleted.");
  await confirmDelete(page, []);
  await send(page);
  await expect(page.locator("#show-view .reason")).toHaveText("The upload is being deleted. This can take up to an hour.");
  await page.locator("#show-view .refresh").click();
  await expect(page.locator("#show-view .reason")).toHaveText("The upload was deleted.");
  await page.locator("#forget-show").click();
  await expect(entry(page, FAILED)).toHaveCount(0);
  await expect(page.locator("#uploads-list li")).toHaveCount(2);
  await expect(page.locator("#uploads-title")).toBeFocused();
  await expect(live(page)).toHaveText("Removed from this list.");
  await page.reload();
  await expect(page.locator("#uploads-list li")).toHaveCount(2);
});

test("the server gets one POST with the ticked places and the key of the link", async ({ page }) => {
  const id = "a".repeat(32);
  const sent = [];
  await page.addInitScript(({ show, name, key }) => {
    localStorage.setItem("chunt-upload:uploads", JSON.stringify([{ id: show, key, name, state: "published" }]));
  }, { show: id, name: NAME, key: OTHER_KEY });
  await openWithServer(page, (request, path) => {
    if (request.method() !== "GET") {
      sent.push({ method: request.method(), path, key: request.headers()["x-upload-key"], body: request.postDataJSON() });
      return { state: "requested" };
    }
    return { id, state: "published", name: NAME, url: null, places: ["mixcloud", "archive"], notice: null, reason: null, correction: null, details: { show: SHOW, date: "2026-12-21" } };
  });
  await selectEntry(page, id);
  await openPanel(page, "delete");
  await confirmDelete(page, ["archive"]);
  expect(sent).toEqual([]);
  await send(page);
  await expectState(page, "Deletion requested");
  expect(sent).toEqual([{ method: "POST", path: `/api/uploads/${id}/delete`, key: OTHER_KEY, body: { mixcloud: false, archive: true } }]);
});

test.describe("on the phone", () => {
  test.use({ viewport: { width: 375, height: 800 } });
  test("the panel is a screen of its own", async ({ page }) => {
    await states["delete panel"](page);
    await expect(page.locator("#detail")).toBeHidden();
    await expect(page.locator("#delete-title")).toBeFocused();
    await page.locator("#delete-cancel").click();
    await expect(page.locator("#open-delete")).toBeFocused();
    await openPanel(page, "delete");
    await confirmDelete(page);
    await send(page);
    await expect(page.locator("#show-title")).toBeFocused();
    await expectState(page, "Deletion requested");
  });
});
