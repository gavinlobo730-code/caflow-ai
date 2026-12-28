"use client";

/**
 * What the payroll tabs share (POST-A-133): the request helper and its refusals, the shapes the server sends, and the small pieces every tab draws.
 */
import { cn } from "@/lib/utils";
import { supabase } from "@/lib/supabase/client";
import { formatPaise } from "@/lib/money/format";
import { explainMfaRefusal } from "@/lib/auth/mfaRefusal";
import { PlainFailure, doingOf, errorPageSentence, fetchBounded, looksLikeMarkup, notOursSentence, plainFailure } from "@/lib/api/failureSentence";
import type { UntypedJson } from "@/lib/api/failureSentence";

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// R2.10 fix: this helper never attached the caller's auth token, so every
// call 401'd against a real (non-mock) backend — this whole page could never
// have worked in production. Mirrors lib/api/index.ts's request() helper.
export async function apiFetch<T>(path: string, options?: RequestInit): Promise<{ data: T }> {
  const { data: { session } } = await supabase.auth.getSession();
  const token = session?.access_token;
  const doing = doingOf(options?.method);
  const res = await fetchBounded(`${API}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(options?.headers ?? {}),
    },
  }, doing);
  // A body that is not JSON is a gateway's page, not the product's answer: it says nothing about whether a change went through (POST-A-410). It is thrown as what it is. It used to be
  // read as nothing, and the caller then said its own fixed "Could not …" over a payroll release that may have posted.
  const text = await res.text().catch((e: unknown) => { throw plainFailure(e, doing); });
  let body: UntypedJson = null;
  if (text.trim() !== "") {
    try {
      body = JSON.parse(text);
    } catch {
      throw new PlainFailure("not_ours", !res.ok && looksLikeMarkup(text) ? errorPageSentence(res.status) : notOursSentence(doing));
    }
  } else if (!res.ok) {
    // The product's own refusals always carry a body, so an EMPTY answer under a failed status is a gateway's, and a caller that read it as nothing said its fixed "Could not …" over a request that may have gone through.
    throw new PlainFailure("not_ours", notOursSentence(doing));
  }
  // FastAPI's own HTTPException body is `{"detail": ...}` with no `success`
  // key at all — every caller here decides on `res.success === false`, which
  // is never true for that shape, so a refusal (finalize's 409 gaps payload
  // included) fell through as if the request had succeeded. `!res.ok` is the
  // one signal `res.json()` can't lose.
  if (!res.ok && body && typeof body === "object" && !("success" in body)) {
    // Payroll sits behind mfa_guard; its refusal says where to go, as lib/api's does.
    const detail = (body as { detail?: unknown }).detail;
    return typeof detail === "string"
      ? { ...body, detail: explainMfaRefusal(detail), success: false }
      : { ...body, success: false };
  }
  return body;
}

/** What each payroll run action says when it is refused with no sentence of its own, and what it falls back to when it has nothing better to say. */
export const CREATE_FAILED = "Could not create the payroll run — the request failed.";
export const FINALIZE_FAILED = "Could not finalize the payroll run — the request failed.";
export const RECOMPUTE_FAILED = "Could not recompute the payroll run — the request failed.";
export const DELETE_FAILED = "Could not delete the payroll run — the request failed.";

/** The server's own sentence out of a refusal apiFetch handed back.
 *
 *  apiFetch turns FastAPI's `{"detail": …}` into `{detail, success: false}`
 *  with NO `error` key, so a caller reading only `res.error` always fell to
 *  its generic fallback — and the two refusals a CA can act on come in two
 *  shapes: a string (403 "Payroll is not switched on…", 409 a duplicate run,
 *  503 a failed read) and Pydantic's 422 array of `{msg}`. Formatting only;
 *  lib/api's errorMessage does the same for a raw Response, which this
 *  page no longer has by the time it reads the body. */
export function refusalText(res: unknown): string | null {
  const r = (res && typeof res === "object") ? res as { detail?: unknown; error?: unknown } : {};
  if (typeof r.detail === "string" && r.detail.trim()) return r.detail.trim();
  if (Array.isArray(r.detail)) {
    const msgs = r.detail
      .map((d) => (d && typeof d === "object" ? (d as { msg?: unknown }).msg : null))
      .filter((m): m is string => typeof m === "string" && m.trim() !== "");
    if (msgs.length) return msgs.join(" · ");
  }
  if (typeof r.error === "string" && r.error.trim()) return r.error.trim();
  return null;
}

/** The server refuses a shorter reason and so does migration 328's CHECK. Not a
 *  quality bar — a floor under "ok", "-" and ".", which is what a required
 *  free-text field collects when nothing asks for more. */
export const OVERRIDE_REASON_MIN = 20;

export function fmt(paise: number) {
  // D5: two decimals. `toLocaleString("en-IN")` with no options
  // defaults to maximumFractionDigits 3 and minimumFractionDigits 0, so a
  // paise figure came out as ₹1,18,000.5 — and with Math.floor/trunc in
  // front of it, as ₹1,18,000 with the paise gone. A column where some rows
  // carry paise and some do not cannot be added up by eye.
  return formatPaise(paise);
}

// ─── Types ────────────────────────────────────────────────────────────────────

export interface Employee {
  id: string;
  name: string;
  /** The team sign-in this employee of the firm's OWN payroll is linked to (POST-A-540); null or absent = none. */
  staff_user_id?: string | null;
  pan?: string;
  aadhaar_last4?: string;
  designation?: string;
  department?: string;
  basic_paise: number;
  hra_percent: number;
  pf_applicable: boolean;
  esi_applicable: boolean;
  pt_applicable: boolean;
  status: string;
  joining_date?: string;
}

export interface PayrollRun {
  id: string;
  month: string;
  // 'paid' since migration 225 (salary disbursement) — a paid run has had
  // its accrual AND disbursement journals posted and is just as terminal
  // as a finalized one.
  status: "draft" | "review" | "finalized" | "paid";
  headcount: number;
  total_gross_paise: number;
  total_net_paise: number;
  total_pf_paise: number;
  total_esi_paise: number;
  total_tds_paise: number;
  finalized_at?: string;
  // Set when this run was released and its loan balances were not (all) written down afterwards (migration 508). The
  // server clears it when the write-down completes; the Runs tab offers to finish it while it is set.
  loan_writedown_owed_at?: string | null;
}

export interface Slip {
  id: string;
  employee_id: string;
  gross_paise: number;
  net_paise: number;
  pf_employee_paise: number;
  esi_employee_paise: number;
  pt_paise: number;
  tds_paise: number; loan_recovery_paise?: number; lwf_employee_paise?: number; own_deductions_paise?: number;
  // True when this slip's PF was computed on ACTUAL wages above the ceiling by
  // the employer's recorded election (payroll-22, migration 477). Stored on the
  // slip by the server; this table only labels it.
  pf_on_actual_wages?: boolean;
  /** How much of `pf_employee_paise` is the employee's own voluntary contribution (POST-A-806). */
  pf_voluntary_paise?: number;
  /** The month's PF wage, the wage on the other reading of the one-half test, and which one was followed; the last two are null where
   *  the readings agree (POST-A-768). */
  pf_wages_paise?: number | null;
  pf_wages_other_reading_paise?: number | null;
  pf_wages_employer_pf_counted?: boolean | null;
  one_time_pf_wages_paise?: number | null;
  payroll_employees?: { name: string; pan?: string; designation?: string };
  // apex-payroll-yearend-04 (code half): true when this employee's
  // attendance for this wage month was entered or corrected AFTER this slip
  // was computed. Only ever true on a draft/review run — a finalised or
  // paid one is immutable, so the server always answers false there.
  attendance_changed_since_compute?: boolean;
}

export interface SalaryStructure {
  id: string;
  name: string;
  basic_percent: number;
  hra_percent: number;
  pf_applicable: boolean;
  esi_applicable: boolean;
}

export interface StatutoryData {
  /** The 12% either side. NOT what is remitted — see pf_challan_total_paise. */
  pf_total_paise: number;
  edli_paise?: number;
  pf_admin_paise?: number;
  /** Contributions + EDLI + admin charge: the figure on the EPFO challan. */
  pf_challan_total_paise?: number;
  // apex-payroll-yearend-10: the sum of every slip's OWN unfloored 0.5%
  // (what the salary register and the payslip PDF show), what the
  // ₹500-per-establishment floor added on top of that, and the sentence
  // reconciling the two — pf_admin_paise above stays the (floored) challan
  // figure.
  pf_admin_per_slip_paise?: number;
  pf_admin_topup_paise?: number;
  pf_admin_reconciliation?: string;
  esi_total_paise: number;
  pt_total_paise: number;
  tds_24q_paise: number;
  one_time_paise?: number;
  gross_paise?: number;
  status?: string;
}

export interface SalaryRegister {
  slips: Slip[];
}

// ─── Shared Components ────────────────────────────────────────────────────────

export function StatusBadge({ status }: { status: string }) {
  const map: Record<string, string> = {
    draft:     "bg-ps-muted text-ps-label",
    review:    "bg-state-attention-surface text-state-attention",
    finalized: "bg-state-working-surface text-state-working",
    paid:      "bg-state-ready-surface text-state-ready",
  };
  return <span className={cn("text-3xs font-medium px-1.5 py-0.5 rounded capitalize", map[status] || map.draft)}>{status === "finalized" ? "finalised" : status}</span>;
}

export function PayrollTextField({ label, value, onChange, placeholder, type = "text" }: { label: string; value: string; onChange: (v: string) => void; placeholder?: string; type?: string }) {
  return (
    <div>
      <label className="block text-2xs text-ps-label mb-0.5">{label}</label>
      <input aria-label={label} type={type} value={value} onChange={e => onChange(e.target.value)} placeholder={placeholder}
        className="w-full border border-ps-border rounded-lg px-2.5 py-1.5 text-xs text-ps-ink outline-none focus:border-brand" />
    </div>
  );
}
