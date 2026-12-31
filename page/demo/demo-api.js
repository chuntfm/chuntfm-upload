// Demo client: same interface as js/api.js, without a server.
import { ApiError, handleOf, isHandle } from "../js/api.js";
import { publishedName } from "../js/naming.js";
import { targetsOf } from "../js/targets.js";

const PREFIX = "chunt-upload-demo:";
const switches = new Set(new URLSearchParams(location.search).getAll("demo").flatMap((value) => value.split(",")));
const fast = switches.has("fast");
const pause = (ms) => new Promise((resolve) => setTimeout(resolve, fast ? 0 : ms));
const file = (path) => fetch(new URL(path, import.meta.url));
let failures = 0;

const save = (item) => localStorage.setItem(PREFIX + item.id, JSON.stringify(item));

function load(id) {
  const text = localStorage.getItem(PREFIX + id);
  if (!text) throw new ApiError(404, "not_found", "This upload is not known.");
  return JSON.parse(text);
}

const allItems = () => Object.keys(localStorage).filter((name) => name.startsWith(PREFIX))
  .map((name) => JSON.parse(localStorage.getItem(name)));

// Finds the ID that belongs to a handle. Everything else stays as it is.
async function idOf(name) {
  if (!isHandle(name)) return name;
  for (const { id } of allItems()) if (await handleOf(id) === name) return id;
  return name;
}

// The answer for a browser that does not know the ID of the show
async function withoutIds({ id, correction, ...answer }) {
  const { state, reason, notice } = correction ?? {};
  return { handle: await handleOf(id), ...answer, correction: correction && { state, reason, notice } };
}

function newId() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

const WITHOUT_ARCHIVE = switches.has("no-archive");
const isUnpublished = (state) => ["approval", "waiting", "processing"].includes(state);

// Everything follows from the time since the upload was finished: 4 seconds each for the approval, waiting and processing.
function uploadStatus(item) {
  if (!item.finished) return { state: "uploading" };
  let age = fast ? Infinity : Date.now() - item.finished;
  if (item.approval) {
    if (age < 4000) return { state: "approval" };
    if (item.approval === "refused") return { state: "failed", notice: "approval_refused", reason: "The recording is too quiet." };
    age -= 4000;
  }
  if (age < 4000) return { state: "waiting" };
  if (age < 8000) return { state: "processing" };
  if (item.fails) return { state: "failed", reason: "The audio file could not be read. Please export it again and upload it once more." };
  const wanted = targetsOf(item);
  if (item.refused && wanted.includes("mixcloud")) {
    const refusal = { notice: "mixcloud_refused", reason: "This audio is already on Mixcloud" };
    return WITHOUT_ARCHIVE || !wanted.includes("archive") ? { state: "failed", ...refusal } : { state: "published", places: ["archive"], ...refusal };
  }
  return { state: "published", places: item.places ?? (WITHOUT_ARCHIVE ? ["mixcloud"] : wanted) };
}

// A deletion waits 4 seconds for the station and is carried out 4 seconds later. A withdrawal takes 4 seconds.
function statusOf(item) {
  const before = item.settled ?? uploadStatus(item);
  const { removal } = item;
  if (!removal) {
    // A correction that failed because the show is gone
    const isGone = finishedJobs(item).some((job) => job.gone && uploadStatus(job).state === "failed");
    if (!isGone || !before.places?.includes("mixcloud")) return before;
    return { state: "published", places: before.places.filter((place) => place !== "mixcloud"), notice: "gone" };
  }
  const age = fast ? Infinity : Date.now() - removal.at;
  if (removal.withdraw) {
    if (age < 4000) return { state: "deleting" };
    return removal.outcome === "late" ? { state: "published", places: targetsOf(item), notice: "withdrawn_too_late" } : { state: "withdrawn" };
  }
  if (removal.places.length) {
    if (age < 4000) return { state: "requested", places: before.places };
    if (removal.outcome === "refused") return { ...before, notice: "deletion_refused", reason: "The show is part of a series." };
    if (age < 8000) return { state: "deleting", places: before.places };
    if (removal.outcome === "failed") return { ...before, notice: "deletion_failed", reason: "Mixcloud did not answer." };
    const places = before.places.filter((place) => !removal.places.includes(place));
    return { state: places.length ? "published" : "deleted", places };
  }
  return age < 4000 ? { state: "deleting" } : { state: "deleted", places: [] };
}

const finishedJobs = (item) => (item.jobs ?? []).map(load).filter((job) => job.finished);
const jobStatus = (job) => {
  if (job.waits) return { state: "waiting" };
  const { state, reason = null } = uploadStatus(job);
  return { state, reason, notice: state === "failed" && job.gone ? "gone" : null };
};

// The latest correction that was sent completely
function correctionOf(item) {
  const job = finishedJobs(item).at(-1);
  return job ? { id: job.id, ...jobStatus(job) } : null;
}

// Details of an upload including all published corrections.
function detailsOf(item) {
  return finishedJobs(item).filter((job) => jobStatus(job).state === "published")
    .reduce((details, job) => ({ ...details, ...job.details }), item.details);
}

// Without hosts in a correction, the earlier ones stay.
const pickDetails = ({ show, date, name = null, description, tags, tracklist, hosts }) =>
  ({ show, date, name, description, tags, tracklist, hosts });

// Every account accepted the invitation, except those whose name starts with "new".
const taggedHosts = (hosts) => hosts.filter((name) => !name.toLowerCase().startsWith("new"));

// A show that somebody removed on Mixcloud
const REMOVED = {
  id: "demo-show-removed-on-mixcloud", size: 1, finished: Date.parse("2026-11-28T18:00:00Z"), length: 7200, jobs: [],
  settled: { state: "published", places: ["archive"], notice: "mixcloud_gone" },
  details: { show: "Slow Boat", date: "2026-11-27", name: null, description: "Songs about rivers.", tags: ["folk"], tracklist: [], hosts: [] }
};

// The length after cutting, null if the browser could not measure the file
const lengthOf = ({ duration, edit }) => (duration ? Math.floor((edit?.end ?? duration) - (edit?.start ?? 0)) : null);

export function createClient() {
  if (switches.has("mixcloud-gone") && !localStorage.getItem(PREFIX + REMOVED.id)) save(REMOVED);
  const config = async () => (await file("config.json")).json();
  return {
    async config() {
      await pause(100);
      if (switches.has("invalid-key")) throw new ApiError(401, "invalid_key", "This link is no longer valid.");
      if (switches.has("unavailable")) {
        throw new ApiError(503, "unavailable", "Uploads are not possible at the moment. Please try again later.");
      }
      const answer = await config();
      return {
        ...answer,
        ...(switches.has("no-jingles") && { jingles: [] }),
        ...(WITHOUT_ARCHIVE && { manages_archive: false })
      };
    },
    async jingle(name) {
      const response = await file(`jingles/${encodeURIComponent(name)}.wav`);
      if (!response.ok) throw new ApiError(404, "not_found", "This jingle does not exist.");
      return response.blob();
    },
    async createUpload(body) {
      await pause(200);
      // The same reference means the same upload.
      const known = allItems().find(({ reference }) => reference === body.reference);
      const id = known?.id ?? newId();
      if (!known) {
        save({
          id, reference: body.reference, size: 0, total: body.size, details: pickDetails(body), targets: body.targets, jobs: [],
          length: lengthOf(body),
          fails: switches.has("failed"), refused: switches.has("mixcloud-refuses"),
          approval: switches.has("refuse-show") ? "refused" : switches.has("needs-approval") ? "granted" : null
        });
        if (switches.has("lost-start")) throw new ApiError(0, "network", "There is no connection to the server.");
      }
      return { id };
    },
    async putAudio(id, offset, part) {
      const { part_bytes: partBytes } = await config();
      await pause(150);
      const item = load(id);
      if (switches.has("fail-part") && offset === partBytes && failures < 2) {
        failures += 1;
        throw new ApiError(0, "network", "There is no connection to the server.");
      }
      if (offset > item.size) {
        throw new ApiError(409, "offset", "The upload continues at another position.", { size: item.size });
      }
      item.size = offset + part.size;
      save(item);
      return { size: item.size };
    },
    async putCover(id) {
      await pause(150);
      load(id);
      return {};
    },
    async finish(id) {
      await pause(150);
      const item = load(id);
      if (item.total !== undefined && item.size !== item.total) {
        throw new ApiError(409, "offset", "The audio file is not complete yet.", { size: item.size });
      }
      item.finished ??= Date.now();
      save(item);
      return { state: item.approval && !fast ? "approval" : "waiting" };
    },
    // All shows of this browser, newest first. Corrections are not listed.
    async uploads() {
      const items = allItems();
      const jobs = items.flatMap((item) => item.jobs ?? []);
      const shows = items.filter(({ id }) => !jobs.includes(id)).sort((a, b) => (b.finished ?? Date.now()) - (a.finished ?? Date.now()));
      return { uploads: await Promise.all(shows.map(({ id }) => this.status(id).then(withoutIds))) };
    },
    async status(name) {
      await pause(100);
      const id = await idOf(name);
      const item = load(id);
      const { station } = await config();
      const { state, places = [], notice = null, reason = null } = statusOf(item);
      const details = { hosts: [], ...detailsOf(item) };
      const answer = {
        id,
        state,
        size: item.size ?? 0,
        name: publishedName(details, station),
        url: places.includes("mixcloud") ? "https://example.org/demo-show" : null,
        places,
        targets: targetsOf(item),
        notice,
        reason,
        correction: correctionOf(item),
        details,
        hosts_tagged: places.includes("mixcloud") ? taggedHosts(details.hosts) : null,
        uploaded: new Date(item.finished ?? Date.now()).toISOString(),
        length: places.length ? item.length ?? null : null
      };
      return name === id ? answer : withoutIds(answer);
    },
    async edit(name, body) {
      await pause(200);
      const item = load(await idOf(name));
      const { state, places } = statusOf(item);
      if (state !== "published") throw new ApiError(422, "validation", "Only published shows can be corrected.");
      if (!places.includes("mixcloud")) throw new ApiError(410, "gone", "This show is not on Mixcloud, so it cannot be corrected.");
      if (["waiting", "processing"].includes(correctionOf(item)?.state)) {
        throw new ApiError(409, "correction_waiting", "Changes to this show are still waiting.");
      }
      const gone = switches.has("gone");
      const job = {
        id: newId(), details: pickDetails(body), fails: gone || switches.has("failed"), gone, waits: switches.has("correction-waits")
      };
      save(job);
      item.jobs = [...(item.jobs ?? []), job.id];
      save(item);
      return { id: job.id };
    },
    async remove(id, { mixcloud = false, archive = false }) {
      await pause(200);
      const item = load(id);
      const status = statusOf(item);
      const { state } = status;
      // An unfinished upload is discarded.
      if (state === "uploading") {
        if (switches.has("no-cancel")) throw new ApiError(503, "unavailable", "The station cannot be reached.");
        localStorage.removeItem(PREFIX + id);
        return { state: "withdrawn" };
      }
      if (switches.has("no-delete")) throw new ApiError(404, "not_found", "This upload is not known.");
      if (switches.has("delete-limit")) throw new ApiError(429, "limit_reached", "The limit for today is reached.");
      const places = [mixcloud && "mixcloud", archive && "archive"].filter(Boolean);
      const fits = state === "published"
        ? places.length > 0 && places.every((place) => status.places.includes(place))
        : !places.length && (isUnpublished(state) || state === "failed");
      if (!fits) throw new ApiError(422, "validation", "The status of this show has changed. Check it and try again.");
      const withdraw = isUnpublished(state);
      const deletion = switches.has("refuse-deletion") ? "refused" : switches.has("fail-deletion") ? "failed" : null;
      item.settled = state === "published" ? { state, places: status.places } : undefined;
      item.removal = { at: Date.now(), places, withdraw, outcome: withdraw ? switches.has("withdraw-late") && "late" : deletion };
      save(item);
      return { state: places.length ? "requested" : "deleting" };
    },
    async schedule() {
      if (switches.has("no-schedule")) throw new ApiError(503, "unavailable", "The schedule cannot be reached.");
      return (await file("schedule.json")).json();
    }
  };
}
