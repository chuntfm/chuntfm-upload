import test from "node:test";
import assert from "node:assert/strict";
import { dateOf, formatTime, formatTimeExact, parseTime, timeOf } from "../../page/js/timefmt.js";

const valid = {
  "0": 0, "45": 45, "1:05": 65, "12:30": 750, "59:59": 3599, "1:02:30": 3750, "2:59:00": 10740,
  "12.5": 12.5, "0:12.5": 12.5, "1:00:00.25": 3600.25, " 1:05 ": 65
};
for (const [text, seconds] of Object.entries(valid)) {
  test(`parseTime reads "${text}"`, () => assert.equal(parseTime(text), seconds));
}

for (const text of ["", " ", "abc", "1:60", "1:60:00", "1:2:3", "1:5", "-5", "1:-5", ":30", "1:", "1:00:00:00", "1e3", "5s", null, undefined]) {
  test(`parseTime rejects ${JSON.stringify(text)}`, () => assert.equal(parseTime(text), null));
}

for (const [seconds, text] of [[0, "0:00"], [9, "0:09"], [65, "1:05"], [3599, "59:59"], [3600, "1:00:00"], [3750, "1:02:30"], [36000, "10:00:00"]]) {
  test(`formatTime writes ${seconds} as ${text}`, () => assert.equal(formatTime(seconds), text));
}

for (const [seconds, text] of [[0, "0:00:00"], [39, "0:00:39"], [39.1, "0:00:39.1"], [59.96, "0:01:00"], [6570, "1:49:30"], [7819, "2:10:19"], [36000, "10:00:00"]]) {
  test(`formatTimeExact writes ${seconds} as ${text}`, () => {
    assert.equal(formatTimeExact(seconds), text);
    assert.equal(parseTime(text), Math.round(seconds * 10) / 10);
  });
}

test("every whole second up to 8 hours survives a round trip", () => {
  for (let s = 0; s <= 8 * 3600; s += 1) assert.equal(parseTime(formatTime(s)), s);
});

test("dates and times are in the local time zone", () => {
  const value = new Date(2026, 0, 5, 7, 9).toISOString();
  assert.deepEqual([dateOf(value), timeOf(value)], ["2026-01-05", "2026-01-05, 07:09"]);
});
