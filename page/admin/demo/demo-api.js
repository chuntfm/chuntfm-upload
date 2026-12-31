// Demo client of the admin page: same interface as js/api.js, without a server. Everything is forgotten after a reload.
import { ApiError } from "../../js/api.js";
import { deriveSecrets } from "../js/signing.js";

const PASSWORD = "correct horse battery staple";
const MAILS_PER_DAY = 20;
const switches = new Set(new URLSearchParams(location.search).getAll("demo").flatMap((value) => value.split(",")));
const pause = () => new Promise((resolve) => setTimeout(resolve, switches.has("fast") ? 0 : 300));
const fail = (status, code, message = "", extra = {}) => { throw new ApiError(status, code, message, extra); };

const ago = (hours) => new Date(Date.now() - hours * 3600000).toISOString().replace(/\.\d+Z$/, "Z");
const day = (days) => ago(days * 24).slice(0, 10);
const aired = (show, days) => `${show} @ ChuntFM ${day(days)}`;
const addressOf = (name) => `/chuntfm/${name.toLowerCase().replace(/[^a-z0-9]+/g, "-")}/`;
const newLink = () => {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return `${new URL("../", document.baseURI)}#demo-host-${Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("")}`;
};

const deletion = (number, show, days, host, places, hours) => {
  const name = aired(show, days);
  return { number, kind: "deletion", name, host, mixcloud_key: addressOf(name), places, length: null, asked: ago(hours) };
};
let requests = [
  deletion(41, "Malearic Mondays w/ sayanne", 9, "sayanne", ["mixcloud"], 26),
  deletion(43, "Fog Horn Hour", 16, "Pola", ["mixcloud", "archive"], 5),
  { number: 44, kind: "show", name: aired("Night Bus Tapes", 1), host: "Nachtbus", mixcloud_key: null, places: null, length: 7122, asked: ago(2), targets: ["mixcloud"] }
];
const shows = [
  { name: aired("Tape Loops & Tea", 2), host: "Pola", state: "failed", since: ago(20), reason: "The audio file could not be read." },
  { name: aired("Malearic Mondays w/ sayanne", 2), host: "sayanne", state: "refused", since: ago(30), reason: "This audio is already on Mixcloud" },
  { name: aired("Radio Kiosk", 3), host: "Kiosk Kollektiv", state: "stuck", since: ago(4), reason: null },
  { name: aired("Fog Horn Hour", 2), host: "Pola", state: "processing", since: ago(0.2), reason: null },
  { name: aired("Radio Kiosk", 0), host: "Kiosk Kollektiv", state: "waiting", since: ago(0.1), reason: null }
];
const published = [
  { name: aired("Malearic Mondays w/ sayanne", 2), host: "sayanne", uploaded: ago(31), places: ["archive"], url: null, length: 7204 },
  { name: aired("Radio Kiosk", 7), host: "Kiosk Kollektiv", uploaded: ago(150), places: ["mixcloud"], url: "https://example.org/demo-show-1", length: 3581 },
  { name: aired("Malearic Mondays w/ sayanne", 9), host: "sayanne", uploaded: ago(200), places: ["mixcloud", "archive"], url: "https://example.org/demo-show-2", length: 7190 },
  { name: aired("Fog Horn Hour", 16), host: "Pola", uploaded: ago(370), places: ["mixcloud", "archive"], url: "https://example.org/demo-show-3", length: 3602 }
];
const message = (handle, hours, ...lines) => ({ handle: handle.repeat(64), time: ago(hours), text: lines.join("\n") });
let messages = [
  message("a", 6, `"${aired("Slow Boat", 30)}" is no longer on Mixcloud. Somebody removed it there, or Mixcloud did.`, "It stays in the restream archive.",
    "Nothing was deleted or sent again. If the show should be on Mixcloud, the host has to upload it again."),
  message("b", 20, `"${aired("Tape Loops & Tea", 2)}" was not published.`, "The audio file could not be read."),
  message("c", 54, "Less than 20 GB are free in the restream archive.")
];
let hosts = [
  { name: "Kiosk Kollektiv", mail: null, link_date: day(12), last_upload: ago(3), uploads: 3, needs_approval: false },
  { name: "Nachtbus", mail: "nachtbus@example.org", link_date: day(5), last_upload: ago(2), uploads: 1, needs_approval: true },
  { name: "Pola", mail: "pola@example.org", link_date: day(60), last_upload: ago(1), uploads: 14, needs_approval: false },
  { name: "sayanne", mail: "sayanne@example.org", link_date: day(58), last_upload: ago(31), uploads: 9, needs_approval: false }
].map((host) => ({ ...host, revoked: false, link: newLink() }));
let mailsLeft = switches.has("mail-limit") ? 0 : 17;
let wrongLogins = 0;
let isExpired = switches.has("session-expired"); // the first action after the first login

const isUnreachable = switches.has("unreachable");
const withoutLink = ({ link, ...host }) => ({ ...host });
const isTaken = (name) => switches.has("name-exists") || hosts.some((host) => host.name.toLowerCase() === name.toLowerCase());

export function createClient({ key }) {
  let isLoggedIn = false;
  const act = async () => {
    await pause();
    if (!isLoggedIn) fail(401, "session_expired");
    if (isExpired) {
      isExpired = false;
      isLoggedIn = false;
      fail(401, "session_expired");
    }
  };
  const load = async () => {
    await pause();
    if (!isLoggedIn) fail(401, "session_expired");
  };
  const find = (name) => hosts.find((host) => host.name === name) ?? fail(404, "not_found");

  return {
    async login(proof) {
      await pause();
      if (switches.has("blocked") || wrongLogins >= 5) fail(429, "blocked", "", { retry_after: 3600 });
      const isRight = key.startsWith("demo-admin-") && proof === (await deriveSecrets(PASSWORD, key)).proof;
      if (!isRight || switches.has("wrong-password")) {
        wrongLogins += 1;
        fail(401, "login_failed");
      }
      wrongLogins = 0;
      isLoggedIn = true;
      return { expires: ago(-12) };
    },
    async logout() {
      isLoggedIn = false;
      return {};
    },
    async overview() {
      await load();
      const problems = isUnreachable ? ["unreachable"] : [];
      const broken = shows.filter(({ state }) => !["waiting", "processing"].includes(state)).length;
      return structuredClone({
        requests,
        shows,
        published,
        messages,
        system: { free_bytes: isUnreachable ? null : 212e9, last_run: isUnreachable ? null : ago(0.15), problems },
        counts: { requests: requests.length, attention: broken + problems.length + messages.length }
      });
    },
    async dismiss(handle) {
      await act();
      if (isUnreachable) fail(503, "unavailable");
      const isGone = switches.has("gone") || !messages.some((entry) => entry.handle === handle);
      messages = messages.filter((entry) => entry.handle !== handle);
      if (isGone) fail(404, "not_found");
      return {};
    },
    async decide({ number }) {
      await act();
      if (isUnreachable) fail(503, "unavailable");
      const isGone = switches.has("gone") || !requests.some((request) => request.number === number);
      requests = requests.filter((request) => request.number !== number);
      if (isGone) fail(410, "gone");
      return {};
    },
    async hosts() {
      await load();
      return structuredClone({ hosts: hosts.map(withoutLink), mails_left: mailsLeft, mails_per_day: MAILS_PER_DAY });
    },
    async addHost({ name, mail, needs_approval }) {
      await act();
      if (isTaken(name)) fail(409, "name_taken");
      const host = { name, mail, link_date: day(0), last_upload: null, uploads: 0, needs_approval, revoked: false, link: newLink() };
      hosts = [...hosts, host].sort((a, b) => a.name.localeCompare(b.name));
      return withoutLink(host);
    },
    async changeHost({ name, mail, needs_approval }) {
      await act();
      return withoutLink(Object.assign(find(name), { mail, needs_approval }));
    },
    async link(name) {
      await act();
      return { link: find(name).link };
    },
    async renew(name) {
      await act();
      return withoutLink(Object.assign(find(name), { link: newLink(), link_date: day(0) }));
    },
    async revoke(name) {
      await act();
      if (isUnreachable) find(name).revoked = true;
      else hosts = hosts.filter((host) => host !== find(name));
      return { stopped: !isUnreachable };
    },
    async sendLink(name) {
      await act();
      find(name);
      if (!mailsLeft) fail(429, "mail_limit");
      mailsLeft -= 1;
      return { mails_left: mailsLeft };
    }
  };
}
