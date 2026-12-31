// Everything the modules of the page share.
import { createClient } from "./api.js";
import { settings } from "./dom.js";
import * as store from "./store.js";

// The draft is open while it is an entry in the list. Its id tells it apart from earlier drafts.
export const newDraft = (corrections = {}) => ({ id: Date.now(), open: false, edit: {}, cut: {}, corrections });

export const app = {
  // Used until the API has answered.
  config: {
    station: "ChuntFM", max_file_bytes: Infinity, max_hours: Infinity, min_seconds: 0, max_name_chars: Infinity,
    formats: ["mp3", "wav", "aiff", "flac", "m4a", "ogg"], jingles: [], allow_edits: false, manages_archive: false, host: ""
  },
  configLoaded: false,
  createClient,
  key: null, // also works if the browser blocks storage
  client: null,
  draft: null, // set by loadDraft
  file: null,
  duration: null, // null = the browser cannot play the file
  opening: Promise.resolve(), // settles when the selected file has been opened
  resumable: null, // unfinished upload that belongs to the selected file
  uploading: false,
  percent: 0,
  problem: null, // error of an upload that stopped while another show was selected
  finished: null, // id of the upload that was completed last
  correction: null, // the form fields belong to this correction, or to the draft if null
  place: null // what is shown: { pane, selected, view, panel, draft }
};

// An upload of another person is reached with the key of its edit link.
export const clientFor = (entry) =>
  (entry?.key ? app.createClient({ api: settings.api, key: entry.key }) : app.client);

// Reads the saved draft, at the start and when the saved data of another host is used.
export function loadDraft() {
  app.draft = { ...newDraft(), ...store.read("draft", {}) };
}
loadDraft();

export function saveDraft() {
  store.write("draft", app.draft);
}
