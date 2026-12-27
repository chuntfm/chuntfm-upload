// What is shown: a section, its panel, or the login. Each step is an entry in the browser history.
import { $, announce, fill, isVisible, plural } from "../../js/dom.js";
import { renderMessages } from "./messages.js";
import { fillAdd, fillHost, hostOf, renderHosts } from "./hosts.js";
import { fillRequest, renderRequests, requestOf } from "./requests.js";
import { renderShows } from "./shows.js";
import { app } from "./state.js";

const SECTIONS = ["requests", "shows", "hosts"];
const PANELS = {
  "panel-request": { fill: fillRequest, exists: (item) => Boolean(requestOf(item)), row: (item) => rowOf("requests", item) },
  "panel-host": { fill: fillHost, exists: (item) => Boolean(hostOf(item)), row: (item) => rowOf("hosts", item) },
  "panel-add": { fill: fillAdd, exists: () => true, row: () => $("open-add") }
};
const rowOf = (section, item) =>
  [...$(`section-${section}`).querySelectorAll("[data-item]")].find((row) => row.dataset.item === String(item));
const titleOfPanel = (panel) => $(panel).querySelector("h2");
const sideBySide = window.matchMedia("(min-width: 80rem) and (min-height: 30rem)");

// The history holds only numbers. The places behind them name hosts, so they stay in memory.
let places = [];
let step = 0;
const remember = (method = "replaceState") => {
  places = [...places.slice(0, method === "pushState" ? step : places.length)];
  places[step] = app.place;
  history[method]({ step }, "");
};

function currentTitle() {
  if (app.place.panel && !(sideBySide.matches && app.place.pane === "list")) return titleOfPanel(app.place.panel);
  return $(app.place.pane === "list" ? "sections-title" : `${app.place.section}-title`);
}

const setTitle = (text) => { document.title = `${text} - ChuntFM station`; };

// Moves the focus to the heading if the element that had it is gone or hidden and no other one has got it.
function rescueFocus(focused) {
  const current = document.activeElement;
  if (focused !== document.body && (current === document.body || !isVisible(current))) currentTitle().focus();
}

// ---------- Rendering ----------

// Fills a list again and leaves the focus on the same row.
export function replaceRows(list, rows) {
  const item = list.contains(document.activeElement) ? document.activeElement.dataset.item : undefined;
  list.replaceChildren(...rows);
  if (item !== undefined) [...list.querySelectorAll("[data-item]")].find((row) => row.dataset.item === item)?.focus();
}

export function isSelected(panel, item) {
  return app.place?.panel === panel && String(app.place.item) === String(item);
}

function renderCounts() {
  const counts = app.overview?.counts;
  const texts = {
    requests: counts && (counts.requests ? `${counts.requests} waiting` : "None waiting"),
    shows: counts && (counts.attention ? `${counts.attention} ${counts.attention === 1 ? "needs" : "need"} attention` : "All in order"),
    hosts: app.hosts && plural(app.hosts.hosts.length, "host")
  };
  for (const section of SECTIONS) {
    const entry = $(`go-${section}`);
    entry.querySelector(".when").textContent = texts[section] || "Not loaded";
    if (app.place?.section === section) entry.setAttribute("aria-current", "true");
    else entry.removeAttribute("aria-current");
  }
}

// Writes all lists again. An open panel is left as it is.
export function render() {
  const focused = document.activeElement;
  renderCounts();
  renderRequests();
  renderShows();
  renderMessages();
  renderHosts();
  $("open-add").setAttribute("aria-expanded", String(app.place?.panel === "panel-add"));
  if (app.place) rescueFocus(focused);
}

function show(before, focus) {
  const { pane, section, panel, item } = app.place;
  const focused = document.activeElement;
  document.body.dataset.pane = pane;
  delete document.body.dataset.view;
  $("view-nokey").hidden = true;
  $("view-login").hidden = true;
  $("loading").hidden = true;
  $("sections").hidden = false;
  $("go-back").hidden = false;
  for (const name of SECTIONS) $(`section-${name}`).hidden = name !== section;
  if (panel) document.body.dataset.panel = panel;
  else delete document.body.dataset.panel;
  for (const [id, { fill: write }] of Object.entries(PANELS)) {
    $(id).hidden = id !== panel;
    const isNew = before?.panel !== panel || before?.item !== item;
    if (isNew) write(id === panel ? item : null);
  }
  render();
  setTitle(currentTitle().textContent);
  if (!focus) return rescueFocus(focused);
  window.scrollTo(0, 0);
  if (before?.section !== section) $("detail").scrollTo(0, 0);
  if (panel) $(panel).querySelector(".side-body").scrollTo(0, 0);
  (focus === true ? currentTitle() : focus() ?? currentTitle()).focus();
}

// ---------- Moving ----------

const isSame = (a, b) => ["pane", "section", "panel", "item"].every((name) => a?.[name] === b?.[name]);

function settle({ pane = "detail", section = "requests", panel = null, item = null }) {
  if (panel && !PANELS[panel].exists(item)) panel = null;
  return { pane: panel ? "detail" : pane, section, panel, item: panel ? item : null };
}

function change(wanted, focus) {
  const before = app.place;
  app.place = settle(wanted);
  if (!isSame(before, app.place)) say("");
  show(before, focus);
}

// focus: true for the heading, a function that finds an element, or false to leave it where it is
export function go(wanted, { replace = false, focus = true } = {}) {
  const before = app.place;
  change(wanted, focus);
  if (replace || !before || isSame(before, app.place)) return remember();
  step += 1;
  remember("pushState");
}

// The text about the last action, below the title bar of the section
export function say(text) {
  const { section } = app.place;
  $(`section-${section}`).querySelector(".title-bar").after($("message"));
  fill($("message"), text);
  if (text) announce(text);
}

export function openPanel(panel, item = null) {
  if (isSelected(panel, item)) return closePanel();
  go({ ...app.place, pane: "detail", panel, item }, { replace: Boolean(app.place.panel) });
}

// Moves the focus to the row of the panel. If it is gone, to the heading of the section.
export function closePanel(text = "") {
  const { panel, item } = app.place;
  go({ ...app.place, panel: null }, { replace: true, focus: () => {
    const row = PANELS[panel].row(item);
    return row && isVisible(row) ? row : null;
  } });
  if (text) say(text);
}

for (const section of SECTIONS) {
  $(`go-${section}`).addEventListener("click", () => go({ section }));
}
for (const panel of Object.keys(PANELS)) $(panel).querySelector(".close").addEventListener("click", () => closePanel());
$("go-back").addEventListener("click", () => go({ ...app.place, pane: "list", panel: null }));

window.addEventListener("popstate", (event) => {
  if (!app.place) return;
  const place = places[event.state?.step];
  if (!place) return remember();
  const before = app.place;
  const direction = Math.sign(event.state.step - step);
  step = event.state.step;
  change(place, true);
  remember();
  // Nothing would change, for example after a panel was closed. Goes one step further.
  if (isSame(before, app.place) && step > 0) history.go(direction);
});

// Beside the sections the content can be used without selecting a section first.
$("detail").addEventListener("focusin", () => {
  if (app.place?.pane !== "list") return;
  app.place = { ...app.place, pane: "detail" };
  document.body.dataset.pane = "detail";
  remember();
});

// ---------- Before the login ----------

// Shows one of the two screens before the login. Everything that was shown is removed from the page.
export function showGate(view) {
  app.place = null;
  for (const { fill: write } of Object.values(PANELS)) write(null);
  render();
  fill($("message"), "");
  delete document.body.dataset.panel;
  document.body.dataset.view = "nokey";
  document.body.dataset.pane = "detail";
  for (const id of ["loading", "sections", "go-back", "lock", ...Object.keys(PANELS), ...SECTIONS.map((name) => `section-${name}`)]) $(id).hidden = true;
  for (const id of ["view-nokey", "view-login"]) $(id).hidden = id !== view;
  setTitle($(view).querySelector("h2").textContent);
}
