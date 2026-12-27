// Derives the two secrets from the password and signs decisions. No DOM, no storage, no requests.

const ROUNDS = 600000;
const HMAC = { name: "HMAC", hash: "SHA-256" };
const { subtle } = globalThis.crypto;

const utf8 = (text) => new TextEncoder().encode(text);
const hex = (buffer) => Array.from(new Uint8Array(buffer), (byte) => byte.toString(16).padStart(2, "0")).join("");

export const saltOf = (adminKey) => subtle.digest("SHA-256", utf8(`chunt-admin-salt:${adminKey}`));

// proof is sent with the login. secret signs decisions, stays in memory and cannot be exported.
export async function deriveSecrets(password, adminKey) {
  const base = await subtle.importKey("raw", utf8(password), "PBKDF2", false, ["deriveKey"]);
  const main = await subtle.deriveKey(
    { name: "PBKDF2", hash: "SHA-256", salt: await saltOf(adminKey), iterations: ROUNDS },
    base, { ...HMAC, length: 256 }, false, ["sign"]
  );
  const proof = hex(await subtle.sign("HMAC", main, utf8("login")));
  const bytes = new Uint8Array(await subtle.sign("HMAC", main, utf8("approve")));
  const secret = await subtle.importKey("raw", bytes, HMAC, false, ["sign"]);
  bytes.fill(0);
  return { proof, secret };
}

const whole = (value) => {
  if (!Number.isSafeInteger(value) || value < 0) throw new TypeError("Not a whole number");
  return String(value);
};
const oneOf = (value, allowed) => {
  if (!allowed.includes(value)) throw new TypeError(`Unknown value: ${value}`);
  return value;
};
// A line break inside a value would shift the lines of the signed text.
const line = (value) => {
  if (/[\u0000-\u001f\u007f\u0085\u2028\u2029]/.test(value)) throw new TypeError("Control character in a value");
  return value;
};

// The text that is signed: what the admin was shown, one value per line.
export const canonicalText = ({ number, kind, name, mixcloud_key, places, length }, decision, time) => [
  "v1",
  whole(number),
  oneOf(kind, ["deletion", "show"]),
  line(name),
  line(mixcloud_key ?? ""),
  (places ?? []).map((place) => oneOf(place, ["archive", "mixcloud"])).sort().join(","),
  length === null || length === undefined ? "" : whole(length),
  oneOf(decision, ["approve", "refuse"]),
  whole(time)
].join("\n");

export const sign = async (secret, text) => hex(await subtle.sign("HMAC", secret, utf8(text)));
