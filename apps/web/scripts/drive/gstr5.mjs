/**
 * A non-resident taxable person's month (FORM GSTR-5, POST-A-966), as the server answers: what its own scenarios and its date box's row both open. The figures are the ones
 * `apps/api/tests/_gstr5_books.py` works for a busy September.
 */
import { ok } from "./stub.mjs";
import { CLIENT_ID } from "./fixtures.mjs";

export const VISITOR = "27AAAAA0000A1Z2";
export const MONTH = /\/api\/gstr5\?client_id=/;
const taxed = (rate, taxable, igst = 0, half = 0) => ({ rate, taxable_paise: taxable, igst_paise: igst, cgst_paise: half, sgst_paise: half, cess_paise: 0 });
const pays = (head, name, payable, credit = 0) => ({ head, name, payable_paise: payable, igst_credit_paise: credit, cess_credit_paise: 0, cash_paise: payable - credit });
const none = { igst_paise: 0, cess_paise: 0 };

const NAMED = { "082026": ["August 2026", "2026-08-31", "2026-09-13"], "092026": ["September 2026", "2026-09-30", "2026-10-13"], "102026": ["October 2026", "2026-10-31", "2026-11-13"] };

/** A month nothing was sold or imported in. */
export const month = (period, more = {}) => ({ gstin: VISITOR, period, month: NAMED[period][0], first_day: `2026-${period.slice(0, 2)}-01`, last_day: NAMED[period][1], due_on: NAMED[period][2], registered_from: "2026-08-20",
  registered_to: null, not_recorded_before: [], filed: null, table_3: [], table_5: [], table_6: [], table_7a: [], table_7b: [], table_8a: [], table_8b: [], table_8c: [], table_9: [], table_10: { a: [], c: [] },
  table_11: [pays("igst_paise", "Integrated tax", 0), pays("cgst_paise", "Central tax", 0), pays("sgst_paise", "State or UT tax", 0), pays("cess_paise", "Cess", 0)], opening_credit: { ...none, month_name: null },
  credit_of_month: none, credit_left: none, no_table_for: [], carry_forward: [], needs_decision: [], to_put_right: [], notes: [], late: null, ...more });

export const BUSY = {
  table_3: [{ number: "7654321", dated: "2026-09-05", port_code: "INNSA1", assessable_paise: 8_00_000_00, value_paise: 10_47_840_00,
    rows: [{ rate: 18, taxable_paise: 8_88_000_00, igst_paise: 1_59_840_00, cess_paise: 0, itc_igst_paise: 1_59_840_00, itc_cess_paise: 0 }] }],
  table_5: [{ gstin: "29DDDDD3333D1ZP", number: "S-1", dated: "2026-09-15", value_paise: 11_80_000_00, place_of_supply: "29 Karnataka", rows: [taxed(18, 10_00_000_00, 1_80_000_00)] }],
  table_7a: [{ place_of_supply: "27 Maharashtra", ...taxed(18, 40_000_00, 0, 3_600_00) }],
  table_8b: [{ kind: "Credit note", gstin: "29DDDDD3333D1ZP", number: "CN-1", dated: "2026-09-25", value_paise: 1_18_000_00, place_of_supply: "29 Karnataka", original_number: "S-1", original_dated: "2026-09-15",
    rows: [taxed(18, 1_00_000_00, 18_000_00)] }],
  table_10: { a: [taxed(18, 9_40_000_00, 1_62_000_00, 3_600_00)], c: [] },
  table_11: [pays("igst_paise", "Integrated tax", 1_62_000_00, 1_59_840_00), pays("cgst_paise", "Central tax", 3_600_00), pays("sgst_paise", "State or UT tax", 3_600_00), pays("cess_paise", "Cess", 0)],
  credit_of_month: { igst_paise: 1_59_840_00, cess_paise: 0 },
};

/** The panel, reading `answer(period, howManyTimesRead)` for whichever month it asks for. `registration` is how the client's row differs. */
export async function atTheReturn(env, answer, registration = {}) {
  const { page, stub } = env;
  const flags = { files_gstr1_and_3b: false, files_cmp08: false, files_gstr8: false, files_gstr6: false, files_gstr7: false, files_gstr5: true, files_gstr4_annual: false, other_return_form: "GSTR-5" };
  stub.route({ method: "GET", re: /client-gst-registrations\/kinds$/, reply: () => ok({ composition_categories: [], filing_frequencies: ["monthly", "quarterly"], composition_rates_verified: false,
    registration_types: [{ value: "regular", ...flags, files_gstr1_and_3b: true, files_gstr5: false, other_return_form: null }, { value: "non_resident_taxable_person", ...flags }] }) });
  stub.route({ method: "GET", re: /client-gst-registrations\/turnover\?/, reply: () => ok({ client_id: CLIENT_ID, governing_financial_year: "2025-26", governing_turnover_paise: null, note: "Not recorded.", years: [] }) });
  stub.route({ method: "GET", re: /client-gst-registrations\?/, reply: () => ok([{ id: null, gstin: VISITOR, state_code: "27", registration_type: "non_resident_taxable_person", filing_frequency: "monthly", is_primary: true,
    trade_name: null, effective_from: "2026-08-20", effective_to: null, label: VISITOR, composition_category: null, ...flags, ...registration }]) });
  const reads = [];
  stub.route({ method: "GET", re: MONTH, reply: (req) => { const p = new URL(req.url, "http://stub").searchParams.get("period"); reads.push(p); return ok(answer(p, reads.length)); } });
  await page.goto(env.at("/compliance/gst/?tab=registrations"), { waitUntil: "networkidle" });
  const panel = page.getByRole("region", { name: `GSTR-5 of ${VISITOR}` });
  await panel.waitFor();
  return { panel, reads };
}

/** Opens the panel at the day it was filed, with its number already typed. */
export async function openVisitorsFiling(env) {
  const { panel } = await atTheReturn(env, (p) => month(p, BUSY));
  env.stub.route({ method: "POST", re: /\/api\/gstr5\/filed$/, reply: () => ok({ month: "September 2026", filed_on: "2026-10-07", arn: "AA270926000001X" }) });
  await panel.getByLabel("ARN", { exact: true }).fill("AA270926000001X");
}
