/** A client's group: its subsidiaries and branches, what is stated for each year, what is taken out between them, and the statements (POST-B-191). */
import { downloadFile, request, type ApiResp } from "@/lib/api";
import type { Body, Data } from "@/lib/api/contract";

type MemberBody = Body<"POST /api/consolidation/members">;
type YearBody = Body<"PUT /api/consolidation/members/{member_id}/year">;
type AdjustmentBody = Body<"POST /api/consolidation/adjustments">;

/** What the server says it answers (`models/consolidation_answers.py`), and the parts of it a table is drawn from. An amount "at control" is in the member's own currency and its
 *  smallest unit; a rate comes back as text or a number. */
export type GroupOf = Data<"GET /api/consolidation/members">;
export type GroupMember = GroupOf["members"][number];
export type MemberYear = GroupOf["years"][number];
export type GroupLines = GroupOf["lines"];
export type StatementLine = GroupLines["balance_sheet"][number];
export type KnownCurrency = GroupOf["currencies"][number];

export type AdjustmentKind = AdjustmentBody["kind"];
export type GroupYear = Data<"GET /api/consolidation/statements">;
export type GroupAdjustment = GroupYear["adjustments"][number];
export type GroupStatement = NonNullable<GroupYear["statements"]>;
export type StatementSection = GroupStatement["balance_sheet"]["assets"][number];
export type StatementRow = StatementSection["rows"][number];
export type MemberInTheYear = GroupYear["members"][number];
type Between = Data<"GET /api/consolidation/between">;
export type PairBetween = Between["pairs"][number];

const of = (clientId: string, more = "") => `client_id=${encodeURIComponent(clientId)}${more}`;
const year = (financialYear: string) => `&financial_year=${encodeURIComponent(financialYear)}`;
const one = (id: string) => encodeURIComponent(id);

export const consolidationApi = {
  group: (clientId: string) => request<ApiResp<GroupOf>>(`/api/consolidation/members?${of(clientId)}`),
  addMember: (body: MemberBody) => request<ApiResp<GroupMember>>("/api/consolidation/members", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/consolidation/members">) }),
  changeMember: (id: string, body: MemberBody) =>
    request<ApiResp<GroupMember>>(`/api/consolidation/members/${one(id)}`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/consolidation/members/{member_id}">) }),
  removeMember: (clientId: string, id: string) => request<ApiResp<Data<"DELETE /api/consolidation/members/{member_id}">>>(`/api/consolidation/members/${one(id)}?${of(clientId)}`, { method: "DELETE" }),
  stateYear: (id: string, body: YearBody) =>
    request<ApiResp<MemberYear>>(`/api/consolidation/members/${one(id)}/year`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/consolidation/members/{member_id}/year">) }),
  interestAtControl: (clientId: string, memberClientId: string, controlFrom: string) =>
    request<ApiResp<Data<"GET /api/consolidation/interest-at-control">>>(
      `/api/consolidation/interest-at-control?${of(clientId, `&member_client_id=${one(memberClientId)}&control_from=${one(controlFrom)}`)}`),
  between: (clientId: string, financialYear: string) =>
    request<ApiResp<Between>>(`/api/consolidation/between?${of(clientId, year(financialYear))}`),
  addAdjustment: (body: AdjustmentBody) =>
    request<ApiResp<GroupAdjustment>>("/api/consolidation/adjustments", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/consolidation/adjustments">) }),
  changeAdjustment: (id: string, body: AdjustmentBody) =>
    request<ApiResp<GroupAdjustment>>(`/api/consolidation/adjustments/${one(id)}`, { method: "PUT", body: JSON.stringify(body satisfies Body<"PUT /api/consolidation/adjustments/{adjustment_id}">) }),
  removeAdjustment: (clientId: string, id: string) => request<ApiResp<Data<"DELETE /api/consolidation/adjustments/{adjustment_id}">>>(`/api/consolidation/adjustments/${one(id)}?${of(clientId)}`, { method: "DELETE" }),
  statements: (clientId: string, financialYear: string) => request<ApiResp<GroupYear>>(`/api/consolidation/statements?${of(clientId, year(financialYear))}`),
  download: (clientId: string, financialYear: string, format: "pdf" | "xlsx") =>
    downloadFile(`/api/consolidation/statements/export?${of(clientId, `${year(financialYear)}&format=${format}`)}`, `consolidated-${financialYear}.${format}`),
};
