// The error summary and the errors at the fields.
import { $, announce, explain, setFieldError } from "./dom.js";
import { render } from "./form.js";
import { app } from "./state.js";
import { closePanel, go, openPanel, panelCovers, panelOf, setTitle, sideBySide } from "./views.js";

export function clearErrors() {
  $("error-summary").hidden = true;
  $("error-summary").replaceChildren();
  for (const box of document.querySelectorAll(".error")) {
    const id = box.id.replace(/-error$/, "");
    if ($(id)) setFieldError(id, "");
  }
}

// Moves the focus to a field and opens or closes a panel first if needed.
export function focusOn(id) {
  const panel = panelOf(id);
  if (app.place && panel) openPanel(panel, { focus: id });
  else if (app.place && panelCovers()) closePanel({ focus: id });
  else $(id).focus();
}

// Each error is { id, text }; without an id it belongs to no field.
export function showErrors(errors) {
  clearErrors();
  if (app.place) {
    const ids = errors.map(({ id }) => id).filter(Boolean);
    const { selected, view, pane } = app.place;
    if (ids.length && selected === "draft" && view !== "form") go({ selected, view: "form" }, { replace: true, focus: false });
    else if (pane === "list") go({ ...app.place, pane: "detail" }, { focus: false });
    // A panel opens for its errors only where the summary stays visible beside it.
    const panels = ids.map(panelOf).filter(Boolean);
    if (!sideBySide.matches) closePanel({ focus: false });
    else if (panels.length && !panels.includes(app.place.panel)) openPanel(panels[0], { replace: true, focus: null });
  }
  const title = document.createElement("h2");
  title.textContent = errors.length === 1 ? "There is a problem" : `There are ${errors.length} problems`;
  const list = document.createElement("ul");
  for (const { id, text } of errors) {
    const item = document.createElement("li");
    if (id) {
      const link = document.createElement("a");
      link.href = `#${id}`;
      link.textContent = text;
      item.append(link);
      setFieldError(id, text);
    } else item.textContent = text;
    list.append(item);
  }
  $("error-summary").append(title, list);
  $("error-summary").hidden = false;
  $("error-summary").focus();
  if (!app.place) return;
  render();
  setTitle();
}

export function showApiError(error) {
  const errors = Object.entries(error.fields ?? {}).map(([field, text]) => {
    const id = { size: "file", ext: "file", duration: "file", targets: "target-mixcloud", name: $("custom-name-on").checked ? "custom-name" : "show" }[field] ?? field;
    return $(`${id}-error`) ? { id, text } : { text };
  });
  showErrors(errors.length ? errors : [{ text: explain(error) }]);
}

// Shows the error of an upload that stopped in the background, as soon as the draft is opened.
export function showWaitingProblem() {
  const { problem, place } = app;
  if (!problem || place.selected !== "draft" || place.pane !== "detail") return;
  app.problem = null;
  setTimeout(() => showApiError(problem));
}

export function keepProblem(error) {
  app.problem = error;
  announce("The upload stopped. Select it in the list to see the reason.");
}
