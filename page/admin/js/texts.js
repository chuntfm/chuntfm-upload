// Words of the admin page. No DOM.
import { ApiError } from "../../js/api.js";

const PLACES = { mixcloud: "Mixcloud", archive: "the station's restream archive" };
export const nameOf = (places) => ["mixcloud", "archive"].filter((place) => places.includes(place)).map((place) => PLACES[place]).join(" and ");

const two = (n) => String(n).padStart(2, "0");
// Dates and times in the time zone of the browser
export function dateOf(value) {
  const date = new Date(value);
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}`;
}
export function timeOf(value) {
  const date = new Date(value);
  return `${dateOf(value)}, ${two(date.getHours())}:${two(date.getMinutes())}`;
}

// States of a show in the section "Shows". text is used if the server gives no reason.
export const STATES = {
  waiting: { word: "Waiting" },
  processing: { word: "Processing" },
  refused: { word: "Not on Mixcloud", needsAttention: true, text: "Mixcloud did not accept this show." },
  failed: { word: "Not published", needsAttention: true, text: "The show could not be published." },
  stuck: { word: "Stuck", needsAttention: true, text: "The show is not finished after 3 hours." },
  deletion_failed: { word: "Deletion failed", needsAttention: true, text: "The show could not be deleted." },
  archive_failed: { word: "Not in the archive", needsAttention: true, text: "The show is on Mixcloud. The archive step is repeated." },
  // Only for shows that the host wants on Mixcloud alone
  keep_out_failed: { word: "May reach the restream", needsAttention: true, text: "The host chose only Mixcloud, and the show is there. The station's nightly job could not be told yet to skip it. This is tried again in every run." },
  check: { word: "Check Mixcloud", needsAttention: true, text: "The show failed but may be on Mixcloud. Please look there." }
};

export const PROBLEMS = {
  low_space: "There is little free space.",
  late_run: "The cron job has not run on time.",
  late_check: "The daily check was not completed in the last 36 hours.",
  unreachable: "The second server cannot be reached. The lists may be out of date."
};

export function explain(error) {
  switch (error.code) {
    case "network": return "There is no connection to the server. Check your internet connection and try again.";
    case "unavailable": return "The second server cannot be reached. Nothing was changed. Please try again later.";
    case "not_found": return "This host is no longer in the list.";
    case "name_taken": return "There is already a host with this name.";
    case "mail_limit": return "No more mails can be sent today. Please try again tomorrow.";
    default:
      if (error instanceof ApiError) return error.message;
      console.error(error);
      return "Something went wrong. Nothing was changed.";
  }
}
