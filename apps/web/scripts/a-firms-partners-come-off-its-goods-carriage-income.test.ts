/** POST-A-863: the partners' boxes for a goods-carriage firm are read exactly, a blank is "not said", and only a firm is asked. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { partnerPaymentsBody, NEW_PARTNER } from "../lib/tax/partnerPayments.ts";

const page = readFileSync(join(import.meta.dirname, "../app/clients/[id]/tax/computation/page.tsx"), "utf8");

test("the boxes are read as amounts, and a blank rate or book profit is not a nil", () => {
  assert.deepEqual(partnerPaymentsBody([{ salary: "3,60,000", working: true, interest: "45,000", rate: "15" }], "-2,00,000"), {
    body: { partners: [{ remuneration_paise: 3_60_000_00, is_working_partner: true, interest_paise: 45_000_00, interest_rate_bps: 1500 }],
      book_profit_paise: -2_00_000_00 } });
  assert.deepEqual(partnerPaymentsBody([{ ...NEW_PARTNER, rate: "" }], " "), {
    body: { partners: [{ remuneration_paise: 0, is_working_partner: true, interest_paise: 0, interest_rate_bps: null }], book_profit_paise: null } });
});

test("a box nobody can read is named, with the partner it belongs to", () => {
  for (const [row, profit, said] of [
    [{ ...NEW_PARTNER, salary: "12abc" }, "", "Partner 1: the salary"], [{ ...NEW_PARTNER, interest: "-5" }, "", "Partner 1: the interest"],
    [{ ...NEW_PARTNER, rate: "0" }, "", "Partner 1: the rate"], [NEW_PARTNER, "x", "The book profit"]] as const) {
    const r = partnerPaymentsBody([row], profit);
    assert.ok("problem" in r && r.problem.startsWith(said), JSON.stringify(r));
  }
});

test("only a firm is asked, and what goes into the return is the figure after the partners", () => {
  assert.match(page, /presumptiveScheme === "44ae" && isFirm && \(\s*<PartnerPaymentsEditor/);
  assert.match(page, /partnerPaymentsBody\(isFirm \? presPartners : \[\], presBookProfit\)/);
  assert.match(page, /\? presResult\.business_income_paise \?\? presResult\.declared_income_paise\s*:/);
});
