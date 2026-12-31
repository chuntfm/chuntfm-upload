// The Sound panel: player, cut, jingles and preview.
import { $, announce, fill, setFieldError } from "./dom.js";
import { cutNote, readCut, readEdit, render, rewriteTime, saveFields } from "./form.js";
import { createPlayer } from "./player.js";
import { app } from "./state.js";
import { formatTime, formatTimeExact } from "./timefmt.js";

const PREVIEW_SECONDS = 15;

export const player = createPlayer({
  onTime: showPosition,
  onChange: () => {
    const label = player.playing ? "Pause" : "Play";
    if ($("play").getAttribute("aria-label") !== label) $("play").setAttribute("aria-label", label);
    $("play").classList.toggle("playing", player.playing);
  },
  onError: () => sayEdit("The browser could not play this sound. You can still upload your show.")
});

let previewRun = 0; // a stopped preview does not start after a slow jingle has loaded

// Stops all sound without a message.
export function silence() {
  previewRun += 1;
  player.stopAll();
}

// Shows and announces a message. more is only announced.
function sayEdit(text, more = "") {
  $("edit-message").textContent = text;
  announce([text, more].filter(Boolean).join(". "));
}

// ---------- Player ----------

function describePosition() {
  $("pos").setAttribute("aria-valuetext", `${formatTime(player.position)} of ${formatTime(app.duration)}`);
}

export function showPosition() {
  if (app.duration === null) return;
  $("pos").value = player.position;
  $("pos-text").textContent = formatTime(player.position);
  $("pos-total").textContent = formatTimeExact(Math.floor(app.duration));
  // A focused slider would be read out again and again while the show plays.
  if (!player.playing || document.activeElement !== $("pos")) describePosition();
}

$("pos").addEventListener("input", () => {
  player.seek(Number($("pos").value));
  describePosition();
});
$("play").addEventListener("click", () => {
  previewRun += 1;
  player.toggle();
});
$("stop-all").addEventListener("click", () => {
  silence();
  sayEdit("All sound stopped");
});
for (const [id, seconds] of [["back-60", -60], ["back-10", -10], ["back-1", -1], ["fwd-1", 1], ["fwd-10", 10], ["fwd-60", 60]]) {
  $(id).addEventListener("click", () => {
    player.seek(player.position + seconds);
    sayEdit(`Position ${formatTime(player.position)}`);
  });
}

// ---------- Cut ----------

const SIDES = { start: "Start", end: "End" }; // the words on the flags
const KEY_SECONDS = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, PageUp: 60, PageDown: -60 };
let noteSaid = false; // the note for a strong cut is announced when it appears

// Puts a handle at its time. The flag points to the middle of the bar, so it always has room.
function drawHandle(id, seconds, isSet) {
  const handle = $(`${id}-handle`);
  const [flag, text] = ["rect", "text"].map((name) => handle.querySelector(name));
  const share = seconds / app.duration;
  const isLeft = share > 0.5;
  handle.parentNode.setAttribute("x", `${share * 100}%`);
  handle.classList.toggle("set", isSet);
  text.textContent = isSet ? `${SIDES[id]} ${formatTimeExact(seconds)}` : SIDES[id];
  const width = text.getComputedTextLength() + 12;
  flag.setAttribute("width", width);
  flag.setAttribute("x", isLeft ? -width : 0);
  text.setAttribute("x", isLeft ? 6 - width : 6);
  handle.setAttribute("aria-valuemax", Math.floor(app.duration));
  handle.setAttribute("aria-valuenow", Math.floor(seconds));
  handle.setAttribute("aria-valuetext", isSet ? formatTimeExact(seconds) : "Not cut");
  handle.setAttribute("aria-disabled", String($(id).disabled));
}

// Hangs the mark of a chosen jingle on the outer side of its handle.
function drawJingle(id, seconds, isChosen) {
  const mark = $(`${id}-jingle`);
  mark.toggleAttribute("hidden", !isChosen);
  if (!isChosen) return;
  const [block, text] = ["rect", "text"].map((name) => mark.querySelector(name));
  const width = text.getComputedTextLength() + 8;
  const left = id === "start" ? -width - 1 : 1;
  mark.setAttribute("x", `${(seconds / app.duration) * 100}%`);
  block.setAttribute("width", width);
  block.setAttribute("x", left);
  text.setAttribute("x", left + 4);
}

// Draws the kept range, the handles, the jingles and the note. They are hidden while the times are not valid.
export function showCut() {
  const { duration } = app;
  const { start, end, errors } = duration === null ? { errors: [true] } : readCut();
  const note = cutNote();
  fill($("cut-note"), note);
  if (!note) noteSaid = false;
  $("remove-cut").hidden = !$("start").value && !$("end").value;
  for (const id of ["cut-kept", "start-handle", "end-handle", "start-jingle", "end-jingle"]) $(id).toggleAttribute("hidden", errors.length > 0);
  if (errors.length) return;
  $("cut-kept").setAttribute("x", `${(start / duration) * 100}%`);
  $("cut-kept").setAttribute("width", `${((end - start) / duration) * 100}%`);
  const edit = readEdit();
  drawHandle("start", start, edit.start !== null);
  drawHandle("end", end, edit.end !== null);
  drawJingle("start", start, edit.jingle_start !== null);
  drawJingle("end", end, edit.jingle_end !== null);
}

// Shows the errors of the times and returns them as one text.
function checkCut() {
  const { errors } = readCut();
  for (const id of ["start", "end"]) setFieldError(id, errors.find((error) => error.id === id)?.text ?? "");
  return errors.map(({ text }) => text).join(" ");
}

// Checks, saves and shows a changed cut. The note is on screen already, so it is only spoken.
function applyCut(text) {
  const problems = checkCut();
  saveFields();
  render();
  const note = noteSaid ? "" : cutNote();
  if (note) noteSaid = true;
  sayEdit([text, problems].filter(Boolean).join(". "), note);
}

// For example "Show ends at 0:00:39", with the name of the handle
const describeSide = (id) =>
  ($(id).value ? `${$(`${id}-handle`).getAttribute("aria-label")} ${$(id).value}` : `${SIDES[id]} not cut`);

$("remove-cut").addEventListener("click", () => {
  for (const id of ["start", "end"]) $(id).value = "";
  applyCut("Cut removed");
  $("start-handle").focus();
});

// Moves one side of the cut. The handles keep the shortest possible show between them. At its end of the bar a side is not cut.
function moveSide(id, seconds) {
  const { duration, config } = app;
  const { start, end } = readCut();
  const time = id === "start"
    ? Math.max(0, Math.min(seconds, Math.floor(end - config.min_seconds)))
    : Math.min(duration, Math.max(seconds, Math.ceil(start + config.min_seconds)));
  const isCut = id === "start" ? time > 0 : time < duration - 0.1;
  $(id).value = isCut ? formatTimeExact(time) : "";
  showCut();
}

for (const id of ["start", "end"]) {
  $(`set-${id}`).addEventListener("click", () => {
    $(id).value = formatTimeExact(player.position);
    applyCut(describeSide(id));
  });
  $(id).addEventListener("change", () => {
    rewriteTime(id);
    applyCut(readCut().errors.length ? "" : describeSide(id));
  });

  const handle = $(`${id}-handle`);
  let drag = null; // where the handle was taken, and the cut before
  handle.addEventListener("pointerdown", (event) => {
    if (event.button !== 0 || drag || $(id).disabled) return;
    drag = { x: event.clientX, seconds: readCut()[id], before: $(id).value };
    handle.setPointerCapture(event.pointerId);
  });
  handle.addEventListener("pointermove", (event) => {
    if (!drag || event.clientX === drag.x) return;
    const { width } = document.querySelector(".cut-handles").getBoundingClientRect();
    moveSide(id, Math.round(drag.seconds + ((event.clientX - drag.x) / width) * app.duration));
  });
  handle.addEventListener("lostpointercapture", () => {
    const { before } = drag;
    drag = null;
    if ($(id).value !== before) applyCut(describeSide(id));
  });
  // Keeps the page from scrolling while a finger drags the handle.
  handle.addEventListener("touchstart", (event) => event.preventDefault(), { passive: false });
  handle.addEventListener("keydown", (event) => {
    const step = KEY_SECONDS[event.key];
    if (!step || event.altKey || event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    if ($(id).disabled) return;
    moveSide(id, readCut()[id] + step * (event.shiftKey && event.key.startsWith("Arrow") ? 10 : 1));
    applyCut(""); // screen readers read the slider itself
  });
}

// ---------- Jingles and preview ----------

const jingleUrls = new Map();
async function jingleUrl(name) {
  if (!jingleUrls.has(name)) jingleUrls.set(name, URL.createObjectURL(await app.client.jingle(name)));
  return jingleUrls.get(name);
}
for (const id of ["jingle-start", "jingle-end"]) {
  // Loads the jingle early, so that the preview can start at once.
  $(id).addEventListener("change", () => { if ($(id).value) jingleUrl($(id).value).catch(() => {}); });
}

async function preview(part) {
  const problems = checkCut();
  if (problems) return sayEdit(problems);
  const { start, end } = readCut();
  const steps = [part === "start"
    ? { from: start, to: Math.min(start + PREVIEW_SECONDS, end) }
    : { from: Math.max(start, end - PREVIEW_SECONDS), to: end }];
  silence();
  const run = previewRun;
  const name = readEdit()[`jingle_${part}`];
  let note = "";
  if (name) {
    const url = await jingleUrl(name).catch(() => null);
    if (run !== previewRun) return;
    if (url) steps[part === "start" ? "unshift" : "push"]({ url });
    else note = " The jingle could not be loaded and is left out.";
  }
  sayEdit(`Playing the preview of the ${part}.${note}`);
  if (await player.preview(steps)) sayEdit(`The preview of the ${part} is over`);
}
$("preview-start").addEventListener("click", () => preview("start"));
$("preview-end").addEventListener("click", () => preview("end"));
