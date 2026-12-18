/**
 * THE SECOND HALF OF §32(1)(iia) ADDITIONAL DEPRECIATION IS CARRIED TO THE NEXT YEAR (POST-A-114), driven in a browser against a stubbed
 * server. Income Tax > Depreciation (§32):
 *
 *   1. in a year under one Act, the screen says the allowance includes last year's carried balance and what is carried to next year, and
 *      the block row shows both;
 *   2. in tax year 2026-27, the first under the 2025 Act, a balance from FY 2025-26 is shown with both readings, the server's figure for
 *      each, and the allowance does not include it.
 *
 * No scenario has a date of its own, so none has a zone.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";
import { CLIENT_ID } from "../fixtures.mjs";

export const group = "third-proviso-balance";

const L = 100_000_00;
const BLOCK = (bf, cf) => ({ block_key: "Plant 15%", rate_percent: 15, opening_wdv_paise: 10 * L, additions_full_rate_paise: 0,
  additions_half_rate_paise: 10 * L, additions_not_put_to_use_paise: 0, deletions_paise: 0, wdv_before_depreciation_paise: 20 * L,
  depreciation_paise: 225_000_00, additional_depreciation_paise: 1 * L, additional_brought_forward_paise: bf,
  additional_carried_forward_paise: cf, closing_wdv_paise: 20 * L - 225_000_00 - 1 * L - bf, short_term_capital_gain_paise: 0,
  itr_schedule_row: "PlantMachinery.Rate15", itr_schedule_row_caption: "Plant and machinery at 15%", gaps: [] });
const ANSWER = (fy, { bf, transition }) => ({ financial_year: fy, period_start: "", period_end: "", blocks: [BLOCK(bf, 1 * L)],
  depreciation_paise: 225_000_00, additional_depreciation_paise: 1 * L, additional_brought_forward_paise: bf,
  additional_carried_forward_paise: 1 * L, additional_brought_forward_transition: transition,
  allowance_paise: 225_000_00 + 1 * L + bf, short_term_capital_gain_paise: 0, unclassified_assets: [], blocks_without_opening_wdv: [],
  additional_depreciation: { reaches_the_assessee: true, gaps: [], caveats: [], verified: true },
  statutory_gaps: transition ? [transition.sentence] : [], is_complete: !transition });
const SENTENCE = "The balance of §32(1)(iia) additional depreciation carried from 2025-26 under the third proviso to §32(1) of the 1961 "
  + "Act is not added to this tax year's allowance. The CA decides.";

async function open(env) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { income_tax: ["read", "compute"] } }) });
  stub.route({ method: "GET", re: /income-tax\/section-32\/itr-rows$/, reply: () => ok({ rows: [] }) });
  stub.route({ method: "GET", re: /income-tax\/section-32\?/, reply: (_req, _body, url) => {
    const fy = url.searchParams.get("fy");
    return ok(fy === "2026-27"
      ? ANSWER(fy, { bf: 0, transition: { from_financial_year: "2025-26", balance_paise: 1 * L, by_block: { "Plant 15%": 1 * L },
        sentence: SENTENCE, allowance_with_balance_paise: 225_000_00 + 2 * L } })
      : ANSWER(fy, { bf: 1 * L, transition: null }));
  } });
  await page.goto(`${env.base}/income-tax/section-32/?client_id=${CLIENT_ID}`, { waitUntil: "networkidle" });
}

export const scenarios = [
  {
    id: "a-year-under-one-act-takes-last-years-balance-and-says-what-it-carries",
    title: "§32: the allowance includes last year's carried balance, the next year's is named, and the block row shows both",
    async run(env) {
      const { page } = env;
      await open(env);
      await page.getByLabel("Financial year").selectOption("2025-26");
      await page.getByText("The allowance includes ₹1,00,000.00 of additional depreciation carried from last year", { exact: false }).waitFor();
      await page.getByText("₹1,00,000.00, the other half of this year's, is carried to next year.", { exact: false }).waitFor();
      await page.getByText("+ ₹1,00,000.00 carried from last year", { exact: true }).waitFor();
      await page.getByText("₹1,00,000.00 carried to next year", { exact: true }).waitFor();
      assert.equal(await page.getByText("not in the allowance", { exact: false }).count(), 0, "a crossover card in a year that has none");
    },
  },
  {
    id: "tax-year-2026-27-shows-the-balance-from-2025-26-both-ways",
    title: "§32: tax year 2026-27 shows the 2025-26 balance with both readings, the server's figure for each, and adds it to nothing",
    async run(env) {
      const { page } = env;
      await open(env);
      await page.getByLabel("Financial year").selectOption("2026-27");
      await page.getByText("Balance from FY 2025-26: ₹1,00,000.00, not in the allowance", { exact: false }).waitFor();
      await page.getByText("Without it: ₹3,25,000.00. With it: ₹4,25,000.00.", { exact: false }).waitFor();
      assert.ok(await page.getByText(SENTENCE).count() >= 1, "the server's sentence is not on the screen");
    },
  },
];
