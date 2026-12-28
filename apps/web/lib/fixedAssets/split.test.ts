import assert from "node:assert/strict";
import { test } from "node:test";
import { readSplitPreview } from "./split.ts";

const row = { cost_paise: 1, accumulated_paise: 2, stands_at_paise: 3, useful_life_years: 8, wdv_rate_percent: null, month_charge_paise: 4 };
const answer = { first_month: "2026-12", asset_code: "FA-0009", asset: row, whole: row, part: { ...row, life_ends_on: "2028-03-31", rate_worked_out: true } };

test("a figure that did not arrive is not shown as nil: there is no preview to show", () => {
  assert.deepEqual(readSplitPreview(answer)?.part, { ...row, life_ends_on: "2028-03-31", rate_worked_out: true });
  assert.equal(readSplitPreview({ ...answer, whole: { ...row, stands_at_paise: undefined } }), null);
  assert.equal(readSplitPreview({ ...answer, part: row }), null);
  assert.equal(readSplitPreview(null), null);
});
