/**
 * A client that deducts GST from its suppliers, and one its customers deduct it from (POST-B-102), as the server answers: what their own scenarios and their date boxes' rows both open.
 */
import { ok } from "./stub.mjs";
import { CLIENT_ID, CUSTOMER, VENDOR } from "./fixtures.mjs";
import { pick } from "./kit.mjs";

export const MH = "27AAAAA0000A1Z2";
export const DEDUCTOR = "27AAAAA0000A1DB";
export const MONTH = /\/api\/gst-tds\/month\?client_id=/;
export const heads = (igst = 0, half = 0) => ({ igst_paise: igst, cgst_paise: half, sgst_paise: half });
const LAKH = 1_00_000_00;

export const bill = (id, number, more = {}) => ({ id, vendor_id: VENDOR.id, number, dated: "2026-09-10", supplier: "Bharat Scrap", supplier_gstin: "27CCCCC2222C1Z8", value_paise: 4_72_000_00, liable_paise: 4 * LAKH,
  left_paise: 4 * LAKH, inter_state: false, tax: heads(0, 4_000_00), over_the_limit: true, in_part: false, unsure: false, note: null, ...more });
export const made = (more = {}) => ({ id: "d-1", voucher_no: "GTD/26-27/0001", on: "2026-09-12", supplier: "Bharat Scrap", gstin: "27CCCCC2222C1Z8", number: "SC/1", dated: "2026-09-10", liable_paise: 4 * LAKH,
  ...heads(0, 4_000_00), tax_paise: 8_000_00, amendment: false, bill_id: "b-1", journal_entry_id: "j-1", ...more });
export const row = (more = {}) => ({ ids: ["d-1"], month: "2026-09", vendor_id: VENDOR.id, gstin: "27CCCCC2222C1Z8", name: "Bharat Scrap", liable_paise: 4 * LAKH, ...heads(0, 4_000_00), tax_paise: 8_000_00,
  number: "SC/1", dated: "2026-09-10", value_paise: 4_72_000_00, ...more });
export const NOTHING = { by_invoice: true, table_3: [], table_4: [], liable_paise: 0, ...heads(), tax_paise: 0, added_paise: 0, lowered_paise: 0, refusals: [], late: null };
export const ONE_ROW = { ...NOTHING, table_3: [row()], liable_paise: 4 * LAKH, ...heads(0, 4_000_00), tax_paise: 8_000_00 };

const NAMED = { "082026": ["August 2026", "2026-08-31", "2026-09-10"], "092026": ["September 2026", "2026-09-30", "2026-10-10"], "102026": ["October 2026", "2026-10-31", "2026-11-10"] };
export const month = (period, more = {}) => ({ gstin: DEDUCTOR, state: "Maharashtra", period, month: NAMED[period][0], first_day: `2026-${period.slice(0, 2)}-01`, last_day: NAMED[period][1], due_on: NAMED[period][2],
  deducts_on: "metal_scrap", deducts_from: "2024-10-10", choices: [{ value: "every_supply", label: "A Government department or other body the Government named: from every taxable supply" },
    { value: "metal_scrap", label: "A business that buys metal scrap from registered suppliers: from the scrap alone" }],
  reasons: [{ value: "contract_within_the_limit", label: "What the contract covers that bears GST is not above ₹2,50,000, without the tax" }, { value: "other", label: "Another reason, said in the note" }],
  limit_paise: 2_50_000_00, filed: null, owed_though_nil: true, bills: [], bills_in_all: (more.bills ?? []).length, no_code: [], no_code_in_all: (more.no_code ?? []).length, no_gstin: 0, not_due: [], deductions: [],
  return: NOTHING, correctable: [], not_filed_before: [], ...more });

const registration = (gstin, type) => ({ id: gstin === MH ? null : gstin, gstin, state_code: "27", registration_type: type, filing_frequency: "monthly", is_primary: gstin === MH, trade_name: null, effective_from: null,
  effective_to: null, label: gstin, files_gstr1_and_3b: type === "regular", files_cmp08: false, files_gstr8: false, files_gstr6: false, files_gstr7: type === "tds_deductor", files_gstr4_annual: false,
  composition_category: null, other_return_form: type === "regular" ? null : "GSTR-7" });

export function registrationsOf(stub, held = [registration(MH, "regular"), registration(DEDUCTOR, "tds_deductor")]) {
  stub.route({ method: "GET", re: /client-gst-registrations\/kinds$/, reply: () => ok({ composition_categories: [], filing_frequencies: ["monthly", "quarterly"], composition_rates_verified: false,
    registration_types: [["regular", null], ["tds_deductor", "GSTR-7"]].map(([value, form]) => ({ value, files_gstr1_and_3b: value === "regular", files_cmp08: false, files_gstr8: false, files_gstr6: false,
      files_gstr7: value !== "regular", files_gstr4_annual: false, other_return_form: form })) }) });
  stub.route({ method: "GET", re: /client-gst-registrations\/turnover\?/, reply: () => ok({ client_id: CLIENT_ID, governing_financial_year: "2025-26", governing_turnover_paise: null, note: "Not recorded.", years: [] }) });
  stub.route({ method: "GET", re: /client-gst-registrations\?/, reply: () => ok(held) });
}

export function partiesOf(stub) {
  stub.route({ method: "GET", re: /\/api\/accounting\/journal-parties\?/, reply: (req) => { const vendor = /kind=vendor/.test(req.url); return ok({ accounts: { customer: "a", vendor: "b" }, parties: [vendor
    ? { id: VENDOR.id, name: "Bharat Scrap", gstin: "27CCCCC2222C1Z8" } : { id: CUSTOMER.id, name: "Public Works", gstin: null }] }); } });
  stub.route({ method: "GET", re: /\/api\/accounting\/journal-parties\/[^/]+\/open-documents\?/, reply: () => ok({ documents: [{ id: "i-7", number: "INV/7", date: "2026-09-05", outstanding_paise: 11_80_000_00 }],
    in_foreign_currency: 0, stopped_at: null }) });
}

/** The panel, reading `answer(period, howManyTimesRead)` for whichever month it asks for. */
export async function atTheMonth(env, answer, search = "?tab=registrations") {
  const { page, stub } = env;
  registrationsOf(stub);
  partiesOf(stub);
  const reads = [];
  stub.route({ method: "GET", re: MONTH, reply: (req) => { const p = new URL(req.url, "http://stub").searchParams.get("period"); reads.push(p); return ok(answer(p, reads.length)); } });
  await page.goto(env.at(`/compliance/gst/${search}`), { waitUntil: "networkidle" });
  const panel = page.getByRole("region", { name: `GSTR-7 of ${DEDUCTOR}` });
  await panel.waitFor();
  return { panel, reads };
}

export const TAKEN = { id: "c-1", voucher_no: "GTC/26-27/0001", gstin: MH, kind: "tds", customer: "Public Works", invoice_no: "INV/7", taken_by_gstin: null, taken_on: "2026-09-20", liable_paise: 10 * LAKH,
  ...heads(0, 10_000_00), tax_paise: 20_000_00, accepted_on: null, journal_entry_id: "j-9" };

/** The list of what customers deducted, opened, reading `answer(howManyTimesRead)`. */
export async function atTheCustomersTax(env, answer) {
  const { page, stub } = env;
  registrationsOf(stub, [registration(MH, "regular")]);
  partiesOf(stub);
  let n = 0;
  stub.route({ method: "GET", re: /\/api\/gst-tds\/credits\?client_id=/, reply: () => { n += 1; return ok(answer(n)); } });
  await page.goto(env.at("/compliance/gst/?tab=registrations"), { waitUntil: "networkidle" });
  const part = page.getByRole("region", { name: "Tax customers deducted" });
  await part.getByRole("button", { name: "GST customers deducted from this client" }).click();
  return part;
}

/** Fills everything a typed document's save needs but its two dates. */
async function document(page, form) {
  await pick(page, form.getByLabel("Supplier", { exact: true }), "Bharat Scrap");
  await form.getByLabel("Document number").fill("ADV/1");
  await form.getByLabel("Value with tax (₹)").fill("2,36,000");
  await form.getByLabel("Amount tax is deducted from, without tax (₹)").fill("2,00,000");
}

/** Opens the panel at the box whose date is under test, with everything else its save needs already answered. */
export function openDeducted(which) {
  return async (env) => {
    const { page, stub } = env;
    if (which === "taken" || which === "accepted") {
      const part = await atTheCustomersTax(env, () => ({ rows: which === "accepted" ? [TAKEN] : [], accepted_paise: 0, waiting_paise: which === "accepted" ? 20_000_00 : 0 }));
      stub.route({ method: "POST", re: /\/api\/gst-tds\/credits/, reply: () => ok({ id: "c-1", voucher_no: "GTC/26-27/0001", customer: "Public Works", tax_paise: 20_000_00 }) });
      if (which === "accepted") { await part.getByRole("button", { name: "Record the day GTC/26-27/0001 was accepted" }).click(); return; }
      await part.getByRole("button", { name: "Record one" }).click();
      const form = part.getByRole("group", { name: "Tax a customer deducted" });
      await pick(page, form.getByLabel("Customer", { exact: true }), "Public Works");
      await form.getByLabel("Amount it was taken from, without tax (₹)").fill("10,00,000");
      await form.getByLabel("Central tax (₹)").fill("10,000");
      await form.getByLabel("State or UT tax (₹)").fill("10,000");
      return;
    }
    const { panel } = await atTheMonth(env, (p) => month(p, which === "bill" ? { bills: [bill("b-1", "SC/1")] } : which === "correct" ? { correctable: [{ ...row({ month: "2026-08" }), month_named: "August 2026",
      bill_id: "b-1", inter_state: false, by_invoice: true }] } : { deductions: [made()], return: ONE_ROW }));
    stub.route({ method: "POST", re: /\/api\/gst-tds\/(deductions\/(bill|document|correct)|filed)$/, reply: () => ok({ id: "d-1", voucher_no: "GTD/26-27/0001", on: "2026-09-12", supplier: "Bharat Scrap", number: "SC/1",
      tax_paise: 8_000_00, month: "September 2026", filed_on: "2026-10-07", arn: "A" }) });
    if (which === "bill") {
      await panel.getByLabel("Choose SC/1 of Bharat Scrap").check();
      await panel.getByRole("button", { name: "Deduct the tax" }).click();
    }
    if (which === "typed") {
      await panel.getByRole("button", { name: "Deduct from an advance or an older bill" }).click();
      await document(page, panel.getByRole("group", { name: "A document not in the books" }));
    }
    if (which === "correct") {
      await panel.getByRole("button", { name: "Correct a row of an earlier return" }).click();
      await panel.getByRole("button", { name: "Correct Bharat Scrap, August 2026" }).click();
    }
    if (which === "filed") await panel.getByLabel("ARN", { exact: true }).fill("AA270926000001X");
  };
}
