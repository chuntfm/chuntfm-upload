// What the modules of the admin page share. Only the admin key is saved in the browser.
import { createClient } from "./api.js";

const NAME = "chunt-admin:key";

export const app = {
  createClient,
  key: null,
  session: null, // { client, secret, expires } while the page is open
  overview: null, // { requests, shows, published, messages, system, counts }
  hosts: null, // { hosts, mails_left, mails_per_day }
  place: null // what is shown: { pane, section, panel, item }
};

export function readKey() {
  try {
    return localStorage.getItem(NAME);
  } catch {
    return null;
  }
}

// If the browser blocks storage, the key is kept until the page is closed.
export function saveKey(key) {
  app.key = key;
  try {
    localStorage.setItem(NAME, key);
  } catch { /* kept in app.key */ }
}

let onExpired = () => {};
export const whenExpired = (handler) => { onExpired = handler; };

// Sends a request of the current session. Returns null if it failed or if the page was locked in the meantime.
export async function ask(request, fail) {
  const { session } = app;
  if (!session) return null;
  try {
    const answer = await request(session.client, session);
    return app.session === session ? answer : null;
  } catch (error) {
    if (app.session !== session) return null;
    if (error.code === "session_expired") onExpired();
    else fail(error);
    return null;
  }
}

let acting = null; // session of the action that is running
// Like ask, for everything that changes something. One at a time.
export async function act(request, fail) {
  if (acting && acting === app.session) return null;
  acting = app.session;
  try {
    return await ask(request, fail);
  } finally {
    acting = null;
  }
}
