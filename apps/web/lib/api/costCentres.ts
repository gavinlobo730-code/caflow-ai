/** Sub-centres, shared costs, budgets and balance sheets by cost centre (POST-B-182). The master and the year's report are `api.accounting.costCentres*`. */
import { request, type ApiResp } from "@/lib/api";
import type { Body } from "@/lib/api/contract";

export interface CentreSums { income_paise: number; expense_paise: number; shared_paise: number; result_paise: number }
export interface CentreAccountLine {
  account_id: string; account_name: string; kind: string; own_paise: number; shared_paise: number; actual_paise: number;
  /** null is no budget, which is not a budget of nil. */
  budget_paise: number | null; difference_paise: number | null;
}
export interface CentreBudgetTotal { income_budget_paise: number; income_actual_paise: number; expense_budget_paise: number; expense_actual_paise: number }
export interface CentreRow extends CentreSums {
  cost_centre_id: string; name: string; parent_id: string | null; depth: number; has_sub_centres: boolean; with_sub_centres: CentreSums | null; budget: CentreBudgetTotal | null;
  accounts: CentreAccountLine[];
}
export interface CentreTree { rows: CentreRow[]; no_centre: ({ name: string } & CentreSums) | null; said: string[] }

export interface SharedCostRule { id: string; account_id: string; account_name: string | null; from_month: string; basis: string; shares: Record<string, number> }
export interface CentreLedgerAccount { id: string; account_code: string | null; account_name: string; account_type: string }
export interface SharedCosts { rules: SharedCostRule[]; accounts: CentreLedgerAccount[]; bases: Record<string, string> }

export interface CentreSheet {
  as_at: string; under: string | null; note: string;
  lines: { account_id: string; account_name: string | null; kind: string; amounts_paise: number[]; total_paise: number }[];
  columns: {
    cost_centre_id: string | null; name: string; assets_paise: number; liabilities_and_capital_paise: number; result_of_earlier_years_paise: number; result_of_the_year_paise: number;
    owed_to_the_rest_paise: number;
  }[];
}

const client = (clientId: string) => `client_id=${encodeURIComponent(clientId)}`;

export const costCentresApi = {
  putUnder: (centreId: string, clientId: string, parentId: string | null) =>
    request<ApiResp<{ cost_centre_id: string; parent_id: string | null }>>(`/api/cost-centres/${encodeURIComponent(centreId)}/parent`,
      { method: "PUT", body: JSON.stringify({ client_id: clientId, parent_id: parentId } satisfies Body<"PUT /api/cost-centres/{centre_id}/parent">) }),
  sharedCosts: (clientId: string) => request<ApiResp<SharedCosts>>(`/api/cost-centres/shared-costs?${client(clientId)}`),
  share: (body: Body<"POST /api/cost-centres/shared-costs">) =>
    request<ApiResp<SharedCostRule>>("/api/cost-centres/shared-costs", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/cost-centres/shared-costs">) }),
  stopSharing: (clientId: string, ruleId: string) =>
    request<ApiResp<{ removed: number }>>(`/api/cost-centres/shared-costs/${encodeURIComponent(ruleId)}?${client(clientId)}`, { method: "DELETE" }),
  setBudget: (centreId: string, body: { client_id: string; account_id: string; financial_year: string; budget_paise: number | null }) =>
    request<ApiResp<{ budget_paise: number | null }>>(`/api/cost-centres/${encodeURIComponent(centreId)}/budget`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/cost-centres/{centre_id}/budget">) }),
  balanceSheet: (clientId: string, asAt: string, under: string | null) =>
    request<ApiResp<CentreSheet>>(`/api/cost-centres/balance-sheet?${client(clientId)}&as_at=${encodeURIComponent(asAt)}${under ? `&under=${encodeURIComponent(under)}` : ""}`),
};
