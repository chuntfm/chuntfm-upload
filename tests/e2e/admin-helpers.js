import { expect } from "@playwright/test";
import { refuse } from "./helpers.js";

export const ADMIN_KEY = "demo-admin-0123456789abcdef";
export const PASSWORD = "correct horse battery staple"; // test value

export const live = (page) => page.locator("#live");
export const section = (page, name) => page.locator(`#section-${name}`);
export const row = (page, text) => page.locator("#detail .rows .entry").filter({ hasText: text });
export const hostRow = (page, name) => page.locator("#hosts-rows button").filter({ hasText: new RegExp(`^${name}$`) });

export async function openAdmin(page, query = "?demo=fast", hash = `#${ADMIN_KEY}`) {
  await page.goto(`/admin/${query}${hash}`);
  await expect(page.locator("#loading")).toBeHidden();
}

export async function login(page, password = PASSWORD) {
  await page.locator("#password").fill(password);
  await page.locator("#login").click();
}

export async function openLoggedIn(page, query) {
  await openAdmin(page, query);
  await login(page);
  await expect(page.locator("#lock")).toBeVisible();
}

// In one column the sections are a screen of their own.
export async function openSection(page, name) {
  if (!(await page.locator("#sections").isVisible())) await page.locator("#go-back").click();
  await page.locator(`#go-${name}`).click();
  await expect(page.locator(`#${name}-title`)).toBeFocused();
}

export async function openRequest(page, text) {
  await openSection(page, "requests");
  await row(page, text).click();
  await expect(page.locator("#request-title")).toBeFocused();
}

export async function openHost(page, name) {
  await openSection(page, "hosts");
  await hostRow(page, name).click();
  await expect(page.locator("#host-title")).toHaveText(name);
  await expect(page.locator("#host-title")).toBeFocused();
}

// ---------- A server instead of the demo ----------

export const REQUEST = {
  number: 7, kind: "deletion", name: "Müde Töne w/ Åse @ ChuntFM 2026-12-21", host: "Pola", mixcloud_key: "/chuntfm/muede-toene/",
  places: ["mixcloud", "archive"], length: null, asked: "2026-12-25T10:00:00Z"
};
export const HOST = { name: "Pola", mail: "pola@example.org", link_date: "2026-11-02", last_upload: null, uploads: 0, needs_approval: false, revoked: false };
export const OVERVIEW = {
  requests: [REQUEST], shows: [], messages: [], system: { free_bytes: 2e11, last_run: "2026-12-25T12:00:00Z", problems: [] }, counts: { requests: 1, attention: 0 }
};
export const HOSTS = { hosts: [HOST], mails_left: 20, mails_per_day: 20 };

// answer(step, body, request) gives the JSON for a request, null for a lost connection, or undefined for the usual answer.
// Returns all requests that were made.
export async function openWithStation(page, answer = () => undefined, hash = `#${ADMIN_KEY}`) {
  const calls = [];
  const usual = { login: { session: "test-session", expires: new Date(Date.now() + 12 * 3600000).toISOString() }, overview: OVERVIEW, hosts: HOSTS };
  await page.route("**/config.js", (route) => route.fulfill({
    contentType: "text/javascript", body: 'window.UPLOAD_CONFIG = { api: "http://localhost:8765/api", contact: "mail@chunt.org", demo: "" };'
  }));
  await page.route("**/api/**", (route) => {
    const request = route.request();
    const step = new URL(request.url()).pathname.replace("/api/admin/", "");
    const body = request.postDataJSON();
    calls.push({ step, method: request.method(), body, headers: request.headers() });
    const given = answer(step, body, request);
    if (given === null) return route.abort();
    const json = given ?? usual[step] ?? {};
    return route.fulfill({ json, ...(json.error && { status: json.status }) });
  });
  await openAdmin(page, "", hash);
  return calls;
}
export { refuse };

// ---------- States for the checks of the look and of accessibility ----------

export const states = {
  "no admin link": (page) => openAdmin(page, "?demo=fast", ""),
  "wrong admin link": async (page) => {
    await states["no admin link"](page);
    await page.locator("#admin-link").fill("nothing");
    await page.keyboard.press("Enter");
    await expect(page.locator("#admin-link-error")).toBeVisible();
  },
  login: (page) => openAdmin(page),
  "wrong password": async (page) => {
    await openAdmin(page);
    await login(page, "short");
    await expect(page.locator("#password-error")).toBeVisible();
  },
  overview: (page) => openLoggedIn(page),
  requests: async (page) => {
    await openLoggedIn(page);
    await openSection(page, "requests");
  },
  "no requests": async (page) => {
    await openWithStation(page, (step) => (step === "overview" ? { ...OVERVIEW, requests: [], counts: { requests: 0, attention: 0 } } : step === "hosts" ? { ...HOSTS, hosts: [] } : undefined));
    await login(page);
    await expect(page.locator("#lock")).toBeVisible();
    await openSection(page, "requests");
    await expect(page.locator("#requests-empty")).toBeVisible();
  },
  deletion: async (page) => {
    await openLoggedIn(page);
    await openRequest(page, "Fog Horn Hour");
  },
  "deletion question": async (page) => {
    await states.deletion(page);
    await page.locator("#approve").click();
    await expect(page.locator("#request-question")).toBeVisible();
  },
  "show to approve": async (page) => {
    await openLoggedIn(page);
    await openRequest(page, "Night Bus Tapes");
  },
  "refused decision": async (page) => {
    await openLoggedIn(page, "?demo=fast,unreachable");
    await openRequest(page, "Night Bus Tapes");
    await page.locator("#refuse").click();
    await expect(page.locator("#request-error")).toBeVisible();
  },
  decided: async (page) => {
    await states["show to approve"](page);
    await page.locator("#approve").click();
    await expect(page.locator("#message")).toBeVisible();
  },
  shows: async (page) => {
    await openLoggedIn(page);
    await openSection(page, "shows");
  },
  "message dismissed": async (page) => {
    await states.shows(page);
    await page.locator("#messages-list button").first().click();
    await expect(page.locator("#message")).toBeVisible();
  },
  "shows, second server unreachable": async (page) => {
    await openLoggedIn(page, "?demo=fast,unreachable");
    await openSection(page, "shows");
    await expect(page.locator("#problems")).toBeVisible();
  },
  hosts: async (page) => {
    await openLoggedIn(page);
    await openSection(page, "hosts");
  },
  host: async (page) => {
    await openLoggedIn(page);
    await openHost(page, "Pola");
  },
  "host without mail address": async (page) => {
    await openLoggedIn(page);
    await openHost(page, "Kiosk Kollektiv");
  },
  "link shown": async (page) => {
    await states.host(page);
    await page.locator("#show-link").click();
    await expect(page.locator("#link-text")).toBeVisible();
  },
  "link question": async (page) => {
    await states.host(page);
    await page.locator("#revoke-link").click();
    await expect(page.locator("#host-question")).toBeVisible();
  },
  "revoked link": async (page) => {
    await openLoggedIn(page, "?demo=fast,unreachable");
    await openHost(page, "Pola");
    await page.locator("#revoke-link").click();
    await page.locator("#host-question-yes").click();
    await expect(page.locator("#revoked-note")).toBeVisible();
  },
  "new host": async (page) => {
    await openLoggedIn(page);
    await openSection(page, "hosts");
    await page.locator("#open-add").click();
    await page.locator("#add-mail").fill("no address");
    await page.locator("#add-host").click();
    await expect(page.locator("#add-name-error")).toBeVisible();
  },
  "lock warning": async (page) => {
    await page.clock.install();
    await openLoggedIn(page);
    await openSection(page, "requests");
    await page.clock.fastForward(28 * 60000 + 10000);
    await expect(page.locator("#lock-note")).toBeVisible();
  }
};
