// Loads the lists again: after the login, after changes, every minute and by the button.
import { ask, app } from "./state.js";
import { checkHost } from "./hosts.js";
import { checkRequest } from "./requests.js";
import { explain } from "./texts.js";
import { render, say } from "./views.js";

const POLL_MS = 60000;

// Returns what happened: "loaded", "closed" if an open panel had to be closed, or "failed".
// Only a refresh by the button or the login speaks about errors.
export async function refresh({ isLoud = false } = {}) {
  let problem = null;
  const fail = (error) => { problem ??= error; };
  const { session } = app;
  const [overview, hosts] = await Promise.all([
    ask((client) => client.overview(), fail),
    ask((client) => client.hosts(), fail)
  ]);
  if (!session || app.session !== session) return "failed";
  app.overview = overview ?? app.overview;
  app.hosts = hosts ?? app.hosts;
  if (!app.place) return problem ? "failed" : "loaded";
  render();
  if (checkRequest() || checkHost()) return "closed";
  if (problem && isLoud) say(`The lists could not be loaded. ${explain(problem)}`);
  return problem ? "failed" : "loaded";
}

for (const button of document.querySelectorAll(".refresh")) {
  button.addEventListener("click", async () => {
    if ((await refresh({ isLoud: true })) === "loaded") say("The lists are up to date.");
  });
}
setInterval(() => refresh(), POLL_MS);
