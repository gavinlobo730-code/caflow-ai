/** Suppliers paid in a year whose GST the client's GSTR-2B does not give back as credit (POST-B-231). Which bills those are, and why, is the server's to say. */
import { request, type ApiResp } from "./index";

export interface PaidBillWithoutCredit {
  bill_id: string; bill_no: string; bill_date: string; why: string; detail: string; credit_missing_paise: number; paid_paise: number; last_paid_on: string | null;
}
export interface PaidWithoutCredit {
  financial_year: string; rule: string; notes: string[]; not_compared: string[];
  suppliers: { supplier: string; gstin: string | null; credit_missing_paise: number; paid_paise: number; last_paid_on: string | null; bills: PaidBillWithoutCredit[] }[];
  totals: { suppliers: number; bills: number; credit_missing_paise: number; paid_paise: number; unpaid_credit_paise: number };
}

export const paidWithoutCreditApi = {
  read: (clientId: string, financialYear: string) =>
    request<ApiResp<PaidWithoutCredit>>(`/api/gst-workspace/itc/paid-without-credit?client_id=${encodeURIComponent(clientId)}&financial_year=${encodeURIComponent(financialYear)}`),
};
