import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { buildName, cleanShow, matchSchedule, nameLength, nameProblem, publishedName } from "../../page/js/naming.js";

const cases = JSON.parse(readFileSync(new URL("../names.json", import.meta.url), "utf8"));

for (const { in: show, date, out } of cases) {
  test(`name of ${JSON.stringify(show)}`, () => assert.equal(buildName(show, "ChuntFM", date), out));
}

test("cleaning a cleaned name changes nothing", () => {
  for (const { in: show } of cases) {
    const once = cleanShow(show, "ChuntFM");
    assert.equal(cleanShow(once, "ChuntFM"), once);
  }
});

test("schedule matches ignore case, whitespace and suffix, most recent first", () => {
  const entries = [
    { title: "Fog Horn Hour", dateUK: "2026-12-04" },
    { title: "fog  horn hour @ ChuntFM", dateUK: "2026-12-18" },
    { title: "Fog Horn Hour Special", dateUK: "2026-12-20" }
  ];
  assert.deepEqual(matchSchedule(" FOG horn hour ", entries).map((e) => e.dateUK), ["2026-12-18", "2026-12-04"]);
  assert.deepEqual(matchSchedule("Unknown", entries), []);
  assert.deepEqual(matchSchedule("", entries), []);
});

const show = "Fog Horn Hour";
const date = "2026-12-18";

test("the published name is the standard name unless there is a different name", () => {
  assert.equal(publishedName({ show, date }, "ChuntFM"), "Fog Horn Hour @ ChuntFM 2026-12-18");
  assert.equal(publishedName({ show, date, name: null }, "ChuntFM"), "Fog Horn Hour @ ChuntFM 2026-12-18");
  assert.equal(publishedName({ show, date, name: " Fog @ ChuntFM  special " }, "ChuntFM"), "Fog @ ChuntFM  special");
});

test("the length counts the complete name in characters, also without a date", () => {
  assert.equal(nameLength({ show, date }, "ChuntFM"), 34);
  assert.equal(nameLength({ show, date: "" }, "ChuntFM"), 34);
  assert.equal(nameLength({ show, date, name: "\u{1F30A} sea" }, "ChuntFM"), 5);
});

test("a name that is too long is a problem of the field that causes it", () => {
  const long = "x".repeat(79); // with " @ ChuntFM 2026-12-18" exactly 100
  assert.equal(nameProblem({ show: long, date }, "ChuntFM", 100), null);
  assert.deepEqual(nameProblem({ show: `${long}x`, date }, "ChuntFM", 100),
    { id: "show", text: "The name has 101 characters. Shorten it to 100." });
  assert.equal(nameProblem({ show: `${long}x`, date, name: "y".repeat(100) }, "ChuntFM", 100), null);
  assert.deepEqual(nameProblem({ show, date, name: "y".repeat(112) }, "ChuntFM", 100),
    { id: "custom-name", text: "The name has 112 characters. Shorten it to 100." });
  assert.equal(nameProblem({ show, date, name: "  " }, "ChuntFM", 100).id, "custom-name");
  assert.equal(nameProblem({ show: "", date }, "ChuntFM", 100), null);
});
