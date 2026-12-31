// Reading and writing times. Pure functions, no DOM.

const two = (n) => String(n).padStart(2, "0");

// Accepts ss, m:ss, mm:ss and h:mm:ss, with optional decimals. Returns seconds or null.
export function parseTime(text) {
  const value = String(text ?? "").trim().replace(",", ".");
  if (/^\d+(\.\d+)?$/.test(value)) return Number(value);
  const match = /^(?:(\d{1,2}):(?=\d\d:))?(\d{1,2}):(\d\d(?:\.\d+)?)$/.exec(value);
  if (!match) return null;
  const [hours, minutes, seconds] = [Number(match[1] ?? 0), Number(match[2]), Number(match[3])];
  if (seconds >= 60 || (match[1] !== undefined && minutes >= 60)) return null;
  return hours * 3600 + minutes * 60 + seconds;
}

// m:ss below one hour, h:mm:ss from one hour. Decimals are cut off.
export function formatTime(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor(total / 60) % 60;
  return hours ? `${hours}:${two(minutes)}:${two(total % 60)}` : `${minutes}:${two(total % 60)}`;
}

// Always h:mm:ss, with one decimal if the time is not a whole second.
export function formatTimeExact(seconds) {
  const tenths = Math.max(0, Math.round((Number(seconds) || 0) * 10));
  const total = Math.floor(tenths / 10);
  const whole = `${Math.floor(total / 3600)}:${two(Math.floor(total / 60) % 60)}:${two(total % 60)}`;
  return tenths % 10 ? `${whole}.${tenths % 10}` : whole;
}

// Dates and times in the time zone of the browser
export function dateOf(value) {
  const date = new Date(value);
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;
}
export function timeOf(value) {
  const date = new Date(value);
  return `${dateOf(value)}, ${two(date.getHours())}:${two(date.getMinutes())}`;
}
