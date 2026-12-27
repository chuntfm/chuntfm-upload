// Rules for the public name of a show. Pure functions, no DOM.

const DATE = "(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{2}([./-])[0-9]{2}\\1(?:[0-9]{4}|[0-9]{2}))";

const squeeze = (text) => String(text ?? "").replace(/\s+/g, " ").trim();

// Matches "@ <station>" or "for <station>", with or without a date, at the end of the text.
function suffixPattern(station) {
  const name = squeeze(station)
    .replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
    .replace(/([a-z])(?=[A-Z])/g, "$1 ?");
  return new RegExp(`(?:@ ?|(?:^| )for )${name}(?: ${DATE})?$`, "i");
}

// Trims the text, collapses whitespace and removes trailing station suffixes.
export function cleanShow(text, station) {
  const suffix = suffixPattern(station);
  let show = squeeze(text);
  for (;;) {
    const shorter = show.replace(suffix, "").trim();
    if (shorter === show) return show;
    show = shorter;
  }
}

export function buildName(show, station, date) {
  return `${cleanShow(show, station)} @ ${station} ${date}`;
}

// The name under which a show is published: the different name if there is one, else the standard name.
export const publishedName = ({ show, date, name = null }, station) =>
  (name === null ? buildName(show, station, date) : name.trim());

export const countCharacters = (text) => [...text].length;

// Length of the published name. A missing date counts with its later length.
export const nameLength = ({ date, ...details }, station) =>
  countCharacters(publishedName({ ...details, date: date || "0000-00-00" }, station));

// The problem of the published name with the id of the field that causes it, or null.
export function nameProblem(details, station, max) {
  const isCustom = (details.name ?? null) !== null;
  if (isCustom && !details.name.trim()) {
    return { id: "custom-name", text: 'Enter the complete name, or untick "Use a different name".' };
  }
  if (!isCustom && !cleanShow(details.show, station)) return null; // the show name is checked by itself
  const length = nameLength(details, station);
  if (length <= max) return null;
  return { id: isCustom ? "custom-name" : "show", text: `The name has ${length} characters. Shorten it to ${max}.` };
}

// Returns the schedule entries with the same title, most recent first.
export function matchSchedule(show, entries, station = "ChuntFM") {
  const key = (text) => cleanShow(text, station).toLowerCase().replace(/\s/g, "");
  const wanted = key(show);
  if (!wanted) return [];
  return entries
    .filter((entry) => key(entry.title) === wanted)
    .sort((a, b) => String(b.dateUK).localeCompare(String(a.dateUK)));
}
