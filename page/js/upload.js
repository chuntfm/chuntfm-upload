// The upload: sending the file in parts, repeating after errors, cancelling, progress and result.
import { ApiError } from "./api.js";
import { $, announce, explain, fill, formatSize } from "./dom.js";
import { clearErrors, keepProblem, showApiError, showErrors } from "./errors.js";
import { coverErrors, draftErrors, forgetFile, formatOf, readDetails, readEdit, readTargets, resetForm } from "./form.js";
import { publishedName } from "./naming.js";
import { noteOf, renderList, turnDraftInto } from "./shows.js";
import { app, newDraft, saveDraft } from "./state.js";
import * as store from "./store.js";
import { go, isAtDraft, resettle } from "./views.js";

const LOST_SECONDS = [2, 5, 10, 30]; // without a connection: the last pause repeats without end
const SERVER_SECONDS = [5, 15, 45]; // after an error of the server: then the host decides

let loadConfig = null; // set by app.js
export function setConfigLoader(loader) {
  loadConfig = loader;
}

// ---------- Connection ----------

const isTemporary = (error) => error.code === "network" || (error.status >= 500 && error.code !== "no_space");

// The running upload: the stored data about it and the signal that stops it.
let run = null;
const newRun = (pending) => {
  const controller = new AbortController();
  return { pending, signal: controller.signal, stop: () => controller.abort() };
};

function stopIfCancelled({ signal }) {
  if (signal.aborted) throw new ApiError(0, "cancelled", "The upload was cancelled.");
}

const TROUBLE = {
  lost: "The connection is lost. The upload continues by itself when it is back.",
  server: "The station's server cannot be reached. The upload tries again by itself.",
  paused: 'The station\'s server cannot be reached. The upload is paused. Press "Try again now" to continue.'
};

let retryNow = null;
// Resolves after the pause, or earlier through the button. Without seconds only the button helps.
const pause = (seconds) => new Promise((resolve) => {
  const timer = seconds === null ? 0 : setTimeout(resolve, seconds * 1000);
  retryNow = () => { clearTimeout(timer); resolve(); };
}).finally(() => { retryNow = null; });

// Repeats a request until it works, fails for good or the upload is cancelled.
async function persist(request, current) {
  let trouble = null;
  let tries = 0;
  for (;;) {
    stopIfCancelled(current);
    try {
      const answer = await request();
      stopIfCancelled(current);
      if (trouble) showBack(trouble);
      return answer;
    } catch (error) {
      stopIfCancelled(current);
      if (!isTemporary(error)) {
        $("retry-now").hidden = true;
        throw error;
      }
      const isLost = error.code === "network";
      if (trouble && isLost !== (trouble === "lost")) tries = 0;
      const next = isLost ? "lost" : tries < SERVER_SECONDS.length ? "server" : "paused";
      if (next !== trouble) showTrouble(next);
      trouble = next;
      await pause({ lost: LOST_SECONDS[Math.min(tries, LOST_SECONDS.length - 1)], server: SERVER_SECONDS[tries], paused: null }[next]);
      tries = next === "paused" ? 0 : tries + 1;
    }
  }
}

let progressText = "";
function showTrouble(kind) {
  $("retry-now").hidden = false;
  $("progress-text").textContent = `${TROUBLE[kind]} ${progressText}`;
  announce(TROUBLE[kind]);
}

function showBack(trouble) {
  const button = $("retry-now");
  if (document.activeElement === button) $("progress-title").focus();
  button.hidden = true;
  $("progress-text").textContent = progressText;
  announce(`${trouble === "lost" ? "The connection is back." : "The server can be reached again."} The upload continues.`);
}
$("retry-now").addEventListener("click", () => {
  announce("Trying again now");
  retryNow?.();
});
window.addEventListener("online", () => retryNow?.());

// ---------- Progress ----------

let announcedStep = 0;
function showProgress(sent, total, first = false) {
  const percent = Math.floor((sent / total) * 100);
  const step = Math.floor(percent / 10) * 10;
  app.percent = percent;
  $("progress").value = percent;
  progressText = `${percent} percent. ${formatSize(sent)} of ${formatSize(total)} sent.`;
  $("progress-text").textContent = progressText;
  renderList();
  if (!first && step > announcedStep) announce(`${step} percent uploaded`);
  announcedStep = step;
}

// Shows the progress if the draft is on screen. Otherwise only its entry in the list changes.
function openProgress(pending) {
  const watching = isAtDraft();
  run = newRun(pending);
  app.uploading = true;
  app.percent = 0;
  progressText = "The upload starts.";
  announcedStep = 0;
  $("progress").value = 0;
  $("progress-text").textContent = progressText;
  $("progress-name").textContent = publishedName(pending.body, app.config.station);
  $("retry-now").hidden = true;
  askToCancel(false);
  if (watching) go({ selected: "draft", view: "progress" });
  else resettle();
}

function stopUpload(error) {
  const watching = isAtDraft();
  app.uploading = false;
  if (error.code === "file") forgetFile();
  if (watching) {
    go({ selected: "draft", view: "review" }, { replace: true });
    showApiError(error);
  } else {
    keepProblem(error);
    resettle();
  }
}

// ---------- Cancelling ----------

function askToCancel(asking) {
  $("cancel-upload-confirm").hidden = !asking;
  $("cancel-upload").hidden = asking;
}
$("cancel-upload").addEventListener("click", () => {
  askToCancel(true);
  $("cancel-upload-no").focus();
});
$("cancel-upload-no").addEventListener("click", () => {
  askToCancel(false);
  $("cancel-upload").focus();
});

const NOT_TOLD = "The station could not be told. The unfinished upload will expire by itself.";

// Asks the station once to discard an unfinished upload. If it was complete already, the show stays in the list.
async function discard(pending, say = () => {}) {
  const { client } = app;
  const keep = (changes, text) => {
    store.saveUpload(pending.id, { name: publishedName(pending.body, app.config.station), url: null, reason: null, targets: pending.body.targets, ...changes });
    resettle();
    say(text);
  };
  try {
    // Without an id, the start is repeated once. The server answers with the same upload.
    pending.id ??= (await client.createUpload(pending.body)).id;
    const { state } = await client.remove(pending.id, {});
    if (state === "deleting") {
      keep({ state, removal: { places: [], from: "waiting" } }, "The upload was already complete. The show is being withdrawn. You can follow it in your list.");
    }
  } catch (error) {
    if (error.code === "not_found" || (!pending.id && !isTemporary(error))) return; // there is nothing to discard
    if (!pending.mayBeComplete) return say(NOT_TOLD);
    const status = await client.status(pending.id).catch((problem) => ({ state: problem.code === "not_found" ? "uploading" : null }));
    if (status.state === "uploading") say(NOT_TOLD);
    else if (status.state) keep({ state: status.state, url: status.url }, "The upload was already complete, so it was not cancelled. The show is in your list.");
    else keep({ state: null, cancelled: true }, "The station could not be told. The upload may already be complete. Your list shows its status as soon as it is known.");
  }
}

// Shows a message about a discarded upload in the form of the draft.
function sayInDraft(before) {
  return (text) => {
    if (app.place?.selected === "draft" && app.place.view === "form") fill($("cancel-note"), text);
    announce(`${before} ${text}`);
  };
}

// Stops sending at once and returns to the draft. Its details and files stay as they are.
$("cancel-upload-yes").addEventListener("click", () => {
  const { pending, stop } = run;
  run.isStarted = Boolean(pending.id); // then the station can be told right away
  stop();
  retryNow?.();
  store.write("pending", null);
  Object.assign(app, { uploading: false, resumable: null });
  go({ selected: "draft", view: "form" }, { replace: true });
  announce("Upload cancelled.");
  // Before the server has answered, runUpload does this as soon as the answer is there.
  if (run.isStarted) discard(pending, sayInDraft("Upload cancelled."));
});

// Gives up the stored unfinished upload.
export function dropPending() {
  const pending = store.read("pending");
  store.write("pending", null);
  app.resumable = null;
  if (pending) discard(pending, sayInDraft("The unfinished upload was dropped."));
}

// ---------- Transfer ----------

async function sendAudio(current, file, sent) {
  const { id } = current.pending;
  while (sent < file.size) {
    const part = file.slice(sent, sent + app.config.part_bytes);
    try {
      const answer = await persist(async () => {
        // A file that was moved or changed can no longer be read. Repeating would not help.
        await part.slice(0, 1).arrayBuffer().catch(() => {
          throw new ApiError(0, "file", "The audio file can no longer be read. Select it again.", {
            fields: { file: "The audio file can no longer be read. Select it again." }
          });
        });
        return app.client.putAudio(id, sent, part, current.signal);
      }, current);
      if (!(answer.size > sent)) throw new ApiError(0, "unknown", "The server did not store the file.");
      sent = answer.size;
    } catch (error) {
      if (error.code !== "offset" || !Number.isInteger(error.size) || error.size === sent) throw error;
      sent = error.size;
    }
    showProgress(sent, file.size);
  }
}

// Starts the upload on the server, unless that is done. A repeated start has the same reference and gets the same id.
async function begin(current) {
  const { pending } = current;
  if (pending.id) return;
  await persist(async () => {
    current.isSent = true;
    pending.id = (await app.client.createUpload(pending.body)).id;
  }, current);
  store.write("pending", pending);
}

// Sends the rest of the audio file, then the cover, then closes the upload. Returns the state of the show.
async function transfer(current, file, cover) {
  const { client } = app;
  const { pending, signal } = current;
  const { id } = pending;
  const { state: before, size } = await persist(() => client.status(id), current);
  if (before !== "uploading") return before;
  showProgress(size, file.size, true);
  await sendAudio(current, file, size);
  if (cover) await persist(() => client.putCover(id, cover, signal), current);
  pending.mayBeComplete = true;
  store.write("pending", pending);
  try {
    return (await persist(() => client.finish(id), current)).state;
  } catch (error) {
    // The upload may have been closed although the first answer got lost.
    const { state } = await persist(() => client.status(id), current);
    if (state === "uploading") throw error;
    return state;
  }
}

async function runUpload(current, earlier = null) {
  const { pending, signal } = current;
  let state;
  try {
    if (earlier) await discard(earlier); // first, because the server counts unfinished uploads
    await begin(current);
    state = await transfer(current, app.file, $("cover").files[0]);
  } catch (error) {
    if (signal.aborted) {
      if (current.isSent && !current.isStarted) discard(pending, sayInDraft("Upload cancelled."));
      return;
    }
    if (!pending.id || error.code === "not_found") {
      store.write("pending", null);
      app.resumable = null;
    }
    if (pending.id && error.code === "not_found") {
      error = new ApiError(404, "gone_upload", "The unfinished upload no longer exists on the server. Press Upload to start again.");
    }
    return stopUpload(error);
  }
  const { id, body } = pending;
  store.saveUpload(id, {
    name: publishedName(body, app.config.station), state: state ?? "waiting", url: null, reason: null, targets: body.targets
  });
  store.write("pending", null);
  const { selected, pane } = app.place;
  turnDraftInto(id);
  Object.assign(app, { uploading: false, resumable: null, finished: id, draft: newDraft(app.draft.corrections) });
  saveDraft();
  $("done-link").hidden = !app.config.allow_edits;
  if (selected === "draft") go({ pane, selected: id, view: "done" }, { replace: true, focus: false });
  else resettle();
  resetForm();
  announce(`Upload complete. ${noteOf(state)}`);
}

// ---------- Start ----------

async function requireConfig() {
  if (app.configLoaded) return true;
  const result = await loadConfig(app.client);
  if (result === "ok") return true;
  showErrors([{ text: explain(new ApiError(0, result === "invalid" ? "invalid_key" : result, "")) }]);
  return false;
}

// Continues the unfinished upload of the selected file.
export async function continueUpload() {
  if (app.uploading) return;
  const problems = coverErrors();
  if (problems.length) return showErrors(problems);
  if (!(await requireConfig()) || app.uploading || !app.resumable) return;
  clearErrors();
  openProgress(app.resumable);
  announce("The unfinished upload continues");
  await runUpload(run);
}

let starting = false;
async function startUpload() {
  if (starting || app.uploading) return;
  starting = true;
  try {
    await app.opening;
    if (app.uploading) return;
    if (app.resumable) return void continueUpload();
    if (!(await requireConfig())) return;
    const errors = draftErrors();
    if (errors.length) return showErrors(errors);
    const { file, duration } = app;
    // The reference tells the server that a repeated start means the same upload.
    const body = {
      reference: crypto.randomUUID(), ...readDetails(), edit: readEdit(), size: file.size, ext: formatOf(file.name), duration,
      ...(app.config.manages_archive && { targets: readTargets() })
    };
    const earlier = store.read("pending"); // only one unfinished upload at a time
    clearErrors();
    app.resumable = {
      id: null, name: file.name, size: file.size, modified: file.lastModified,
      show: body.show, cover: Boolean($("cover").files[0]), body
    };
    store.write("pending", app.resumable);
    openProgress(app.resumable);
    announce("The upload starts");
    void runUpload(run, earlier);
  } finally {
    starting = false;
  }
}
$("upload").addEventListener("click", startUpload);

// Shows the summary, or the errors if something is missing.
$("to-review").addEventListener("click", async () => {
  await app.opening;
  if (!isAtDraft() || app.uploading) return;
  const errors = draftErrors();
  if (errors.length) return showErrors(errors);
  clearErrors();
  go({ selected: "draft", view: "review" });
});
$("go-form").addEventListener("click", () => go({ selected: "draft", view: "form" }));

window.addEventListener("beforeunload", (event) => {
  if (!app.uploading) return;
  event.preventDefault();
  event.returnValue = "";
});
