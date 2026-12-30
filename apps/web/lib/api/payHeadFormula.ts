/** The formula of a client's own pay head, and inviting several employees to the payslip portal (POST-B-153). */
import { request, type ApiResp } from "@/lib/api";
import type { Body } from "@/lib/api/contract";

export interface PayHeadFormula { id: string; head_id: string; from_month: string; formula: string }
/** What a formula may say, in the server's words. */
export interface FormulaHelp { how: string; examples: string[]; names: { name: string; what: string }[] }
export interface FormulaTried { head: string; formula: string; total_paise: number; people: { employee_id: string; name: string | null; amount_paise: number; problem: string | null }[] }

export const payHeadFormulaApi = {
  keep: (headId: string, body: { client_id: string; formula: string; from_month: string }) =>
    request<ApiResp<PayHeadFormula>>(`/api/payroll/pay-heads/${encodeURIComponent(headId)}/formula`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/pay-heads/{head_id}/formula">) }),
  /** Nothing is saved: what it would give each active employee. */
  tryIt: (headId: string, body: { client_id: string; formula: string; month: string }) =>
    request<ApiResp<FormulaTried>>(`/api/payroll/pay-heads/${encodeURIComponent(headId)}/formula-preview`, { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/payroll/pay-heads/{head_id}/formula-preview">) }),
  remove: (clientId: string, id: string) =>
    request<ApiResp<{ removed: number }>>(`/api/payroll/pay-heads/formulas/${encodeURIComponent(id)}?${new URLSearchParams({ client_id: clientId })}`, { method: "DELETE" }),
};

export interface PortalPerson {
  employee_id: string; name: string | null; department: string | null; email: string | null; state: "has_access" | "invited" | "lapsed" | "not_invited";
  invited_at: string | null; can_invite: boolean; why_not: string | null;
}
export interface PortalInviteOutcome { employee_id: string; name: string | null; sent: boolean; problem: string | null }

export const portalInvitesApi = {
  list: (clientId: string) => request<ApiResp<{ people: PortalPerson[]; most_at_once: number }>>(`/api/payroll/portal-invites?${new URLSearchParams({ client_id: clientId })}`),
  send: (clientId: string, employeeIds: string[]) =>
    request<ApiResp<{ people: PortalInviteOutcome[] }>>("/api/payroll/portal-invites", { method: "POST", body: JSON.stringify({ client_id: clientId, employee_ids: employeeIds } satisfies Body<"POST /api/payroll/portal-invites">) }),
};
