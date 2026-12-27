import test from "node:test";
import assert from "node:assert/strict";
import { formatTracklist, parseTracklist } from "../../page/js/tracklist.js";

test("reads times, artists and titles and skips empty lines", () => {
  assert.deepEqual(parseTracklist("0:00 A - One\n\n  12:30 B C - Two \r\n1:02:30 D - Three"), {
    tracks: [
      { start: 0, artist: "A", title: "One" },
      { start: 750, artist: "B C", title: "Two" },
      { start: 3750, artist: "D", title: "Three" }
    ],
    errors: []
  });
});

test("accepts tracks without a time", () => {
  assert.deepEqual(parseTracklist("A - One\nB C - Two\n12:30 D - Three"), {
    tracks: [
      { start: null, artist: "A", title: "One" },
      { start: null, artist: "B C", title: "Two" },
      { start: 750, artist: "D", title: "Three" }
    ],
    errors: []
  });
});

test("a number without a colon is part of the artist, not a time", () => {
  assert.deepEqual(parseTracklist("808 State - Pacific\n2 Unlimited - No Limit\n1. A - One").tracks, [
    { start: null, artist: "808 State", title: "Pacific" },
    { start: null, artist: "2 Unlimited", title: "No Limit" },
    { start: null, artist: "1. A", title: "One" }
  ]);
});

test("splits at the first dash with spaces", () => {
  assert.deepEqual(parseTracklist("1:00 Jay-Z - Song - Remix").tracks, [{ start: 60, artist: "Jay-Z", title: "Song - Remix" }]);
  assert.deepEqual(parseTracklist("Jay-Z - Song - Remix").tracks, [{ start: null, artist: "Jay-Z", title: "Song - Remix" }]);
});

test("reports unreadable lines with their number, counting empty lines", () => {
  const { tracks, errors } = parseTracklist("0:00 A - One\n\nno dash here\n1:75 B - Two\n2:00 only artist\n3:00 C - \n4:00\n - Title");
  assert.equal(tracks.length, 1);
  assert.deepEqual(errors.map((e) => e.line), [3, 4, 5, 6, 7, 8]);
  assert.equal(errors[0].text, "no dash here");
});

test("empty text gives no tracks and no errors", () => {
  assert.deepEqual(parseTracklist(""), { tracks: [], errors: [] });
});

test("round trip in both directions, with and without times", () => {
  const text = "0:00 A - One\n12:30 B - Two - Remix\nC - No Time\n1:02:30 聖安 - Three";
  const { tracks } = parseTracklist(text);
  assert.equal(formatTracklist(tracks), text);
  assert.deepEqual(parseTracklist(formatTracklist(tracks)).tracks, tracks);
});
