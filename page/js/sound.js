// The Sound panel: player, cut, jingles and preview.
import { $, announce, setFieldError } from "./dom.js";
import { readCut, readEdit, render, saveFields } from "./form.js";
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

function sayEdit(text) {
  $("edit-message").textContent = text;
  announce(text);
}

// ---------- Player ----------

function describePosition() {
  $("pos").setAttribute("aria-valuetext", `${formatTime(player.position)} of ${formatTime(app.duration)}`);
}

export function showPosition() {
  if (app.duration === null) return;
  $("pos").value = player.position;
  $("pos-text").textContent = formatTime(player.position);
  $("pos-total").textContent = formatTime(app.duration);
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

// Draws the kept range behind the position. Hidden while the times are not valid.
export function showCut() {
  const { duration } = app;
  const { start, end, errors } = duration === null ? { errors: [true] } : readCut();
  for (const id of ["cut-kept", "cut-from", "cut-to"]) $(id).toggleAttribute("hidden", errors.length > 0);
  if (errors.length) return;
  const percent = (seconds) => `${(seconds / duration) * 100}%`;
  $("cut-kept").setAttribute("x", percent(start));
  $("cut-kept").setAttribute("width", percent(end - start));
  for (const [id, time] of [["cut-from", start], ["cut-to", end]]) {
    for (const side of ["x1", "x2"]) $(id).setAttribute(side, percent(time));
  }
}

// Shows the errors of the times and returns them as one text.
function checkCut() {
  const { errors } = readCut();
  for (const id of ["start", "end"]) setFieldError(id, errors.find((error) => error.id === id)?.text ?? "");
  return errors.map((error) => ` ${error.text}`).join("");
}

for (const [id, label] of [["start", "Start"], ["end", "End"]]) {
  $(`set-${id}`).addEventListener("click", () => {
    $(id).value = formatTimeExact(player.position);
    const problems = checkCut();
    sayEdit(`${label} set to ${$(id).value}${problems && "."}${problems}`);
    saveFields();
    render();
  });
  $(id).addEventListener("change", () => {
    const problems = checkCut();
    sayEdit(problems ? problems.trim() : `${label} set to ${$(id).value || "the default"}`);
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
  if (problems) return sayEdit(problems.trim());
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
