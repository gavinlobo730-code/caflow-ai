// What the invoice form holds of the tax collected from the buyer, and what it sends (POST-A-590).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { NO_TCS, tcsAsked, tcsFrom, tcsOfACopy, tcsOfADraft, tcsProblem, type TcsState } from "./tcs.ts";

const SCRAP: TcsState = { ...NO_TCS, kind: "scrap" };

test("an invoice that collects nothing sends null, so a draft that did stops", () => {
  assert.equal(tcsAsked(NO_TCS), null);
  assert.equal(tcsAsked({ ...NO_TCS, part: "5000", reason: "A", rate: "1" }), null);
});

test("only what the chosen answer needs is sent", () => {
  assert.deepEqual(tcsAsked(SCRAP), { kind: "scrap", part_paise: null, reason: null, rate_bps: null, certificate_no: null });
  assert.deepEqual(tcsAsked({ ...SCRAP, part: "1,25,000", reason: "A", rate: "0.5", certificateNo: " ab12cd34ef " }),
    { kind: "scrap", part_paise: 1_25_000_00, reason: "A", rate_bps: 50, certificate_no: "AB12CD34EF" });
  assert.deepEqual(tcsAsked({ ...SCRAP, reason: "B", rate: "0.5", certificateNo: "AB12CD34EF" }), { kind: "scrap", part_paise: null, reason: "B", rate_bps: null, certificate_no: null });
});

test("a box that cannot be read is refused before anything is sent", () => {
  for (const part of ["abc", "0", "-5", "1,25"]) assert.match(tcsProblem({ ...SCRAP, part }) ?? "", /part of the invoice/, part);
  assert.match(tcsProblem({ ...SCRAP, reason: "A", rate: "half" }) ?? "", /percentage/);
  assert.equal(tcsProblem({ ...SCRAP, reason: "B", rate: "half" }), null, "the box is not on the screen for a declaration");
  assert.equal(tcsProblem({ ...NO_TCS, part: "abc" }), null);
  assert.equal(tcsProblem({ ...SCRAP, part: "1,25,000.50", reason: "A", rate: "0.5" }), null);
});

test("a stored invoice opens with what was asked, and a missing PAN is not an answer a person gave", () => {
  const row = { tcs_kind: "scrap", tcs_part_paise: 1_25_000_50, tcs_reason: "A", tcs_rate_bps: 50, tcs_certificate_no: "AB12CD34EF" };
  assert.deepEqual(tcsFrom(row), { kind: "scrap", part: "125000.5", reason: "A", rate: "0.5", certificateNo: "AB12CD34EF" });
  assert.deepEqual(tcsAsked(tcsFrom(row)), { kind: "scrap", part_paise: 1_25_000_50, reason: "A", rate_bps: 50, certificate_no: "AB12CD34EF" });
  assert.deepEqual(tcsFrom({ tcs_kind: "scrap", tcs_reason: "C", tcs_rate_bps: 500 }), SCRAP);
  assert.deepEqual(tcsFrom(null), NO_TCS);
});

test("a copy keeps the kind of goods and asks again for the buyer's paper", () => {
  assert.deepEqual(tcsOfACopy({ tcs_kind: "scrap", tcs_part_paise: 500, tcs_reason: "B" }), SCRAP);
  assert.deepEqual(tcsOfACopy(undefined), NO_TCS);
});

test("an unsent draft gives the boxes back, and one kept before they existed has none", () => {
  assert.deepEqual(tcsOfADraft(JSON.parse(JSON.stringify({ ...SCRAP, reason: "B" }))), { ...SCRAP, reason: "B" });
  assert.deepEqual(tcsOfADraft(undefined), NO_TCS);
  for (const bad of [null, "scrap", { ...SCRAP, reason: "C" }, { ...SCRAP, part: 5 }, { ...SCRAP, rate: "9".repeat(61) }]) assert.equal(tcsOfADraft(bad), null);
});

test("the editor adds the server's figure to what is owed, and an issued invoice's update never carries the tax", () => {
  const source = readFileSync(new URL("../../components/invoices/InvoiceEditor.tsx", import.meta.url), "utf8");
  assert.equal(source.match(/ecommerceGstin \}\), tcs: tcsAsked\(tcs\),$/gm)?.length, 2, "on the create and on the draft's edit");
  assert.match(source, /!isLocked && tcsProblem\(tcs\)/);
  assert.match(source, /\{owed \? withTax\(owed\.total\) : "—"\}/, "no total is shown that leaves the tax out");
});
