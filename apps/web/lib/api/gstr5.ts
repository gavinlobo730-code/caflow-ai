/** FORM GSTR-5, the monthly return of a non-resident taxable person (POST-A-966). Every figure and sentence is the server's (`services/gstr5_service.py`). */
import { downloadFile, request, type ApiResp } from "./index";
import type { Body, Data } from "@/lib/api/contract";

/** What the server says it answers (`models/gstr5_answers.py`), and the parts of it a table is drawn from. */
export type Gstr5Month = Data<"GET /api/gstr5">;
export type Gstr5Filed = Data<"POST /api/gstr5/filed">;
export type RateRow = Gstr5Month["table_10"]["a"][number];
export type Sold = Gstr5Month["table_5"][number];
export type ConsumersPutRight = Gstr5Month["table_9"][number];
export type EarlierMonth = Gstr5Month["carry_forward"][number];

/** The lists a month's answer holds, for the one shape check. */
export const GSTR5_LISTS = ["not_recorded_before", "table_3", "table_5", "table_6", "table_7a", "table_7b", "table_8a", "table_8b", "table_8c", "table_9", "table_11", "no_table_for", "carry_forward", "needs_decision",
  "to_put_right", "notes"] as const;

const of = (clientId: string, gstin: string, period: string) => new URLSearchParams({ client_id: clientId, gstin, period }).toString();

export const gstr5Api = {
  month: (clientId: string, gstin: string, period: string) => request<ApiResp<Gstr5Month>>(`/api/gstr5?${of(clientId, gstin, period)}`),
  download: (clientId: string, gstin: string, period: string) => downloadFile(`/api/gstr5/csv?${of(clientId, gstin, period)}`, `gstr-5-${gstin}-${period}.csv`),
  filed: (body: Body<"POST /api/gstr5/filed">) => request<ApiResp<Gstr5Filed>>("/api/gstr5/filed", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gstr5/filed">) }),
  takeBack: (body: Body<"POST /api/gstr5/filed/take-back">) =>
    request<ApiResp<Data<"POST /api/gstr5/filed/take-back">>>("/api/gstr5/filed/take-back", { method: "POST", body: JSON.stringify(body satisfies Body<"POST /api/gstr5/filed/take-back">) }),
};
