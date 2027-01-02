/** A year end asks for its gratuity and every place that asks says it in the server's words (POST-B-163). */
import assert from "node:assert/strict";
import { test } from "node:test";
import { readScreen } from "./screenParts.ts";

const panel = readScreen("components/year-end/GratuityProvision.tsx");
const notice = readScreen("components/year-end/GratuityNotice.tsx");
const code = (s: string) => s.replace(/\/\*[\s\S]*?\*\//g, "");

test("the panel is on the year end's checklist and the notice on the client's own pages", () => {
  assert.match(readScreen("app/clients/[id]/year-end/[engagementId]/checklist/_page.tsx"), /<GratuityProvision engagementId=\{engagementId\} \/>/);
  for (const page of ["app/clients/[id]/overview/page.tsx", "components/year-end/YearEndEngagements.tsx"]) assert.match(readScreen(page), /<GratuityNotice clientId=\{clientId\} \/>/, page);
  assert.match(readScreen("app/risks/page.tsx"), /"Gratuity Not Provided"\) return `\/clients\/\$\{r\.client_id\}\/year-end`/);
});

test("the browser works out nothing and states no rule of its own", () => {
  for (const source of [panel, notice]) {
    assert.doesNotMatch(code(source), /15 days|26\b|five years|AS 15|Accounting Standard|section 40A|40A\(7\)/i);
    assert.doesNotMatch(code(source), /_paise\s*[-+*/]/);
  }
  for (const typed of ["figure", "fund"]) assert.ok(panel.includes(`paiseFromRupeeInput(${typed})`), typed);
});

test("payroll's figure is offered only to someone who may read payroll, and is recorded only once it has been seen", () => {
  assert.match(panel, /filter\(\(k\) => k !== "formula" \|\| maySeePay\)/);
  assert.match(panel, /disabled=\{busy \|\| basis === "" \|\| \(basis === "formula" && !working\)\}/);
});

test("a year that still asks is red, and the notice is silent where nothing is asked", () => {
  assert.match(panel, /const asks = at\?\.state === "open" \|\| at\?\.state === "prepared";/);
  assert.match(panel, /<Callout tone=\{asks \? "problem" : "note"\}>\{at\.said\}<\/Callout>/);
  assert.match(notice, /res\.data\?\.state === "open" \|\| res\.data\?\.state === "prepared"/);
  assert.match(notice, /if \(!said\) return null;/);
});
