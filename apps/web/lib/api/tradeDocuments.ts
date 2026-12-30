/** A quotation, proforma invoice or purchase order as a PDF, sent by one click, and who it went to (POST-B-204). What stops either is the server's sentence. */
import { downloadFile, request, type ApiResp } from "./index";
import type { Body } from "@/lib/api/contract";

export type TradeRecord = "quotation" | "order";
export interface TradeMove { status: string; label: string; says: string }
export interface TradeSend {
  id: string; document_no: string; total_paise: number; sent_to: string; status: "sending" | "sent" | "failed" | "bounced"; error_message: string | null;
  sent_at: string | null; created_at: string; differs_now: boolean;
}
export interface TradeSends { send_to: string | null; cannot_print: string | null; cannot_send: string | null; moves: TradeMove[]; sends: TradeSend[] }
export interface TradeSendAnswer { sent: boolean; sent_to: string; said: string | null }

const of = (clientId: string) => `client_id=${encodeURIComponent(clientId)}`;
const to = (address: string) => ({ to_email: address.trim() || null });

export const tradeDocumentsApi = {
  sends: (record: TradeRecord, id: string, clientId: string) => record === "order"
    ? request<ApiResp<TradeSends>>(`/api/purchase-cycle/orders/${id}/sends?${of(clientId)}`)
    : request<ApiResp<TradeSends>>(`/api/sales-cycle/quotations/${id}/sends?${of(clientId)}`),
  pdf: (record: TradeRecord, id: string, clientId: string) => record === "order"
    ? downloadFile(`/api/purchase-cycle/orders/${id}/pdf?${of(clientId)}`, "purchase-order.pdf")
    : downloadFile(`/api/sales-cycle/quotations/${id}/pdf?${of(clientId)}`, "quotation.pdf"),
  send: (record: TradeRecord, id: string, clientId: string, address: string) => record === "order"
    ? request<ApiResp<TradeSendAnswer>>(`/api/purchase-cycle/orders/${id}/send?${of(clientId)}`,
      { method: "POST", body: JSON.stringify(to(address) satisfies Body<"POST /api/purchase-cycle/orders/{order_id}/send">) })
    : request<ApiResp<TradeSendAnswer>>(`/api/sales-cycle/quotations/${id}/send?${of(clientId)}`,
      { method: "POST", body: JSON.stringify(to(address) satisfies Body<"POST /api/sales-cycle/quotations/{quotation_id}/send">) }),
};
