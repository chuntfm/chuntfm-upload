// Small helpers for the page: elements, texts and the live region.
import { ApiError } from "./api.js";

export const settings = window.UPLOAD_CONFIG;
export const $ = (id) => document.getElementById(id);
export const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
export const capitalize = (text) => text.charAt(0).toUpperCase() + text.slice(1);
export const isVisible = (element) => element.checkVisibility();

let liveTimer = 0;
// Clears the live region first, so that a repeated message is announced again.
export function announce(text) {
  clearTimeout(liveTimer);
  $("live").textContent = "";
  liveTimer = setTimeout(() => { $("live").textContent = text; }, 50);
}

// Writes a text and hides the element if the text is empty.
export function fill(element, text) {
  element.textContent = text;
  element.hidden = !text;
}

export function setFieldError(id, text) {
  fill($(`${id}-error`), text ? `Error: ${text}` : "");
  if (text) $(id).setAttribute("aria-invalid", "true");
  else $(id).removeAttribute("aria-invalid");
}

export function formatSize(bytes) {
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
  return `${Math.ceil(bytes / 1000)} KB`;
}

// Fills a description list. Each row is [name, value, extra element].
export function fillRows(list, rows) {
  list.replaceChildren(...rows.map(([name, value, extra]) => {
    const row = document.createElement("div");
    const term = document.createElement("dt");
    const text = document.createElement("dd");
    term.textContent = name;
    text.textContent = value;
    row.append(term, text);
    if (extra) {
      const cell = document.createElement("dd");
      cell.className = "change";
      cell.append(extra);
      row.append(cell);
    }
    return row;
  }));
}

// The sentence that explains an error to the host.
export function explain(error) {
  const contact = `Write to ${settings.contact} if you need help.`;
  switch (error.code) {
    case "network":
      return "There is no connection to the server. Check your internet connection and try again.";
    case "invalid_key":
      return `Your personal link is no longer valid. Your details are saved. Ask for a new link at ${settings.contact} and open it in this browser.`;
    case "unavailable":
      return "The station's server cannot be reached. Please try again later.";
    case "correction_waiting":
      return "Changes to this show are still waiting. You can edit it again when they are published.";
    case "gone":
      return "This show is not on Mixcloud, so it cannot be edited.";
    default:
      if (!(error instanceof ApiError)) console.error(error);
      return `${error instanceof ApiError ? error.message : "Something went wrong."} ${contact}`;
  }
}
