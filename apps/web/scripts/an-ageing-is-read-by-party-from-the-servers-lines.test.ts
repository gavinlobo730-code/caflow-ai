// The receivables and payables ageing can be read one line per customer or supplier (POST-A-707). The lines are the server's
// (`by_customer`, `by_vendor`: each party's open documents added up in the report's own buckets), the choice is kept in the
// address so it can be saved under My reports, and the screen adds nothing up.
// Run with: node --experimental-strip-types --test scripts/an-ageing-is-read-by-party-from-the-servers-lines.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { stripComments } from "./stripComments.ts";

const PAGE = stripComments(readFileSync(new URL("../app/clients/[id]/reports/ageing/page.tsx", import.meta.url), "utf8"));
const partyList = PAGE.slice(PAGE.indexOf("function PartyList"), PAGE.indexOf("function DocumentList"));

test("the party lines are the server's, read from the ageing it already asked for", () => {
  assert.match(PAGE, /ar\.data\.by_customer/);
  assert.match(PAGE, /ap\.data\.by_vendor/);
});

test("the way it is read is kept in the address", () => {
  assert.match(PAGE, /params\.get\("by"\) === "party"/);
  assert.match(PAGE, /q\.set\("by", "party"\)/);
});

test("the party list adds nothing up and says when the server sent no lines", () => {
  assert.ok(partyList.length > 0);
  assert.doesNotMatch(partyList, /\.reduce\(|\+=/);
  assert.match(partyList, /The server did not send the ageing by/);
});
