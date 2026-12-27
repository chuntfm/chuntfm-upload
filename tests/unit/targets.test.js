import assert from "node:assert/strict";
import test from "node:test";
import { isComplete, nameTargets, targetsOf } from "../../page/js/targets.js";

const BOTH = ["mixcloud", "archive"];

test("without a choice a show goes to both places", () => {
  for (const item of [null, undefined, {}, { targets: null }]) assert.deepEqual(targetsOf(item), BOTH);
  assert.deepEqual(targetsOf({ targets: ["archive"] }), ["archive"]);
  assert.deepEqual(targetsOf({ targets: [] }), []); // a draft without a tick
});

test("each choice has a name", () => {
  assert.equal(nameTargets(BOTH), "Mixcloud and restream");
  assert.equal(nameTargets(["mixcloud"]), "Mixcloud only");
  assert.equal(nameTargets(["archive"]), "Restream only");
  assert.equal(nameTargets([]), "Not chosen yet");
});

test("a show is complete when it is in every place that was chosen", () => {
  assert.equal(isComplete(BOTH, BOTH), true);
  assert.equal(isComplete(BOTH, ["mixcloud"]), false);
  assert.equal(isComplete(["mixcloud"], ["mixcloud"]), true);
  assert.equal(isComplete(["archive"], ["archive"]), true);
  assert.equal(isComplete(["archive"], []), false);
});
