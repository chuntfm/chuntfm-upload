// Shows that wait, are processed, need attention or are published, and the state of the system. Nothing can be changed here.
import { $, fill, fillRows, formatSize } from "../../js/dom.js";
import { nameTargets } from "../../js/targets.js";
import { timeOf } from "../../js/timefmt.js";
import { app } from "./state.js";
import { PROBLEMS, STATES } from "./texts.js";
import { replaceRows } from "./views.js";

const stateOf = ({ state }) => STATES[state] ?? { word: "Unknown", needsAttention: true, text: "" };

const adder = (item) => (tag, className, content, parent = item) => {
  const element = document.createElement(tag);
  element.className = className;
  element.textContent = content;
  parent.append(element);
  return element;
};

function createItem(show) {
  const { word, needsAttention, text = "" } = stateOf(show);
  const item = document.createElement("li");
  const add = adder(item);
  add("p", "strong", show.name);
  const badge = add("p", `state ${needsAttention ? "failed" : "active"}`, "");
  const label = document.createElement("span");
  label.className = "sr-only";
  label.textContent = "Status: ";
  badge.append(label, word);
  add("p", "hint", `${show.host}, since ${timeOf(show.since)}`);
  if (show.reason ?? text) add("p", "reason", show.reason ?? text);
  return item;
}

function createPublished({ name, host, uploaded, places, url }) {
  const item = document.createElement("li");
  const add = adder(item);
  add("p", "strong", name);
  add("p", "hint", `${host}, uploaded ${timeOf(uploaded)}, ${nameTargets(places)}`);
  if (/^https?:\/\//.test(url ?? "")) {
    const link = add("a", "button", "Open show (new tab)");
    link.href = url;
    link.target = "_blank";
    link.rel = "noreferrer noopener";
    link.dataset.item = url;
    add("span", "sr-only", ` ${name}`, link);
  }
  return item;
}

export function renderShows() {
  const { shows = [], published = [], system } = app.overview ?? {};
  const isBroken = (show) => Boolean(stateOf(show).needsAttention);
  for (const [name, items] of [["attention", shows.filter(isBroken)], ["progress", shows.filter((show) => !isBroken(show))]]) {
    $(`${name}-shows`).hidden = !items.length;
    $(`${name}-list`).replaceChildren(...items.map(createItem));
  }
  $("published-shows").hidden = !published.length;
  replaceRows($("published-list"), published.map(createPublished));
  fill($("shows-empty"), !app.overview ? "The shows are not loaded." : shows.length ? "" : "No shows are waiting, and none need attention.");
  $("system").hidden = !system;
  if (!system) return;
  $("problems").hidden = !system.problems.length;
  $("problems").replaceChildren(...system.problems.map((problem) => {
    const item = document.createElement("li");
    item.textContent = PROBLEMS[problem] ?? problem;
    return item;
  }));
  fillRows($("system-details"), [
    ["Free space", system.free_bytes === null ? "Not known" : formatSize(system.free_bytes)],
    ["Last run of the cron job", system.last_run === null ? "Not known" : timeOf(system.last_run)],
    ["Second server", system.problems.includes("unreachable") ? "Not reachable" : "Reachable"]
  ]);
}
