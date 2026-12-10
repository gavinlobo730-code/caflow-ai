// The client portal's chooser names the company and its firm, never the contact or a code (POST-A-702). Run with:
//   node --experimental-strip-types --test lib/portal/membershipLabel.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { membershipLabel } from "./membershipLabel.ts";

test("a choice is the company and its firm", () => {
  assert.equal(membershipLabel({ company: "Sharma Textiles Pvt Ltd", firm: "Mehta & Co" }), "Sharma Textiles Pvt Ltd (Mehta & Co)");
});

test("a name that could not be read is said in words, never shown as a code", () => {
  assert.equal(membershipLabel({ company: "Sharma Textiles Pvt Ltd", firm: null }), "Sharma Textiles Pvt Ltd");
  assert.equal(membershipLabel({ company: null, firm: "Mehta & Co" }), "A company (Mehta & Co)");
  assert.equal(membershipLabel({ company: "  ", firm: "  " }), "A company");
});

test("the portal page labels each choice, and its heading, by the company and never by the contact's name or the id", () => {
  const page = readFileSync(join(import.meta.dirname, "../../app/portal/dashboard/page.tsx"), "utf8");
  assert.match(page, /<option key=\{m\.client_id\} value=\{m\.client_id\}>\{membershipLabel\(m\)\}<\/option>/);
  assert.doesNotMatch(page, /m\.name \?\? m\.client_id/, "the contact's own name or the client's id is not a choice's label");
  assert.match(page, /heading: activeMembership\?\.company \?\? "Your portal",/);
});
