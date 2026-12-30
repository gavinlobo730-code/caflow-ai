/** GST deducted at source: a client that deducts it from its suppliers (FORM GSTR-7) and one its customers deduct it from (POST-B-102). Every figure and sentence is the server's
 *  (`services/gst_tds_service.py`, `services/gst_tds_credit_service.py`). */
import { request, type ApiResp } from "./index";
import type { Body } from "@/lib/api/contract";

export interface TaxHeads { igst_paise: number; cgst_paise: number; sgst_paise: number }
export type DeductsOn = "every_supply" | "metal_scrap";
export interface BillToLookAt {
  id: string; vendor_id: string; number: string; dated: string; supplier: string; supplier_gstin: string; value_paise: number; liable_paise: number; left_paise: number; inter_state: boolean; tax: TaxHeads;
  over_the_limit: boolean; in_part: boolean; unsure: boolean; note: string | null;
}
export interface NotDueBill { bill_id: string; number: string; dated: string; supplier: string; reason: string; words: string; note: string | null }
export interface Deduction extends TaxHeads {
  id: string; voucher_no: string; on: string; supplier: string; gstin: string; number: string; dated: string; liable_paise: number; tax_paise: number; amendment: boolean; bill_id: string | null;
  journal_entry_id: string | null;
}
/** A row of the return. `number`, `dated` and `value_paise` are there from September 2025, when the portal began to take invoice by invoice. */
export interface Gstr7Row extends TaxHeads {
  ids: string[]; month: string; vendor_id: string; gstin: string; name: string; liable_paise: number; tax_paise: number; number?: string; dated?: string; value_paise?: number;
}
export interface Gstr7Amended extends Gstr7Row { by_invoice: boolean; was: Gstr7Row }
export interface Correctable extends Gstr7Row { month_named: string; bill_id: string | null; inter_state: boolean; by_invoice: boolean }
export interface Gstr7 extends TaxHeads {
  by_invoice: boolean; table_3: Gstr7Row[]; table_4: Gstr7Amended[]; liable_paise: number; tax_paise: number; added_paise: number; lowered_paise: number; refusals: string[];
  late: { days: number; interest_paise: number; fee_paise: number | null; said: string[]; on: string } | null;
}
export interface Gstr7Month {
  gstin: string; state: string; period: string; month: string; first_day: string; last_day: string; due_on: string; deducts_on: DeductsOn | null; deducts_from: string;
  choices: { value: DeductsOn; label: string }[]; reasons: { value: Body<"POST /api/gst-tds/not-due">["reason"]; label: string }[]; limit_paise: number; filed: { filed_on: string; arn: string | null } | null; owed_though_nil: boolean;
  bills: BillToLookAt[]; bills_in_all: number; no_code: BillToLookAt[]; no_code_in_all: number; no_gstin: number; not_due: NotDueBill[]; deductions: Deduction[]; return: Gstr7; correctable: Correctable[]; /** Earlier months tax was deducted in whose return is not recorded as filed. */ not_filed_before: string[];
}
export interface Deducted { id: string; voucher_no: string; on: string; supplier: string; number: string; tax_paise: number }
export interface TaxTaken extends TaxHeads {
  id: string; voucher_no: string; gstin: string; kind: "tds" | "tcs"; customer: string; invoice_no: string | null; taken_by_gstin: string | null; taken_on: string; liable_paise: number; tax_paise: number;
  accepted_on: string | null; journal_entry_id: string | null;
}
export interface TaxTakenList { rows: TaxTaken[]; accepted_paise: number; waiting_paise: number }
export interface Gstr7Filed { month: string; filed_on: string; arn: string; obligation?: { closed: boolean; message: string } }

const of = (clientId: string) => `client_id=${encodeURIComponent(clientId)}`;

export const gstTdsApi = {
  month: (clientId: string, gstin: string, period: string) =>
    request<ApiResp<Gstr7Month>>(`/api/gst-tds/month?${of(clientId)}&gstin=${encodeURIComponent(gstin)}&period=${encodeURIComponent(period)}`),
  /** Where a ledger entry's deduction is: the registration and month it was made in, or that a customer made it. */
  entry: (clientId: string, id: string) =>
    request<ApiResp<{ kind: "deduction" | "credit"; gstin: string; period: string | null }>>(`/api/gst-tds/entries/${encodeURIComponent(id)}?${of(clientId)}`),
  deductsOn: (body: Body<"POST /api/gst-tds/deducts-on">) => request<ApiResp<{ deducts_on: DeductsOn }>>("/api/gst-tds/deducts-on", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst-tds/deducts-on">) }),
  fromBill: (body: Body<"POST /api/gst-tds/deductions/bill">) => request<ApiResp<Deducted>>("/api/gst-tds/deductions/bill", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst-tds/deductions/bill">) }),
  fromDocument: (body: Body<"POST /api/gst-tds/deductions/document">) => request<ApiResp<Deducted>>("/api/gst-tds/deductions/document", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst-tds/deductions/document">) }),
  correct: (body: Body<"POST /api/gst-tds/deductions/correct">) => request<ApiResp<Deducted>>("/api/gst-tds/deductions/correct", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst-tds/deductions/correct">) }),
  takeBack: (clientId: string, id: string) =>
    request<ApiResp<{ voucher_no: string }>>(`/api/gst-tds/deductions/${encodeURIComponent(id)}/take-back?${of(clientId)}`, { method: "POST" }),
  notDue: (body: Body<"POST /api/gst-tds/not-due">) => request<ApiResp<{ bills: string[] }>>("/api/gst-tds/not-due", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst-tds/not-due">) }),
  askAgain: (clientId: string, billId: string) =>
    request<ApiResp<{ bill_id: string }>>("/api/gst-tds/not-due/ask-again", { method: "POST", body: JSON.stringify({ client_id: clientId, purchase_bill_id: billId } satisfies Body<"POST /api/gst-tds/not-due/ask-again">) }),
  filed: (body: Body<"POST /api/gst-tds/filed">) => request<ApiResp<Gstr7Filed>>("/api/gst-tds/filed", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst-tds/filed">) }),
  takeBackFiled: (body: Body<"POST /api/gst-tds/filed/take-back">) => request<ApiResp<{ month: string }>>("/api/gst-tds/filed/take-back", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst-tds/filed/take-back">) }),
  taken: (clientId: string) => request<ApiResp<TaxTakenList>>(`/api/gst-tds/credits?${of(clientId)}`),
  recordTaken: (body: Body<"POST /api/gst-tds/credits">) => request<ApiResp<{ voucher_no: string; customer: string }>>("/api/gst-tds/credits", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gst-tds/credits">) }),
  accepted: (clientId: string, id: string, on: string | null) =>
    request<ApiResp<{ voucher_no: string }>>(`/api/gst-tds/credits/${encodeURIComponent(id)}/accepted`, { method: "POST", body: JSON.stringify({ client_id: clientId, accepted_on: on } satisfies Body<"POST /api/gst-tds/credits/{credit_id}/accepted">) }),
  takeBackTaken: (clientId: string, id: string) =>
    request<ApiResp<{ voucher_no: string }>>(`/api/gst-tds/credits/${encodeURIComponent(id)}/take-back?${of(clientId)}`, { method: "POST" }),
};
