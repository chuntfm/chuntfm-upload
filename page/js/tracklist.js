// Reading and writing tracklists. Pure functions, no DOM.
import { parseTime, formatTime } from "./timefmt.js";

// One track per line: "<artist> - <title>", with an optional time in front ("12:30 Artist - Title").
// Only a first word with a colon counts as a time, so names like "808 State" stay names.
// A track without a time has start null. Unreadable lines are returned as errors.
export function parseTracklist(text) {
  const tracks = [];
  const errors = [];
  String(text ?? "").split(/\r\n|\r|\n/).forEach((raw, index) => {
    const line = raw.trim();
    if (!line) return;
    const [, first, after] = /^(\S+)\s+(.+)$/.exec(line) ?? [];
    const timed = first !== undefined && /^\d+:[\d:.,]*$/.test(first);
    const start = timed ? parseTime(first) : null;
    const rest = timed ? after : line;
    const split = rest.indexOf(" - ");
    const artist = split > 0 ? rest.slice(0, split).trim() : "";
    const title = split > 0 ? rest.slice(split + 3).trim() : "";
    if ((timed && start === null) || !artist || !title) errors.push({ line: index + 1, text: line });
    else tracks.push({ start, artist, title });
  });
  return { tracks, errors };
}

export function formatTracklist(tracks) {
  const time = (start) => (start === null || start === undefined ? "" : `${formatTime(start)} `);
  return (tracks ?? []).map((t) => `${time(t.start)}${t.artist} - ${t.title}`).join("\n");
}
