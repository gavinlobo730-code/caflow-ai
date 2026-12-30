/** A client's own groups of accounts, and the statements by group (POST-B-189). */
import { request, type ApiResp } from "@/lib/api";
import type { GroupRow } from "@/lib/reports/byGroup";
import type { Body } from "@/lib/api/contract";

export type AccountKind = "Asset" | "Liability" | "Equity" | "Revenue" | "Expense";
export interface ChartGroup { id: string; name: string; kind: AccountKind; parent_id: string | null; depth: number; accounts: number }
export interface GroupedAccount { id: string; account_code: string | null; account_name: string; kind: AccountKind; is_active: boolean; group_id: string | null }
export interface ChartGroups { groups: ChartGroup[]; accounts: GroupedAccount[]; kinds: Record<AccountKind, string>; from_headings: number }

export type GroupedStatementName = "trial-balance" | "profit-loss" | "balance-sheet";
export interface GroupedStatement {
  statement: GroupedStatementName; basis: string; has_groups: boolean; kinds: Record<AccountKind, string>; rows: GroupRow[];
  /** One a column. The figures are named by the kind on a profit and loss and a balance sheet, and by the column on a trial balance. */
  totals: Record<string, number | string | boolean | null | undefined>[];
}

const client = (clientId: string) => `client_id=${encodeURIComponent(clientId)}`;

export const chartGroupsApi = {
  list: (clientId: string) => request<ApiResp<ChartGroups>>(`/api/chart-groups?${client(clientId)}`),
  add: (body: { client_id: string; name: string; kind: AccountKind; parent_id: string | null }) =>
    request<ApiResp<{ id: string }>>("/api/chart-groups", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/chart-groups">) }),
  change: (groupId: string, body: { client_id: string; name: string; parent_id: string | null }) =>
    request<ApiResp<{ id: string }>>(`/api/chart-groups/${encodeURIComponent(groupId)}`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/chart-groups/{group_id}">) }),
  remove: (clientId: string, groupId: string) =>
    request<ApiResp<{ id: string }>>(`/api/chart-groups/${encodeURIComponent(groupId)}?${client(clientId)}`, { method: "DELETE" }),
  put: (body: { client_id: string; account_ids: string[]; group_id: string | null }) =>
    request<ApiResp<{ accounts: number }>>("/api/chart-groups/accounts", { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/chart-groups/accounts">) }),
  fromHeadings: (clientId: string) =>
    request<ApiResp<{ groups: number; accounts: number }>>("/api/chart-groups/from-headings", { method: "POST", body: JSON.stringify({ client_id: clientId } satisfies Body<"POST /api/chart-groups/from-headings">) }),
  statement: (clientId: string, statement: GroupedStatementName, columns: { start: string; end: string }[], basis: string) =>
    request<ApiResp<GroupedStatement>>(`/api/chart-groups/statement?${client(clientId)}&statement=${statement}&basis=${encodeURIComponent(basis)}` +
      columns.map((c) => `&columns=${encodeURIComponent(`${c.start}:${c.end}`)}`).join("")),
};
