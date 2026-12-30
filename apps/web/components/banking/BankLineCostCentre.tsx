"use client";

/**
 * The cost centre the other side of a bank line belongs to (POST-A-965): the rent, and not the bank it was paid from. Drawn only where the client has centres, and only on
 * a line that is passed to one ledger: a line that settles a bill or an invoice needs none, because the document's own lines have said, and a split names one on each part.
 */
import { useState } from "react";
import { api } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { LineCostCentre, type CentresRead } from "@/components/journal/LineCostCentre";

export function BankLineCostCentre({ centres, txnId, value, posted, onSaved }: {
  centres: CentresRead; txnId: string; value: string | null;
  /** In the books: the entry has been written and its centre stays as it was posted. */
  posted: boolean;
  onSaved: (id: string | null) => void;
}) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (centres.list.length === 0 || (posted && !value)) return null;

  async function save(id: string) {
    setSaving(true);
    setError(null);
    try {
      const res = await api.banking.setCostCentre(txnId, { cost_centre_id: id || null });
      if (!res.success) throw new Error(res.error || "The cost centre was not saved.");
      onSaved(id || null);
    } catch (e) {
      setError(failureSentence(e, "The cost centre was not saved."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="space-y-1">
      <p className="text-2xs font-medium text-ps-label">Cost centre</p>
      <LineCostCentre centres={centres} value={value ?? ""} disabled={saving || posted} onChange={save} className="" />
      {posted && <p className="text-3xs text-ps-hint">As it was posted. To move the amount, pass a journal between the two cost centres on the same ledger.</p>}
      {error && <p role="alert" className="text-2xs text-state-problem">{error}</p>}
    </section>
  );
}
