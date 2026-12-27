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
