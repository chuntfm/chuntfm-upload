import test from "node:test";
import assert from "node:assert/strict";
import { createHash, createHmac, pbkdf2Sync } from "node:crypto";
import { readFileSync } from "node:fs";
import { canonicalText, deriveSecrets, saltOf, sign } from "../../page/admin/js/signing.js";

const { vectors } = JSON.parse(readFileSync(new URL("../fixtures/admin-vectors.json", import.meta.url), "utf8"));
const hmac = (key, text) => createHmac("sha256", key).update(text).digest("hex");

for (const vector of vectors) {
  const { password, admin_key: key, request, decision, time, canonical } = vector;

  test(`vector of request ${request.number}: the file is right according to node:crypto`, () => {
    const salt = createHash("sha256").update(`chunt-admin-salt:${key}`).digest();
    const main = pbkdf2Sync(password, salt, 600000, 32, "sha256");
    assert.equal(salt.toString("hex"), vector.salt);
    assert.equal(hmac(main, "login"), vector.proof);
    assert.equal(hmac(main, "approve"), vector.approval_secret);
    assert.equal(hmac(Buffer.from(vector.approval_secret, "hex"), canonical), vector.signature);
  });

  test(`vector of request ${request.number}: the page gets the same values`, async () => {
    assert.equal(Buffer.from(await saltOf(key)).toString("hex"), vector.salt);
    const { proof, secret } = await deriveSecrets(password, key);
    assert.equal(proof, vector.proof);
    assert.equal(canonicalText(request, decision, time), canonical);
    assert.equal(await sign(secret, canonical), vector.signature);
    assert.equal(secret.extractable, false);
    await assert.rejects(crypto.subtle.exportKey("raw", secret));
  });
}

test("another password or another key gives other values", async () => {
  const [{ password, admin_key: key, proof }] = vectors;
  assert.notEqual((await deriveSecrets(`${password}.`, key)).proof, proof);
  assert.notEqual((await deriveSecrets(password, `${key}0`)).proof, proof);
});

const show = { number: 1, kind: "show", name: "A", mixcloud_key: null, places: null, length: 60 };

test("the signed text has nine lines and sorted places, and the request is not changed", () => {
  const places = ["mixcloud", "archive"];
  const text = canonicalText({ ...show, kind: "deletion", places, length: null }, "approve", 5);
  assert.equal(text, "v1\n1\ndeletion\nA\n\narchive,mixcloud\n\napprove\n5");
  assert.deepEqual(places, ["mixcloud", "archive"]);
  assert.equal(canonicalText(show, "refuse", 5), "v1\n1\nshow\nA\n\n\n60\nrefuse\n5");
});

test("values that could blur the lines are not signed", () => {
  for (const [changes, decision = "approve", time = 5] of [
    [{ name: "A\n/chuntfm/other/" }], [{ name: "A\u2028" }], [{ mixcloud_key: "/a/\r" }], [{ places: ["mixcloud,archive"] }], [{ places: ["elsewhere"] }],
    [{ number: "1" }], [{ number: -1 }], [{ length: 1.5 }], [{ kind: "other" }], [{}, "delete"], [{}, "approve", 5.5]
  ]) assert.throws(() => canonicalText({ ...show, ...changes }, decision, time), TypeError);
});
