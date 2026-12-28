/**
 * The Property, rent and large payments form sends what the server's models take, asks only what applies, and works no figure out (POST-A-592).
 *
 * The keys are held to `apps/api/models/challan_statement.py` by reading it: a box renamed on one side is a value the server refuses or never sees.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { asked, FACTS, KINDS, PAYEE, startingFacts, startingPayee, whatIsSent, whatIsWrong, type StatementKind } from "../lib/tds/ownStatements.ts";

const MODELS = readFileSync(new URL("../../api/models/challan_statement.py", import.meta.url), "utf8");
function fieldsOf(name: string): Set<string> {
  const body = MODELS.split(new RegExp(`^class ${name}\\(`, "m"))[1];
  assert.ok(body, `${name} is not in the models`);
  const [head] = body.split(/\n(?=class |def |# ──)/);
  const parent = /^([A-Za-z_]+)\)/.exec(head)?.[1];
  const own = [...head.matchAll(/^ {4}([a-z][a-z0-9_]*): /gm)].map((m) => m[1]);
  return new Set([...own, ...(parent && parent !== "_Typed" && parent !== "BaseModel" ? fieldsOf(parent) : [])]);
}
const MODEL: Record<StatementKind, [string, string]> = {
  property: ["PropertyFacts", "PropertyPayee"], rent: ["RentFacts", "RentPayee"], contract: ["ContractFacts", "ContractPayee"], virtual_asset: ["AssetFacts", "AssetPayee"],
  property_non_resident: ["PropertyFacts", "NonResidentPayee"],
};

for (const { key: kind } of KINDS) {
  test(`${kind}: every box is a field the server takes, and every field has a box`, () => {
    const [facts, payee] = MODEL[kind].map(fieldsOf);
    // Asked apart: the shares of the payers, and which way a higher stamp value is spread.
    const apart = new Set(["client_share_bps", "other_payers", "stamp_method"]);
    assert.deepEqual(FACTS[kind].map((b) => b.key).sort(), [...facts].filter((f) => !apart.has(f)).sort());
    // A non-resident's rate is typed whole, a certificate's among them, so it has the one box.
    if (kind === "property_non_resident") payee.delete("certificate_rate_bps");
    assert.deepEqual(PAYEE[kind].map((b) => b.key).sort(), [...payee].sort());
  });
}

test("a box another one switched off is not asked and what is in it is not sent", () => {
  const p = { ...startingPayee("property"), previous_paise: "5", name: "A" };
  assert.equal("previous_paise" in whatIsSent(PAYEE.property, { mode: "lumpsum", ...p }), false);
  assert.equal(whatIsSent(PAYEE.property, { mode: "last", ...p }).previous_paise, 500);
  assert.equal(asked(PAYEE.property, { ...p, pan_state: "missing" }).some((b) => b.key === "pan"), false);
});

test("rupees, percentages, yes and no go as the server keeps them", () => {
  assert.deepEqual(whatIsSent(PAYEE.rent, { ...startingPayee("rent"), name: "A", share_bps: "33.33", certificate_rate_bps: "0.5" }).share_bps, 3333);
  assert.equal(whatIsSent(FACTS.rent, { ...startingFacts("rent"), over_the_limit: "no", year_rent_paise: "7,20,000" }).year_rent_paise, 7_20_000_00);
  assert.equal(whatIsSent(FACTS.rent, { ...startingFacts("rent"), over_the_limit: "no" }).over_the_limit, false);
  assert.equal(whatIsSent(FACTS.rent, startingFacts("rent")).over_the_limit, null);
});

test("an amount nobody can read and an empty box that is needed stop it, in words", () => {
  const facts = startingFacts("property"), ok = { ...startingPayee("property"), name: "A", pan: "ABCPR1234K", paid_paise: "10" };
  assert.equal(whatIsWrong("property", facts, [ok], []), null);
  assert.match(whatIsWrong("property", { ...facts, consideration_paise: "80 lakh" }, [ok], []) ?? "", /Whole price/);
  assert.match(whatIsWrong("property", facts, [ok, { ...ok, name: "" }], []) ?? "", /Seller 2, Name/);
  assert.match(whatIsWrong("property", facts, [ok], [{ name: "", share_bps: "50" }]) ?? "", /every other buyer/);
});

test("the screen works no tax out: no rate and no limit is in its files", () => {
  for (const file of ["../lib/tds/ownStatements.ts", "../components/tds/OwnStatementSheet.tsx", "../components/tds/OwnStatementsTab.tsx", "../components/tds/OwnStatementDialog.tsx"]) {
    const code = readFileSync(new URL(file, import.meta.url), "utf8");
    assert.equal(/\* ?(200|500|100|0\.0[125])\b|tax_paise ?[*/]/.test(code), false, file);
  }
});
