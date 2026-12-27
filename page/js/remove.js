// The panel that asks for the deletion of a show or withdraws one that is not published yet, and its texts.
import { isHandle } from "./api.js";
import { $, announce, explain, fill, setFieldError } from "./dom.js";
import { corrections, describeShow, refresh } from "./shows.js";
import { app, clientFor, saveDraft } from "./state.js";
import * as store from "./store.js";
import { targetsOf } from "./targets.js";
import { closePanel, firstPlace, go, resettle } from "./views.js";

const PLACES = { mixcloud: "Mixcloud", archive: "the station's restream archive" };
const BOXES = Object.keys(PLACES).map((place) => [place, $(`delete-${place}`)]);

const isUnpublished = (state) => ["approval", "waiting", "processing"].includes(state);
// Shows that are being removed or are gone
export const isLeaving = (state) => ["requested", "deleting", "deleted", "withdrawn"].includes(state);
// Only these can be removed from the list. Shows that are gone are never added to it again.
export const isGone = (state) => ["deleted", "withdrawn"].includes(state);

const nameOf = (places) => places.map((place) => PLACES[place]).filter(Boolean).join(" and ");

// For a show that the daily check did not find on Mixcloud any more
export function goneText({ places }) {
  if (!app.config.manages_archive) return "This show was removed on Mixcloud. You can upload it again.";
  const restream = places?.includes("archive") ? "but it is still in the station's restream" : "and it is not in the station's restream";
  return `This show was removed on Mixcloud, ${restream}. You can upload it again.`;
}

// Says what happens to a show that is being removed, or what happened to it. Empty for all other shows.
export function removalText({ state, places: left = [], targets, notice, removal }) {
  const places = removal?.places ?? [];
  if (state === "requested") {
    return `Deletion requested${places.length ? ` for ${nameOf(places)}` : ""}. The station has to approve it. Nothing is removed before that.`;
  }
  if (state === "deleting") {
    if (removal?.from === "processing") return "Withdrawal requested. The station tries to stop the show. This can take up to an hour.";
    if (isUnpublished(removal?.from)) return "Withdrawal requested. The show will not be published. This can take up to an hour.";
    if (removal?.from === "failed") return "The upload is being deleted. This can take up to an hour.";
    const restream = app.config.manages_archive && (removal ? places : targetsOf({ targets })).includes("archive") ? " The restream changes the next night." : "";
    return `The station approved the deletion. The show is being removed${places.length ? ` from ${nameOf(places)}` : ""}. This can take up to an hour.${restream}`;
  }
  if (state === "withdrawn") return "The show was not published.";
  if (state === "deleted") {
    if (notice === "mixcloud_gone") return goneText({ places: left });
    if (notice === "gone") return "This show is no longer on Mixcloud.";
    if (places.length) return `Removed from ${nameOf(places)}.`;
    return removal?.from === "failed" ? "The upload was deleted." : "The show was deleted.";
  }
  if (state === "published" && !notice && places.length && !places.some((place) => left.includes(place))) {
    const still = app.config.manages_archive && left.includes("archive") ? " Still in the station's restream." : "";
    return `Removed from ${nameOf(places)}.${still}`;
  }
  return "";
}

// ---------- Panel ----------

// What the panel offers for a show. It changes when the panel no longer fits. Empty if nothing can be removed.
function offerOf(id) {
  const entry = store.getUpload(id);
  if (!entry || isHandle(id)) return "";
  if (isUnpublished(entry.state)) return "withdraw";
  return entry.state === "failed" ? "discard" : describeShow(entry).remove.join(" ");
}
export const canRemove = (id) => offerOf(id) !== "";

let opened = null; // the show whose panel is open, and what the panel offers
export const panelFits = (id) => !opened || (opened.id === id && opened.offer === offerOf(id));

// Fits the button and the panel to the selected show. A panel that was just opened is empty.
export function renderRemoval() {
  const { selected, view, panel } = app.place;
  const isOpen = panel === "step-delete";
  if ((opened?.id ?? null) !== (isOpen ? selected : null)) {
    opened = isOpen ? { id: selected, offer: offerOf(selected) } : null;
    for (const [, box] of BOXES) box.checked = false;
    $("delete-confirm").value = "";
    clearRemovalErrors();
  }
  if (view !== "show") return;
  const { state, name, targets } = store.getUpload(selected);
  const where = targetsOf({ targets }).includes("mixcloud") ? "on Mixcloud" : "in the restream";
  const isWithdrawal = isUnpublished(state);
  $("open-delete").hidden = !canRemove(selected);
  $("forget-show").hidden = !isGone(state);
  for (const id of ["open-delete", "delete-title", "delete-send"]) {
    $(id).textContent = isWithdrawal ? "Withdraw upload" : "Delete show";
  }
  // A published show is only removed after the station's approval.
  if (state === "published") $("delete-send").textContent = "Request deletion";
  $("delete-close").textContent = isWithdrawal ? " without withdrawing" : " without deleting";
  $("delete-name").textContent = name || "Show";
  $("delete-places").hidden = state !== "published";
  const offered = placesOffered(selected);
  for (const [place, box] of BOXES) {
    box.closest(".check").hidden = !offered.includes(place);
    $(`delete-${place}-hint`).hidden = !offered.includes(place);
  }
  $("delete-restream").hidden = app.config.manages_archive;
  fill($("delete-text"), {
    published: "The station has to approve the deletion. Nothing is removed before that.",
    processing: `The station tries to stop it. If the show is already ${where}, it stays published and you can delete it there.`,
    failed: "This show was not published. The upload will be deleted."
  }[state] ?? (isWithdrawal ? "The show will not be published." : ""));
}

const placesOffered = (id) => describeShow(store.getUpload(id)).remove;

function clearRemovalErrors() {
  fill($("delete-places-error"), "");
  setFieldError("delete-confirm", "");
  fill($("delete-error"), "");
}
$("step-delete").addEventListener("input", ({ target }) => {
  if (target.id === "delete-confirm") setFieldError("delete-confirm", "");
  else fill($("delete-places-error"), "");
});

function explainRemoval(error) {
  switch (error.code) {
    case "not_found": return "This show cannot be deleted with this link.";
    case "gone": return "This show is not on Mixcloud.";
    case "limit_reached": return "You cannot delete more shows today. Please try again tomorrow.";
    default: return explain(error);
  }
}

let sending = false;
// Sends the request only if the word is right and, for a published show, at least one place is ticked.
$("delete-send").addEventListener("click", async () => {
  if (sending) return;
  const id = app.place.selected;
  const { state } = store.getUpload(id);
  const isPublished = state === "published";
  const offered = placesOffered(id);
  const places = isPublished ? BOXES.filter(([place, box]) => box.checked && offered.includes(place)).map(([place]) => place) : [];
  const noPlace = isPublished && !places.length;
  const wrongWord = $("delete-confirm").value.trim().toUpperCase() !== "DELETE";
  clearRemovalErrors();
  if (noPlace) fill($("delete-places-error"), offered.length > 1 ? "Error: Tick at least one." : "Error: Tick the box.");
  if (wrongWord) setFieldError("delete-confirm", "Type the word DELETE.");
  if (noPlace || wrongWord) return $(noPlace ? `delete-${offered[0]}` : "delete-confirm").focus();

  sending = true;
  announce("Sending the request");
  const isStillOpen = () => app.place?.selected === id && app.place.panel === "step-delete";
  try {
    const body = isPublished ? Object.fromEntries(BOXES.map(([place]) => [place, places.includes(place)])) : {};
    const answer = await clientFor(store.getUpload(id)).remove(id, body);
    store.saveUpload(id, {
      state: answer.state ?? (isPublished ? "requested" : "deleting"), notice: null, reason: null, removal: { places, from: state }
    });
    forgetCorrection(id);
    fill($("show-message"), "");
    if (isStillOpen()) go({ ...app.place, panel: null }, { replace: true });
    else resettle();
    announce(removalText(store.getUpload(id)));
  } catch (error) {
    // The show may be in another state by now. Then the panel closes and says so.
    if (["validation", "gone"].includes(error.code)) await refresh(id);
    if (!isStillOpen() && ["validation", "gone"].includes(error.code)) return;
    const text = explainRemoval(error);
    if (isStillOpen()) fill($("delete-error"), `Error: ${text}`);
    announce(`Error: ${text}`);
  } finally {
    sending = false;
  }
});

$("delete-cancel").addEventListener("click", () => closePanel());

function forgetCorrection(id) {
  corrections.delete(id);
  delete app.draft.corrections[id];
  saveDraft();
}

// Removes the entry from the list of this browser. Nothing is sent.
$("forget-show").addEventListener("click", () => {
  const { selected } = app.place;
  forgetCorrection(selected);
  store.removeUpload(selected);
  go(firstPlace(), { replace: true });
  announce("Removed from this list.");
});
