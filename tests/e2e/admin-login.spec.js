// Login, session and locking of the admin page.
import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import {
  ADMIN_KEY, HOSTS, live, login, openAdmin, openHost, openLoggedIn, openRequest, openSection, openWithStation, PASSWORD, refuse, states
} from "./admin-helpers.js";
import { ORIGIN } from "./helpers.js";

const { vectors } = JSON.parse(readFileSync(new URL("../fixtures/admin-vectors.json", import.meta.url), "utf8"));
const loginError = (page) => page.locator("#password-error");
const storedKey = (page) => page.evaluate(() => localStorage.getItem("chunt-admin:key"));

async function expectLocked(page, text) {
  await expect(page.locator("#login-title")).toBeVisible();
  await expect(page.locator("#password")).toBeFocused();
  await expect(page.locator("#lock-reason")).toHaveText(text);
  await expect(page.locator("#password")).toHaveAccessibleDescription(new RegExp(text.slice(0, 20)));
  await expect(page.locator("#lock")).toBeHidden();
  await expect(page.locator("#sections")).toBeHidden();
  // Nothing of the session stays in the page.
  expect(await page.locator("body").evaluate((body) => body.textContent)).not.toMatch(/Fog Horn|example\.org|sayanne/);
}

test("without an admin link the page asks for it", async ({ page }) => {
  await openAdmin(page, "?demo=fast", "");
  await expect(page.locator("#nokey-title")).toBeVisible();
  await expect(page.locator("#view-nokey")).toContainText("This page is for the station.");
  await page.locator("#admin-link").fill("https://example.org/admin/#short");
  await page.locator("#nokey-form button").click();
  await expect(page.locator("#admin-link")).toBeFocused();
  await expect(page.locator("#admin-link")).toHaveAccessibleDescription(/This is not a complete admin link/);
  await page.locator("#admin-link").fill(`https://example.org/admin/#${ADMIN_KEY}`);
  await page.keyboard.press("Enter");
  await expect(page.locator("#password")).toBeFocused();
  expect(await storedKey(page)).toBe(ADMIN_KEY);
  await login(page);
  await expect(page.locator("#lock")).toBeVisible();
});

test("the key is taken out of the address and kept in the browser", async ({ page }) => {
  await openAdmin(page);
  expect(page.url()).toBe(`${ORIGIN}/admin/?demo=fast`);
  expect(await storedKey(page)).toBe(ADMIN_KEY);
  await page.goto(`${ORIGIN}/admin/?demo=fast`);
  await expect(page.locator("#password")).toBeFocused();
  expect(await page.evaluate(() => Object.keys(localStorage))).toEqual(["chunt-admin:key"]);
});

test("a short password is refused before anything is computed or sent", async ({ page }) => {
  const calls = await openWithStation(page);
  await page.evaluate(() => {
    window.computed = 0;
    const { deriveKey } = SubtleCrypto.prototype;
    SubtleCrypto.prototype.deriveKey = function (...args) { window.computed += 1; return deriveKey.apply(this, args); };
  });
  await login(page, "fifteen letters");
  await expect(loginError(page)).toHaveText("Error: The password has at least 16 characters.");
  await expect(page.locator("#password")).toBeFocused();
  expect(calls).toEqual([]);
  expect(await page.evaluate(() => window.computed)).toBe(0);
});

test("a wrong password and a wrong key give the same sentence", async ({ page }) => {
  const text = "Error: The admin link or the password is not correct.";
  await openAdmin(page);
  await login(page, `${PASSWORD}!`);
  await expect(loginError(page)).toHaveText(text);
  await expect(live(page)).toHaveText(text);
  await expect(page.locator("#password")).toBeFocused();
  await page.goto("about:blank");
  await openAdmin(page, "?demo=fast", "#wrong-key-0123456789abcdef");
  await login(page);
  await expect(loginError(page)).toHaveText(text);
  await page.locator("#other-link").click();
  await expect(page.locator("#nokey-title")).toBeFocused();
});

test("a block says for how long", async ({ page }) => {
  await openAdmin(page, "?demo=fast,blocked");
  await login(page);
  await expect(loginError(page)).toHaveText("Error: There were too many wrong attempts. Please try again in 60 minutes.");
});

test("the demo blocks after five wrong passwords", async ({ page }) => {
  await openAdmin(page, "?demo=fast,wrong-password");
  for (let i = 0; i < 5; i += 1) {
    await login(page);
    await expect(loginError(page)).toContainText("not correct");
    await page.locator("#password").fill("");
    await page.locator("#password").press("a"); // clears the message
    await expect(loginError(page)).toBeHidden();
  }
  await login(page);
  await expect(loginError(page)).toContainText("too many wrong attempts");
});

test("a lost connection at the login is explained", async ({ page }) => {
  await openWithStation(page, (step) => (step === "login" ? null : undefined));
  await login(page);
  await expect(loginError(page)).toContainText("There is no connection to the server.");
});

test("the login sends the proof and the key, and later requests only the session", async ({ page }) => {
  const [{ password, admin_key: key, proof }] = vectors;
  const calls = await openWithStation(page, undefined, `#${key}`);
  await login(page, password);
  await expect(live(page)).toHaveText("You are logged in.");
  await expect(page.locator("header :is(h1, p, button):visible")).toHaveText(["ChuntFM uploads Station", "Lock"]);
  await expect(page.locator("#sections-title")).toBeFocused();
  await expect(page.locator("#password")).toHaveValue("");
  expect(calls[0]).toMatchObject({ step: "login", method: "POST", body: { proof } });
  expect(calls[0].headers["x-admin-key"]).toBe(key);
  expect(calls.slice(1).map(({ step }) => step).sort()).toEqual(["hosts", "overview"]);
  for (const { headers } of calls.slice(1)) {
    expect(headers["x-admin-session"]).toBe("test-session");
    expect(headers["x-admin-key"]).toBeUndefined();
  }
});

test("the password can be shown and pasted", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await openAdmin(page);
  await expect(page.locator("#password")).toHaveAttribute("type", "password");
  await expect(page.locator("#password")).toHaveAttribute("autocomplete", "current-password");
  await page.evaluate((text) => navigator.clipboard.writeText(text), PASSWORD);
  await page.locator("#password").press("ControlOrMeta+v");
  await expect(page.locator("#password")).toHaveValue(PASSWORD);
  await page.getByLabel("Show password").check();
  await expect(page.locator("#password")).toHaveAttribute("type", "text");
  await page.locator("#password").press("Enter");
  await expect(page.locator("#lock")).toBeVisible();
});

test("Lock hides everything at once, and the login leads back to the same place", async ({ page }) => {
  await openLoggedIn(page);
  await openRequest(page, "Fog Horn Hour");
  await page.locator("#reason").fill("Half a sentence");
  await page.locator("#lock").click();
  await expectLocked(page, "The page is locked. Enter the password to open it again.");
  await expect(live(page)).toHaveText("The page is locked. Enter the password to open it again.");
  expect(await page.locator("#reason").inputValue()).toBe("");
  await page.goBack(); // the history does not open the page
  await login(page);
  await expect(page.locator("#request-title")).toBeFocused();
  await expect(page.locator("#reason")).toHaveValue("Half a sentence");
});

const logouts = (calls) => calls.filter(({ step }) => step === "logout");

for (const [name, isIdle, answer] of [
  ["by the button", false, undefined], ["after idle time", true, undefined],
  ["without a connection", false, null], ["although the server fails", false, refuse(503, "unavailable")]
]) {
  test(`locking ends the session on the server: ${name}`, async ({ page }) => {
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    if (isIdle) await page.clock.install();
    const [{ password, admin_key: key, proof, approval_secret: secret }] = vectors;
    const calls = await openWithStation(page, (step) => (step === "logout" ? answer : undefined), `#${key}`);
    await login(page, password);
    await expect(page.locator("#lock")).toBeVisible();
    if (isIdle) await page.clock.runFor(30 * 60000 + 10000);
    else await page.locator("#lock").click();
    const text = isIdle ? "The page was locked after 30 minutes" : "The page is locked.";
    await expect(page.locator("#lock-reason")).toContainText(text);
    await expect.poll(() => logouts(calls).length).toBe(1);
    const [{ method, body, headers }] = logouts(calls);
    expect(method).toBe("POST");
    expect(body).toBeNull();
    expect(headers["x-admin-session"]).toBe("test-session");
    for (const value of [key, password, proof, secret]) expect(JSON.stringify(headers)).not.toContain(value);
    await expect(page.locator("#lock-reason")).toContainText(text);
    await expect(page.locator("#password-error")).toBeHidden();
    await expect(page.locator("#password")).toBeFocused();
    expect(errors).toEqual([]);
  });
}

test("the page locks before the server has answered", async ({ page }) => {
  await openWithStation(page);
  await page.route("**/api/admin/logout", () => {}); // never answers
  await login(page);
  await page.locator("#lock").click();
  await expect(page.locator("#password")).toBeFocused();
  await login(page);
  await expect(page.locator("#lock")).toBeVisible();
});

test("another admin link ends the session, a session that has ended is left alone", async ({ page }) => {
  let isExpired = false;
  const calls = await openWithStation(page, (step) => (isExpired && step === "overview" ? refuse(401, "session_expired") : undefined));
  await login(page);
  await expect(page.locator("#lock")).toBeVisible();
  await page.evaluate(() => { location.hash = "demo-admin-another-key-000000"; });
  await expect.poll(() => logouts(calls).length).toBe(1);
  await login(page);
  await expect(page.locator("#lock")).toBeVisible();
  await openSection(page, "requests");
  isExpired = true;
  await page.locator("#section-requests .refresh").click();
  await expect(page.locator("#lock-reason")).toContainText("The session has ended.");
  expect(logouts(calls).length).toBe(1);
});

test("the demo refuses a session that was ended", async ({ page }) => {
  await openAdmin(page);
  const codes = await page.evaluate(async ([key, password]) => {
    const { createClient } = await import("/admin/demo/demo-api.js");
    const { deriveSecrets } = await import("/admin/js/signing.js");
    const client = createClient({ key });
    await client.login((await deriveSecrets(password, key)).proof);
    await client.overview();
    const answers = [await client.logout(), await client.logout()];
    return [...answers, await client.overview().catch(({ code }) => code), await client.link("Pola").catch(({ code }) => code)];
  }, [ADMIN_KEY, PASSWORD]);
  expect(codes).toEqual([{}, {}, "session_expired", "session_expired"]);
});

test("a reload locks the page", async ({ page }) => {
  await openLoggedIn(page);
  await openSection(page, "hosts");
  await page.reload();
  await expectLocked(page, "Enter the password.");
});

test("30 minutes without activity lock the page, with a warning before", async ({ page }) => {
  await page.clock.install();
  await openLoggedIn(page);
  await openHost(page, "Pola");
  await page.locator("#show-link").click();
  await expect(page.locator("#link-text")).toBeVisible();
  await page.clock.runFor(27 * 60000);
  await expect(page.locator("#lock-note")).toBeHidden();
  await page.clock.runFor(70000);
  await expect(page.locator("#lock-note")).toContainText("This page locks in 2 minutes because nothing was done.");
  await expect(live(page)).toHaveText("This page locks in 2 minutes because nothing was done.");
  await page.clock.runFor(120000);
  await expectLocked(page, "The page was locked after 30 minutes without activity. Enter the password to open it again.");
  expect(await page.locator("body").evaluate((body) => body.textContent)).not.toContain("demo-host-");
});

test("activity and the button of the warning keep the page open", async ({ page }) => {
  await states["lock warning"](page);
  await page.locator("#requests-title").focus();
  await page.keyboard.press("a");
  await expect(page.locator("#lock-note")).toBeHidden();
  await page.clock.runFor(28 * 60000 + 10000);
  await expect(page.locator("#lock-note")).toBeVisible();
  for (let i = 0; i < 40; i += 1) {
    await page.keyboard.press("Shift+Tab");
    if (await page.evaluate(() => document.activeElement.id === "stay")) break;
  }
  await expect(page.locator("#stay")).toBeFocused();
  await page.clock.runFor(10000);
  await expect(page.locator("#stay")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("#lock-note")).toBeHidden();
  await expect(page.locator("#requests-title")).toBeFocused();
  await page.clock.runFor(27 * 60000);
  await expect(page.locator("#lock")).toBeVisible();
});

test("a computer that was asleep locks the page at the first key", async ({ page }) => {
  await page.clock.install();
  const calls = await openWithStation(page);
  await login(page);
  await expect(page.locator("#lock")).toBeVisible();
  await openRequest(page, "Müde Töne");
  await page.evaluate(() => { const { now } = Date; Date.now = () => now() + 40 * 60000; });
  await page.locator("#refuse").focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#password")).toBeFocused();
  expect(calls.some(({ step }) => step === "decisions")).toBe(false);
});

test("a session that ends on the server locks the page and keeps what was typed", async ({ page }) => {
  await openLoggedIn(page, "?demo=fast,session-expired");
  await openRequest(page, "Night Bus Tapes");
  await page.locator("#reason").fill("Too quiet.");
  await page.locator("#refuse").click();
  await expectLocked(page, "The session has ended. Enter the password to open the page again.");
  await login(page);
  await expect(page.locator("#reason")).toHaveValue("Too quiet.");
  await page.locator("#refuse").click();
  await expect(page.locator("#message")).toContainText("was refused");
});

test("the end of the session is announced before it comes", async ({ page }) => {
  await page.clock.install();
  const start = await page.evaluate(() => Date.now());
  await openWithStation(page, (step) => (step === "login" ? { session: "s", expires: new Date(start + 600000).toISOString() } : undefined));
  await login(page);
  await expect(page.locator("#lock")).toBeVisible();
  await page.clock.runFor(8 * 60000 + 6000);
  await expect(page.locator("#lock-note")).toContainText("The session ends in 2 minutes. What you have typed is kept.");
  await expect(page.locator("#stay")).toBeHidden();
  await page.clock.runFor(120000);
  await expect(page.locator("#lock-reason")).toContainText("The session has ended.");
});

test("another admin link in the same tab locks the page and replaces the key", async ({ page }) => {
  await openLoggedIn(page);
  await page.evaluate(() => { location.hash = "demo-admin-another-key-000000"; });
  await expect(page.locator("#password")).toBeFocused();
  expect(await storedKey(page)).toBe("demo-admin-another-key-000000");
  expect(page.url()).not.toContain("another");
  await login(page);
  await expect(page.locator("#sections-title")).toBeFocused();
});

test("password, approval secret and links stay where they belong", async ({ page }) => {
  const [{ password, admin_key: key, approval_secret: secret }] = vectors;
  const link = "https://example.org/#host-link-0123456789abcdef";
  const foreign = [];
  page.on("request", (request) => { if (!request.url().startsWith(ORIGIN)) foreign.push(request.url()); });
  const calls = await openWithStation(page, (step) => (step === "hosts/link" ? { link } : undefined), `#${key}`);
  await login(page, password);
  await expect(page.locator("#lock")).toBeVisible();
  await openRequest(page, "Müde Töne");
  await page.locator("#refuse").click();
  await expect(page.locator("#message")).toContainText("was refused");
  const shown = () => page.evaluate(() => document.documentElement.outerHTML + [...document.querySelectorAll("input")].map((input) => input.value));
  await openHost(page, "Pola");
  expect(await shown()).not.toContain("host-link-");
  expect(calls.some(({ step }) => step === "hosts/link")).toBe(false);
  await page.locator("#show-link").click();
  await expect(page.locator("#link-text")).toHaveText(link);
  await page.locator("#panel-host .close").click();
  expect(await shown()).not.toContain("host-link-");

  const saved = await page.evaluate(async () => JSON.stringify([{ ...localStorage }, { ...sessionStorage }, history.state, document.cookie, await indexedDB.databases()]));
  const sent = JSON.stringify(calls);
  for (const text of [saved, sent]) {
    expect(text).not.toContain(password);
    expect(text).not.toContain(secret);
  }
  expect(saved).not.toContain("test-session");
  expect(saved).not.toContain("Pola");
  expect(foreign).toEqual([]);
  expect(new Set(calls.map(({ method }) => method))).toEqual(new Set(["POST", "GET"]));
  expect(HOSTS.hosts.length).toBe(1);
});

test("a server that fails after the login is explained", async ({ page }) => {
  let isBack = false;
  await openWithStation(page, (step) => (!isBack && step !== "login" ? refuse(503, "unavailable") : undefined));
  await login(page);
  await expect(page.locator("#lock")).toBeVisible();
  await expect(live(page)).toContainText("The lists could not be loaded.");
  await openSection(page, "requests");
  await expect(page.locator("#requests-empty")).toHaveText("The requests are not loaded.");
  isBack = true;
  await page.locator("#section-requests .refresh").click();
  await expect(page.locator("#message")).toHaveText("The lists are up to date.");
  await expect(page.locator("#deletion-list li")).toHaveCount(1);
});
