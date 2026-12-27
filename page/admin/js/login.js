// Login with admin link and password, and everything that locks the page again.
import { $, announce, isVisible, plural, setFieldError, settings } from "../../js/dom.js";
import { refresh } from "./refresh.js";
import { deriveSecrets } from "./signing.js";
import { app, saveKey, whenExpired } from "./state.js";
import { explain } from "./texts.js";
import { go, showGate } from "./views.js";

const MIN_CHARS = 16;
const IDLE_MS = 30 * 60000;
const WARN_MS = 2 * 60000;
const SESSION_ENDED = "The session has ended. Enter the password to open the page again.";

// The key of an admin link, or null
export const keyIn = (text) => /(?:^|#)([\w-]{22,64})$/.exec(text.trim())?.[1] ?? null;

// ---------- Screens ----------

export function showNoKey() {
  showGate("view-nokey");
  $("admin-link").value = "";
  setFieldError("admin-link", "");
}

// The text says why the page is locked. It also describes the password field.
export function showLogin(text) {
  showGate("view-login");
  $("password").value = "";
  $("show-password").checked = false;
  $("password").type = "password";
  setFieldError("password", "");
  $("lock-reason").textContent = text;
  $("password").focus();
  announce(text);
}

$("nokey-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const key = keyIn($("admin-link").value);
  if (!key) {
    setFieldError("admin-link", "This is not a complete admin link. Copy the whole link and paste it again.");
    return $("admin-link").focus();
  }
  saveKey(key);
  showLogin("Enter the password.");
});
$("admin-link").addEventListener("input", () => setFieldError("admin-link", ""));

$("other-link").addEventListener("click", () => {
  showNoKey();
  $("nokey-title").focus();
});

$("show-password").addEventListener("change", ({ target }) => { $("password").type = target.checked ? "text" : "password"; });
$("password").addEventListener("input", () => setFieldError("password", ""));

// ---------- Login ----------

function explainLogin(error) {
  switch (error.code) {
    case "login_failed": return "The admin link or the password is not correct.";
    case "blocked": return `There were too many wrong attempts. Please try again in ${plural(Math.max(1, Math.ceil(error.retryAfter / 60)), "minute")}.`;
    default: return explain(error);
  }
}

let attempt = null;
$("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (attempt) return;
  const password = $("password").value;
  const refuse = (text) => {
    setFieldError("password", text);
    $("password").focus();
    announce(`Error: ${text}`);
  };
  if ([...password].length < MIN_CHARS) return refuse(`The password has at least ${MIN_CHARS} characters.`);
  setFieldError("password", "");
  announce("Checking the password");
  const { key } = app;
  const client = app.createClient({ api: settings.api, key });
  const current = {};
  attempt = current;
  try {
    const { proof, secret } = await deriveSecrets(password, key);
    const { expires } = await client.login(proof);
    if (attempt !== current) return; // another link was opened in the meantime
    app.session = { client, secret, expires: Date.parse(expires) };
    await open();
  } catch (error) {
    if (attempt === current && !app.session) refuse(explainLogin(error));
  } finally {
    if (attempt === current) attempt = null;
  }
});

// What was typed before the page was locked. Only in memory.
let kept = null;
const fieldsOf = (panel) => [...$(panel).querySelectorAll("input, textarea")];

async function open() {
  lastActive = Date.now();
  await refresh();
  if (!app.session) return;
  $("password").value = "";
  $("lock").hidden = false;
  const { place = { pane: "list" }, values = [] } = kept ?? {};
  kept = null;
  go(place, { replace: true });
  if (app.place.panel && app.place.panel === place.panel) {
    for (const [id, value, checked] of values) Object.assign($(id), { value, checked });
  }
  announce("You are logged in.");
  if (!app.overview || !app.hosts) await refresh({ isLoud: true });
}

// ---------- Locking ----------

// Locks at once. The server is told to end the session, unless it has ended already. Nothing waits for the answer.
export function lock(text, { hasEnded = false } = {}) {
  if (!app.session) return;
  if (!hasEnded) app.session.client.logout().catch(() => {});
  const { place } = app;
  if (place) kept = { place, values: place.panel ? fieldsOf(place.panel).map(({ id, value, checked }) => [id, value, checked]) : [] };
  Object.assign(app, { session: null, overview: null, hosts: null });
  $("lock-note").hidden = true;
  showLogin(text);
}

// Opens the page with another admin link. Nothing of the last session is kept.
export function changeKey(key) {
  attempt = null;
  saveKey(key);
  lock("");
  kept = null;
  showLogin("Enter the password.");
}

$("lock").addEventListener("click", () => lock("The page is locked. Enter the password to open it again."));
whenExpired(() => lock(SESSION_ENDED, { hasEnded: true }));

let lastActive = 0;

// Keys that only move or modify leave the warning open, so its button can be reached.
const MOVING = ["Tab", "Shift", "Control", "Alt", "Meta"];
const NOTE_MS = 20000;

// Warns two minutes before the page is locked, and locks it.
function watch({ isAnswer = false } = {}) {
  const { session } = app;
  if (!session) return;
  const now = Date.now();
  const idleEnd = lastActive + IDLE_MS;
  if (now >= session.expires) return lock(SESSION_ENDED, { hasEnded: true });
  if (now >= idleEnd) return lock("The page was locked after 30 minutes without activity. Enter the password to open it again.");
  const isEnding = session.expires <= idleEnd;
  const left = Math.min(session.expires, idleEnd) - now;
  const note = $("lock-note");
  if (left > WARN_MS) {
    if (isAnswer || (now - lastActive > NOTE_MS && !note.contains(document.activeElement))) note.hidden = true;
  } else if (note.hidden) {
    const time = plural(Math.max(1, Math.round(left / 60000)), "minute");
    const text = isEnding ? `The session ends in ${time}. What you have typed is kept.` : `This page locks in ${time} because nothing was done.`;
    $("lock-note-text").textContent = text;
    $("stay").hidden = isEnding;
    note.hidden = false;
    announce(text);
  }
}
setInterval(() => watch(), 5000);
document.addEventListener("visibilitychange", () => watch());

for (const type of ["keydown", "pointerdown", "wheel", "touchmove"]) {
  document.addEventListener(type, (event) => {
    watch(); // a computer that was asleep locks the page before anything else happens
    if (!app.session) return;
    lastActive = Date.now();
    if (!MOVING.includes(event.key) && !$("lock-note").contains(event.target)) watch({ isAnswer: true });
  }, { capture: true, passive: true });
}
$("stay").addEventListener("click", () => {
  lastActive = Date.now();
  $("lock-note").hidden = true;
  const title = document.querySelector(app.place.panel ? `#${app.place.panel} h2` : `#${app.place.section}-title`);
  (isVisible(title) ? title : $("sections-title")).focus();
  announce("You stay logged in.");
});
