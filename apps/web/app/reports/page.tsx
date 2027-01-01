"use client";

/**
 * Reports Hub — PracticeSync AI
 * Inline report viewer with print/export via window.print()
 */

import { useState, useCallback } from "react";
import Link from "next/link";
import {
  FileText,
  TrendingUp,
  CheckSquare,
  AlertCircle,
  Printer,
  ChevronDown,
  ChevronUp,
  Loader2,
  X,
} from "lucide-react";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { getClients } from "@/lib/data/clients";
import { getTransactions } from "@/lib/data/transactions";
import { getGSTSummary, getPartyTotals } from "@/lib/data/transactions";
import type { ReportPartyLine, ReportPartyTotals } from "@/lib/api";
import { getComplianceCalendar } from "@/lib/data/compliance";
import { formatPaise, formatDate } from "@/lib/services/formatting";
import type { Client } from "@/lib/types";
import type { ComplianceEntry } from "@/lib/data/compliance";

import { daysBetweenLocalISO, istToday } from "@/lib/dateMath";
import { todayIstISO } from "@/lib/dates/format";
import { isOverdue } from "@/lib/compliance/overdue";
import { Callout } from "@/components/ui/callout";
import { PageHeader } from "@/components/ui/page-header";
import { DateInput } from "@/components/ui/date-input";
import { Input } from "@/components/ui/field";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { LoadingRegion } from "@/components/ui/skeleton";
import { usePermissions } from "@/lib/auth/AuthContext";
import { reportOffered, type ReportId } from "@/lib/reports/offered";
// ─── Types ───────────────────────────────────────────────────────────────────


interface GSTSummaryData {
  client: Client;
  month: string;
  gstr1: {
    taxable: number;
    cgst: number;
    sgst: number;
    igst: number;
    total: number;
  };
  gstr3b: {
    output_cgst: number;
    output_sgst: number;
    output_igst: number;
    itc_cgst: number;
    itc_sgst: number;
    itc_igst: number;
    /** Null, with the cash payable, while what the credit ledger opened with is not recorded: `set_off_gap` is the server's sentence. */
    net_cgst: number | null;
    net_sgst: number | null;
    net_igst: number | null;
    set_off_gap?: string | null;
    /** Reverse-charge tax under CGST s.9(3)/(4). The three net_* figures above
     *  cannot include it: s.49(4) lets the electronic credit ledger pay only
     *  "output tax" and s.2(82) defines that as EXCLUDING "tax payable by him
     *  on reverse charge basis". Always cash, always on top. */
    rcm_cash: number;
    /** Tax the client pays as an e-commerce operator (Table 3.1.1(i)), in cash like the reverse charge. Absent from an older server. */
    operator_cash?: number;
    /** What the client actually pays — the set-off result plus rcm_cash. */
    cash_payable: number | null;
  };
  tds_deducted: number;
}

interface PLData {
  clientName: string;
  fromDate: string;
  toDate: string;
  /** The server's answer (GET /api/reports/party-totals), drawn as it comes: the screen adds nothing (POST-A-469). */
  totals: ReportPartyTotals;
}

interface ComplianceRow {
  clientId: string;
  clientName: string;
  gstr1Filed: number;
  gstr1Pending: number;
  gstr3bFiled: number;
  gstr3bPending: number;
  gstr9Filed: number;
  gstr9Pending: number;
  overdue: boolean;
}

interface OutstandingRow {
  id: string;
  clientId: string;
  clientName?: string;
  transactionDate: string;
  partyName: string;
  totalPaise: number;
  daysOutstanding: number;
}

type ReportData = GSTSummaryData | PLData | ComplianceRow[] | OutstandingRow[];

// ─── Report card definitions ─────────────────────────────────────────────────

const REPORTS = [
  {
    id: "gst_summary" as ReportId,
    name: "GST Summary Report",
    description: "GSTR-1 outward supplies, GSTR-3B net liability, and ITC available for a client/month",
    icon: FileText,
  },
  {
    id: "pl_statement" as ReportId,
    name: "P&L Statement",
    description: "Revenue and expense breakdown by account with net profit/loss",
    icon: TrendingUp,
  },
  {
    id: "compliance_status" as ReportId,
    name: "Compliance Status Report",
    description: "All clients' GSTR-1, GSTR-3B, and ITR filing status for the current FY",
    icon: CheckSquare,
  },
  {
    id: "outstanding_invoices" as ReportId,
    name: "Outstanding Invoices Report",
    description: "All draft/unpaid invoices across clients with days outstanding",
    icon: AlertCircle,
  },
];

// ─── Utility ─────────────────────────────────────────────────────────────────

// Whole days a document has been outstanding, both sides anchored to local
// midnight. `new Date(dateStr)` parses a date-only string as UTC midnight
// while `new Date()` is a live instant, so in IST this was 5:30 short of a
// whole day and floor() took the day off between 00:00 and 05:30 — on the
// ageing figure of an unpaid invoice.
function daysBetween(dateStr: string): number {
  return daysBetweenLocalISO(String(dateStr).slice(0, 10), todayIstISO()) ?? 0;
}

function currentMonthStr(): string {
  const now = istToday();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
}

function currentFYStart(): string {
  const now = istToday();
  const fyYear = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
  return `${fyYear}-04-01`;
}

// ─── Sub-report components ────────────────────────────────────────────────────

function GSTSummaryReport({ data }: { data: GSTSummaryData }) {
  const totalITC = data.gstr3b.itc_cgst + data.gstr3b.itc_sgst + data.gstr3b.itc_igst;
  // The SET-OFF result. Not what is paid — see rcmCash below. Null where nothing was set off, and then the server says why.
  const { net_cgst, net_sgst, net_igst } = data.gstr3b;
  const totalNetLiability = net_cgst === null || net_sgst === null || net_igst === null ? null : net_cgst + net_sgst + net_igst;
  const afterCredit = (paise: number | null) => (paise === null ? "Not worked out" : formatPaise(paise));
  const rcmCash = data.gstr3b.rcm_cash ?? 0;
  const operatorCash = data.gstr3b.operator_cash ?? 0;

  return (
    <div className="report-content space-y-6">
      <div className="border-b pb-4">
        <h2 className="text-lg font-semibold text-ps-ink">GST Summary Report</h2>
        <p className="text-sm text-ps-label">
          {data.client.client_name} — {data.month}
        </p>
      </div>

      {/* GSTR-1 Outward Supplies */}
      <section>
        <h3 className="text-sm font-semibold text-ps-body mb-3 uppercase tracking-wide">
          GSTR-1 — Outward Supplies
        </h3>
        <div className="ps-table-scroll">
          <table className="w-full text-sm border border-ps-border rounded-lg overflow-hidden">
            <tbody className="divide-y divide-ps-border">
              <tr className="bg-ps-bg">
                <td className="px-4 py-2.5 text-ps-label">Taxable Value</td>
                <td className="px-4 py-2.5 text-right font-medium text-ps-ink">
                  {formatPaise(data.gstr1.taxable)}
                </td>
              </tr>
              <tr>
                <td className="px-4 py-2.5 text-ps-label">CGST</td>
                <td className="px-4 py-2.5 text-right font-medium text-ps-ink">
                  {formatPaise(data.gstr1.cgst)}
                </td>
              </tr>
              <tr className="bg-ps-bg">
                <td className="px-4 py-2.5 text-ps-label">SGST</td>
                <td className="px-4 py-2.5 text-right font-medium text-ps-ink">
                  {formatPaise(data.gstr1.sgst)}
                </td>
              </tr>
              <tr>
                <td className="px-4 py-2.5 text-ps-label">IGST</td>
                <td className="px-4 py-2.5 text-right font-medium text-ps-ink">
                  {formatPaise(data.gstr1.igst)}
                </td>
              </tr>
              <tr className="bg-brand-surface font-semibold">
                <td className="px-4 py-2.5 text-ps-ink">Total Invoice Value</td>
                <td className="px-4 py-2.5 text-right text-ps-ink">
                  {formatPaise(data.gstr1.total)}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      {/* GSTR-3B Net Liability */}
      <section>
        <h3 className="text-sm font-semibold text-ps-body mb-3 uppercase tracking-wide">
          GSTR-3B — Net Tax Liability
        </h3>
        <div className="ps-table-scroll">
          <table className="w-full text-sm border border-ps-border rounded-lg overflow-hidden">
            <thead className="bg-ps-bg text-xs text-ps-label uppercase">
              <tr>
                <th className="px-4 py-2 text-left">Tax Head</th>
                <th className="px-4 py-2 text-right">Output</th>
                <th className="px-4 py-2 text-right">ITC</th>
                <th className="px-4 py-2 text-right">Net Payable</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              <tr>
                <td className="px-4 py-2.5 text-ps-label">CGST</td>
                <td className="px-4 py-2.5 text-right">{formatPaise(data.gstr3b.output_cgst)}</td>
                <td className="px-4 py-2.5 text-right text-state-ready">{formatPaise(data.gstr3b.itc_cgst)}</td>
                <td className="px-4 py-2.5 text-right font-medium">
                  {afterCredit(net_cgst)}
                </td>
              </tr>
              <tr className="bg-ps-bg">
                <td className="px-4 py-2.5 text-ps-label">SGST</td>
                <td className="px-4 py-2.5 text-right">{formatPaise(data.gstr3b.output_sgst)}</td>
                <td className="px-4 py-2.5 text-right text-state-ready">{formatPaise(data.gstr3b.itc_sgst)}</td>
                <td className="px-4 py-2.5 text-right font-medium">
                  {afterCredit(net_sgst)}
                </td>
              </tr>
              <tr>
                <td className="px-4 py-2.5 text-ps-label">IGST</td>
                <td className="px-4 py-2.5 text-right">{formatPaise(data.gstr3b.output_igst)}</td>
                <td className="px-4 py-2.5 text-right text-state-ready">{formatPaise(data.gstr3b.itc_igst)}</td>
                <td className="px-4 py-2.5 text-right font-medium">
                  {afterCredit(net_igst)}
                </td>
              </tr>
            </tbody>
            <tfoot>
              <tr className="bg-ps-muted font-semibold text-ps-ink">
                <td className="px-4 py-2.5">Total</td>
                <td className="px-4 py-2.5 text-right">
                  {formatPaise(data.gstr3b.output_cgst + data.gstr3b.output_sgst + data.gstr3b.output_igst)}
                </td>
                <td className="px-4 py-2.5 text-right text-state-ready">{formatPaise(totalITC)}</td>
                <td className="px-4 py-2.5 text-right">{afterCredit(totalNetLiability)}</td>
              </tr>
              {/* Reverse charge is cash on top of the set-off — CGST s.49(4) with
                  s.2(82). Shown only when there is any, because a nil row on
                  every other client's report is noise, but omitting it where
                  there IS one understates the challan. */}
              {(rcmCash > 0 || operatorCash > 0) && (
                <>
                  {rcmCash > 0 && <tr className="text-ps-label">
                    <td className="px-4 py-2.5" colSpan={3}>
                      Reverse charge, payable in cash (Table 3.1(d) — the credit ledger cannot pay this)
                    </td>
                    <td className="px-4 py-2.5 text-right font-medium">{formatPaise(rcmCash)}</td>
                  </tr>}
                  {operatorCash > 0 && <tr className="text-ps-label">
                    <td className="px-4 py-2.5" colSpan={3}>As the e-commerce operator, payable in cash (Table 3.1.1(i))</td>
                    <td className="px-4 py-2.5 text-right font-medium">{formatPaise(operatorCash)}</td>
                  </tr>}
                  <tr className="bg-state-problem-surface font-semibold text-state-problem">
                    <td className="px-4 py-2.5" colSpan={3}>Total payable in cash</td>
                    <td className="px-4 py-2.5 text-right">
                      {afterCredit(data.gstr3b.cash_payable)}
                    </td>
                  </tr>
                </>
              )}
            </tfoot>
          </table>
        </div>
        {data.gstr3b.set_off_gap && <p className="mt-2 text-xs text-state-attention">{data.gstr3b.set_off_gap}</p>}
      </section>

      {/* TDS */}
      {data.tds_deducted > 0 && (
        <section>
          <h3 className="text-sm font-semibold text-ps-body mb-2 uppercase tracking-wide">TDS</h3>
          <div className="flex justify-between px-4 py-3 bg-ps-bg rounded-lg text-sm">
            <span className="text-ps-label">TDS Deducted (Purchase Invoices)</span>
            <span className="font-medium text-ps-ink">{formatPaise(data.tds_deducted)}</span>
          </div>
        </section>
      )}
    </div>
  );
}

/** A party line's name, or what is true about it when there is none to show. */
function partyLabel(line: ReportPartyLine, side: "customer" | "supplier"): string {
  if (line.party_name) return line.party_name;
  return line.party_id ? `A ${side} with no name on record` : `No ${side} named on the document`;
}

function PLStatementReport({ data }: { data: PLData }) {
  const t = data.totals;
  const isProfit = t.net_paise >= 0;

  return (
    <div className="report-content space-y-6">
      <div className="border-b pb-4">
        <h2 className="text-lg font-semibold text-ps-ink">P&L Statement</h2>
        <p className="text-sm text-ps-label">
          {data.clientName} — {formatDate(data.fromDate)} to {formatDate(data.toDate)}
        </p>
      </div>

      {/* Revenue */}
      <section>
        <h3 className="text-sm font-semibold text-ps-body mb-3 uppercase tracking-wide">Revenue</h3>
        <div className="ps-table-scroll">
          <table className="w-full text-sm border border-ps-border rounded-lg overflow-hidden">
            <thead className="bg-ps-bg text-xs text-ps-label uppercase">
              <tr>
                <th className="px-4 py-2 text-left">Party</th>
                <th className="px-4 py-2 text-right">Amount</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {t.revenue.length === 0 ? (
                <tr>
                  <td colSpan={2} className="px-4 py-4 text-center text-ps-hint text-xs"><div>
                    No revenue transactions in this period
                  </div></td>
                </tr>
              ) : (
                t.revenue.map((r, i) => (
                  <tr key={r.party_id ?? `none-${i}`}>
                    <td className="px-4 py-2.5 text-ps-label">{partyLabel(r, "customer")}</td>
                    <td className="px-4 py-2.5 text-right text-ps-ink">{formatPaise(r.total_paise)}</td>
                  </tr>
                ))
              )}
            </tbody>
            <tfoot>
              <tr className="bg-ps-muted font-semibold text-ps-ink">
                <td className="px-4 py-2.5">Total Revenue</td>
                <td className="px-4 py-2.5 text-right">{formatPaise(t.revenue_total_paise)}</td>
              </tr>
            </tfoot>
          </table>
        </div>
        {typeof t.revenue_notes_paise === "number" && t.revenue_notes_paise !== 0 && (
          <p className="mt-2 text-xs text-ps-label" data-notes-note="revenue">
            Net of the credit and debit notes issued to customers in this period: {formatPaise(t.revenue_notes_paise)}.
          </p>
        )}
      </section>

      {/* Expenses */}
      <section>
        <h3 className="text-sm font-semibold text-ps-body mb-3 uppercase tracking-wide">Expenses</h3>
        <div className="ps-table-scroll">
          <table className="w-full text-sm border border-ps-border rounded-lg overflow-hidden">
            <thead className="bg-ps-bg text-xs text-ps-label uppercase">
              <tr>
                <th className="px-4 py-2 text-left">Party</th>
                <th className="px-4 py-2 text-right">Amount</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {t.expenses.length === 0 ? (
                <tr>
                  <td colSpan={2} className="px-4 py-4 text-center text-ps-hint text-xs"><div>
                    No expense transactions in this period
                  </div></td>
                </tr>
              ) : (
                t.expenses.map((r, i) => (
                  <tr key={r.party_id ?? `none-${i}`}>
                    <td className="px-4 py-2.5 text-ps-label">{partyLabel(r, "supplier")}</td>
                    <td className="px-4 py-2.5 text-right text-ps-ink">{formatPaise(r.total_paise)}</td>
                  </tr>
                ))
              )}
            </tbody>
            <tfoot>
              <tr className="bg-ps-muted font-semibold text-ps-ink">
                <td className="px-4 py-2.5">Total Expenses</td>
                <td className="px-4 py-2.5 text-right">{formatPaise(t.expense_total_paise)}</td>
              </tr>
            </tfoot>
          </table>
        </div>
        {typeof t.expense_notes_paise === "number" && t.expense_notes_paise !== 0 && (
          <p className="mt-2 text-xs text-ps-label" data-notes-note="expenses">
            Net of the debit and credit notes received from suppliers in this period: {formatPaise(t.expense_notes_paise)}.
          </p>
        )}
      </section>

      {/* Net P&L */}
      <div
        className={`flex justify-between items-center px-5 py-4 rounded-xl font-bold text-base border-2 ${
          isProfit
            ? "bg-state-ready-surface border-state-ready-border text-state-ready"
            : "bg-state-problem-surface border-state-problem-border text-state-problem"
        }`}
      >
        <span>{isProfit ? "Net Profit" : "Net Loss"}</span>
        <span>{formatPaise(Math.abs(t.net_paise))}</span>
      </div>
      {t.note_documents === 0 && (
        <p className="text-xs text-ps-label" data-notes-note="none">No credit or debit notes were issued in this period.</p>
      )}
    </div>
  );
}

function ComplianceStatusReport({ data }: { data: ComplianceRow[] }) {
  function trafficLight(filed: number, pending: number, overdue: boolean) {
    if (overdue) return "bg-state-problem-surface text-state-problem";
    if (pending === 0) return "bg-state-ready-surface text-state-ready";
    return "bg-state-attention-surface text-state-attention";
  }

  function label(filed: number, pending: number) {
    if (pending === 0) return `${filed} filed`;
    return `${filed} filed / ${pending} pending`;
  }

  return (
    <div className="report-content space-y-4">
      <div className="border-b pb-4">
        <h2 className="text-lg font-semibold text-ps-ink">Compliance Status Report</h2>
        <p className="text-sm text-ps-label">Current Financial Year — all clients</p>
      </div>

      {/* Legend */}
      <div className="flex items-center gap-4 text-xs text-ps-label">
        <span className="flex items-center gap-1.5">
          <span className="w-3 h-3 rounded-full bg-state-ready-solid inline-block" /> All filed
        </span>
        <span className="flex items-center gap-1.5">
          <span className="w-3 h-3 rounded-full bg-state-attention inline-block" /> Some pending
        </span>
        <span className="flex items-center gap-1.5">
          <span className="w-3 h-3 rounded-full bg-state-problem inline-block" /> Overdue
        </span>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm border border-ps-border rounded-lg overflow-hidden">
          <thead className="bg-ps-bg text-xs text-ps-label uppercase">
            <tr>
              <th className="px-4 py-2 text-left">Client</th>
              <th className="px-4 py-2 text-center">GSTR-1</th>
              <th className="px-4 py-2 text-center">GSTR-3B</th>
              <th className="px-4 py-2 text-center">GSTR-9</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ps-border">
            {data.length === 0 ? (
              <tr>
                <td colSpan={4} className="px-4 py-6 text-center text-ps-hint text-xs"><div>
                  No compliance data found
                </div></td>
              </tr>
            ) : (
              data.map((row) => (
                <tr key={row.clientId}>
                  <td className="px-4 py-3 font-medium text-ps-ink">{row.clientName}</td>
                  <td className="px-4 py-3 text-center">
                    <span
                      className={`inline-block px-2 py-1 rounded-full text-xs font-medium ${trafficLight(
                        row.gstr1Filed,
                        row.gstr1Pending,
                        row.overdue
                      )}`}
                    >
                      {label(row.gstr1Filed, row.gstr1Pending)}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-center">
                    <span
                      className={`inline-block px-2 py-1 rounded-full text-xs font-medium ${trafficLight(
                        row.gstr3bFiled,
                        row.gstr3bPending,
                        row.overdue
                      )}`}
                    >
                      {label(row.gstr3bFiled, row.gstr3bPending)}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-center">
                    <span
                      className={`inline-block px-2 py-1 rounded-full text-xs font-medium ${trafficLight(
                        row.gstr9Filed,
                        row.gstr9Pending,
                        false
                      )}`}
                    >
                      {label(row.gstr9Filed, row.gstr9Pending)}
                    </span>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function OutstandingInvoicesReport({ data }: { data: OutstandingRow[] }) {
  const totalPaise = data.reduce((s, r) => s + r.totalPaise, 0);

  return (
    <div className="report-content space-y-4">
      <div className="border-b pb-4">
        <h2 className="text-lg font-semibold text-ps-ink">Outstanding Invoices Report</h2>
        <p className="text-sm text-ps-label">All draft/unpaid invoices — all clients</p>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm border border-ps-border rounded-lg overflow-hidden">
          <thead className="bg-ps-bg text-xs text-ps-label uppercase">
            <tr>
              <th className="px-4 py-2 text-left">Client</th>
              <th className="px-4 py-2 text-left">Invoice Date</th>
              <th className="px-4 py-2 text-left">Party</th>
              <th className="px-4 py-2 text-right">Amount</th>
              <th className="px-4 py-2 text-right">Days O/S</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ps-border">
            {data.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-4 py-6 text-center text-ps-hint text-xs"><div>
                  No outstanding invoices
                </div></td>
              </tr>
            ) : (
              data.map((row) => (
                <tr key={row.id}>
                  <td className="px-4 py-2.5 text-ps-label">{row.clientName ?? row.clientId}</td>
                  <td className="px-4 py-2.5 text-ps-label">{formatDate(row.transactionDate)}</td>
                  <td className="px-4 py-2.5 font-medium text-ps-ink">{row.partyName}</td>
                  <td className="px-4 py-2.5 text-right text-ps-ink">{formatPaise(row.totalPaise)}</td>
                  <td className="px-4 py-2.5 text-right">
                    <span
                      className={`font-medium ${
                        row.daysOutstanding > 30
                          ? "text-state-problem"
                          : row.daysOutstanding > 15
                          ? "text-state-attention"
                          : "text-ps-label"
                      }`}
                    >
                      {row.daysOutstanding}d
                    </span>
                  </td>
                </tr>
              ))
            )}
          </tbody>
          {data.length > 0 && (
            <tfoot>
              <tr className="bg-ps-bg font-semibold text-ps-ink">
                <td colSpan={3} className="px-4 py-2.5">
                  Total Outstanding ({data.length} invoices)
                </td>
                <td className="px-4 py-2.5 text-right">{formatPaise(totalPaise)}</td>
                <td />
              </tr>
            </tfoot>
          )}
        </table>
      </div>
    </div>
  );
}

// ─── Report Viewer (expanded card) ───────────────────────────────────────────

interface ReportViewerProps {
  reportId: ReportId;
  onClose: () => void;
}

function ReportViewer({ reportId, onClose }: ReportViewerProps) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<ReportData | null>(null);

  // Form state
  const [clients, setClients] = useState<Client[]>([]);
  const [clientsLoaded, setClientsLoaded] = useState(false);
  const [clientsError, setClientsError] = useState<string | null>(null);
  const [selectedClientId, setSelectedClientId] = useState<string>("all");
  const [selectedMonth, setSelectedMonth] = useState(currentMonthStr());
  const [fromDate, setFromDate] = useState(currentFYStart());
  const [toDate, setToDate] = useState(todayIstISO());
  // The P&L's window. Its rows used to be read whole and cut in the browser on `transaction_date >= from && <= to`, so text that is not a
  // date (handed up as "") read as no lower bound and as an upper bound nothing passes: an unreadable To drew a P&L of nil revenue and nil
  // expenses as if that were the figure. The window is now the server's (`date_from`/`date_to` on /api/reports/party-totals, which also does the sums, POST-A-469), and a box
  // that is unreadable or blank is refused in its own sentence before anything is read (POST-A-386).
  const dates = useDateProblems();

  // Load clients once
  const ensureClients = useCallback(async () => {
    if (clientsLoaded) return;
    try {
      const list = await getClients();
      setClients(list);
      if (list.length > 0 && reportId === "gst_summary") {
        setSelectedClientId(list[0].id);
      }
      setClientsLoaded(true);
      setClientsError(null);
    } catch (e) {
      setClientsError(e instanceof Error ? e.message : "Couldn't load clients.");
    }
  }, [clientsLoaded, reportId]);

  // Load clients on mount for reports that need them
  useState(() => {
    if (reportId === "gst_summary" || reportId === "pl_statement") {
      ensureClients();
    }
  });

  // Generate report
  const generate = useCallback(async () => {
    setLoading(true);
    setError(null);
    setData(null);

    try {
      if (reportId === "gst_summary") {
        if (!selectedClientId || selectedClientId === "all") {
          setError("Please select a client.");
          setLoading(false);
          return;
        }
        const client = clients.find((c) => c.id === selectedClientId);
        if (!client) {
          setError("Client not found.");
          setLoading(false);
          return;
        }
        const summary = await getGSTSummary(selectedClientId, selectedMonth);
        setData({ client, month: selectedMonth, ...summary } as GSTSummaryData);
      } else if (reportId === "pl_statement") {
        if (dates.first) { dates.refuseWith(setError); setLoading(false); return; }
        if (!fromDate || !toDate) {
          setError("Choose the From and To dates the statement covers.");
          setLoading(false);
          return;
        }
        const totals = await getPartyTotals(
          selectedClientId === "all" ? undefined : selectedClientId, fromDate, toDate,
        );

        const clientName =
          selectedClientId === "all"
            ? "All Clients"
            : clients.find((c) => c.id === selectedClientId)?.client_name ?? selectedClientId;

        setData({ clientName, fromDate, toDate, totals } as PLData);
      } else if (reportId === "compliance_status") {
        const [entries, allClients] = await Promise.all([getComplianceCalendar(), getClients()]);
        const clientNameById = new Map(allClients.map((c) => [c.id, c.client_name]));
        const today = todayIstISO();

        // Group by client
        const map = new Map<string, { name: string; entries: ComplianceEntry[] }>();
        for (const e of entries) {
          const name = clientNameById.get(e.client_id) ?? e.client_id;
          if (!map.has(e.client_id)) map.set(e.client_id, { name, entries: [] });
          map.get(e.client_id)!.entries.push(e);
        }

        const rows: ComplianceRow[] = [];
        Array.from(map.entries()).forEach(([clientId, { name, entries: es }]) => {
          const of_type = (type: string) => es.filter((e: ComplianceEntry) => e.compliance_type === type);
          const filed = (type: string) =>
            of_type(type).filter((e: ComplianceEntry) => e.filing_status === "filed").length;
          const pending = (type: string) =>
            of_type(type).filter((e: ComplianceEntry) => e.filing_status !== "filed").length;
          const hasOverdue = es.some((e: ComplianceEntry) => isOverdue(e, today));
          rows.push({
            clientId,
            clientName: name,
            gstr1Filed: filed("GSTR1"),
            gstr1Pending: pending("GSTR1"),
            gstr3bFiled: filed("GSTR3B"),
            gstr3bPending: pending("GSTR3B"),
            gstr9Filed: filed("GSTR9"),
            gstr9Pending: pending("GSTR9"),
            overdue: hasOverdue,
          });
        });

        setData(rows);
      } else if (reportId === "outstanding_invoices") {
        const allClients = await getClients();
        const clientMap = new Map(allClients.map((c) => [c.id, c.client_name]));
        const txns = await getTransactions();
        // Was `status === "draft"`. Under the old `transactions` table draft
        // meant unposted, which was never what "outstanding" asks — and against
        // the live tables it would now match nothing at all, leaving the report
        // permanently empty. Outstanding is money still owed: a sale that has
        // been issued and not fully paid. `outstanding_paise` is total − paid,
        // computed server-side and floored at zero so an advance applied against
        // a smaller invoice cannot show as a negative debt.
        const unpaid = txns.filter(
          (t) => t.transaction_type === "sales_invoice" && t.outstanding_paise > 0
        );
        const rows: OutstandingRow[] = unpaid.map((t) => ({
          id: t.id,
          clientId: t.client_id,
          clientName: clientMap.get(t.client_id),
          transactionDate: t.transaction_date,
          partyName: t.party_name,
          totalPaise: t.outstanding_paise,
          daysOutstanding: daysBetween(t.transaction_date),
        }));
        // Sort by days outstanding desc
        rows.sort((a, b) => b.daysOutstanding - a.daysOutstanding);
        setData(rows);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to generate report");
    } finally {
      setLoading(false);
    }
  }, [reportId, selectedClientId, selectedMonth, fromDate, toDate, clients, dates]);

  const reportDef = REPORTS.find((r) => r.id === reportId)!;
  const Icon = reportDef.icon;

  return (
    <div className="bg-white rounded-xl border border-ps-border shadow-sm overflow-hidden">
      {/* Header */}
      <div className="flex items-center gap-3 px-5 py-4 border-b border-ps-border bg-ps-bg print:hidden">
        <Icon size={16} className="text-ps-label shrink-0" />
        <div className="flex-1 min-w-0">
          <p className="text-sm font-semibold text-ps-ink">{reportDef.name}</p>
          <p className="text-xs text-ps-hint">{reportDef.description}</p>
        </div>
        <button
          onClick={onClose}
          className="p-1.5 rounded-lg text-ps-hint hover:text-ps-label hover:bg-ps-muted transition-colors"
          aria-label="Close"
        >
          <X size={14} />
        </button>
      </div>

      {/* Controls */}
      <div className="px-5 py-4 border-b border-ps-border print:hidden">
        <div className="flex flex-wrap gap-3 items-end">
          {/* Client selector */}
          {(reportId === "gst_summary" || reportId === "pl_statement") && (
            <div className="flex flex-col gap-1">
              <label className="text-xs text-ps-label font-medium">Client</label>
              <div className="min-w-[180px]">
                <ClientLookup
                  clients={clients}
                  value={selectedClientId === "all" ? "" : selectedClientId}
                  onChange={(id) => setSelectedClientId(id || "all")}
                  clearable
                  ariaLabel="Client"
                  placeholder="All Clients"
                />
              </div>
              {clientsError && (
                <p className="text-2xs text-state-problem">
                  {clientsError}{" "}
                  <button onClick={ensureClients} className="underline hover:no-underline">Retry</button>
                </p>
              )}
            </div>
          )}

          {/* Month selector */}
          {reportId === "gst_summary" && (
            <div className="flex flex-col gap-1">
              <label className="text-xs text-ps-label font-medium">Month</label>
              <Input aria-label="Month"
                type="month"
                value={selectedMonth}
                onChange={(e) => setSelectedMonth(e.target.value)}
                className="w-auto"
              />
            </div>
          )}

          {/* Date range */}
          {reportId === "pl_statement" && (
            <>
              <div className="flex flex-col gap-1">
                <label className="text-xs text-ps-label font-medium">From</label>
                <DateInput aria-label="Report from"
                  value={fromDate}
                  onChange={(v) => setFromDate(v)}
                  onStateChange={dates.watch("from", "From")}
                  className="w-auto"
                />
              </div>
              <div className="flex flex-col gap-1">
                <label className="text-xs text-ps-label font-medium">To</label>
                <DateInput aria-label="Report to"
                  anchor={fromDate || null} notBefore={fromDate || null}
                  value={toDate}
                  onChange={(v) => setToDate(v)}
                  onStateChange={dates.watch("to", "To")}
                  className="w-auto"
                />
              </div>
            </>
          )}

          <button
            onClick={generate}
            disabled={loading}
            className="flex items-center gap-2 px-4 py-2 bg-gold text-brand-dark text-sm font-medium rounded-lg hover:bg-gold-hover disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
          >
            {loading ? <Loader2 size={14} className="animate-spin" /> : null}
            {loading ? "Generating…" : "Generate Report"}
          </button>

          {data && (
            <button
              onClick={() => window.print()}
              className="flex items-center gap-2 px-4 py-2 border border-ps-border text-ps-label text-sm font-medium rounded-lg hover:bg-ps-bg transition-colors"
            >
              <Printer size={14} />
              Print / Export
            </button>
          )}
        </div>
      </div>

      {/* Report output */}
      <div className="p-5">
        {error && <Callout tone="problem">{error}</Callout>}

        {!data && !loading && !error && (
          <p className="text-sm text-ps-hint text-center py-8">
            Configure the options above and click &quot;Generate Report&quot; to view results.
          </p>
        )}

        {loading && (
          <LoadingRegion label="Loading report data" noticeClassName="justify-center text-center">
            <div className="flex items-center justify-center py-12 gap-3 text-ps-hint">
              <Loader2 size={20} className="animate-spin" />
              <span className="text-sm">Loading report data…</span>
            </div>
          </LoadingRegion>
        )}

        {data && reportId === "gst_summary" && (
          <GSTSummaryReport data={data as GSTSummaryData} />
        )}
        {data && reportId === "pl_statement" && (
          <PLStatementReport data={data as PLData} />
        )}
        {data && reportId === "compliance_status" && (
          <ComplianceStatusReport data={data as ComplianceRow[]} />
        )}
        {data && reportId === "outstanding_invoices" && (
          <OutstandingInvoicesReport data={data as OutstandingRow[]} />
        )}
      </div>
    </div>
  );
}

// ─── Main page ────────────────────────────────────────────────────────────────

export default function ReportsPage() {
  const [activeReport, setActiveReport] = useState<ReportId | null>(null);
  const { can, resolved } = usePermissions();
  // A report is offered only when the caller's permissions admit the route it reads (POST-A-447).
  const offered = REPORTS.filter((r) => reportOffered(r.id, can, resolved));

  return (
    <>
      {/* Printing: nothing here. The old `<style jsx global>` hid `body > *` and
          re-showed `.report-print-root`, which cannot work (the report is a
          descendant of the shell, and `display: none` on an ancestor is final),
          so /reports printed a blank page. The shell prints as itself now
          (ClientShell / WorkspaceShell carry the `print:` resets) and this
          page's own controls are `print:hidden`. PRE-A-016. */}
      <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-6 report-print-root">
        <PageHeader
          title="Reports"
          subtitle="Generate and export practice reports"
          className="print:hidden"
        />

        {/* Cash Flow Forecast link card */}
        {!activeReport && (
          <div className="print:hidden">
            <Link
              href="/reports/cash-flow"
              className="group flex items-start gap-4 p-5 bg-white rounded-xl border border-ps-border hover:border-brand-light hover:shadow-sm transition-all text-left w-full"
            >
              <div className="p-2.5 bg-ps-bg rounded-lg group-hover:bg-brand-surface transition-colors shrink-0">
                <TrendingUp size={18} className="text-ps-label group-hover:text-link transition-colors" />
              </div>
              <div className="flex-1 min-w-0">
                <p className="text-sm font-semibold text-ps-ink group-hover:text-link transition-colors">
                  Cash Flow Forecast
                </p>
                <p className="text-xs text-ps-hint mt-0.5 leading-relaxed">
                  6-month projection based on unpaid invoices, loan EMIs, and GST dues
                </p>
              </div>
              <ChevronDown
                size={14}
                className="text-ps-hint group-hover:text-link transition-colors mt-1 shrink-0 -rotate-90"
              />
            </Link>
          </div>
        )}

        {/* Report cards grid */}
        {!activeReport && (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 print:hidden">
            {offered.map((report) => {
              const Icon = report.icon;
              return (
                <button
                  key={report.id}
                  onClick={() => setActiveReport(report.id)}
                  className="group flex items-start gap-4 p-5 bg-white rounded-xl border border-ps-border hover:border-brand-light hover:shadow-sm transition-all text-left"
                >
                  <div className="p-2.5 bg-ps-bg rounded-lg group-hover:bg-brand-surface transition-colors shrink-0">
                    <Icon size={18} className="text-ps-label group-hover:text-link transition-colors" />
                  </div>
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-semibold text-ps-ink group-hover:text-link transition-colors">
                      {report.name}
                    </p>
                    <p className="text-xs text-ps-hint mt-0.5 leading-relaxed">
                      {report.description}
                    </p>
                  </div>
                  <ChevronDown
                    size={14}
                    className="text-ps-hint group-hover:text-link transition-colors mt-1 shrink-0"
                  />
                </button>
              );
            })}
          </div>
        )}

        {/* Back button when a report is active */}
        {activeReport && (
          <button
            onClick={() => setActiveReport(null)}
            className="flex items-center gap-1.5 text-sm text-ps-label hover:text-ps-ink transition-colors print:hidden"
          >
            <ChevronUp size={14} />
            All Reports
          </button>
        )}

        {/* Inline report viewer */}
        {activeReport && (
          <ReportViewer
            key={activeReport}
            reportId={activeReport}
            onClose={() => setActiveReport(null)}
          />
        )}
      </div>
    </>
  );
}
