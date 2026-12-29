/**
 * A client with an Input Service Distributor (POST-B-102), as the server answers: what the distributor's own scenarios and its date boxes' rows both open.
 */
import { ok } from "./stub.mjs";
import { CLIENT_ID } from "./fixtures.mjs";

export const ISD = "27AAAAA0000A2Z1";
export const MH = "27AAAAA0000A1Z2";
export const KA = "29AAAAA0000A1ZY";
export const MONTH = /\/api\/isd\/month\?client_id=/;
export const heads = (igst = 0, cgst = 0, sgst = 0, cess = 0) => ({ igst_paise: igst, cgst_paise: cgst, sgst_paise: sgst, cess_paise: cess });

export const office = (key, name, state, turnover, more = {}) => ({ key, name, place: null, state_code: state, registered: true, in_sez: false, operating: true, this_year: "2026-27",
  year_before: { financial_year: "2025-26", turnover_paise: turnover }, quarters: [], years: turnover === null ? [] : [{ financial_year: "2025-26", turnover_paise: turnover, quarters: [null, null, null, null] }], ...more });
export const share = (o, eligible, more = {}) => ({ recipient: o.key, name: o.name, eligible, ineligible: heads(), turnover_paise: 1, turnover_total_paise: 2, turnover_of: "2025-26", ...more });
export const line = (id, number, more = {}) => ({ kind: "bill", id, number, dated: "2026-09-12", supplier: "Audit & Co", supplier_gstin: "27BBBBB1111B1ZN", taxable_paise: 60_000_00, eligible: heads(0, 5_400_00, 5_400_00),
  ineligible: heads(), state: "ready", why: null, caution: null, earlier: false, takes_away: false, follows_its_bill: false, used_by: [], shares: [], ...more });

export const HEAD_OFFICE = office(MH, "Maharashtra", "27", 90_00_000_00);
export const BENGALURU = office(KA, "Karnataka", "29", 30_00_000_00, { years: [{ financial_year: "2025-26", turnover_paise: 30_00_000_00, quarters: [null, 10_00_000_00, null, null] }] });
export const NO_RETURN = { gstin: ISD, table_3: [], table_4: { total: heads(), eligible: heads(), ineligible: heads() }, table_5a: [], table_5b: [], table_6a: [], table_6b: [], table_8a: [], table_8b: [],
  table_9a: [], table_9b: [], distributed: heads(), totals: {}, agrees: true, difference_paise: 0, notes: [] };
export const PAPER = { id: "d-1", document_no: "ISD/26-27/0001", document_date: "2026-09-30", kind: "invoice", form_table: "5", recipient: KA, name: "Karnataka", eligible: heads(2_700_00), ineligible: heads(),
  against_no: null, against_date: null };
export const TO_PASS = { source_kind: "bill", source_id: "rc-1", number: "ADV/4", dated: "2026-09-05", supplier: "Advocate Rao", supplier_gstin: "", from_gstin: MH, taxable_paise: 50_000_00, credit_paise: 9_000_00,
  credit: heads(0, 4_500_00, 4_500_00), items: [], adds_up: true };

const NAMED = { "082026": ["August 2026", "2026-08-31"], "092026": ["September 2026", "2026-09-30"], "102026": ["October 2026", "2026-10-31"] };
export const month = (period, more = {}) => ({ gstin: ISD, state_code: "27", state: "Maharashtra", period, month: NAMED[period][0], first_day: `2026-${period.slice(0, 2)}-01`, last_day: NAMED[period][1], filed: null,
  recipients: [HEAD_OFFICE, BENGALURU], lines: [], not_shared: [], to_issue: [], documents: [], return: NO_RETURN, left_out: 0, to_pass: [], old_books_note: null, ...more });

const registration = (gstin, state, type, more) => ({ id: gstin === MH ? null : gstin, gstin, state_code: state, registration_type: type, filing_frequency: "monthly", is_primary: gstin === MH, trade_name: null,
  effective_from: null, effective_to: null, label: gstin, files_gstr1_and_3b: type === "regular", files_cmp08: false, files_gstr8: false, files_gstr6: type === "input_service_distributor", files_gstr4_annual: false,
  composition_category: null, other_return_form: type === "regular" ? null : "GSTR-6", ...more });
export const HELD = [registration(MH, "27", "regular"), registration(ISD, "27", "input_service_distributor", { trade_name: "Head office ISD" }), registration(KA, "29", "regular", { trade_name: "Bengaluru" })];

export function registrationsOf(stub) {
  stub.route({ method: "GET", re: /client-gst-registrations\/kinds$/, reply: () => ok({ composition_categories: [], filing_frequencies: ["monthly", "quarterly"], composition_rates_verified: false,
    registration_types: [["regular", null], ["input_service_distributor", "GSTR-6"]].map(([value, form]) => ({ value, files_gstr1_and_3b: value === "regular", files_cmp08: false, files_gstr8: false,
      files_gstr6: value !== "regular", files_gstr4_annual: false, other_return_form: form })) }) });
  stub.route({ method: "GET", re: /client-gst-registrations\/turnover\?/, reply: () => ok({ client_id: CLIENT_ID, governing_financial_year: "2025-26", governing_turnover_paise: null, note: "Not recorded.", years: [] }) });
  stub.route({ method: "GET", re: /client-gst-registrations\?/, reply: () => ok(HELD) });
}

/** The panel, reading `answer(period, howManyTimesRead)` for whichever month it asks for. */
export async function atTheMonth(env, answer, search = "?tab=registrations") {
  const { page, stub } = env;
  registrationsOf(stub);
  const reads = [];
  stub.route({ method: "GET", re: MONTH, reply: (req) => { const p = new URL(req.url, "http://stub").searchParams.get("period"); reads.push(p); return ok(answer(p, reads.length)); } });
  await page.goto(env.at(`/compliance/gst/${search}`), { waitUntil: "networkidle" });
  const panel = page.getByRole("region", { name: `GSTR-6 of ${ISD}` });
  await panel.waitFor();
  return { panel, reads };
}

/** Opens the panel at the box whose date is under test, with everything else its save needs already answered. */
export function openDistributor(which) {
  return async (env) => {
    const { page, stub } = env;
    const ready = { recipient: KA, name: "Karnataka", kind: "invoice", form_table: "5", eligible: heads(2_700_00), ineligible: heads() };
    const sent = line("b-1", "AC/77", { state: "distributed", used_by: [KA], shares: [share(BENGALURU, heads(10_800_00))] });
    const { panel } = await atTheMonth(env, (p) => month(p, which === "issue" ? { lines: [line("b-1", "AC/77")], to_issue: [ready] } : which === "pass" ? { to_pass: [TO_PASS] }
      : which === "right" ? { lines: [sent], documents: [PAPER], filed: { filed_on: "2026-10-07", arn: "AA1" } } : { documents: [PAPER] }));
    stub.route({ method: "POST", re: /\/api\/isd\/(issue|transfers|put-right|filed|received)$/, reply: (req) => ok(/put-right$/.test(req.url)
      ? { first_distributed_in: "September 2026", take_back: [share(BENGALURU, heads(10_800_00))], give: [share(HEAD_OFFICE, heads(0, 5_400_00, 5_400_00))], documents: [] }
      : { documents: [], id: "t-1", document_no: "HO/12", month: "September 2026", too_late_for: null }) });
    if (which === "right") {
      await panel.getByRole("button", { name: "It went to the wrong office" }).click();
      const form = panel.getByRole("group", { name: "Put AC/77 right" });
      await form.getByLabel("Maharashtra").check();
      await form.getByRole("button", { name: "See what changes" }).click();
      await form.getByRole("button", { name: "Issue the correction" }).waitFor();
      stub.forgetWrites();
    }
    if (which === "filed") await panel.getByLabel("ARN", { exact: true }).fill("AA270926000001X");
    if (which === "received") {
      stub.route({ method: "GET", re: /\/api\/isd\/received\?client_id=/, reply: () => ok({ gstin: MH, documents: [] }) });
      const part = page.getByRole("region", { name: "Credit from a distributor" });
      await part.getByRole("button", { name: "Credit from an Input Service Distributor" }).click();
      await part.getByRole("button", { name: "Record a document" }).click();
      const form = part.getByRole("group", { name: "A document from a distributor kept elsewhere" });
      await form.getByLabel("Distributor's GSTIN").fill("27AAAAA0000A3Z0");
      await form.getByLabel("Its number").fill("HO/12");
    }
  };
}
