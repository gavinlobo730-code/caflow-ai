"use client";

import { useState, useEffect, useCallback, useRef, useContext } from "react";
import { useSearchParams } from "next/navigation";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import { Badge } from "@/components/ui/badge";
import { HowThisScreenWorks } from "@/components/help/HelpProvider";
import { DashboardSkeleton, TableSkeleton, LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import FilingDemoWizard, { fetchFilingDemoCapabilities } from "@/components/FilingDemoWizard";
import { openedAt } from "@/lib/accounting/sourceDocument";
import { gstPeriodLabel } from "@/lib/gst/period";
import { Gstr1Findings } from "@/components/gst/Gstr1Findings";
import { Gstr1Amendments } from "@/components/gst/Gstr1Amendments";
import { IffPanel } from "@/components/gst/IffPanel";
import { IffLeftOut } from "@/components/gst/IffFurnishedRecord";
import { Gstr3bFindings } from "@/components/gst/Gstr3bFindings";
import { Gstr3bCreditLedger } from "@/components/gst/Gstr3bCreditLedger";
import { Gstr3bPortalStatements } from "@/components/gst/Gstr3bPortalStatements";
import { RegistrationPicker, useRegistrationChoice } from "@/components/gst/RegistrationPicker";
import { withRegistration } from "@/lib/gst/registrationChoice";
import { CashInLedgerBoxes } from "@/components/gst/CashInLedgerBoxes";
import { NO_CASH_TYPED, cashInLedgerBody } from "@/lib/gst/cashInLedger";
import { obligationNote } from "@/lib/compliance/obligationNote";
import { Callout } from "@/components/ui/callout";
import type { DistributorBlock, GLReconciliation, GSTR1AmendmentsBlock, Gstr1TieOutBlock, LateBillRow, LateFilingBlock, PapersBehindTheCredit, ReturnPeriodWindow, ReverseChargeTiming, UndeclarableRow } from "@/lib/data/gst";
import type { ValidationError, PayloadGap, Table13Coverage } from "@/lib/data/gst";
import { arrayOrEmpty } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import type { CreditLedgerBlock, IffQuarterFile, PortalStatementBlock } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { NextDuePanel } from "@/components/compliance/NextDuePanel";
import type { GSTDashboardData } from "@/lib/gst/dashboard";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { usePermissions } from "@/lib/auth/AuthContext";
import { GSTR3BDetailDrawer } from "@/components/gst/Gstr3bDetailDrawer";
import dynamic from "next/dynamic";
import { GstReadOnly, apiFetch, rupees, STATUS_COLORS, UNFILED, LABEL_OF } from "@/components/gst/gstWorkspaceShared";
import type { GSTTab } from "@/components/gst/gstWorkspaceShared";
import { OperatorCashLine } from "@/components/gst/OperatorSupplies";
export { GstReadOnly } from "@/components/gst/gstWorkspaceShared";

// Each is loaded only when it is opened (POST-A-133): it was part of the page's first load, whichever of them a person came for.
const AmendmentsTab = dynamic(() => import("@/components/gst/AmendmentsTab"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the amendments"><SkeletonText lines={4} /></LoadingRegion>,
});
const ItcRegisterTab = dynamic(() => import("@/components/gst/ItcRegisterTab"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the credit register"><SkeletonText lines={4} /></LoadingRegion>,
});
const ItcTimeBarRadar = dynamic(() => import("@/components/gst/ItcTimeBarRadar").then((m) => m.ItcTimeBarRadar), {
  ssr: false, loading: () => <LoadingRegion label="Opening the credit about to lapse"><SkeletonText lines={4} /></LoadingRegion>,
});
const RegistrationsTab = dynamic(() => import("@/components/gst/RegistrationsTab"), {
  ssr: false, loading: () => <LoadingRegion label="Opening the registrations"><SkeletonText lines={4} /></LoadingRegion>,
});
// The three later tabs are loaded when they are opened (POST-A-133): their code is not shipped with the first view.
const GSTR2BTab = dynamic(() => import("@/components/gst/Gstr2bTab"), {
  loading: () => <LoadingRegion label="Loading the 2B reconciliation"><SkeletonText lines={4} /></LoadingRegion>,
});
const FilingHistoryTab = dynamic(() => import("@/components/gst/FilingHistoryTab"), {
  loading: () => <LoadingRegion label="Loading the filing history"><SkeletonText lines={4} /></LoadingRegion>,
});
const ClientAnswers = dynamic(() => import("@/components/client-portal/ClientAnswers").then((m) => m.ClientAnswers), {
  loading: () => <LoadingRegion label="Opening the client's answers"><SkeletonText lines={4} /></LoadingRegion>,
});
const GSTR9Tab = dynamic(() => import("@/components/gst/Gstr9Tab"), {
  loading: () => <LoadingRegion label="Loading the GSTR-9"><SkeletonText lines={4} /></LoadingRegion>,
});

/**
 * Recording that a return was actually filed on the portal — the ARN and the
 * DATE (GST-23).
 *
 * WHAT WAS WRONG
 *     `PATCH /gst-workspace/{gstr1,gstr3b}/{id}/status` has accepted `arn` and
 *     `filed_date` since the columns migration 036 created were finally
 *     written to, and it calls `record_filing`, which writes the
 *     `public.filings` row `journal_period_lock_reason` reads. But no screen
 *     ever sent either field: both tabs PATCHed `{status, ca_approved}` and
 *     nothing more, and the GSTR-1 tab had no submitted step at all — the
 *     chain stopped at ca_approved. So a CA who filed on gst.gov.in had
 *     nowhere to put the acknowledgement, and the period lock was created (if
 *     at all) against no ARN and no real date.
 *
 *     The date matters beyond the record: the period lock quotes it, and a lock dated "whenever somebody got round to recording it" names the
 *     wrong day. It is NOT what the §37(3) correction window is measured from: that window is closed by the ANNUAL return's date
 *     (`compliance_engine.correction_window_closes`, which reads the GSTR-9), so no GSTR-1 or GSTR-3B filing date moves it.
 *
 * WHY IT IS A DIALOG AND NOT AN INLINE BUTTON
 *     Marking a return filed is the act that LOCKS the period. It is worth a
 *     deliberate step with the acknowledgement in front of the CA, and the
 *     ARN is on their screen at that moment, not later.
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This records a filing the CA
 * performed on the portal. It transmits nothing.
 */
function MarkFiledDialog({ period, saving, error, onCancel, onConfirm }: {
  period: string;
  saving: boolean;
  error: string | null;
  onCancel: () => void;
  onConfirm: (arn: string, filedDate: string) => void;
}) {
  const [arn, setArn] = useState("");
  // Starts EMPTY and is typed, as the firm-level dialogs' date does (PRE-A-007): it is what the period lock quotes, and recording here lags the
  // portal by days more often than not, so a date offered from the clock was the wrong date
  // for whoever pressed the button without reading it. A blank date holds the button, and the line under the boxes says why.
  const [filedDate, setFiledDate] = useState("");
  // Text that is not a date reads as blank, and blank disables the button: say why instead of leaving it dead (frontend_ux-19).
  const dates = useDateProblems();
  return (
    <div className="border border-state-ready-border bg-state-ready-surface rounded p-3 mb-3 space-y-2">
      <p className="text-sm font-medium text-state-ready">
        Record the filing of {period}
      </p>
      <p className="text-xs text-state-ready">
        You filed this on the GST portal. Recording it here writes the acknowledgement
        against the return and locks the period against further postings that would
        change what was filed.
      </p>
      <div className="grid grid-cols-2 gap-2 max-sm:grid-cols-1">
        <div>
          <label className="text-xs text-ps-body block mb-1">ARN from the portal</label>
          <input aria-label="ARN from the portal"
            value={arn}
            onChange={(e) => setArn(e.target.value)}
            placeholder="AA0705230000123"
            className="w-full border rounded px-2 py-1 text-sm"
          />
        </div>
        <div>
          <label htmlFor="gst-mark-filed-date" className="text-xs text-ps-body block mb-1">Date filed on the portal</label>
          <DateInput
            id="gst-mark-filed-date"
            value={filedDate}
            notAfter={todayIstISO()}
            onChange={setFiledDate}
            onStateChange={dates.watch("filedDate", "Date filed", { afterMax: true })}
            className="w-full border rounded px-2 py-1 text-sm"
          />
        </div>
      </div>
      {/* The ARN is optional on the server and stays optional here: a CA
          marking a return filed without the acknowledgement to hand must not
          be blocked from recording reality. The DATE is not — it is what the
          period lock quotes. */}
      <p className="text-xs text-ps-label">
        The ARN can be left blank and added later. The date cannot: the period lock
        quotes it, and it is the day you filed on the portal, not the day you record it here.
      </p>
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      <div className="flex gap-2">
        <button
          onClick={() => onConfirm(arn.trim(), filedDate)}
          disabled={saving || !filedDate || !!dates.first}
          className="text-sm px-3 py-1 bg-state-ready hover:bg-state-ready/90 text-white rounded disabled:opacity-50"
        >
          {saving ? "Recording…" : "Record as filed"}
        </button>
        <button onClick={onCancel} disabled={saving}
          className="text-sm px-3 py-1 border rounded">Cancel</button>
      </div>
    </div>
  );
}

interface Staleness {
  stale: boolean;
  differences: Record<string, {
    saved_paise: number; books_paise: number; difference_paise: number }>;
}

// ── Dashboard ──────────────────────────────────────────────────────────────


/**
 * WHY THIS NOW ASKS THE SERVER FOR ITS DATES
 *
 * It used to compute them here:
 *
 *     const dueDateOf = (day) => toLocalISO(new Date(nextYear, nextMonth - 1, day));
 *     gstr1Due: dueDateOf(11), gstr3bDue: dueDateOf(20)
 *
 * That was a THIRD copy of CGST §37/§39 — after compliance_engine.py and the
 * adapters in gst_workspace.py — living in the browser, which CLAUDE.md puts
 * off limits for exactly this reason: it could not be corrected in one place.
 *
 * And it was wrong. A QRMP filer (Rule 61A: turnover up to Rs 5 crore, opted
 * in) files GSTR-1 by the 13th of the month after the QUARTER and GSTR-3B by
 * the 22nd or 24th depending on their state, and owes PMT-06 challans monthly
 * that a monthly filer does not. The 11th and the 20th are simply not their
 * dates, and §47 charges Rs 50 a day for filing late.
 *
 * The endpoint reads clients.gst_filing_frequency and clients.state_code and
 * returns the whole regime. This renders it and derives nothing.
 */
function GSTDashboard({ clientId }: { clientId: string }) {
  const [data, setData] = useState<GSTDashboardData | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const r = await apiFetch(`/api/gst-workspace/?client_id=${encodeURIComponent(clientId)}`);
        if (cancelled) return;
        if (!r.success) { setData(null); return; }
        const d = r.data as {
          gstr1_returns?: unknown[];
          gstr3b_returns?: unknown[];
          regime?: { frequency?: string; state_category?: string | null };
          upcoming_due_dates?: Record<string, string | number | null>;
        };
        const due = d.upcoming_due_dates ?? {};
        setData({
          gstr1Count: (d.gstr1_returns ?? []).length,
          gstr3bCount: (d.gstr3b_returns ?? []).length,
          frequency: d.regime?.frequency === "quarterly" ? "quarterly" : "monthly",
          stateCategory: (d.regime?.state_category as "X" | "Y" | null) ?? null,
          gstr1Due: String(due.gstr1 ?? ""),
          gstr3bDue: String(due.gstr3b ?? ""),
          pmt06Due: due.pmt06 ? String(due.pmt06) : null,
          iffDue: due.iff_optional ? String(due.iff_optional) : null,
          monthInQuarter: due.month_in_quarter == null ? null : Number(due.month_in_quarter),
          currentPeriod: String(due.current_period ?? ""),
        });
      } catch {
        if (!cancelled) setData(null);   // renders "Failed to load GST dashboard."
      } finally {
        // Guarded by `cancelled`: a superseded effect must not lower the flag
        // the effect that replaced it has just raised, or the new load renders
        // its empty state instead of a skeleton.
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [clientId]);

  if (loading) return <DashboardSkeleton cards={4} />;
  if (!data) return <p className="text-sm text-state-problem">Failed to load GST dashboard.</p>;

  const quarterly = data.frequency === "quarterly";

  return (
    <div className="space-y-4">
      {/* The next return or deposit of each kind (POST-A-688); the cards below are the CURRENT period's dates, not that. */}
      <NextDuePanel clientId={clientId} area="gst" />

      {/* Which regime this client is on, said out loud. The dates below mean
          different things under each, and until now the screen showed monthly
          dates for everyone without ever naming the assumption. */}
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className={`px-2 py-1 rounded-full font-medium ring-1 ${
          quarterly ? "bg-ps-muted text-ps-body ring-ps-border"
                    : "bg-ps-muted text-ps-body ring-ps-border"}`}>
          {quarterly ? "QRMP — quarterly returns, monthly payment" : "Monthly filer"}
        </span>
        <span className="text-ps-hint">Period {gstPeriodLabel(data.currentPeriod)}</span>
        {quarterly && (data.monthInQuarter ?? 0) > 0 && (
          <span className="text-ps-hint">· month {data.monthInQuarter} of the quarter</span>
        )}
        {quarterly && data.stateCategory === null && (
          <span className="px-2 py-1 rounded-full bg-state-attention-surface text-state-attention ring-1 ring-state-attention-border">
            State not set — GSTR-3B date shown is the earlier of the two (22nd)
          </span>
        )}
      </div>

      <div className="grid grid-cols-2 gap-4">
        <div className="rounded border p-4 bg-brand-surface">
          <p className="text-xs text-ps-label">
            GSTR-1 for period {gstPeriodLabel(data.currentPeriod)}{quarterly ? " (quarter)" : ""} is due
          </p>
          <p className="font-semibold">{data.gstr1Due ? formatDate(data.gstr1Due) : "Not known"}</p>
        </div>
        <div className="rounded border p-4 bg-state-attention-surface">
          <p className="text-xs text-ps-label">
            GSTR-3B for period {gstPeriodLabel(data.currentPeriod)}{quarterly ? " (quarter)" : ""} is due
          </p>
          <p className="font-semibold">{data.gstr3bDue ? formatDate(data.gstr3bDue) : "Not known"}</p>
        </div>
      </div>

      {/* Rule 61A. A QRMP filer still pays every month, by challan, for the
          first two months of the quarter — the single most missed thing about
          the scheme, and previously not mentioned anywhere in this product. */}
      {quarterly && (
        <div className="grid grid-cols-2 gap-4">
          {/* The alarm tint is conditional on there GENUINELY being a PMT-06
              due this month — it used to be hardcoded, so "Not due — this
              month's tax is paid with the quarterly return" rendered on an
              alarm-red background, the same false alert the plain-bordered
              IFF card beside it (also an optional/not-applicable message)
              never gives. */}
          <div className={`rounded border p-4 ${data.pmt06Due ? "bg-state-problem-surface" : ""}`}>
            <p className="text-xs text-ps-label">PMT-06 challan (tax is still paid monthly)</p>
            <p className="font-semibold">
              {data.pmt06Due ? formatDate(data.pmt06Due) : "Not due — this month's tax is paid with the quarterly return"}
            </p>
          </div>
          <div className="rounded border p-4">
            <p className="text-xs text-ps-label">IFF — optional, B2B only</p>
            <p className="font-semibold">
              {data.iffDue ? formatDate(data.iffDue) : "Not applicable in the last month of a quarter"}
            </p>
            <p className="text-3xs text-ps-hint mt-1">
              Upload B2B invoices so the customer&apos;s ITC does not wait for the quarter.
              Nothing is due if it is not used.
            </p>
          </div>
        </div>
      )}

      <div className="grid grid-cols-2 gap-4 text-sm">
        <div className="rounded border p-4">
          <p className="font-medium">GSTR-1 returns</p>
          <p className="text-2xl font-bold mt-1">{data.gstr1Count}</p>
        </div>
        <div className="rounded border p-4">
          <p className="font-medium">GSTR-3B returns</p>
          <p className="text-2xl font-bold mt-1">{data.gstr3bCount}</p>
        </div>
      </div>
    </div>
  );
}

// ── GSTR-1 ─────────────────────────────────────────────────────────────────

function GSTR1Tab({ clientId }: { clientId: string }) {
  // A return's row offers each step only to someone its route admits (POST-A-455): Validate asks `gst` `compute`
  // (an Executive and above), and CA Approve and Mark as filed ask `gst` `approve` (a Manager or a Partner). Delete asks
  // `gst` `compute`, and `gst` `approve` for an approved return, as on the GSTR-3B tab (POST-A-547: the server could always
  // delete an unfiled GSTR-1 and no row offered it, so a working saved for the wrong month stayed on the list). This tab has
  // no Recheck. They were drawn to every member and came back refused.
  const readOnly = useContext(GstReadOnly);
  const { can: canPermission, resolved: permissionsResolved } = usePermissions();
  const canDo = (resource: string, action: string) => !readOnly && canPermission(resource, action);
  const permissionsRead = permissionsResolved && !readOnly;
  const mayCompute = canDo("gst", "compute");
  const mayApprove = canDo("gst", "approve");
  const [returns, setReturns] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(true);
  // Distinguishes "fetch failed" from "no GSTR-1 returns yet" — a masked
  // failure previously rendered identically to a genuinely empty register.
  const [loadError, setLoadError] = useState<string | null>(null);
  const [showNew, setShowNew] = useState(false);
  const [period, setPeriod] = useState("");
  // WHICH REGISTRATION (GST-17). Read from the server's own list of what this
  // client holds, primary first — nothing is typed, because a typed GSTIN is
  // how a return gets saved under one the client does not hold.
  const reg = useRegistrationChoice(clientId);
  const [saving, setSaving] = useState(false);

  const [showCompute, setShowCompute] = useState(false);
  const [computePeriod, setComputePeriod] = useState("");
  // gst-33: the build carries the amendment tables this period owes unless the
  // CA unticks this. The server decides what is owed; this only says whether to ask.
  const [includeAmendments, setIncludeAmendments] = useState(true);
  const [computing, setComputing] = useState(false);
  const [computeResult, setComputeResult] = useState<Record<string, unknown> | null>(null);
  const [computeError, setComputeError] = useState<string | null>(null);
  const [savingComputed, setSavingComputed] = useState(false);
  // THE ANSWERS ARE READ (POST-A-391). Creating a return and saving a computed one were awaited and dropped, so a refusal (this router answered one as HTTP 200 with success false until POST-A-033)
  // closed the dialog and read as a return that was saved. Each sentence is said inside the dialog, beside the button that raised it.
  const [newError, setNewError] = useState<string | null>(null);
  const [saveComputedError, setSaveComputedError] = useState<string | null>(null);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = computing || saving || savingComputed;

  // The generic filing walk-through (services/filing_demo/gstr1). Offered
  // only where the server says the demo exists — the dead-control rule.
  const [demoFlows, setDemoFlows] = useState<string[]>([]);
  const [demo, setDemo] = useState<{ id: string } | null>(null);

  // Recording a filing performed on the portal (GST-23).
  const [filingRow, setFilingRow] = useState<{ id: string; period: string } | null>(null);
  const [markingFiled, setMarkingFiled] = useState(false);
  const [rowError, setRowError] = useState<string | null>(null);
  // The row a delete is running on: its buttons wait, so a second click cannot ask twice.
  const [busyRow, setBusyRow] = useState<string | null>(null);
  // What the server said about the compliance obligation when a return was recorded as filed and it was NOT closed:
  // one sentence per return (each names its period), kept until dismissed so a run of back-recorded months does not
  // lose an earlier unresolved one to a later success.
  const [closureNotes, setClosureNotes] = useState<string[]>([]);

  const load = useCallback(() => {
    setLoading(true);
    // return_type=gstr1 — the gstr1_returns store also holds GSTR-9 annual
    // drafts (return_type='gstr9'); without the filter they render here as
    // monthly returns with an "FY2025-26" period.
    apiFetch(`/api/gst-workspace/returns?client_id=${clientId}&return_type=gstr1`)
      .then((r) => {
        if (r.success) {
          setReturns(arrayOrEmpty<Record<string, unknown>>((r.data as { gstr1?: unknown } | null)?.gstr1));
          setLoadError(null);
        } else {
          setReturns([]);
          setLoadError(r.error ?? "Couldn't load GSTR-1 returns.");
        }
      })
      .catch(() => {
        setReturns([]);
        setLoadError("Couldn't load GSTR-1 returns. Please try again.");
      })
      .finally(() => setLoading(false));
  }, [clientId]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    let cancelled = false;
    fetchFilingDemoCapabilities().then((c) => {
      if (!cancelled) setDemoFlows(c.enabled ? c.flows : []);
    });
    return () => { cancelled = true; };
  }, []);

  async function saveNew() {
    setNewError(null);
    if (!reg.choice.gstin) {
      setNewError(reg.choice.refused ?? "Choose the registration this return is for.");
      return;
    }
    setSaving(true);
    try {
      const res = await apiFetch("/api/gst-workspace/gstr1", {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, period, gstin: reg.choice.gstin }),
      });
      if (!res?.success) {
        // The dialog stays open with the period and the registration still in it: closing on a refusal lost them and read as a return that was saved.
        setNewError(res?.error ?? "The GSTR-1 return was not created.");
        return;
      }
      setShowNew(false);
      setPeriod("");
      load();
    } catch (e) {
      setNewError(failureSentence(e, "The GSTR-1 return was not created.", "write"));
    } finally {
      setSaving(false);
    }
  }

  // res.success IS CHECKED. The GST workspace refuses with an error status since POST-A-033 (a permission check on approval, a
  // books-check on a stale return), which `apiFetch` turns into success false with the server's sentence; an unchecked call once
  // showed the CA a status change the server had declined.
  async function updateStatus(id: string, status: string,
                              extra?: { arn?: string; filed_date?: string }) {
    setRowError(null);
    // A request that FAILS (a dropped connection, a proxy's page that is not JSON) is caught and said, like a refusal (POST-A-403's class): without it
    // the hold taken by `markFiled` below was never released and the dialog stayed on "Recording…" until the page was loaded again.
    try {
      const r = await apiFetch(`/api/gst-workspace/gstr1/${id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status, ca_approved: true, ...(extra ?? {}) }),
      });
      if (!r.success) { setRowError(r.error ?? "Couldn't update the return."); return false; }
      if (status === "submitted") { const note = obligationNote(r.data); if (note) setClosureNotes((n) => [...n, note]); }
      load();
      return true;
    } catch (e) {
      setRowError(failureSentence(e, "Couldn't update the return.", "write"));
      return false;
    }
  }

  /** Delete an unfiled GSTR-1's saved working. The server refuses a filed one, and an approved one without the right to approve. */
  async function deleteReturn(id: string, period: string) {
    if (!(await confirmDialog({ message: `Delete the GSTR-1 for ${period}?\n\nThis removes the saved working only. ` +
      `Nothing has been filed, and the underlying invoices and notes are untouched — ` +
      `you can compute it again at any time.`, danger: true, confirmLabel: "Delete" }))) return;
    setBusyRow(id);
    setRowError(null);
    try {
      const r = await apiFetch(`/api/gst-workspace/gstr1/${id}`, { method: "DELETE" });
      if (!r.success) { setRowError(r.error ?? "Couldn't delete this return."); return; }
      load();
    } catch (e) {
      setRowError(failureSentence(e, "Couldn't delete this return.", "write"));
    } finally { setBusyRow(null); }
  }

  /** Record what the CA filed on the portal — the ARN and the real date. */
  async function markFiled(id: string, arn: string, filedDate: string) {
    setMarkingFiled(true);
    try {
      const ok = await updateStatus(id, "submitted",
                                    { arn: arn || undefined, filed_date: filedDate });
      if (ok) setFilingRow(null);
    } finally {
      setMarkingFiled(false);
    }
  }

  // CGST Act §37 — GSTR-1 derived ENTIRELY from posted sales invoices + issued
  // credit/debit notes and reconciled to the General Ledger (services/
  // gst_return_service.py::gstr1_from_books). All computation happens server-
  // side; the frontend only displays the result (CLAUDE.md: zero business
  // logic in the frontend).
  async function computeFromBooks() {
    // A GSTIN the client does not hold is REFUSED here, never defaulted to the
    // primary (GST-17) — the server would refuse it too, but a refusal that
    // arrives before the request is one the CA reads where they chose it.
    if (reg.choice.refused) { setComputeError(reg.choice.refused); return; }
    setComputing(true);
    setComputeError(null);
    setComputeResult(null);
    setSaveComputedError(null);
    // `include_amendments` is sent only when the CA asked to leave them out:
    // an absent key is the server's default (in), so an older backend that
    // does not know the field is not handed one it would have to ignore.
    // `gstin` rides on every compute (GST-17): without it only the primary
    // registration could be built from this screen.
    // A request that FAILS is caught and said in the dialog, and the hold is released in a `finally` (POST-A-403): see the TDS tab's compute.
    try {
      const r = await apiFetch("/api/gst/gstr1/from-books", {
        method: "POST",
        body: JSON.stringify(withRegistration({
          client_id: clientId,
          period: computePeriod,
          ...(includeAmendments ? {} : { include_amendments: false }),
        }, reg.choice)),
      }, "read");
      if (r.success) setComputeResult(r.data as Record<string, unknown>);
      else setComputeError(r.error ?? "Couldn't compute GSTR-1 from books.");
    } catch (e) {
      setComputeError(failureSentence(e, "Couldn't compute GSTR-1 from books.", "read"));
    } finally {
      setComputing(false);
    }
  }

  async function saveComputed() {
    if (!computeResult) return;
    setSavingComputed(true);
    setSaveComputedError(null);
    const d = computeResult;
    try {
      const res = await apiFetch("/api/gst-workspace/gstr1", {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId,
          period: d.period,
          gstin: d.gstin,
          payload_json: d.payload,
          summary_json: d.summary,
          total_taxable_paise: d.taxable_total_paise,
          total_igst_paise: d.total_igst_paise,
          total_cgst_paise: d.total_cgst_paise,
          total_sgst_paise: d.total_sgst_paise,
          total_cess_paise: d.total_cess_paise,
        }),
      });
      if (!res?.success) {
        // The dialog stays open with the computed return in it: closing on a refusal lost it and read as a return that was saved.
        setSaveComputedError(res?.error ?? "The GSTR-1 was not saved.");
        return;
      }
      setShowCompute(false);
      setComputeResult(null);
      setComputePeriod("");
      setComputeError(null);
      load();
    } catch (e) {
      setSaveComputedError(failureSentence(e, "The GSTR-1 was not saved.", "write"));
    } finally {
      setSavingComputed(false);
    }
  }

  return (
    <div className="space-y-4">
      {demo && (
        <FilingDemoWizard
          flow="gstr1"
          clientId={clientId}
          refData={{ return_id: demo.id }}
          onClose={() => setDemo(null)}
        />
      )}
      <div className="flex justify-between items-center">
        <h3 className="font-medium">GSTR-1 Returns</h3>
        <div className="flex gap-2">
          {mayCompute && (
            <>
              <button onClick={() => setShowCompute(true)}
                className="text-sm px-3 py-1 border border-brand-light text-brand rounded hover:bg-brand-surface">
                Compute from Books
              </button>
              <button onClick={() => setShowNew(true)}
                className="text-sm px-3 py-1 bg-gold text-brand-dark rounded hover:bg-gold-hover">
                + New GSTR-1
              </button>
            </>
          )}
        </div>
      </div>

      {showCompute && (
        <div className="border rounded p-4 bg-ps-bg space-y-3">
          <p className="text-sm font-medium">Compute GSTR-1 from Books</p>
          <p className="text-xs text-ps-label">
            Derives GSTR-1 entirely from posted sales invoices and issued credit/debit notes,
            and reconciles the output tax to the General Ledger. No manual entry.
          </p>
          <RegistrationPicker state={reg} id="gstr1-compute-registration"
            disabled={actionInFlight}
            onChange={() => { setComputeResult(null); setComputeError(null); }} />
          <input aria-label="GSTR-1 return period to compute (MMYYYY)" placeholder="Period (MMYYYY e.g. 042025)" value={computePeriod}
            onChange={(e) => setComputePeriod(e.target.value)}
            className="w-full border rounded px-3 py-1.5 text-sm" />
          <label className="flex items-start gap-2 text-xs text-ps-label">
            <input type="checkbox" checked={includeAmendments}
              onChange={(e) => { setIncludeAmendments(e.target.checked); setComputeResult(null); setComputeError(null); }}
              className="mt-0.5" />
            <span>
              Include the amendments this period owes (9A, 9C, 10). A filed GSTR-1
              cannot be revised, so corrections to earlier returns are declared in
              this one. Untick to build a file without them.
            </span>
          </label>
          {computeError && <p role="alert" className="text-state-problem text-sm">{computeError}</p>}
          <div className="flex gap-2">
            <Button variant="plain" size="none" onClick={computeFromBooks} disabled={actionInFlight || !computePeriod}
              className="px-3 py-1 bg-gold text-brand-dark rounded text-sm disabled:opacity-50">
              {computing ? "Computing…" : "Compute"}
            </Button>
            <button onClick={() => { setShowCompute(false); setComputeResult(null); setComputeError(null); setSaveComputedError(null); }} disabled={savingComputed}
              className="px-3 py-1 border rounded text-sm disabled:opacity-50">Cancel</button>
          </div>

          {/* A read Compute starts (POST-A-449): the button keeps its own label, and the place the result will be drawn says
              what is being read, and that the server may be waking up, while the read is out. The result's own Save is drawn
              only with the result, so nothing here sits beside a save. */}
          {computing && (
            <LoadingRegion label="Computing GSTR-1 from the books" className="border-t pt-3 text-xs text-ps-hint">
              <p>Computing GSTR-1 from the books…</p>
            </LoadingRegion>
          )}

          {computeResult && (() => {
            const rec = computeResult.reconciliation as Record<string, unknown>;
            const netOut = rec?.net_output_gst as Record<string, number>;
            const reconciled = Boolean(rec?.reconciled);
            return (
              <div className="border-t pt-3 space-y-2">
                <div className={`text-sm px-3 py-2 rounded ${reconciled ? "bg-state-ready-surface text-state-ready" : "bg-state-attention-surface text-state-attention"}`}>
                  {reconciled ? "✓ Reconciled to the General Ledger" : "⚠ Does not reconcile to the General Ledger — review before saving"}
                  {!reconciled && netOut && (
                    <span className="block mt-1 text-xs">
                      Books: {rupees(netOut.books_paise ?? 0)} vs Ledger: {rupees(netOut.ledger_paise ?? 0)}
                      {" "}(diff {rupees(netOut.difference_paise ?? 0)})
                    </span>
                  )}
                </div>
                <div className="grid grid-cols-3 gap-3 text-sm max-sm:grid-cols-1">
                  <div><p className="text-xs text-ps-label">Invoices</p><p className="font-medium">{computeResult.invoice_count as number}</p></div>
                  <div><p className="text-xs text-ps-label">Taxable Total</p><p className="font-medium">{rupees(computeResult.taxable_total_paise as number)}</p></div>
                  <div><p className="text-xs text-ps-label">Tax Total</p><p className="font-medium">{rupees(computeResult.tax_total_paise as number)}</p></div>
                </div>
                {/* WHAT THE VALIDATOR SAID (GST-16). `gstr1_from_books` has run
                    it and returned `validation_errors`, `validation_warnings`
                    and `payload_gaps` since Phase 5, and this panel rendered
                    the reconciliation banner and three totals and none of the
                    three — so a duplicate invoice number, IGST on an
                    intra-state supply, or a document the payload leaves out
                    entirely showed here as a green tick. The same component the
                    firm-level /gst/gstr1 page uses, so the two cannot describe
                    one return differently. */}
                <Gstr1Findings
                  errors={(computeResult.validation_errors ?? []) as ValidationError[]}
                  warnings={(computeResult.validation_warnings ?? []) as ValidationError[]}
                  gaps={(computeResult.payload_gaps ?? []) as PayloadGap[]}
                  coverage={computeResult.table_13_coverage as Table13Coverage | null | undefined}
                  compact
                />
                {/* WHAT THE BUILD DID ABOUT THE AMENDMENT TABLES (gst-33). The
                    same component the firm-level /gst/gstr1 page renders, so a
                    file never carries amendments nobody was told about. */}
                <Gstr1Amendments block={computeResult.amendments as GSTR1AmendmentsBlock | undefined} />
                <IffLeftOut file={computeResult.iff_furnished as IffQuarterFile | null | undefined} />
                {/* THE INVOICE FURNISHING FACILITY (GST-11). This return's own
                    caveats already say the two interim months' customers are
                    waiting on it — `return_period.IFF_AVAILABLE` — and the
                    panel is what lets the CA act on that sentence rather than
                    read it. It renders NOTHING for a monthly filer, so nothing
                    changes on the screen most clients see. */}
                {(() => {
                  const w = computeResult.period_window as
                    { frequency?: string; months?: string[] } | null | undefined;
                  return (
                    <IffPanel
                      clientId={clientId}
                      months={w?.months ?? []}
                      isQuarter={w?.frequency === "quarterly"}
                      gstin={(computeResult.gstin as string) || undefined}
                      onFurnishedChanged={computeFromBooks}
                    />
                  );
                })()}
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
          <p className="text-sm font-medium">New GSTR-1</p>
          <input aria-label="New GSTR-1 return period (MMYYYY)" placeholder="Period (MMYYYY e.g. 042025)" value={period}
            onChange={(e) => setPeriod(e.target.value)}
            className="w-full border rounded px-3 py-1.5 text-sm" />
          <RegistrationPicker state={reg} id="gstr1-new-registration"
            disabled={actionInFlight} />
          {newError && <p role="alert" className="text-xs text-state-problem">{newError}</p>}
          <div className="flex gap-2">
            <Button variant="plain" size="none" onClick={saveNew} disabled={actionInFlight || !period || !reg.choice.gstin}
              className="px-3 py-1 bg-gold text-brand-dark rounded text-sm disabled:opacity-50">
              {saving ? "Saving…" : "Save Draft"}
            </Button>
            <button onClick={() => { setShowNew(false); setNewError(null); }} disabled={saving}
              className="px-3 py-1 border rounded text-sm disabled:opacity-50">Cancel</button>
          </div>
        </div>
      )}

      {filingRow && (
        <MarkFiledDialog
          key={filingRow.id}
          period={filingRow.period}
          saving={markingFiled}
          error={rowError}
          onCancel={() => { setFilingRow(null); setRowError(null); }}
          onConfirm={(arn, filedDate) => markFiled(filingRow.id, arn, filedDate)}
        />
      )}
      {rowError && !filingRow && (
        // role="alert": what a refused or failed row action says is announced to a screen reader (POST-A-411), as the MCA and TDS tabs' row sentences are
        <p role="alert" className="text-sm text-state-problem border border-state-problem-border bg-state-problem-surface rounded px-3 py-2 mb-3">
          {rowError}
        </p>
      )}
      {closureNotes.length > 0 && !filingRow && (
        <Callout tone="note" title="Recorded as filed. The compliance calendar was not marked filed." className="mb-3">
          {closureNotes.map((n, i) => <p key={i}>{n}</p>)}
          <button onClick={() => setClosureNotes([])} className="underline">Dismiss</button>
        </Callout>
      )}

      {loading && returns.length === 0 ? <TableSkeleton cols={5} bare /> : (
        <div className="ps-table-scroll"><table className="w-full text-sm border-collapse">
          <thead>
            <tr className="bg-ps-bg text-left">
              <th className="px-3 py-2 border-b">Period</th>
              <th className="px-3 py-2 border-b">GSTIN</th>
              <th className="px-3 py-2 border-b">Taxable</th>
              <th className="px-3 py-2 border-b">Status</th>
              <th className="px-3 py-2 border-b">Actions</th>
            </tr>
          </thead>
          <tbody>
            {returns.map((r) => (
              <tr key={r.id as string} className="border-b hover:bg-ps-bg">
                <td className="px-3 py-2">{r.period as string}</td>
                <td className="px-3 py-2 text-xs">{r.gstin as string}</td>
                <td className="px-3 py-2">{rupees((r.total_taxable_paise as number) ?? 0)}</td>
                <td className="px-3 py-2">
                  <span className={`text-xs px-2 py-0.5 rounded-full ${STATUS_COLORS[r.status as string] ?? ""}`}>
                    {r.status as string}
                  </span>
                </td>
                <td className="px-3 py-2 space-x-2">
                  {r.status === "draft" && mayCompute && (
                    <Button variant="plain" size="none" onClick={() => updateStatus(r.id as string, "validated")}
                      className="text-xs px-2 py-0.5 border rounded hover:bg-ps-muted">Validate</Button>
                  )}
                  {r.status === "validated" && mayApprove && (
                    <Button variant="plain" size="none" onClick={() => updateStatus(r.id as string, "ca_approved")}
                      className="text-xs px-2 py-0.5 border rounded hover:bg-state-ready-surface text-state-ready">CA Approve</Button>
                  )}
                  {(r.status === "validated" || r.status === "ca_approved") && permissionsRead && !mayApprove && (
                    <span className="text-xs text-ps-label">Approving it and recording the filing need permission to approve GST returns, so those buttons are not shown to you</span>
                  )}
                  {/* Only on an approved statement, and only where the server
                      says the walk-through exists — the dead-control rule. */}
                  {r.status === "ca_approved" && !readOnly && demoFlows.includes("gstr1") && (
                    <button onClick={() => setDemo({ id: r.id as string })}
                      className="text-xs px-2 py-0.5 border border-state-attention-border rounded hover:bg-state-attention-hover text-state-attention">
                      Walk through the portal (demo)
                    </button>
                  )}
                  {/* The real thing: the CA filed on gst.gov.in and records
                      the acknowledgement here. This is what writes the
                      public.filings row the period lock reads. */}
                  {r.status === "ca_approved" && mayApprove && (
                    <button onClick={() => { setRowError(null); setFilingRow({ id: r.id as string, period: r.period as string }); }}
                      className="text-xs px-2 py-0.5 border border-state-ready-border rounded hover:bg-state-ready-surface text-state-ready">
                      Mark as filed
                    </button>
                  )}
                  {r.status === "submitted" && (
                    <span className="text-xs text-ps-label">
                      {(r.arn as string) ? `ARN ${r.arn as string}` : "filed — no ARN recorded"}
                    </span>
                  )}
                  {UNFILED.includes(r.status as string) && (r.status === "ca_approved" ? mayApprove : mayCompute) && (
                    <Button variant="plain" size="none" onClick={() => deleteReturn(r.id as string, r.period as string)}
                      disabled={busyRow === r.id} data-delete-gstr1=""
                      title="Delete this saved working. Nothing has been filed."
                      className="text-xs px-2 py-0.5 border border-state-problem-border rounded hover:bg-state-problem-hover text-state-problem disabled:opacity-40">
                      {busyRow === r.id ? "Deleting…" : "Delete"}
                    </Button>
                  )}
                </td>
              </tr>
            ))}
            {loadError ? (
              <tr><td colSpan={5} className="px-3 py-6 text-center"><div>
                <p className="text-sm text-state-problem font-medium">{loadError}</p>
                <button onClick={load} className="mt-2 text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">Retry</button>
              </div></td></tr>
            ) : returns.length === 0 && (
              <tr><td colSpan={5}>
                <EmptyState
                  className="py-8"
                  title="No GSTR-1 returns yet"
                  description="A GSTR-1 lists a period's outward supplies. Compute it from the books, then take the prepared figures to the GST portal; nothing is filed from here."
                  action={readOnly ? undefined : (
                    <EmptyStateActions>
                      <EmptyStateAction requires={["gst", "compute"]} label="Compute from Books"
                        onClick={() => setShowCompute(true)} />
                      <EmptyStateAction requires={["gst", "compute"]} variant="secondary" label="New GSTR-1"
                        onClick={() => setShowNew(true)} />
                    </EmptyStateActions>
                  )}
                />
              </td></tr>
            )}
          </tbody>
        </table></div>
      )}
    </div>
  );
}

// ── GSTR-3B ────────────────────────────────────────────────────────────────

function GSTR3BTab({ clientId }: { clientId: string }) {
  // A return's row offers each step only to someone its route admits (POST-A-455): Validate asks `gst` `compute` (an
  // Executive and above), and so does Recheck, which asks the route in its read-only `dry_run` form for any unfiled status;
  // Delete asks `gst` `compute` as well, and `gst` `approve` for an approved return. CA Approve and Mark as filed ask
  // `gst` `approve` (a Manager or a Partner). They were drawn to every member and came back refused.
  const readOnly = useContext(GstReadOnly);
  const { can: canPermission, resolved: permissionsResolved } = usePermissions();
  const canDo = (resource: string, action: string) => !readOnly && canPermission(resource, action);
  const permissionsRead = permissionsResolved && !readOnly;
  const mayCompute = canDo("gst", "compute");
  const mayApprove = canDo("gst", "approve");
  const [returns, setReturns] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(true);
  // The generic filing walk-through (services/filing_demo/gstr3b), rendered by
  // the shared FilingDemoWizard. Offered only where the SERVER says the flow
  // exists — a control that always errors is worse than no control, and only
  // the API knows whether ENABLE_FILING_SIMULATION is on.
  const [demoFlows, setDemoFlows] = useState<string[]>([]);
  const [demo, setDemo] = useState<{ id: string } | null>(null);
  // Which GSTR-3B line the detail drawer is open on, if any.
  const [detail, setDetail] = useState<
    { period: string; gstin?: string; line: string; label: string; expected: number | null } | null>(null);
  // Per-return: whether the books have moved since it was computed, and what
  // the row is currently busy doing. Keyed by return id so one row's spinner
  // does not freeze the table.
  const [freshness, setFreshness] = useState<Record<string, Staleness>>({});
  const [busyRow, setBusyRow] = useState<string | null>(null);
  // Recording a filing performed on the portal (GST-23).
  const [filingRow, setFilingRow] = useState<{ id: string; period: string } | null>(null);
  const [rowError, setRowError] = useState<string | null>(null);
  // What the server said about the compliance obligation when a return was recorded as filed and it was NOT closed:
  // one sentence per return (each names its period), kept until dismissed so a run of back-recorded months does not
  // lose an earlier unresolved one to a later success.
  const [closureNotes, setClosureNotes] = useState<string[]>([]);
  // Distinguishes "fetch failed" from "no GSTR-3B returns yet".
  const [loadError, setLoadError] = useState<string | null>(null);
  const [showNew, setShowNew] = useState(false);
  const [period, setPeriod] = useState("");
  // WHICH REGISTRATION (GST-17) — see GSTR1Tab.
  const reg = useRegistrationChoice(clientId);
  const [saving, setSaving] = useState(false);

  const [showCompute, setShowCompute] = useState(false);
  const [computePeriod, setComputePeriod] = useState("");
  // GST-21 — the date the return was (or will be) filed. Left blank on
  // purpose: a return being prepared has none, and defaulting to today would
  // put an interest figure on Table 5.1 that changes every day it is not
  // filed. Given, the server computes §50(1) per head off the CASH payable.
  const [filedOn, setFiledOn] = useState("");
  const [cashInLedger, setCashInLedger] = useState(NO_CASH_TYPED);
  // An optional date: text that is not a date reads as blank, so a compute would run WITHOUT the §50 interest and say nothing
  // (frontend_ux-19). The form refuses it instead.
  const dates = useDateProblems();
  const [computing, setComputing] = useState(false);
  const [computeResult, setComputeResult] = useState<Record<string, unknown> | null>(null);
  const [computeError, setComputeError] = useState<string | null>(null);
  const [savingComputed, setSavingComputed] = useState(false);
  // THE ANSWERS ARE READ (POST-A-391). Creating a return and saving a computed one were awaited and dropped, so a refusal (this router answered one as HTTP 200 with success false until POST-A-033)
  // closed the dialog and read as a return that was saved. Each sentence is said inside the dialog, beside the button that raised it.
  const [newError, setNewError] = useState<string | null>(null);
  const [saveComputedError, setSaveComputedError] = useState<string | null>(null);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = computing || saving || savingComputed;

  const load = useCallback(() => {
    setLoading(true);
    apiFetch(`/api/gst-workspace/returns?client_id=${clientId}`)
      .then((r) => {
        if (r.success) {
          setReturns(arrayOrEmpty<Record<string, unknown>>((r.data as { gstr3b?: unknown } | null)?.gstr3b));
          setLoadError(null);
        } else {
          setReturns([]);
          setLoadError(r.error ?? "Couldn't load GSTR-3B returns.");
        }
      })
      .catch(() => {
        setReturns([]);
        setLoadError("Couldn't load GSTR-3B returns. Please try again.");
      })
      .finally(() => setLoading(false));
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  async function saveNew() {
    setNewError(null);
    if (!reg.choice.gstin) {
      setNewError(reg.choice.refused ?? "Choose the registration this return is for.");
      return;
    }
    setSaving(true);
    try {
      const res = await apiFetch("/api/gst-workspace/gstr3b", {
        method: "POST",
        body: JSON.stringify({ client_id: clientId, period, gstin: reg.choice.gstin }),
      });
      if (!res?.success) {
        // The dialog stays open with the period and the registration still in it: closing on a refusal lost them and read as a return that was saved.
        setNewError(res?.error ?? "The GSTR-3B return was not created.");
        return;
      }
      setShowNew(false);
      setPeriod("");
      load();
    } catch (e) {
      setNewError(failureSentence(e, "The GSTR-3B return was not created.", "write"));
    } finally {
      setSaving(false);
    }
  }

  async function updateStatus(id: string, status: string,
                              extra?: { arn?: string; filed_date?: string }) {
    // busyRow while in flight, for two reasons reported from the deployed app:
    // the API sleeps on Render's free tier, so a first click can take many
    // seconds while the instance wakes; and approving now runs a books-check
    // server-side, which is a full from-books computation. A button that looks
    // dead for that long invites repeated clicking — so it disables and says
    // it is working, and a second click is impossible rather than discouraged.
    setBusyRow(id);
    setRowError(null);
    try {
      const r = await apiFetch(`/api/gst-workspace/gstr3b/${id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status, ca_approved: true, ...(extra ?? {}) }),
      });
      // The server refuses to APPROVE a return whose figures the books no longer
      // support. Surfacing that error is the whole point of the refusal — a
      // silent failure would leave the CA thinking they had approved it.
      if (!r.success) { setRowError(r.error ?? "Couldn't update the return."); return false; }
      if (status === "submitted") { const note = obligationNote(r.data); if (note) setClosureNotes((n) => [...n, note]); }
      load();
      return true;
    } catch (e) {
      // A request that FAILS (a dropped connection, a proxy's page that is not JSON) is said, as the GSTR-1 tab's status change says it (POST-A-405): the hold is released below,
      // but a click that ends in silence reads as a button that did nothing, and "Record as filed" is the act that locks the period.
      setRowError(failureSentence(e, "Couldn't update the return.", "write"));
      return false;
    } finally { setBusyRow(null); }
  }

  /** Record what the CA filed on the portal — the ARN and the real date.
   *  Same shape as the GSTR-1 tab above; the two returns lock the period
   *  through the same `record_filing`, so recording one and not the other is
   *  how a period comes to be half-locked (GST-23). */
  async function markFiled(id: string, arn: string, filedDate: string) {
    const ok = await updateStatus(id, "submitted",
                                  { arn: arn || undefined, filed_date: filedDate });
    if (ok) setFilingRow(null);
  }

  /** Ask whether a saved return still matches the books. Never writes. */
  async function recheck(id: string) {
    setBusyRow(id);
    setRowError(null);
    try {
      const r = await apiFetch(`/api/gst-workspace/gstr3b/${id}/recompute?dry_run=true`,
                               { method: "POST" }, "read");
      if (!r.success) { setRowError(r.error ?? "Couldn't check this return."); return; }
      setFreshness((f) => ({ ...f, [id]: r.data as Staleness }));
    } catch (e) {
      setRowError(failureSentence(e, "Couldn't check this return.", "read"));
    } finally { setBusyRow(null); }
  }

  /** Re-derive it from the books as they stand, and save that. */
  async function recompute(id: string) {
    setBusyRow(id);
    setRowError(null);
    try {
      const r = await apiFetch(`/api/gst-workspace/gstr3b/${id}/recompute?dry_run=false`,
                               { method: "POST" });
      if (!r.success) { setRowError(r.error ?? "Couldn't recompute this return."); return; }
      setFreshness((f) => { const n = { ...f }; delete n[id]; return n; });
      load();
    } catch (e) {
      setRowError(failureSentence(e, "Couldn't recompute this return.", "write"));
    } finally { setBusyRow(null); }
  }

  async function deleteReturn(id: string, period: string) {
    if (!(await confirmDialog({ message: `Delete the GSTR-3B for ${period}?\n\nThis removes the saved working only. ` +
      `Nothing has been filed, and the underlying invoices and bills are untouched — ` +
      `you can compute it again at any time.`, danger: true, confirmLabel: "Delete" }))) return;
    setBusyRow(id);
    setRowError(null);
    try {
      const r = await apiFetch(`/api/gst-workspace/gstr3b/${id}`, { method: "DELETE" });
      if (!r.success) { setRowError(r.error ?? "Couldn't delete this return."); return; }
      load();
    } catch (e) {
      setRowError(failureSentence(e, "Couldn't delete this return.", "write"));
    } finally { setBusyRow(null); }
  }

  useEffect(() => {
    let cancelled = false;
    fetchFilingDemoCapabilities().then((c) => {
      if (!cancelled) setDemoFlows(c.enabled ? c.flows : []);
    });
    return () => { cancelled = true; };
  }, []);

  // CGST Act §39 — GSTR-3B derived ENTIRELY from posted sales/purchase
  // documents (incl. issued credit/debit notes on both sides) and reconciled
  // to the General Ledger's GST control accounts (services/
  // gst_return_service.py::gstr3b_from_books). CA REVIEW REQUIRED before
  // filing — this only computes and previews a draft.
  async function computeFromBooks() {
    // Refused before the request, never defaulted to the primary (GST-17).
    if (reg.choice.refused) { setComputeError(reg.choice.refused); return; }
    if (dates.first) { dates.refuseWith(setComputeError); return; }
    const cash = cashInLedgerBody(cashInLedger);
    if (filedOn && cash.refused) { setComputeError(cash.refused); return; }
    setComputing(true);
    setComputeError(null);
    setComputeResult(null);
    setSaveComputedError(null);
    // A request that FAILS is caught and said in the dialog, and the hold is released in a `finally` (POST-A-403): see the TDS tab's compute.
    try {
      const r = await apiFetch("/api/gst/gstr3b/from-books", {
        method: "POST",
        body: JSON.stringify(withRegistration({
          client_id: clientId, period: computePeriod,
          ...(filedOn ? { filed_on: filedOn } : {}),
          ...(filedOn && cash.body ? { cash_in_ledger: cash.body } : {}),
        }, reg.choice)),
      }, "read");
      if (r.success) setComputeResult(r.data as Record<string, unknown>);
      else setComputeError(r.error ?? "Couldn't compute GSTR-3B from books.");
    } catch (e) {
      setComputeError(failureSentence(e, "Couldn't compute GSTR-3B from books.", "read"));
    } finally {
      setComputing(false);
    }
  }

  async function saveComputed() {
    if (!computeResult) return;
    setSavingComputed(true);
    setSaveComputedError(null);
    const d = computeResult;
    try {
      const res = await apiFetch("/api/gst-workspace/gstr3b", {
        method: "POST",
        body: JSON.stringify({
          client_id: clientId,
          period: d.period,
          gstin: d.gstin,
          payload_json: d.payload,
          summary_json: d.working,
          tax_liability_paise: d.tax_liability_paise,
          itc_claimed_paise: d.itc_claimed_paise,
          net_tax_paise: d.net_tax_paise,
          // The CHALLAN, beside the set-off residual. §49(4) with §2(82) bars the
          // credit ledger from paying reverse-charge tax, so 3.1(d) is always
          // cash and always on top of net_tax_paise. filings.tax_payable_paise is
          // written from cash_payable_paise — it is what was actually paid.
          rcm_cash_paise: d.rcm_cash_paise,
          cash_payable_paise: d.cash_payable_paise,
          // The carry-forward total rides in summary_json (`working`), which
          // carries working.itc_utilisation. The credit ledger's opening and
          // closing BY HEAD are sent as the block the server served, because the
          // next return opens with this one's closing and that needs columns the
          // save turns it into (gst-06). Dropped silently by Pydantic if the
          // request model did not declare it — it does.
          credit_ledger: d.credit_ledger,
        }),
      });
      if (!res?.success) {
        // The dialog stays open with the computed return in it: closing on a refusal lost it and read as a return that was saved.
        setSaveComputedError(res?.error ?? "The GSTR-3B was not saved.");
        return;
      }
      setShowCompute(false);
      setComputeResult(null);
      setComputePeriod("");
      // The optional date filed belongs to the period just saved: left in the box it was sent with the NEXT period's compute (section 50 interest
      // and a late fee for a filing date nobody stated for that return).
      setFiledOn("");
      setComputeError(null);
      load();
    } catch (e) {
      setSaveComputedError(failureSentence(e, "The GSTR-3B was not saved.", "write"));
    } finally {
      setSavingComputed(false);
    }
  }

  return (
    <div className="space-y-4">
      {detail && (
        <GSTR3BDetailDrawer
          clientId={clientId}
          period={detail.period}
          gstin={detail.gstin}
          line={detail.line}
          label={detail.label}
          expectedPaise={detail.expected}
          onClose={() => setDetail(null)}
        />
      )}
      {demo && (
        <FilingDemoWizard
          flow="gstr3b"
          clientId={clientId}
          refData={{ return_id: demo.id }}
          onClose={() => setDemo(null)}
        />
      )}
      {/* Refusals from the row actions. The approval gate's message is the
          point of the gate — swallowing it would leave a CA believing they had
          approved a return the server declined. */}
      {rowError && !filingRow && (
        // role="alert": announced to a screen reader like the sentence of every other tab's row action (POST-A-411)
        <div role="alert" className="text-sm px-3 py-2 rounded bg-state-attention-surface text-state-attention border border-state-attention-border flex items-start justify-between gap-3">
          <span>{rowError}</span>
          <button onClick={() => setRowError(null)}
            className="text-xs underline shrink-0">Dismiss</button>
        </div>
      )}
      {closureNotes.length > 0 && !filingRow && (
        <Callout tone="note" title="Recorded as filed. The compliance calendar was not marked filed.">
          {closureNotes.map((n, i) => <p key={i}>{n}</p>)}
          <button onClick={() => setClosureNotes([])} className="underline">Dismiss</button>
        </Callout>
      )}
      {filingRow && (
        <MarkFiledDialog
          key={filingRow.id}
          period={filingRow.period}
          saving={busyRow === filingRow.id}
          error={rowError}
          onCancel={() => { setFilingRow(null); setRowError(null); }}
          onConfirm={(arn, filedDate) => markFiled(filingRow.id, arn, filedDate)}
        />
      )}
      <div className="flex justify-between items-center">
        <h3 className="font-medium">GSTR-3B Returns</h3>
        <div className="flex gap-2">
          {mayCompute && (
            <>
              <button onClick={() => setShowCompute(true)}
                className="text-sm px-3 py-1 border border-brand-light text-brand rounded hover:bg-brand-surface">
                Compute from Books
              </button>
              <button onClick={() => setShowNew(true)}
                className="text-sm px-3 py-1 bg-gold text-brand-dark rounded hover:bg-gold-hover">
                + New GSTR-3B
              </button>
            </>
          )}
        </div>
      </div>

      {showCompute && (
        <div className="border rounded p-4 bg-ps-bg space-y-3">
          <p className="text-sm font-medium">Compute GSTR-3B from Books</p>
          <p className="text-xs text-ps-label">
            Derives GSTR-3B entirely from posted sales/purchase documents (including issued
            credit/debit notes) and reconciles output tax and ITC to the General Ledger.
          </p>
          <RegistrationPicker state={reg} id="gstr3b-compute-registration"
            disabled={actionInFlight}
            onChange={() => { setComputeResult(null); setComputeError(null); }} />
          <div className="grid grid-cols-2 gap-2 max-sm:grid-cols-1">
            <input aria-label="GSTR-3B return period to compute (MMYYYY)" placeholder="Period (MMYYYY e.g. 042025)" value={computePeriod}
              onChange={(e) => setComputePeriod(e.target.value)}
              className="w-full border rounded px-3 py-1.5 text-sm" />
            <div>
              <DateInput id="gstr3b-compute-filed-on" aria-label="Date filed" value={filedOn} onChange={setFiledOn}
                onStateChange={dates.watch("filedOn", "Date filed")}
                className="w-full border rounded px-3 py-1.5 text-sm" />
              <p className="text-3xs text-ps-hint mt-0.5">
                Date filed — optional. Fill it to see §50 interest.
              </p>
            </div>
          </div>
          {filedOn && <CashInLedgerBoxes value={cashInLedger} onChange={setCashInLedger} disabled={actionInFlight} />}
          {computeError && <p role="alert" className="text-state-problem text-sm">{computeError}</p>}
          <div className="flex gap-2">
            <Button variant="plain" size="none" onClick={computeFromBooks} disabled={actionInFlight || !computePeriod}
              className="px-3 py-1 bg-gold text-brand-dark rounded text-sm disabled:opacity-50">
              {computing ? "Computing…" : "Compute"}
            </Button>
            <button onClick={() => { setShowCompute(false); setComputeResult(null); setComputeError(null); setSaveComputedError(null); setFiledOn(""); }} disabled={savingComputed}
              className="px-3 py-1 border rounded text-sm disabled:opacity-50">Cancel</button>
          </div>

          {/* A read Compute starts (POST-A-449): the button keeps its own label, and the place the result will be drawn says
              what is being read, and that the server may be waking up, while the read is out. The result's own Save is drawn
              only with the result, so nothing here sits beside a save. */}
          {computing && (
            <LoadingRegion label="Computing GSTR-3B from the books" className="border-t pt-3 text-xs text-ps-hint">
              <p>Computing GSTR-3B from the books…</p>
            </LoadingRegion>
          )}

          {computeResult && (() => {
            const rec = computeResult.reconciliation as Record<string, unknown>;
            const output = rec?.output_gst as Record<string, number>;
            const itc = rec?.itc as Record<string, number>;
            const reconciled = Boolean(rec?.reconciled);
            const cf = (computeResult.itc_carried_forward_paise as number) ?? 0;
            return (
              <div className="border-t pt-3 space-y-2">
                <div className={`text-sm px-3 py-2 rounded ${reconciled ? "bg-state-ready-surface text-state-ready" : "bg-state-attention-surface text-state-attention"}`}>
                  {reconciled ? "✓ Reconciled to the General Ledger" : "⚠ Does not reconcile to the General Ledger — review before saving"}
                  {!reconciled && (
                    <div className="mt-1 text-xs space-y-0.5">
                      {output && !output.matched && (
                        <p>Output GST — Books: {rupees(output.books_paise ?? 0)} vs Ledger: {rupees(output.ledger_paise ?? 0)}</p>
                      )}
                      {itc && !itc.matched && (
                        <p>ITC — Books: {rupees(itc.books_paise ?? 0)} vs Ledger: {rupees(itc.ledger_paise ?? 0)}</p>
                      )}
                    </div>
                  )}
                </div>
                <div className="grid grid-cols-4 gap-3 text-sm max-sm:grid-cols-2">
                  <div><p className="text-xs text-ps-label">Tax Liability</p><p className="font-medium">{rupees(computeResult.tax_liability_paise as number)}</p></div>
                  <div><p className="text-xs text-ps-label">ITC Claimed</p><p className="font-medium">{rupees(computeResult.itc_claimed_paise as number)}</p></div>
                  {/* The set-off residual, LABELLED as such. Beside it is a
                      "Tax Liability" tile that already includes the reverse
                      charge, so a bare "Net Tax" left this panel showing a
                      liability with 3.1(d) in it and a net without, and nothing
                      bridging the two. */}
                  <div><p className="text-xs text-ps-label">After set-off</p><p className="font-medium">{rupees(computeResult.net_tax_paise as number)}</p></div>
                  {/* Net Tax of zero is true both when liability and credit cancel
                      out and when credit exceeds liability by lakhs. Apex's April
                      2026 showed zero over Rs 36,54,961.65 of unused credit, with
                      nothing on screen to tell the two apart. The figure is
                      computed in apps/api as the residual of the same set-off
                      that produced Net Tax, so the two cannot disagree. */}
                  <div>
                    <p className="text-xs text-ps-label">Credit Carried Forward</p>
                    <p className={cf > 0 ? "font-medium text-state-ready" : "font-medium"}>{rupees(cf)}</p>
                  </div>
                </div>
                {/* THE CHALLAN. §49(4) allows the electronic credit ledger to
                    pay only "output tax", and §2(82) defines output tax as
                    EXCLUDING "tax payable by him on reverse charge basis" — so
                    §9(3)/(4) tax is cash, on top of whatever the set-off left.
                    This screen showed the residual alone and called it Net Tax,
                    which is the figure a CA would have carried to the payment. */}
                <div className="rounded-lg border border-ps-border bg-ps-bg p-3 text-sm space-y-1">
                  <div className="flex justify-between">
                    <span className="text-ps-label">Table 6 — payable after set-off</span>
                    <span className="font-mono">{rupees(computeResult.net_tax_paise as number)}</span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-ps-label">
                      Table 3.1(d) — reverse charge, payable in cash
                    </span>
                    <span className="font-mono">{rupees((computeResult.rcm_cash_paise as number) ?? 0)}</span>
                  </div>
                  <OperatorCashLine paise={computeResult.operator_cash_paise as number | undefined} />
                  <div className="flex justify-between border-t border-ps-border pt-1 font-semibold text-ps-ink">
                    <span>Cash payable — the challan</span>
                    <span className="font-mono">{rupees((computeResult.cash_payable_paise as number) ?? (computeResult.net_tax_paise as number))}</span>
                  </div>
                  {((computeResult.rcm_cash_paise as number) ?? 0) > 0 && (
                    <p className="text-2xs text-ps-label pt-0.5">
                      Input credit cannot pay reverse-charge tax (CGST §49(4) read with §2(82)),
                      so it is paid in cash whatever credit is available.
                    </p>
                  )}
                </div>
                {cf > 0 && (
                  <p className="text-xs text-ps-label">
                    The credit held in the ledger exceeded this period&apos;s liability, so
                    there is no tax to pay from it and {rupees(cf)} carries into the next return.
                  </p>
                )}
                {/* The electronic credit ledger this return opened with and
                    leaves (gst-06). The opening is spent FIRST (CGST Act
                    s.49(4)); where nobody has recorded one the server says the
                    set-off assumed nil, and the CA can key what the portal shows. */}
                <Gstr3bCreditLedger
                  clientId={clientId}
                  period={computeResult.period as string}
                  gstin={computeResult.gstin as string | undefined}
                  ledger={computeResult.credit_ledger as CreditLedgerBlock | undefined}
                  onChanged={computeFromBooks}
                />
                <Gstr3bPortalStatements
                  clientId={clientId}
                  period={computeResult.period as string}
                  gstin={computeResult.gstin as string | undefined}
                  statements={computeResult.portal_statements as PortalStatementBlock[] | undefined}
                  onChanged={computeFromBooks}
                />
                {/* THE THREE PARTS OF THE RETURN'S FACE THAT ARE NOT FIGURES.
                    Table 5.1 (what being late costs, GST-21), what the bank
                    lines you marked as carrying GST put on this return
                    (BANK-24), and the rows filed nil because nothing here can
                    derive them. All three were spelled out inline here and the
                    FIRM-LEVEL GSTR-3B screen showed none of them (GST-22), so
                    the two screens disagreed about how much of the return they
                    show. One component, both screens; every sentence in it is
                    the server's. */}
                <Gstr3bFindings
                  periodWindow={computeResult.period_window as ReturnPeriodWindow | undefined}
                  monthsWithout2b={computeResult.months_without_gstr2b as string[] | undefined}
                  lateFiling={computeResult.late_filing as LateFilingBlock | undefined}
                  reconciliation={computeResult.reconciliation as GLReconciliation | undefined}
                  bankLineCaveats={computeResult.bank_line_caveats as string[] | undefined}
                  undeclarableRows={computeResult.undeclarable_rows as UndeclarableRow[] | undefined}
                  registrationCaveat={computeResult.registration_caveat as string | null | undefined}
                  gstr1TieOut={computeResult.gstr1_tie_out as Gstr1TieOutBlock | null | undefined}
                  reverseChargeTiming={computeResult.reverse_charge_timing as ReverseChargeTiming | null | undefined}
                  lateBills={computeResult.late_bills as LateBillRow[] | null | undefined}
                  papersBehindTheCredit={computeResult.papers_behind_the_credit as PapersBehindTheCredit | null | undefined}
                  distributor={computeResult.distributor as DistributorBlock | null | undefined}
                  importsWaiting={computeResult.imports_waiting as string | null | undefined}
                />
                {/* THE TABLES, not just the totals.
                    The GSTN offline utility is table by table, and a CA
                    reviewing before filing is checking 3.1 and 4, not a single
                    liability figure. This panel showed four numbers and the
                    only way to see the breakdown was the separate firm-level
                    GSTR-3B screen, which most people never reach from a client.
                    Everything below already came back in `working` — it was
                    fetched and thrown away. */}
                <details className="border rounded">
                  <summary className="px-3 py-2 text-sm font-medium cursor-pointer select-none text-ps-body">
                    Table-by-table breakdown
                  </summary>
                  {(() => {
                    const w = computeResult.working as Record<string, Record<string, number>> | undefined;
                    if (!w) return <p className="px-3 pb-3 text-xs text-ps-hint">No working available.</p>;
                    const out = w.outward ?? {};
                    const itcW = w.itc ?? {};
                    const revP = (w.itc_reversal as unknown as { permanent_paise?: Record<string, number> })?.permanent_paise ?? {};
                    const revR = (w.itc_reversal as unknown as { reclaimable_paise?: Record<string, number> })?.reclaimable_paise ?? {};
                    const np = w.net_payable ?? {};
                    // Table 3.1(d). The reverse-charge liability the credit
                    // ledger may not pay (§49(4) with §2(82)), which this
                    // breakdown listed nowhere — so 4(C) minus 3.1(a) appeared
                    // to explain Table 6 and did not.
                    const rcmW = w.rcm_inward ?? {};
                    // A line is clickable only where documents exist behind it.
                    // 4(C) and Table 6 are arithmetic over the lines above, not
                    // things you can list — offering a drill-down that opened
                    // an empty drawer would be the dead-control fault again.
                    const row = (label: string, i?: number, c?: number, sg?: number,
                                 drill?: string) => {
                      const total = (i ?? 0) + (c ?? 0) + (sg ?? 0);
                      return (
                        <tr key={label} className="border-t hover:bg-ps-bg">
                          <td className="px-3 py-1.5 text-ps-label">
                            {drill ? (
                              <button
                                onClick={() => setDetail({
                                  period: computeResult.period as string,
                                  gstin: (computeResult.gstin as string | undefined) || undefined,
                                  line: drill, label, expected: total,
                                })}
                                className="text-link hover:underline text-left"
                              >
                                {label} →
                              </button>
                            ) : label}
                          </td>
                          <td className="px-3 py-1.5 text-right font-mono">{rupees(i ?? 0)}</td>
                          <td className="px-3 py-1.5 text-right font-mono">{rupees(c ?? 0)}</td>
                          <td className="px-3 py-1.5 text-right font-mono">{rupees(sg ?? 0)}</td>
                        </tr>
                      );
                    };
                    return (
                      <div className="px-3 pb-3 overflow-x-auto">
                        <table className="w-full text-xs">
                          <thead className="text-ps-label">
                            <tr className="bg-ps-bg">
                              <th className="px-3 py-1.5 text-left font-medium">&nbsp;</th>
                              <th className="px-3 py-1.5 text-right font-medium">IGST</th>
                              <th className="px-3 py-1.5 text-right font-medium">CGST</th>
                              <th className="px-3 py-1.5 text-right font-medium">SGST</th>
                            </tr>
                          </thead>
                          <tbody>
                            {row("3.1(a) Outward taxable supplies",
                                 out.taxable_igst_paise, out.taxable_cgst_paise, out.taxable_sgst_paise, "3.1a")}
                            {row("3.1(d) Inward supplies liable to reverse charge",
                                 rcmW.igst_paise, rcmW.cgst_paise, rcmW.sgst_paise, "3.1d")}
                            {row("4(A) ITC available (gross)",
                                 itcW.avail_igst_paise, itcW.avail_cgst_paise, itcW.avail_sgst_paise, "4A")}
                            {row("4(B)(1) Reversed — permanent",
                                 revP.igst_paise, revP.cgst_paise, revP.sgst_paise, "4B1")}
                            {row("4(B)(2) Reversed — reclaimable",
                                 revR.igst_paise, revR.cgst_paise, revR.sgst_paise, "4B2")}
                            {row("4(C) Net ITC available",
                                 itcW.net_igst_paise, itcW.net_cgst_paise, itcW.net_sgst_paise)}
                            {row("6 Tax payable after set-off",
                                 np.igst_paise, np.cgst_paise, np.sgst_paise)}
                          </tbody>
                        </table>
                        <p className="text-3xs text-ps-hint mt-2">
                          Click a blue line to see the documents behind it — the detail
                          report, which sums to the figure beside it. 4(C) and Table 6 are
                          arithmetic over the lines above, so they have no documents of
                          their own. Table 4 follows Notification 14/2022-Central Tax with
                          Circular 170/02/2022-GST: 4(A) is gross, §17(5) sits in 4(B)(1)
                          and is not repeated in 4(D), and Table 6 sets off 4(C) — never 4(A).
                          3.1(d) is a LIABILITY, not a credit: §49(4) read with §2(82) bars
                          the credit ledger from paying reverse-charge tax, so it does not
                          enter the set-off and is added to the challan in cash.
                        </p>
                      </div>
                    );
                  })()}
                </details>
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
          <p className="text-sm font-medium">New GSTR-3B</p>
          <input aria-label="New GSTR-3B return period (MMYYYY)" placeholder="Period (MMYYYY)" value={period}
            onChange={(e) => setPeriod(e.target.value)}
            className="w-full border rounded px-3 py-1.5 text-sm" />
          <RegistrationPicker state={reg} id="gstr3b-new-registration"
            disabled={actionInFlight} />
          {newError && <p role="alert" className="text-xs text-state-problem">{newError}</p>}
          <div className="flex gap-2">
            <Button variant="plain" size="none" onClick={saveNew} disabled={actionInFlight || !period || !reg.choice.gstin}
              className="px-3 py-1 bg-gold text-brand-dark rounded text-sm disabled:opacity-50">
              {saving ? "Saving…" : "Save Draft"}
            </Button>
            <button onClick={() => { setShowNew(false); setNewError(null); }} disabled={saving}
              className="px-3 py-1 border rounded text-sm disabled:opacity-50">Cancel</button>
          </div>
        </div>
      )}

      {loading && returns.length === 0 ? <TableSkeleton cols={8} bare /> : (
        <div className="ps-table-scroll"><table className="w-full text-sm border-collapse">
          <thead>
            <tr className="bg-ps-bg text-left">
              <th className="px-3 py-2 border-b">Period</th>
              <th className="px-3 py-2 border-b">GSTIN</th>
              <th className="px-3 py-2 border-b">Tax Liability</th>
              <th className="px-3 py-2 border-b">ITC Claimed</th>
              <th className="px-3 py-2 border-b">After set-off</th>
              <th className="px-3 py-2 border-b">Cash paid</th>
              <th className="px-3 py-2 border-b">Status</th>
              <th className="px-3 py-2 border-b">Actions</th>
            </tr>
          </thead>
          <tbody>
            {returns.flatMap((r) => [
              <tr key={r.id as string} className="border-b hover:bg-ps-bg">
                <td className="px-3 py-2">{r.period as string}</td>
                <td className="px-3 py-2 text-xs">{r.gstin as string}</td>
                <td className="px-3 py-2">{rupees((r.tax_liability_paise as number) ?? 0)}</td>
                <td className="px-3 py-2">{rupees((r.itc_claimed_paise as number) ?? 0)}</td>
                <td className="px-3 py-2">{rupees((r.net_tax_paise as number) ?? 0)}</td>
                {/* Rows saved before migration 339 carry 0 here, which means
                    "not stated" rather than "nothing to pay" — so they fall
                    back to the set-off residual, which is the figure that WAS
                    recorded. Recomputing would run the set-off against books
                    that may have moved since the return was filed. */}
                <td className="px-3 py-2">
                  {rupees(((r.cash_payable_paise as number) || (r.net_tax_paise as number)) ?? 0)}
                </td>
                <td className="px-3 py-2">
                  <span className={`text-xs px-2 py-0.5 rounded-full ${STATUS_COLORS[r.status as string] ?? ""}`}>
                    {r.status as string}
                  </span>
                </td>
                <td className="px-3 py-2 space-x-2">
                  {r.status === "draft" && mayCompute && (
                    <Button variant="plain" size="none" onClick={() => updateStatus(r.id as string, "validated")}
                      disabled={busyRow === r.id}
                      className="text-xs px-2 py-0.5 border rounded hover:bg-ps-muted disabled:opacity-40">
                      {busyRow === r.id ? "Working…" : "Validate"}</Button>
                  )}
                  {(r.status === "validated" || r.status === "ca_approved") && permissionsRead && !mayApprove && (
                    <span className="text-xs text-ps-label">Approving it and recording the filing need permission to approve GST returns, so those buttons are not shown to you</span>
                  )}
                  {r.status === "validated" && mayApprove && (
                    <Button variant="plain" size="none" onClick={() => updateStatus(r.id as string, "ca_approved")}
                      disabled={busyRow === r.id}
                      title="Approval re-checks the return against the books first, which can take a few seconds"
                      className="text-xs px-2 py-0.5 border rounded hover:bg-state-ready-surface text-state-ready disabled:opacity-40">
                      {busyRow === r.id ? "Checking books…" : "CA Approve"}</Button>
                  )}
                  {/* Only on an approved return, because that is where real
                      filing would sit — and only where the server says the
                      walk-through exists. A control that always errors is worse
                      than no control. */}
                  {r.status === "ca_approved" && !readOnly && demoFlows.includes("gstr3b") && (
                    <button onClick={() => setDemo({ id: r.id as string })}
                      className="text-xs px-2 py-0.5 border border-state-attention-border rounded hover:bg-state-attention-hover text-state-attention">
                      Walk through the portal (demo)
                    </button>
                  )}
                  {/* The real thing. The CA files on gst.gov.in and records the
                      acknowledgement here; this PATCH is what writes the
                      public.filings row journal_period_lock_reason reads, and
                      the ARN and date it carries are the ones its lock message
                      quotes (GST-23). */}
                  {r.status === "ca_approved" && mayApprove && (
                    <button onClick={() => { setRowError(null); setFilingRow({ id: r.id as string, period: r.period as string }); }}
                      disabled={busyRow === r.id}
                      className="text-xs px-2 py-0.5 border border-state-ready-border rounded hover:bg-state-ready-surface text-state-ready disabled:opacity-40">
                      Mark as filed
                    </button>
                  )}
                  {/* Unfiled only. A submitted return carries its ARN and the
                      filing record that locks the period — the server refuses
                      both of these for it, and offering them here would be a
                      control that exists only to be told no. */}
                  {UNFILED.includes(r.status as string) && mayCompute && (
                    <Button variant="plain" size="none" onClick={() => recheck(r.id as string)}
                      disabled={busyRow === r.id}
                      title="Check whether the books have changed since this was computed"
                      className="text-xs px-2 py-0.5 border rounded hover:bg-ps-muted disabled:opacity-40">
                      {busyRow === r.id ? "…" : "Recheck"}
                    </Button>
                  )}
                  {UNFILED.includes(r.status as string) && (r.status === "ca_approved" ? mayApprove : mayCompute) && (
                    <Button variant="plain" size="none" onClick={() => deleteReturn(r.id as string, r.period as string)}
                      disabled={busyRow === r.id}
                      title="Delete this saved working. Nothing has been filed."
                      className="text-xs px-2 py-0.5 border border-state-problem-border rounded hover:bg-state-problem-hover text-state-problem disabled:opacity-40">
                      Delete
                    </Button>
                  )}
                </td>
              </tr>,
              freshness[r.id as string] ? (
                <tr key={`${r.id}-fresh`}>
                  <td colSpan={8} className="px-3 pb-3">
                    {freshness[r.id as string].stale ? (
                      <div className="text-xs bg-state-attention-surface text-state-attention border border-state-attention-border rounded px-3 py-2 space-y-1">
                        <p className="font-semibold">
                          The books have changed since this return was computed.
                        </p>
                        {Object.entries(freshness[r.id as string].differences).map(([k, v]) => (
                          <p key={k}>
                            {LABEL_OF[k] ?? k}: saved {rupees(v.saved_paise)} · books now{" "}
                            {rupees(v.books_paise)}{" "}
                            <span className="font-mono">
                              ({v.difference_paise > 0 ? "+" : ""}{rupees(v.difference_paise)})
                            </span>
                          </p>
                        ))}
                        <div className="pt-1">
                          <Button variant="plain" size="none" onClick={() => recompute(r.id as string)}
                            disabled={busyRow === r.id}
                            className="text-xs px-2 py-0.5 border border-state-attention-border rounded hover:bg-state-attention-hover disabled:opacity-40">
                            {busyRow === r.id ? "Recomputing…" : "Recompute from books"}
                          </Button>
                          <span className="ml-2 text-2xs">
                            Recomputing replaces the saved figures and returns this to draft,
                            because an approval of the old ones no longer applies.
                          </span>
                        </div>
                      </div>
                    ) : (
                      <p className="text-xs text-state-ready bg-state-ready-surface border border-state-ready-border rounded px-3 py-2">
                        Still matches the books.
                      </p>
                    )}
                  </td>
                </tr>
              ) : null,
            ])}
            {loadError ? (
              <tr><td colSpan={8} className="px-3 py-6 text-center"><div>
                <p className="text-sm text-state-problem font-medium">{loadError}</p>
                <button onClick={load} className="mt-2 text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-bg text-ps-body">Retry</button>
              </div></td></tr>
            ) : returns.length === 0 && (
              <tr><td colSpan={8}>
                <EmptyState
                  className="py-8"
                  title="No GSTR-3B returns yet"
                  description="A GSTR-3B is a period's summary return with the tax payable. Compute it from the books, then take the prepared figures to the GST portal; nothing is filed from here."
                  action={readOnly ? undefined : (
                    <EmptyStateActions>
                      <EmptyStateAction requires={["gst", "compute"]} label="Compute from Books"
                        onClick={() => setShowCompute(true)} />
                      <EmptyStateAction requires={["gst", "compute"]} variant="secondary" label="New GSTR-3B"
                        onClick={() => setShowNew(true)} />
                    </EmptyStateActions>
                  )}
                />
              </td></tr>
            )}
          </tbody>
        </table></div>
      )}
    </div>
  );
}

// ── GSTR-2B ────────────────────────────────────────────────────────────────
//
// WHAT THIS SCREEN USED TO ASK FOR, AND WHY THAT WAS THE DEFECT
//     "Paste GSTR-2B JSON here (include book_invoices array for
//     reconciliation)". The BOOKS side came out of the same pasted JSON, and
//     the endpoint looked for `data.docDetails[]` keyed on `sgstin` — a shape
//     the portal never produces. So a CA who pasted a genuine download got
//     "Matched 0, Mismatched 0, Missing 0", a clean result from comparing
//     nothing against nothing.
//
//     The books are now read server-side from purchase_bills for the period,
//     the answer is persisted to gstr2a_records, and it reloads.

const TABS: { id: GSTTab; label: string; requires?: readonly [string, string] }[] = [
  { id: "dashboard", label: "Dashboard" },
  { id: "gstr1", label: "GSTR-1" },
  // Its own tab, next to GSTR-1 and not inside it: an amendment is a
  // correction to a period ALREADY FILED, declared in a different return.
  // Putting it under the return being prepared reads as "edit the GSTR-1",
  // which is the one thing CGST Act §37 does not allow.
  { id: "amendments", label: "Amendments" },
  { id: "gstr3b", label: "GSTR-3B" },
  // Beside GSTR-3B, because 4(B)(2) and 4(D)(1) are its tables — and separate
  // from it, because the register CLASSIFIES journals the CA already posted
  // rather than being part of computing the return.
  { id: "itc", label: "ITC Register" },
  { id: "gstr9", label: "GSTR-9", requires: ["gst", "compute"] },
  { id: "gstr2b", label: "GSTR-2B Recon" },
  { id: "history", label: "Filing History" },
  // POST-A-207: what the client answered about the month, beside the work it is for.
  { id: "answers", label: "Client\u2019s answers", requires: ["portal", "read"] },
  // GST-20. Last, because most clients hold one registration and never open
  // it — but it is on THIS screen rather than the client record, because what
  // it decides is which return is filed under which number.
  { id: "registrations", label: "Registrations" },
];

export default function GSTWorkspacePage() {
  const { clientId } = useClientNav();
  const [tab, setTab] = useState<GSTTab>("dashboard");
  const { can, resolved } = usePermissions();
  const tabs = TABS.filter((t) => !t.requires || !resolved || can(t.requires[0], t.requires[1]));
  // A link may open a tab by ?tab=<id> (the morning digest's GSTR-2B section opens "itc",
  // where the §16(4) radar it summarises lives). Validated against this screen's own TABS,
  // and a tab that asks a permission is opened only once the caller is known to hold it.
  // Keyed on the VALUE, as the purchases and bank screens are, and a value is applied
  // once, so a click on another tab is not snapped back by a query string that has not
  // changed or by the permissions arriving.
  const { tab: tabParam, doc: openDoc } = openedAt(useSearchParams().toString());
  const appliedTabParam = useRef<string | null>(null);
  useEffect(() => {
    if (tabParam === appliedTabParam.current) return;
    const wanted = TABS.find((t) => t.id === tabParam);
    if (!wanted) return;
    if (wanted.requires && !(resolved && can(wanted.requires[0], wanted.requires[1]))) return;
    appliedTabParam.current = tabParam;
    setTab(wanted.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tabParam, resolved]);

  if (!clientId || clientId === "_placeholder") {
    return <p className="text-sm text-ps-label p-4 sm:p-6">Select a client to view GST workspace.</p>;
  }

  return (
    <div className="p-4 sm:p-6 space-y-6">
      <div className="flex items-center justify-between">
        <div className="flex flex-wrap items-baseline gap-x-3">
          <h2 className="text-xl font-semibold">GST Compliance Workspace</h2>
          <HowThisScreenWorks />
        </div>
        <Badge variant="outline" className="text-state-attention border-state-attention-border bg-state-attention-surface text-xs">
          CA Review Required before filing
        </Badge>
      </div>

      <div className="flex gap-1 border-b ps-tabs">
        {tabs.map((t) => (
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
        {tab === "dashboard" && <GSTDashboard clientId={clientId} />}
        {tab === "gstr1" && <GSTR1Tab clientId={clientId} />}
        {tab === "amendments" && <AmendmentsTab clientId={clientId} />}
        {tab === "itc" && (
          <>
            {/* §16(4): credit not yet claimed and the date it lapses (gst-15) */}
            <ItcTimeBarRadar clientId={clientId} />
            <ItcRegisterTab clientId={clientId} />
          </>
        )}
        {tab === "gstr3b" && <GSTR3BTab clientId={clientId} />}
        {tab === "gstr2b" && <GSTR2BTab clientId={clientId} />}
        {tab === "history" && <FilingHistoryTab clientId={clientId} />}
        {tab === "answers" && <ClientAnswers clientId={clientId} purpose="gst" />}
        {tab === "gstr9" && <GSTR9Tab clientId={clientId} />}
        {tab === "registrations" && <RegistrationsTab clientId={clientId} openDoc={openDoc} />}
      </div>
    </div>
  );
}

// What Reports draws a return from, read only (components/gst/GstReturnReport), and what the GSTR-3B detail drawer reads
// with (components/gst/Gstr3bDetailDrawer). Declared above as plain functions; exported here in one place.
export { GSTR1Tab, GSTR3BTab, GSTR2BTab, FilingHistoryTab, GSTR9Tab, apiFetch, rupees };
