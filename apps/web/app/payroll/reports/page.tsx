"use client";

/**
 * Payroll Reports — PracticeSync AI
 *
 * IT Act Section 192 (TDS on Salary), Code on Social Security 2020 (PF, ESI)
 * All monetary values stored and computed in integer paise.
 * IT Act Section 234B/234C: interest on under-payment of advance tax / TDS.
 *
 * Reports:
 *  1. Payslip Summary   — one payroll run (a client, a month), and the
 *                        month-end pack: the salary register and every
 *                        payslip in one zip, both built by the server
 *  2. Year-to-Date      — month-by-month breakdown per employee (Form 16 prep)
 *  3. Cost to Company   — Gross + Employer PF + Employer ESI per employee
 *  4. TDS Projection    — month-by-month TDS plan to avoid 234B/234C interest
 *  5. Year End Summary  — annual totals for Form 24Q reconciliation
 *  6. Statutory Dues Calendar — all PF/ESI/PT/TDS due dates for a financial year
 */

import { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import {
  ArrowLeft, Download, AlertCircle, AlertTriangle, CheckCircle, Clock,
  BarChart2, CalendarDays, TrendingUp, Users, IndianRupee, FileText,
  Banknote,
} from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { useSlips } from "@/lib/payroll/useSlips";
import { OtherDeductions } from "@/components/payroll/OtherDeductions";
import { otherDeductionsOf } from "@/lib/payroll/otherDeductions";
import { employerCostOf } from "@/lib/payroll/types";
import type {
  Employee, EmployeeYearTotals, PayrollRun, PayrollSlip,
} from "@/lib/payroll/types";
import { getFirmId } from "@/lib/data/getFirmId";
import { MonthlyReview } from "@/components/payroll/MonthlyReview";
import { toLocalISO, dueDateUrgency, fromLocalISO, istToday } from "@/lib/dateMath";
import { formatDate, formatMonthYear } from "@/lib/dates/format";
import { api, type ApiResp, type PayrollDepositDueDates_FY, type PayrollTdsProjection } from "@/lib/api";
import { downloadCsv, toCsvRows } from "@/lib/export/csv";
import { unreadSentence } from "@/lib/export/unread";
import { toast } from "@/components/ui/use-toast";
import { formatPaise } from "@/lib/money/format";
import { PageHeader } from "@/components/ui/page-header";
import { MY_PRACTICE, openedForChoice, type PickerClient } from "@/lib/payroll/openedFor";
import { useOpenedFor } from "@/lib/payroll/useOpenedFor";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { SectionPlaceholder, PagePlaceholder } from "@/components/ui/page-frame";

// ── Types ─────────────────────────────────────────────────────────────────

type DueCategory = "PF" | "ESI" | "PT" | "TDS";
type DueStatus = "overdue" | "due-soon" | "upcoming";

type StatutoryDueRow = {
  id: string;
  label: string;
  description: string;
  dueDate: string; // display string
  dueDateObj: Date;
  portal: string;
  status: DueStatus;
  category: DueCategory;
};


// ── Financial Year helpers ────────────────────────────────────────────────

/** Returns e.g. "2025-26" for a given start year */
function fyLabel(year: number): string {
  return `${year}-${String(year + 1).slice(2)}`;
}

/** Returns start year of a FY string like "2025-26" */
function fyStartYear(fy: string): number {
  return parseInt(fy.split("-")[0], 10);
}

/** Returns ordered months ["YYYY-MM", ...] for a financial year (Apr–Mar) */
function fyMonths(fy: string): string[] {
  const start = fyStartYear(fy);
  const months: string[] = [];
  for (let m = 4; m <= 12; m++) {
    months.push(`${start}-${String(m).padStart(2, "0")}`);
  }
  for (let m = 1; m <= 3; m++) {
    months.push(`${start + 1}-${String(m).padStart(2, "0")}`);
  }
  return months;
}

/** Detect the financial year string for a "YYYY-MM" month string */
function fyForMonth(month: string): string {
  const [y, m] = month.split("-").map(Number);
  const start = m >= 4 ? y : y - 1;
  return fyLabel(start);
}

/** Current financial year */
function currentFy(): string {
  const now = istToday();
  const y = now.getFullYear();
  const m = now.getMonth() + 1; // 1-indexed
  return fyLabel(m >= 4 ? y : y - 1);
}

// ── Statutory Dues Calendar helpers ──────────────────────────────────────

// This was byte-identical to app/payroll/page.tsx's getDueDateStatus. The rule
// now lives once, in lib/dateMath.dueDateUrgency.
function dueDateStatus(due: Date, today: Date): DueStatus {
  return dueDateUrgency(toLocalISO(due), toLocalISO(today));
}

/**
 * The statutory due dates for one financial year.
 *
 * THE DATES THE ENGINE OWNS NOW COME FROM IT (PAY-19). The monthly deposits
 * (EPF, ESI, TDS Rule 30(2)) and the four quarterly TDS
 * return dates (Rule 31A(2)) are served by
 * GET /api/compliance/payroll-deposit-due-dates/fy, from
 * services/compliance_engine.py — the single source CLAUDE.md names for every
 * due date in this product.
 *
 * WHAT THIS FUNCTION USED TO DO AND NO LONGER DOES:
 *
 *   * it INVENTED a monthly Professional Tax row for every month of the year,
 *     dated the last day of the month and described as "Maharashtra: ₹200 if
 *     > ₹10,000" — for every client, whatever state its employees are in. The
 *     engine deliberately has no PT date: it is fixed by each state, there is
 *     no single rule, and this app models the slabs for four states of
 *     twenty-two. It is reported as a named gap instead, because a calendar
 *     with a silently missing row cannot be told from one whose client has no
 *     PT liability.
 *
 *   * it OMITTED the ESI deposit (the 15th) and the monthly salary TDS deposit
 *     (the 7th; 30 April for March) — the two that attract interest.
 *     §201(1A)(ii) runs 1.5% a month from the date of DEDUCTION.
 *
 * The ESI RETURNS come from the engine too since 26-12-2026 (POST-A-732, POST-A-905): the half-year's, by the regulations of its own time,
 * and Form 8B for each month that owes one. The server sends the sentence shown on each.
 */
function buildStatutoryCalendar(
  fy: string,
  today: Date,
  served: PayrollDepositDueDates_FY | null,
): StatutoryDueRow[] {
  const start = fyStartYear(fy);
  const rows: StatutoryDueRow[] = [];

  // ESI returns, soonest first. The first is for the half-year that ended with the last financial year.
  for (const r of served?.esi_returns ?? []) {
    const due = fromLocalISO(r.due_date);
    if (!due) continue;
    rows.push({
      id: `esi-return-${r.kind}-${r.period_end}`,
      label: `${r.label}: ${formatDate(r.period_start)} to ${formatDate(r.period_end)}`,
      description: r.note,
      dueDate: formatDate(r.due_date),
      dueDateObj: due,
      portal: "ESIC Portal",
      status: dueDateStatus(due, today),
      category: "ESI",
    });
  }

  // ── Everything the engine owns ──────────────────────────────────────────
  for (const m of served?.months ?? []) {
    const periodLabel = formatMonthYear(toLocalISO(new Date(m.year, m.month - 1, 1)));
    for (const d of m.deposits) {
      const due = fromLocalISO(d.due_date);
      if (!due) continue;
      rows.push({
        id: `deposit-${m.year}-${m.month}-${d.label}`,
        label: `${d.label} — ${periodLabel}`,
        description: `${d.statute} — ${d.authority}`,
        dueDate: formatDate(d.due_date),
        dueDateObj: due,
        portal: d.authority,
        status: dueDateStatus(due, today),
        category: d.label.startsWith("EPF") ? "PF"
          : d.label.startsWith("ESI") ? "ESI" : "TDS",
      });
    }
  }
  for (const r of served?.returns ?? []) {
    const due = fromLocalISO(r.due_date);
    if (!due) continue;
    rows.push({
      id: `return-${r.quarter}`,
      label: `${r.label} — FY ${fy}`,
      description: `${r.statute} — quarterly TDS return on salary`,
      dueDate: formatDate(r.due_date),
      dueDateObj: due,
      portal: "e-filing portal (incometax.gov.in)",
      status: dueDateStatus(due, today),
      category: "TDS",
    });
  }

  rows.sort((a, b) => a.dueDateObj.getTime() - b.dueDateObj.getTime());
  return rows;
}

// ── Status / Category Badges ──────────────────────────────────────────────

function StatusBadge({ status }: { status: DueStatus }) {
  if (status === "overdue") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium bg-state-problem-surface text-state-problem">
        <AlertTriangle size={11} />Overdue
      </span>
    );
  }
  if (status === "due-soon") {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium bg-state-attention-surface text-state-attention">
        <Clock size={11} />Due Soon
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium bg-ps-muted text-ps-label">
      <CheckCircle size={11} />Upcoming
    </span>
  );
}

function CategoryBadge({ category }: { category: DueCategory }) {
  const styles: Record<DueCategory, string> = {
    PF: "bg-ps-muted text-ps-body",
    ESI: "bg-ps-muted text-ps-body",
    PT: "bg-ps-muted text-ps-body",
    TDS: "bg-ps-muted text-ps-body",
  };
  return (
    <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-semibold ${styles[category]}`}>
      {category}
    </span>
  );
}

// ── 1. Payslip Summary ────────────────────────────────────────────────────

function PayslipSummaryTab({
  runs, employees, clientNames,
}: { runs: PayrollRun[]; employees: Employee[]; clientNames: Record<string, string> }) {
  // THE SELECTOR IS A RUN, NOT A MONTH. It used to be a month, and a firm that
  // runs payroll for two clients in August had both clients' employees in one
  // table under one TOTAL — a number that is nobody's payroll. A run is exactly
  // one client for exactly one month, which is also what a salary register and
  // a payslip pack are.
  const runOptions = [...runs].sort(
    (a, b) => b.month.localeCompare(a.month)
           || (clientNames[a.client_id] ?? "").localeCompare(clientNames[b.client_id] ?? ""),
  );
  const [selectedRunId, setSelectedRunId] = useState(runOptions[0]?.id ?? "");
  const [busy, setBusy] = useState<"" | "register" | "payslips">("");
  const [note, setNote] = useState<{ kind: "ok" | "warn" | "error"; text: string } | null>(null);

  const run = runs.find(r => r.id === selectedRunId);
  // ONE run's payslips, which is exactly the table below. This screen used to
  // hold every payslip in the firm and filter it here.
  const { slips: runSlips, loading: slipsLoading, error: slipsError } =
    useSlips(selectedRunId ? { run_id: selectedRunId } : null, employees, runs);

  const totals = runSlips.reduce(
    (acc, s) => ({
      gross: acc.gross + s.gross_paise,
      pf: acc.pf + s.pf_employee_paise,
      esi: acc.esi + s.esi_employee_paise,
      pt: acc.pt + s.pt_paise,
      tds: acc.tds + s.tds_paise,
      net: acc.net + s.net_paise,
    }),
    { gross: 0, pf: 0, esi: 0, pt: 0, tds: 0, net: 0 },
  );

  // Both files are built by the SERVER. The register used to be assembled here
  // out of `paise / 100`, from the eight columns this screen happened to load —
  // so it carried no attendance, no employer contributions and no one-time
  // earnings, and a CA reconciling it against the bank advice was reading a
  // different document from the one payroll actually paid.
  async function downloadRegister(): Promise<void> {
    if (!run) return;
    setBusy("register"); setNote(null);
    try {
      await api.payroll.downloadSalaryRegister(run.client_id, run.month);
    } catch (err) {
      setNote({ kind: "error", text: err instanceof Error ? err.message : "Could not build the register" });
    } finally {
      setBusy("");
    }
  }

  async function downloadPayslips(): Promise<void> {
    if (!run) return;
    setBusy("payslips"); setNote(null);
    try {
      const problems = await api.payroll.downloadRunPayslips(run.id, run.month);
      // A zip one file short is a trap nobody counts their way out of, so the
      // employees it could not render are said out loud rather than left to be
      // noticed.
      setNote(problems.length
        ? { kind: "warn", text: `The zip is missing ${problems.length} payslip${problems.length === 1 ? "" : "s"}: ${problems.join("; ")}` }
        : { kind: "ok", text: `${runSlips.length} payslips downloaded.` });
    } catch (err) {
      setNote({ kind: "error", text: err instanceof Error ? err.message : "Could not build the payslips" });
    } finally {
      setBusy("");
    }
  }

  return (
    <>
    <SliceState loading={slipsLoading} error={slipsError} />
    <Card>
      <CardHeader className="pb-3">
        <div className="flex flex-row items-start justify-between flex-wrap gap-3">
          <div>
            <CardTitle className="text-base">Payslip Summary</CardTitle>
            <p className="text-xs text-ps-label mt-0.5">One client, one month — the month-end pack</p>
          </div>
          <div className="flex items-center gap-2 flex-wrap max-sm:min-w-0 max-sm:max-w-full">
            <select aria-label="Payroll run"
              className="border rounded-lg px-3 py-2 text-sm max-w-full"
              value={selectedRunId}
              onChange={e => { setSelectedRunId(e.target.value); setNote(null); }}
            >
              {runOptions.length === 0 && <option value="">No payroll runs</option>}
              {runOptions.map(r => (
                <option key={r.id} value={r.id}>
                  {(clientNames[r.client_id] ?? "Client")} — {formatMonthYear(r.month)}
                </option>
              ))}
            </select>
            <Button
              size="sm" variant="outline" onClick={downloadRegister}
              disabled={!run || busy !== ""}
              className="flex items-center gap-1.5"
            >
              <Download size={13} />{busy === "register" ? "Building…" : "Salary register"}
            </Button>
            <Button
              size="sm" variant="outline" onClick={downloadPayslips}
              disabled={!run || runSlips.length === 0 || busy !== ""}
              className="flex items-center gap-1.5"
            >
              <FileText size={13} />{busy === "payslips" ? "Building…" : "Payslips (zip)"}
            </Button>
          </div>
        </div>
        {note && (
          <p className={`text-xs mt-3 ${
            note.kind === "error" ? "text-state-problem"
            : note.kind === "warn" ? "text-state-attention"
            : "text-state-ready"}`}>
            {note.text}
          </p>
        )}
      </CardHeader>
      <CardContent className="p-0">
        {runSlips.length === 0 ? (
          <p className="text-center text-ps-hint py-12 text-sm">
            {run ? `No payslips in the ${formatMonthYear(run.month)} run.` : "No payroll runs yet."}
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-xs font-medium text-ps-label uppercase tracking-wide bg-ps-bg">
                  <th className="text-left py-3 px-4">Employee</th>
                  <th className="text-left py-3 px-4">PAN</th>
                  <th className="text-right py-3 px-4">Gross</th>
                  <th className="text-right py-3 px-4">PF</th>
                  <th className="text-right py-3 px-4">ESI</th>
                  <th className="text-right py-3 px-4">PT</th>
                  <th className="text-right py-3 px-4">TDS</th>
                  <th className="text-right py-3 px-4">Other</th>
                  <th className="text-right py-3 px-4">Net Pay</th>
                </tr>
              </thead>
              <tbody>
                {runSlips.map(s => (
                  <tr key={s.id} className="border-b hover:bg-ps-bg">
                    <td className="py-3 px-4 font-medium">{s.employee?.name ?? "—"}</td>
                    <td className="py-3 px-4 font-mono text-xs text-ps-label">{s.employee?.pan || "—"}</td>
                    <td className="py-3 px-4 text-right font-mono">{formatPaise(s.gross_paise)}</td>
                    <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(s.pf_employee_paise)}</td>
                    <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(s.esi_employee_paise)}</td>
                    <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(s.pt_paise)}</td>
                    <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(s.tds_paise)}</td>
                    <OtherDeductions of={s} className="py-3 px-4 text-right font-mono text-money-out" />
                    <td className="py-3 px-4 text-right font-mono font-semibold text-money-in">{formatPaise(s.net_paise)}</td>
                  </tr>
                ))}
                <tr className="bg-ps-bg font-semibold border-t-2 border-ps-border">
                  <td className="py-3 px-4" colSpan={2}>Total ({runSlips.length} employees)</td>
                  <td className="py-3 px-4 text-right font-mono">{formatPaise(totals.gross)}</td>
                  <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(totals.pf)}</td>
                  <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(totals.esi)}</td>
                  <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(totals.pt)}</td>
                  <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(totals.tds)}</td>
                  <OtherDeductions of={runSlips} className="py-3 px-4 text-right font-mono text-money-out" />
                  <td className="py-3 px-4 text-right font-mono text-money-in">{formatPaise(totals.net)}</td>
                </tr>
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
    </>
  );
}

// ── 2. Year-to-Date ───────────────────────────────────────────────────────

/** PAY-27 — the three questions of the 3rd, on one tab.
 *
 *  THE SELECTOR IS A RUN, NOT A MONTH, and the reason is the one
 *  `PayslipSummaryTab` records: a firm running payroll for two clients in
 *  August would otherwise have both clients under one TOTAL, which is nobody's
 *  payroll. A run is exactly one client for exactly one month, which is also
 *  what a bank advice is — a payment file spanning two clients is two clients'
 *  money in one instruction.
 */
function MonthlyReviewTab({ runs, clientNames }: {
  runs: PayrollRun[]; clientNames: Record<string, string>;
}) {
  const runOptions = [...runs].sort(
    (a, b) => b.month.localeCompare(a.month)
           || (clientNames[a.client_id] ?? "").localeCompare(clientNames[b.client_id] ?? ""),
  );
  const [selectedRunId, setSelectedRunId] = useState(runOptions[0]?.id ?? "");
  const run = runs.find(r => r.id === selectedRunId);

  return (
    <div className="space-y-4">
      <div className="flex items-end gap-3 flex-wrap">
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">Payroll run</label>
          <select aria-label="Payroll run" value={selectedRunId} onChange={e => setSelectedRunId(e.target.value)}
            className="px-3 py-1.5 border border-ps-border rounded-lg text-xs min-w-[16rem]">
            {runOptions.length === 0 && <option value="">No payroll runs</option>}
            {runOptions.map(r => (
              <option key={r.id} value={r.id}>
                {(clientNames[r.client_id] ?? "Client")} — {formatMonthYear(r.month)}
              </option>
            ))}
          </select>
        </div>
      </div>

      {run ? (
        <MonthlyReview clientId={run.client_id} month={run.month} />
      ) : (
        <EmptyState
          className="py-10"
          title="No payroll runs yet"
          description="A run is computed in a client's own Payroll tab. Open the client from the Clients list and compute a month; this review then compares it with the month before."
          action={
            <EmptyStateActions>
              <EmptyStateAction requires={["payroll", "write"]} label="Open the Clients list" href="/clients" variant="secondary" />
            </EmptyStateActions>
          }
        />
      )}
    </div>
  );
}

function YtdTab({ employees, runs, fyOptions }: {
  employees: Employee[]; runs: PayrollRun[]; fyOptions: string[];
}) {
  const [selectedFy, setSelectedFy] = useState(fyOptions[0] ?? currentFy());
  const [selectedEmpId, setSelectedEmpId] = useState(employees[0]?.id ?? "");

  const months = fyMonths(selectedFy);
  const emp = employees.find(e => e.id === selectedEmpId);
  // ONE employee, ONE year: twelve rows, twelve payslips.
  const { slips, loading: slipsLoading, error: slipsError } = useSlips(
    selectedEmpId ? { employee_id: selectedEmpId, financial_year: selectedFy } : null,
    employees, runs);

  type YtdRow = {
    month: string;
    gross: number;
    pf: number;
    esi: number;
    pt: number;
    tds: number;
    other: number;
    totalDeductions: number;
    net: number;
    ytdGross: number;
    ytdTds: number;
    ytdNet: number;
  };

  const rows: YtdRow[] = [];
  let ytdGross = 0;
  let ytdTds = 0;
  let ytdNet = 0;

  for (const month of months) {
    const slip = slips.find(s => s.employee_id === selectedEmpId && s.run?.month === month);
    const gross = slip?.gross_paise ?? 0;
    const pf = slip?.pf_employee_paise ?? 0;
    const esi = slip?.esi_employee_paise ?? 0;
    const pt = slip?.pt_paise ?? 0;
    const tds = slip?.tds_paise ?? 0;
    const other = slip ? otherDeductionsOf(slip) : 0;
    const net = slip?.net_paise ?? 0;
    ytdGross += gross;
    ytdTds += tds;
    ytdNet += net;
    rows.push({ month, gross, pf, esi, pt, tds, other, totalDeductions: pf + esi + pt + tds + other, net, ytdGross, ytdTds, ytdNet });
  }

  function exportCsv(): void {
    // Twelve months of nil pay is what a failed read of the payslips used to export (POST-A-464): refused in words instead.
    const refused = unreadSentence("payslips for this employee and year", slipsError);
    if (refused) { toast({ title: refused, variant: "destructive" }); return; }
    const header = "Month,Gross,PF,ESI,PT,TDS,Other (loan and Labour Welfare Fund),Total Deductions,Net Pay,YTD Gross,YTD TDS,YTD Net";
    const csvRows = rows.map(r =>
      [
        formatMonthYear(r.month),
        (r.gross / 100).toFixed(2),
        (r.pf / 100).toFixed(2),
        (r.esi / 100).toFixed(2),
        (r.pt / 100).toFixed(2),
        (r.tds / 100).toFixed(2),
        (r.other / 100).toFixed(2),
        (r.totalDeductions / 100).toFixed(2),
        (r.net / 100).toFixed(2),
        (r.ytdGross / 100).toFixed(2),
        (r.ytdTds / 100).toFixed(2),
        (r.ytdNet / 100).toFixed(2),
      ]
    );
    downloadCsv(`YTD_${emp?.name ?? "employee"}_FY${selectedFy}.csv`,
                toCsvRows([header.split(","), ...csvRows]));
  }

  return (
    <>
    <SliceState loading={slipsLoading} error={slipsError} />
    <Card>
      <CardHeader className="flex flex-row items-center justify-between pb-3 max-sm:flex-col max-sm:items-start max-sm:gap-3">
        <div>
          <CardTitle className="text-base">Year-to-Date (YTD)</CardTitle>
          <p className="text-xs text-ps-label mt-0.5">Month-by-month breakdown — used for Form 16 preparation (IT Act Section 203; Form 130, section 395(4) of the Income-tax Act 2025, from FY 2026-27)</p>
        </div>
        <div className="flex items-center gap-3 flex-wrap">
          <select aria-label="Financial year"
            className="border rounded-lg px-3 py-2 text-sm"
            value={selectedFy}
            onChange={e => setSelectedFy(e.target.value)}
          >
            {fyOptions.map(fy => <option key={fy} value={fy}>FY {fy}</option>)}
          </select>
          <select aria-label="Employee"
            className="border rounded-lg px-3 py-2 text-sm"
            value={selectedEmpId}
            onChange={e => setSelectedEmpId(e.target.value)}
          >
            {employees.map(e => <option key={e.id} value={e.id}>{e.name}</option>)}
          </select>
          <Button size="sm" variant="outline" onClick={exportCsv} disabled={!selectedEmpId || slipsLoading || !!slipsError} className="flex items-center gap-1.5">
            <Download size={13} />Export CSV
          </Button>
        </div>
      </CardHeader>
      <CardContent className="p-0">
        {!emp ? (
          <EmptyState
            className="py-12"
            title="No employees found"
            description="Add the client's employees under People; their year-to-date pay is shown here once a run has paid them."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["payroll", "write"]} label="Go to People" href="/payroll/people" variant="secondary" />
              </EmptyStateActions>
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-xs font-medium text-ps-label uppercase tracking-wide bg-ps-bg">
                  <th className="text-left py-3 px-4">Month</th>
                  <th className="text-right py-3 px-4">Gross</th>
                  <th className="text-right py-3 px-4">PF</th>
                  <th className="text-right py-3 px-4">ESI</th>
                  <th className="text-right py-3 px-4">PT</th>
                  <th className="text-right py-3 px-4">TDS</th>
                  <th className="text-right py-3 px-4">Other</th>
                  <th className="text-right py-3 px-4">Total Ded.</th>
                  <th className="text-right py-3 px-4">Net Pay</th>
                  <th className="text-right py-3 px-4 bg-brand-surface">YTD Gross</th>
                  <th className="text-right py-3 px-4 bg-brand-surface">YTD TDS</th>
                  <th className="text-right py-3 px-4 bg-brand-surface">YTD Net</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(r => (
                  <tr
                    key={r.month}
                    className={`border-b hover:bg-ps-bg ${r.gross === 0 ? "text-ps-hint" : ""}`}
                  >
                    <td className="py-3 px-4 font-medium text-ps-body">{formatMonthYear(r.month)}</td>
                    <td className="py-3 px-4 text-right font-mono">{r.gross > 0 ? formatPaise(r.gross) : "—"}</td>
                    <td className="py-3 px-4 text-right font-mono text-money-out">{r.pf > 0 ? formatPaise(r.pf) : "—"}</td>
                    <td className="py-3 px-4 text-right font-mono text-money-out">{r.esi > 0 ? formatPaise(r.esi) : "—"}</td>
                    <td className="py-3 px-4 text-right font-mono text-money-out">{r.pt > 0 ? formatPaise(r.pt) : "—"}</td>
                    <td className="py-3 px-4 text-right font-mono text-money-out">{r.tds > 0 ? formatPaise(r.tds) : "—"}</td>
                    <td className="py-3 px-4 text-right font-mono text-money-out">{r.other > 0 ? formatPaise(r.other) : "—"}</td>
                    <td className="py-3 px-4 text-right font-mono text-money-out">{r.totalDeductions > 0 ? formatPaise(r.totalDeductions) : "—"}</td>
                    <td className="py-3 px-4 text-right font-mono font-semibold text-money-in">{r.net > 0 ? formatPaise(r.net) : "—"}</td>
                    <td className="py-3 px-4 text-right font-mono bg-brand-surface/50 font-semibold text-ps-ink">{formatPaise(r.ytdGross)}</td>
                    {/* The YTD trio share `bg-brand-surface/50` as a COLUMN-GROUP shade, so the
                        surface is not this cell's to move — the ink is. Tax withheld
                        under §192 is not a problem: §198 deems it income received and
                        §199 gives the employee credit for it. It takes the same neutral
                        as the YTD Gross cell beside it. (The rest of this file's
                        deduction colouring is T4-b's judgement pass, not this rule.) */}
                    <td className="py-3 px-4 text-right font-mono bg-brand-surface/50 text-ps-body">{formatPaise(r.ytdTds)}</td>
                    <td className="py-3 px-4 text-right font-mono bg-brand-surface/50 text-ps-ink font-semibold">{formatPaise(r.ytdNet)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
    </>
  );
}

// ── 3. Cost to Company ────────────────────────────────────────────────────

type CtcRow = {
  slip: PayrollSlip;
  gross: number;
  employerPf: number;
  employerEsi: number;
  edli: number;
  admin: number;
  lwf: number;
  nps: number;
  totalCtc: number;
};

/**
 * Cost to company, READ off the slip rather than re-derived (PAY-09).
 *
 * This used to compute employer PF as `min(basic x 12%, ₹1,800)` and employer
 * ESI as `gross x 3.25%` when this month's gross was under ₹21,000 — the four
 * exact drifts app/payroll/statutory/page.tsx was rewritten to remove, in a CSV
 * the CA hands to the client:
 *
 *   * the base is not the basic. The Code on Social Security s.2(88) wage base
 *     (migration 334) folds DA and the deemed-wages excess back in;
 *   * `eps_eligible` splits the employer's 12% between EPF and EPS, and
 *     GSR 609(E) excludes some employees from EPS altogether;
 *   * ESI's ceiling is fixed for the CONTRIBUTION PERIOD (Rule 50), not tested
 *     month by month — an employee who crosses ₹21,000 in October keeps
 *     contributing to 31 March;
 *   * EDLI and the admin charge are the employer's cost too (migration 329)
 *     and were simply absent.
 *
 * Measured on the finding: an employee on ₹10,000 basic + ₹8,000 special
 * allowance + ₹4,000 HRA has ₹1,800 employer PF plus ₹75 EDLI and ₹75 admin on
 * the stored slip, and this screen showed ₹1,200 — about ₹9,000 a year
 * understated, for an employee with no DA at all.
 */
function buildCtcRows(monthSlips: PayrollSlip[]): CtcRow[] {
  return monthSlips.map(s => {
    const cost = employerCostOf(s);
    return {
      slip: s,
      gross: s.gross_paise,
      employerPf: cost.pf,
      employerEsi: cost.esi,
      edli: cost.edli,
      admin: cost.admin,
      lwf: cost.lwf,
      nps: cost.nps,
      totalCtc: s.gross_paise + cost.total,
    };
  });
}

function CtcTab({ runs, employees }: { runs: PayrollRun[]; employees: Employee[] }) {
  const availableMonths = Array.from(new Set(runs.map(r => r.month))).sort().reverse();
  const [selectedMonth, setSelectedMonth] = useState(availableMonths[0] ?? "");

  // ONE month across the firm — one row per employee, which is the table.
  const { slips: monthSlips, loading: slipsLoading, error: slipsError } =
    useSlips(selectedMonth ? { month: selectedMonth } : null, employees, runs);
  const ctcRows = buildCtcRows(monthSlips);

  const totals = ctcRows.reduce(
    (acc, r) => ({
      gross: acc.gross + r.gross,
      employerPf: acc.employerPf + r.employerPf,
      employerEsi: acc.employerEsi + r.employerEsi,
      edli: acc.edli + r.edli,
      admin: acc.admin + r.admin,
      lwf: acc.lwf + r.lwf,
      nps: acc.nps + r.nps,
      totalCtc: acc.totalCtc + r.totalCtc,
    }),
    { gross: 0, employerPf: 0, employerEsi: 0, edli: 0, admin: 0, lwf: 0, nps: 0, totalCtc: 0 },
  );

  function exportCsv(): void {
    // The headers no longer quote a rate. "Employer PF (12%)" was a claim about
    // how the figure was reached, and it was not reached that way — the EPS
    // split and the s.2(88) base mean the stored figure is not 12% of anything
    // on this row. EDLI and the admin charge get their own columns because a
    // client reading a CTC needs to see what the employer actually bears.
    const refused = unreadSentence("payslips for this month", slipsError);
    if (refused) { toast({ title: refused, variant: "destructive" }); return; }
    const header = "Employee,PAN,Gross Salary,Employer PF,Employer ESI,EDLI,PF Admin Charges,Labour Welfare Fund,Employer NPS,Total CTC";
    const rows = ctcRows.map(r => {
      const emp = r.slip.employee;
      return [
        emp?.name ?? "", emp?.pan ?? "",
        (r.gross / 100).toFixed(2),
        (r.employerPf / 100).toFixed(2),
        (r.employerEsi / 100).toFixed(2),
        (r.edli / 100).toFixed(2),
        (r.admin / 100).toFixed(2),
        (r.lwf / 100).toFixed(2),
        (r.nps / 100).toFixed(2),
        (r.totalCtc / 100).toFixed(2),
      ];
    });
    const footer = [
      "TOTAL", "",
      (totals.gross / 100).toFixed(2),
      (totals.employerPf / 100).toFixed(2),
      (totals.employerEsi / 100).toFixed(2),
      (totals.edli / 100).toFixed(2),
      (totals.admin / 100).toFixed(2),
      (totals.lwf / 100).toFixed(2),
      (totals.nps / 100).toFixed(2),
      (totals.totalCtc / 100).toFixed(2),
    ];
    downloadCsv(`CTC_${selectedMonth}.csv`,
                toCsvRows([header.split(","), ...rows, footer]));
  }

  return (
    <>
    <SliceState loading={slipsLoading} error={slipsError} />
    <Card>
      <CardHeader className="flex flex-row items-center justify-between pb-3 max-sm:flex-col max-sm:items-start max-sm:gap-3">
        <div>
          <CardTitle className="text-base">Cost to Company (CTC)</CardTitle>
          <p className="text-xs text-ps-label mt-0.5">Gross + Employer PF + ESI + EDLI + admin charges + Labour Welfare Fund + NPS, as computed on each payslip — Code on Social Security, 2020 (s.2(88) for wages)</p>
          {/* THE ADMIN CHARGE IS FLOORED PER ESTABLISHMENT, NOT PER MEMBER.
              EPFO charges 0.5% of PF wages with a ₹500 monthly minimum for the
              whole establishment, and the floor is applied to the RUN
              (routers/payroll.py, `payroll_admin_charge`) — the slip carries
              only that member's share. So the column below totals to the sum of
              the shares, which is a LOWER BOUND on what is remitted: three
              members at ₹60 each owe ₹500, not ₹180. Said out loud rather than
              left for a CA to discover against the challan. */}
          <p className="text-2xs text-state-attention mt-1">
            Per-employee cost. The PF admin charge has a ₹500 per-establishment
            monthly floor, so the total below is the sum of member shares — the
            remittable challan figure is on the client&apos;s Statutory summary.
          </p>
        </div>
        <div className="flex items-center gap-3 max-sm:flex-wrap">
          <select aria-label="Month"
            className="border rounded-lg px-3 py-2 text-sm"
            value={selectedMonth}
            onChange={e => setSelectedMonth(e.target.value)}
          >
            {availableMonths.map(m => <option key={m} value={m}>{formatMonthYear(m)}</option>)}
          </select>
          <Button size="sm" variant="outline" onClick={exportCsv} disabled={ctcRows.length === 0 || slipsLoading || !!slipsError} className="flex items-center gap-1.5">
            <Download size={13} />Export CSV
          </Button>
        </div>
      </CardHeader>
      <CardContent className="p-0">
        {ctcRows.length === 0 ? (
          <p className="text-center text-ps-hint py-12 text-sm">No payroll data for {selectedMonth || "selected month"}.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-xs font-medium text-ps-label uppercase tracking-wide bg-ps-bg">
                  <th className="text-left py-3 px-4">Employee</th>
                  <th className="text-left py-3 px-4">PAN</th>
                  <th className="text-right py-3 px-4">Gross Salary</th>
                  <th className="text-right py-3 px-4">Employer PF</th>
                  <th className="text-right py-3 px-4">Employer ESI</th>
                  <th className="text-right py-3 px-4">EDLI</th>
                  <th className="text-right py-3 px-4">PF Admin</th>
                  <th className="text-right py-3 px-4">Labour Welfare Fund</th>
                  <th className="text-right py-3 px-4">Employer NPS</th>
                  <th className="text-right py-3 px-4 bg-brand-surface">Total CTC</th>
                </tr>
              </thead>
              <tbody>
                {ctcRows.map(r => (
                  <tr key={r.slip.id} className="border-b hover:bg-ps-bg">
                    <td className="py-3 px-4 font-medium">{r.slip.employee?.name ?? "—"}</td>
                    <td className="py-3 px-4 font-mono text-xs text-ps-label">{r.slip.employee?.pan || "—"}</td>
                    <td className="py-3 px-4 text-right font-mono">{formatPaise(r.gross)}</td>
                    <td className="py-3 px-4 text-right font-mono text-ps-body">+ {formatPaise(r.employerPf)}</td>
                    <td className="py-3 px-4 text-right font-mono text-ps-body">+ {formatPaise(r.employerEsi)}</td>
                    <td className="py-3 px-4 text-right font-mono text-ps-body">+ {formatPaise(r.edli)}</td>
                    <td className="py-3 px-4 text-right font-mono text-ps-body">+ {formatPaise(r.admin)}</td>
                    <td className="py-3 px-4 text-right font-mono text-ps-body">+ {formatPaise(r.lwf)}</td>
                    <td className="py-3 px-4 text-right font-mono text-ps-body">+ {formatPaise(r.nps)}</td>
                    <td className="py-3 px-4 text-right font-mono font-bold text-brand bg-brand-surface/50">{formatPaise(r.totalCtc)}</td>
                  </tr>
                ))}
                <tr className="bg-ps-bg font-semibold border-t-2 border-ps-border">
                  <td className="py-3 px-4" colSpan={2}>Total ({ctcRows.length} employees)</td>
                  <td className="py-3 px-4 text-right font-mono">{formatPaise(totals.gross)}</td>
                  <td className="py-3 px-4 text-right font-mono text-ps-ink">+ {formatPaise(totals.employerPf)}</td>
                  <td className="py-3 px-4 text-right font-mono text-ps-ink">+ {formatPaise(totals.employerEsi)}</td>
                  <td className="py-3 px-4 text-right font-mono text-ps-ink">+ {formatPaise(totals.edli)}</td>
                  <td className="py-3 px-4 text-right font-mono text-ps-ink">+ {formatPaise(totals.admin)}</td>
                  <td className="py-3 px-4 text-right font-mono text-ps-ink">+ {formatPaise(totals.lwf)}</td>
                  <td className="py-3 px-4 text-right font-mono text-ps-ink">+ {formatPaise(totals.nps)}</td>
                  <td className="py-3 px-4 text-right font-mono text-brand bg-brand-surface">{formatPaise(totals.totalCtc)}</td>
                </tr>
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
    </>
  );
}

// ── 4. TDS Projection ─────────────────────────────────────────────────────

function TdsProjectionTab({ employees, fyOptions }: {
  employees: Employee[]; fyOptions: string[];
}) {
  const [selectedFy, setSelectedFy] = useState(fyOptions[0] ?? currentFy());
  const [selectedEmpId, setSelectedEmpId] = useState(employees[0]?.id ?? "");

  const emp = employees.find(e => e.id === selectedEmpId);

  // ── §192 IS COMPUTED IN apps/api, NOT HERE (PAY-10) ─────────────────────
  // This tab used to call monthlyTdsPaiseNewRegime() from
  // lib/services/payrollTdsEstimate.ts: its own slab ladder, its own §87A
  // rebate and its own §2(29C) brackets, hard-coded to FY 2025-26 and
  // deliberately not FY-versioned — so from 1 April it was last year's tax,
  // stated confidently, with a footnote naming the wrong year. It had no old
  // regime, read no declaration, and spread the year as annual/12, which is
  // the arithmetic §192(3) exists to displace.
  //
  // GET /api/payroll/tds-projection answers off `_compute_slip`, the same
  // function the payroll run pays from, so what this screen projects for
  // November is what November's run will actually deduct.
  const [proj, setProj] = useState<PayrollTdsProjection | null>(null);
  const [projLoading, setProjLoading] = useState(false);
  const [projError, setProjError] = useState<string | null>(null);

  useEffect(() => {
    if (!emp || !selectedEmpId) { setProj(null); return; }
    let cancelled = false;
    setProjLoading(true);
    setProjError(null);
    api.payroll.tdsProjection(emp.client_id, selectedEmpId, selectedFy)
      .then(r => {
        if (cancelled) return;
        if (r.success && r.data) setProj(r.data);
        // Shown, never replaced by a guess: a projection the server declined
        // is not a projection of zero.
        else { setProj(null); setProjError(r.error ?? "Couldn't load the projected tax."); }
      })
      .catch(() => { if (!cancelled) { setProj(null); setProjError("Couldn't load the projected tax."); } })
      .finally(() => { if (!cancelled) setProjLoading(false); });
    return () => { cancelled = true; };
  }, [emp, selectedEmpId, selectedFy]);

  const estimatedAnnualGross = proj?.estimated_annual_gross_paise ?? 0;
  const estimatedAnnualTds = proj?.estimated_annual_tds_paise ?? 0;
  const cumulativeActual = proj?.deducted_so_far_paise ?? 0;
  const suggestedMonthlyTds = proj?.projected_monthly_paise ?? 0;
  const remainingMonths = (proj?.months ?? []).filter(m => !m.actual && !m.before_joining).length;

  type ProjectionRow = {
    month: string;
    actualGross: number;
    actualTds: number;
    projectedTds: number;
    hasActual: boolean;
    /** A month before the product ran this client's payroll (POST-A-082): its pay and tax are the opening position's, in
     *  total, and the server sends no figure of the month's own. */
    opening: boolean;
    /** A month before the employee joined (POST-A-876): nothing is paid for it and nothing is projected. */
    beforeJoining: boolean;
    cumulativeActual: number;
    cumulativeRemaining: number;
  };

  const projectionRows: ProjectionRow[] = [];
  {
    // The running total STARTS at the tax the opening position records, which "TDS Deducted So Far" above already includes,
    // so the Cumulative TDS and Remaining Tax columns agree with it. An opening month adds nothing of its own: its tax is in
    // that starting figure.
    let running = proj?.opening_position?.tds_paise ?? 0;
    for (const m of proj?.months ?? []) {
      const opening = Boolean(m.opening);
      if (m.actual && !opening) running += m.tds_paise ?? 0;
      projectionRows.push({
        month: m.month,
        actualGross: m.actual && !opening ? (m.gross_paise ?? 0) : 0,
        actualTds: m.actual && !opening ? (m.tds_paise ?? 0) : 0,
        // A month with no released run carries the served §192(3) spread; one
        // already run carries what it actually deducted, so the Variance
        // column compares like with like.
        projectedTds: m.actual ? (m.tds_paise ?? 0) : (proj?.projected_monthly_paise ?? 0),
        hasActual: m.actual && !opening,
        opening,
        beforeJoining: Boolean(m.before_joining),
        cumulativeActual: running,
        cumulativeRemaining: Math.max(0, estimatedAnnualTds - running),
      });
    }
  }

  return (
    <>
    <SliceState loading={projLoading} error={projError} />
    <div className="space-y-4">
      <div className="flex items-start gap-2 p-3 bg-state-attention-surface border border-state-attention-border rounded-lg">
        <AlertCircle size={15} className="text-state-attention mt-0.5 flex-shrink-0" />
        <p className="text-xs text-state-attention">
          <strong>IT Act Section 234B/234C — CA Review Required.</strong> TDS projections are estimates
          based on current salary. Any change in salary, investments, or deductions will alter the
          tax liability. Review with the employee before each payroll run.
          Under-deduction may attract 234B/234C interest.
        </p>
      </div>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between pb-3 max-sm:flex-col max-sm:items-start max-sm:gap-3">
          <div>
            <CardTitle className="text-base">TDS Projection</CardTitle>
            <p className="text-xs text-ps-label mt-0.5">Plan TDS deductions to avoid IT Act Section 234B/234C interest</p>
          </div>
          <div className="flex items-center gap-3 flex-wrap">
            <select aria-label="Financial year"
              className="border rounded-lg px-3 py-2 text-sm"
              value={selectedFy}
              onChange={e => setSelectedFy(e.target.value)}
            >
              {fyOptions.map(fy => <option key={fy} value={fy}>FY {fy}</option>)}
            </select>
            <select aria-label="Employee"
              className="border rounded-lg px-3 py-2 text-sm"
              value={selectedEmpId}
              onChange={e => setSelectedEmpId(e.target.value)}
            >
              {employees.map(e => <option key={e.id} value={e.id}>{e.name}</option>)}
            </select>
          </div>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-5">
            <div className="p-3 bg-ps-bg rounded-lg border border-ps-border">
              <p className="text-xs text-ps-label">Est. Annual Gross</p>
              <p className="text-base font-bold text-ps-ink mt-0.5">{formatPaise(estimatedAnnualGross)}</p>
            </div>
            <div className="p-3 bg-ps-bg rounded-lg border border-ps-border">
              <p className="text-xs text-ps-label">Est. Annual Tax</p>
              <p className="text-base font-bold text-ps-ink mt-0.5">{formatPaise(estimatedAnnualTds)}</p>
            </div>
            <div className="p-3 bg-ps-bg rounded-lg border border-ps-border">
              <p className="text-xs text-ps-label">TDS Deducted So Far</p>
              <p className="text-base font-bold text-ps-ink mt-0.5">{formatPaise(cumulativeActual)}</p>
            </div>
            <div className="p-3 bg-brand-surface rounded-lg border border-brand-light">
              <p className="text-xs text-ps-label">Suggested Monthly TDS</p>
              <p className="text-base font-bold text-brand mt-0.5">
                {remainingMonths > 0 ? formatPaise(suggestedMonthlyTds) : "—"}
              </p>
              {remainingMonths > 0 && <p className="text-3xs text-ps-label">over {remainingMonths} remaining months</p>}
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-xs font-medium text-ps-label uppercase tracking-wide bg-ps-bg">
                  <th className="text-left py-3 px-4">Month</th>
                  <th className="text-center py-3 px-4">Status</th>
                  <th className="text-right py-3 px-4">Actual Gross</th>
                  <th className="text-right py-3 px-4">Actual TDS</th>
                  <th className="text-right py-3 px-4">Projected TDS</th>
                  <th className="text-right py-3 px-4">Variance</th>
                  <th className="text-right py-3 px-4">Cumulative TDS</th>
                  <th className="text-right py-3 px-4">Remaining Tax</th>
                </tr>
              </thead>
              <tbody>
                {projectionRows.map(r => {
                  const variance = r.hasActual ? r.actualTds - r.projectedTds : 0;
                  const varianceColor = !r.hasActual ? "" : variance < 0 ? "text-state-attention" : variance > 0 ? "text-ps-body" : "text-ps-label";
                  return (
                    <tr
                      key={r.month}
                      className={`border-b hover:bg-ps-bg ${!r.hasActual ? "text-ps-hint" : ""}`}
                    >
                      <td className="py-3 px-4 font-medium text-ps-body">{formatMonthYear(r.month)}</td>
                      <td className="py-3 px-4 text-center">
                        {r.opening ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs bg-ps-muted text-ps-label">
                            Before this product (opening position)
                          </span>
                        ) : r.beforeJoining ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs bg-ps-muted text-ps-label">
                            Before joining
                          </span>
                        ) : r.hasActual ? (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs bg-state-ready-surface text-state-ready">
                            <CheckCircle size={10} />Processed
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs bg-ps-muted text-ps-label">
                            <Clock size={10} />Pending
                          </span>
                        )}
                      </td>
                      <td className="py-3 px-4 text-right font-mono">{r.hasActual ? formatPaise(r.actualGross) : "—"}</td>
                      <td className="py-3 px-4 text-right font-mono text-money-out">{r.hasActual ? formatPaise(r.actualTds) : "—"}</td>
                      <td className="py-3 px-4 text-right font-mono text-ps-label">{r.opening || r.beforeJoining ? "—" : formatPaise(r.projectedTds)}</td>
                      <td className={`py-3 px-4 text-right font-mono ${varianceColor}`}>
                        {r.hasActual ? `${variance > 0 ? "+" : variance < 0 ? "−" : ""}${formatPaise(Math.abs(variance))}` : "—"}
                      </td>
                      <td className="py-3 px-4 text-right font-mono font-semibold text-ps-body">{formatPaise(r.cumulativeActual)}</td>
                      <td className="py-3 px-4 text-right font-mono text-ps-body">{formatPaise(r.cumulativeRemaining)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {/* The footnote used to name FY 2025-26 and the ₹12,00,000 rebate as
              facts about every year. Both belong to the year actually asked
              for, and the engine states them. */}
          {proj && (
            <p className="text-xs text-ps-hint mt-3">
              Projected for FY {proj.financial_year}, from the same
              computation the payroll run pays from — the employee&apos;s own declaration
              and regime, that year&apos;s rates, and what is left spread over
              the {remainingMonths} month{remainingMonths === 1 ? "" : "s"} still to run.
            </p>
          )}
          {proj?.opening_position && (
            <p className="text-xs text-ps-hint mt-2">
              Opening position: before {formatMonthYear(proj.opening_position.first_month_here)} this employee was paid{" "}
              {formatPaise(proj.opening_position.gross_paise)} with {formatPaise(proj.opening_position.tds_paise)} tax withheld over{" "}
              {proj.opening_position.months_paid} month(s), as the CA recorded it. Those months show no figure of their own; the
              total is in TDS Deducted So Far and is where Cumulative TDS starts.
            </p>
          )}
          {(proj?.gaps ?? []).length > 0 && (
            <ul className="text-xs text-ps-hint mt-2 list-disc pl-4 space-y-1">
              {proj!.gaps.map((g, i) => <li key={i}>{g}</li>)}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
    </>
  );
}

// ── 5. Year End Summary ───────────────────────────────────────────────────

type EmpYearRow = {
  emp: Employee | undefined;
  gross: number;
  pf: number;
  esi: number;
  pt: number;
  tds: number;
  net: number;
};

// buildYearEndRows LIVED HERE. The grouping — one row per employee for a
// financial year — moved to services/payroll_report_service.employee_year_totals,
// because it was the one report whose ANSWER is smaller than the rows it read:
// a hundred employees over twelve months is 1,200 payslips to render a hundred
// lines, and that is proportional to payroll volume rather than to the table.

function YearEndSummaryTab({ fyOptions, clientId }: { fyOptions: string[]; clientId?: string }) {
  const [selectedFy, setSelectedFy] = useState(fyOptions[0] ?? currentFy());

  // THE ONE TAB THAT HAS TO BE A SERVER AGGREGATE, and the distinction is
  // worth stating because the other four are the opposite case. A run's
  // payslips, a month's, one employee's twelve — each is a row set the same
  // size as the table it renders, so fetching the rows IS fetching the answer.
  // A firm's whole financial year is not: a hundred employees over twelve
  // months is 1,200 payslips to render a hundred rows.
  const [rows, setRows] = useState<EmployeeYearTotals[]>([]);
  const [rowsLoading, setRowsLoading] = useState(false);
  const [rowsError, setRowsError] = useState<string | null>(null);

  useEffect(() => {
    if (!selectedFy) { setRows([]); return; }
    let cancelled = false;
    setRowsLoading(true);
    setRowsError(null);
    // With a client named this is that client's year (the practice's own, when the screen was opened for it: POST-A-534).
    api.payroll.yearEndSummary({ financial_year: selectedFy, ...(clientId ? { client_id: clientId } : {}) })
      .then(res => {
        if (cancelled) return;
        if (!res.success) throw new Error(res.error || "Could not load the year");
        setRows(res.data?.rows ?? []);
      })
      .catch(e => {
        if (cancelled) return;
        setRowsError(e instanceof Error ? e.message : "Could not load the year");
        setRows([]);
      })
      .finally(() => { if (!cancelled) setRowsLoading(false); });
    return () => { cancelled = true; };
  }, [selectedFy, clientId]);

  const empRows: EmpYearRow[] = rows.map(r => ({
    emp: r.employee ? ({ ...r.employee } as Employee) : undefined,
    gross: r.gross_paise, pf: r.pf_employee_paise, esi: r.esi_employee_paise,
    pt: r.pt_paise, tds: r.tds_paise, net: r.net_paise,
  }));

  const grandTotal = empRows.reduce(
    (acc, r) => ({
      gross: acc.gross + r.gross,
      pf: acc.pf + r.pf,
      esi: acc.esi + r.esi,
      pt: acc.pt + r.pt,
      tds: acc.tds + r.tds,
      net: acc.net + r.net,
    }),
    { gross: 0, pf: 0, esi: 0, pt: 0, tds: 0, net: 0 },
  );

  function exportCsv(): void {
    const header = "Employee,PAN,Total Gross Paid,Total PF Deducted,Total ESI Deducted,Total PT,Total TDS Deducted,Total Net Paid";
    const rows = empRows.map(r =>
      [
        r.emp?.name ?? "", r.emp?.pan ?? "",
        (r.gross / 100).toFixed(2),
        (r.pf / 100).toFixed(2),
        (r.esi / 100).toFixed(2),
        (r.pt / 100).toFixed(2),
        (r.tds / 100).toFixed(2),
        (r.net / 100).toFixed(2),
      ]
    );
    const footer = [
      "GRAND TOTAL", "",
      (grandTotal.gross / 100).toFixed(2),
      (grandTotal.pf / 100).toFixed(2),
      (grandTotal.esi / 100).toFixed(2),
      (grandTotal.pt / 100).toFixed(2),
      (grandTotal.tds / 100).toFixed(2),
      (grandTotal.net / 100).toFixed(2),
    ];
    downloadCsv(`Year_End_Summary_FY_${selectedFy}.csv`,
                toCsvRows([header.split(","), ...rows, footer]));
  }

  return (
    <>
    <SliceState loading={rowsLoading} error={rowsError} />
    <Card>
      <CardHeader className="flex flex-row items-center justify-between pb-3 max-sm:flex-col max-sm:items-start max-sm:gap-3">
        <div>
          <CardTitle className="text-base">Year End Summary</CardTitle>
          <p className="text-xs text-ps-label mt-0.5">Annual totals per employee — for the year&apos;s salary detail in the TDS statement (Form 24Q; Form 138 from FY 2026-27) &amp; employer reconciliation (IT Act Section 192)</p>
        </div>
        <div className="flex items-center gap-3 max-sm:flex-wrap">
          <select aria-label="Financial year"
            className="border rounded-lg px-3 py-2 text-sm"
            value={selectedFy}
            onChange={e => setSelectedFy(e.target.value)}
          >
            {fyOptions.map(fy => <option key={fy} value={fy}>FY {fy}</option>)}
          </select>
          <Button size="sm" variant="outline" onClick={exportCsv} disabled={empRows.length === 0} className="flex items-center gap-1.5">
            <Download size={13} />Export CSV
          </Button>
        </div>
      </CardHeader>
      <CardContent className="p-0">
        {empRows.length === 0 ? (
          <p className="text-center text-ps-hint py-12 text-sm">No payroll data for FY {selectedFy}.</p>
        ) : (
          <>
            <div className="grid grid-cols-2 md:grid-cols-3 gap-3 p-4 border-b">
              <div className="p-3 bg-ps-bg rounded-lg border border-ps-border">
                <p className="text-xs text-ps-label">Total Gross Paid</p>
                <p className="text-lg font-bold text-ps-ink mt-0.5">{formatPaise(grandTotal.gross)}</p>
              </div>
              <div className="p-3 bg-ps-bg rounded-lg border border-ps-border">
                <p className="text-xs text-ps-label">Total TDS Deducted</p>
                <p className="text-lg font-bold text-ps-ink mt-0.5">{formatPaise(grandTotal.tds)}</p>
              </div>
              <div className="p-3 bg-ps-bg rounded-lg border border-ps-border">
                <p className="text-xs text-ps-label">Total PF (Employee)</p>
                <p className="text-lg font-bold text-ps-ink mt-0.5">{formatPaise(grandTotal.pf)}</p>
              </div>
              <div className="p-3 bg-ps-bg rounded-lg border border-ps-border">
                <p className="text-xs text-ps-label">Total ESI (Employee)</p>
                <p className="text-lg font-bold text-ps-ink mt-0.5">{formatPaise(grandTotal.esi)}</p>
              </div>
              <div className="p-3 bg-ps-bg rounded-lg border border-ps-border">
                <p className="text-xs text-ps-label">Total Professional Tax</p>
                <p className="text-lg font-bold text-ps-ink mt-0.5">{formatPaise(grandTotal.pt)}</p>
              </div>
              <div className="p-3 bg-ps-bg rounded-lg border border-ps-border">
                <p className="text-xs text-ps-label">Total Net Paid</p>
                <p className="text-lg font-bold text-money-in mt-0.5">{formatPaise(grandTotal.net)}</p>
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-xs font-medium text-ps-label uppercase tracking-wide bg-ps-bg">
                    <th className="text-left py-3 px-4">Employee</th>
                    <th className="text-left py-3 px-4">PAN</th>
                    <th className="text-right py-3 px-4">Total Gross</th>
                    <th className="text-right py-3 px-4">PF</th>
                    <th className="text-right py-3 px-4">ESI</th>
                    <th className="text-right py-3 px-4">PT</th>
                    <th className="text-right py-3 px-4">TDS (Sec 192)</th>
                    <th className="text-right py-3 px-4">Net Paid</th>
                  </tr>
                </thead>
                <tbody>
                  {empRows.map((r, idx) => (
                    <tr key={r.emp?.id ?? idx} className="border-b hover:bg-ps-bg">
                      <td className="py-3 px-4 font-medium">{r.emp?.name ?? "—"}</td>
                      <td className="py-3 px-4 font-mono text-xs text-ps-label">{r.emp?.pan || "—"}</td>
                      <td className="py-3 px-4 text-right font-mono">{formatPaise(r.gross)}</td>
                      <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(r.pf)}</td>
                      <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(r.esi)}</td>
                      <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(r.pt)}</td>
                      <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(r.tds)}</td>
                      <td className="py-3 px-4 text-right font-mono font-semibold text-money-in">{formatPaise(r.net)}</td>
                    </tr>
                  ))}
                  <tr className="bg-ps-bg font-semibold border-t-2 border-ps-border">
                    <td className="py-3 px-4" colSpan={2}>Grand Total ({empRows.length} employees)</td>
                    <td className="py-3 px-4 text-right font-mono">{formatPaise(grandTotal.gross)}</td>
                    <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(grandTotal.pf)}</td>
                    <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(grandTotal.esi)}</td>
                    <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(grandTotal.pt)}</td>
                    <td className="py-3 px-4 text-right font-mono text-money-out">{formatPaise(grandTotal.tds)}</td>
                    <td className="py-3 px-4 text-right font-mono text-money-in">{formatPaise(grandTotal.net)}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </>
        )}
      </CardContent>
    </Card>
    </>
  );
}

// ── 6. Statutory Dues Calendar ────────────────────────────────────────────

type CategoryFilter = "ALL" | DueCategory;

function StatutoryDuesCalendarTab() {
  const today = istToday();
  const fyValue = currentFy();
  const start = fyStartYear(fyValue);
  const fyOptions = [fyLabel(start - 1), fyValue, fyLabel(start + 1)];

  const [selectedFy, setSelectedFy] = useState(fyValue);
  const [filterCategory, setFilterCategory] = useState<CategoryFilter>("ALL");

  // THE ENGINE'S DATES (PAY-19) — one call for the whole year. Until this,
  // every date on this calendar was computed in the browser, and three of them
  // were wrong: an invented monthly PT row, and the ESI and salary-TDS deposits
  // simply absent.
  const [servedDates, setServedDates] = useState<PayrollDepositDueDates_FY | null>(null);
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await api.compliance.payrollDepositDueDatesForFy(selectedFy);
        if (!cancelled && res?.success && res.data) setServedDates(res.data);
      } catch {
        if (!cancelled) setServedDates(null);
      }
    })();
    return () => { cancelled = true; };
  }, [selectedFy]);

  const allRows = buildStatutoryCalendar(selectedFy, today, servedDates);
  const rows = filterCategory === "ALL" ? allRows : allRows.filter(r => r.category === filterCategory);

  const overdue = allRows.filter(r => r.status === "overdue").length;
  const dueSoon = allRows.filter(r => r.status === "due-soon").length;

  return (
    <div className="space-y-4">
      {(overdue > 0 || dueSoon > 0) && (
        <div className={`flex items-start gap-2 p-3 border rounded-lg ${overdue > 0 ? "bg-state-problem-surface border-state-problem-border" : "bg-state-attention-surface border-state-attention-border"}`}>
          <AlertTriangle size={15} className={`mt-0.5 flex-shrink-0 ${overdue > 0 ? "text-state-problem" : "text-state-attention"}`} />
          <p className={`text-xs ${overdue > 0 ? "text-state-problem" : "text-state-attention"}`}>
            {overdue > 0 && <><strong>{overdue} overdue filing(s)</strong> require immediate attention. </>}
            {dueSoon > 0 && <><strong>{dueSoon} filing(s)</strong> due within the next 7 days.</>}
          </p>
        </div>
      )}

      <Card>
        <CardHeader className="flex flex-row items-center justify-between pb-3 max-sm:flex-col max-sm:items-start max-sm:gap-3">
          <div>
            <CardTitle className="text-base">Statutory Dues Calendar</CardTitle>
            {/* The subtitle said "PT" and the calendar carried an INVENTED
                monthly PT row for every client (PAY-19). It no longer does —
                the date is per state and this app models four of twenty-two —
                and the gap below says so rather than the row going quiet. */}
            <p className="text-xs text-ps-label mt-0.5">EPF, ESI and salary-TDS deposits and the quarterly TDS returns — colour-coded by status</p>
            {(servedDates?.gaps ?? []).map(g => (
              <p key={g} className="text-xs text-state-attention mt-1.5 max-w-2xl">{g}</p>
            ))}
          </div>
          <div className="flex items-center gap-3 flex-wrap">
            <select aria-label="Financial year"
              className="border rounded-lg px-3 py-2 text-sm"
              value={selectedFy}
              onChange={e => setSelectedFy(e.target.value)}
            >
              {fyOptions.map(fy => <option key={fy} value={fy}>FY {fy}</option>)}
            </select>
            <select aria-label="Category"
              className="border rounded-lg px-3 py-2 text-sm"
              value={filterCategory}
              onChange={e => setFilterCategory(e.target.value as CategoryFilter)}
            >
              <option value="ALL">All Categories</option>
              <option value="PF">PF Only</option>
              <option value="ESI">ESI Only</option>
              <option value="PT">PT Only</option>
              <option value="TDS">TDS Only</option>
            </select>
          </div>
        </CardHeader>
        <CardContent className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-xs font-medium text-ps-label uppercase tracking-wide bg-ps-bg">
                  <th className="text-left py-3 px-4">Filing</th>
                  <th className="text-left py-3 px-4">Category</th>
                  <th className="text-left py-3 px-4">Description</th>
                  <th className="text-left py-3 px-4">Portal</th>
                  <th className="text-right py-3 px-4">Due Date</th>
                  <th className="text-center py-3 px-4">Status</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(r => (
                  <tr
                    key={r.id}
                    className={`border-b ${
                      r.status === "overdue"
                        ? "bg-state-problem-surface hover:bg-state-problem-hover"
                        : r.status === "due-soon"
                        ? "bg-state-attention-surface hover:bg-state-attention-hover"
                        : "hover:bg-ps-bg"
                    }`}
                  >
                    <td className="py-3 px-4 font-medium text-ps-ink">{r.label}</td>
                    <td className="py-3 px-4"><CategoryBadge category={r.category} /></td>
                    <td className="py-3 px-4 text-xs text-ps-label max-w-xs">{r.description}</td>
                    <td className="py-3 px-4 text-xs text-ps-label">{r.portal}</td>
                    <td className="py-3 px-4 text-right font-mono text-xs font-medium">{r.dueDate}</td>
                    <td className="py-3 px-4 text-center"><StatusBadge status={r.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-xs text-ps-hint p-4 border-t">
            Status computed from today&apos;s date. This calendar does not auto-track filed returns.
            Update your firm records after each submission. Due dates are general — verify state-specific PT deadlines.
          </p>
        </CardContent>
      </Card>
    </div>
  );
}

/** Whether the slice this tab asked for is still coming, or did not come.
 *
 *  Every tab renders one. A fetch that fails silently leaves an EMPTY TABLE
 *  under a heading naming a real employee and a real month, which reads as
 *  "this employee had no payroll" — a statement, and a false one. */
function SliceState({ loading, error }: { loading: boolean; error: string | null }) {
  if (error) {
    return (
      <p className="text-xs text-state-problem px-1 py-2">{error}</p>
    );
  }
  if (loading) {
    return <SectionPlaceholder label="Loading this report" shape="table" rows={4} />;
  }
  return null;
}

// ── Main Page ─────────────────────────────────────────────────────────────

export default function PayrollReportsPage() {
  const [employees, setEmployees] = useState<Employee[]>([]);
  const [runs, setRuns] = useState<PayrollRun[]>([]);
  const [fyOptions, setFyOptions] = useState<string[]>([]);
  const [clientNames, setClientNames] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // OPENED FOR ONE CLIENT (POST-A-534): `?client=` from a client's own Payroll page. Every tab then reads that one client's
  // employees and runs, which is the only way the firm's own practice is reported on here: the firm-wide lists leave it out
  // (it is not one of the firm's clients), and the server returns its rows to a Partner who names it. See lib/payroll/openedFor.
  const { openedFor, practiceId, settled } = useOpenedFor();
  const [narrowedTo, setNarrowedTo] = useState<{ id: string; name: string } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const firmId = await getFirmId();
      const sb = getSupabaseClient();
      // The roster (leavers included) and the runs come from the server (POST-A-010), which reads every row in pages of
      // its own and narrows them to the clients the caller is assigned to. What these feed is an EXPORT, and PostgREST
      // caps a response at ~1000 rows and says nothing when it does, so an unpaged firm-wide roster would truncate and
      // the CSV would go out short with no error anywhere. `payroll_runs` is the one that passes 1000 first: it is a row
      // per client per month, so a fifty-client practice crosses it inside two years. The server answers runs newest
      // month first.
      const clientsRead = selectAll(() => sb.from("clients").select("id, client_name").eq("firm_id", firmId).eq("is_internal", false).order("id"));
      // Which client the address names, if it names one this screen can open: one of the firm's clients, or the practice
      // (the server's answer, never a guess). Anything else is ignored and the screen opens as it does from the menu.
      const opened = openedFor
        ? openedForChoice(((await clientsRead).data ?? []) as PickerClient[], openedFor, practiceId)
        : null;
      const only = opened?.choose ?? undefined;
      const [empRes, runsRes, clientsRes] = await Promise.all([
        api.payroll.listEmployees(only, true) as Promise<ApiResp<Employee[]>>,
        api.payroll.listRuns(only) as Promise<ApiResp<PayrollRun[]>>,
        clientsRead,
      ]);
      if (!empRes?.success || !Array.isArray(empRes.data)) throw new Error(empRes?.error ?? "Could not load the employees.");
      if (!runsRes?.success || !Array.isArray(runsRes.data)) throw new Error(runsRes?.error ?? "Could not load the payroll runs.");
      // A missing client name is not worth failing the page for — the run is
      // still selectable, it just reads "Client — August 2026".
      const names: Record<string, string> = Object.fromEntries(
        ((clientsRes.data ?? []) as { id: string; client_name: string }[])
          .map(c => [c.id, c.client_name]),
      );
      // The practice is in no client list, so it is named here when the screen was opened for it.
      if (opened?.isPractice && only) names[only] = MY_PRACTICE;
      setClientNames(names);
      setNarrowedTo(only ? { id: only, name: names[only] ?? "this client" } : null);

      const empList: Employee[] = empRes.data;
      const runList: PayrollRun[] = runsRes.data;
      setEmployees(empList);
      setRuns(runList);
      // The year picker's options come off the RUNS — one row per client-month
      // — where they used to be derived from every payslip in the firm. Same
      // answer, and it does not grow with the number of employees.
      setFyOptions(Array.from(new Set(runList.map(r => fyForMonth(r.month))))
        .sort().reverse());

      // EVERY PAYSLIP OF EVERY RUN used to be fetched here — every run's UUID
      // in one PostgREST in.() — before any tab had been chosen. Each tab now
      // asks for its own slice when it opens (lib/payroll/useSlips), and the
      // one tab whose answer is smaller than its rows asks the server to
      // aggregate. CLAUDE.md's reporting rule.
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load payroll data");
    } finally {
      setLoading(false);
    }
  }, [openedFor, practiceId]);

  // Not before the practice question is answered: the first read is one client's rows or the firm's, and a read made
  // early would draw the firm's clients and then replace them.
  useEffect(() => { if (settled) load(); }, [load, settled]);

  if (loading) {
    return (
      <PagePlaceholder label="Loading payroll reports" shape="table" />
    );
  }

  if (error) {
    return (
      <div className="min-h-screen bg-ps-bg p-8">
        <div className="max-w-xl mx-auto">
          <Card>
            <CardContent className="pt-6">
              <div className="flex items-start gap-3">
                <AlertCircle size={18} className="text-state-problem mt-0.5 flex-shrink-0" />
                <div>
                  <p className="font-medium text-ps-ink">Could not load payroll data</p>
                  <p className="text-sm text-ps-label mt-1">{error}</p>
                  <p className="text-xs text-ps-hint mt-2">
                    Make sure the payroll tables are installed. See the Payroll page for SQL setup instructions.
                  </p>
                </div>
              </div>
              <div className="mt-4">
                <Link href="/payroll">
                  <Button variant="outline" size="sm" className="flex items-center gap-1.5">
                    <ArrowLeft size={13} />Back to Payroll
                  </Button>
                </Link>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-ps-bg p-8">
      <div className="max-w-ps-data mx-auto">
        <PageHeader
          back={{ href: "/payroll", label: "Payroll" }}
          icon={<BarChart2 size={22} className="text-brand" />}
          title="Payroll Reports"
          subtitle="IT Act Section 192 &middot; Code on Social Security, 2020 &middot; 234B/234C planning"
          className="mb-6"
        />

        {narrowedTo && (
          <p data-reports-for={narrowedTo.id} className="mb-4 text-xs text-ps-label">
            Showing <span className="font-medium text-ps-ink">{narrowedTo.name}</span> only.{" "}
            <a href="/payroll/reports/" className="text-brand hover:underline">Show every client</a>
          </p>
        )}

        <Tabs defaultValue="payslip-summary">
          <TabsList className="mb-6 flex-wrap h-auto gap-1">
            <TabsTrigger value="payslip-summary" className="flex items-center gap-1.5 text-xs">
              <FileText size={13} />Payslip Summary
            </TabsTrigger>
            {/* PAY-27 — SECOND, not last. This is what a CA opens on the 3rd:
                why the payroll moved, what each department cost, and the bank
                file. The five tabs after it are lookups. */}
            <TabsTrigger value="monthly-review" className="flex items-center gap-1.5 text-xs">
              <Banknote size={13} />Monthly Review
            </TabsTrigger>
            <TabsTrigger value="ytd" className="flex items-center gap-1.5 text-xs">
              <TrendingUp size={13} />Year-to-Date
            </TabsTrigger>
            <TabsTrigger value="ctc" className="flex items-center gap-1.5 text-xs">
              <IndianRupee size={13} />Cost to Company
            </TabsTrigger>
            <TabsTrigger value="tds-projection" className="flex items-center gap-1.5 text-xs">
              <AlertCircle size={13} />TDS Projection
            </TabsTrigger>
            <TabsTrigger value="year-end" className="flex items-center gap-1.5 text-xs">
              <Users size={13} />Year End Summary
            </TabsTrigger>
            <TabsTrigger value="statutory-calendar" className="flex items-center gap-1.5 text-xs">
              <CalendarDays size={13} />Statutory Calendar
            </TabsTrigger>
          </TabsList>

          <TabsContent value="payslip-summary">
            <PayslipSummaryTab runs={runs} employees={employees} clientNames={clientNames} />
          </TabsContent>
          <TabsContent value="monthly-review">
            <MonthlyReviewTab runs={runs} clientNames={clientNames} />
          </TabsContent>
          <TabsContent value="ytd">
            <YtdTab employees={employees} runs={runs} fyOptions={fyOptions} />
          </TabsContent>
          <TabsContent value="ctc">
            <CtcTab runs={runs} employees={employees} />
          </TabsContent>
          <TabsContent value="tds-projection">
            <TdsProjectionTab employees={employees} fyOptions={fyOptions} />
          </TabsContent>
          <TabsContent value="year-end">
            <YearEndSummaryTab fyOptions={fyOptions} clientId={narrowedTo?.id} />
          </TabsContent>
          <TabsContent value="statutory-calendar">
            <StatutoryDuesCalendarTab />
          </TabsContent>
        </Tabs>
      </div>
    </div>
  );
}
