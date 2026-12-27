// Shows that wait, are processed or need attention, and the state of the system. Nothing can be changed here.
import { $, fill, fillRows, formatSize } from "../../js/dom.js";
import { app } from "./state.js";
import { PROBLEMS, STATES, timeOf } from "./texts.js";

const stateOf = ({ state }) => STATES[state] ?? { word: "Unknown", needsAttention: true, text: "" };

function createItem(show) {
  const { word, needsAttention, text = "" } = stateOf(show);
  const item = document.createElement("li");
  const add = (tag, className, content) => {
    const element = document.createElement(tag);
    element.className = className;
    element.textContent = content;
    item.append(element);
    return element;
  };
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

export function renderShows() {
  const { shows = [], system } = app.overview ?? {};
  const isBroken = (show) => Boolean(stateOf(show).needsAttention);
  for (const [name, items] of [["attention", shows.filter(isBroken)], ["progress", shows.filter((show) => !isBroken(show))]]) {
    $(`${name}-shows`).hidden = !items.length;
    $(`${name}-list`).replaceChildren(...items.map(createItem));
  }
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
