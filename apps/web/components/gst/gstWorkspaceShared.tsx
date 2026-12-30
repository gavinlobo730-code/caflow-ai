"use client";

// What the GST workspace and the tabs it loads on demand share (POST-A-133): the API base, the read-only context Reports draws a
// return under, the one fetch that reads a refusal in words, and the status vocabulary.
import { createContext } from "react";
import { getSupabaseClient } from "@/lib/supabase/client";
import { formatPaise } from "@/lib/money/format";
import { errorMessage } from "@/lib/api";
import { doingOf, fetchBounded, jsonPlain, type Doing, type UntypedJson } from "@/lib/api/failureSentence";

export const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

/**
 * A return drawn inside Reports to be READ (the owner's rule of 11-12-2026, IST: every report opens inside Reports, and is
 * approved, filed or worked in its own section). Under it a tab offers nothing that writes: its may-compute and
 * may-approve answers are no, so every button that saves, validates, approves, records a filing, deletes or walks through a
 * demo filing is hidden by the rule that already hides it from somebody without the permission, and a sentence that says
 * "not shown to you" is not said, because here nobody is shown them. Reports says where the return is worked.
 */
export const GstReadOnly = createContext(false);

// ── Helpers ────────────────────────────────────────────────────────────────

export async function getToken(): Promise<string> {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  return session?.access_token ?? "";
}

/** A refusal comes back in the envelope every caller already reads. FastAPI's
 *  HTTPException is `{"detail": "..."}` with no `error` key, so every
 *  `resp.error ?? "Upload failed"` on this page showed the fallback over the
 *  sentence the server wrote — the 2B upload's 422 ("this file is for another
 *  month / another registration") among them. `errorMessage` reads a string
 *  detail, an array of them, and a body that is not JSON at all.
 *
 *  `T` is what the route says it answers: `apiFetch<Data<"POST /api/…">>`. */
export async function apiFetch<T = UntypedJson>(
  path: string, opts?: RequestInit, asked?: Doing,
): Promise<{ success: true; data: T; error?: string | null } | { success: false; data: null; error: string | null }> {
  const token = await getToken();
  // A request that gets no answer, and a page that is not JSON, are said in the product's words (POST-A-406), by what the request was.
  // What the request was: its method, unless the caller says it is an estimator that persists nothing (a POST that only asks, such as "Compute from Books").
  const doing = asked ?? doingOf(opts?.method);
  const res = await fetchBounded(`${API}${path}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts?.headers ?? {}),
    },
  }, doing);
  if (!res.ok) return { success: false, data: null, error: await errorMessage(res) };
  return jsonPlain<{ success: true; data: T }>(res, doing);
}


export function rupees(paise: number) {
  // D5: two decimals. `toLocaleString("en-IN")` with no options
  // defaults to maximumFractionDigits 3 and minimumFractionDigits 0, so a
  // paise figure came out as ₹1,18,000.5 — and with Math.floor/trunc in
  // front of it, as ₹1,18,000 with the paise gone. A column where some rows
  // carry paise and some do not cannot be added up by eye.
  return formatPaise(paise);
}

export type GSTTab = "dashboard" | "gstr1" | "amendments" | "gstr3b" | "itc" | "gstr2b" | "history" | "gstr9" | "answers" | "registrations";

export const STATUS_COLORS: Record<string, string> = {
  draft: "bg-ps-muted text-ps-body",
  validated: "bg-state-working-surface text-state-working",
  ca_approved: "bg-state-ready-surface text-state-ready",
  submitted: "bg-state-ready-surface text-state-ready",
};



/** Statuses where nothing has been filed, so the working may still be changed. */
export const UNFILED = ["draft", "validated", "ca_approved"];

export const LABEL_OF: Record<string, string> = {
  tax_liability_paise: "Tax liability",
  itc_claimed_paise: "ITC claimed",
  net_tax_paise: "Net tax after set-off",
  cash_payable_paise: "Cash payable (the challan)",
};

/** What the recompute endpoint answers when asked, without writing. */
