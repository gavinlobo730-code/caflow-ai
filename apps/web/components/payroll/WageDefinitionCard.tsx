"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { WageDefinition } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { Callout } from "@/components/ui/callout";

/** The one point the definition of wages leaves to the employer (POST-A-768). The question, the two answers and the text each rests on
 *  are the server's; this only shows them and records which one the employer follows. */
export function WageDefinitionCard({ clientId }: { clientId: string }) {
  const [data, setData] = useState<WageDefinition | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await api.payroll.wageDefinition(clientId);
      if (!res?.data) { setError("Couldn't load how this client's wages are worked out."); return; }
      setData(objectWithLists<WageDefinition>(res.data, "readings"));
    } catch (e) {
      setError(failureSentence(e, "Couldn't load how this client's wages are worked out.", "read"));
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  async function record(value: boolean) {
    setSaving(true); setError(null);
    try {
      const res = await api.payroll.savePayrollSettings({ client_id: clientId, employer_pf_in_half_test: value });
      if (!res.success) { setError(res.error || "Couldn't save the answer."); return; }
      const recorded = res.data?.employer_pf_in_half_test ?? null;
      setData(d => (d ? { ...d, employer_pf_in_half_test: recorded } : d));
    } catch (e) {
      setError(failureSentence(e, "Couldn't save the answer.", "write"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm">
      <div>
        <h2 className="text-sm font-semibold text-ps-ink">Wages for PF and ESI</h2>
        <p className="text-2xs text-ps-label mt-0.5">
          {data?.question ?? "How the employer's own PF contribution is treated in the definition of wages."}{" "}
          Two texts answer this differently, so the employer decides.
        </p>
      </div>
      {error && <Callout tone="problem">{error}</Callout>}
      {data && (
        <fieldset className="space-y-2" disabled={saving}>
          <legend className="sr-only">{data.question}</legend>
          {data.readings.map(r => (
            <label key={String(r.value)} className="flex items-start gap-2 text-xs text-ps-ink">
              <input type="radio" name={`employer-pf-${clientId}`} className="mt-0.5"
                checked={data.employer_pf_in_half_test === r.value} onChange={() => record(r.value)} />
              <span>
                <span className="font-medium">{r.label}</span>
                <span className="block text-2xs text-ps-label">{r.source}</span>
              </span>
            </label>
          ))}
          <p className="text-2xs text-ps-hint">
            {data.employer_pf_in_half_test === null
              ? "Not recorded. Until it is, the contribution is left out and any payroll run it matters to says so. "
              : "A run already drafted keeps its figures until it is recomputed. "}
            {data.note}
          </p>
        </fieldset>
      )}
    </div>
  );
}
