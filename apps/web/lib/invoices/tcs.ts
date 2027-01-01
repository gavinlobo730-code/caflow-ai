/**
 * THE INCOME TAX AN INVOICE COLLECTS FROM ITS BUYER (TCS; Income-tax Act 2025, section 394; POST-A-590). What the form holds, as typed, and what it sends. Which sales
 * bear it, at what rate, on what sum and who is left out are the server's answers (`/api/sales-invoices/tcs-choices` and `/tcs-preview`).
 *
 * It is not the GST a marketplace deducts, which is the "Sold through an e-commerce platform" box.
 */
import { bpsFromPercentInput, paiseFromRupeeInput } from "../money/rupeeInput.ts";
import type { Body, Data } from "@/lib/api/contract";

export type TcsChoices = Data<"GET /api/sales-invoices/tcs-choices">;
export type TcsPreview = Data<"POST /api/sales-invoices/tcs-preview">;
export type TcsQuestion = Body<"POST /api/sales-invoices/tcs-preview">;
type TcsAsked = TcsQuestion["tcs"];
export type TcsReason = "" | "A" | "B" | "Z";

/** A certificate and a notification each state a rate; a declaration takes the tax off. */
export const STATES_A_RATE: readonly TcsReason[] = ["A", "Z"];

export interface TcsState {
  /** Empty: this invoice collects nothing. */
  kind: string;
  /** Rupees of the invoice that are of this kind, as typed. Empty: all of it. */
  part: string;
  reason: TcsReason;
  /** A percentage, as typed. */
  rate: string;
  certificateNo: string;
}

export const NO_TCS: TcsState = { kind: "", part: "", reason: "", rate: "", certificateNo: "" };

const isReason = (v: unknown): v is TcsReason => v === "" || v === "A" || v === "B" || v === "Z";
const plain = (hundredths: number | null | undefined): string => (hundredths == null ? "" : String(Number((hundredths / 100).toFixed(2))));

interface StoredTcs {
  tcs_kind?: string | null; tcs_part_paise?: number | null; tcs_reason?: string | null; tcs_rate_bps?: number | null; tcs_certificate_no?: string | null;
}

/** What a stored invoice was asked to collect. "C" (no PAN on record) is the server's finding and not an answer, so it is not put back in the box. */
export function tcsFrom(row: StoredTcs | null | undefined): TcsState {
  if (!row?.tcs_kind) return NO_TCS;
  const reason = isReason(row.tcs_reason) ? row.tcs_reason : "";
  return {
    kind: row.tcs_kind, part: plain(row.tcs_part_paise), reason, rate: STATES_A_RATE.includes(reason) ? plain(row.tcs_rate_bps) : "", certificateNo: row.tcs_certificate_no ?? "",
  };
}

/** A copy sells the same kind of goods. The buyer's declaration or certificate was for the first invoice, so it is asked for again. */
export function tcsOfACopy(row: StoredTcs | null | undefined): TcsState {
  return row?.tcs_kind ? { ...NO_TCS, kind: row.tcs_kind } : NO_TCS;
}

/** What is typed and cannot be read, or null. Whether an answer may be given at all is the server's to say. */
export function tcsProblem(s: TcsState): string | null {
  if (!s.kind) return null;
  const part = paiseFromRupeeInput(s.part);
  if (s.part.trim() && (part === null || part <= 0)) return "Enter the part of the invoice the tax is on in rupees, or leave it empty for the whole invoice.";
  if (STATES_A_RATE.includes(s.reason) && s.rate.trim() && bpsFromPercentInput(s.rate) === null) return "Enter the rate of TCS as a percentage, for example 0.5.";
  return null;
}

/** What the save and the preview are asked. Read `tcsProblem` first: a box that cannot be read is refused and never sent. */
export function tcsAsked(s: TcsState): TcsAsked | null {
  if (!s.kind) return null;
  const states = STATES_A_RATE.includes(s.reason);
  return {
    kind: s.kind,
    part_paise: s.part.trim() ? paiseFromRupeeInput(s.part) : null,
    reason: s.reason || null,
    rate_bps: states && s.rate.trim() ? bpsFromPercentInput(s.rate) : null,
    certificate_no: s.reason === "A" ? s.certificateNo.trim().toUpperCase() || null : null,
  };
}

const TEXT = ["kind", "part", "rate", "certificateNo"] as const;

/** The same five boxes read back out of an unsent draft; null where it is not one. A draft kept before they existed has none. */
export function tcsOfADraft(raw: unknown): TcsState | null {
  if (raw === undefined) return NO_TCS;
  if (typeof raw !== "object" || raw === null) return null;
  const r = raw as Record<string, unknown>;
  if (!isReason(r.reason) || TEXT.some((k) => typeof r[k] !== "string" || (r[k] as string).length > 60)) return null;
  return { kind: r.kind as string, part: r.part as string, reason: r.reason, rate: r.rate as string, certificateNo: r.certificateNo as string };
}
