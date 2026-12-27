// Where a show should go: to Mixcloud, to the restream archive of the station, or to both. Pure functions, no DOM.
const BOTH = ["mixcloud", "archive"];

// The choice of a stored show or draft. Without one it is both.
export const targetsOf = (item) => item?.targets ?? BOTH;

// Published where the host wanted it.
export const isComplete = (targets, places) => targets.every((place) => places.includes(place));

export function nameTargets(targets) {
  const [onMixcloud, inArchive] = BOTH.map((place) => targets.includes(place));
  if (onMixcloud && inArchive) return "Mixcloud and restream";
  if (onMixcloud) return "Mixcloud only";
  return inArchive ? "Restream only" : "Not chosen yet";
}
