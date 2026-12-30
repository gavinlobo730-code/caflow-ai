/** Expense claims and flexible benefits (POST-B-149): what a client's staff may claim for, the claims, and an employee's own page. Every figure and rule is the server's. */
import { getAuthToken } from "@/lib/invoices/shared";
import { jsonPlain } from "./failureSentence";
import { BASE_URL, errorMessage, request, type ApiResp } from "./index";
import { fetchUpload, type UploadProgress } from "./uploadWithProgress";
import type { Answer, Body } from "@/lib/api/contract";

export type TaxFree = "both" | "old" | "none";
export interface ClaimNature { key: ClaimKindInput["nature"]; label: string; tax_free: TaxFree; tax_words: string; pf_wages: boolean; esi_wages: boolean; rule: string; wages_rule: string }
export interface ClaimKindInput {
  name: string; nature: Answer<"POST /api/payroll/claims/kinds", "nature">; pf_wages: boolean; esi_wages: boolean; tax_free: TaxFree; is_flexible: boolean; needs_bill: boolean;
  month_limit_paise: number | null; year_limit_paise: number | null; is_active: boolean;
}
export interface ClaimKind extends ClaimKindInput { id: string }
export interface ClaimSetup { kinds: ClaimKind[]; natures: ClaimNature[]; tax_words: Record<TaxFree, string>; certificate: string; unclaimed: string }
/** What a form asks with: the parts of a kind both the practice and the employee are shown. */
export interface ClaimableKind { id: string; name: string; is_flexible: boolean; needs_bill: boolean; month_limit_paise: number | null; year_limit_paise: number | null; tax_words: string }

export interface ClaimRow {
  id: string; employee_id: string; name: string | null; kind_id: string; kind: string | null; is_work: boolean; spent_on: string; what: string; amount_paise: number;
  has_bill: boolean; bill_name: string | null; status: "asked" | "approved" | "refused" | "withdrawn" | "cancelled"; approved_paise: number | null; pay_month: string | null;
  pay_month_words: string | null; payment: "to_pay" | "paid" | "left_out" | null; decision_note: string | null; decided_by_name: string | null; asked_by_employee: boolean;
}
export interface FlexiblePlan {
  id: string; employee_id: string; name: string | null; financial_year: string; total_paise: number; choose_by: string | null; chosen: boolean;
  parts: { kind_id: string; kind: string | null; chosen_paise: number; claimed_paise: number }[]; waiting: number; approved_paise: number; left_paise: number;
  payout_month: string | null; payout_paise: number | null; payout_words: string | null; payment: "to_pay" | "paid" | "left_out" | null;
}
export interface ClaimYear { financial_year: string; claims: ClaimRow[]; plans: FlexiblePlan[] }
export interface MyClaims {
  financial_year: string; kinds: ClaimableKind[]; claims: ClaimRow[]; plan: FlexiblePlan | null; unclaimed: string; decides_for: number; waiting: ClaimRow[];
}
export interface ClaimDecision { approve: boolean; approved_paise: number | null; pay_month?: string | null; note: string | null }

const send = <T>(url: string, method: "POST" | "PUT", body: unknown) => request<ApiResp<T>>(url, { method, body: JSON.stringify(body) });
const ask = (params: Record<string, string>) => new URLSearchParams(params).toString();

/** A claim with its bill. Multipart, so it cannot go through `request`. */
async function sendClaim(url: string, form: FormData, onProgress?: (p: UploadProgress) => void): Promise<ApiResp<{ id: string }>> {
  const token = await getAuthToken();
  const res = await fetchUpload(url, { headers: token ? { Authorization: `Bearer ${token}` } : {}, body: form }, "write", onProgress);
  if (!res.ok) throw new Error(await errorMessage(res));
  return jsonPlain<ApiResp<{ id: string }>>(res, "write");
}

export const claimsApi = {
  setup: (clientId: string) => request<ApiResp<ClaimSetup>>(`/api/payroll/claims/setup?${ask({ client_id: clientId })}`),
  addKind: (clientId: string, body: ClaimKindInput) => send("/api/payroll/claims/kinds", "POST", { client_id: clientId, ...body } satisfies Body<"POST /api/payroll/claims/kinds">),
  changeKind: (clientId: string, kindId: string, body: ClaimKindInput) => send(`/api/payroll/claims/kinds/${kindId}`, "PUT", { client_id: clientId, ...body } satisfies Body<"PUT /api/payroll/claims/kinds/{kind_id}">),
  removeKind: (clientId: string, kindId: string) =>
    request<ApiResp<unknown>>(`/api/payroll/claims/kinds/${kindId}?${ask({ client_id: clientId })}`, { method: "DELETE" }),
  year: (clientId: string, fy: string) => request<ApiResp<ClaimYear>>(`/api/payroll/claims?${ask({ client_id: clientId, financial_year: fy })}`),
  record: (form: FormData, onProgress?: (p: UploadProgress) => void) => sendClaim(`${BASE_URL}/api/payroll/claims`, form, onProgress),
  decide: (clientId: string, claimId: string, body: ClaimDecision) => send(`/api/payroll/claims/${claimId}/decide`, "POST", { client_id: clientId, ...body } satisfies Body<"POST /api/payroll/claims/{claim_id}/decide">),
  cancel: (clientId: string, claimId: string, note: string) => send(`/api/payroll/claims/${claimId}/cancel`, "POST", { client_id: clientId, note } satisfies Body<"POST /api/payroll/claims/{claim_id}/cancel">),
  payIn: (clientId: string, claimId: string, month: string | null) => send(`/api/payroll/claims/${claimId}/month`, "POST", { client_id: clientId, pay_month: month } satisfies Body<"POST /api/payroll/claims/{claim_id}/month">),
  bill: (clientId: string, claimId: string) => request<ApiResp<{ download_url: string }>>(`/api/payroll/claims/${claimId}/bill?${ask({ client_id: clientId })}`),
  register: (clientId: string, fy: string) =>
    request<ApiResp<{ rows: number; file_name: string; csv: string }>>(`/api/payroll/claims/register?${ask({ client_id: clientId, financial_year: fy })}`),
  savePlan: (body: Body<"PUT /api/payroll/claims/flexible">) => send("/api/payroll/claims/flexible", "PUT", body satisfies Body<"PUT /api/payroll/claims/flexible">),
  payWhatIsLeft: (clientId: string, planId: string, month: string | null) =>
    send(`/api/payroll/claims/flexible/${planId}/pay-what-is-left`, "POST", { client_id: clientId, pay_month: month } satisfies Body<"POST /api/payroll/claims/flexible/{plan_id}/pay-what-is-left">),
  mine: (fy: string) => request<ApiResp<MyClaims>>(`/api/portal/employee/claims?${ask({ financial_year: fy })}`),
  claim: (form: FormData, onProgress?: (p: UploadProgress) => void) => sendClaim(`${BASE_URL}/api/portal/employee/claims`, form, onProgress),
  choose: (fy: string, choices: Record<string, number>) => send(`/api/portal/employee/claims/flexible?${ask({ financial_year: fy })}`, "PUT", { choices } satisfies Body<"PUT /api/portal/employee/claims/flexible">),
  withdraw: (claimId: string) => request<ApiResp<unknown>>(`/api/portal/employee/claims/${claimId}/withdraw`, { method: "POST" }),
  myBill: (claimId: string) => request<ApiResp<{ download_url: string }>>(`/api/portal/employee/claims/${claimId}/bill`),
  decideForColleague: (claimId: string, body: ClaimDecision) => send(`/api/portal/employee/claims/${claimId}/decide`, "POST", body satisfies Body<"POST /api/portal/employee/claims/{claim_id}/decide">),
};
