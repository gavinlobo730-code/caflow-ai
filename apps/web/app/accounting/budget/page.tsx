"use client";

import { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import { Pencil, Check, X, Download } from "lucide-react";
// xlsx is fetched by the export click below and is NOT imported here: a static
// `import * as XLSX from "xlsx"` put SheetJS (135 KB gzip) in this page's first
// load for a button most visits never press. Namespace object, never `.default`
// (scripts/a-dynamic-xlsx-import-has-no-default.test.ts); the rule that no file
// imports it statically is scripts/the-spreadsheet-library-is-not-in-the-first-load.test.ts.
import { Card, CardContent } from "@/components/ui/card";
import { TableSkeleton } from "@/components/ui/skeleton";
import { formatPaise } from "@/lib/services/formatting";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { ClientLookup } from "@/components/lookups/ClientLookup";
import { getClients } from "@/lib/data/clients";
import { api, type BudgetRow, type BudgetVsActuals } from "@/lib/api";
import type { Client } from "@/lib/types";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { YearPicker } from "@/components/ui/year-picker";
import { Callout } from "@/components/ui/callout";
import { buildWorkbook, moneyCell } from "@/lib/export/xlsx";
import { objectWithLists } from "@/lib/api/shape";
import { PageHeader } from "@/components/ui/page-header";

// ─── What changed here, and why (ACC-06) ────────────────────────────────────
//
// This screen used to keep every budget a CA typed in
// `localStorage["practicesync_budget_<fy>"]` and compute the actuals itself.
// Three things were wrong and the finding named one.
//
//   1. The budgets reached no database. Another device, another user, or a
//      cleared site-data, and the year was gone.
//
//   2. THE ACTUALS WERE SILENTLY TRUNCATED. `fetchActualsForQuarter` read
//      `journal_lines` joined to `journal_entries`, firm-wide, once per
//      quarter, with no paging. PostgREST caps a response at ~1000 rows and
//      reports NOTHING when it does, so on any client with real volume every
//      actual was short by an unknown amount and every variance was wrong —
//      confidently, with no error. CLAUDE.md's reporting rule is exactly this:
//      what crosses the wire must be the size of the ANSWER, not the ledger.
//
//   3. It was FIRM-WIDE. The chart came back on `firm_id` alone, so one grid
//      mixed every client's Revenue and Expense accounts and set them against
//      firm-wide actuals.
//
// All three are the same fix: GET /api/accounting/budgets, per client, with
// the actuals read once from `account_period_balances`. This file computes
// nothing except display formatting and the colour of a variance.

type FY = string;

export default function BudgetPage() {
  const [fy, setFy] = useState<FY>(() => financialYearChoicesAround(null)[0]);
  const [clients, setClients] = useState<Client[]>([]);
  const [clientId, setClientId] = useState<string>("");
  const [data, setData] = useState<BudgetVsActuals | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Inline editing state
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editValue, setEditValue] = useState<string>("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getClients()
      .then(cs => {
        if (cancelled) return;
        setClients(cs);
        // A budget is a statement about one entity's year, so the screen needs
        // a client before it can say anything. Pre-selecting the first is a
        // convenience, not an assumption: the picker stays in the header.
        setClientId(prev => prev || (cs[0]?.id ?? ""));
      })
      .catch(e => !cancelled && setError(e instanceof Error ? e.message : "Failed to load clients"));
    return () => { cancelled = true; };
  }, []);

  const load = useCallback(async (selectedFy: FY, selectedClient: string) => {
    if (!selectedClient) { setData(null); return; }
    setLoading(true);
    setError(null);
    try {
      const res = await api.accounting.budgets(selectedClient, selectedFy);
      if (!res.success) throw new Error(res.error ?? "Failed to load");
      setData(objectWithLists<BudgetVsActuals>(res.data, "quarters"));
    } catch (e) {
      setData(null);
      setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(fy, clientId); }, [fy, clientId, load]);

  // ── Inline budget edit ─────────────────────────────────────────────────

  function startEdit(row: BudgetRow) {
    setEditingId(row.account_id);
    setEditValue(row.budget_paise === null ? "" : rupeeInputFromPaise(row.budget_paise));
  }

  function cancelEdit() {
    setEditingId(null);
    setEditValue("");
  }

  async function confirmEdit(accountId: string) {
    // Clearing the box REMOVES the budget rather than writing zero: "not
    // budgeted" and "budgeted at nil" are different statements and only the
    // second produces a variance. The server enforces the same distinction.
    const blank = editValue.trim() === "";
    // Integer paise through the one parser. parseFloat("1,25,000") is 1, so a
    // budget typed the way Indian amounts are grouped was saved as ₹1 and
    // every variance against it was wrong.
    const paise = blank ? null : paiseFromRupeeInput(editValue);
    if (!blank && paise === null) return;   // not an amount — keep the box open
    setSaving(true);
    try {
      const res = await api.accounting.saveBudget({
        client_id: clientId, fy, account_id: accountId, budget_paise: paise,
      });
      if (!res.success) throw new Error(res.error ?? "Failed to save");
      setData(prev => prev && {
        ...prev,
        rows: prev.rows.map(r => r.account_id === accountId
          ? { ...r, budget_paise: paise,
              variance_paise: paise === null ? null : r.actual_paise - paise }
          : r),
      });
      setEditingId(null);
      setEditValue("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to save");
    } finally {
      setSaving(false);
    }
  }

  // ── Summary ────────────────────────────────────────────────────────────

  const rows = data?.rows ?? [];
  const quarterLabels = data?.quarters?.map(q => q.label) ?? [];
  const revenueRows = rows.filter(r => r.account_type === "Revenue" || r.account_type === "Income");
  const expenseRows = rows.filter(r => r.account_type === "Expense");

  const sumBudget = (rws: BudgetRow[]) => rws.reduce((s, r) => s + (r.budget_paise ?? 0), 0);
  const sumActual = (rws: BudgetRow[]) => rws.reduce((s, r) => s + r.actual_paise, 0);

  const totalBudgetRevenue = sumBudget(revenueRows);
  const totalActualRevenue = sumActual(revenueRows);
  const totalBudgetExpense = sumBudget(expenseRows);
  const totalActualExpense = sumActual(expenseRows);
  const budgetedProfit = totalBudgetRevenue - totalBudgetExpense;
  const actualProfit = totalActualRevenue - totalActualExpense;

  /**
   * Revenue: actual above budget is good. Expense: actual above budget is not.
   * A row with no budget has no variance and no colour — see variancePct.
   * A favourable variance is `ready`; an adverse one is `attention`, something to look into, and not the
   * problem red, which says a thing failed.
   */
  function varianceColor(type: string | null, variance: number | null): string {
    if (variance === null || variance === 0) return "text-ps-label";
    if (type === "Revenue" || type === "Income") return variance > 0 ? "text-state-ready" : "text-state-attention";
    return variance > 0 ? "text-state-attention" : "text-state-ready";
  }

  function variancePct(budget: number | null, actual: number): string {
    // A percentage of nothing is not 100% over — it is no answer, and saying
    // otherwise puts every unbudgeted account at the top of a sorted column.
    if (budget === null) return "—";
    if (budget === 0) return actual === 0 ? "0%" : "N/A";
    return ((Math.abs(actual - budget) / Math.abs(budget)) * 100).toFixed(1) + "%";
  }

  async function exportXlsx() {
    let XLSX: typeof import("xlsx");
    try {
      XLSX = await import("xlsx");
    } catch {
      setError("Could not load the Excel writer. Check your connection and try again.");
      return;
    }
    // A budget nobody has set is an EMPTY cell, not a zero — `moneyCell(null)`
    // — because a variance against an unset budget is not a variance.
    const money = ["Budget (₹)", ...quarterLabels.map(q => `${q} Actual (₹)`),
                   "Year Actual (₹)", "Variance (₹)"];
    const exportRows = rows.map(r => {
      const out: Record<string, string | number | null> = {
        Code: r.account_code,
        Account: r.account_name,
        Type: r.account_type,
        "Budget (₹)": moneyCell(r.budget_paise),
      };
      for (const q of quarterLabels) {
        out[`${q} Actual (₹)`] = moneyCell(r.actuals[q] ?? 0);
      }
      out["Year Actual (₹)"] = moneyCell(r.actual_paise);
      out["Variance (₹)"] = moneyCell(r.variance_paise);
      return out;
    });
    const wb = buildWorkbook(XLSX, { rows: exportRows, moneyColumns: money, sheetName: "Budget" });
    XLSX.writeFile(wb, `budget_vs_actuals_${fy}.xlsx`);
  }

  // ─── Render ──────────────────────────────────────────────────────────────

  return (
    <div className="p-4 sm:p-6 max-w-ps-data mx-auto space-y-5">
      {/* Header */}
      <PageHeader
        back={{ href: "/accounting", label: "Accounting" }}
        title="Budget vs Actuals"
        subtitle="Budgets are saved for the firm; actuals are the client&apos;s posted entries"
        actions={
          <>
            <div className="w-56">
              <ClientLookup
                clients={clients}
                value={clientId}
                onChange={setClientId}
                size="sm"
                ariaLabel="Client"
                placeholder="Select a client"
              />
            </div>
            <button
              onClick={exportXlsx}
              disabled={rows.length === 0}
              className="flex items-center gap-1 px-3 py-1.5 text-sm border border-ps-border rounded-md hover:bg-ps-bg disabled:opacity-40"
            >
              <Download size={14} /> Export
            </button>
            {/* FY Selector — derived from the clock, never a list of literals. */}
            <YearPicker value={fy} onChange={v => setFy(v as FY)} size="sm" className="w-auto" />
          </>
        }
      />

      {/* Summary Bar */}
      <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
        {[
          { label: "Budgeted Revenue", value: totalBudgetRevenue, color: "text-ps-ink" },
          { label: "Actual Revenue", value: totalActualRevenue, color: "text-money-in" },
          { label: "Budgeted Expenses", value: totalBudgetExpense, color: "text-ps-ink" },
          { label: "Actual Expenses", value: totalActualExpense, color: "text-money-out" },
          { label: "Budgeted Profit", value: budgetedProfit, color: budgetedProfit >= 0 ? "text-money-in" : "text-money-negative" },
          { label: "Actual Profit", value: actualProfit, color: actualProfit >= 0 ? "text-money-in" : "text-money-negative" },
        ].map(s => (
          <Card key={s.label}>
            <CardContent className="pt-4 pb-3">
              <p className={`text-lg font-bold tabular-nums ${s.color}`}>{formatPaise(s.value)}</p>
              <p className="text-xs text-ps-label mt-0.5">{s.label}</p>
            </CardContent>
          </Card>
        ))}
      </div>

      {/* Error */}
      {error && <Callout tone="problem">{error}</Callout>}

      {!clientId && !loading && (
        <div className="text-center py-10 text-sm text-ps-hint">
          Choose a client. A budget is a statement about one entity&apos;s year, and the
          actuals it is measured against are that client&apos;s posted entries.
        </div>
      )}

      {/* Loading */}
      {loading ? (
        <div className="space-y-4">
          <TableSkeleton cols={9} rows={4} />
          <TableSkeleton cols={9} rows={4} />
        </div>
      ) : clientId ? (
        <>
          <BudgetTable
            title="Revenue Accounts"
            accentClass="bg-ps-muted text-ps-label"
            rows={revenueRows}
            quarterLabels={quarterLabels}
            editingId={editingId}
            editValue={editValue}
            saving={saving}
            onEditValue={setEditValue}
            onStartEdit={startEdit}
            onConfirmEdit={confirmEdit}
            onCancelEdit={cancelEdit}
            varianceColor={varianceColor}
            variancePct={variancePct}
          />

          <BudgetTable
            title="Expense Accounts"
            accentClass="bg-ps-muted text-ps-label"
            rows={expenseRows}
            quarterLabels={quarterLabels}
            editingId={editingId}
            editValue={editValue}
            saving={saving}
            onEditValue={setEditValue}
            onStartEdit={startEdit}
            onConfirmEdit={confirmEdit}
            onCancelEdit={cancelEdit}
            varianceColor={varianceColor}
            variancePct={variancePct}
          />

          {rows.length === 0 && !error && (
            <div className="text-center py-10 text-sm text-ps-hint">
              No Revenue or Expense accounts found for this client. Import accounts via{" "}
              <Link href="/accounting/coa-import" className="text-link hover:underline">Import COA</Link>.
            </div>
          )}
        </>
      ) : null}
    </div>
  );
}

// ─── BudgetTable sub-component ─────────────────────────────────────────────

interface BudgetTableProps {
  title: string;
  accentClass: string;
  rows: BudgetRow[];
  quarterLabels: string[];
  editingId: string | null;
  editValue: string;
  saving: boolean;
  onEditValue: (v: string) => void;
  onStartEdit: (row: BudgetRow) => void;
  onConfirmEdit: (id: string) => void;
  onCancelEdit: () => void;
  varianceColor: (type: string | null, variance: number | null) => string;
  variancePct: (budget: number | null, actual: number) => string;
}

function BudgetTable({
  title,
  accentClass,
  rows,
  quarterLabels,
  editingId,
  editValue,
  saving,
  onEditValue,
  onStartEdit,
  onConfirmEdit,
  onCancelEdit,
  varianceColor,
  variancePct,
}: BudgetTableProps) {
  if (rows.length === 0) return null;

  return (
    <Card>
      <div className="px-5 py-3 border-b border-ps-border flex items-center gap-2">
        <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${accentClass}`}>{title}</span>
        <span className="text-xs text-ps-hint">{rows.length} accounts</span>
        <span className="ml-2 text-xs text-ps-hint">— Click the budget cell to edit; clear it to remove the budget</span>
      </div>
      <CardContent className="p-0 overflow-x-auto">
        <table className="w-full text-sm min-w-[800px]">
          <thead>
            <tr className="text-xs text-ps-label border-b border-ps-border bg-ps-bg">
              <th className="px-5 py-2.5 text-left font-medium w-48">Account</th>
              <th className="px-3 py-2.5 text-right font-medium">Annual Budget</th>
              {quarterLabels.map(q => (
                <th key={q} className="px-3 py-2.5 text-right font-medium">{q} Actual</th>
              ))}
              <th className="px-3 py-2.5 text-right font-medium">Year Actual</th>
              <th className="px-3 py-2.5 text-right font-medium">Variance</th>
              <th className="px-5 py-2.5 text-right font-medium">Var %</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ps-border">
            {rows.map(row => {
              const isEditing = editingId === row.account_id;
              return (
                <tr key={row.account_id} className="hover:bg-ps-bg group">
                  <td className="px-5 py-2.5">
                    <div>
                      <p className="text-sm font-medium text-ps-ink truncate max-w-[180px]">{row.account_name}</p>
                      <p className="text-xs text-ps-hint font-mono">{row.account_code}</p>
                    </div>
                  </td>
                  {/* Annual Budget — inline editable */}
                  <td className="px-3 py-2.5 text-right">
                    {isEditing ? (
                      <div className="flex items-center justify-end gap-1">
                        <input aria-label={`Annual budget (₹) — ${row.account_name}`}
                          autoFocus
                          type="text"
                          inputMode="decimal"
                          value={editValue}
                          onChange={e => onEditValue(e.target.value)}
                          onKeyDown={e => {
                            if (e.key === "Enter") onConfirmEdit(row.account_id);
                            if (e.key === "Escape") onCancelEdit();
                          }}
                          className="w-28 px-2 py-1 text-xs border border-brand rounded focus:outline-none focus:ring-2 focus:ring-brand text-right"
                          placeholder="₹ amount"
                        />
                        <button
                          onClick={() => onConfirmEdit(row.account_id)}
                          disabled={saving}
                          className="text-state-ready hover:opacity-80 disabled:opacity-40"
                        >
                          <Check size={13} />
                        </button>
                        <button onClick={onCancelEdit} className="text-ps-hint hover:text-ps-body">
                          <X size={13} />
                        </button>
                      </div>
                    ) : (
                      <button
                        onClick={() => onStartEdit(row)}
                        className="group/edit flex items-center gap-1 justify-end w-full text-ps-ink font-medium tabular-nums hover:text-link"
                        title="Click to edit budget"
                      >
                        {row.budget_paise === null ? (
                          <span className="text-ps-disabled text-xs">Set budget</span>
                        ) : (
                          formatPaise(row.budget_paise)
                        )}
                        <Pencil size={10} className="opacity-0 group-hover/edit:opacity-100 [@media(pointer:coarse)]:opacity-100 text-brand shrink-0" />
                      </button>
                    )}
                  </td>
                  {quarterLabels.map(q => (
                    <td key={q} className="px-3 py-2.5 text-right tabular-nums text-ps-label">
                      {formatPaise(row.actuals[q] ?? 0)}
                    </td>
                  ))}
                  <td className="px-3 py-2.5 text-right tabular-nums font-medium text-ps-ink">{formatPaise(row.actual_paise)}</td>
                  <td className={`px-3 py-2.5 text-right tabular-nums font-medium ${varianceColor(row.account_type, row.variance_paise)}`}>
                    {row.variance_paise === null
                      ? <span className="text-ps-disabled">—</span>
                      : <>{row.variance_paise >= 0 ? "+" : ""}{formatPaise(row.variance_paise)}</>}
                  </td>
                  <td className={`px-5 py-2.5 text-right text-xs ${varianceColor(row.account_type, row.variance_paise)}`}>
                    {variancePct(row.budget_paise, row.actual_paise)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </CardContent>
    </Card>
  );
}
