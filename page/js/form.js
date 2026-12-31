// The form of the draft and of a correction: values, checks, texts, schedule and file selection.
import { $, announce, capitalize, fill, fillRows, formatSize, plural, setFieldError } from "./dom.js";
import { focusOn } from "./errors.js";
import { parseHosts } from "./hosts.js";
import { cleanShow, countCharacters, matchSchedule, nameLength, nameProblem, publishedName } from "./naming.js";
import { renderList } from "./shows.js";
import { player, showCut, showPosition } from "./sound.js";
import { app, saveDraft } from "./state.js";
import * as store from "./store.js";
import { nameTargets, targetsOf } from "./targets.js";
import { formatTime, formatTimeExact, parseTime } from "./timefmt.js";
import { formatTracklist, parseTracklist } from "./tracklist.js";
import { continueUpload, dropPending } from "./upload.js";
import { go, resettle, setTitle } from "./views.js";

const FIELDS = ["show", "date", "description", "tags", "hosts", "tracklist"];
const CUT_FIELDS = ["start", "end"];
const JINGLE_FIELDS = ["jingle-start", "jingle-end"];
const TARGETS = { mixcloud: "target-mixcloud", archive: "target-archive" };
const ONLY_ON_MIXCLOUD = "Jingles and tagged hosts exist only on Mixcloud. These fields are hidden and not sent.";
const LOCKED = [...FIELDS, ...CUT_FIELDS, ...JINGLE_FIELDS, ...Object.values(TARGETS), "recent", "custom-name-on", "custom-name",
  "set-start", "set-end", "remove-cut"];
const MAX_DESCRIPTION = 1000;
const MAX_TAGS = 5;
const MAX_COVER_BYTES = 10_000_000;
const FORMAT_OF_ENDING = { aif: "aiff", wave: "wav", oga: "ogg", opus: "ogg", mp4: "m4a" };

let schedule = [];

// ---------- Values ----------

// The different name, or null if the standard name is used.
const customName = () => ($("custom-name-on").checked ? $("custom-name").value : null);

// The typed name is also kept while the standard name is used.
export const readFields = () => ({
  ...Object.fromEntries(FIELDS.map((id) => [id, $(id).value])), name: customName(), typedName: $("custom-name").value
});

export function writeFields(values) {
  for (const id of FIELDS) $(id).value = values[id] ?? "";
  $("custom-name-on").checked = (values.name ?? null) !== null;
  $("custom-name").value = values.name ?? values.typedName ?? "";
  for (const [place, id] of Object.entries(TARGETS)) $(id).checked = targetsOf(values).includes(place);
}

// The ticked places
export const readTargets = () => Object.keys(TARGETS).filter((place) => $(TARGETS[place]).checked);

// Without Mixcloud a show has no jingles and no hosts. Their fields keep what was entered.
const isForMixcloud = () => Boolean(app.correction) || !app.config.manages_archive || $("target-mixcloud").checked;

export const fieldsFromDetails = (details) => ({
  show: details.show,
  date: details.date,
  name: details.name ?? null,
  description: details.description,
  tags: (details.tags ?? []).join(", "),
  hosts: (details.hosts ?? []).join(", "),
  tracklist: formatTracklist(details.tracklist)
});

const readCutFields = () => Object.fromEntries(CUT_FIELDS.map((id) => [id, $(id).value]));

function readJingleFields() {
  const values = Object.fromEntries(JINGLE_FIELDS.map((id) => [id, $(id).value]));
  // Keeps the stored choice while the list of jingles is not loaded.
  if (!app.configLoaded) for (const id of JINGLE_FIELDS) values[id] = app.draft.edit[id] ?? "";
  return values;
}

// Writes a time as h:mm:ss. A text that is no time stays.
export function rewriteTime(id) {
  const seconds = parseTime($(id).value);
  if (seconds !== null) $(id).value = formatTimeExact(seconds);
}

// A start or end that is missing stays empty.
export function writeEditFields(jingles, cut) {
  for (const id of JINGLE_FIELDS) {
    $(id).value = jingles[id] ?? "";
    if ($(id).selectedIndex < 0) $(id).value = "";
  }
  for (const id of CUT_FIELDS) {
    $(id).value = cut[id] ?? "";
    rewriteTime(id);
  }
}

// A copy that stays when the file field is changed.
export function copyFiles(id) {
  const copy = new DataTransfer();
  for (const item of $(id).files) copy.items.add(item);
  return copy.files;
}

export function saveFields() {
  if (app.correction) app.draft.corrections[app.correction.id] = readFields();
  else Object.assign(app.draft, readFields(), { edit: readJingleFields(), cut: readCutFields(), targets: readTargets() });
  saveDraft();
}

const tagList = () => $("tags").value.split(",").map((tag) => tag.replace(/^[\s#]+/, "").trim()).filter(Boolean);

// The different name is only included if it is used.
export function readDetails() {
  const name = customName();
  return {
    show: cleanShow($("show").value, app.config.station),
    date: $("date").value,
    ...(name !== null && { name: name.trim() }),
    description: $("description").value.trim(),
    tags: tagList(),
    hosts: isForMixcloud() ? parseHosts($("hosts").value).hosts : [],
    tracklist: parseTracklist($("tracklist").value).tracks
  };
}

// Start and end in seconds, with the errors of both fields.
export function readCut() {
  const { duration } = app;
  const errors = [];
  const start = $("start").value.trim() ? parseTime($("start").value) : 0;
  const end = $("end").value.trim() ? parseTime($("end").value) : duration;
  if (start === null) errors.push({ id: "start", text: "Enter the start as a time, for example 0:12 or 1:02:30." });
  else if (start >= duration) {
    errors.push({ id: "start", text: `The file is only ${formatTime(duration)} long. Enter an earlier start.` });
  }
  if (end === null) errors.push({ id: "end", text: "Enter the end as a time, for example 58:30 or 1:58:30." });
  else if (end > duration + 0.1) {
    errors.push({ id: "end", text: `The file is only ${formatTime(duration)} long. Enter an earlier end.` });
  } else if (!errors.length && end <= start) {
    errors.push({ id: "end", text: "The end must be later than the start. Change one of the two times." });
  } else if (!errors.length && duration >= app.config.min_seconds && Math.min(end, duration) - start < app.config.min_seconds) {
    errors.push({ id: "end", text: `Only ${formatTime(end - start)} would be left. Keep at least ${app.config.min_seconds} seconds.` });
  }
  return { start, end: end === null ? null : Math.min(end, duration), errors };
}

// Settings for the server. Neutral if the file cannot be edited in this browser.
export function readEdit() {
  const { duration } = app;
  if (duration === null) return { start: null, end: null, jingle_start: null, jingle_end: null };
  const { start, end } = readCut();
  return {
    start: start > 0 ? start : null,
    end: end < duration - 0.1 ? end : null,
    jingle_start: (isForMixcloud() && $("jingle-start").value) || null,
    jingle_end: (isForMixcloud() && $("jingle-end").value) || null
  };
}

// The note for a cut that keeps less than half of the file, otherwise empty
export function cutNote() {
  const { duration } = app;
  if (duration === null) return "";
  const { start, end, errors } = readCut();
  if (errors.length || end - start >= duration / 2) return "";
  return `This keeps ${formatTimeExact(Math.floor(end - start))} of ${formatTimeExact(Math.floor(duration))}.`;
}

export const formatOf = (name) => {
  const ending = name.includes(".") ? name.split(".").pop().toLowerCase() : "";
  return FORMAT_OF_ENDING[ending] ?? ending;
};

// ---------- Checks ----------

function fileErrors() {
  const { file, duration, config } = app;
  const error = (text) => [{ id: "file", text }];
  if (!file) return error("Select the audio file of your show.");
  if (!config.formats.includes(formatOf(file.name))) {
    return error("This kind of file is not accepted. Select an MP3, WAV, AIFF, FLAC, M4A or Ogg file.");
  }
  if (file.size === 0) return error("This file is empty. Select another file.");
  if (file.size > config.max_file_bytes) {
    return error(`This file is too large (${formatSize(file.size)}). At most ${formatSize(config.max_file_bytes)} are possible. Export it as MP3 to make it smaller.`);
  }
  if (duration !== null && duration < config.min_seconds) {
    return error(`This show is too short (${formatTime(duration)}). At least ${config.min_seconds} seconds are needed.`);
  }
  if (duration > config.max_hours * 3600) {
    return error(`This show is too long (${formatTime(duration)}). At most ${config.max_hours} hours are possible. Split it into two shows.`);
  }
  return [];
}

export function coverErrors() {
  const cover = $("cover").files[0];
  if (!cover) return [];
  if (!["image/jpeg", "image/png"].includes(cover.type)) {
    return [{ id: "cover", text: "This kind of image is not accepted. Select a JPEG or PNG image." }];
  }
  if (cover.size > MAX_COVER_BYTES) {
    return [{ id: "cover", text: `This image is too large (${formatSize(cover.size)}). Select an image of at most 10 MB.` }];
  }
  return [];
}

export function detailErrors() {
  const errors = [];
  if (!cleanShow($("show").value, app.config.station)) errors.push({ id: "show", text: "Enter the name of your show." });
  const problem = currentProblem();
  if (problem?.id === "show") errors.push(problem);
  if (!$("date").value) errors.push({ id: "date", text: "Enter the full date when the show was on air." });
  if (problem?.id === "custom-name") errors.push(problem);
  errors.push(...coverErrors());
  const description = countCharacters($("description").value.trim());
  if (description > MAX_DESCRIPTION) {
    errors.push({ id: "description", text: `The description has ${description} characters. Shorten it to ${MAX_DESCRIPTION}.` });
  }
  if (tagList().length > MAX_TAGS) {
    errors.push({ id: "tags", text: `You entered ${tagList().length} tags. Remove some, so that at most ${MAX_TAGS} are left.` });
  }
  const { problem: hostsProblem } = parseHosts($("hosts").value);
  if (hostsProblem && isForMixcloud()) errors.push({ id: "hosts", text: hostsProblem });
  const unread = parseTracklist($("tracklist").value).errors;
  if (unread.length) {
    const lines = unread.map(({ line, text }) => `Line ${line}: "${text}".`).join(" ");
    errors.push({
      id: "tracklist",
      text: `${plural(unread.length, "line")} of the tracklist cannot be read. ${lines} Write each line like this: Artist - Title. A time in front is optional: 12:30 Artist - Title`
    });
  }
  return errors;
}

const targetErrors = () => (app.config.manages_archive && !readTargets().length
  ? [{ id: "target-mixcloud", text: "Choose Mixcloud, the station's restream, or both." }] : []);

const soundErrors = () => (app.duration === null ? [] : readCut().errors);

// The errors of the whole draft. A resumed upload keeps its details, so only the cover is checked.
export const draftErrors = () =>
  (app.resumable ? coverErrors() : [...fileErrors(), ...targetErrors(), ...detailErrors(), ...soundErrors()]);

// ---------- Texts that follow the form ----------

const nameFields = () => ({ show: $("show").value, date: $("date").value, name: customName() });
const currentProblem = () => nameProblem(nameFields(), app.config.station, app.config.max_name_chars);

function currentName() {
  const { station } = app.config;
  if (customName() === null && !cleanShow($("show").value, station)) return "";
  return publishedName({ ...nameFields(), date: $("date").value || "(date missing)" }, station);
}

// The published name, its length and the button of the panel "Different name".
function renderName() {
  const { station, max_name_chars: max } = app.config;
  const isCustom = customName() !== null;
  const name = currentName();
  const count = name ? nameLength(nameFields(), station) : 0;
  const text = `${count}${Number.isFinite(max) ? ` of ${max}` : ""} characters`;
  $("name-preview").textContent = name || (isCustom ? "Enter the complete name." : "Enter the show name first.");
  fill($("name-count"), name && text);
  $("custom-name-count").textContent = text;
  $("custom-name-field").hidden = !isCustom;
  const isWrong = currentProblem()?.id === "custom-name";
  $("open-name").classList.toggle("has-error", isWrong);
  $("name-summary").textContent = isWrong ? "Error: check the complete name" : isCustom ? "Different name in use" : "Standard name in use";
}

// The button of the Sound panel says what can be done there, what was changed, or what is wrong.
function renderSoundButton() {
  const { file, duration } = app;
  const jingles = !$("jingles").hidden;
  let text = `Cut${jingles ? ", jingles" : ""} (optional)`;
  if (!file) text = `Choose a file first. Then cut it${jingles ? " or add jingles" : ""}.`;
  else if (duration === null) text = "Not possible, because your browser cannot play this file.";
  else if (soundErrors().length) {
    text = `Error: check ${soundErrors().map(({ id }) => id).join(" and ")}`;
  } else {
    const { start, end } = readCut();
    const edit = readEdit();
    const changes = [
      (edit.start !== null || edit.end !== null) && `cut to ${formatTime(end - start)}`,
      edit.jingle_start && "jingle before the show", edit.jingle_end && "jingle after the show"
    ].filter(Boolean);
    if (changes.length) text = capitalize(changes.join(", "));
  }
  $("open-sound").disabled = duration === null;
  $("edit-summary").textContent = text;
  $("open-sound").classList.toggle("has-error", soundErrors().length > 0);
}

// Shows the choice of the places, and jingles and hosts only if the show goes to Mixcloud.
function renderTargets() {
  const { manages_archive: isManaged, jingles } = app.config;
  $("step-targets").hidden = app.place?.view !== "form" || !isManaged;
  fill($("targets-hint"), isForMixcloud() ? "" : ONLY_ON_MIXCLOUD);
  $("hosts-field").hidden = !isForMixcloud();
  $("jingles").hidden = !jingles.length || !isForMixcloud();
}

export function render() {
  renderName();
  renderTargets();
  const date = $("date").value;
  const now = new Date();
  const today = [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((n) => String(n).padStart(2, "0")).join("-");
  $("date-note").textContent = date > today ? "Please check: this date is in the future. You can still upload." : "";
  let coverText = "";
  if (!$("cover").files[0]) {
    if (app.correction) coverText = "Without a new image, the current cover stays.";
    else if (app.draft.cover) coverText = `Please select the cover image again: ${app.draft.cover}`;
  }
  $("cover-info").textContent = coverText;
  $("recent-field").hidden = Boolean(app.correction) || !schedule.length;
  $("show-hint").hidden = Boolean(app.correction);
  $("show").setAttribute("aria-describedby", app.correction ? "show-error" : "show-hint show-error");
  renderLock();
  if (app.correction) return;
  const title = cleanShow($("show").value, app.config.station) || "New upload";
  if ($("form-title").textContent !== title) $("form-title").textContent = title;
  renderSoundButton();
  showCut();
  renderReview();
  renderReloadNote();
  renderPending();
}

// The button leads to the field that changes the row.
function changeButton(name, target) {
  const button = document.createElement("button");
  const label = document.createElement("span");
  button.type = "button";
  button.className = "quiet";
  button.dataset.target = target;
  label.className = "sr-only";
  label.textContent = ` ${name}`;
  button.append("Change", label);
  button.addEventListener("click", () => {
    go({ selected: "draft", view: "form" }, { focus: false });
    focusOn(target);
  });
  return button;
}

const FINAL = "After the upload you cannot change where the show goes, only delete it.";

function renderReview() {
  const { file, duration } = app;
  const details = readDetails();
  const isCustom = customName() !== null;
  const rows = [
    ["Published as", currentName() || "Not entered yet", ...(isCustom ? ["custom-name", "different name"] : ["show", "name and date"])],
    ...(isCustom ? [["Name and date", `${details.show || "No name"}, ${details.date || "no date"}`, "show"]] : []),
    ["Audio file", file ? `${file.name} (${formatSize(file.size)})` : "Not selected yet", "file"]
  ];
  if (duration !== null) {
    const { start, end, errors } = readCut();
    const { jingle_start: first, jingle_end: last } = readEdit();
    const before = formatTime(duration);
    const isCut = start > 0 || end < duration - 0.1;
    let length = isCut ? `${formatTime(end - start)} (before cutting ${before})` : before;
    let cut = isCut ? `Cut from ${formatTime(start)} to ${formatTime(end)}` : "Not cut";
    if (errors.length) length = cut = "Not valid, check start and end";
    rows.push(["Length", length], ["Sound", cut, "start"]);
    if (!$("jingles").hidden) {
      rows.push(["Jingles", first || last ? `Before the show: ${first ?? "none"}. After the show: ${last ?? "none"}` : "None", "jingle-start"]);
    }
  } else if (file) rows.push(["Sound", "Not changed. The file is uploaded as it is."]);
  if (app.config.manages_archive) rows.push(["Goes to", nameTargets(readTargets()), "target-mixcloud", "where the show goes"]);
  rows.push(
    ["Cover image", $("cover").files[0]?.name ?? "None", "cover"],
    ["Description", details.description || "None", "description"],
    ["Tags", details.tags.join(", ") || "None", "tags"],
    ...(isForMixcloud() ? [["Hosts on Mixcloud", details.hosts.join(", ") || "None", "hosts", "hosts on Mixcloud"]] : []),
    ["Tracklist", details.tracklist.length ? plural(details.tracklist.length, "track") : "None", "tracklist"]
  );
  fillRows($("review"), rows.map(([name, value, target, label = name.toLowerCase()]) =>
    [name, value, target && !$(target).disabled && changeButton(label, target)]));
  fill($("review-cut"), cutNote());
  fill($("review-targets"), app.config.manages_archive ? FINAL : "");
}

// Says which files have to be selected again after a reload.
function renderReloadNote() {
  const missing = [];
  if (!app.file && app.draft.file) missing.push(`the audio file (${app.draft.file.name})`);
  if (!$("cover").files[0] && app.draft.cover) missing.push(`the cover image (${app.draft.cover})`);
  fill($("reload-note"), missing.length ? `Your details were saved. Please select ${missing.join(" and ")} again.` : "");
}

const coverIsMissing = () => Boolean(app.resumable?.cover && !$("cover").files[0]);

function renderPending() {
  const pending = store.read("pending");
  $("pending-note").hidden = !pending || app.uploading;
  if (!pending) return;
  let text = `Select the same file again (${pending.name}) and the upload continues. A new upload replaces it.`;
  if (app.resumable) {
    text = `The upload of "${pending.show}" is not finished. It continues with the details and settings from its start. You can edit the details after publication. Press "Check your show", then "Upload" to continue.`;
    if (coverIsMissing()) text += " Select the cover image again first. Without it, the show gets no cover image.";
  }
  $("pending-text").textContent = text;
}

// The details of a started upload cannot change any more. The cover is sent last and stays free.
function renderLock() {
  const locked = !app.correction && (app.uploading || Boolean(app.resumable));
  for (const id of LOCKED) $(id).disabled = locked;
  $("file").disabled = app.uploading;
  $("cover").disabled = app.uploading;
}

// ---------- Schedule ----------

// Fills in the date of the latest show with the entered name.
export function fillDate(replaceDate) {
  const { draft } = app;
  const matches = matchSchedule($("show").value, schedule, app.config.station);
  const free = !app.correction && (!$("date").value || (replaceDate && draft.dateAuto));
  if (free && (matches.length || draft.dateAuto)) {
    const date = matches[0]?.dateUK ?? "";
    if (date && date !== $("date").value) announce(`Date set to ${date}`);
    $("date").value = date;
    draft.dateAuto = Boolean(date);
  }
  syncRecent();
}

// Clears the choice under "Recently aired" when name or date no longer belong to it.
function syncRecent() {
  const recent = schedule[$("recent").value];
  if (recent && (recent.title !== $("show").value || recent.dateUK !== $("date").value)) $("recent").value = "";
}

let scheduleAsked = false;
export async function loadSchedule() {
  if (scheduleAsked) return;
  scheduleAsked = true;
  try {
    schedule = (await app.client.schedule())
      .filter((entry) => typeof entry.title === "string" && /^\d{4}-\d\d-\d\d$/.test(entry.dateUK));
    $("recent").append(...schedule.map((entry, index) => new Option(`${entry.title}, ${entry.dateUK}`, index)));
    fillDate(false);
    saveFields();
    render();
    renderList();
  } catch {
    $("schedule-note").hidden = false;
  }
}

$("recent").addEventListener("change", () => {
  const entry = schedule[$("recent").value];
  if (!entry) return;
  $("show").value = entry.title;
  $("date").value = entry.dateUK;
  if (!app.correction) app.draft.dateAuto = true;
  fillDate(false);
  setFieldError("show", "");
  setFieldError("date", "");
  announce(`Show set to ${entry.title}. Date set to ${entry.dateUK}`);
});

$("show").addEventListener("input", () => fillDate(true));
$("date").addEventListener("input", () => {
  if (!app.correction) app.draft.dateAuto = false;
  syncRecent();
});

// Starts with the standard name when nothing was typed before.
$("custom-name-on").addEventListener("change", () => {
  setFieldError("custom-name", "");
  const { show, date } = nameFields();
  if ($("custom-name-on").checked && !$("custom-name").value && show.trim() && date) {
    $("custom-name").value = publishedName({ show, date }, app.config.station);
  }
});

for (const id of Object.values(TARGETS)) {
  $(id).addEventListener("change", () => {
    setFieldError("target-mixcloud", "");
    if (id === "target-mixcloud" && !$(id).checked) announce(ONLY_ON_MIXCLOUD);
  });
}

// ---------- Selecting files ----------

function describeFile(file, duration) {
  const size = formatSize(file.size);
  return duration === null
    ? `${size}. Your browser cannot play this file, so you cannot listen to it or edit it here. You can still upload it.`
    : `${size}, length ${formatTime(duration)}`;
}

// Fills the form with the details of the unfinished upload that belongs to the selected file.
function takePending(pending) {
  app.resumable = pending;
  const values = { ...fieldsFromDetails(pending.body), targets: targetsOf(pending.body) };
  Object.assign(app.draft, values);
  if (app.correction) return; // written when the draft is opened again
  writeFields(values);
  if (app.duration === null) return;
  const { edit } = pending.body;
  writeEditFields({ "jingle-start": edit.jingle_start, "jingle-end": edit.jingle_end }, edit);
}

async function openFile() {
  const { draft } = app;
  const chosen = $("file").files[0] ?? null;
  const isSame = chosen && draft.file?.name === chosen.name && draft.file?.size === chosen.size;
  Object.assign(app, { file: chosen, duration: null, resumable: null });
  player.unload();
  setFieldError("file", "");
  $("edit-message").textContent = "";
  $("file-info").textContent = chosen ? "Opening the file." : "";
  draft.file = chosen && { name: chosen.name, size: chosen.size };
  resettle();
  if (chosen) {
    const length = await player.load(chosen).catch(() => null);
    if (app.file !== chosen) return;
    app.duration = length;
    if (length !== null) {
      if (!isSame) for (const id of CUT_FIELDS) $(id).value = "";
      $("pos").max = Math.floor(length);
      showPosition();
    }
    const info = describeFile(chosen, length);
    const [problem] = fileErrors();
    if (problem) setFieldError("file", problem.text);
    $("file-info").textContent = info;
    announce(problem ? problem.text : `Selected: ${info}`);
    const pending = store.read("pending");
    if (pending && pending.name === chosen.name && pending.size === chosen.size && pending.modified === chosen.lastModified) {
      takePending(pending);
    }
  }
  if (app.correction) saveDraft();
  else saveFields();
  resettle();
  if (coverIsMissing()) {
    announce("Select the cover image again, then check your show and press Upload to continue. Without it, the show gets no cover image.");
  } else if (app.resumable) continueUpload();
}

// Forgets a file that can no longer be read. The browser reports the same file again only if the field is empty.
export function forgetFile() {
  $("file").value = "";
  $("file-info").textContent = "";
  Object.assign(app, { file: null, duration: null, resumable: null });
  player.unload();
}

$("file").addEventListener("change", () => { app.opening = openFile(); });

$("cover").addEventListener("change", () => {
  const [problem] = coverErrors();
  setFieldError("cover", problem?.text ?? "");
  if (!app.correction) app.draft.cover = $("cover").files[0]?.name ?? null;
});

$("pending-discard").addEventListener("click", () => {
  dropPending();
  render();
  $("file").focus();
  announce("The unfinished upload was dropped. You can change everything and upload again.");
});

// Empties the form after the upload.
export function resetForm() {
  for (const id of ["file", "cover", "recent"]) $(id).value = "";
  writeFields({});
  writeEditFields({}, {});
  fillDate(false);
  app.opening = openFile();
}

// Every entry is saved at once.
for (const type of ["input", "change"]) {
  $("main").addEventListener(type, ({ target }) => {
    if (["key-link", "file", "pos"].includes(target.id) || target.closest("#step-delete")) return;
    if (type === "input" && $(`${target.id}-error`)) setFieldError(target.id, "");
    saveFields();
    render();
    renderList();
    if (app.place) setTitle();
  });
}
