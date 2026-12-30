/** An Input Service Distributor's month and FORM GSTR-6 (POST-B-102). Every figure and sentence is the server's (`services/isd_service.py`, `services/isd_records_service.py`). */
import { downloadFile, request, type ApiResp } from "./index";
import type { Body } from "@/lib/api/contract";

export interface Heads { igst_paise: number; cgst_paise: number; sgst_paise: number; cess_paise: number }
export type SourceKind = "bill" | "transfer" | "price_increase" | "purchase_return" | "transfer_back" | "cancelled_bill";
export interface RecordedYear { financial_year: string; turnover_paise: number | null; quarters: (number | null)[] }
export interface IsdRecipient {
  key: string; name: string; place: string | null; state_code: string; registered: boolean; in_sez: boolean; operating: boolean; this_year: string;
  year_before: { financial_year: string; turnover_paise: number | null };
  quarters: { called: string; financial_year: string; quarter: number; turnover_paise: number | null }[]; years: RecordedYear[];
}
export interface IsdShare { recipient: string; name: string; eligible: Heads; ineligible: Heads; turnover_paise: number | null; turnover_total_paise: number | null; turnover_of: string | null }
export interface IsdLine {
  kind: SourceKind; id: string; number: string; dated: string; supplier: string; supplier_gstin: string; taxable_paise: number; eligible: Heads; ineligible: Heads;
  state: "ready" | "waiting" | "distributed"; why: string | null; caution: string | null; earlier: boolean; takes_away: boolean; follows_its_bill: boolean; used_by: string[] | null; shares: IsdShare[];
}
export interface IsdPaper {
  id: string; document_no: string; document_date: string; kind: "invoice" | "credit_note"; form_table: string; recipient: string; name: string; eligible: Heads; ineligible: Heads;
  against_no: string | null; against_date: string | null;
}
export interface ToPass {
  source_kind: "bill" | "purchase_return"; source_id: string; number: string; dated: string; supplier: string; supplier_gstin: string; from_gstin: string; taxable_paise: number;
  credit_paise: number; adds_up: boolean;
}
export interface Received extends Heads { supplier_gstin: string; supplier: string; number: string; dated: string; value_paise: number; taxable_paise: number; note?: string; why?: string }
export interface Given extends Heads { recipient: string; name: string; credit_note_no: string | null; credit_note_date: string | null; invoice_no: string | null; invoice_date: string | null }
export interface Gstr6 {
  gstin: string; table_3: Received[]; table_4: { total: Heads; eligible: Heads; ineligible: Heads }; table_5a: Given[]; table_5b: Given[]; table_6a: Received[]; table_6b: Received[];
  table_8a: Given[]; table_8b: Given[]; table_9a: Given[]; table_9b: Given[]; distributed: Heads; agrees: boolean; difference_paise: number; notes: string[];
}
export interface IsdMonth {
  gstin: string; state: string; period: string; month: string; first_day: string; last_day: string; filed: { filed_on: string; arn: string | null } | null; recipients: IsdRecipient[]; lines: IsdLine[];
  not_shared: { id: string; number: string; dated: string; supplier: string; why: string }[]; to_issue: Omit<IsdPaper, "id" | "document_no" | "document_date" | "against_no" | "against_date">[];
  documents: IsdPaper[]; return: Gstr6; to_pass: ToPass[]; old_books_note?: string | null;
}
export interface ReceivedDocument {
  id: string; document_no: string; document_date: string; kind: "invoice" | "credit_note"; isd_gstin: string; typed: boolean; taken_in: string | null; eligible_paise: number; ineligible_paise: number;
  eligible: Heads; ineligible: Heads;
}
export interface PutRight { first_distributed_in: string; take_back: IsdShare[]; give: IsdShare[]; documents?: { id: string; document_no: string }[] }
export interface FiledAnswer { month: string; too_late_for: string | null; obligation?: { closed: boolean; message: string } }

const of = (clientId: string) => `client_id=${encodeURIComponent(clientId)}`;

export const isdApi = {
  month: (clientId: string, gstin: string, period: string) =>
    request<ApiResp<IsdMonth>>(`/api/isd/month?${of(clientId)}&gstin=${encodeURIComponent(gstin)}&period=${encodeURIComponent(period)}`),
  /** The distributor and month a ledger entry's run belongs to. */
  run: (clientId: string, id: string) => request<ApiResp<{ gstin: string; period: string }>>(`/api/isd/runs/${encodeURIComponent(id)}?${of(clientId)}`),
  recordYear: (body: Body<"POST /api/isd/recipient-year">) => request<ApiResp<{ recipient: string }>>("/api/isd/recipient-year", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/isd/recipient-year">) }),
  removePlace: (clientId: string, stateCode: string) =>
    request<ApiResp<{ recipient: string }>>("/api/isd/recipient/remove", { method: "POST", body: JSON.stringify({ client_id: clientId, state_code: stateCode } satisfies Body<"POST /api/isd/recipient/remove">) }),
  usedBy: (body: Body<"POST /api/isd/used-by">) => request<ApiResp<{ source_id: string }>>("/api/isd/used-by", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/isd/used-by">) }),
  issue: (body: Body<"POST /api/isd/issue">) => request<ApiResp<{ documents: { document_no: string }[] }>>("/api/isd/issue", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/isd/issue">) }),
  takeBack: (body: Body<"POST /api/isd/take-back">) => request<ApiResp<{ documents: string[] }>>("/api/isd/take-back", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/isd/take-back">) }),
  putRight: (body: Body<"POST /api/isd/put-right">) => request<ApiResp<PutRight>>("/api/isd/put-right", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/isd/put-right">) }),
  pass: (body: Body<"POST /api/isd/transfers">) => request<ApiResp<{ id: string; document_no: string }>>("/api/isd/transfers", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/isd/transfers">) }),
  takeBackPassed: (clientId: string, id: string) =>
    request<ApiResp<{ document_no: string }>>(`/api/isd/transfers/${encodeURIComponent(id)}/take-back?${of(clientId)}`, { method: "POST" }),
  received: (clientId: string, gstin: string) => request<ApiResp<{ gstin: string; documents: ReceivedDocument[] }>>(`/api/isd/received?${of(clientId)}&gstin=${encodeURIComponent(gstin)}`),
  recordReceived: (body: Body<"POST /api/isd/received">) => request<ApiResp<{ document_no: string }>>("/api/isd/received", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/isd/received">) }),
  takeBackReceived: (clientId: string, id: string) =>
    request<ApiResp<{ document_no: string }>>(`/api/isd/received/${encodeURIComponent(id)}/take-back?${of(clientId)}`, { method: "POST" }),
  filed: (body: Body<"POST /api/isd/filed">) => request<ApiResp<FiledAnswer>>("/api/isd/filed", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/isd/filed">) }),
  takeBackFiled: (body: Body<"POST /api/isd/filed/take-back">) => request<ApiResp<{ month: string }>>("/api/isd/filed/take-back", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/isd/filed/take-back">) }),
  documentPdf: (clientId: string, id: string, number: string) => downloadFile(`/api/isd/documents/${encodeURIComponent(id)}/pdf?${of(clientId)}`, `${number.replace(/\//g, "-")}.pdf`),
  passedPdf: (clientId: string, id: string, number: string) => downloadFile(`/api/isd/transfers/${encodeURIComponent(id)}/pdf?${of(clientId)}`, `${number.replace(/\//g, "-")}.pdf`),
};
