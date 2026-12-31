import { closeSync, existsSync, mkdirSync, openSync, renameSync, writeSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect } from "@playwright/test";

export const ORIGIN = "http://localhost:8765";
export const KEY = "demo-key-0123456789abcdef";
export const OTHER_KEY = "other-key-0123456789abcdef";
export const SHOW = "Malearic Mondays w/ sayanne";
export const screens = fileURLToPath(new URL("../results/screens/", import.meta.url));

// ---------- Audio fixtures ----------

// Writes a PCM WAV file with a quiet 220 Hz tone, in blocks of ten seconds.
function wav(name, { seconds, rate, bits }) {
  const folder = fileURLToPath(new URL("../fixtures/", import.meta.url));
  const path = folder + name;
  if (existsSync(path)) return path;
  mkdirSync(folder, { recursive: true });
  const width = bits / 8;
  const size = seconds * rate * width;
  const header = Buffer.alloc(44);
  header.write("RIFF", 0);
  header.writeUInt32LE(36 + size, 4);
  header.write("WAVEfmt ", 8);
  header.writeUInt32LE(16, 16);
  header.writeUInt16LE(1, 20); // PCM
  header.writeUInt16LE(1, 22); // mono
  header.writeUInt32LE(rate, 24);
  header.writeUInt32LE(rate * width, 28);
  header.writeUInt16LE(width, 32);
  header.writeUInt16LE(bits, 34);
  header.write("data", 36);
  header.writeUInt32LE(size, 40);
  const block = Buffer.alloc(10 * rate * width);
  for (let i = 0; i < 10 * rate; i += 1) {
    const value = Math.sin((2 * Math.PI * 220 * i) / rate) * 0.1;
    if (bits === 8) block.writeUInt8(Math.round(128 + value * 127), i);
    else block.writeInt16LE(Math.round(value * 32767), i * 2);
  }
  const target = openSync(`${path}.part`, "w");
  writeSync(target, header);
  for (let i = 0; i < seconds / 10; i += 1) writeSync(target, block);
  closeSync(target);
  renameSync(`${path}.part`, path);
  return path;
}

export const shortWav = () => wav("60-seconds.wav", { seconds: 60, rate: 44100, bits: 16 }); // 5.3 MB, six parts
export const longWav = () => wav("3-hours.wav", { seconds: 3 * 3600, rate: 8000, bits: 8 }); // 86 MB

// ---------- Steps ----------

export async function openPage(page, query = "?demo=fast", hash = `#${KEY}`) {
  await page.goto(`/${query}${hash}`);
  await expect(page.locator("#loading")).toBeHidden();
}

export const entry = (page, id) => page.locator(`#uploads-list li[data-id="${id}"] .entry`);

// Selects an entry of the list. In one column the list has to be opened first.
export async function selectEntry(page, id) {
  if (!(await page.locator("#uploads").isVisible())) await page.locator("#go-back").click();
  await entry(page, id).click();
}

// Leaves the panel. Its button depends on the width.
export async function closePanel(page) {
  await page.locator(".side .panel-done:visible, .side .close:visible").first().click();
  await expect(page.locator(".side:visible")).toHaveCount(0);
}

// In one column the form is behind its entry in the list.
export async function openDraft(page) {
  if (!(await page.locator("#step-file").isVisible())) await selectEntry(page, "draft");
  await expect(page.locator("#step-file")).toBeVisible();
}

export async function chooseFile(page, path = shortWav()) {
  await openDraft(page);
  await page.locator("#file").setInputFiles(path);
  await expect(page.locator("#open-sound")).toBeEnabled();
}

export async function openPanel(page, name) {
  const panel = { sound: "#step-edit", name: "#step-name", delete: "#step-delete" }[name];
  if (!(await page.locator(panel).isVisible())) await page.locator(`#open-${name}`).click();
  await expect(page.locator(panel)).toBeVisible();
}

export async function fillDetails(page) {
  await page.locator("#show").fill(SHOW);
  await page.locator("#date").fill("2026-12-21");
}

export async function check(page) {
  if (!(await page.locator("#to-review").isVisible())) await closePanel(page);
  await page.locator("#to-review").click();
  await expect(page.locator("#review-title")).toBeVisible();
}

export async function pressUpload(page) {
  await check(page);
  await page.locator("#upload").click();
}

// Uploads the short file and waits until the transfer is complete.
export async function upload(page) {
  await chooseFile(page);
  await fillDetails(page);
  await pressUpload(page);
  await expect(page.locator("#progress-title")).toHaveText("Upload complete", { timeout: 30_000 });
}

// Opens the show at the top of the list and asks for its state.
export async function checkStatus(page) {
  const id = await page.locator("#uploads-list li").first().getAttribute("data-id");
  await selectEntry(page, id);
  // The page asks by itself for the details that it does not know yet. After that a published show has no button any more.
  await expect(page.locator("#show-details")).toBeVisible();
  const button = page.locator("#show-view .refresh");
  if (await button.isVisible()) await button.click();
  return id;
}

export const expectState = (page, word) => expect(page.locator("#show-state")).toHaveText(`Status: ${word}`);

export async function publish(page) {
  await upload(page);
  const id = await checkStatus(page);
  await expectState(page, "Published");
  return id;
}

// ---------- Stored shows ----------

export const PUBLISHED = "published-show-0123456789";
export const PROCESSING = "processing-show-0123456789";
export const FAILED = "failed-show-0123456789";

// The browser refuses to save the data of the page.
export const blockStorage = (page) => page.addInitScript(() => {
  const { setItem } = Storage.prototype;
  Storage.prototype.setItem = function (name, value) {
    if (name.startsWith("chunt-upload:")) throw new DOMException("blocked", "QuotaExceededError");
    setItem.call(this, name, value);
  };
});

// Puts three earlier uploads into the browser before the page is opened. result changes what became of the published one,
// targets where its host wanted it.
export async function openWithShows(page, query = "?demo=", result = null, targets = undefined) {
  await page.addInitScript(({ result, targets, published, processing, failed, show }) => {
    if (localStorage.getItem("chunt-upload:uploads")) return;
    const details = (name, date) => ({
      show: name, date, description: "Slow songs for a slow day.", tags: ["balearic", "downtempo"],
      tracklist: [{ start: 40, artist: "Artist One", title: "First Title" }, { start: null, artist: "Artist Two", title: "Second Title" }]
    });
    const shows = [
      { id: processing, finished: Date.now() - 4500, details: details("Fog Horn Hour", "2026-12-18") },
      { id: published, finished: 1, targets, ...(result && { settled: { state: "published", ...result } }), details: { ...details(show, "2026-12-21"), hosts: ["anna_dub", "new-fog"] } },
      { id: failed, finished: 1, fails: true, details: details("Tape Loops & Tea", "2026-12-11") }
    ];
    for (const item of shows) localStorage.setItem(`chunt-upload-demo:${item.id}`, JSON.stringify({ size: 1, jobs: [], ...item }));
    localStorage.setItem("chunt-upload:uploads", JSON.stringify(shows.map(({ id, details: { show: name, date } }) =>
      ({ id, name: `${name} @ ChuntFM ${date}`, state: "waiting" }))));
  }, { result, targets, published: PUBLISHED, processing: PROCESSING, failed: FAILED, show: SHOW });
  await openPage(page, query);
  // The fast demo publishes everything at once.
  await expect(entry(page, PROCESSING)).toContainText(query.includes("fast") ? "Published" : "Processing");
  if (!result) await expect(entry(page, PUBLISHED)).toContainText("Published");
  await expect(entry(page, FAILED)).toContainText("Not published");
}

const CONFIG = {
  station: "ChuntFM", host: "Pola", max_file_bytes: 1e9, max_name_chars: 100, max_hours: 8, min_seconds: 30, part_bytes: 1e8,
  formats: ["mp3", "wav"], jingles: [], allow_edits: true, manages_archive: true
};
// The answer of the server to a refused request
export const refuse = (status, error, message = "") => ({ status, error, message });

// Opens the page with a server instead of the demo. answer(request, path) gives the JSON for each request, or null for
// a lost connection. config changes the settings, or refuses them. uploads is the stored list. listed(request) gives the
// answer to the request for the list of shows.
export async function openWithServer(page, answer, { config = {}, uploads = [], listed = () => ({ uploads: [] }), hash = `#${KEY}` } = {}) {
  const reply = (route, json) => (json === null ? route.abort() : route.fulfill({ json, ...(json.error && { status: json.status }) }));
  await page.addInitScript((list) => {
    if (list.length && !localStorage.getItem("chunt-upload:uploads")) localStorage.setItem("chunt-upload:uploads", JSON.stringify(list));
  }, uploads);
  await page.route("**/config.js", (route) => route.fulfill({
    contentType: "text/javascript", body: `window.UPLOAD_CONFIG = { api: "${ORIGIN}/api", contact: "mail@chunt.org", demo: "" };`
  }));
  await page.route("**/schedule/previous**", (route) => route.fulfill({ json: [] }));
  await page.route("**/api/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/uploads" && route.request().method() === "GET") return Promise.resolve(listed(route.request())).then((json) => reply(route, json));
    if (path !== "/api/config") return reply(route, answer(route.request(), path));
    return reply(route, typeof config === "function" ? config(route.request(), CONFIG) : config.error ? config : { ...CONFIG, ...config });
  });
  await openPage(page, "", hash);
}

// Fills the open delete panel completely.
export async function confirmDelete(page, places = ["mixcloud", "archive"], word = "DELETE") {
  for (const place of places) await page.locator(`#delete-${place}`).check();
  await page.locator("#delete-confirm").fill(word);
}

// ---------- States of the page ----------

const draft = async (page) => {
  await openPage(page);
  await chooseFile(page);
  await fillDetails(page);
};

export const states = {
  "no key": (page) => openPage(page, "?demo=fast", ""),
  "invalid key": (page) => openPage(page, "?demo=invalid-key"),
  unavailable: async (page) => {
    await openPage(page, "?demo=unavailable");
    await openDraft(page);
  },
  "list with shows": (page) => openWithShows(page),
  "list without shows": (page) => openPage(page),
  empty: async (page) => {
    await openPage(page);
    await openDraft(page);
  },
  editing: draft,
  "sound panel": async (page) => {
    await draft(page);
    await openPanel(page, "sound");
  },
  "name panel": async (page) => {
    await draft(page);
    await openPanel(page, "name");
    await page.locator("#custom-name-on").check();
    await expect(page.locator("#custom-name")).toBeVisible();
  },
  errors: async (page) => {
    await openPage(page);
    await chooseFile(page);
    await openPanel(page, "sound");
    await page.locator("#start").fill("abc");
    await closePanel(page);
    await page.locator("#tracklist").fill("no time");
    await page.locator("#hosts").fill("no name");
    await page.locator("#to-review").click();
    await expect(page.locator("#error-summary")).toBeVisible();
    await expect(page.locator("#error-summary li")).toHaveCount(5);
  },
  "restream only": async (page) => {
    await draft(page);
    await page.locator("#target-mixcloud").uncheck();
    await expect(page.locator("#targets-hint")).toBeVisible();
  },
  "no place": async (page) => {
    await states["restream only"](page);
    await page.locator("#target-archive").uncheck();
    await page.locator("#to-review").click();
    await expect(page.locator("#target-mixcloud-error")).toBeVisible();
  },
  check: async (page) => {
    await draft(page);
    await check(page);
  },
  // The second part fails twice, so the page stays in this state for several seconds.
  uploading: async (page) => {
    await openPage(page, "?demo=fail-part");
    await chooseFile(page, longWav());
    await fillDetails(page);
    await pressUpload(page);
    await expect(page.locator("#retry-now")).toBeVisible();
  },
  "cancel question": async (page) => {
    await states.uploading(page);
    await page.locator("#cancel-upload").click();
    await expect(page.locator("#cancel-upload-confirm")).toBeVisible();
  },
  complete: async (page) => {
    await openPage(page);
    await upload(page);
  },
  processing: async (page) => {
    await openWithShows(page);
    await selectEntry(page, PROCESSING);
    await expectState(page, "Processing");
    await expect(page.locator("#show-details")).toBeVisible();
  },
  published: async (page) => {
    await openWithShows(page);
    await selectEntry(page, PUBLISHED);
    await expectState(page, "Published");
    await expect(page.locator("#show-details")).toBeVisible();
    await expect(page.locator("#hosts-note")).toBeVisible();
  },
  failed: async (page) => {
    await openWithShows(page);
    await selectEntry(page, FAILED);
    await expectState(page, "Not published");
    await expect(page.locator("#show-details")).toBeVisible();
  },
  "delete panel": async (page) => {
    await states.published(page);
    await openPanel(page, "delete");
  },
  "delete errors": async (page) => {
    await states["delete panel"](page);
    await page.locator("#delete-send").click();
    await expect(page.locator("#delete-confirm-error")).toBeVisible();
  },
  "delete refused": async (page) => {
    await openWithShows(page, "?demo=no-delete");
    await selectEntry(page, PUBLISHED);
    await openPanel(page, "delete");
    await confirmDelete(page);
    await page.locator("#delete-send").click();
    await expect(page.locator("#delete-error")).toBeVisible();
  },
  deleting: async (page) => {
    await states["delete panel"](page);
    await confirmDelete(page);
    await page.locator("#delete-send").click();
    await expectState(page, "Deletion requested");
  },
  "not on Mixcloud": async (page) => {
    await openWithShows(page, "?demo=fast", { places: ["archive"], notice: "mixcloud_refused", reason: "This audio is already on Mixcloud" });
    await selectEntry(page, PUBLISHED);
    await expectState(page, "Not on Mixcloud");
  },
  "removed on Mixcloud": async (page) => {
    await openPage(page, "?demo=fast,mixcloud-gone");
    const item = page.locator("#uploads-list .entry", { hasText: "Slow Boat" });
    await expect(item).toHaveCount(1);
    await item.evaluate((button) => button.click());
    await expectState(page, "Not on Mixcloud");
    await expect(page.locator("#show-details")).toBeVisible();
  },
  "published in the restream only": async (page) => {
    await openWithShows(page, "?demo=fast", { places: ["archive"] }, ["archive"]);
    await selectEntry(page, PUBLISHED);
    await expectState(page, "Published");
    await expect(page.locator("#show-details")).toBeVisible();
  },
  "not in the restream": async (page) => {
    await openWithShows(page, "?demo=fast", { places: ["mixcloud"], notice: "deletion_refused", reason: "The show is part of a series." });
    await selectEntry(page, PUBLISHED);
    await openPanel(page, "delete");
    await expect(page.locator("#delete-mixcloud")).toBeVisible();
  },
  "waiting for approval": async (page) => {
    await openPage(page, "?demo=needs-approval,");
    await upload(page);
    await page.locator("#uploads-list .entry").first().evaluate((button) => button.click());
    await expectState(page, "Waiting for approval");
  },
  "notes in the list": async (page) => {
    await blockStorage(page);
    await openPage(page);
    await expect(page.locator("#storage-note")).toBeVisible();
  },
  deleted: async (page) => {
    await openWithShows(page, "?demo=fast");
    await selectEntry(page, PUBLISHED);
    await openPanel(page, "delete");
    await confirmDelete(page);
    await page.locator("#delete-send").click();
    await page.locator("#show-view .refresh").click();
    await expectState(page, "Deleted");
  },
  "withdraw panel": async (page) => {
    await states.processing(page);
    await openPanel(page, "delete");
  },
  correction: async (page) => {
    await states.published(page);
    await page.locator("#show-view .edit").click();
    await expect(page.locator("#view-correction")).toBeVisible();
  },
  "correction, name panel": async (page) => {
    await states.correction(page);
    await openPanel(page, "name");
  }
};
