// Hosts and their links: the list, the panel of one host and the panel for a new one.
import { $, announce, fill, fillRows, plural, setFieldError } from "../../js/dom.js";
import { dateOf } from "../../js/timefmt.js";
import { createQuestion } from "./confirm.js";
import { refresh } from "./refresh.js";
import { act, app } from "./state.js";
import { explain } from "./texts.js";
import { closePanel, go, isSelected, openPanel, replaceRows } from "./views.js";

export const hostOf = (name) => app.hosts?.hosts.find((host) => host.name === name) ?? null;

const linkOf = (host) => (host.revoked ? "Revoked" : host.link_date);
const lastOf = (host) => (host.last_upload ? dateOf(host.last_upload) : "None");

// ---------- List ----------

// The roles keep the meaning of the table when its rows are stacked on narrow screens.
function createRow(host) {
  const row = document.createElement("tr");
  const add = (tag, role, name, content) => {
    const cell = document.createElement(tag);
    cell.setAttribute("role", role);
    if (name) {
      const label = document.createElement("span");
      label.className = "cell-name";
      label.setAttribute("aria-hidden", "true"); // the header of the column says it
      label.textContent = name;
      cell.append(label);
    }
    cell.append(content);
    row.append(cell);
    return cell;
  };
  const button = document.createElement("button");
  button.type = "button";
  button.className = "quiet";
  button.textContent = host.name;
  button.dataset.item = host.name;
  button.setAttribute("aria-expanded", String(isSelected("panel-host", host.name)));
  button.setAttribute("aria-controls", "panel-host");
  button.addEventListener("click", () => openPanel("panel-host", host.name));
  row.setAttribute("role", "row");
  row.classList.toggle("selected", isSelected("panel-host", host.name));
  add("th", "rowheader", "", button).scope = "row";
  add("td", "cell", "Mail address", host.mail ?? "None");
  add("td", "cell", "Link created", linkOf(host));
  add("td", "cell", "Last upload", lastOf(host));
  add("td", "cell", "Uploads", String(host.uploads));
  add("td", "cell", "Needs approval", host.needs_approval ? "Yes" : "No");
  return row;
}

export function renderHosts() {
  const hosts = app.hosts?.hosts ?? [];
  replaceRows($("hosts-rows"), hosts.map(createRow));
  $("hosts-table").hidden = !hosts.length;
  fill($("hosts-empty"), !app.hosts ? "The hosts are not loaded." : hosts.length ? "" : "There are no hosts yet.");
}

// ---------- Mail address and approval ----------

const isMail = (text) => /^[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+$/.test(text);
const MAIL_ERROR = "Enter a complete mail address, or leave the field empty.";

// Shows errors of the server at the fields. Returns false if they belong to no field.
function showFieldErrors(prefix, fields = {}) {
  const ids = ["name", "mail"].filter((field) => fields[field] && $(`${prefix}-${field}-error`));
  for (const field of ids) setFieldError(`${prefix}-${field}`, fields[field]);
  if (ids.length) $(`${prefix}-${ids[0]}`).focus();
  return ids.length > 0;
}

for (const id of ["host-mail", "add-name", "add-mail"]) $(id).addEventListener("input", () => setFieldError(id, ""));

// ---------- Panel of one host ----------

const question = createQuestion("host-question", [$("host-buttons")]);
let shown = null; // name of the host in the panel

// The result stands next to the buttons that were used: at the top, below "Save", or below the buttons of the link.
function tell(text, place = "link") {
  if (place === "top") $("host-details").before($("host-message"));
  else $(place === "save" ? "save-host" : "host-question").after($("host-message"));
  fill($("host-message"), text);
  $("host-message").classList.toggle("error", text.startsWith("Error: "));
  if (text) announce(text);
}
const isStillOpen = (name) => shown === name && isSelected("panel-host", name);
const failFor = (name, place) => (error) => {
  const text = `Error: ${explain(error)}`;
  if (isStillOpen(name)) tell(text, place);
  else announce(text);
  if (error.code === "not_found") refresh();
};

function hideLink() {
  $("link-text").textContent = "";
  $("link-box").hidden = true;
  $("show-link").textContent = "Show link";
  $("show-link").setAttribute("aria-expanded", "false");
}

function renderHostDetails() {
  const host = hostOf(shown);
  fillRows($("host-details"), [
    ["Link created", linkOf(host)],
    ["Last upload", lastOf(host)],
    ["Uploads", String(host.uploads)]
  ]);
  for (const id of ["show-link", "copy-link", "renew-link"]) $(id).hidden = host.revoked;
  $("send-link").hidden = host.revoked || !host.mail;
  $("no-mail").hidden = host.revoked || Boolean(host.mail);
  $("revoke-link").textContent = host.revoked ? "Revoke again" : "Revoke link";
  fill($("revoked-note"), host.revoked ? "The link no longer works. Waiting uploads could not be stopped yet. Revoke it again when the second server can be reached." : "");
}

export function fillHost(name) {
  shown = name;
  question.close();
  hideLink();
  tell("");
  setFieldError("host-mail", "");
  const host = hostOf(name);
  $("host-title").textContent = host?.name ?? "Host";
  $("host-mail").value = host?.mail ?? "";
  $("host-approval").checked = Boolean(host?.needs_approval);
  if (host) renderHostDetails();
  else $("host-details").replaceChildren();
}

// Closes the panel if its host is gone, and shows new numbers otherwise. Returns whether it was closed.
export function checkHost() {
  if (!shown || app.place?.panel !== "panel-host") return false;
  if (hostOf(shown)) {
    renderHostDetails();
    return false;
  }
  closePanel("This host is no longer in the list.");
  return true;
}

$("save-host").addEventListener("click", async () => {
  const name = shown;
  const mail = $("host-mail").value.trim();
  tell("");
  if (mail && !isMail(mail)) {
    setFieldError("host-mail", MAIL_ERROR);
    return $("host-mail").focus();
  }
  const answer = await act((client) => client.changeHost({ name, mail: mail || null, needs_approval: $("host-approval").checked }), (error) => {
    if (!isStillOpen(name) || !showFieldErrors("host", error.fields)) failFor(name, "save")(error);
  });
  if (!answer) return;
  if (isStillOpen(name)) tell("Saved.", "save");
  await refresh();
});

const linkFor = (name) => act((client) => client.link(name), failFor(name));

$("show-link").addEventListener("click", async () => {
  if (!$("link-box").hidden) {
    hideLink();
    return announce("The link is hidden.");
  }
  const name = shown;
  tell("");
  const answer = await linkFor(name);
  if (!answer || !isStillOpen(name)) return;
  $("link-text").textContent = answer.link;
  $("link-box").hidden = false;
  $("show-link").textContent = "Hide link";
  $("show-link").setAttribute("aria-expanded", "true");
  announce("The link is shown.");
});

$("copy-link").addEventListener("click", async () => {
  const name = shown;
  tell("");
  const request = linkFor(name);
  try {
    // The browser gets the promise right away. Some allow copying only directly after the click.
    const text = request.then((answer) => {
      if (!answer) throw new Error("No link");
      return new Blob([answer.link], { type: "text/plain" });
    });
    await navigator.clipboard.write([new ClipboardItem({ "text/plain": text })]);
    if (isStillOpen(name)) tell("Link copied. Send it only to this host.");
  } catch {
    if ((await request) && isStillOpen(name)) tell('Error: The browser did not copy the link. Press "Show link" and copy it by hand.');
  }
});

$("renew-link").addEventListener("click", () => {
  const name = shown;
  question.open({
    from: $("renew-link"),
    text: `Renew the link of ${name}? The old link and the edit links that the host has saved stop working at once. The host needs the new link.`,
    yes: "Renew link",
    run: async () => {
      const answer = await act((client) => client.renew(name), failFor(name));
      if (!answer) return;
      if (isStillOpen(name)) {
        hideLink();
        tell(`The link was renewed. Give the new link to ${name}.`);
      }
      await refresh();
    }
  });
});

$("revoke-link").addEventListener("click", () => {
  const name = shown;
  question.open({
    from: $("revoke-link"),
    text: `Revoke the link of ${name}? It stops working at once. Waiting uploads are not published. The host and the mail address are removed from the list. Published shows stay.`,
    yes: "Revoke link",
    isFinal: true,
    run: async () => {
      const answer = await act((client) => client.revoke(name), failFor(name));
      if (!answer) return;
      if (answer.stopped) {
        app.hosts.hosts = app.hosts.hosts.filter((host) => host.name !== name);
        const text = `The link of ${name} was revoked. The host was removed from the list.`;
        if (isStillOpen(name)) closePanel(text);
        else announce(text);
      } else if (isStillOpen(name)) {
        hideLink();
        tell("The link was revoked. Waiting uploads could not be stopped yet.");
      }
      await refresh();
    }
  });
});

$("send-link").addEventListener("click", () => {
  const name = shown;
  const { mail } = hostOf(name);
  const { mails_left: left, mails_per_day: limit } = app.hosts;
  tell("");
  if (!left) return tell(`Error: ${explain({ code: "mail_limit" })}`);
  question.open({
    from: $("send-link"),
    text: `Send the link to ${mail}? ${left} of ${plural(limit, "mail")} ${left === 1 ? "is" : "are"} left today.`,
    yes: "Send mail",
    run: async () => {
      const answer = await act((client) => client.sendLink(name, mail), failFor(name));
      if (!answer) return;
      app.hosts.mails_left = answer.mails_left;
      if (isStillOpen(name)) tell(`The link was sent to ${mail}.`);
    }
  });
});

// ---------- Panel for a new host ----------

export function fillAdd() {
  for (const id of ["add-name", "add-mail"]) {
    $(id).value = "";
    setFieldError(id, "");
  }
  $("add-approval").checked = false;
  fill($("add-message"), "");
}

$("open-add").addEventListener("click", () => openPanel("panel-add"));
$("add-host").addEventListener("click", async () => {
  const name = $("add-name").value.trim().replace(/\s+/g, " ");
  const mail = $("add-mail").value.trim();
  fill($("add-message"), "");
  setFieldError("add-name", !name ? "Enter a name." : hostOf(name) ? explain({ code: "name_taken" }) : "");
  setFieldError("add-mail", mail && !isMail(mail) ? MAIL_ERROR : "");
  const wrong = ["add-name", "add-mail"].find((id) => $(id).hasAttribute("aria-invalid"));
  if (wrong) return $(wrong).focus();
  const isStillAdding = () => app.place?.panel === "panel-add";
  const host = await act((client) => client.addHost({ name, mail: mail || null, needs_approval: $("add-approval").checked }), (error) => {
    const fields = error.code === "name_taken" ? { name: explain(error) } : error.fields;
    if (isStillAdding() && showFieldErrors("add", fields)) return;
    const text = `Error: ${explain(error)}`;
    if (isStillAdding()) fill($("add-message"), text);
    announce(text);
  });
  if (!host) return;
  app.hosts.hosts = [...app.hosts.hosts, host].sort((a, b) => a.name.localeCompare(b.name));
  if (isStillAdding()) {
    go({ ...app.place, panel: "panel-host", item: host.name }, { replace: true });
    tell(`${host.name} was added. The link is ready.`, "top");
  }
  await refresh();
});
