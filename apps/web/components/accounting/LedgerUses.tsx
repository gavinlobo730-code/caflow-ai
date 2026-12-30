"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { LedgerUse } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { offered, unsettled, whereItGoes } from "@/lib/accounting/ledgerUses";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { Can } from "@/components/Can";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Select } from "@/components/ui/field";

interface Ledger { id: string; account_code: string; account_name: string; account_type: string }

/** The ledgers the product posts to by itself, and which one is which (POST-B-174). Every rule is the server's: which ledger it finds, when
 *  two could be it, and when a ledger may not be changed. */
export function LedgerUses({ ledgers }: { ledgers: Ledger[] }) {
  const [uses, setUses] = useState<LedgerUse[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [choosing, setChoosing] = useState<{ key: string; id: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const { flight } = useSingleFlight();

  const load = useCallback(async () => {
    try {
      const res = await api.accounting.ledgerUses();
      if (res.success && Array.isArray(res.data)) setUses(res.data); else setError(res.error || "Couldn't read which ledgers the product posts to.");
    } catch (e) { setError(failureSentence(e, "Couldn't read which ledgers the product posts to.", "read")); }
  }, []);
  // Read again when the list of ledgers changes: one was added, renamed or taken off.
  useEffect(() => { void load(); }, [load, ledgers]);

  async function save() {
    if (!choosing?.id) { setError("Choose the ledger first."); return; }
    setSaving(true); setError(null);
    try {
      const res = await api.accounting.sayWhatALedgerIsFor(choosing.key, choosing.id);
      if (!res.success || !Array.isArray(res.data)) { setError(res.error || "Couldn't save the ledger."); return; }
      setUses(res.data); setChoosing(null);
    } catch (e) { setError(failureSentence(e, "Couldn't save the ledger.", "write")); } finally { setSaving(false); }
  }

  const waiting = unsettled(uses ?? []);
  const shown = open ? uses ?? [] : waiting;
  return (
    <section aria-label="Ledgers the product posts to" className="bg-white rounded-xl border border-ps-border p-5 space-y-3 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-ps-ink">Ledgers the product posts to</h2>
          <p className="text-xs text-ps-label">
            Invoices, bills, payroll and the rest post to these by themselves. A ledger marked for its use is found whatever it is called, so renaming it is safe.
          </p>
        </div>
        {uses && <Button size="sm" variant="outline" className="text-xs" onClick={() => setOpen((o) => !o)}>{open ? "Show only what needs an answer" : `Show all ${uses.length}`}</Button>}
      </div>
      {error && <Callout tone="problem">{error}</Callout>}
      {uses && waiting.length === 0 && !open && <p className="text-xs text-ps-body">Every one has its ledger.</p>}
      {shown.length > 0 && (
        <div className="ps-table-scroll">
          <table className="w-full text-xs">
            <thead><tr className="bg-ps-bg text-left text-ps-label">
              <th scope="col" className="px-3 py-2 font-medium">What is posted</th><th scope="col" className="px-3 py-2 font-medium">Ledger</th>
              <th scope="col" className="px-3 py-2"><span className="sr-only">Change</span></th>
            </tr></thead>
            <tbody className="divide-y divide-ps-border">
              {shown.map((u) => (
                <tr key={u.key} className="align-top">
                  <td className="px-3 py-2 text-ps-ink">{u.what.charAt(0).toUpperCase() + u.what.slice(1)}</td>
                  <td className="px-3 py-2 text-ps-body">
                    {choosing?.key === u.key ? (
                      <div className="flex flex-wrap items-center gap-2">
                        <Select aria-label={`Ledger for ${u.what}`} value={choosing.id} disabled={saving} onChange={(e) => setChoosing({ key: u.key, id: e.target.value })}
                          size="sm" className="w-auto">
                          <option value="">Choose a ledger</option>
                          {offered(u, ledgers).map((l) => <option key={l.id} value={l.id}>{l.account_code} {l.account_name}</option>)}
                        </Select>
                        <Button size="sm" className="text-xs" flight={flight} disabled={saving} onClick={() => save()}>{saving ? "Saving…" : "Use this ledger"}</Button>
                        <Button size="sm" variant="outline" className="text-xs" disabled={saving} onClick={() => setChoosing(null)}>Cancel</Button>
                      </div>
                    ) : <>{whereItGoes(u)}{u.account && !u.marked && <span className="ml-2 text-3xs text-ps-hint">found by its name</span>}</>}
                  </td>
                  <td className="px-3 py-2 text-right">
                    {choosing?.key !== u.key && (
                      <Can resource="accounting" action="write">
                        <button type="button" onClick={() => { setError(null); setChoosing({ key: u.key, id: u.account?.id ?? "" }); }} aria-label={`Choose the ledger for ${u.what}`}
                          className="text-2xs text-link hover:underline">Choose</button>
                      </Can>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
