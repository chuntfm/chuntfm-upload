// What is shown: the selected entry, its view and the open panel. Each step is an entry in the browser history.
import { $, announce, isVisible } from "./dom.js";
import { showWaitingProblem } from "./errors.js";
import { render } from "./form.js";
import { canRemove, isLeaving, renderRemoval } from "./remove.js";
import { corrections, entryText, renderList, renderShow, useFields } from "./shows.js";
import { silence } from "./sound.js";
import { app } from "./state.js";
import * as store from "./store.js";

const VIEWS = {
  form: { parts: ["form-intro", "step-file", "step-targets", "step-details", "step-more", "form-actions"], title: "form-title" },
  review: { parts: ["step-review", "review-box"], title: "review-title" },
  progress: { parts: ["step-review", "progress-box"], title: "progress-title" },
  done: { parts: ["step-review", "progress-box"], title: "progress-title" },
  show: { parts: ["show-view"], title: "show-title" },
  correction: {
    parts: ["view-correction", "step-details", "step-more", "correction-help", "correction-actions"],
    title: "correction-title"
  },
  nokey: { parts: ["view-nokey"], title: "nokey-title" }
};
const PARTS = new Set(Object.values(VIEWS).flatMap(({ parts }) => parts));
const PANELS = {
  "step-edit": { button: "open-sound", title: "edit-title" },
  "step-name": { button: "open-name", title: "name-title" },
  "step-delete": { button: "open-delete", title: "delete-title" }
};
const isPossible = (panel, view, selected) => ({
  "step-edit": view === "form" && app.duration !== null,
  "step-name": ["form", "correction"].includes(view),
  "step-delete": view === "show" && canRemove(selected)
}[panel] ?? false);
// The width at which content and panel stand side by side
export const sideBySide = window.matchMedia("(min-width: 80rem) and (min-height: 30rem)");

let step = 0; // position in the browser history

const exists = ({ selected, draft = app.draft.id }) =>
  (selected === "draft" ? app.draft.open && draft === app.draft.id : Boolean(store.getUpload(selected)));

// Selected if nothing else is: the draft, or the latest upload.
export const firstPlace = () => (app.draft.open
  ? { pane: "list", selected: "draft", view: "form" }
  : { pane: "list", selected: store.getUploads()[0]?.id, view: "show" });

// Turns a wanted place into one that exists at the moment.
function settle(wanted) {
  // There is always at least one entry.
  if (!store.getUploads().length) app.draft.open = true;
  if (!exists(wanted)) {
    return settle({ ...(app.place && exists(app.place) ? app.place : firstPlace()), pane: "list", panel: null });
  }
  let { pane = "detail", selected, view, panel = null } = wanted;
  if (selected === "draft") {
    if (app.uploading) {
      // The form of a started upload cannot be opened any more.
      if (view !== "progress") pane = "list";
      view = "progress";
    } else if (view !== "form") view = app.file ? "review" : "form";
  } else if (view === "correction") {
    if (app.uploading || !corrections.has(selected)) view = "show";
  } else if (view !== "done" || app.finished !== selected || isLeaving(store.getUpload(selected).state)) view = "show";
  if (!isPossible(panel, view, selected)) panel = null;
  return { pane, selected, view, panel, draft: app.draft.id };
}

const isSame = (a, b) => ["pane", "selected", "view", "panel"].every((name) => a?.[name] === b?.[name]);

// The address stays as it is, because it holds the personal key.
const remember = (method = "replaceState") => history[method]({ ...app.place, step }, "");

// In one column and on small windows the panel takes the place of the content.
export const panelCovers = () => Boolean(app.place.panel) && !sideBySide.matches;

function titleOf({ pane, view }) {
  if (panelCovers()) return $(PANELS[app.place.panel].title);
  return $(pane === "list" ? "uploads-title" : VIEWS[view].title);
}

export function setTitle() {
  const error = $("error-summary").hidden ? "" : "Error: ";
  document.title = `${error}${titleOf(app.place).textContent} - ChuntFM uploads`;
}

export const focusTitle = () => titleOf(app.place).focus();

// Moves the focus to the heading if the element that had it is hidden now.
export function rescueFocus(focused) {
  if (focused !== document.body && !isVisible(focused)) focusTitle();
}

function showParts(view) {
  document.body.dataset.view = view === "done" ? "progress" : view;
  for (const id of PARTS) $(id).hidden = !VIEWS[view].parts.includes(id);
  // Messages come right after the title bar of the view.
  const bar = $(VIEWS[view].title).closest(".title-bar");
  if (bar.nextElementSibling !== $("error-summary")) bar.after($("error-summary"), $("unavailable"));
  $("loading").hidden = true;
}

function scrollToTop() {
  window.scrollTo(0, 0);
  $("detail").scrollTo(0, 0);
}

// focus: true for the heading, the id of an element, or false to leave the focus where it is
function showPlace(focus) {
  const { pane, selected, view, panel } = app.place;
  const focused = document.activeElement;
  if (panel !== "step-edit") silence();
  useFields(view === "correction" ? selected : null);
  document.body.dataset.pane = pane;
  showParts(view);
  $("uploads").hidden = false;
  $("go-back").hidden = false;
  for (const [id, { button }] of Object.entries(PANELS)) {
    $(id).hidden = id !== panel;
    $(button).setAttribute("aria-expanded", String(id === panel));
  }
  if (panel) document.body.dataset.panel = panel;
  else delete document.body.dataset.panel;
  $("progress-title").textContent = view === "done" ? "Upload complete" : "Uploading your show";
  $("progress-running").hidden = view === "done";
  $("progress-done").hidden = view !== "done";
  $("done-note").hidden = view !== "done";
  renderList();
  renderShow();
  renderRemoval();
  render();
  setTitle();
  if (typeof focus === "string") $(focus).focus();
  else if (focus) {
    scrollToTop();
    focusTitle();
  } else rescueFocus(focused);
  if (view !== "progress") showWaitingProblem();
}

// Changes what is shown. Leaving a view hides its error summary.
function change(wanted, focus) {
  const before = app.place;
  app.place = settle(wanted);
  if (before?.selected !== app.place.selected || before?.view !== app.place.view) {
    $("error-summary").hidden = true;
    fillMessages();
  }
  showPlace(focus);
}

function fillMessages() {
  for (const box of [document.querySelector("#show-view .message"), $("done-message"), $("cancel-note"), $("link-note")]) {
    box.textContent = "";
    box.hidden = true;
  }
}

export function go(wanted, { replace = false, focus = true } = {}) {
  const before = app.place;
  change(wanted, focus);
  if (replace || !before || isSame(before, app.place)) return remember();
  step += 1;
  remember("pushState");
}

// Shows the same place again after something has changed, for example the end of an upload.
export function resettle() {
  go(app.place, { replace: true, focus: false });
}

export function select(id) {
  go({ selected: id, view: id !== "draft" ? "show" : app.uploading ? "progress" : "form" });
  announce(entryText(id));
}

export const isAtDraft = () =>
  app.place.selected === "draft" && (isVisible($("detail")) || panelCovers());

export function showNoKey(reason) {
  app.place = null;
  $("nokey-reason").textContent = reason;
  showParts("nokey");
  $("uploads").hidden = true;
  $("go-back").hidden = true;
  document.title = `${$("nokey-title").textContent} - ChuntFM uploads`;
}

// ---------- Panels ----------

// The panel that contains the element, if any.
export const panelOf = (id) => Object.keys(PANELS).find((panel) => $(panel).contains($(id)));

// Only one panel is open at a time. Changing between them adds no step to the history.
export function openPanel(panel, { replace = Boolean(app.place.panel), focus = PANELS[panel].title } = {}) {
  if (app.place.panel !== panel) go({ ...app.place, pane: "detail", panel }, { replace, focus: false });
  $(panel).querySelector(".side-body").scrollTo(0, 0);
  if (panelCovers()) window.scrollTo(0, 0);
  if (focus) $(focus).focus();
}

// Moves the focus to the button of the panel, or to another element.
export function closePanel({ focus } = {}) {
  const { panel } = app.place;
  if (panel) go({ ...app.place, panel: null }, { replace: true, focus: focus ?? PANELS[panel].button });
}

for (const [panel, { button }] of Object.entries(PANELS)) {
  $(button).addEventListener("click", () => {
    if (app.place.panel === panel) closePanel();
    else openPanel(panel);
  });
  for (const element of $(panel).querySelectorAll(".close, .panel-done")) element.addEventListener("click", () => closePanel());
}

// ---------- Browser history ----------

window.addEventListener("popstate", (event) => {
  if (!app.place) return;
  if (!event.state?.view) return remember(); // a link was typed into the address bar
  const before = app.place;
  const direction = Math.sign(event.state.step - step);
  step = event.state.step;
  change(event.state, false);
  remember();
  if (isSame(before, app.place)) {
    // Nothing would change, for example after a panel was closed. Goes one step further.
    if (step > 0) history.go(direction);
    return;
  }
  const { pane, selected, view, panel } = app.place;
  if (before.pane === pane && before.selected === selected && before.view === view) {
    $(panel ? PANELS[panel].title : PANELS[before.panel].button).focus();
  } else {
    scrollToTop();
    focusTitle();
    if (pane === "detail" && before.selected !== selected) announce(entryText(selected));
  }
});

// Beside the list the content can be used without selecting an entry first.
// Then it stays in view if the window gets narrow, for example under zoom.
$("detail").addEventListener("focusin", () => {
  if (app.place?.pane !== "list") return;
  app.place = { ...app.place, pane: "detail" };
  document.body.dataset.pane = "detail";
  remember();
  setTitle();
});

// Browsers bring only the cursor into view. This shows the whole text box, clear of the bars.
document.addEventListener("focusin", ({ target }) => {
  if (target.matches("textarea")) target.scrollIntoView({ block: "nearest" });
});

$("go-back").addEventListener("click", () => go({ ...app.place, pane: "list", panel: null }));

// Continues the numbering of the history after a reload.
export function restorePlace() {
  const saved = history.state;
  if (!saved?.view) return null;
  step = saved.step;
  return saved;
}
