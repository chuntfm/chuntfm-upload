import test from "node:test";
import assert from "node:assert/strict";
import { parseHosts } from "../../page/js/hosts.js";

const names = (text) => {
  const { hosts, problem } = parseHosts(text);
  assert.equal(problem, null, text);
  return hosts;
};

test("reads usernames separated by commas and skips spaces and empty parts", () => {
  assert.deepEqual(names("anna"), ["anna"]);
  assert.deepEqual(names("  Anna_1 ,, bert-2 , "), ["Anna_1", "bert-2"]);
  assert.deepEqual(names("x".repeat(50)), ["x".repeat(50)]);
  for (const empty of ["", "  ", ", ,", "@", undefined, null]) assert.deepEqual(names(empty), []);
});

test("accepts a leading @ and the address of a profile", () => {
  assert.deepEqual(names("@anna, @ bert"), ["anna", "bert"]);
  for (const address of [
    "https://www.mixcloud.com/anna/", "http://mixcloud.com/anna", "www.mixcloud.com/anna", "m.mixcloud.com/anna/", "mixcloud.com/anna?utm=1",
    "HTTPS://WWW.Mixcloud.com/anna/uploads/", "https://www.mixcloud.com/@anna/#top"
  ]) assert.deepEqual(names(`${address}, bert`), ["anna", "bert"], address);
});

test("refuses characters that a username cannot have", () => {
  for (const wrong of [
    "anna bert", "anna/show", "änna", "anna.dub", "anna;bert", "<b>", "x".repeat(51),
    "https://www.mixcloud.com/", "https://example.org/anna", "https://example.org/mixcloud.com/anna", "https://notmixcloud.com/anna"
  ]) {
    assert.ok(parseHosts(`bert, ${wrong}`).problem.startsWith(`"${wrong}" is not a Mixcloud username.`), wrong);
  }
});

test("refuses a name that is there twice, also in another case or as an address", () => {
  assert.equal(parseHosts("Anna, anna").problem, 'You entered "anna" twice. Remove one of them.');
  assert.equal(parseHosts("anna, mixcloud.com/ANNA/, bert").problem, 'You entered "ANNA" twice. Remove one of them.');
});

test("refuses more than two names", () => {
  assert.equal(parseHosts("a, b, c").problem, "You entered 3 usernames. Remove some, so that at most 2 are left.");
});
