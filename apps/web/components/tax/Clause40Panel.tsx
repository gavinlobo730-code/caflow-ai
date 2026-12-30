"use client";

/**
 * What a CA tells the product once about a client for Form 3CD clause 40's ratios (POST-A-750), above the register:
 *
 *   * WHAT THE BUSINESS IS, which decides which of the five ratios are asked;
 *   * for a client that makes goods, WHICH LEDGERS ARE THE COST OF MAKING THEM, because material consumed is taken against the value of the
 *     goods produced and the books do not say which wages and expenses are the factory's.
 *
 * Every word offered, every ledger and every refusal is the server's; the register is read again after each change, so the ratio and its
 * working on the page are the ones the marks just made. Recording needs the income-tax write permission, as its routes do.
 */

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/field";
import { AccountLookup } from "@/components/lookups/AccountLookup";
import { api, type Clause40Setup } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { usePermissions } from "@/lib/auth/AuthContext";
import type { Answer } from "@/lib/api/contract";

/** The answer as this panel can draw it, or null: an answer without its lists is one that was not read, never an empty one. */
function readable(res: { success: boolean; data: Clause40Setup | null }): Clause40Setup | null {
  const d = res.success ? res.data : null;
  return d && Array.isArray(d.ledgers) && Array.isArray(d.parts) && Array.isArray(d.concerns) ? d : null;
}

export function Clause40Panel({ clientId, onChanged }: { clientId: string; onChanged: () => void }) {
  const mayWrite = usePermissions().can("income_tax", "write");
  const [setup, setSetup] = useState<Clause40Setup | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [ledger, setLedger] = useState("");
  const [part, setPart] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let stale = false;
    setSetup(null); setProblem(null); setLedger(""); setPart("");
    api.incomeTax.clause40Setup(clientId)
      .then((res) => {
        if (stale) return;
        const read = readable(res);
        if (read) setSetup(read); else setProblem(res.error ?? "What is recorded for clause 40 could not be read.");
      })
      .catch((e) => { if (!stale) setProblem(failureSentence(e, "What is recorded for clause 40 could not be read.")); });
    return () => { stale = true; };
  }, [clientId]);

  const record = useCallback(async (write: () => Promise<{ success: boolean; data: Clause40Setup | null; error: string | null }>) => {
    setBusy(true); setProblem(null);
    try {
      const res = await write();
      const read = readable(res);
      if (!read) throw new Error(res.error ?? "It was not recorded.");
      setSetup(read);
      onChanged();
      return true;
    } catch (e) {
      setProblem(failureSentence(e, "It was not recorded."));
      return false;
    } finally {
      setBusy(false);
    }
  }, [onChanged]);

  const mark = (accountId: string, to: string | null) =>
    record(() => api.incomeTax.recordClause40Ledger({ client_id: clientId, account_id: accountId, part: to as Answer<"PUT /api/income-tax/form-3cd/clause-40/ledger", "part"> | null }));

  if (!setup) return problem ? <p role="alert" className="text-xs text-state-problem">{problem}</p> : null;

  const marked = setup.ledgers.filter((l) => l.part !== null);
  const chosen = setup.ledgers.find((l) => l.account_id === ledger);
  const partsFor = (kind: string) => setup.parts.filter((p) => (kind === "stock" ? p.of_stock : p.of_cost));

  return (
    <div className="rounded-lg border border-ps-border bg-white px-4 py-3 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-medium text-ps-ink">Clause 40: what this client does</p>
        <Select aria-label="What this client does" value={setup.concern ?? ""} disabled={!mayWrite || busy} className="max-w-full py-1.5 w-auto"
          onChange={(e) => { const to = e.target.value; void record(() => api.incomeTax.recordClause40Concern({ client_id: clientId, concern: (to || null) as Answer<"PUT /api/income-tax/form-3cd/clause-40", "concern"> | null })); }}>
          <option value="">Not recorded</option>
          {setup.concerns.map((c) => <option key={c.code} value={c.code}>{c.label}</option>)}
        </Select>
      </div>

      {setup.concern === "manufacturing" && (
        <div className="space-y-2">
          <p className="text-xs text-ps-label">
            Mark the ledgers that are the cost of making the goods. What production runs used is read from the stock records and needs no mark.
          </p>
          {marked.length > 0 && (
            <ul className="divide-y divide-ps-border border-y border-ps-border">
              {marked.map((l) => (
                <li key={l.account_id} className="flex flex-wrap items-center gap-2 py-2">
                  <span className="flex-1 min-w-[10rem] text-sm text-ps-ink break-words">{l.account_name} <span className="text-xs text-ps-hint">{l.account_code}</span></span>
                  <Select aria-label={`Part for ${l.account_name}`} value={l.part ?? ""} disabled={!mayWrite || busy} className="max-w-full py-1.5 w-auto"
                    onChange={(e) => { void mark(l.account_id, e.target.value); }}>
                    {partsFor(l.kind).map((p) => <option key={p.code} value={p.code}>{p.label}</option>)}
                  </Select>
                  {mayWrite && (
                    <Button size="sm" variant="outline" aria-label={`Take the mark off ${l.account_name}`} disabled={busy} onClick={() => mark(l.account_id, null)}>Remove</Button>
                  )}
                </li>
              ))}
            </ul>
          )}
          {mayWrite && (
            <div className="flex flex-wrap items-end gap-2">
              <div className="w-full sm:w-72">
                <AccountLookup accounts={setup.ledgers.filter((l) => l.part === null).map((l) => ({ id: l.account_id, account_code: l.account_code, account_name: l.account_name }))}
                  value={ledger} onChange={(id) => { setLedger(id); setPart(""); }} ariaLabel="Ledger to mark" placeholder="Ledger…" />
              </div>
              <Select aria-label="Part of the cost" value={part} disabled={!chosen || busy} onChange={(e) => setPart(e.target.value)} className="max-w-full py-1.5 w-auto">
                <option value="">Choose the part</option>
                {chosen && partsFor(chosen.kind).map((p) => <option key={p.code} value={p.code}>{p.label}</option>)}
              </Select>
              <Button size="sm" disabled={!ledger || !part || busy}
                onClick={async () => { if (await mark(ledger, part)) { setLedger(""); setPart(""); } }}>Mark</Button>
            </div>
          )}
        </div>
      )}
      {problem && <p role="alert" className="text-xs text-state-problem">{problem}</p>}
    </div>
  );
}
