/** The further terms of an employee's joint option for provident fund (POST-B-161). */
import { request, type ApiResp } from "@/lib/api";
import type { Body } from "@/lib/api/contract";

export interface PfTerms {
  agreed_wage_paise: number | null;
  /** The first salary month pension is on higher wages, as YYYY-MM. */
  higher_pension_from: string | null;
  higher_pension_reference: string | null;
  has_the_option: boolean;
  notes: { agreed: string; pension: string; paper: string };
}

export const pfTermsApi = {
  read: (clientId: string, employeeId: string) =>
    request<ApiResp<PfTerms>>(`/api/payroll/pf-terms?client_id=${encodeURIComponent(clientId)}&employee_id=${encodeURIComponent(employeeId)}`),
  keep: (body: { client_id: string; employee_id: string; agreed_wage_paise: number | null; higher_pension_from: string | null; higher_pension_reference: string | null }) =>
    request<ApiResp<PfTerms>>("/api/payroll/pf-terms", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/payroll/pf-terms">) }),
};
