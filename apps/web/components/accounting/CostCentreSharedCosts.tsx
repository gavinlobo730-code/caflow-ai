"use client";

/**
 * A COST SHARED BETWEEN CENTRES BY A RULE (POST-B-182), such as one rent for three shops. The rule is this report's: nothing is posted. How it divides and what a rule may not say are the
 * server's; this only collects the account, the month, the way and the shares.
 */
import { useState } from "react";
import { AccountLookup } from "@/components/lookups/AccountLookup";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Input, Select } from "@/components/ui/field";
import { costCentresApi, type SharedCostRule, type SharedCosts } from "@/lib/api/costCentres";
import type { CostCentre } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { bpsFromPercentInput } from "@/lib/money/rupeeInput";
import { monthLabel } from "@/lib/purchases/rentMonths";
import type { Answer } from "@/lib/api/contract";

type Basis = Answer<"POST /api/cost-centres/shared-costs", "basis">;

export function CostCentreSharedCosts({ clientId, shared, centres, mayWrite, onChanged }: {
  clientId: string; shared: SharedCosts; centres: CostCentre[]; mayWrite: boolean; onChanged: () => Promise<void>;
}) {
  const [adding, setAdding] = useState(false);
  const [account, setAccount] = useState("");
  const [from, setFrom] = useState("");
  const [basis, setBasis] = useState<Basis>("percent");
  /** {centre: the text of its percentage}. A centre that takes part is a key, whatever its box holds. */
  const [shares, setShares] = useState<Record<string, string>>({});
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  const named = (id: string) => centres.find((c) => c.id === id)?.name ?? "a centre";

  async function write(send: () => Promise<{ success: boolean; error?: string | null }>) {
    setProblem(null);
    try {
      const res = await send();
      if (!res.success) throw new Error(res.error ?? "That was not saved.");
      setAdding(false); setAccount(""); setShares({});
      await onChanged();
    } catch (e) {
      setProblem(failureSentence(e, "That was not saved.", "write"));
    }
  }

  async function add() {
    const read = Object.entries(shares).map(([cost_centre_id, text]) => ({ cost_centre_id, share_bps: basis === "percent" ? bpsFromPercentInput(text) : 0 }));
    const unread = read.find((s) => s.share_bps === null);
    if (unread) { setProblem(`The share of ${named(unread.cost_centre_id)} is not a percentage.`); return; }
    await write(() => costCentresApi.share({ client_id: clientId, account_id: account, from_month: from, basis, shares: read.map((s) => ({ cost_centre_id: s.cost_centre_id, share_bps: s.share_bps ?? 0 })) }));
  }

  const said = (r: SharedCostRule) => Object.entries(r.shares ?? {}).map(([id, bps]) => (r.basis === "percent" ? `${named(id)} ${bps / 100}%` : named(id))).join(", ");
  return (
    <section className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm" aria-label="Shared costs">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-ps-ink">Shared costs</h3>
          <p className="text-2xs text-ps-label mt-0.5">A cost of the whole business, such as one rent for three shops, divided between centres in this report. Only the part with no cost centre on it is divided.</p>
        </div>
        {mayWrite && !adding && <Button size="sm" variant="secondary" onClick={() => setAdding(true)}>Share a cost</Button>}
      </div>
      {problem && <Callout tone="problem">{problem}</Callout>}
      {shared.rules.length === 0 && !adding && <p className="text-xs text-ps-label">No cost is shared.</p>}
      {shared.rules.length > 0 && (
        <ul className="space-y-1.5 text-xs text-ps-body">
          {shared.rules.map((r) => (
            <li key={r.id} className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <span><span className="text-ps-ink">{r.account_name ?? "An account"}</span> from {monthLabel(r.from_month)}, {(shared.bases[r.basis] ?? r.basis).toLowerCase()}: {said(r)}</span>
              {mayWrite && <Button variant="plain" size="none" flight={flight} aria-label={`Stop sharing ${r.account_name ?? "it"} from ${monthLabel(r.from_month)}`} onClick={() => write(() => costCentresApi.stopSharing(clientId, r.id))}
                className="text-2xs text-state-problem hover:underline">Remove</Button>}
            </li>
          ))}
        </ul>
      )}
      {adding && (
        <fieldset className="rounded-xl border border-ps-border p-3 space-y-3">
          <legend className="px-1 text-2xs font-semibold text-ps-ink">Share a cost</legend>
          <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
            <div className="text-2xs text-ps-label">Account<AccountLookup accounts={shared.accounts} value={account} onChange={setAccount} size="sm" ariaLabel="Account to share" placeholder="Choose an account" /></div>
            <Field label="From the month"><Input size="sm" type="month" value={from} onChange={(e) => setFrom(e.target.value)} /></Field>
            <Field label="How"><Select size="sm" value={basis} onChange={(e) => setBasis(e.target.value as Basis)}>{Object.entries(shared.bases).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></Field>
          </div>
          <div role="group" aria-label="Between which centres" className="space-y-1.5">
            {centres.filter((c) => c.is_active).map((c) => (
              <div key={c.id} className="flex items-center gap-3 text-xs text-ps-body">
                <label className="flex items-center gap-2"><input type="checkbox" checked={c.id in shares}
                  onChange={(e) => setShares((was) => (e.target.checked ? { ...was, [c.id]: "" } : Object.fromEntries(Object.entries(was).filter(([k]) => k !== c.id))))} />{c.name}</label>
                {basis === "percent" && c.id in shares && (
                  <span className="flex items-center gap-1"><Input value={shares[c.id]} inputMode="decimal" aria-label={`Share of ${c.name}, per cent`} onChange={(e) => setShares((was) => ({ ...was, [c.id]: e.target.value }))}
                    size="sm" className="w-20 text-right px-2 py-1" />%</span>
                )}
              </div>
            ))}
          </div>
          <div className="flex items-center gap-3">
            <Button size="sm" flight={flight} disabled={!account || !from || Object.keys(shares).length < 2} onClick={() => add()}>Save</Button>
            <button type="button" onClick={() => { setAdding(false); setProblem(null); }} className="text-2xs text-ps-body hover:underline">Cancel</button>
          </div>
        </fieldset>
      )}
    </section>
  );
}
