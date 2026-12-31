// Saved data in localStorage. If the browser blocks storage, the data is kept until the page is closed.
const PREFIX = "chunt-upload:";
const memory = new Map(); // entries that the browser did not save

let onBlocked = null; // called once, the first time the browser does not save something
export function whenBlocked(handler) {
  onBlocked = handler;
}

export function read(name, fallback = null) {
  if (memory.has(name)) return structuredClone(memory.get(name)) ?? fallback;
  try {
    const text = localStorage.getItem(PREFIX + name);
    return text === null ? fallback : JSON.parse(text);
  } catch {
    return fallback;
  }
}

// null removes the entry. Returns false if the browser did not save it.
export function write(name, value) {
  try {
    if (value === null) localStorage.removeItem(PREFIX + name);
    else localStorage.setItem(PREFIX + name, JSON.stringify(value));
    memory.delete(name);
    return true;
  } catch {
    memory.set(name, structuredClone(value));
    onBlocked?.();
    onBlocked = null;
    return false;
  }
}

export const getKey = () => read("key");
export const setKey = (key) => write("key", key);

// The saved data of one host. In "others" is the data of the hosts whose personal link was opened here before.
const OWN = ["uploads", "pending", "draft"];

// Puts the saved data aside when another personal link is opened. Data of an unknown host stays.
export function setAside() {
  const host = read("owner");
  if (host === null) return;
  const mine = Object.fromEntries(OWN.map((name) => [name, read(name)]));
  write("others", [...read("others", []).filter((other) => other.host !== host), { host, ...mine }]);
  for (const name of [...OWN, "owner"]) write(name, null);
}

// Notes whose saved data this is. Returns true if the data that was put aside for this host is back.
export function setOwner(host) {
  const owner = read("owner");
  if (owner === host) return false;
  write("owner", host);
  const others = read("others", []);
  const mine = others.find((other) => other.host === host);
  if (owner !== null || !mine) return false;
  for (const name of OWN) write(name, mine[name]);
  write("others", others.filter((other) => other !== mine));
  return true;
}

export const getUploads = () => read("uploads", []);
export const getUpload = (id) => getUploads().find((entry) => entry.id === id) ?? null;

export const removeUpload = (id) => write("uploads", getUploads().filter((entry) => entry.id !== id));

// Adds an upload to the list, at the top or at the given position, or changes the stored one.
export function saveUpload(id, changes, position = 0) {
  const uploads = getUploads();
  const entry = uploads.find((item) => item.id === id);
  if (entry) Object.assign(entry, changes);
  else uploads.splice(position, 0, { id, created: new Date().toISOString(), ...changes });
  write("uploads", uploads);
}
