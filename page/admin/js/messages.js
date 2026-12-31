// Messages of the second server in the section "Shows". Each one can be dismissed.
import { $, announce } from "../../js/dom.js";
import { timeOf } from "../../js/timefmt.js";
import { refresh } from "./refresh.js";
import { act, app } from "./state.js";
import { explain } from "./texts.js";
import { render, replaceRows, say } from "./views.js";

const messages = () => app.overview?.messages ?? [];

function createItem({ handle, time, text }) {
  const item = document.createElement("li");
  const add = (tag, className, content, parent = item) => {
    const element = document.createElement(tag);
    element.className = className;
    element.textContent = content;
    parent.append(element);
    return element;
  };
  add("p", "hint", timeOf(time));
  add("p", "text", text);
  const button = add("button", "quiet", "Dismiss");
  button.type = "button";
  button.dataset.item = handle;
  add("span", "sr-only", ` the message of ${timeOf(time)}: ${text.split("\n")[0]}`, button);
  button.addEventListener("click", () => dismiss(handle));
  return item;
}

export function renderMessages() {
  $("messages").hidden = !messages().length;
  replaceRows($("messages-list"), messages().map(createItem));
}

// Takes the message out of the list. The next refresh brings the same numbers from the server.
function remove(handle) {
  const { overview } = app;
  const left = messages().filter((message) => message.handle !== handle);
  overview.counts.attention -= messages().length - left.length;
  overview.messages = left;
  render();
}

async function dismiss(handle) {
  const tell = (text) => {
    if (app.place.section === "shows") say(text);
    else announce(text);
  };
  announce("Dismissing the message");
  const answer = await act((client) => client.dismiss(handle), (error) => {
    if (error.code !== "not_found") return tell(`Error: ${explain(error)}`);
    remove(handle);
    tell("This message was already dismissed.");
    return refresh();
  });
  if (!answer) return;
  remove(handle);
  tell("The message was dismissed.");
  await refresh();
}
