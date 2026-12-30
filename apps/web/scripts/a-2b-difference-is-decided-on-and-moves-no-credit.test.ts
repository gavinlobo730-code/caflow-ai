// What was decided about a GSTR-2B difference is a record (POST-B-096). The screen names the decisions the server serves, sends the rows it was given and no figure, and shows
// every earlier decision with whose it was. Run: node --experimental-strip-types --test scripts/a-2b-difference-is-decided-on-and-moves-no-credit.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { withoutTypes } from "./withoutTypes.ts";

const panel = withoutTypes(readFileSync(new URL("../components/gst/Gstr2bDifferences.tsx", import.meta.url), "utf8"));
const tab = withoutTypes(readFileSync(new URL("../components/gst/Gstr2bTab.tsx", import.meta.url), "utf8"));

test("the request carries the rows, the decision and the reason, and no amount", () => {
  const body = panel.match(/JSON\.stringify\(\{([^}]*)\}\)/)?.[1] ?? "";
  assert.match(body, /keys: \[\.\.\.picked\]/);
  assert.doesNotMatch(body, /paise/i);
});

test("the kinds of decision are the server's: none is spelled in the screen", () => {
  for (const key of ["accepted", "with_supplier", "correct_the_books"]) assert.ok(!panel.includes(`"${key}"`), key);
  assert.match(panel, /kinds\.map\(\(k\) =>/);
});

test("the sign-off is withheld from somebody who may not approve a GST return, by the pair the route asks", () => {
  assert.match(panel, /maySignOff \|\| !k\.signs_off/);
  assert.match(tab, /<Gstr2bDifferences [^>]*mayRecord=\{mayCompute\} maySignOff=\{canDo\("gst", "approve"\)\}/);
});

test("the list opens without a file, and on the month just uploaded", () => {
  assert.match(tab, /focus=\{uploaded\}/);
  assert.match(tab, /if \(read\?\.persisted\) setUploaded/);
});
