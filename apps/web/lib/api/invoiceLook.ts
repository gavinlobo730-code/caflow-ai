/** How one client's own invoices look and ask to be paid (POST-B-207). What may be typed, and which bank accounts can be chosen, are the server's to say. */
import { getAuthToken } from "@/lib/invoices/shared";
import { jsonPlain } from "./failureSentence";
import { BASE_URL, downloadFile, errorMessage, request, type ApiResp } from "./index";
import { fetchUpload, type UploadProgress } from "./uploadWithProgress";
import type { Body } from "@/lib/api/contract";

export interface InvoiceLook {
  tagline: string | null; accent_colour: string | null; bank_account_id: string | null; upi_id: string | null; footer_text: string | null; mail_opening: string | null;
}
export interface InvoiceLookAnswer {
  look: InvoiceLook; has_logo: boolean; accounts: { id: string; label: string; has_ifsc: boolean }[]; account_switched_off: boolean; fields: { name: string; label: string }[];
  /** Said instead of the form on the practice's own books, whose look is on Settings. */
  practice: string | null;
}

const of = (clientId: string) => `client_id=${encodeURIComponent(clientId)}`;

export const invoiceLookApi = {
  read: (clientId: string) => request<ApiResp<InvoiceLookAnswer>>(`/api/invoice-look?${of(clientId)}`),
  save: (clientId: string, look: InvoiceLook) => request<ApiResp<InvoiceLookAnswer>>(`/api/invoice-look?${of(clientId)}`, { method: "PUT", body: JSON.stringify(look satisfies Body<"PUT /api/invoice-look">) }),
  removeLogo: (clientId: string) => request<ApiResp<InvoiceLookAnswer>>(`/api/invoice-look/logo?${of(clientId)}`, { method: "DELETE" }),
  sample: (clientId: string) => downloadFile(`/api/invoice-look/sample?${of(clientId)}`, "sample-invoice.pdf"),
  /** Multipart, so it cannot go through `request`. */
  async saveLogo(clientId: string, file: File, onProgress?: (p: UploadProgress) => void): Promise<ApiResp<InvoiceLookAnswer>> {
    const token = await getAuthToken();
    const body = new FormData();
    body.set("file", file);
    const res = await fetchUpload(`${BASE_URL}/api/invoice-look/logo?${of(clientId)}`, { headers: token ? { Authorization: `Bearer ${token}` } : {}, body }, "write", onProgress);
    if (!res.ok) throw new Error(await errorMessage(res));
    return jsonPlain<ApiResp<InvoiceLookAnswer>>(res, "write");
  },
};
