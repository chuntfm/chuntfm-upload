// The list of shows on the left, the selected show in the middle, and corrections.
import { handleOf, isHandle } from "./api.js";
import { $, announce, explain, fill, fillRows, plural, settings } from "./dom.js";
import { clearErrors, showApiError, showErrors } from "./errors.js";
import { copyFiles, detailErrors, fieldsFromDetails, fillDate, readDetails, readFields, writeFields } from "./form.js";
import { cleanShow } from "./naming.js";
import { goneText, isGone, isLeaving, panelFits, removalText, renderRemoval } from "./remove.js";
import { app, clientFor, saveDraft } from "./state.js";
import * as store from "./store.js";
import { isComplete, nameTargets, targetsOf } from "./targets.js";
import { formatTime, timeOf } from "./timefmt.js";
import { go, rescueFocus, resettle, select, setTitle } from "./views.js";

const POLL_MS = 60_000;
const STATES = {
  uploading: { word: "Not finished", look: "active" },
  approval: { word: "Waiting for approval", look: "active" },
  waiting: { word: "Waiting", look: "active" },
  processing: { word: "Processing", look: "active" },
  failed: { word: "Not published", look: "failed" },
  requested: { word: "Deletion requested", look: "active" },
  deleting: { word: "Deleting", look: "active" },
  deleted: { word: "Deleted", look: "gone" },
  withdrawn: { word: "Withdrawn", look: "gone" }
};
const PUBLISHED = { word: "Published", look: "done" };
const UNKNOWN = { word: "Not known yet", look: "active" };

const isForMixcloud = (entry) => targetsOf(entry).includes("mixcloud");

// The label and the controls of a show. They follow from its state, from the places where the host wanted it and from
// those where it still is.
// open and edit say whether these buttons are offered, remove lists the places that can be chosen for deletion.
export function describeShow({ state, places, targets, removal }) {
  const wanted = targetsOf({ targets });
  const none = { open: false, edit: false, remove: [] };
  const managed = app.config.manages_archive;
  const left = places ?? wanted;
  const onMixcloud = left.includes("mixcloud");
  if (state === "published") {
    const remove = left.filter((place) => place === "mixcloud" || managed);
    const isWhole = isComplete(wanted, left) || (onMixcloud && !managed);
    if (!onMixcloud) return { ...none, ...(isWhole ? PUBLISHED : { word: "Not on Mixcloud", look: "gone" }), remove };
    return { ...PUBLISHED, ...(!isWhole && { word: "On Mixcloud, not in the restream" }), open: true, edit: true, remove };
  }
  const isWithdrawal = state === "deleting" && ["approval", "waiting", "processing"].includes(removal?.from);
  if (isWithdrawal) return { ...none, word: "Withdrawing", look: "active" };
  return { ...none, ...(STATES[state] ?? UNKNOWN), open: state === "requested" && onMixcloud };
}
const isOpen = (name) => !["published", "failed", "deleted", "withdrawn"].includes(name);

const details = new Map(); // details, hosts_tagged, uploaded and length of the shows as the server gave them
const part = (selector) => document.querySelector(`#show-view ${selector}`);

// ---------- List ----------

// Splits "<show> @ <station> <date>" into the show and the date.
function splitName(name) {
  const match = /^(.*) @ .*? ?(\d{4}-\d\d-\d\d)$/.exec(name ?? "");
  return match ? { show: match[1], date: match[2] } : { show: name || "Show", date: "" };
}

function describeEntry(id) {
  if (id === "draft") {
    return {
      show: cleanShow(app.draft.show ?? "", app.config.station) || "New upload",
      date: app.draft.date ?? "",
      ...(app.uploading ? { word: `Uploading, ${app.percent} percent`, look: "active" } : { word: "Draft", look: "draft" })
    };
  }
  const entry = store.getUpload(id);
  return { ...splitName(entry.name), ...describeShow(entry) };
}

export function entryText(id) {
  const { show, date, word } = describeEntry(id);
  return `Selected: ${show}${date && `, ${date}`}. Status: ${word}`;
}

function fillState(element, { word, look }) {
  element.classList.remove("active", "done", "failed", "draft", "gone");
  element.classList.add(look);
  element.classList.toggle("long", word.length > 24);
  element.querySelector(".word").textContent = word;
}

const listItem = (id) => $("uploads-list").querySelector(`li[data-id="${id}"]`);

function createItem(id) {
  const item = document.createElement("li");
  const button = document.createElement("button");
  const add = (className, parent = button) => {
    const element = document.createElement("span");
    element.className = className;
    parent.append(element);
    return element;
  };
  item.dataset.id = id;
  button.type = "button";
  button.className = "entry";
  add("name");
  button.append(" ");
  add("when");
  button.append(" ");
  const state = add("state");
  add("sr-only", state).textContent = "Status: ";
  add("word", state);
  button.addEventListener("click", () => select(item.dataset.id));
  item.append(button);
  return item;
}

export function renderList() {
  const list = $("uploads-list");
  const uploads = store.getUploads();
  const ids = [...(app.draft.open ? ["draft"] : []), ...uploads.map(({ id }) => id)];
  for (const item of [...list.children]) if (!ids.includes(item.dataset.id)) item.remove();
  ids.forEach((id, index) => {
    const item = listItem(id) ?? createItem(id);
    if (list.children[index] !== item) list.insertBefore(item, list.children[index] ?? null);
    const entry = describeEntry(id);
    item.querySelector(".name").textContent = entry.show;
    fill(item.querySelector(".when"), entry.date);
    fillState(item.querySelector(".state"), entry);
    if (app.place?.selected === id) item.firstChild.setAttribute("aria-current", "true");
    else item.firstChild.removeAttribute("aria-current");
  });
  $("new-upload").hidden = app.draft.open;
  $("uploads-empty").hidden = uploads.length > 0;
}

// The entry of the draft becomes the entry of the uploaded show and keeps the focus.
export function turnDraftInto(id) {
  const item = listItem("draft");
  if (item) item.dataset.id = id;
}

$("new-upload").addEventListener("click", () => {
  app.draft.open = true;
  saveDraft();
  select("draft");
});

// ---------- Selected show ----------

const NOTE = "Processing can take about an hour. You can close this page. Keep your recording until the show is published.";
const APPROVAL = "The station has to approve this show before it is published.";
const LINK = "You can edit the details in every browser with your personal link. To delete this show in another browser, save its edit link. Keep it private.";
const LINK_RESTREAM = "The details of a show that is not on Mixcloud cannot be edited. To delete this show in another browser, save its edit link. Keep it private.";
export const noteOf = (state) => (state === "approval" ? `${APPROVAL} You can close this page. Keep your recording until then.` : NOTE);

// The way of a show: done, now, next. A published show has passed all steps. The approval is only shown while it is needed.
function renderSteps(list, state) {
  const now = { uploading: 0, published: 3 }[state] ?? 1;
  const current = state === "failed" ? "Not published" : "Now";
  list.querySelector(".step-approval").hidden = state !== "approval";
  [...list.children].filter((item) => !item.hidden).forEach((item, index) => {
    item.classList.toggle("past", index < now);
    if (index === now) item.setAttribute("aria-current", "step");
    else item.removeAttribute("aria-current");
    item.querySelector(".step-state").textContent = index < now ? "Done" : index === now ? current : "Next";
  });
}

// The steps and the note in the progress box, during and after the upload.
function renderProgress() {
  const { selected, view } = app.place;
  const state = view === "done" ? store.getUpload(selected).state : "uploading";
  renderSteps(document.querySelector("#progress-box .steps"), state);
  $("done-note").textContent = {
    published: "Your show is published. Select it in the list to open it.",
    failed: "Your show was not published. Select it in the list to see the reason."
  }[state] ?? noteOf(state);
  if (view === "done") $("done-link-text").textContent = isForMixcloud(store.getUpload(selected)) ? LINK : LINK_RESTREAM;
}

const withReason = (text, reason) => (reason ? `${text} Reason: ${reason}` : text);

// Says where a published show is not, if the host wanted only one place.
function explainTargets(entry) {
  const { state, places } = entry;
  const wanted = targetsOf(entry);
  if (state !== "published" || wanted.length > 1 || !isComplete(wanted, places ?? wanted)) return "";
  if (!isForMixcloud(entry)) return "The show is in the station's restream and not on Mixcloud, as you chose.";
  return app.config.manages_archive ? "The show is not in the station's restream, as you chose." : "";
}

// Where the host wants a show. Empty if the page says it already, or if the show is not where the host wanted it.
function describeTargets(entry) {
  const { state, places } = entry;
  const wanted = targetsOf(entry);
  if (!app.config.manages_archive || isLeaving(state)) return "";
  if (state === "published" && (explainTargets(entry) || !isComplete(wanted, places ?? wanted))) return "";
  return nameTargets(wanted);
}

// Explains the state of a show. Empty if there is nothing to say.
const explainShow = (entry) => [explainLast(entry), explainTargets(entry)].filter(Boolean).join(" ");

// What happened to a show last
function explainLast(entry) {
  const { state, places, notice, reason } = entry;
  const cause = reason ? `: ${reason.trim().replace(/\.$/, "")}` : "";
  const inRestream = state === "published" && app.config.manages_archive && places?.includes("archive") ? " It is in the station's restream." : "";
  if (isLeaving(state)) return removalText(entry);
  switch (notice) {
    case "deletion_refused": return withReason("The station did not approve the deletion.", reason);
    case "deletion_failed": return withReason("The deletion did not work.", reason);
    case "withdrawn_too_late": return "The show was already published when you withdrew it.";
    case "mixcloud_refused": return `Mixcloud did not accept this show${cause}.${inRestream}`;
    case "approval_refused": return withReason("The station did not approve this show.", reason);
    case "gone": return "This show is no longer on Mixcloud.";
    case "mixcloud_gone": return goneText(entry);
    default:
      if (state === "failed") return `Reason: ${reason ?? "not known"} Write to ${settings.contact} if you need help.`;
      return removalText(entry);
  }
}

// Says what became of the changes that were sent.
function explainCorrection({ state, reason, notice }) {
  if (state === "published") return "Your changes were published.";
  if (state !== "failed") return "Changes sent. You can edit again when they are published. This can take about an hour.";
  if (notice === "gone") return "Your changes were not published. This show is no longer on Mixcloud.";
  return `Your changes were not published. Reason: ${reason ?? "not known"}`;
}

// One line for each host: whether Mixcloud tagged it. Only the name if the show is not on Mixcloud.
function describeHosts({ hosts, hosts_tagged: tagged }, onMixcloud) {
  const status = (name) => (!tagged ? "not checked yet" : tagged.includes(name) ? "tagged" : "not tagged");
  return (hosts ?? []).map((name) => (onMixcloud ? `${name}: ${status(name)}` : name)).join("\n");
}

// Says why a host is not tagged and what to do. Empty if there is nothing to do.
function explainHosts({ hosts, hosts_tagged: tagged }, canEdit) {
  if (!tagged || (hosts ?? []).every((name) => tagged.includes(name))) return "";
  const why = `Mixcloud only tags accounts that accepted the station's invitation. Write to ${settings.contact} to get one.`;
  return canEdit ? `${why} After it was accepted, press "Edit details" and then "Send changes".` : why;
}

export function renderShow() {
  const { selected, view } = app.place;
  if (["progress", "done"].includes(view)) renderProgress();
  if (view !== "show") return;
  const entry = store.getUpload(selected);
  const { state, job } = entry;
  const name = entry.name || "Show";
  if ($("show-title").textContent !== name) {
    const { show } = splitName(name);
    const rest = document.createElement("span");
    rest.className = "when";
    rest.textContent = name.slice(show.length + 1);
    $("show-title").replaceChildren(show, ...(rest.textContent ? [" ", rest] : []));
  }
  const look = describeShow(entry);
  fillState($("show-state"), look);
  const isCorrecting = Boolean(job) && isOpen(job.state);
  fill(part(".reason"), explainShow(entry));
  const isWaiting = ["approval", "waiting", "processing"].includes(state);
  part(".wait").hidden = !isWaiting;
  part(".note").hidden = !isWaiting;
  part(".note").textContent = noteOf(state);
  renderSteps(part(".steps"), state);
  fill(part(".job"), job && state === "published" ? explainCorrection(job) : "");
  const url = look.open && /^https?:\/\//.test(entry.url ?? "") ? entry.url : null;
  part(".show-link").hidden = !url;
  if (url) part(".show-link").href = url;
  part(".edit").hidden = !look.edit || isCorrecting || !app.config.allow_edits;
  part(".refresh").hidden = !(isOpen(state) || (state === "published" && isCorrecting));
  const isFinal = ["failed", "deleting", "deleted", "withdrawn"].includes(state) || (state === "published" && look.look === "gone");
  part(".edit-link").hidden = isFinal || isHandle(selected) || !app.config.allow_edits;
  part(".buttons").hidden = [...part(".buttons").children].every((element) => element.hidden);
  const hasDetails = !isGone(state);
  const shown = hasDetails && details.get(selected);
  $("show-details").hidden = !shown;
  fill($("hosts-note"), shown && look.open ? explainHosts(shown, !part(".edit").hidden) : "");
  if (shown) {
    const goesTo = describeTargets(entry);
    // An older server does not send uploaded and length.
    fillRows($("show-details"), [
      ["Date on air", shown.date],
      ...(shown.uploaded && state !== "uploading" ? [["Uploaded", timeOf(shown.uploaded)]] : []),
      ...(shown.length ? [["Length", formatTime(shown.length)]] : []),
      ...(goesTo ? [["Goes to", goesTo]] : []),
      ["Description", shown.description || "None"],
      ["Tags", (shown.tags ?? []).join(", ") || "None"],
      ["Tracklist", shown.tracklist?.length ? plural(shown.tracklist.length, "track") : "None"],
      // Last, because the note about it follows
      ...(isForMixcloud(entry) ? [["Hosts on Mixcloud", describeHosts(shown, look.open) || "None"]] : [])
    ]);
  } else if (hasDetails) refresh(selected);
}

const isShown = (id) => app.place?.selected === id && app.place.view === "show";

function sayShow(id, text) {
  if (isShown(id)) fill(part(".message"), text);
  announce(text);
}

// A published show that is in no place any more is a deleted one.
const stateOf = ({ state, places }) => (state === "published" && places?.length === 0 ? "deleted" : state);

// Stores the answer of the server. A new entry gets the given position in the list.
function saveAnswer(id, answer, job, position) {
  const { name, url, reason, places, targets, notice } = answer;
  store.saveUpload(id, { state: stateOf(answer), name: name ?? store.getUpload(id).name, url, reason, places, targets, notice, job }, position);
  details.set(id, { ...answer.details, hosts_tagged: answer.hosts_tagged, uploaded: answer.uploaded, length: answer.length });
}

const hasChanged = (before, now) => describeShow(now).word !== describeShow(before).word ||
  (now.notice ?? null) !== (before.notice ?? null) || now.job?.state !== before.job?.state;

const correctionText = ({ state, job }) => (job && state === "published" ? ` ${explainCorrection(job)}` : "");

// What is announced after the state of a show has changed by itself
function changeText(entry) {
  const text = explainShow(entry);
  return `${entry.name ?? "Show"}: ${describeShow(entry).word}.${text && ` ${text}`}${correctionText(entry)}`;
}

const lowerFirst = (text) => text.charAt(0).toLowerCase() + text.slice(1);

// Shows a change of the selected show. A panel that no longer fits closes. Returns the text that says so.
function updateShown(id) {
  renderList();
  if (app.place?.selected !== id) return "";
  if (app.place.panel === "step-delete" && !panelFits(id)) {
    go({ ...app.place, panel: null }, { replace: true });
    const text = `The status has changed to "${describeShow(store.getUpload(id)).word}". The panel was closed and nothing was removed.`;
    fill(part(".message"), text);
    return text;
  }
  const focused = document.activeElement;
  renderShow();
  renderRemoval();
  rescueFocus(focused);
  setTitle();
  return "";
}

const refreshing = new Map();
export function refresh(id, byHand = false) {
  if (refreshing.has(id) && !byHand) return refreshing.get(id);
  const request = askStatus(id, byHand).finally(() => refreshing.delete(id));
  refreshing.set(id, request);
  return request;
}

async function askStatus(id, byHand) {
  const entry = store.getUpload(id);
  try {
    const answer = await clientFor(entry).status(id);
    // The show may have been deleted or its entry removed while the answer was on its way.
    const current = store.getUpload(id);
    if (!current || (isLeaving(current.state) && !isLeaving(entry.state))) return;
    // An upload that was cancelled and never completed expires by itself.
    if (current.cancelled && answer.state === "uploading") return forgetCancelled(id);
    // The same for a correction that was sent in the meantime.
    const job = current.job?.id === entry.job?.id ? answer.correction ?? undefined : current.job;
    saveAnswer(id, answer, job);
    const saved = store.getUpload(id);
    const { word } = describeShow(saved);
    const changed = hasChanged(entry, saved);
    if (changed && isShown(id)) fill(part(".message"), "");
    const closed = updateShown(id);
    const correction = correctionText(saved);
    const text = explainShow(saved);
    if (closed) announce(`${closed}${text && ` ${text}`}`);
    else if (byHand && !changed) sayShow(id, `Status checked. Still ${lowerFirst(word)}.${correction}`);
    else if (byHand) {
      sayShow(id, `Status checked. ${word}.`);
      announce(`Status checked. ${word}.${text && ` ${text}`}${correction}`);
    } else if (changed) announce(changeText(saved));
  } catch (error) {
    if (store.getUpload(id)?.cancelled && error.code === "not_found") return forgetCancelled(id);
    if (byHand) sayShow(id, `The status could not be checked. ${explain(error)}`);
  }
}

function forgetCancelled(id) {
  store.removeUpload(id);
  resettle();
}

const idOf = new Map(); // the ID of each handle, for the shows whose ID this browser has

const missingIds = () => [...store.getUploads().map(({ id }) => id), store.read("pending")?.id]
  .filter((id) => id && !isHandle(id) && ![...idOf.values()].includes(id));

async function learnHandles() {
  for (let ids; (ids = missingIds()).length;) await Promise.all(ids.map(async (id) => idOf.set(await handleOf(id), id)));
}

// The show of an edit link may be in the list by its handle. Then its entry gets the ID.
export async function adoptShow(id) {
  const handle = await handleOf(id);
  const listed = store.getUpload(handle);
  if (!listed) return;
  store.saveUpload(id, { ...listed, ...store.getUpload(id) });
  store.removeUpload(handle);
  const { corrections: unsent } = app.draft;
  if (unsent[handle]) unsent[id] ??= unsent[handle];
  delete unsent[handle];
  saveDraft();
}

// Merges the shows that the server lists for the personal link into the stored list. If the request fails, the list stays
// as it is. Unfinished uploads are left out, and so are shows that are gone and that this browser does not know.
// The entry of a show whose ID is not known here has the handle as its id.
export async function loadUploads() {
  await learnHandles();
  const before = new Map(store.getUploads().map((entry) => [entry.id, JSON.stringify(entry)]));
  const answer = await app.client.uploads().catch(() => null);
  if (!answer) return;
  await learnHandles();
  const changes = [];
  let position = 0; // new shows go below the show that is listed before them
  for (const show of answer.uploads) {
    if (show.state === "uploading") continue;
    const id = idOf.get(show.handle) ?? show.handle;
    const uploads = store.getUploads();
    const index = uploads.findIndex((entry) => entry.id === id);
    const entry = uploads[index];
    if (entry) position = index;
    else if (id !== show.handle || isGone(stateOf(show))) continue; // for example an upload that is not finished here
    // An entry that was changed or removed while the answer was on its way is newer than the answer.
    if ((entry && JSON.stringify(entry)) === before.get(id)) {
      saveAnswer(id, show, show.correction ?? undefined, position);
      if (entry && hasChanged(entry, store.getUpload(id))) {
        changes.push(changeText(store.getUpload(id)));
        if (isShown(id)) fill(part(".message"), "");
      }
    } else if (!entry) continue;
    position += 1;
  }
  // A show that this browser only knows from the list, and that is not listed any more, belongs to another link or is gone.
  const listed = new Set(answer.uploads.map(({ handle }) => handle));
  const unlisted = store.getUploads().filter((entry) => isHandle(entry.id) && !listed.has(entry.id) && JSON.stringify(entry) === before.get(entry.id));
  for (const { id } of unlisted) store.removeUpload(id);
  if (unlisted.length) resettle();
  const text = [updateShown(app.place.selected), ...changes].filter(Boolean).join(" ");
  if (text) announce(text);
}

export function refreshOpen() {
  for (const { id, state, job } of store.getUploads()) {
    if (isOpen(state) || (job && isOpen(job.state))) refresh(id);
  }
}
setInterval(() => { if (app.client) refreshOpen(); }, POLL_MS);

async function copyLink(id, message) {
  const link = `${location.origin}${location.pathname}#${store.getUpload(id).key ?? app.key}/${id}`;
  let text = "Edit link copied. Save it in a private place.";
  try {
    await navigator.clipboard.writeText(link);
  } catch {
    text = `The link could not be copied by itself. Select and copy it: ${link}`;
  }
  if (app.place.selected === id) fill(message, text);
  announce(text);
}

part(".edit").addEventListener("click", () => openCorrection(app.place.selected));
part(".refresh").addEventListener("click", () => refresh(app.place.selected, true));
part(".copy-link").addEventListener("click", () => copyLink(app.place.selected, part(".message")));
$("done-copy").addEventListener("click", () => copyLink(app.place.selected, $("done-message")));

// ---------- Corrections ----------

// Corrections that were opened, with the entered values and the new cover.
export const corrections = new Map();
let draftCover = null;

// Gives the form fields to a correction, or back to the draft with null.
export function useFields(id) {
  if ((app.correction?.id ?? null) === id) return;
  clearErrors();
  if (app.correction) Object.assign(app.correction, { values: readFields(), cover: copyFiles("cover") });
  else draftCover = copyFiles("cover");
  app.correction = id ? corrections.get(id) : null;
  writeFields(app.correction?.values ?? app.draft);
  $("cover").files = app.correction ? app.correction.cover : draftCover;
  fillDate(false);
  if (app.correction) $("correction-text").textContent = app.correction.text;
}

let opening = false;
export async function openCorrection(id) {
  if (opening) return;
  opening = true;
  try {
    await app.opening;
    if (app.uploading) {
      return showErrors([{ text: "An upload is running. You can edit a show when it is finished." }]);
    }
    const source = clientFor(store.getUpload(id));
    const status = await source.status(id);
    saveAnswer(id, status, status.correction ?? undefined);
    if (app.place.selected !== id || app.uploading) return renderList();
    // The edit link of a show that never was on Mixcloud only serves to delete it.
    if (!isForMixcloud(store.getUpload(id))) return void updateShown(id);
    const { edit, word } = describeShow(store.getUpload(id));
    const isWaiting = Boolean(status.correction) && isOpen(status.correction.state);
    if (!edit || isWaiting || !app.config.allow_edits) {
      updateShown(id);
      let text = `This show can only be edited while it is on Mixcloud. Status: ${word}.`;
      if (isWaiting) text = explain({ code: "correction_waiting" });
      else if (edit) text = `Editing is switched off at the moment. Write to ${settings.contact} instead.`;
      return showErrors([{ text }]);
    }
    const kept = corrections.get(id);
    const values = kept?.values ?? app.draft.corrections[id];
    corrections.set(id, {
      cover: new DataTransfer().files,
      ...kept,
      id,
      source,
      values: { ...fieldsFromDetails(status.details), ...values }, // unsent changes of an older page have no hosts
      text: `${status.name}${values ? ". Your unsent changes were restored." : ""}`
    });
    go({ selected: id, view: "correction" });
  } catch (error) {
    if (app.place.selected === id) showApiError(error);
  } finally {
    opening = false;
  }
}

// Forgets a correction and shows the show again.
function closeCorrection(id) {
  const wasOpen = app.correction?.id === id;
  if (wasOpen) go({ selected: id, view: "show" }, { replace: true });
  corrections.delete(id);
  delete app.draft.corrections[id];
  saveDraft();
  if (wasOpen) clearErrors();
}

let sending = false;
$("send-correction").addEventListener("click", async () => {
  if (sending) return;
  const errors = detailErrors();
  if (errors.length) return showErrors(errors);
  sending = true;
  clearErrors();
  announce("Sending the changes");
  const { correction } = app;
  const { id, source } = correction;
  const cover = $("cover").files[0];
  const body = { ...readDetails(), new_cover: Boolean(cover) };
  try {
    // A second try after an error uses the job that was already created.
    const content = JSON.stringify(body);
    if (correction.content !== content) {
      correction.job = (await source.edit(id, body)).id;
      correction.content = content;
    }
    const { job } = correction;
    if (cover) await source.putCover(job, cover);
    const { state } = await source.finish(job);
    store.saveUpload(id, { job: { id: job, state } });
    closeCorrection(id);
    announce(explainCorrection({ state }));
  } catch (error) {
    if (app.correction === correction) showApiError(error);
    else announce(`The changes were not sent. ${explain(error)}`);
    if (["gone", "correction_waiting"].includes(error.code)) refresh(id);
  } finally {
    sending = false;
  }
});

$("cancel-correction").addEventListener("click", () => {
  if (sending) return;
  closeCorrection(app.correction.id);
  announce("Canceled. Nothing was changed.");
});
