/** A client's month on one page: the page, what it says needs doing, and who it was sent to (POST-B-181). Every figure and sentence on it is the server's. */
import { downloadFile, request, type ApiResp } from "./index";
import type { Body } from "@/lib/api/contract";

export interface MonthFiling { what: string; due: string; done: boolean; said: string }
export interface MonthSend {
  id: string; status: "sending" | "sent" | "failed"; sent_to: string[]; not_reached: string[]; on_portal: boolean; created_at: string; finished_at: string | null;
}
export interface MonthPage {
  month: string; month_words: string; client_name: string; made_on: string;
  gst: { rows: MonthFiling[]; figures: { tax_paise: number; credit_paise: number; cash_paise: number } | null; for_month: string };
  tds: { rows: MonthFiling[]; month?: string; paid_paise?: number; deducted_paise?: number; left_paise?: number };
  expenses: { rows: { name: string; paise: number; before_paise: number }[]; others_paise: number; total_paise: number; before_total_paise: number } | null;
  receivables: { as_on: string; rows: { age: string; paise: number }[]; total_paise: number; note?: string | null };
  points: string[]; note: string | null; gaps: string[]; suggestions: { kind: string; text: string }[]; chosen_at: string | null;
  sends: MonthSend[]; people: { address: string; kind: string; name: string | null }[];
  cannot_send: string | null; mail_off: string | null; has_portal: boolean;
}

const of = (clientId: string, month: string) => `client_id=${encodeURIComponent(clientId)}&month=${encodeURIComponent(month)}`;

export const monthSummaryApi = {
  read: (clientId: string, month: string) => request<ApiResp<MonthPage>>(`/api/month-summary?${of(clientId, month)}`),
  save: (clientId: string, month: string, words: { points: string[]; note: string | null }) =>
    request<ApiResp<MonthPage>>(`/api/month-summary?${of(clientId, month)}`, { method: "PUT", body: JSON.stringify(words satisfies Body<"PUT /api/month-summary">) }),
  pdf: (clientId: string, month: string) => downloadFile(`/api/month-summary/pdf?${of(clientId, month)}`, `${month}-summary.pdf`),
  sentPdf: (clientId: string, sendId: string) => downloadFile(`/api/month-summary/sends/${sendId}/pdf?client_id=${encodeURIComponent(clientId)}`, "sent-summary.pdf"),
  send: (clientId: string, month: string, ask: { to: string[]; on_portal: boolean }) =>
    request<ApiResp<{ sent: boolean; sent_to: string[]; said: string | null }>>(`/api/month-summary/send?${of(clientId, month)}`, { method: "POST", body: JSON.stringify(ask satisfies Body<"POST /api/month-summary/send">) }),
};
