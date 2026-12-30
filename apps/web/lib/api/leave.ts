/** Leave (POST-B-154): the client's rules, everybody's balance, the requests, and an employee's own page. Every figure and every word about a rule is the server's. */
import { request, type ApiResp } from "./index";
import type { Body } from "@/lib/api/contract";

export type LeaveGives = "none" | "year" | "month" | "work";
export interface LeaveKindInput {
  name: string; counts_as: Body<"POST /api/payroll/leave/kinds">["counts_as"]; gives: LeaveGives; days: number | null; work_days: number | null; needs_days: number | null; carries: boolean; carry_most: number | null;
  half_days: boolean; holidays_inside_count: boolean; counts_as_worked: boolean; paid_on_leaving: boolean; from_year: number; is_active?: boolean;
}
export interface LeaveKind extends Omit<LeaveKindInput, "is_active"> { id: string; is_active: boolean; short_of_the_code: string[] }
export interface LeaveHoliday { on_date: string; name: string }
export interface LeaveSetup {
  settings: { weekly_off: number[]; month_days: number | null }; kinds: LeaveKind[]; holidays: LeaveHoliday[];
  counts_as: { key: LeaveKindInput["counts_as"]; label: string }[]; gives: { key: LeaveGives; label: string }[]; how: Record<LeaveGives, string>;
  the_code: Omit<LeaveKindInput, "from_year">; the_codes_words: string; weekdays: string[];
}
/** One person's year of one kind. `null` is not recorded, and never nil. */
export interface LeaveBalanceLine {
  kind_id: string; name: string; is_counted: boolean; opening: number | null; opening_recorded: boolean; given: number | null; usable: number | null; taken: number | null;
  left: number | null; asked: number; why: string | null;
}
export type LeaveStatus = "asked" | "approved" | "refused" | "withdrawn" | "cancelled";
export interface LeaveRequestRow {
  id: string; employee_id: string; employee: string; kind_id: string; kind: string; first_day: string; last_day: string; from_midday: boolean; until_midday: boolean; days: number;
  unpaid_days: number; reason: string | null; status: LeaveStatus; asked_by_employee: boolean; decided_at: string | null; decision_note: string | null; decided_by_colleague: string | null;
}
export interface LeavePerson { employee_id: string; name: string; reports_to_employee_id: string | null; balances: LeaveBalanceLine[] }
export interface LeaveYear { year: number; as_on: string | null; people: LeavePerson[]; requests: LeaveRequestRow[] }
export interface LeaveAsked { kind_id: string; first_day: string; last_day: string; from_midday: boolean; until_midday: boolean; reason: string | null }
export interface LeaveSheetDays { working_days: number; days_present: number; casual_leaves: number; sick_leaves: number; earned_leaves: number; other_leaves: number; lop_days: number }
export interface LeaveSheet {
  month: string; working_days: number | null; holidays: string[]; differences: string[]; waiting: number;
  lines: { employee_id: string; name: string; entered: boolean; days: LeaveSheetDays | null; why: string | null }[];
}
export interface MyLeave {
  year: number; kinds: { id: string; name: string; half_days: boolean }[]; balances: LeaveBalanceLine[]; requests: LeaveRequestRow[]; holidays: LeaveHoliday[]; decides_for: number;
  waiting: LeaveRequestRow[];
}
export interface LeaveOwed { kind: string; days: number | null; why: string | null }

const apiCall = <T>(url: string, method: "POST" | "PUT", body: unknown) => request<ApiResp<T>>(url, { method, body: JSON.stringify(body) });

export const leaveApi = {
  setup: (clientId: string) => request<ApiResp<LeaveSetup>>(`/api/payroll/leave/setup?${new URLSearchParams({ client_id: clientId })}`),
  saveSettings: (clientId: string, body: { weekly_off: number[]; month_days: number | null }) => apiCall("/api/payroll/leave/settings", "PUT", { client_id: clientId, ...body } satisfies Body<"PUT /api/payroll/leave/settings">),
  saveHolidays: (clientId: string, year: number, days: LeaveHoliday[]) =>
    apiCall<{ saved: number; approved_on_new_holidays: number }>("/api/payroll/leave/holidays", "PUT", { client_id: clientId, year, days } satisfies Body<"PUT /api/payroll/leave/holidays">),
  addKind: (clientId: string, body: LeaveKindInput) => apiCall("/api/payroll/leave/kinds", "POST", { client_id: clientId, ...body } satisfies Body<"POST /api/payroll/leave/kinds">),
  changeKind: (clientId: string, kindId: string, body: LeaveKindInput) => apiCall(`/api/payroll/leave/kinds/${kindId}`, "PUT", { client_id: clientId, ...body } satisfies Body<"PUT /api/payroll/leave/kinds/{kind_id}">),
  removeKind: (clientId: string, kindId: string) =>
    request<ApiResp<unknown>>(`/api/payroll/leave/kinds/${kindId}?${new URLSearchParams({ client_id: clientId })}`, { method: "DELETE" }),
  year: (clientId: string, year: number) => request<ApiResp<LeaveYear>>(`/api/payroll/leave?${new URLSearchParams({ client_id: clientId, year: String(year) })}`),
  saveOpening: (clientId: string, employeeId: string, body: { kind_id: string; year: number; days: number | null }) =>
    apiCall(`/api/payroll/leave/employee/${employeeId}/opening`, "PUT", { client_id: clientId, ...body } satisfies Body<"PUT /api/payroll/leave/employee/{employee_id}/opening">),
  saveReportsTo: (clientId: string, employeeId: string, colleague: string | null) =>
    apiCall(`/api/payroll/leave/employee/${employeeId}/reports-to`, "PUT", { client_id: clientId, reports_to_employee_id: colleague } satisfies Body<"PUT /api/payroll/leave/employee/{employee_id}/reports-to">),
  record: (clientId: string, body: LeaveAsked & { employee_id: string; approve: boolean; unpaid_days: number | null; note: string | null }) =>
    apiCall("/api/payroll/leave/requests", "POST", { client_id: clientId, ...body } satisfies Body<"POST /api/payroll/leave/requests">),
  decide: (clientId: string, requestId: string, body: { approve: boolean; unpaid_days: number | null; note: string | null }) =>
    apiCall(`/api/payroll/leave/requests/${requestId}/decide`, "POST", { client_id: clientId, ...body } satisfies Body<"POST /api/payroll/leave/requests/{request_id}/decide">),
  cancel: (clientId: string, requestId: string) => apiCall(`/api/payroll/leave/requests/${requestId}/cancel`, "POST", { client_id: clientId, note: null } satisfies Body<"POST /api/payroll/leave/requests/{request_id}/cancel">),
  sheet: (clientId: string, month: string) => request<ApiResp<LeaveSheet>>(`/api/payroll/leave/attendance?${new URLSearchParams({ client_id: clientId, month })}`),
  onLeaving: (clientId: string, employeeId: string, leftOn: string) =>
    request<ApiResp<{ kinds: LeaveOwed[] }>>(`/api/payroll/leave/employee/${employeeId}/on-leaving?${new URLSearchParams({ client_id: clientId, left_on: leftOn })}`),
  mine: () => request<ApiResp<MyLeave>>("/api/portal/employee/leave"),
  ask: (body: LeaveAsked) => apiCall("/api/portal/employee/leave/requests", "POST", body satisfies Body<"POST /api/portal/employee/leave/requests">),
  withdraw: (requestId: string) => request<ApiResp<unknown>>(`/api/portal/employee/leave/requests/${requestId}/withdraw`, { method: "POST" }),
  decideForColleague: (requestId: string, body: { approve: boolean; unpaid_days: number | null; note: string | null }) =>
    apiCall(`/api/portal/employee/leave/requests/${requestId}/decide`, "POST", body satisfies Body<"POST /api/portal/employee/leave/requests/{request_id}/decide">),
};
