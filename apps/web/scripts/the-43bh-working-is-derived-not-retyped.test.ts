// §43B(h) is derived from the purchase ledger, not typed in again.
//
// Run with:
//   node --experimental-strip-types --test scripts/the-43bh-working-is-derived-not-retyped.test.ts
//
// PUR-15. /accounting/msme-tracker asked the CA to re-key every bill —
// supplier, invoice number, invoice date, amount, agreement type, payment date
// — into `msme_payments` over PostgREST, and then computed the whole statutory
// rule in TypeScript. Three defects in one screen:
//
//   * the figure was a RE-KEYING of data the books already hold, so it drifted
//     the moment a bill was corrected or a payment recorded the ordinary way;
//   * `rbac()` never runs on a direct PostgREST write;
//   * a §43B(h) disallowance — which changes taxable income — was being
//     decided in the browser.
//
// And the rule it carried was wrong in the direction that matters: it read the
// agreement type per INVOICE ROW off a dropdown, so a CA who picked "written"
// got 45 days on a supplier with no written agreement at all, where MSMED
// §2(b) gives 15.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const WEB = path.resolve(import.meta.dirname, "..");
const read = (rel: string) => fs.readFileSync(path.join(WEB, rel), "utf8");
/** Source with comments stripped — what actually runs and renders. */
const code = (src: string) =>
  src.replace(/\{\/\*[\s\S]*?\*\/\}/g, " ")
     .replace(/\/\*[\s\S]*?\*\//g, " ")
     .replace(/^\s*\/\/.*$/gm, " ");

const PAGE = code(read("components/tax/Msme43bh.tsx"));

test("the screen no longer writes the hand-keyed side table", () => {
  assert.doesNotMatch(PAGE, /msme_payments/,
    "the re-keyed table is back, and with it the drift");
  assert.doesNotMatch(PAGE, /getSupabaseClient/,
    "a direct PostgREST call from this screen means rbac() never runs");
  assert.doesNotMatch(PAGE, /\.insert\(/);
});

test("it asks the server for the working", () => {
  // THE RULE, NOT THE ARGUMENT LIST. This asserted the exact call
  // `msme43bh(clientId, fy)` and broke the day a third argument was added for
  // the RBI Bank Rate — a change that does not touch what it cares about,
  // which is that the figure comes from the server. That is the fourth time
  // this shape has had to be restated in this repository; write the rule.
  assert.match(PAGE, /api\.incomeTax\.msme43bh\(/);
  assert.match(code(read("lib/api/index.ts")),
    /\/api\/income-tax\/msme-43bh\?client_id=/);
});

test("MSMED §16 is shown, and its refusal is not a nil", () => {
  // §43B(h) defers a DEDUCTION; §16 makes the client liable to the SUPPLIER
  // for compound interest at three times the RBI Bank Rate, which §23 then
  // disallows outright. A screen showing only the add-back shows the smaller
  // of the two numbers.
  assert.match(PAGE, /msmed_interest/,
    "the §16 working must reach the screen");
  // The Bank Rate is the server's, read from the RBI's own notices, or the
  // CA's own figure, typed; where neither answers, the server REFUSES with a
  // sentence rather than reporting zero.
  assert.match(PAGE, /bpsFromPercentInput/,
    "a typed percentage goes through the one parser, never a bare parseFloat");
  assert.doesNotMatch(PAGE, /\b6\.75\b(?!")/,
    "a Bank Rate spelled into the screen is a rate nobody read off a " +
    "notification, and §16 triples whatever it is given");
  assert.doesNotMatch(PAGE, /\* 3\b/,
    "the three-times multiplier is §16's and lives in the engine");
});

test("a refusal is shown, not swallowed", () => {
  assert.match(PAGE, /if \(!r\.success\)/,
    "the envelope's error must reach the screen");
});

test("the statutory rule is not computed in the browser", () => {
  // The three things the old page worked out for itself. Every one of them is
  // now a field on the response.
  assert.doesNotMatch(PAGE, /=== "written" \? 45 : 15/);
  assert.doesNotMatch(PAGE, /function computeStatus/);
  assert.doesNotMatch(PAGE, /function addDays/);
  assert.doesNotMatch(PAGE, /disallowed_paise = row\.amount_paise/);
  // …and nothing else adds days to a date or picks a limit here.
  assert.doesNotMatch(PAGE, /setDate\(/);
  assert.doesNotMatch(PAGE, /\b45\b/,
    "forty-five is the exception under the proviso to MSMED §15, not a number " +
    "this screen gets to choose");
});

test("it renders both directions of the clause", () => {
  // A disallowance this year and a release of an earlier year's disallowance
  // are different figures in different rows of the computation, and a screen
  // that shows only the first understates the deduction.
  assert.match(PAGE, /working\.disallowed_paise/);
  assert.match(PAGE, /working\.allowed_on_payment_paise/);
  assert.match(PAGE, /Added back to taxable income/);
  assert.match(PAGE, /Allowed back this year, on payment/);
});

test("the suppliers left OUT of the working are named", () => {
  // THE POINT. An unclassified vendor contributes nothing, so the figure above
  // is understated by whatever they are owed — and no number on the screen can
  // say so.
  assert.match(PAGE, /working\.gaps\.map/);
  assert.match(PAGE, /Not in this working yet/);
});

test("the caveats travel with the figure", () => {
  // That the first proviso to §43B does not reach clause (h), and that the
  // MSMED clock starts at acceptance rather than the bill date. A working
  // shown without those is one a CA would rely on.
  assert.match(PAGE, /working\.caveats\.map/);
});

test("the financial year comes from the clock", () => {
  // It is the year the client's Purchases shows (POST-A-678), which starts at the current year by the clock.
  assert.match(code(read("app/clients/[id]/purchases/page.tsx")), /useState\(getCurrentFinancialYear\(\)\)/);
  assert.match(PAGE, /financialYear: fy, onFinancialYearChange: setFy/);
  assert.doesNotMatch(PAGE, /const FY_OPTIONS/);
});

test("it is per client: a tab of the client's Purchases, never a firm page with a picker", () => {
  // §43B(h) is a figure in one client's tax computation, so since POST-A-678
  // it is drawn for the client whose Purchases are open and the old firm
  // address only says where it went.
  assert.match(PAGE, /export default function Msme43bh\(\{ clientId, financialYear: fy, onFinancialYearChange: setFy \}: \{\s*clientId: string;/);
  assert.doesNotMatch(PAGE, /getClients|ClientLookup|<select[^>]*client/i);
  const purchases = code(read("app/clients/[id]/purchases/page.tsx"));
  assert.match(purchases, /<Msme43bh clientId=\{clientId\} financialYear=\{financialYear\} onFinancialYearChange=\{setFinancialYear\} \/>/);
  assert.match(code(read("app/accounting/msme-tracker/page.tsx")), /<MovedToClientWorkspace\b/);
});

test("the export carries the working, not a re-keyed list", () => {
  // Since POST-B-171 the file is the server's, built from the same working by domain/reporting/export_builders.msme_43bh_document
  // (held there to its columns); the screen asks for it with the working's own year, Bank Rate and rate since the notices were read, and lays out nothing itself.
  assert.match(PAGE, /api\.incomeTax\.msme43bhExport\(clientId, fy, format, bps \?\? undefined, since \?\? undefined\)/);
  assert.doesNotMatch(PAGE, /buildWorkbook|import\("xlsx"\)/);
});
