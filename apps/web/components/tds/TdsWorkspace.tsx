"use client";

import dynamic from "next/dynamic";
import { useState, useEffect, useCallback } from "react";
import { readWindow } from "@/lib/lists/readWindow";
import { TDS_REGISTER_WINDOW_MAX } from "@/lib/lists/window";
import { ListWindowNotice } from "@/components/lists/ListWindowNotice";
import { HowThisScreenWorks } from "@/components/help/HelpProvider";
import { paiseFromRupeeInput, bpsFromPercentInput, unreadableBoxesSentence, type TypedBox } from "@/lib/money/rupeeInput";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
// The year picker comes from the clock, never a literal list (CLAUDE.md).
import { currentFinancialYearLabel } from "@/lib/dateMath";
import { getSupabaseClient } from "@/lib/supabase/client";
import { errorMessage, refusalData } from "@/lib/api";
import { doingOf, failureSentence, fetchBounded, jsonPlain, type Doing, type UntypedJson, LONG_REQUEST_BOUND_MS } from "@/lib/api/failureSentence";
import type { CalendarAnswer } from "@/lib/data/tds";
import { statementWords } from "@/lib/tds/statementWords";
import { Callout } from "@/components/ui/callout";
import { RecordAnywayAsk } from "@/components/tds/RecordAnywayAsk";
import { TypedDeductionsNote } from "@/components/tds/TypedDeductionsNote";
import { TypedDeductionsOnStatementNote } from "@/components/tds/TypedDeductionsOnStatementNote";
import { NothingDeductedNote } from "@/components/tds/NothingDeducted";
import { Badge } from "@/components/ui/badge";
import { DashboardSkeleton, TableSkeleton, LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { YearPicker } from "@/components/ui/year-picker";
import { formatPaise } from "@/lib/money/format";
import { Button } from "@/components/ui/button";
import { PapersButton } from "@/components/documents/RecordPapers";
import { toast } from "@/components/ui/use-toast";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { MINOR_HEAD_LABEL, minorHeadLabel } from "@/lib/tds/minorHead";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { todayIstISO } from "@/lib/dates/format";
import { StatementPack } from "@/components/tds/StatementPack";
import { StatementFilePanel } from "@/components/tds/StatementFilePanel";
import { BuyerTurnoverPanel } from "@/components/tds/BuyerTurnoverPanel";
import { EarlierInTheYearPanel } from "@/components/tds/EarlierInTheYearPanel";
import { OldBooksNote } from "@/components/ui/old-books-note";
import { NextDuePanel } from "@/components/compliance/NextDuePanel";
import { usePermissions } from "@/lib/auth/AuthContext";
import { PRODUCT_NAME } from "../../lib/brand.ts";
import { formatDate } from "@/lib/dates/format";
import type { Answer, Body } from "@/lib/api/contract";

// Each tab's own code is loaded when the tab is opened (POST-A-133): it is no part of what the screen loads first.
type NewReturn = Body<"POST /api/tds-workspace/returns">;
type BuiltReturn = Body<"POST /api/tds-workspace/returns/build">;
type Quarter = Answer<"POST /api/tds-workspace/certificates", "quarter">;

const DeclarationsTab = dynamic(() => import("@/components/tds/DeclarationsTab"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the declarations"><SkeletonText lines={4} /></LoadingRegion>,
});
const OwnStatementsTab = dynamic(() => import("@/components/tds/OwnStatementsTab").then((m) => m.OwnStatementsTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the statements"><SkeletonText lines={4} /></LoadingRegion>,
});

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function getToken(): Promise<string> {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  return session?.access_token ?? "";
}

/** A refusal comes back in the envelope every caller already reads (the same as the client MCA and GST pages' helper). FastAPI's HTTPException is
 *  `{"detail": "..."}` with no `error` key, so every `r.error ?? "…"` on this page showed the fallback over the sentence the server wrote, or nothing at all
 *  where the caller read no answer. `errorMessage` reads a string detail, an array of them, and a body that is not JSON at all. */
async function apiFetch(path: string, opts?: RequestInit, asked?: Doing) {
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
  // A refusal is said as the server's sentence, and what its detail carries beside it (the marker that the CA may record a held-back statement anyway) is
  // its `data`, which `updateStatus` reads (POST-A-033).
  if (!res.ok) return { success: false, data: await refusalData(res), error: await errorMessage(res) };
  return jsonPlain<UntypedJson>(res, doing);
}

/**
 * One of a client's TDS lists as the API serves it: a window `{ <rows>, has_more, limit, max_limit }`, latest first, asked for at the
 * server's ceiling. A refusal or a payload this screen cannot read throws with a sentence, so that the tab says it could not read
 * the list and never shows an empty one (`arrayOrEmpty` over a window would have read every list as "no rows").
 */
const TDS_LIST_PATH = {
  deductions: "/api/tds-workspace/deductions",
  challans: "/api/tds-workspace/challans",
  returns: "/api/tds-workspace/returns",
  certificates: "/api/tds-workspace/certificates",
  // The §197 certificates are the fifth window, and the key is the field the server names the rows under.
  lower_deduction_certificates: "/api/tds-workspace/lower-deduction-certificates",
} as const;

async function loadTdsWindow(clientId: string, which: keyof typeof TDS_LIST_PATH):
    Promise<{ rows: Record<string, unknown>[]; hasMore: boolean; payload: Record<string, unknown> }> {
  const r = await apiFetch(`${TDS_LIST_PATH[which]}?client_id=${encodeURIComponent(clientId)}&limit=${TDS_REGISTER_WINDOW_MAX}`);
  if (!r.success) throw new Error(r.error ?? `Couldn't load TDS ${which}.`);
  const win = readWindow<Record<string, unknown>>(r.data, which, TDS_REGISTER_WINDOW_MAX);
  if (!win) throw new Error(`The TDS ${which} came back in a form this screen cannot read.`);
  return { rows: win.rows, hasMore: win.hasMore, payload: r.data as Record<string, unknown> };
}

function rupees(paise: number) {
  // D5: two decimals. `toLocaleString("en-IN")` with no options
  // defaults to maximumFractionDigits 3 and minimumFractionDigits 0, so a
  // paise figure came out as ₹1,18,000.5 — and with Math.floor/trunc in
  // front of it, as ₹1,18,000 with the paise gone. A column where some rows
  // carry paise and some do not cannot be added up by eye.
  return formatPaise(paise);
}

type TDSTab = "dashboard" | "deductions" | "challans" | "returns" | "form26as" | "certificates" | "lower_deduction" | "declarations" | "own_statements";

/** One thing the challan mapping could not settle — domain/tds/challan_mapping.py.
 *  `message` is the server's own wording and is rendered as it arrives; the
 *  two amounts are alternatives, one per gap code. */
/** One row of `tds_lower_deduction_certificates` (migration 359). */
interface LowerDeductionRow {
  id: string;
  vendor_id: string;
  section: string;
  certificate_no: string;
  /** Basis points — 0.5% is 50, and a NIL certificate is 0. */
  rate_bps: number | string;
  valid_from: string;
  valid_to: string;
  /** The amount the certificate states (Rule 213(8)(a) of the 2026 Rules; printed on a 1962 one): a ceiling on the sum credited
   *  or paid, not on the tax. */
  ceiling_paise: number | string;
  notes: string | null;
}

interface ChallanGap {
  code: string;
  message: string;
  section?: string;
  shortfall_paise?: number;
  surplus_paise?: number;
}

const STATUS_COLORS: Record<string, string> = {
  pending: "bg-ps-muted text-ps-body",
  prepared: "bg-state-attention-surface text-state-attention",
  ca_approved: "bg-state-ready-surface text-state-ready",
  filed: "bg-state-ready-surface text-state-ready",
  draft: "bg-ps-muted text-ps-body",
};

// The raw column value ("ca_approved") rendered unformatted where
// STATUS_COLORS above is used to badge it. A missing key falls back to the
// raw value itself — better than a blank badge for a status this map has not
// been taught yet.
const STATUS_LABEL: Record<string, string> = {
  pending: "Pending",
  prepared: "Prepared",
  ca_approved: "CA Approved",
  filed: "Filed",
  draft: "Draft",
};

const KYC_COLORS: Record<string, string> = {
  active: "bg-state-ready-surface text-state-ready",
  pending: "bg-state-attention-surface text-state-attention",
  expired: "bg-state-problem-surface text-state-problem",
};

// ── Dashboard ──────────────────────────────────────────────────────────────

function TDSDashboard({ clientId }: { clientId: string }) {
  // Recording the client's turnover for the s.194Q buyer test asks `tds` `compute`, as the route does (POST-A-612).
  const { can } = usePermissions();
  const mayCompute = can("tds", "compute");
  const mayWrite = can("tds", "write");
  const [summary, setSummary] = useState<{
    total_challans: number; total_deposited_paise: number;
    total_returns: number; total_certificates: number;
  } | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        // The four figures are the server's, counted over every row the client has (POST-A-293): the tab used to read three tables
        // itself over PostgREST, where the caller's client assignment never runs, and add them up here.
        const r = await apiFetch(`/api/tds-workspace/?client_id=${encodeURIComponent(clientId)}`);
        if (cancelled) return;
        const s = r?.success ? r.data?.summary : null;
        const figures: unknown[] = s ? [s.total_challans, s.total_deposited_paise, s.total_returns, s.total_certificates] : [];
        if (figures.length !== 4 || !figures.every((n): n is number => typeof n === "number" && Number.isFinite(n))) {
          setSummary(null);            // renders "Failed to load TDS dashboard."; an unknown is never shown as a zero
          return;
        }
        const [total_challans, total_deposited_paise, total_returns, total_certificates] = figures as number[];
        setSummary({ total_challans, total_deposited_paise, total_returns, total_certificates });
      } catch {
        if (!cancelled) setSummary(null);   // renders "Failed to load TDS dashboard."
      } finally {
        // Guarded by `cancelled` so a superseded effect does not lower the flag
        // the effect that replaced it has just raised.
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [clientId]);

  if (loading) return <DashboardSkeleton cards={4} />;
  if (!summary) return <p className="text-sm text-state-problem">Failed to load TDS dashboard.</p>;

  return (
    <div className="space-y-4">
    {/* The next deposit and statement of each kind, from the calendar's own records (POST-A-688): the four counts below say
        nothing about November's deposit falling due on 7 December. */}
    <NextDuePanel clientId={clientId} area="tds" />
    <div className="grid grid-cols-2 gap-4 max-sm:grid-cols-1">
      <div className="rounded border p-4 bg-brand-surface">
        <p className="text-xs text-ps-label">Total Challans</p>
        <p className="text-2xl font-bold">{summary.total_challans}</p>
      </div>
      <div className="rounded border p-4 bg-state-ready-surface">
        <p className="text-xs text-ps-label">Total Deposited</p>
        <p className="text-2xl font-bold">{rupees(summary.total_deposited_paise)}</p>
      </div>
      <div className="rounded border p-4 bg-state-attention-surface">
        <p className="text-xs text-ps-label">TDS Returns</p>
        <p className="text-2xl font-bold">{summary.total_returns}</p>
      </div>
      <div className="rounded border p-4 bg-ps-bg">
        <p className="text-xs text-ps-label">Certificates</p>
        <p className="text-2xl font-bold">{summary.total_certificates}</p>
      </div>
    </div>
    <BuyerTurnoverPanel clientId={clientId} apiFetch={apiFetch} mayRecord={mayCompute} />
    <EarlierInTheYearPanel clientId={clientId} apiFetch={apiFetch} mayRecord={mayCompute} mayRemove={mayWrite} />
    </div>
  );
}

// ── Deductions ─────────────────────────────────────────────────────────────

function DeductionsTab({ clientId }: { clientId: string }) {
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no deductions recorded".
  const [loadError, setLoadError] = useState<string | null>(null);
  // The server stopped the list at its ceiling and said so.
  const [more, setMore] = useState(false);

  const load = useCallback(() => {
    setLoading(true);
    loadTdsWindow(clientId, "deductions")
      .then(({ rows, hasMore }) => { setRows(rows); setMore(hasMore); setLoadError(null); })
      .catch((e) => { setRows([]); setMore(false); setLoadError(failureSentence(e, "Couldn't load TDS deductions. Please try again.", "read")); })
      .finally(() => setLoading(false));
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  return (
    <div className="space-y-4">
      <h3 className="font-medium">TDS Deductions Register</h3>
      <ListWindowNotice hasMore={more} what={`the latest ${rows.length} deductions`} limit={rows.length} maxLimit={rows.length} />
      {loading ? <TableSkeleton cols={6} bare /> : (
        <div className="ps-table-scroll">
          <table className="w-full text-sm border-collapse">
            <thead>
              <tr className="bg-ps-bg text-left">
                <th className="px-3 py-2 border-b">Date</th>
                <th className="px-3 py-2 border-b">Party</th>
                <th className="px-3 py-2 border-b">Section</th>
                <th className="px-3 py-2 border-b">Taxable</th>
                <th className="px-3 py-2 border-b">TDS</th>
                <th className="px-3 py-2 border-b">Quarter</th>
              </tr>
            </thead>
            <tbody>
              {/* The COLUMNS OF `tds_deductions` (migration 014), which is what
                  GET /api/tds-workspace/deductions returns with select("*").
                  This read `deduction_date`, `taxable_amount_paise` and
                  `tds_amount_paise`, none of which exist, so every row showed a
                  blank date and ₹0.00 twice — a register of real deductions
                  reading as a register of nothing. PostgREST returns a bigint as
                  a string, hence Number(). */}
              {rows.map((r, i) => (
                <tr key={(r.id as string) ?? i} className="border-b hover:bg-ps-bg">
                  <td className="px-3 py-2">{formatDate(r.transaction_date as string | null | undefined)}</td>
                  <td className="px-3 py-2">{(r.deductee_name as string | null | undefined) ?? "—"}</td>
                  <td className="px-3 py-2 font-mono text-xs">§{r.section as string}</td>
                  <td className="px-3 py-2">{rupees(Number(r.payment_amount_paise ?? 0))}</td>
                  <td className="px-3 py-2">{rupees(Number(r.tds_paise ?? 0))}</td>
                  <td className="px-3 py-2">{(r.quarter as string | null | undefined) ?? "—"}</td>
                </tr>
              ))}
              {loadError ? (
                <tr><td colSpan={6} className="px-3 py-6 text-center"><div>
                  <p className="text-sm text-state-problem font-medium">{loadError}</p>
                  <button onClick={load} className="mt-2 text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">Retry</button>
                </div></td></tr>
              ) : rows.length === 0 && (
                <tr><td colSpan={6}>
                  <EmptyState
                    className="py-6"
                    title="No deductions recorded"
                    description="A deduction is listed here when a purchase bill or vendor payment of this client carries TDS, or when one is typed on the firm's TDS screen against this client."
                  />
                </td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ── Challans ───────────────────────────────────────────────────────────────

// `deduction_month` (POST-A-267): on a salary challan, the wage month (YYYY-MM) whose tax it deposits; blank on any other. The server
// refuses it on another section or outside the challan's quarter, in words, and says what it closed on the compliance calendar.
const EMPTY_CHALLAN_FORM = { challan_no: "", challan_date: "", bsr_code: "", section: "", amount_rupees: "", surcharge_rupees: "", interest_rupees: "", penalty_rupees: "", financial_year: "", quarter: "", minor_head: "", deduction_month: "" };

function ChallansTab({ clientId }: { clientId: string }) {
  // Recording a challan or a certificate and preparing a return ask `tds` `compute`; a Reviewer's is read only (POST-A-455).
  const mayCompute = usePermissions().can("tds", "compute");
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no challans yet".
  const [loadError, setLoadError] = useState<string | null>(null);
  // The server stopped the list at its ceiling and said so.
  const [more, setMore] = useState(false);
  const [showNew, setShowNew] = useState(false);
  // amount in RUPEES, converted at the boundary — a CA depositing ₹1,24,500 of
  // TDS should type 124500, not 12450000.
  const [form, setForm] = useState({ ...EMPTY_CHALLAN_FORM });
  // The date on the challan is REQUIRED, and was typed as plain text: a mistyped one reached the server, whose refusal this form ignored while it closed
  // and cleared itself as though the challan was recorded (PRE-A-015).
  const dates = useDateProblems();
  // A sentence about what a BOX holds is said once a save has been tried and withdrawn the moment the box is right. A blank box is not an unreadable one, and its sentence is
  // derived from the box too (it goes the moment something is typed): it is said through the same latch and not copied into the answer, where it stayed. The date is REQUIRED
  // and said in its own words; the other text a challan is known by (the bank's record is found by its BSR code and serial number, and a deduction by its section) was stored as
  // empty text when skipped, since the columns are NOT NULL, which a blank satisfies: only that something was typed is judged here, as at the server. In the order of the boxes.
  const challanMissing = !form.challan_date ? "Challan date: enter the date on the challan."
    : !form.challan_no.trim() ? "Challan number: enter the serial number printed on the challan."
    : !form.bsr_code.trim() ? "BSR code: enter the code of the bank branch printed on the challan."
    : !form.section.trim() ? "TDS section: enter the section this challan pays, for example 194C."
    : !form.financial_year.trim() ? "Financial year: enter it as 2026-27."
    : !form.quarter ? "Quarter: choose the quarter whose tax this challan pays."
    : !form.minor_head ? "Minor head: choose the one printed on the challan." : null;
  const refusal = useDateRefusal(dates.first ?? challanMissing);
  // Why the last Save was refused (this screen's own sentence or the server's). The form stays open with it, and with what was typed.
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  // What recording the challan did to the compliance calendar, in the server's words (the monthly deposit it closed, or the one it left open and why). The
  // answer carried this all along and the form threw it away; the firm-level TDS screen shows it in the same words.
  const [calendarAnswers, setCalendarAnswers] = useState<CalendarAnswer[] | null>(null);

  function openForm() {
    // Not while it is open (the button stays on screen above it), and a form opened for a second challan holds nothing of the first.
    if (showNew) return;
    setForm({ ...EMPTY_CHALLAN_FORM });
    setSaveError(null);
    refusal.clear();
    setShowNew(true);
  }
  function closeForm() {
    setShowNew(false);
    setSaveError(null);
    refusal.clear();
    setForm({ ...EMPTY_CHALLAN_FORM });
  }

  const load = useCallback(() => {
    setLoading(true);
    loadTdsWindow(clientId, "challans")
      .then(({ rows, hasMore }) => { setRows(rows); setMore(hasMore); setLoadError(null); })
      .catch((e) => { setRows([]); setMore(false); setLoadError(failureSentence(e, "Couldn't load TDS challans. Please try again.", "read")); })
      .finally(() => setLoading(false));
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  async function saveNew() {
    setSaveError(null);
    if (dates.first ?? challanMissing) { refusal.refuse(); return; }
    // Rupees typed, integer paise sent, through the exact parser rather than
    // parseInt (which would read "1,24,500" as 1) or Math.round(x * 100).
    const { amount_rupees, surcharge_rupees, interest_rupees, penalty_rupees, minor_head, ...challan } = form;
    const [amount, surcharge, interest, penalty] = [amount_rupees, surcharge_rupees, interest_rupees, penalty_rupees].map(paiseFromRupeeInput);
    if (amount === null || amount < 0 || surcharge === null || interest === null || penalty === null) {
      toast({ title: "Each amount must be a non-negative amount in rupees, e.g. 124500 or 124500.50.", variant: "destructive" });
      return;
    }
    setSaving(true);
    try {
      // THE RESULT IS READ. It was awaited and dropped, so a refusal closed the form, emptied it, and the challan the CA believed was recorded was not.
      const res = await apiFetch("/api/tds-workspace/challans", {
        method: "POST",
        body: JSON.stringify({ ...challan, client_id: clientId, amount_paise: amount, surcharge_paise: surcharge, interest_paise: interest, penalty_paise: penalty,
          minor_head: minor_head === "400" ? "400" : "200" } satisfies Body<"POST /api/tds-workspace/challans">),
      });
      if (!res?.success) {
        setSaveError(res?.error ?? "The challan was not recorded.");
        return;
      }
      const answered = res.data?.compliance_obligations;
      setCalendarAnswers(Array.isArray(answered) ? (answered as CalendarAnswer[]) : null);
      closeForm();
      load();
    } catch (e) {
      setSaveError(failureSentence(e, "The challan was not recorded.", "write"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="font-medium">TDS Challans</h3>
        {mayCompute && (
          <button onClick={openForm}
            className="text-sm px-3 py-1 bg-gold text-brand-dark rounded hover:bg-gold-hover">
            + New Challan
          </button>
        )}
      </div>

      {/* What recording a challan did to the compliance calendar, in the server's words; the tone is attention only for a month the server left open. */}
      <div role="status" className="space-y-2 empty:!mt-0">
        {calendarAnswers && calendarAnswers.length > 0 && (
          <>
            <Callout tone={calendarAnswers.some((a) => a.needs_action) ? "attention" : "note"}
              title="Challan recorded. What became of the monthly deposits on the compliance calendar:">
              <ul className="list-disc pl-5 space-y-1">
                {calendarAnswers.map((a, i) => <li key={`${a.month ?? "all"}-${i}`}>{a.message}</li>)}
              </ul>
            </Callout>
            <button type="button" onClick={() => setCalendarAnswers(null)} className="text-xs text-ps-label underline">Dismiss</button>
          </>
        )}
      </div>

      {showNew && (
        <div className="border rounded p-4 bg-ps-bg space-y-3">
          <p className="text-sm font-medium">New TDS Challan</p>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            {[
              { key: "challan_no", placeholder: "Challan No." },
              { key: "challan_date", placeholder: "Challan date", date: true },
              { key: "bsr_code", placeholder: "BSR Code (7 digits)" },
              { key: "section", placeholder: "Section (e.g. 194C, or 206C for TCS)" },
              { key: "amount_rupees", placeholder: "Amount (₹)" },
              { key: "surcharge_rupees", placeholder: "Of it, surcharge (₹), if any" },
              { key: "interest_rupees", placeholder: "Of it, interest (₹), if any" },
              { key: "penalty_rupees", placeholder: "Of it, late-filing fee (₹), if any" },
              { key: "financial_year", placeholder: "FY (e.g. 2025-26)" },
              { key: "deduction_month", placeholder: "Wage month, salary challans only (e.g. 2025-07)" },
            ].map(({ key, placeholder, date }: { key: string; placeholder: string; date?: boolean }) => date ? (
              // The one date box: a typed "07/10/2026" is read by the one rule and sent as the ISO date. That it is a day, and not after today in India, is judged here,
              // as at the server: the bank has taken the tax by the day the challan is dated. How far back it may go is the period lock's, and nothing in this screen knows.
              <label key={key} className="text-xs text-ps-label flex flex-col gap-1">
                Challan date
                <DateInput id="tds-client-challan-date" value={form.challan_date} notAfter={todayIstISO()}
                  onChange={(v) => setForm((f) => ({ ...f, challan_date: v }))}
                  onStateChange={dates.watch("challan", "Challan date", { afterMax: true })}
                  className="py-1.5" />
              </label>
            ) : (
              <Input key={key} placeholder={placeholder} aria-label={placeholder}
                value={(form as Record<string, string>)[key]}
                onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))}
                className="py-1.5 w-auto" />
            ))}
            <Select aria-label="Quarter" value={form.quarter} onChange={(e) => setForm((f) => ({ ...f, quarter: e.target.value }))}
              className="py-1.5 w-auto">
              <option value="">Quarter</option>
              {["Q1", "Q2", "Q3", "Q4"].map((q) => <option key={q}>{q}</option>)}
            </Select>
            <Select aria-label="Minor head" value={form.minor_head} onChange={(e) => setForm((f) => ({ ...f, minor_head: e.target.value }))} className="py-1.5 w-auto">
              <option value="">Minor head</option>
              {(["200", "400"] as const).map((h) => <option key={h} value={h}>{MINOR_HEAD_LABEL[h]}</option>)}
            </Select>
          </div>
          {(saveError || refusal.shown) && <p role="alert" className="text-xs text-state-problem">{saveError || refusal.shown}</p>}
          <div className="flex gap-2">
            <Button variant="plain" size="none" onClick={saveNew} disabled={saving}
              className="px-3 py-1 bg-gold text-brand-dark rounded text-sm disabled:opacity-50">{saving ? "Saving…" : "Save"}</Button>
            {/* Held while a request is out, so a late answer cannot act on a form opened for another challan. */}
            <button onClick={closeForm} disabled={saving} className="px-3 py-1 border rounded text-sm disabled:opacity-50">Cancel</button>
          </div>
        </div>
      )}

      <ListWindowNotice hasMore={more} what={`the latest ${rows.length} challans`} limit={rows.length} maxLimit={rows.length} />
      {loading ? <TableSkeleton cols={7} bare /> : (
        <div className="ps-table-scroll">
          <table className="w-full text-sm border-collapse">
            <thead>
              <tr className="bg-ps-bg text-left">
                <th className="px-3 py-2 border-b">Challan No.</th>
                <th className="px-3 py-2 border-b">Date</th>
                <th className="px-3 py-2 border-b">BSR Code</th>
                <th className="px-3 py-2 border-b">Section</th>
                <th className="px-3 py-2 border-b">Amount</th>
                <th className="px-3 py-2 border-b">Quarter</th>
                <th className="px-3 py-2 border-b">Minor head</th>
                <th className="px-3 py-2 border-b">Papers</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id as string} className="border-b hover:bg-ps-bg">
                  <td className="px-3 py-2 font-mono text-xs">{r.challan_no as string}</td>
                  <td className="px-3 py-2">{formatDate(r.payment_date as string)}</td>
                  <td className="px-3 py-2 font-mono text-xs">{r.bsr_code as string}</td>
                  <td className="px-3 py-2">§{r.section as string}</td>
                  <td className="px-3 py-2">{rupees((r.total_paise as number) ?? 0)}</td>
                  <td className="px-3 py-2">{r.quarter as string}</td>
                  <td className="px-3 py-2 text-xs text-ps-label">{minorHeadLabel(r.minor_head)}</td>
                  <td className="px-3 py-2"><PapersButton kind="tds-challan" recordId={r.id as string} label={(r.challan_no as string) || (r.bsr_code as string) || ""} /></td>
                </tr>
              ))}
              {loadError ? (
                <tr><td colSpan={8} className="px-3 py-6 text-center"><div>
                  <p className="text-sm text-state-problem font-medium">{loadError}</p>
                  <button onClick={load} className="mt-2 text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">Retry</button>
                </div></td></tr>
              ) : rows.length === 0 && (
                <tr><td colSpan={8}>
                  <EmptyState
                    className="py-8"
                    title="No challans yet"
                    description="A challan is one deposit of tax withheld, with its BSR code, date and serial number. Record each deposit so a quarter's statement can be matched to it."
                    action={
                      <EmptyStateActions>
                        <EmptyStateAction requires={["tds", "compute"]} label="New Challan"
                          onClick={openForm} />
                      </EmptyStateActions>
                    }
                  />
                </td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ── Returns ────────────────────────────────────────────────────────────────

function ReturnsTab({ clientId }: { clientId: string }) {
  // Prepare asks `tds` `compute` (an Executive and above) and CA Approve asks `tds` `approve` (a Manager or a Partner);
  // both were drawn to every member and came back refused (POST-A-455).
  const { can: canDo, resolved: permissionsResolved, readOnly } = usePermissions();
  // Read in Reports (11-12-2026, IST), nobody is shown a write, so no sentence says it is held back from them.
  const permissionsRead = permissionsResolved && !readOnly;
  const mayCompute = canDo("tds", "compute");
  const mayApprove = canDo("tds", "approve");
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no TDS returns yet".
  const [loadError, setLoadError] = useState<string | null>(null);
  // The server stopped the list at its ceiling and said so.
  const [more, setMore] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState<Omit<NewReturn, "client_id">>({ return_type: "26Q", quarter: "Q1", financial_year: "" });

  // No filing walk-through is offered for a TDS statement: no software can file one, so the owner retired it on 16-12-2026
  // (POST-A-476). The CA files on the portal and records it here.

  const [showCompute, setShowCompute] = useState(false);
  const [computeForm, setComputeForm] = useState<Pick<BuiltReturn, "return_type" | "financial_year"> & { quarter: Quarter; tan: string; deductor_name: string; deductor_pan: string; deductor_address: string }>({
    return_type: "26Q", quarter: "Q1", financial_year: "",
    tan: "", deductor_name: "", deductor_pan: "", deductor_address: "",
  });
  /** THE DEDUCTOR BLOCK, READ RATHER THAN RE-TYPED (TDS-28).
   *
   *  `client_statutory_identity.tan` exists (migration 325, created for
   *  exactly this) and the client carries its own PAN, legal name and postal
   *  address. The server has read all four since the block stopped being
   *  invented — `domain/tds/deductor.resolve` — and nothing SERVED them, so
   *  these four boxes opened blank and the CA typed the TAN, the legal name
   *  and the PAN every quarter, for every client. A figure the system holds
   *  and asks for anyway is a figure that will eventually be typed
   *  differently, and a quarter filed under a mistyped TAN is filed against
   *  somebody else's account.
   *
   *  Still EDITABLE: `_deductor_for` lets a caller-supplied value win, and a
   *  client whose registered details are mid-change needs that. What changes
   *  is that the CA corrects a figure instead of recalling one. */
  const [deductorGaps, setDeductorGaps] = useState<{ code: string; message: string }[]>([]);
  const [deductorLoading, setDeductorLoading] = useState(false);

  const loadDeductor = useCallback(async () => {
    setDeductorLoading(true);
    try {
      const r = await apiFetch(`/api/tds/deductor?client_id=${clientId}`);
      if (!r.success) throw new Error(r.error ?? "");
      const d = r.data as {
        resolved: boolean; tan: string; deductor_name: string;
        deductor_pan: string; deductor_address: string;
        statutory_gaps: { code: string; message: string }[];
      };
      setDeductorGaps(d.statutory_gaps ?? []);
      // Only where the CA has not already typed over it: reopening the panel
      // must not discard a correction they made a moment ago.
      setComputeForm(f => ({
        ...f,
        tan: f.tan || d.tan || "",
        deductor_name: f.deductor_name || d.deductor_name || "",
        deductor_pan: f.deductor_pan || d.deductor_pan || "",
        deductor_address: f.deductor_address || d.deductor_address || "",
      }));
    } catch {
      // A failed read is not "no TAN recorded" — leave the boxes as they are
      // and let the server's own refusal say what is missing at Compute.
      setDeductorGaps([]);
    } finally {
      setDeductorLoading(false);
    }
  }, [clientId]);
  const [computing, setComputing] = useState(false);
  const [computeResult, setComputeResult] = useState<Record<string, unknown> | null>(null);
  const [computeError, setComputeError] = useState<string | null>(null);
  const [savingComputed, setSavingComputed] = useState(false);
  // THE ANSWERS ARE READ (POST-A-391). The three writes of this tab were awaited and dropped, so a refusal closed the form, closed the dialog or changed nothing, and looked like a
  // button that does nothing or, worse, like a statement that was saved. Each sentence is said where the button that raised it is.
  const [newError, setNewError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);
  // The server held a statement back as incomplete and said the CA may record it anyway (POST-A-402): the statement, what was asked for, and the
  // server's sentence. The flag is sent only by the CA's second press ("Record it anyway"), never by the code and never on a first press.
  const [heldBack, setHeldBack] = useState<{ id: string; status: string; sentence: string } | null>(null);
  const [saveComputedError, setSaveComputedError] = useState<string | null>(null);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = computing || savingComputed;

  const load = useCallback(() => {
    setLoading(true);
    loadTdsWindow(clientId, "returns")
      // A refusal of a row action is about the list as it stood: a list read again (after a return was created, say) is not what it was said about, and
      // neither is a question the server asked about one of its rows (POST-A-402).
      .then(({ rows, hasMore }) => { setRows(rows); setMore(hasMore); setLoadError(null); setStatusError(null); setHeldBack(null); })
      .catch((e) => { setRows([]); setMore(false); setLoadError(failureSentence(e, "Couldn't load TDS returns. Please try again.", "read")); })
      .finally(() => setLoading(false));
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  // The three boxes that choose WHICH statement is computed (the form, the quarter, the year). A result on the screen was computed for the old choice, and saving it
  // under the new one stored a 26Q's figures as a 24Q statement (found by the independent read of POST-A-391): a change empties it, and the boxes are held while a
  // compute or a save is out, so a late answer cannot land on a choice it was not computed for.
  function chooseStatement(patch: Partial<typeof computeForm>) {
    setComputeForm((f) => ({ ...f, ...patch }));
    setComputeResult(null);
    setSaveComputedError(null);
  }

  async function saveNew() {
    setNewError(null);
    setCreating(true);
    try {
      const res = await apiFetch("/api/tds-workspace/returns", {
        method: "POST",
        body: JSON.stringify({ ...form, client_id: clientId } satisfies Body<"POST /api/tds-workspace/returns">),
      });
      if (!res?.success) {
        setNewError(res?.error ?? "The return was not created.");
        return;
      }
      setShowNew(false);
      load();
    } catch (e) {
      setNewError(failureSentence(e, "The return was not created.", "write"));
    } finally {
      setCreating(false);
    }
  }

  async function updateStatus(id: string, status: string, recordAnyway = false) {
    setStatusError(null);
    setHeldBack(null);
    try {
      const res = await apiFetch(`/api/tds-workspace/returns/${id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status, ca_approved: true, ...(recordAnyway ? { acknowledge_incomplete: true } : {}) } satisfies Body<"PATCH /api/tds-workspace/returns/{return_id}/status">),
      });
      // A statement the product holds back as incomplete, with the server's marker that the CA may record it anyway, is ASKED about (the second
      // confirmation below the table) and not shown as a failure (POST-A-402); any other refusal is said as it always was. The source guard holds
      // this exact shape: the detour returns before anything is said, closed or read again.
      if (!res?.success) {
        const marker = res?.data as { can_record_anyway?: unknown } | null | undefined;
        if (marker?.can_record_anyway === true && res?.error) {
          setHeldBack({ id, status, sentence: res.error });
          return;
        }
        setStatusError(res?.error ?? "The return's status was not changed.");
        return;
      }
      load();
    } catch (e) {
      setStatusError(failureSentence(e, "The return's status was not changed.", "write"));
    }
  }

  // IT Act §194 series (26Q) / §192 (24Q) — derived ENTIRELY from posted
  // purchase bills / finalized payroll runs and reconciled to the GL "TDS
  // Payable" / "TDS Payable - Salary" control accounts
  // (services/tds_return_service.py). All computation is server-side; the
  // frontend only displays the result (CLAUDE.md: zero business logic in
  // the frontend).
  async function computeFromBooks() {
    setComputing(true);
    setComputeError(null);
    setComputeResult(null);
    setSaveComputedError(null);
    // One endpoint per statement, chosen by what the CA picked — never by the
    // browser inspecting the books. Rule 31A(1) routes a deduction by the
    // PAYEE's residency, and the server decides that from the vendor master.
    const asked = {
      client_id: clientId,
      financial_year: computeForm.financial_year,
      quarter: computeForm.quarter,
      tan: computeForm.tan,
      deductor_name: computeForm.deductor_name,
      deductor_pan: computeForm.deductor_pan,
      deductor_address: computeForm.deductor_address,
    };
    const ask = {
      "24Q": () => apiFetch("/api/tds/24q/from-books", { method: "POST", body: JSON.stringify(asked satisfies Body<"POST /api/tds/24q/from-books">) }, "read"),
      "26Q": () => apiFetch("/api/tds/26q/from-books", { method: "POST", body: JSON.stringify(asked satisfies Body<"POST /api/tds/26q/from-books">) }, "read"),
      "27EQ": () => apiFetch("/api/tds/27eq/from-books", { method: "POST", body: JSON.stringify(asked satisfies Body<"POST /api/tds/27eq/from-books">) }, "read"),
      "27Q": () => apiFetch("/api/tds/27q/from-books", { method: "POST", body: JSON.stringify(asked satisfies Body<"POST /api/tds/27q/from-books">) }, "read"),
    };
    // A request that FAILS (a dropped connection, a proxy's page that arrives as a 200 and is not JSON, which `res.json()` rejects) is caught and said in the dialog, and the hold is released in
    // a `finally`: without them the dialog stayed on "Computing…" with Compute held until the page was loaded again (POST-A-403).
    try {
      const r = await ask[computeForm.return_type]();
      if (r.success) setComputeResult(r.data as Record<string, unknown>);
      else setComputeError(r.error ?? `Couldn't compute Form ${computeForm.return_type} from books.`);
    } catch (e) {
      setComputeError(failureSentence(e, `Couldn't compute Form ${computeForm.return_type} from books.`, "read"));
    } finally {
      setComputing(false);
    }
  }

  async function saveComputed() {
    if (!computeResult) return;
    setSavingComputed(true);
    setSaveComputedError(null);
    try {
      // Built again and kept by the server, from the same boxes (they are held while a result is on the screen): the figures shown here are not sent back
      // to be saved, so what is kept is never what a browser said it was (POST-B-328).
      const res = await apiFetch("/api/tds-workspace/returns/build", {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId,
          return_type: computeForm.return_type,
          quarter: computeForm.quarter,
          financial_year: computeForm.financial_year,
          tan: computeForm.tan,
          deductor_name: computeForm.deductor_name,
          deductor_pan: computeForm.deductor_pan,
          deductor_address: computeForm.deductor_address,
        } satisfies Body<"POST /api/tds-workspace/returns/build">),
      });
      if (!res?.success) {
        // The dialog stays open with the computed statement in it: closing on a refusal lost it and read as a statement that was saved.
        setSaveComputedError(res?.error ?? "The statement was not saved.");
        return;
      }
      setShowCompute(false);
      setComputeResult(null);
      setComputeError(null);
      load();
    } catch (e) {
      setSaveComputedError(failureSentence(e, "The statement was not saved.", "write"));
    } finally {
      setSavingComputed(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="font-medium">TDS Returns</h3>
        {mayCompute && (
          <div className="flex gap-2">
            <button onClick={() => { setShowCompute(true); loadDeductor(); }}
              className="text-sm px-3 py-1 border border-brand-light text-brand rounded hover:bg-brand-surface">
              Compute from Books
            </button>
            <button onClick={() => setShowNew(true)}
              className="text-sm px-3 py-1 bg-gold text-brand-dark rounded hover:bg-gold-hover">
              + New Return
            </button>
          </div>
        )}
      </div>

      {showCompute && (
        <div className="border rounded p-4 bg-ps-bg space-y-3">
          <p className="text-sm font-medium">Compute TDS Return from Books</p>
          <p className="text-xs text-ps-label">
            26Q derives from posted purchase bills and vendor advances; 27Q from the
            same books, for payments to non-residents (Rule 31A(1)(b)(i)); 24Q from
            finalized payroll runs. From FY 2026-27 the three are Forms 140, 144 and 138 (rule 219(1)). 27EQ is the tax collected from
            buyers, from the sales invoices that carry TCS; it is built from FY 2026-27 on, as Form 143. Each reconciles its total to the
            General Ledger.
          </p>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <Select aria-label="Return type" value={computeForm.return_type} onChange={(e) => chooseStatement({ return_type: e.target.value as BuiltReturn["return_type"] })} disabled={actionInFlight}
              className="py-1.5 w-auto">
              <option value="26Q">26Q (Form 140 from FY 2026-27) — Vendor / Non-Salary (residents)</option>
              <option value="27Q">27Q (Form 144 from FY 2026-27) — Payments to Non-Residents</option>
              <option value="24Q">24Q (Form 138 from FY 2026-27) — Salary</option>
              <option value="27EQ">27EQ (Form 143 from FY 2026-27) — Tax collected from buyers (TCS)</option>
            </Select>
            <Select aria-label="Quarter" value={computeForm.quarter} onChange={(e) => chooseStatement({ quarter: e.target.value as Quarter })} disabled={actionInFlight}
              className="py-1.5 w-auto">
              {["Q1", "Q2", "Q3", "Q4"].map((q) => <option key={q}>{q}</option>)}
            </Select>
            <Input placeholder="FY (e.g. 2025-26)" aria-label="Financial year (for example 2025-26)" value={computeForm.financial_year} disabled={actionInFlight}
              onChange={(e) => chooseStatement({ financial_year: e.target.value })}
              className="py-1.5 w-auto" />
            <Input placeholder="TAN (10 chars)" aria-label="TAN (10 characters)" value={computeForm.tan}
              onChange={(e) => setComputeForm((f) => ({ ...f, tan: e.target.value.toUpperCase() }))}
              className="font-mono py-1.5 w-auto" />
            <Input placeholder="Deductor Name" aria-label="Deductor name" value={computeForm.deductor_name}
              onChange={(e) => setComputeForm((f) => ({ ...f, deductor_name: e.target.value }))}
              className="py-1.5 w-auto" />
            <Input placeholder="Deductor PAN" aria-label="Deductor PAN" value={computeForm.deductor_pan}
              onChange={(e) => setComputeForm((f) => ({ ...f, deductor_pan: e.target.value.toUpperCase() }))}
              className="font-mono py-1.5 w-auto" />
            <Input placeholder="Deductor Address" aria-label="Deductor address" value={computeForm.deductor_address}
              onChange={(e) => setComputeForm((f) => ({ ...f, deductor_address: e.target.value }))}
              className="col-span-2 max-sm:col-span-1 py-1.5 w-auto" />
          </div>
          {deductorLoading && (
            <LoadingRegion label="Reading the deductor details on file"><SkeletonText lines={3} /></LoadingRegion>
          )}
          {deductorGaps.length > 0 && (
            <div className="text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2 space-y-1">
              <p className="font-medium">
                The deductor block is not complete on file, so these boxes could not be
                pre-filled. Record it once against the client and every quarter reads it.
              </p>
              {deductorGaps.map(g => <p key={g.code}>{g.message}</p>)}
            </div>
          )}
          {computeError && <p role="alert" className="text-state-problem text-sm">{computeError}</p>}
          <div className="flex gap-2">
            <Button variant="plain" size="none" onClick={computeFromBooks}
              disabled={actionInFlight || !computeForm.financial_year || !computeForm.tan || !computeForm.deductor_name || !computeForm.deductor_pan}
              className="px-3 py-1 bg-gold text-brand-dark rounded text-sm disabled:opacity-50">
              {computing ? "Computing…" : "Compute"}
            </Button>
            <button onClick={() => { setShowCompute(false); setComputeResult(null); setComputeError(null); setSaveComputedError(null); }} disabled={savingComputed}
              className="px-3 py-1 border rounded text-sm disabled:opacity-50">Cancel</button>
          </div>

          {computeResult && (() => {
            const rec = computeResult.reconciliation as Record<string, unknown>;
            const matched = Boolean(rec?.matched);
            const accountFound = Boolean(rec?.account_found);
            const words = statementWords(computeForm.return_type);
            return (
              <div className="border-t pt-3 space-y-2">
                <div className={`text-sm px-3 py-2 rounded ${matched ? "bg-state-ready-surface text-state-ready" : "bg-state-attention-surface text-state-attention"}`}>
                  {!accountFound
                    // The server's sentence when it has one (POST-A-083): two accounts that could each be the salary TDS
                    // account are named there, and "couldn't find" would be false.
                    ? (typeof rec?.account_note === "string" && rec.account_note
                      ? `⚠ ${rec.account_note} Reconciliation skipped.`
                      : `⚠ Couldn't find the ${computeForm.return_type === "27EQ" ? "TCS" : "TDS"} Payable control account in the Chart of Accounts — reconciliation skipped.`)
                    : matched ? (rec.typed_paise ? "✓ The purchase bills and advances reconcile to the General Ledger" : "✓ Reconciled to the General Ledger")
                    : "⚠ Does not reconcile to the General Ledger — review before saving"}
                  {/* The server's own figure (POST-A-078): typed deductions are in the totals below, and nothing records which journal, if any, carries them, so they are outside this check. */}
                  {accountFound && Boolean(rec.typed_paise) && (
                    <span className="block mt-1 text-xs">
                      The {rupees(rec.typed_paise as number)} of tax on deductions typed on the TDS screen is outside this check: nothing records which journal, if any, carries it.
                    </span>
                  )}
                  {accountFound && !matched && (
                    <span className="block mt-1 text-xs">
                      Books: {rupees((rec.books_paise as number) ?? 0)} vs Ledger: {rupees((rec.ledger_paise as number) ?? 0)}
                      {" "}(diff {rupees((rec.difference_paise as number) ?? 0)})
                    </span>
                  )}
                </div>
                <div className="grid grid-cols-3 gap-3 text-sm max-sm:grid-cols-1">
                  <div><p className="text-xs text-ps-label">{words.people}</p><p className="font-medium">{computeResult.deductee_count as number}</p></div>
                  <div><p className="text-xs text-ps-label">{words.taken}</p><p className="font-medium">{rupees(computeResult.total_tds_deducted_paise as number)}</p></div>
                  <div><p className="text-xs text-ps-label">{words.deposited}</p><p className="font-medium">{rupees(computeResult.total_tds_deposited_paise as number)}</p></div>
                </div>
                {/* 27Q reports tax, SURCHARGE and CESS in three columns, because
                    §195 charges at the rates in force under Part II of the First
                    Schedule with §115A and those carry a surcharge ladder and a
                    4% cess the resident series does not. Shown only where they
                    exist — 26Q and 24Q have no such columns. */}
                {computeForm.return_type === "27Q" && (
                  <div className="grid grid-cols-3 gap-3 text-sm max-sm:grid-cols-1">
                    <div><p className="text-xs text-ps-label">Surcharge</p><p className="font-medium">{rupees((computeResult.total_surcharge_paise as number) ?? 0)}</p></div>
                    <div><p className="text-xs text-ps-label">Cess</p><p className="font-medium">{rupees((computeResult.total_cess_paise as number) ?? 0)}</p></div>
                    <div>
                      <p className="text-xs text-ps-label">Nil remittances</p>
                      <p className="font-medium">{(computeResult.nil_deduction_count as number) ?? 0}</p>
                    </div>
                  </div>
                )}
                {((computeResult.validation_errors as string[]) ?? []).length > 0 && (
                  <div className="space-y-1">
                    {(computeResult.validation_errors as string[]).map((e, i) => (
                      <p key={i} className="text-xs text-state-problem">⚠ {e}</p>
                    ))}
                  </div>
                )}
                {/* WHAT THE CHALLAN MAPPING COULD NOT SETTLE (TDS-06). Not a
                    validation error — the return is assembled and the figures
                    are right — but a deductee left without a challan is a 26AS
                    entry that will read 'U' (unmatched) and a §201(1A) exposure,
                    and it has to be seen BEFORE filing rather than after a
                    notice. The sentences are the server's
                    (domain/tds/challan_mapping.py); a screen that reworded them
                    would be a second place describing one gap. */}
                {(() => {
                  // WHAT 26Q LEFT OUT, AND WHERE IT WENT. The server has always
                  // reported this and no screen read it: a total that quietly
                  // drops between one quarter and the next is what nobody
                  // notices until a notice arrives. It now names a return that
                  // exists (TDS-09).
                  const ex = computeResult.excluded_non_resident as
                    { bill_count?: number; tds_paise?: number; reason?: string } | undefined;
                  if (!ex?.bill_count) return null;
                  return (
                    <p className="text-xs text-ps-body bg-brand-surface border border-brand-light rounded px-3 py-2">
                      {ex.bill_count} payment{ex.bill_count === 1 ? "" : "s"} to a
                      non-resident, withholding {rupees(ex.tds_paise ?? 0)}, {" "}
                      {ex.bill_count === 1 ? "is" : "are"} not on this return. {ex.reason}
                    </p>
                  );
                })()}
                {/* AND THE DEDUCTIONS TYPED ON THE TDS SCREEN (POST-A-078): a 26Q built from the books carries them as deductee rows beside the
                    purchase bills' and advances', outside the ledger tie-out above (no journal stands behind them), and leaves out a typed row recorded
                    for another statement. The server names both (a 26Q only; a 24Q or 27Q sends no key and gets no note). */}
                <TypedDeductionsOnStatementNote raw={computeResult.typed_on_statement} />
                <TypedDeductionsNote raw={computeResult.excluded_typed} />
                <NothingDeductedNote raw={computeResult.nothing_deducted} />
                <OldBooksNote note={computeResult.old_books_note} />
                {((computeResult.challan_gaps as ChallanGap[]) ?? []).length > 0 && (
                  <div className="space-y-1 bg-state-attention-surface border border-state-attention-border rounded px-3 py-2">
                    {(computeResult.challan_gaps as ChallanGap[]).map((g, i) => (
                      <p key={i} className="text-xs text-state-attention">
                        ⚠ <span className="font-medium">
                          {g.section ? `§${g.section}: ` : ""}
                        </span>
                        {g.message}
                        {typeof g.shortfall_paise === "number" && g.shortfall_paise > 0
                          ? ` Not covered: ${rupees(g.shortfall_paise)}.` : ""}
                        {typeof g.surplus_paise === "number" && g.surplus_paise > 0
                          ? ` Unaccounted on the challans: ${rupees(g.surplus_paise)}.` : ""}
                      </p>
                    ))}
                  </div>
                )}
                {/* How the statement is furnished on the department's side (POST-A-476), for the statement just computed: the
                    result is cleared whenever the form, the quarter or the year changes, so these three are the result's own. */}
                <StatementPack financialYear={computeForm.financial_year} quarter={computeForm.quarter}
                  routingKey={computeForm.return_type} />
                <StatementFilePanel clientId={clientId} financialYear={computeForm.financial_year} quarter={computeForm.quarter}
                  returnType={computeForm.return_type} />
                {saveComputedError && <p role="alert" className="text-xs text-state-problem">{saveComputedError}</p>}
                <Button variant="plain" size="none" onClick={saveComputed} disabled={actionInFlight}
                  className="px-3 py-1 bg-state-ready hover:bg-state-ready/90 text-white rounded text-sm disabled:opacity-50">
                  {savingComputed ? "Saving…" : "Save as Draft"}
                </Button>
              </div>
            );
          })()}
        </div>
      )}

      {showNew && (
        <div className="border rounded p-4 bg-ps-bg space-y-3">
          <p className="text-sm font-medium">New TDS Return</p>
          <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
            <Select aria-label="Return type" value={form.return_type} onChange={(e) => setForm((f) => ({ ...f, return_type: e.target.value as NewReturn["return_type"] }))}
              className="py-1.5 w-auto">
              {["24Q", "26Q", "27Q"].map((t) => <option key={t}>{t}</option>)}
            </Select>
            <Select aria-label="Quarter" value={form.quarter} onChange={(e) => setForm((f) => ({ ...f, quarter: e.target.value as Quarter }))}
              className="py-1.5 w-auto">
              {["Q1", "Q2", "Q3", "Q4"].map((q) => <option key={q}>{q}</option>)}
            </Select>
            <Input placeholder="FY (e.g. 2025-26)" aria-label="Financial year (for example 2025-26)" value={form.financial_year}
              onChange={(e) => setForm((f) => ({ ...f, financial_year: e.target.value }))}
              className="py-1.5 w-auto" />
          </div>
          {newError && <p role="alert" className="text-xs text-state-problem">{newError}</p>}
          <div className="flex gap-2">
            <Button variant="plain" size="none" onClick={saveNew} disabled={creating} className="px-3 py-1 bg-gold text-brand-dark rounded text-sm disabled:opacity-50">{creating ? "Saving…" : "Save"}</Button>
            <button onClick={() => { setShowNew(false); setNewError(null); }} disabled={creating} className="px-3 py-1 border rounded text-sm disabled:opacity-50">Cancel</button>
          </div>
        </div>
      )}

      {statusError && <p role="alert" className="text-xs text-state-problem">{statusError}</p>}
      {heldBack && (
        <RecordAnywayAsk sentence={heldBack.sentence} what={heldBack.status === "filed" ? "filed" : "CA approved"}
          onConfirm={() => updateStatus(heldBack.id, heldBack.status, true)} onLeave={() => setHeldBack(null)} />
      )}
      <ListWindowNotice hasMore={more} what={`the latest ${rows.length} returns`} limit={rows.length} maxLimit={rows.length} />
      {loading ? <TableSkeleton cols={6} bare /> : (
        <div className="ps-table-scroll">
          <table className="w-full text-sm border-collapse">
            <thead>
              <tr className="bg-ps-bg text-left">
                <th className="px-3 py-2 border-b">Type</th>
                <th className="px-3 py-2 border-b">Quarter</th>
                <th className="px-3 py-2 border-b">FY</th>
                <th className="px-3 py-2 border-b">Due Date</th>
                <th className="px-3 py-2 border-b">Status</th>
                <th className="px-3 py-2 border-b">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id as string} className="border-b hover:bg-ps-bg">
                  {/* statement_form is the Act's own vocabulary translated at
                      the boundary (e.g. "Form 140 (26Q)" for an FY2026-27+
                      period under the Income-tax Act 2025 renumbering) —
                      return_type stays the stored routing key underneath and is
                      never itself what a CA should read off this screen. Falls
                      back to the raw key only for a row saved before this field
                      existed on the response. */}
                  <td className="px-3 py-2 font-medium">
                    {(r.statement_form as string) ?? (r.return_type as string)}
                  </td>
                  <td className="px-3 py-2">{r.quarter as string}</td>
                  <td className="px-3 py-2">{r.financial_year as string}</td>
                  <td className="px-3 py-2 text-xs">{formatDate(r.due_date as string | null)}</td>
                  <td className="px-3 py-2">
                    <span className={`text-xs px-2 py-0.5 rounded-full ${STATUS_COLORS[r.status as string] ?? ""}`}>
                      {STATUS_LABEL[r.status as string] ?? (r.status as string)}
                    </span>
                  </td>
                  <td className="px-3 py-2 space-x-2">
                    {r.status === "pending" && mayCompute && (
                      <Button variant="plain" size="none" onClick={() => updateStatus(r.id as string, "prepared")}
                        className="text-xs px-2 py-0.5 border rounded hover:bg-ps-muted">Prepare</Button>
                    )}
                    {r.status === "prepared" && mayApprove && (
                      <Button variant="plain" size="none" onClick={() => updateStatus(r.id as string, "ca_approved")}
                        className="text-xs px-2 py-0.5 border rounded hover:bg-state-ready-surface text-state-ready">CA Approve</Button>
                    )}
                    {r.status === "prepared" && permissionsRead && !mayApprove && (
                      <span className="text-xs text-ps-label">Approving it needs permission to approve TDS statements, so the button is not shown to you</span>
                    )}
                  </td>
                </tr>
              ))}
              {loadError ? (
                <tr><td colSpan={6} className="px-3 py-6 text-center"><div>
                  <p className="text-sm text-state-problem font-medium">{loadError}</p>
                  <button onClick={load} className="mt-2 text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">Retry</button>
                </div></td></tr>
              ) : rows.length === 0 && (
                <tr><td colSpan={6}>
                  <EmptyState
                    className="py-8"
                    title="No TDS returns yet"
                    description="A return is one quarter's statement of tax deducted. Compute it from the books, then take the prepared figures to the portal; nothing is filed from here."
                    action={
                      <EmptyStateActions>
                        <EmptyStateAction requires={["tds", "compute"]} label="Compute from Books"
                          onClick={() => { setShowCompute(true); loadDeductor(); }} />
                        <EmptyStateAction requires={["tds", "compute"]} variant="secondary" label="New Return"
                          onClick={() => setShowNew(true)} />
                      </EmptyStateActions>
                    }
                  />
                </td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/** One bucket of the comparison. Outside the screen, so typing in the form above does not build it afresh. */
function ReconRows({ title, tone, rows }: {
  title: string; tone: string; rows: Record<string, unknown>[];
}) {
  if (rows.length === 0) return null;
  return (
    <div className="space-y-1">
      <p className={`text-xs font-medium ${tone}`}>{title} · {rows.length}</p>
      {rows.map((m, i) => (
        <div key={i} className="text-xs text-ps-body border rounded p-2">
          <span className="font-mono">
            PAN {(m.key as string[])?.[0] || "—"} §{(m.key as string[])?.[1]}
          </span>
          {" — "}
          Register: {rupees(m.book_paise as number)}, 26AS: {rupees(m.form26as_paise as number)}
          {(m.diff_paise as number) ? `, Diff: ${rupees(m.diff_paise as number)}` : ""}
          {m.reason ? (
            <p className="text-2xs text-ps-label mt-0.5">{m.reason as string}</p>
          ) : null}
        </div>
      ))}
    </div>
  );
}

// ── 26AS Reconciliation ────────────────────────────────────────────────────

function Form26ASTab({ clientId }: { clientId: string }) {
  // Reconciling a 26AS and recording a §197 certificate ask `tds` `compute`; a Reviewer's access is read only (POST-A-455).
  const mayCompute = usePermissions().can("tds", "compute");
  const [fy, setFy] = useState(currentFinancialYearLabel());
  // One row per deductee line of Form 26AS, as the CA reads it off the portal (POST-A-668): PAN, section, amount in rupees.
  const [rows26as, setRows26as] = useState<{ pan: string; section: string; amount: string }[]>([{ pan: "", section: "", amount: "" }]);
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // THE PORTAL SIDE ONLY (TDS-21). This textarea used to say "paste 26AS JSON
  // with 'tds_entries' and 'book_deductions' arrays" — it asked the CA to hand
  // over the register the reconciliation is checking, which the platform holds
  // in tds_deductions. The server reads it now; sending a book side is ignored
  // and the response says so.
  async function upload() {
    setError(null);
    // The rows a CA typed, read before anything is sent: an amount the one reader cannot read is named and refused, never sent
    // as nothing (POST-A-668). A row with nothing in it is left out.
    const filled = rows26as.filter((r) => r.pan.trim() || r.section.trim() || r.amount.trim());
    const unreadable = unreadableBoxesSentence(filled.map((r, i): TypedBox => [`Row ${i + 1} amount`, r.amount]));
    if (unreadable) { setError(unreadable); return; }
    if (filled.length === 0) { setError("Add at least one row from Form 26AS: the deductee's PAN, the section and the amount."); return; }
    const raw_data = { tds_entries: filled.map((r) => ({ pan: r.pan.trim().toUpperCase(), section: r.section.trim(),
      amount_paise: paiseFromRupeeInput(r.amount) })) };
    setLoading(true);
    try {
      const resp = await apiFetch("/api/tds-workspace/form26as/upload", {
        // It carries the whole Form 26AS: the long bound (POST-A-470).
        signal: AbortSignal.timeout(LONG_REQUEST_BOUND_MS),
        method: "POST",
        body: JSON.stringify({ client_id: clientId, financial_year: fy, raw_data } satisfies Body<"POST /api/tds-workspace/form26as/upload">),
      });
      if (resp.success) setResult(resp.data);
      else setError(resp.error ?? "Upload failed");
    } catch (e) {
      setError(failureSentence(e, "Upload failed", "write"));
    } finally {
      setLoading(false);
    }
  }

  const recon = (result?.reconciliation_result ?? null) as Record<string, unknown> | null;
  const summary = (recon?.summary ?? {}) as Record<string, number>;
  const bucket = (k: string) => (recon?.[k] ?? []) as Record<string, unknown>[];

  return (
    <div className="space-y-4">
      <h3 className="font-medium">Form 26AS Reconciliation</h3>
      <p className="text-xs text-ps-label max-w-[80ch]">
        The TDS this client withheld from its own vendors, as each vendor&apos;s Form 26AS
        shows it against this firm&apos;s register. That statement is in the vendor&apos;s own account on the
        portal, not the client&apos;s (IT Act s.285BB with Rule 114-I; s.510 with rule 245, Form No. 168, from tax
        year 2026-27), so type each line from the copy the vendor gives you. The register
        is read from the client&apos;s own TDS deductions for the year, not from what
        you type.
      </p>
      <div className="space-y-3">
        <YearPicker value={fy} onChange={setFy} />
        {/* NO SPECIMEN PAN, even as a placeholder: a screen must not carry a statutory identifier it could send
            (scripts/no-screen-invents-a-statutory-identifier.test.ts). The rows are what Form 26AS shows per deductee. */}
        <div className="space-y-2" data-form26as-rows="">
          {rows26as.map((r, i) => (
            <div key={i} className="grid grid-cols-[1fr_11rem_9rem_auto] gap-2 max-sm:grid-cols-1">
              <Input aria-label={`Row ${i + 1} deductee PAN`} value={r.pan} placeholder="Deductee PAN" autoCapitalize="characters"
                onChange={(e) => setRows26as((rs) => rs.map((x, j) => (j === i ? { ...x, pan: e.target.value } : x)))}
                className="font-mono" />
              <Input aria-label={`Row ${i + 1} section`} value={r.section} placeholder="Section, e.g. 194C"
                onChange={(e) => setRows26as((rs) => rs.map((x, j) => (j === i ? { ...x, section: e.target.value } : x)))} />
              <Input aria-label={`Row ${i + 1} amount (₹)`} value={r.amount} placeholder="Amount (₹)" inputMode="decimal"
                onChange={(e) => setRows26as((rs) => rs.map((x, j) => (j === i ? { ...x, amount: e.target.value } : x)))}
                className="text-right" />
              <button type="button" onClick={() => setRows26as((rs) => (rs.length > 1 ? rs.filter((_, j) => j !== i) : rs))}
                className="text-xs text-ps-label hover:text-ps-ink">Remove</button>
            </div>
          ))}
          <button type="button" onClick={() => setRows26as((rs) => [...rs, { pan: "", section: "", amount: "" }])}
            className="text-xs text-link">+ Add a row</button>
        </div>
        {error && <p className="text-state-problem text-sm">{error}</p>}
        {mayCompute && (
          <Button variant="plain" size="none" onClick={upload} disabled={loading || !fy}
            className="px-4 py-2 bg-gold text-brand-dark rounded text-sm disabled:opacity-50">
            {loading ? "Reconciling…" : "Reconcile"}
          </Button>
        )}
      </div>

      {recon && (
        <div className="border rounded p-4 space-y-3">
          <p className="font-medium text-sm">Reconciliation Result</p>
          <div className="flex flex-wrap gap-4 text-sm">
            <span className="text-state-ready">✓ Matched: {summary.matched_count ?? 0}</span>
            <span className="text-state-attention">⚠ Amount differs: {summary.mismatch_count ?? 0}</span>
            <span className="text-state-problem">✗ Not in the register: {summary.missing_in_books_count ?? 0}</span>
            <span className="text-state-problem">✗ Not in 26AS: {summary.missing_count ?? 0}</span>
            {(summary.no_pan_count ?? 0) > 0 && (
              <span className="text-ps-label">No PAN: {summary.no_pan_count}</span>
            )}
          </div>
          <p className="text-xs text-ps-label">
            26AS {rupees(summary.total_26as_paise ?? 0)} against a register of{" "}
            {rupees(summary.total_books_paise ?? 0)}
            {(summary.net_variance_paise ?? 0) !== 0
              ? ` — the portal shows ${rupees(Math.abs(summary.net_variance_paise ?? 0))} ${
                  (summary.net_variance_paise ?? 0) > 0 ? "more" : "less"}`
              : " — they agree"}.
          </p>
          <ReconRows title="Amount differs" tone="text-state-attention" rows={bucket("mismatched")} />
          <ReconRows title="On the portal, not in the register" tone="text-state-problem"
            rows={bucket("missing_in_books")} />
          <ReconRows title="In the register, not on the portal" tone="text-state-problem"
            rows={bucket("missing_in_26as")} />
          <ReconRows title="No deductee PAN — cannot be looked up" tone="text-ps-label"
            rows={bucket("no_pan")} />
        </div>
      )}
    </div>
  );
}

/** The certificates issued for each quarter's statement (Rule 31(3) and 37D(3); Rule 215(1), Table Sl. Nos. 2 and 4 from FY 2026-27). */
const QUARTERLY_CERTIFICATES: readonly string[] = ["16A", "27D"];

// ── Certificates ───────────────────────────────────────────────────────────

function CertificatesTab({ clientId }: { clientId: string }) {
  // Recording a challan or a certificate and preparing a return ask `tds` `compute`; a Reviewer's is read only (POST-A-455).
  const mayCompute = usePermissions().can("tds", "compute");
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no certificates generated".
  const [loadError, setLoadError] = useState<string | null>(null);
  // The server stopped the list at its ceiling and said so.
  const [more, setMore] = useState(false);
  const [showNew, setShowNew] = useState(false);
  // "16A", not "Form 16A". migration 037's CHECK on tds_certificates accepts
  // '16','16A','16B','16C' and nothing else, so every draft this screen ever
  // generated was rejected by the database — and the router's `except
  // Exception` turned that into an HTTP 200 saying success: false, which
  // saveNew did not read (TDS-04). The label the CA sees comes back from the
  // server, in the FY's own vocabulary.
  const [form, setForm] = useState({ deductee_pan: "", deductee_name: "", financial_year: "", certificate_type: "16A", section: "", tds_amount_rupees: "", quarter: "Q1" });
  const [saveError, setSaveError] = useState<string | null>(null);

  const load = useCallback(() => {
    setLoading(true);
    loadTdsWindow(clientId, "certificates")
      .then(({ rows, hasMore }) => { setRows(rows); setMore(hasMore); setLoadError(null); })
      .catch((e) => { setRows([]); setMore(false); setLoadError(failureSentence(e, "Couldn't load TDS certificates. Please try again.", "read")); })
      .finally(() => setLoading(false));
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  async function saveNew() {
    const { tds_amount_rupees, ...certificate } = form;
    const tdsAmount = paiseFromRupeeInput(tds_amount_rupees);
    if (tdsAmount === null || tdsAmount < 0) {
      toast({ title: "TDS amount must be a non-negative amount in rupees, e.g. 12450 or 12450.50.", variant: "destructive" });
      return;
    }
    // CHECK res.success. This router answered a refusal as HTTP 200 with
    // {success: false, error} until POST-A-033, and this page's fetch still
    // hands an error status back in that shape, so an unchecked call closes the
    // panel and reloads an unchanged list — which is exactly how a constraint
    // violation looked like a successful save for as long as this screen existed.
    setSaveError(null);
    try {
      const res = await apiFetch("/api/tds-workspace/certificates", {
        method: "POST",
        // A non-salary certificate, and one of tax collected, is for a quarter's statement, so it names its quarter;
        // Form 16 is annual and sends none (the server refuses a quarter on it).
        body: JSON.stringify({ ...certificate, quarter: QUARTERLY_CERTIFICATES.includes(form.certificate_type) ? (form.quarter as Quarter) : null, client_id: clientId,
                               tds_amount_paise: tdsAmount } satisfies Body<"POST /api/tds-workspace/certificates">),
      });
      if (!res.success) { setSaveError(res.error ?? "Could not record the certificate."); return; }
    } catch (e) {
      setSaveError(failureSentence(e, "Could not record the certificate.", "write"));
      return;
    }
    setShowNew(false);
    load();
  }

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="font-medium">Certificate register (Forms 16, 16A and 27D; Forms 130, 131 and 133 from FY 2026-27)</h3>
        {mayCompute && (
          <button onClick={() => setShowNew(true)}
            className="text-sm px-3 py-1 bg-gold text-brand-dark rounded hover:bg-gold-hover">
            + Record certificate
          </button>
        )}
      </div>
      {/* The register entry is ALL this creates. No certificate document is
          produced here — Form 16 / 16A (Form 130 / 131 from FY 2026-27) are
          generated and downloaded from TRACES — and a button reading
          "Generate" over a row that holds a PAN, a section and an amount told
          a CA one had been drafted (TDS-INCOME-TAX-33). IT Act §203 makes the
          deductor responsible for issuing the certificate. */}
      <div className="rounded border p-3 bg-state-attention-surface text-xs text-state-attention">
        ⚠ This records a certificate in your register so you can track it. {PRODUCT_NAME} does not
        produce the certificate itself: generate Form 16, 16A or 27D (Form 130, 131 or 133 from FY 2026-27) on TRACES, sign and issue it, then
        record it here. IT Act §203.
      </div>

      {showNew && (
        <div className="border rounded p-4 bg-ps-bg space-y-3">
          <p className="text-sm font-medium">Record a certificate</p>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            {[
              { key: "deductee_pan", placeholder: "Deductee PAN" },
              { key: "deductee_name", placeholder: "Deductee Name" },
              { key: "financial_year", placeholder: "FY (e.g. 2025-26)" },
              { key: "section", placeholder: "Section (e.g. 194C)" },
              { key: "tds_amount_rupees", placeholder: "TDS Amount (₹)" },
            ].map(({ key, placeholder }) => (
              <Input key={key} placeholder={placeholder} aria-label={placeholder}
                value={(form as Record<string, string>)[key]}
                onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))}
                className="py-1.5 w-auto" />
            ))}
            <Select aria-label="Certificate type" value={form.certificate_type}
              onChange={(e) => setForm((f) => ({ ...f, certificate_type: e.target.value }))}
              className="py-1.5 w-auto">
              {/* The VALUE is the stored key; the label is what a CA calls it.
                  From FY 2026-27 the server returns Form 130 / Form 131 for
                  these same keys (CBDT Notification 22/2026), which is why the
                  table below renders certificate_form and not this text. */}
              <option value="16">Form 16 (Form 130 from FY 2026-27) — salary</option>
              <option value="16A">Form 16A (Form 131 from FY 2026-27) — non-salary</option>
              <option value="27D">Form 27D (Form 133 from FY 2026-27) — tax collected from a buyer</option>
            </Select>
            {QUARTERLY_CERTIFICATES.includes(form.certificate_type) && (
              <Select aria-label="Quarter" value={form.quarter}
                onChange={(e) => setForm((f) => ({ ...f, quarter: e.target.value }))}
                className="py-1.5 w-auto">
                {["Q1", "Q2", "Q3", "Q4"].map((q) => <option key={q} value={q}>{q}</option>)}
              </Select>
            )}
          </div>
          {saveError && <p className="text-sm text-state-problem">{saveError}</p>}
          <div className="flex gap-2">
            <Button variant="plain" size="none" onClick={saveNew} className="px-3 py-1 bg-gold text-brand-dark rounded text-sm">Record certificate</Button>
            <button onClick={() => setShowNew(false)} className="px-3 py-1 border rounded text-sm">Cancel</button>
          </div>
        </div>
      )}

      <ListWindowNotice hasMore={more} what={`the latest ${rows.length} certificates`} limit={rows.length} maxLimit={rows.length} />
      {loading ? <TableSkeleton cols={7} bare /> : (
        <div className="ps-table-scroll">
          <table className="w-full text-sm border-collapse">
            <thead>
              <tr className="bg-ps-bg text-left">
                <th className="px-3 py-2 border-b">Type</th>
                <th className="px-3 py-2 border-b">Deductee</th>
                <th className="px-3 py-2 border-b">PAN</th>
                <th className="px-3 py-2 border-b">FY</th>
                <th className="px-3 py-2 border-b">Quarter</th>
                <th className="px-3 py-2 border-b">TDS</th>
                <th className="px-3 py-2 border-b">Status</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id as string} className="border-b hover:bg-ps-bg">
                  {/* The form's name in ITS OWN period. The register holds
                      several years at once and the stored '16A' is Form 16A for
                      2025-26 and Form 131 for 2026-27; the server derives it per
                      row from domain/tds/vocabulary.py. The note says what ELSE
                      changed — Form 130's three parts; 131 is quarterly as 16A was. */}
                  <td className="px-3 py-2">
                    Form {(r.certificate_form as string) ?? (r.certificate_type as string)}
                    {r.certificate_note ? (
                      <span className="block text-2xs text-state-attention">{r.certificate_note as string}</span>
                    ) : null}
                  </td>
                  <td className="px-3 py-2">{r.deductee_name as string}</td>
                  <td className="px-3 py-2 font-mono text-xs">{r.deductee_pan as string}</td>
                  <td className="px-3 py-2">{r.financial_year as string}</td>
                  <td className="px-3 py-2">{(r.quarter as string | null | undefined) ?? "Year"}</td>
                  <td className="px-3 py-2">{rupees((r.tds_deducted_paise as number) ?? 0)}</td>
                  <td className="px-3 py-2">
                    <span className={`text-xs px-2 py-0.5 rounded-full ${KYC_COLORS["pending"]}`}>
                      Recorded — issue from TRACES
                    </span>
                  </td>
                </tr>
              ))}
              {loadError ? (
                <tr><td colSpan={7} className="px-3 py-6 text-center"><div>
                  <p className="text-sm text-state-problem font-medium">{loadError}</p>
                  <button onClick={load} className="mt-2 text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">Retry</button>
                </div></td></tr>
              ) : rows.length === 0 && (
                <tr><td colSpan={7}>
                  <EmptyState
                    className="py-8"
                    title="No certificates recorded"
                    description="This register records the Form 16, 16A and 27D certificates (Forms 130, 131 and 133 from FY 2026-27) given to the people the tax was taken from. The certificate itself is generated on TRACES; here you record that it was issued."
                    action={
                      <EmptyStateActions>
                        <EmptyStateAction requires={["tds", "compute"]} label="Record Certificate"
                          onClick={() => setShowNew(true)} />
                      </EmptyStateActions>
                    }
                  />
                </td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ── Main Page ──────────────────────────────────────────────────────────────

const TABS: { id: TDSTab; label: string }[] = [
  { id: "dashboard", label: "Dashboard" },
  { id: "deductions", label: "Deductions" },
  { id: "challans", label: "Challans" },
  { id: "returns", label: "Returns" },
  { id: "form26as", label: "26AS Recon" },
  { id: "certificates", label: "Certificates" },
  // The two are opposite directions and the labels say so. "Certificates"
  // holds Form 16/16A — what the CLIENT issues to the people it deducted
  // from. This one holds §197 certificates the client RECEIVES from its
  // vendors, which lower what the client withholds.
  { id: "lower_deduction", label: "§197 Certificates" },
  // The declarations a payee gives the client so that no tax is deducted (Forms 15G and 15H, Form No. 121 from 2026-27).
  { id: "declarations", label: "15G / 15H / 121" },
  // What a payer deducts with no TAN and files by itself: Forms 26QB to 26QE, Form 141 from 1 April 2026 (POST-A-592).
  { id: "own_statements", label: "Property, rent and large payments" },
];

export default function TDSWorkspacePage({ embedded = false }: { embedded?: boolean } = {}) {
  const { clientId } = useClientNav();
  const [tab, setTab] = useState<TDSTab>("dashboard");

  if (!clientId || clientId === "_placeholder") {
    return <p className="text-sm text-ps-label p-4 sm:p-6">Select a client to view TDS workspace.</p>;
  }

  return (
    // `embedded`: drawn inside Reports to be read (11-12-2026, IST), under Reports' own heading, so its title and margin go.
    <div className={embedded ? "space-y-6" : "p-4 sm:p-6 space-y-6"}>
      <div className={embedded ? "hidden" : "flex items-center justify-between"}>
        <div className="flex flex-wrap items-baseline gap-x-3">
          <h2 className="text-xl font-semibold">TDS Compliance Workspace</h2>
          <HowThisScreenWorks />
        </div>
        <Badge variant="outline" className="text-state-attention border-state-attention-border bg-state-attention-surface text-xs">
          CA Review Required before filing
        </Badge>
      </div>

      <div className="flex gap-1 border-b ps-tabs">
        {TABS.map((t) => (
          <button key={t.id} onClick={() => setTab(t.id)}
            className={`px-4 py-2 text-sm font-medium border-b-2 transition-colors ${
              tab === t.id
                ? "border-brand text-brand"
                : "border-transparent text-ps-label hover:text-ps-body"
            }`}>
            {t.label}
          </button>
        ))}
      </div>

      <div>
        {tab === "dashboard" && <TDSDashboard clientId={clientId} />}
        {tab === "deductions" && <DeductionsTab clientId={clientId} />}
        {tab === "challans" && <ChallansTab clientId={clientId} />}
        {tab === "returns" && <ReturnsTab clientId={clientId} />}
        {tab === "form26as" && <Form26ASTab clientId={clientId} />}
        {tab === "certificates" && <CertificatesTab clientId={clientId} />}
        {tab === "lower_deduction" && <LowerDeductionTab clientId={clientId} />}
        {tab === "declarations" && <DeclarationsTab clientId={clientId} apiFetch={apiFetch} />}
        {tab === "own_statements" && <OwnStatementsTab clientId={clientId} />}
      </div>
    </div>
  );
}


/** IT Act §197 lower-deduction certificates, per vendor per section.
 *
 *  WHY A SCREEN AND NOT A FIELD ON THE VENDOR
 *      §197(1) lets the Assessing Officer certify a lower rate "or no
 *      deduction of tax", and the certificate states an AMOUNT and a PERIOD as
 *      well as a rate (Rule 28AA(3) and Rule 213(7) and (8) of the 2026 Rules,
 *      read 18-12-2026; POST-A-389). A bare percentage on the vendor master
 *      carries none of that, which is why PUR-06 deleted `vendors.tds_rate_bps`
 *      from the vendor form rather than honouring it: a CA typed 1%, saw "1.0%"
 *      in the list, and every bill deducted 2%.
 *
 *  NOTHING IS COMPUTED HERE. The engine decides which certificate is in force,
 *  how much of its ceiling is left and what that means for a bill
 *  (services/vendor_tds.py with domain/tds/lower_deduction.py). This records
 *  the four facts and shows them back.
 */
function LowerDeductionTab({ clientId }: { clientId: string }) {
  // Reconciling a 26AS and recording a §197 certificate ask `tds` `compute`; a Reviewer's access is read only (POST-A-455).
  const mayCompute = usePermissions().can("tds", "compute");
  const [rows, setRows] = useState<LowerDeductionRow[]>([]);
  const [vendors, setVendors] = useState<{ id: string; name: string }[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  // The server stopped the list at its ceiling and said so.
  const [more, setMore] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  // The validity period is what the lower rate applies within, and both ends are required: text that is not a date read as blank and said
  // "enter the validity period" about boxes that held one (frontend_ux-19). The boxes are only on the page while the form is open.
  const certDates = useDateProblems();
  const [form, setForm] = useState({
    vendor_id: "", section: "", certificate_no: "",
    rate_percent: "", valid_from: "", valid_to: "", ceiling_rupees: "",
  });
  // WHICH SECTIONS THIS SCREEN MAY OFFER IS A SERVER QUESTION, and it was a
  // hardcoded list here until the backend guard caught it. Two facts decide it
  // — §197(1)'s own list of provisions, and whether the RATE ENGINE holds the
  // section at all — and both live in apps/api. Offering §194M because §197
  // reaches it would let a CA record a certificate against a section no bill
  // can ever be computed for, which is exactly what
  // tests/test_a_section_the_engine_cannot_answer_for_is_refused.py exists to
  // stop on the vendor master.
  const [sections, setSections] = useState<string[]>([]);
  const [notPriced, setNotPriced] = useState<string[]>([]);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      // The certificates and the suppliers the form offers come from one server read (POST-A-293): the tab used to read
      // `tds_lower_deduction_certificates` and `vendors` itself over PostgREST, where the caller's client assignment never runs.
      const [certs, secs] = await Promise.all([
        loadTdsWindow(clientId, "lower_deduction_certificates"),
        apiFetch("/api/tds/sections"),
      ]);
      setRows(certs.rows as unknown as LowerDeductionRow[]);
      setMore(certs.hasMore);
      const offered = certs.payload.vendors;
      if (!Array.isArray(offered)) throw new Error("The suppliers came back in a form this screen cannot read.");
      setVendors(offered as { id: string; name: string }[]);
      const payload = secs?.success
        ? (secs.data as {
            sections?: { section: string; section_197_eligible?: boolean }[];
            section_197_not_priced?: string[];
          })
        : null;
      const eligible = (payload?.sections ?? [])
        .filter((s) => s.section_197_eligible).map((s) => s.section);
      setSections(eligible);
      setNotPriced(payload?.section_197_not_priced ?? []);
      setForm((f) => (f.section || eligible.length === 0 ? f : { ...f, section: eligible[0] }));
      setLoadError(null);
    } catch {
      setRows([]);
      setMore(false);
      setLoadError("Couldn't load §197 certificates. Please try again.");
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  async function saveNew() {
    setSaveError(null);
    // bpsFromPercentInput is the ONE parser for a typed percentage, the same
    // rule lib/money/rupeeInput.ts states for amounts: 0.5 must become 50 bps
    // and "0.5%" or "half" must become nothing at all.
    const rateBps = bpsFromPercentInput(form.rate_percent);
    const ceiling = paiseFromRupeeInput(form.ceiling_rupees);
    if (!form.vendor_id) { setSaveError("Choose the vendor the certificate is for."); return; }
    if (!form.section) { setSaveError("Choose the section the certificate was issued under."); return; }
    if (!form.certificate_no.trim()) { setSaveError("The certificate number is what the TDS statement reports — it is required."); return; }
    if (rateBps === null || rateBps < 0) { setSaveError("Enter the certified rate as a percentage, e.g. 0.5 — a nil certificate is 0."); return; }
    if (ceiling === null || ceiling <= 0) {
      setSaveError("Enter the amount the certificate applies up to, as stated on it.");
      return;
    }
    if (certDates.first) { certDates.refuseWith(setSaveError); return; }
    if (!form.valid_from || !form.valid_to || form.valid_to < form.valid_from) {
      setSaveError("Enter the validity period. It is the period the certificate states, inside one financial year.");
      return;
    }
    setSaving(true);
    let failure: string | null = null;
    try {
      // The server records it (POST-A-293): the tier, the client, the supplier, the section and every figure are judged there and
      // refused in a sentence, and a duplicate number is a 409. FastAPI answers a refusal as `{ detail }`.
      const res = await apiFetch("/api/tds-workspace/lower-deduction-certificates", {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId, vendor_id: form.vendor_id,
          section: form.section, certificate_no: form.certificate_no.trim(),
          rate_bps: rateBps, valid_from: form.valid_from, valid_to: form.valid_to,
          ceiling_paise: ceiling,
        } satisfies Body<"POST /api/tds-workspace/lower-deduction-certificates">),
      });
      if (!res?.success) {
        failure = res?.error ?? "Couldn't save the certificate.";
      }
    } catch (e) {
      failure = failureSentence(e, "Couldn't save the certificate.", "write");
    } finally {
      setSaving(false);
    }
    if (failure) { setSaveError(failure); return; }
    setShowNew(false);
    setForm({ vendor_id: "", section: "194C", certificate_no: "", rate_percent: "",
              valid_from: "", valid_to: "", ceiling_rupees: "" });
    load();
  }

  const vendorName = (id: string) => vendors.find((v) => v.id === id)?.name ?? "—";

  if (loading) return <TableSkeleton />;

  return (
    <div className="space-y-4">
      <div className="flex justify-between items-center">
        <div>
          <h3 className="font-medium">Lower-Deduction Certificates (§197; section 395(1) of the Income-tax Act 2025 from FY 2026-27)</h3>
          <p className="text-xs text-ps-label mt-0.5">
            What a vendor&apos;s Assessing Officer certified: the rate, the certificate
            number, the period (one financial year at most, Rule 28AA(3); Rule 213(7) from
            2026-27), and the amount it applies up to. Bills and advances to that vendor
            withhold at the certified rate until the amount is used up.
            A certificate cannot be changed or removed from the product once it is recorded, so
            check the number, the rate and the period before you save.
          </p>
        </div>
        {mayCompute && (
          <button onClick={() => { setShowNew((s) => !s); setSaveError(null); }}
            className="text-sm px-3 py-1 bg-gold text-brand-dark rounded hover:bg-gold-hover whitespace-nowrap">
            + Record Certificate
          </button>
        )}
      </div>

      {loadError && <p className="text-sm text-state-problem">{loadError}</p>}
      <ListWindowNotice hasMore={more} what={`the latest ${rows.length} §197 certificates`} limit={rows.length} maxLimit={rows.length} />

      {/* NAMED RATHER THAN SILENTLY ABSENT. §197(1) reaches these too, and this
          product cannot price a bill under them — so a certificate recorded
          against one could never be applied. Saying so is the difference
          between a gap and a mystery. §195 is on the list for a second reason
          as well: even where a certificate is on file, the engine deliberately
          does not combine a certified rate with the §115A / Part II / DTAA
          comparison §195 already requires, and says so on the document. */}
      {notPriced.length > 0 && (
        <p className="text-xs text-ps-label bg-ps-bg border rounded px-3 py-2">
          A certificate can also reach {notPriced.map((s) => `§${s}`).join(", ")}, which this
          product does not price — a certificate recorded against one could not be
          applied to a bill, so it is not offered here.
        </p>
      )}

      {showNew && (
        <div className="border rounded p-4 bg-ps-bg space-y-3">
          {saveError && <p className="text-sm text-state-problem">{saveError}</p>}
          <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
            <Select aria-label="Vendor" value={form.vendor_id} onChange={(e) => setForm((f) => ({ ...f, vendor_id: e.target.value }))}
              className="py-1.5 w-auto">
              <option value="">Vendor…</option>
              {vendors.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
            </Select>
            <Select aria-label="Section" value={form.section} onChange={(e) => setForm((f) => ({ ...f, section: e.target.value }))}
              className="py-1.5 w-auto">
              {sections.length === 0 && <option value="">Section…</option>}
              {sections.map((s) => <option key={s} value={s}>§{s}</option>)}
            </Select>
            <Input placeholder="Certificate no." aria-label="Certificate number" value={form.certificate_no}
              onChange={(e) => setForm((f) => ({ ...f, certificate_no: e.target.value }))}
              className="py-1.5 w-auto" />
            <Input placeholder="Certified rate % (0 for nil)" aria-label="Certified rate in percent (0 for nil)" value={form.rate_percent}
              onChange={(e) => setForm((f) => ({ ...f, rate_percent: e.target.value }))}
              className="py-1.5 w-auto" />
            <DateInput aria-label="Valid from" value={form.valid_from}
              onChange={(v) => setForm((f) => ({ ...f, valid_from: v }))}
              onStateChange={certDates.watch("from", "Valid from")}
              className="py-1.5" />
            <DateInput aria-label="Valid to" anchor={form.valid_from || null} notBefore={form.valid_from || null} value={form.valid_to}
              onChange={(v) => setForm((f) => ({ ...f, valid_to: v }))}
              onStateChange={certDates.watch("to", "Valid to")}
              className="py-1.5" />
            <Input placeholder="Amount it applies up to (₹)" aria-label="Amount the certificate applies up to, in rupees" value={form.ceiling_rupees}
              onChange={(e) => setForm((f) => ({ ...f, ceiling_rupees: e.target.value }))}
              className="col-span-2 max-sm:col-span-1 py-1.5 w-auto" />
          </div>
          <div className="flex gap-2 justify-end">
            <button onClick={() => { setShowNew(false); setSaveError(null); }}
              className="text-sm px-3 py-1 border rounded">Cancel</button>
            <Button variant="plain" size="none" onClick={saveNew} disabled={saving}
              className="text-sm px-3 py-1 bg-state-ready hover:bg-state-ready/90 text-white rounded disabled:opacity-50">
              {saving ? "Saving…" : "Save"}
            </Button>
          </div>
        </div>
      )}

      {rows.length === 0 && !loadError ? (
        <EmptyState
          className="py-8"
          title="No lower-deduction certificates recorded"
          description="Without one, every bill withholds at the full section rate, which is right unless a vendor has produced a certificate."
          action={
            <EmptyStateActions>
              <EmptyStateAction requires={["tds", "compute"]} label="Record Certificate"
                onClick={() => { setShowNew(true); setSaveError(null); }} />
            </EmptyStateActions>
          }
        />
      ) : (
        <div className="ps-table-scroll">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-ps-label border-b bg-ps-bg">
                <th className="py-2">Vendor</th><th>Section</th><th>Certificate</th>
                <th className="text-right">Rate</th><th>Valid</th>
                <th className="text-right">Up to</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.id} className="border-b last:border-0">
                  <td className="py-2">{vendorName(c.vendor_id)}</td>
                  <td>§{c.section}</td>
                  <td className="font-mono text-2xs">{c.certificate_no}</td>
                  <td className="text-right tabular-nums">
                    {Number(c.rate_bps) === 0 ? "Nil" : `${Number(c.rate_bps) / 100}%`}
                  </td>
                  <td className="text-xs">{formatDate(c.valid_from)} → {formatDate(c.valid_to)}</td>
                  <td className="text-right tabular-nums">{rupees(Number(c.ceiling_paise ?? 0))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

