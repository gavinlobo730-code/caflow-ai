"use client";

import { useEffect, useState, useCallback } from "react";
import { formatPaise } from "@/lib/services/formatting";
import { api, type ReconciliationRun, type ReconciliationFinding, type ReconciliationCheck, type ReconciliationCheckCatalogue } from "@/lib/api";
import { TableSkeleton } from "@/components/ui/skeleton";
import { formatIstLabelled } from "@/lib/dates/formatIst";
import { Callout } from "@/components/ui/callout";
import { objectWithLists } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/states";

/** The checks a Partner runs across the client's books before signing them off. Moved out of the client Accounting page unchanged (the owner's decision of 11-12-2026, IST: a report opens in Reports). */

// ── Verify Books (task #244) ─────────────────────────────────────────────
// On-demand books-integrity check, mirroring QuickBooks' Verify/Rebuild:
// trial balance, missing COGS/inventory-receipt journals, inventory
// cache-vs-ledger drift, AR/AP sub-ledger vs GL. Same engine
// (services/reconciliation_service.py) the nightly scheduled sweep already
// runs — this just triggers it live and shows the result. Report-only:
// nothing here auto-corrects a finding, matching the same "a human decides
// the fix" posture this session's own manual corrections used.
const SEVERITY_STYLE: Record<string, string> = {
  critical: "bg-sev-critical-surface text-sev-critical border-sev-critical-border",
  warning: "bg-sev-medium-surface text-sev-medium border-sev-medium-border",
};

/**
 * A check's heading, from the catalogue the SERVER serves.
 *
 * This used to be a hardcoded `CHECK_LABEL` map of six entries against the
 * sixteen check names `services/reconciliation_service._CHECKS` can emit, so a
 * CA reading a genuine finding on a bank reconciliation, an orphan money
 * journal or any of the five fixed-asset register checks got the raw
 * identifier — `fixed_asset_register.wdv_asset_has_no_stopping_point` — as its
 * own chip. The engine owns the vocabulary and now serves it; a copy here
 * could only drift again, and drifted silently for months.
 *
 * The `.execution_error` shape stays a RULE rather than a lookup: the runner
 * wraps any check that itself raised as `<check>.execution_error`, so sixteen
 * catalogue entries saying the same thing would be the copy this replaces.
 * A name the catalogue does not carry falls through to itself, which is what
 * a frontend running ahead of its backend should do — no worse than before,
 * and never a wrong label.
 */
function checkLabel(name: string, catalogue: ReconciliationCheck[]): string {
  const found = catalogue.find((c) => c.check_name === name);
  if (found) return found.label;
  if (name.endsWith(".execution_error")) {
    return `Check failed to run (${name.replace(".execution_error", "")})`;
  }
  return name;
}

export function VerifyBooks({ clientId }: { clientId: string }) {
  const [runs, setRuns] = useState<ReconciliationRun[]>([]);
  const [activeRun, setActiveRun] = useState<ReconciliationRun | null>(null);
  const [findings, setFindings] = useState<ReconciliationFinding[]>([]);
  const [loadingRuns, setLoadingRuns] = useState(false);
  const [loadingFindings, setLoadingFindings] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [resolvingId, setResolvingId] = useState<string | null>(null);
  const [noteDrafts, setNoteDrafts] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  // The check vocabulary, served rather than spelled here — see checkLabel.
  const [catalogue, setCatalogue] = useState<ReconciliationCheckCatalogue | null>(null);
  const [showChecks, setShowChecks] = useState(false);

  // Fetched apart from the runs: the vocabulary is what the labels and the
  // blurb are built from, and a slow or refused runs fetch must not leave the
  // page unable to name the findings it does have.
  useEffect(() => {
    let live = true;
    api.reconciliation.checks()
      .then((res) => {
        if (!live || !res?.success) return;
        setCatalogue(objectWithLists<ReconciliationCheckCatalogue>(
          res.data, "checks", "not_checked"));
      })
      .catch(() => { /* labels fall through to the check name, as before */ });
    return () => { live = false; };
  }, []);

  const checks = catalogue?.checks ?? [];

  const loadRuns = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    setLoadingRuns(true);
    try {
      const res = await api.reconciliation.listRuns(clientId);
      if (!res.success) throw new Error(res.error ?? "Couldn't load past runs.");
      const list = res.data?.runs ?? [];
      setRuns(list);
      if (list.length > 0) setActiveRun((prev) => prev ?? list[0]);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't load past runs.");
    } finally {
      setLoadingRuns(false);
    }
  }, [clientId]);
  useEffect(() => { loadRuns(); }, [loadRuns]);

  const loadFindings = useCallback(async (runId: string) => {
    setLoadingFindings(true);
    try {
      const res = await api.reconciliation.getRun(runId);
      if (!res.success) throw new Error(res.error ?? "Couldn't load this run's findings.");
      setFindings(res.data?.findings ?? []);
      setActiveRun(res.data?.run ?? null);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't load this run's findings.");
    } finally {
      setLoadingFindings(false);
    }
  }, []);
  // Depends on activeRun?.id, not activeRun itself — loadFindings below calls
  // setActiveRun with a freshly-fetched object each time, which would re-trigger
  // this effect every load if the whole object were a dependency.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { if (activeRun) loadFindings(activeRun.id); }, [activeRun?.id, loadFindings]);

  async function runVerification() {
    if (!clientId || clientId === "_placeholder") return;
    setVerifying(true); setError(null);
    try {
      const res = await api.reconciliation.verify(clientId);
      if (!res.success) throw new Error(res.error ?? "Verification failed to run.");
      await loadRuns();
      if (res.data?.run_id) await loadFindings(res.data.run_id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Verification failed to run.");
    } finally {
      setVerifying(false);
    }
  }

  async function resolveFinding(findingId: string) {
    setResolvingId(findingId);
    try {
      const res = await api.reconciliation.resolveFinding(findingId, noteDrafts[findingId] ?? "");
      if (!res.success) throw new Error(res.error ?? "Couldn't mark this finding resolved.");
      if (activeRun) await loadFindings(activeRun.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't mark this finding resolved.");
    } finally {
      setResolvingId(null);
    }
  }

  const openFindings = findings.filter((f) => !f.resolved_at);
  const resolvedFindings = findings.filter((f) => f.resolved_at);

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      <div className="bg-white rounded-xl border border-ps-border p-5 flex items-center justify-between gap-4 shadow-sm">
        <div>
          <h3 className="text-sm font-semibold text-ps-ink">Verify Books</h3>
          {/* The blurb was a SECOND copy of the vocabulary and had gone stale
              the same way the label map did — it named five of the nine checks
              and was written before four of them existed. It counts the
              catalogue now, and the list itself is one disclosure open. */}
          <p className="text-xs text-ps-label mt-1">
            {checks.length > 0
              ? `${checks.length} checks, the same ones the nightly sweep runs, on demand.`
              : "The same checks the nightly sweep runs, on demand."}
          </p>
          {checks.length > 0 && (
            <button
              type="button"
              onClick={() => setShowChecks((v) => !v)}
              className="text-xs text-brand-dark hover:underline mt-1.5"
            >
              {showChecks ? "Hide what is checked" : "What is checked?"}
            </button>
          )}
        </div>
        <Button variant="plain" size="none"
          onClick={runVerification}
          disabled={verifying || !clientId || clientId === "_placeholder"}
          className="flex-shrink-0 text-xs font-medium px-4 py-2 bg-brand-dark text-white rounded-lg hover:bg-brand disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {verifying ? "Verifying…" : "Verify Books"}
        </Button>
      </div>

      {error && <Callout tone="problem">{error}</Callout>}

      {showChecks && catalogue && (
        <div className="bg-white rounded-xl border border-ps-border p-5 space-y-4 shadow-sm">
          <ul className="space-y-2">
            {checks.map((c) => (
              <li key={c.check_name} className="flex gap-2.5 text-xs">
                <span className="text-ps-hint mt-0.5 shrink-0">•</span>
                <span>
                  <span className="font-medium text-ps-ink">{c.label}</span>
                  {c.is_heuristic && (
                    <span className="ml-1.5 text-3xs px-1.5 py-0.5 rounded-full border border-ps-border text-ps-label align-middle">
                      judgement
                    </span>
                  )}
                  <span className="text-ps-label"> — {c.looks_for}</span>
                </span>
              </li>
            ))}
          </ul>
          {catalogue.not_checked.length > 0 && (
            <div className="border-t border-ps-border pt-3">
              {/* A clean run must not be read as a clean set of books. */}
              <p className="text-3xs uppercase tracking-wide text-ps-hint mb-1.5">
                Not checked
              </p>
              <ul className="space-y-1">
                {catalogue.not_checked.map((sentence) => (
                  <li key={sentence} className="text-xs text-ps-label flex gap-2.5">
                    <span className="text-ps-hint shrink-0">•</span>
                    <span>{sentence}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {runs.length > 0 && (
        <div className="bg-white rounded-xl border border-ps-border p-3 flex items-center gap-2 overflow-x-auto shadow-sm">
          <span className="text-3xs text-ps-hint flex-shrink-0 pl-1">Past runs:</span>
          {runs.map((r) => (
            <button
              key={r.id}
              onClick={() => setActiveRun(r)}
              className={`flex-shrink-0 text-xs px-2.5 py-1 rounded-md whitespace-nowrap ${
                activeRun?.id === r.id ? "bg-brand-dark text-white" : "bg-ps-muted text-ps-label hover:bg-ps-border"
              }`}
            >
              {formatIstLabelled(r.started_at)} · {r.trigger === "manual" ? "Manual" : "Scheduled"} ·{" "}
              {r.status === "failed" ? "Failed" : `${r.findings_count} finding${r.findings_count === 1 ? "" : "s"}`}
            </button>
          ))}
        </div>
      )}

      {loadingRuns || loadingFindings ? (
        <TableSkeleton cols={3} rows={4} />
      ) : !activeRun ? (
        <div className="bg-white rounded-xl border border-ps-border shadow-sm">
          <EmptyState
            className="py-10"
            title="No verification has been run for this client yet"
            description="Press Verify Books above to run the checks now. The nightly sweep also runs them."
          />
        </div>
      ) : activeRun.status === "failed" ? (
        <div className="bg-state-problem-surface border border-state-problem-border rounded-xl p-5 text-sm text-state-problem">
          The verification run itself failed to complete: {activeRun.error}
        </div>
      ) : findings.length === 0 ? (
        <div className="bg-state-ready-surface border border-state-ready-border rounded-xl p-10 text-center text-sm text-state-ready">
          ✓ No issues found — the books reconcile across every check ({activeRun.checks_run} run).
        </div>
      ) : (
        <div className="space-y-3">
          {openFindings.map((f) => (
            <div key={f.id} className="bg-white rounded-xl border border-ps-border p-4 space-y-2 shadow-sm">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <span className={`text-3xs px-1.5 py-0.5 rounded-full border font-medium ${SEVERITY_STYLE[f.severity] ?? SEVERITY_STYLE.warning}`}>
                      {f.severity === "critical" ? "Critical" : "Warning"}
                    </span>
                    <span className="text-3xs text-ps-hint">{checkLabel(f.check_name, checks)}</span>
                  </div>
                  <p className="text-sm text-ps-body mt-1.5">{f.summary}</p>
                  {f.amount_paise != null && (
                    <p className="text-xs text-ps-label mt-1 font-mono">{formatPaise(Math.abs(f.amount_paise))}</p>
                  )}
                </div>
              </div>
              <div className="flex items-center gap-2 pt-1">
                <input aria-label={`Resolution note — what you found or fixed (${f.severity})`}
                  type="text"
                  placeholder="Resolution note (what did you find / fix)…"
                  value={noteDrafts[f.id] ?? ""}
                  onChange={(e) => setNoteDrafts((d) => ({ ...d, [f.id]: e.target.value }))}
                  className="flex-1 text-xs border border-ps-border rounded-md px-2.5 py-1.5 focus:outline-none focus:ring-1 focus:ring-brand-dark"
                />
                <Button variant="plain" size="none"
                  onClick={() => resolveFinding(f.id)}
                  disabled={resolvingId === f.id}
                  className="flex-shrink-0 text-xs px-3 py-1.5 bg-ps-muted text-ps-body rounded-md hover:bg-ps-border disabled:opacity-50"
                >
                  {resolvingId === f.id ? "Saving…" : "Mark Reviewed"}
                </Button>
              </div>
            </div>
          ))}

          {resolvedFindings.length > 0 && (
            <details className="bg-white rounded-xl border border-ps-border p-4">
              <summary className="text-xs text-ps-label cursor-pointer">
                {resolvedFindings.length} reviewed finding{resolvedFindings.length === 1 ? "" : "s"}
              </summary>
              <div className="mt-3 space-y-2">
                {resolvedFindings.map((f) => (
                  <div key={f.id} className="text-xs text-ps-hint border-t border-ps-border pt-2">
                    <span className={`px-1.5 py-0.5 rounded-full border mr-2 ${SEVERITY_STYLE[f.severity] ?? SEVERITY_STYLE.warning}`}>
                      {checkLabel(f.check_name, checks)}
                    </span>
                    {f.summary}
                    {f.resolution_note && <div className="text-ps-label mt-0.5">Note: {f.resolution_note}</div>}
                  </div>
                ))}
              </div>
            </details>
          )}
        </div>
      )}

      <p className="text-3xs text-ps-hint text-center">
        Report-only — nothing here is auto-corrected. A finding needs a deliberate fix (a correcting journal entry or
        ledger adjustment), reviewed and made by a CA, the same way any past finding would have been.
      </p>
    </div>
  );
}
