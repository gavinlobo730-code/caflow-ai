import assert from "node:assert/strict";
import { test } from "node:test";
import { days, whyNotYet, type DisposalPreview } from "./disposal.ts";

const reading = (day_counted: boolean, n: number) => ({ day_counted, days: n, depreciation_paise: n, adjustment_paise: n, wdv_at_disposal: 0, gain_loss_paise: 0 });
const PREVIEW: DisposalPreview = {
  wdv_at_disposal: null, gain_loss_paise: null, tax_charged_paise: 0, depreciation_months_outstanding: [], blocked: null, section_18_6: null,
  month_of_sale: { month: "2026-10", days_in_month: 31, already_charged_paise: 0, choice_needed: true, note: "", readings: [reading(true, 12), reading(false, 11)] },
};

test("a disposal waits for the choice about the day of the sale, and not once it is made", () => {
  assert.match(whyNotYet(PREVIEW, null) ?? "", /whether the day of the sale is counted/);
  assert.equal(whyNotYet(PREVIEW, false), null);
  assert.equal(whyNotYet({ ...PREVIEW, month_of_sale: { ...PREVIEW.month_of_sale!, choice_needed: false } }, null), null);
  assert.equal(whyNotYet({ ...PREVIEW, month_of_sale: null }, null), null, "land has no days to charge");
});

test("the server's own refusal comes first, then the months still to post", () => {
  assert.equal(whyNotYet({ ...PREVIEW, blocked: "Reverse 2027-04 first.", depreciation_months_outstanding: ["2026-09"] }, null), "Reverse 2027-04 first.");
  assert.match(whyNotYet({ ...PREVIEW, depreciation_months_outstanding: ["2026-08", "2026-09"] }, true) ?? "", /2026-08, 2026-09 first/);
});

test("nothing is said to be in the way of a preview that has not been read", () => assert.equal(whyNotYet(null, null), null));
test("one day is a day", () => assert.deepEqual([days(1), days(0), days(12)], ["1 day", "0 days", "12 days"]));
