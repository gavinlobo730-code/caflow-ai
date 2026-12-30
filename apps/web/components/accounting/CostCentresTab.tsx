"use client";

import { Button } from "@/components/ui/button";
import { useCallback, useEffect, useState } from "react";
import { Plus, Layers, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import type {
  CostCentre,
  CostCentreAllocationPayload,
} from "@/lib/api";
import { costCentresApi, type CentreTree, type SharedCosts } from "@/lib/api/costCentres";
import { failureSentence } from "@/lib/api/failureSentence";
import { CostCentreBalanceSheet } from "@/components/accounting/CostCentreBalanceSheet";
import { CostCentreSharedCosts } from "@/components/accounting/CostCentreSharedCosts";
import { CostCentreTree } from "@/components/accounting/CostCentreTree";
import { objectWithLists, arrayOrEmpty } from "@/lib/api/shape";
import { EmptyState, ErrorState } from "@/components/ui/states";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { usePermissions } from "@/lib/auth/AuthContext";

/**
 * Cost centres — the master, and income and expenditure by department (ACC-13).
 *
 * ⚠️ A DIMENSION, NOT A SECOND SET OF BOOKS. Tagging a line changes no figure:
 * the trial balance, the financial statements and every return are unaffected,
 * and a test asserts no statutory engine reads the column. That is why this is
 * a tab of the accounting screen and not a second ledger.
 *
 * ── THE UNALLOCATED ROW IS PART OF THE ANSWER ────────────────────────────
 *
 * It is rendered like any other, at the bottom, with its own sentence — never
 * hidden and never merged. Most lines carry no cost centre BY DESIGN: a bank
 * leg, a GST leg and a TDS leg belong to no department, so the row is expected
 * to be large and its size is information. Dropping it would stop the
 * departments summing to the accounts they came from, which is the one
 * property that makes the table checkable.
 *
 * ── AND THE CENTRES DO NOT SUM TO THE P&L ────────────────────────────────
 *
 * Which is why the column is headed "Result" and not "Profit". A centre's
 * result is before everything that is not divided by department, and adding
 * them up gives the allocated part only. The screen does not print a grand
 * total for exactly that reason — a total no reader could reconcile with the
 * P&L next door is worse than no total.
 *
 * ── SUB-CENTRES, SHARED COSTS, BUDGETS, BALANCE SHEETS (POST-B-182) ──────
 *
 * Each is a component of its own beside this one, over `lib/api/costCentres`.
 *
 * ── RETIRE, NEVER DELETE ─────────────────────────────────────────────────
 *
 * Posted lines point at a centre and migration 251 makes a posted line
 * immutable, so closing a department does not un-spend last year's money. The
 * FK is ON DELETE RESTRICT and this screen offers Retire rather than Delete.
 *
 * Every figure is served. This file computes nothing.
 */
export function CostCentresTab({
  clientId,
  financialYear,
}: {
  clientId: string;
  financialYear: string;
}) {
  const [centres, setCentres] = useState<CostCentre[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [saveError, setSaveError] = useState<string | null>(null);
  /** Why retiring or reinstating a centre did not happen, or null. */
  const [statusError, setStatusError] = useState<string | null>(null);
  // Adding, retiring and reinstating a centre ask accounting write, as their routes do; inside Reports (ReadOnlyView) none is
  // offered and the departmental result is read.
  const mayWrite = usePermissions().can("accounting", "write");

  // The master (centres) and the departmental result (report) are loaded
  // and rendered SEPARATELY. The master is a handful of rows a CA is about
  // to act on — retire one, add another — and migration 435 made the report
  // fast too, but there is no reason the master's render should ever wait on
  // the report's: the two answer different questions, and a slow or failing
  // report must not blank a screen whose main job (the master) already
  // loaded (apex-accounting-reports-13).
  const [report, setReport] = useState<CostCentreAllocationPayload | null>(null);
  const [reportLoading, setReportLoading] = useState(true);
  const [reportError, setReportError] = useState<string | null>(null);

  const loadCentres = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await api.accounting.costCentres(clientId, true);
      if (!list?.success) throw new Error(list?.error || "Could not load cost centres");
      setCentres(arrayOrEmpty<CostCentre>((list.data as { cost_centres?: unknown })?.cost_centres));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load cost centres");
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  const loadReport = useCallback(async () => {
    setReportLoading(true);
    setReportError(null);
    try {
      const alloc = await api.accounting.costCentreAllocation(clientId, financialYear);
      // The refusal path answers HTTP 200 with success:false, and a frontend
      // ahead of its backend answers a payload without these keys — either
      // would otherwise reach `.map` on undefined. See CLAUDE.md.
      if (!alloc?.success) throw new Error(alloc?.error || "Could not load the departmental result");
      setReport(objectWithLists<CostCentreAllocationPayload>(
        alloc.data, "centres", "centres_with_no_activity", "notes"));
    } catch (e) {
      setReport(null);
      setReportError(e instanceof Error ? e.message : "Could not load the departmental result");
    } finally {
      setReportLoading(false);
    }
  }, [clientId, financialYear]);

  useEffect(() => { void loadCentres(); }, [loadCentres]);
  // Another client or another year starts from nothing; a read again after a saved budget keeps the table, and the row the person has open, where they are.
  // Another client or year: the last one's figures are taken off before the new ones are asked for.
  useEffect(() => { setReport(null); }, [clientId, financialYear]);
  useEffect(() => { void loadReport(); }, [loadReport]);

  /** The rules that share a cost, and the accounts one or a budget can name. */
  const [shared, setShared] = useState<SharedCosts | null>(null);
  const [sharedError, setSharedError] = useState<string | null>(null);
  const loadShared = useCallback(async () => {
    setSharedError(null);
    try {
      const res = await costCentresApi.sharedCosts(clientId);
      if (!res?.success || !res.data) throw new Error(res?.error || "The shared costs could not be read.");
      setShared(objectWithLists<SharedCosts>(res.data, "rules", "accounts"));
    } catch (e) {
      setSharedError(failureSentence(e, "The shared costs could not be read.", "read"));
    }
  }, [clientId]);
  useEffect(() => { void loadShared(); }, [loadShared]);

  async function add() {
    setSaveError(null);
    // A request that never got an answer (the network, a timeout) throws: said beside the form like a refusal, and not left as a press
    // that did nothing (POST-A-144, found when this button took the second-click guard and its handler came under the silent-press rule).
    try {
      const res = await api.accounting.createCostCentre({
        client_id: clientId, code, name,
      });
      if (!res?.success) {
        setSaveError(res?.error || "Could not create the cost centre");
        return;
      }
    } catch (e) {
      setSaveError(e instanceof Error && e.message ? e.message : "Could not create the cost centre");
      return;
    }
    setCode("");
    setName("");
    setAdding(false);
    // A new centre with no activity still belongs in the report's own
    // centres_with_no_activity list, so both reload — but neither awaits
    // the other.
    await Promise.all([loadCentres(), loadReport()]);
  }

  async function retire(centre: CostCentre) {
    // A refused or failed change used to leave the row as it was and say nothing; it is said above the list now.
    setStatusError(null);
    const couldNot = `Could not ${centre.is_active ? "retire" : "reinstate"} ${centre.name}.`;
    try {
      const res = await api.accounting.updateCostCentre(centre.id, clientId, {
        is_active: !centre.is_active,
      });
      if (!res?.success) { setStatusError(res?.error || couldNot); return; }
    } catch (e) {
      setStatusError(e instanceof Error && e.message ? e.message : couldNot);
      return;
    }
    await Promise.all([loadCentres(), loadReport()]);
  }

  // A screen ahead of its server gets no tree; the table is then not drawn and everything else is.
  const tree = report?.tree ? objectWithLists<CentreTree>(report.tree, "rows", "said") : null;
  const parentOf = (id: string) => (tree?.rows ?? []).find((r) => r.cost_centre_id === id)?.parent_id ?? "";

  async function putUnder(centre: CostCentre, parentId: string) {
    setStatusError(null);
    try {
      const res = await costCentresApi.putUnder(centre.id, clientId, parentId || null);
      if (!res?.success) { setStatusError(res?.error || `${centre.name} was not moved.`); return; }
    } catch (e) {
      setStatusError(e instanceof Error && e.message ? e.message : `${centre.name} was not moved.`);
      return;
    }
    await loadReport();
  }

  return (
    <div className="space-y-4">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Layers size={16} className="text-ps-label" />
          <h2 className="text-sm font-semibold text-ps-ink">Cost centres</h2>
          <span className="text-3xs text-ps-hint">FY {financialYear}</span>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => { void loadCentres(); void loadReport(); }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-ps-border bg-white px-3 py-1.5 text-sm text-ps-body hover:bg-ps-hover transition-colors"
          >
            <RefreshCw size={14} />
            Refresh
          </button>
          {mayWrite && (
          <button
            onClick={() => setAdding((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-gold px-3 py-1.5 text-sm font-medium text-brand-dark hover:opacity-90 transition-opacity"
          >
            <Plus size={14} />
            New cost centre
          </button>
          )}
        </div>
      </header>

      {adding && mayWrite && (
        <div className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block">
              <span className="text-3xs uppercase tracking-wide text-ps-hint">Code</span>
              <input
                value={code}
                onChange={(e) => setCode(e.target.value)}
                maxLength={24}
                placeholder="FACTORY"
                className="mt-1 w-full rounded-lg border border-ps-border px-3 py-2 text-sm"
              />
            </label>
            <label className="block">
              <span className="text-3xs uppercase tracking-wide text-ps-hint">Name</span>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Factory"
                className="mt-1 w-full rounded-lg border border-ps-border px-3 py-2 text-sm"
              />
            </label>
          </div>
          <p className="text-3xs text-ps-hint">
            The code is stored upper-cased, so <code>factory</code> and{" "}
            <code>FACTORY</code> are one centre rather than two that split the
            department&apos;s cost in half.
          </p>
          {saveError && <p className="text-xs text-state-problem">{saveError}</p>}
          <Button variant="plain" size="none" spinner={false}
            onClick={() => add()}
            disabled={!code.trim() || !name.trim()}
            className="rounded-lg bg-gold px-4 py-2 text-sm font-medium text-brand-dark disabled:opacity-40"
          >
            Save
          </Button>
        </div>
      )}

      {error && <ErrorState message={error} onRetry={() => void loadCentres()} />}
      {!error && loading && <LoadingRegion label="Loading the cost centres"><SkeletonText lines={4} /></LoadingRegion>}

      {!error && !loading && centres.length === 0 && (
        <EmptyState
          icon={<Layers size={32} />}
          title="No cost centres yet"
          description={
            "A cost centre is a department, a branch or a project. Tag the " +
            "expense and revenue lines of a voucher with one and this tab " +
            "shows what each part of the business earned and spent. It " +
            "changes no figure in the books."
          }
        />
      )}

      {!error && !loading && centres.length > 0 && (
        <>
          {statusError && <p role="alert" data-cost-centre-status-error className="text-xs text-state-problem">{statusError}</p>}
          <section className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px]">
                <thead>
                  <tr className="text-3xs uppercase tracking-wide text-ps-label bg-ps-bg">
                    <th className="text-left font-medium py-2 px-4">Code</th>
                    <th className="text-left font-medium py-2 pr-4">Name</th>
                    <th className="text-left font-medium py-2 pr-4">Under</th>
                    <th className="text-left font-medium py-2 pr-4">Status</th>
                    <th className="text-right font-medium py-2 pr-4"></th>
                  </tr>
                </thead>
                <tbody>
                  {centres.map((c) => (
                    <tr key={c.id} className="border-t border-ps-border">
                      <td className="py-2 px-4 text-sm font-mono text-ps-body">{c.code}</td>
                      <td className="py-2 pr-4 text-sm text-ps-ink">{c.name}</td>
                      <td className="py-2 pr-4 text-xs text-ps-body">
                        {mayWrite && tree ? (
                          <select value={parentOf(c.id)} aria-label={`The centre ${c.name} is under`} onChange={(e) => putUnder(c, e.target.value)} className="rounded-lg border border-ps-border bg-white px-2 py-1 text-xs">
                            <option value="">Nothing: it is at the top</option>
                            {centres.filter((o) => o.id !== c.id).map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
                          </select>
                        ) : (centres.find((o) => o.id === parentOf(c.id))?.name ?? "—")}
                      </td>
                      <td className="py-2 pr-4 text-3xs text-ps-hint">
                        {c.is_active ? "Active" : "Retired"}
                      </td>
                      <td className="py-2 pr-4 text-right">
                        {mayWrite && (
                        <Button variant="plain" size="none" spinner={false}
                          onClick={() => retire(c)}
                          className="text-3xs text-ps-label hover:text-ps-ink underline"
                        >
                          {c.is_active ? "Retire" : "Reinstate"}
                        </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="px-4 py-2 text-3xs text-ps-hint border-t border-ps-border">
              Retired, never deleted — posted lines point at a centre and a
              posted line cannot be rewritten. A retired centre stops being
              offered and keeps its history.
            </p>
          </section>

          {reportError && (
            <ErrorState message={reportError} onRetry={() => void loadReport()} />
          )}
          {!reportError && reportLoading && !tree && (
            <LoadingRegion label="Loading the departmental result"><SkeletonText lines={3} /></LoadingRegion>
          )}
          {!reportError && tree && (
            <section className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
              <h3 className="text-sm font-semibold text-ps-ink px-4 pt-4 pb-2">
                Income and expenditure, FY {financialYear}
              </h3>
              <CostCentreTree tree={tree} clientId={clientId} financialYear={financialYear} accounts={shared?.accounts ?? []} mayWrite={mayWrite} onChanged={loadReport} />
              <div className="px-4 py-3 border-t border-ps-border space-y-1">
                {[...tree.said, ...(report?.notes ?? [])].map((n) => (
                  <p key={n} className="text-3xs text-ps-hint">{n}</p>
                ))}
                {(report?.centres_with_no_activity ?? []).length > 0 && (
                  <p className="text-3xs text-ps-hint">
                    No entries this year for:{" "}
                    {(report?.centres_with_no_activity ?? []).join(", ")}.
                  </p>
                )}
              </div>
            </section>
          )}
          {sharedError && <ErrorState message={sharedError} onRetry={() => void loadShared()} />}
          {shared && centres.length > 1 && (
            <CostCentreSharedCosts clientId={clientId} shared={shared} centres={centres} mayWrite={mayWrite} onChanged={() => Promise.all([loadShared(), loadReport()]).then(() => undefined)} />
          )}
          <CostCentreBalanceSheet clientId={clientId} parents={(tree?.rows ?? []).filter((r) => r.has_sub_centres).map((r) => ({ id: r.cost_centre_id, name: r.name }))} />
        </>
      )}
    </div>
  );
}
