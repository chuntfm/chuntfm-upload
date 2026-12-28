// Requests that wait for a decision, and the panel in which they are approved or refused.
import { $, announce, fill, fillRows, setFieldError } from "../../js/dom.js";
import { nameTargets, targetsOf } from "../../js/targets.js";
import { formatTime } from "../../js/timefmt.js";
import { createQuestion } from "./confirm.js";
import { canonicalText, sign } from "./signing.js";
import { act, app } from "./state.js";
import { refresh } from "./refresh.js";
import { explain, nameOf, timeOf } from "./texts.js";
import { closePanel, isSelected, openPanel, replaceRows } from "./views.js";

const GONE = "This request is no longer open. It was already decided, or the host has withdrawn it.";

export const requestOf = (number) => app.overview?.requests.find((request) => request.number === number) ?? null;

// ---------- List ----------

function createRow(request) {
  const item = document.createElement("li");
  const button = document.createElement("button");
  const add = (className, text) => {
    const element = document.createElement("span");
    element.className = className;
    element.textContent = text;
    button.append(element, " ");
  };
  button.type = "button";
  button.className = "entry";
  button.dataset.item = request.number;
  button.setAttribute("aria-expanded", String(isSelected("panel-request", request.number)));
  button.setAttribute("aria-controls", "panel-request");
  add("name", request.name);
  add("when", [
    request.host,
    request.kind === "deletion" ? `from ${nameOf(request.places)}` : `length ${formatTime(request.length)}`,
    timeOf(request.asked)
  ].join(", "));
  button.addEventListener("click", () => openPanel("panel-request", request.number));
  item.append(button);
  return item;
}

export function renderRequests() {
  const requests = app.overview?.requests ?? [];
  for (const kind of ["deletion", "show"]) {
    const rows = requests.filter((request) => request.kind === kind);
    $(`${kind}-requests`).hidden = !rows.length;
    replaceRows($(`${kind}-list`), rows.map(createRow));
  }
  fill($("requests-empty"), !app.overview ? "The requests are not loaded." : requests.length ? "" : "No requests are waiting.");
}

// ---------- Panel ----------

const question = createQuestion("request-question", [$("request-buttons")]);
let shown = null; // copy of what the panel shows. Exactly this is signed.

export function fillRequest(number) {
  shown = structuredClone(requestOf(number));
  question.close();
  $("reason").value = "";
  setFieldError("reason", "");
  fill($("request-error"), "");
  $("request-name").textContent = shown?.name ?? "";
  if (!shown) return $("request-details").replaceChildren();
  const isDeletion = shown.kind === "deletion";
  const word = isDeletion ? "deletion" : "show";
  $("request-title").textContent = isDeletion ? "Deletion request" : "Show to approve";
  $("approve").textContent = `Approve ${word}`;
  $("approve").classList.toggle("destructive", isDeletion);
  $("refuse").textContent = `Refuse ${word}`;
  fillRows($("request-details"), [
    ["Host", shown.host],
    isDeletion ? ["Remove from", nameOf(shown.places)] : ["Goes to", nameTargets(targetsOf(shown))],
    ...(shown.mixcloud_key ? [["Address on Mixcloud", shown.mixcloud_key]] : []),
    ...(shown.length === null ? [] : [["Length", formatTime(shown.length)]]),
    [isDeletion ? "Requested" : "Uploaded", timeOf(shown.asked)],
    ["Request number", String(shown.number)]
  ]);
}

// Closes the panel if its request was decided elsewhere or is not the same any more. Returns whether it was closed.
export function checkRequest() {
  if (!shown || app.place?.panel !== "panel-request") return false;
  const current = requestOf(shown.number);
  if (!current) closePanel(GONE);
  else if (JSON.stringify(current) !== JSON.stringify(shown)) closePanel("This request has changed. Please look at it again.");
  else return false;
  return true;
}

const RESULTS = {
  deletion: {
    approve: (name) => `The deletion of "${name}" was approved. It can take up to an hour.`,
    refuse: (name) => `The deletion of "${name}" was refused. The show stays as it is.`
  },
  show: {
    approve: (name) => `"${name}" was approved. It will be published within about an hour.`,
    refuse: (name) => `"${name}" was refused. It will not be published.`
  }
};

async function decide(decision) {
  const request = shown;
  const reason = decision === "refuse" ? $("reason").value.trim() || null : null;
  fill($("request-error"), "");
  setFieldError("reason", "");
  announce("Sending the decision");
  const remove = () => {
    app.overview.requests = app.overview.requests.filter(({ number }) => number !== request.number);
  };
  const isStillOpen = () => isSelected("panel-request", request.number);
  const answer = await act(async (client, { secret }) => {
    const time = Math.floor(Date.now() / 1000);
    const signature = await sign(secret, canonicalText(request, decision, time));
    return client.decide({ number: request.number, decision, reason, time, signature });
  }, (error) => {
    if (error.code === "gone") {
      remove();
      if (isStillOpen()) closePanel(GONE);
      else announce(GONE);
      return refresh();
    }
    if (error.fields?.reason && isStillOpen()) {
      setFieldError("reason", error.fields.reason);
      return $("reason").focus();
    }
    const text = `Error: ${explain(error)}`;
    if (isStillOpen()) fill($("request-error"), text);
    announce(text);
  });
  if (!answer) return;
  remove();
  const text = RESULTS[request.kind][decision](request.name);
  if (isStillOpen()) closePanel(text);
  else announce(text);
  await refresh();
}

$("refuse").addEventListener("click", () => decide("refuse"));
$("approve").addEventListener("click", () => {
  if (!shown.places?.includes("mixcloud")) return decide("approve");
  question.open({
    from: $("approve"),
    text: `Delete "${shown.name}" from ${nameOf(shown.places)}? This cannot be undone.`,
    yes: "Approve deletion",
    isFinal: true,
    run: () => decide("approve")
  });
});
$("reason").addEventListener("input", () => setFieldError("reason", ""));
