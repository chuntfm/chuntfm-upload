// Start of the admin page: the key of the admin link, demo mode and the first screen.
import { $, isVisible, settings } from "../../js/dom.js";
import { changeKey, keyIn, showLogin, showNoKey } from "./login.js";
import { app, readKey, saveKey } from "./state.js";

// Reads the key from the address and removes it from there.
function takeKey() {
  if (!location.hash) return null;
  const key = keyIn(location.hash);
  history.replaceState(history.state, "", location.pathname + location.search);
  return key;
}

document.querySelector(".skip-link").addEventListener("click", (event) => {
  event.preventDefault();
  $(isVisible($("detail")) ? "detail" : document.querySelector(".side:not([hidden]) h2")?.id ?? "sections-title").focus();
});

const key = takeKey();
if (key) saveKey(key);
else app.key = readKey();
window.addEventListener("hashchange", () => {
  const next = takeKey();
  if (next) changeKey(next);
});

if (settings.demo) {
  ({ createClient: app.createClient } = await import(new URL(`${settings.demo}demo-api.js`, document.baseURI)));
  $("demo-note").hidden = false;
}
if (app.key) showLogin("Enter the password.");
else showNoKey();
