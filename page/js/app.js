// Start of the page: personal link, demo mode, settings of the server and the first view.
import { $, announce, fill, isVisible, settings } from "./dom.js";
import { clearErrors, focusOn, showErrors } from "./errors.js";
import { loadSchedule, render, writeEditFields, writeFields } from "./form.js";
import { initLogoEgg } from "./logo-egg.js";
import { adoptShow, loadUploads, openCorrection, refreshOpen, renderList, renderShow } from "./shows.js";
import { app, clientFor, loadDraft, saveDraft } from "./state.js";
import * as store from "./store.js";
import { setConfigLoader } from "./upload.js";
import { firstPlace, focusTitle, go, restorePlace, showNoKey } from "./views.js";

const EDIT_LINK_INVALID = "This edit link is no longer valid.";
const LINK_INVALID = "Your personal link is no longer valid. You need a new one.";

function parseLink(text) {
  const match = /^#([\w-]{22,64})(?:\/([\w-]{22,64}))?$/.exec(text);
  return match && { key: match[1], id: match[2] ?? null };
}

// Stores the key of a personal link. An edit link never replaces a stored key.
function acceptLink({ key, id }) {
  if (!id || !app.key) {
    if (app.key && app.key !== key) {
      store.setAside();
      loadDraft();
    }
    app.key = key;
    store.setKey(key);
  }
  if (id) store.saveUpload(id, { key: key === app.key ? undefined : key });
}

async function loadConfig(source) {
  try {
    app.config = { ...app.config, ...(await source.config()) };
  } catch (error) {
    if (error.code === "invalid_key") return "invalid";
    const cause = error.code === "network" ? "There is no connection to the server." : "The station's server cannot be reached.";
    $("unavailable-text").textContent = `${cause} Uploads are not possible at the moment. Please try again later.`;
    $("unavailable").hidden = false;
    return error.code === "network" ? "network" : "unavailable";
  }
  $("unavailable").hidden = true;
  // The saved data belongs to the host of the personal link. Data that was put aside for this host comes back.
  if (source === app.client && app.config.host && store.setOwner(app.config.host)) {
    if (app.place) return void location.reload();
    loadDraft();
  }
  fill($("host-name"), app.config.host ? `Link for: ${app.config.host}` : "");
  if (!app.configLoaded) {
    const { jingles } = app.config;
    for (const id of ["jingle-start", "jingle-end"]) {
      $(id).append(...jingles.map((name) => new Option(name, name)));
      $(id).value = app.draft.edit[id] ?? "";
      if ($(id).selectedIndex < 0) $(id).value = "";
    }
    app.configLoaded = true;
  }
  if (app.place) {
    renderList();
    renderShow();
    render();
    loadUploads();
  }
  return "ok";
}
setConfigLoader(loadConfig);

// False only if the server says that the edit link does not work.
async function isKnown(id) {
  try {
    await clientFor(store.getUpload(id)).status(id);
  } catch (error) {
    return !["invalid_key", "not_found"].includes(error.code);
  }
  return true;
}

// Opens the page, with the correction of one show if an id is given.
async function boot(id = null) {
  if (!app.key) return showNoKey("You need the link that the station sent you.");
  app.client = app.createClient({ api: settings.api, key: app.key });
  let result = await loadConfig(app.client);
  const isPersonal = result === "ok"; // the settings came with the stored key
  // The key of an edit link can be valid although the stored one is not.
  if (result === "invalid" && store.getUpload(id)?.key) result = await loadConfig(clientFor(store.getUpload(id)));
  if (result === "invalid") return showNoKey(id ? EDIT_LINK_INVALID : LINK_INVALID);
  const badLink = Boolean(id) && !(await isKnown(id));
  if (badLink) {
    if (!store.getUpload(id).name) store.removeUpload(id); // it was only added by this link
    id = null;
  }
  if (id) await adoptShow(id);

  const { draft } = app;
  const saved = id ? null : restorePlace();
  const isStarted = [draft.show, draft.date, draft.name, draft.description, draft.tags, draft.hosts, draft.tracklist, draft.file, draft.cover,
    draft.targets?.length < 2].some(Boolean);
  draft.open = isStarted || Boolean(store.read("pending")) || !store.getUploads().length ||
    (saved?.selected === "draft" && saved.draft === draft.id && draft.open);
  saveDraft();
  writeFields(draft);
  writeEditFields(draft.edit, draft.cut);
  loadSchedule();
  if (id) go({ selected: id, view: "show" }, { replace: true, focus: false });
  else go({ ...(saved ?? firstPlace()), panel: null }, { replace: true, focus: false });
  if (badLink) {
    fill($("link-note"), EDIT_LINK_INVALID);
    announce(EDIT_LINK_INVALID);
  }
  if (isPersonal) loadUploads().then(refreshOpen);
  else refreshOpen();
  const correct = id ?? (saved?.view === "correction" && saved.selected === app.place.selected ? saved.selected : null);
  if (correct && result === "ok") await openCorrection(correct);
}

$("key-save").addEventListener("click", async () => {
  const text = $("key-link").value.trim();
  const link = parseLink(`#${text.split("#").pop()}`);
  if (!link) {
    return showErrors([{ id: "key-link", text: "This is not a complete personal link. Copy the whole link and paste it again." }]);
  }
  clearErrors();
  acceptLink(link);
  $("key-link").value = "";
  await boot(link.id);
  if (!app.place) showErrors([{ id: "key-link", text: "This link is not valid. Check it or ask for a new one." }]);
  else if ($("error-summary").hidden) focusTitle();
});

$("try-again").addEventListener("click", async () => {
  const result = await loadConfig(app.client);
  if (result === "ok") {
    focusTitle();
    announce("The server can be reached again. You can upload now.");
  } else if (result === "invalid") {
    showNoKey(LINK_INVALID);
    $("nokey-title").focus();
  } else announce("The server still cannot be reached. Please try again later.");
});

// Links within the page move the focus and keep the personal link in the address bar.
document.addEventListener("click", (event) => {
  const link = event.target.closest?.('a[href^="#"]');
  if (!link) return;
  event.preventDefault();
  if (link.className !== "skip-link") focusOn(link.getAttribute("href").slice(1));
  else $(["detail", "edit-title", "name-title", "delete-title", "uploads-title"].find((id) => isVisible($(id)))).focus();
});

// A new link that is opened in the same tab starts the page again.
window.addEventListener("hashchange", () => { if (parseLink(location.hash)) location.reload(); });

initLogoEgg($("logo-egg"), { live: $("logo-egg-status") });
for (const link of document.querySelectorAll(".contact")) {
  link.textContent = settings.contact;
  link.href = `mailto:${settings.contact}`;
}
if (settings.demo) {
  ({ createClient: app.createClient } = await import(new URL(`${settings.demo}demo-api.js`, document.baseURI)));
  $("demo-note").hidden = false;
}
store.whenBlocked(() => {
  const text = "This browser blocks saved data. Your draft will be gone when you close this page. Copy the edit link of a show if you may want to delete it later.";
  fill($("storage-note"), text);
  announce(text);
});
app.key = store.getKey();
const link = parseLink(location.hash);
if (link) acceptLink(link);
// After a reload the last view is restored from the browser history.
await boot(history.state?.view ? null : link?.id);
