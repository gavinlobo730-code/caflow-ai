"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { PfRate } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { monthLabel } from "@/lib/purchases/rentMonths";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";

const FIELD = "border border-ps-border rounded-lg px-2 py-1.5 text-xs outline-none focus:border-brand w-full mt-1 bg-white";
const LABEL = "text-2xs text-ps-label block";

/** Whether this client pays provident fund at 12% or is one of the few who pay 10% (POST-A-933). The list of who is, and every sentence about it, is the
 *  server's; this shows them and records which one the client is. */
export function PfRateCard({ clientId }: { clientId: string }) {
  const { can } = usePermissions();
  const mayWrite = can("payroll", "write");
  const [data, setData] = useState<PfRate | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [kind, setKind] = useState("");
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const { flight } = useSingleFlight();

  const show = useCallback((answer: PfRate) => {
    const read = objectWithLists<PfRate>(answer, "kinds");
    if (!read) { setError("Couldn't read this client's provident fund rate."); return; }
    setData(read);
    setKind(read.recorded?.kind ?? "");
    setFirst(read.recorded?.first_month ?? "");
    setLast(read.recorded?.last_month ?? "");
  }, []);

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await api.payroll.pfRate(clientId);
      if (!res?.data) { setError("Couldn't load this client's provident fund rate."); return; }
      show(res.data);
    } catch (e) {
      setError(failureSentence(e, "Couldn't load this client's provident fund rate.", "read"));
    }
  }, [clientId, show]);
  useEffect(() => { void load(); }, [load]);

  async function save() {
    setBusy(true); setError(null); setSaved(false);
    try {
      const res = await api.payroll.savePfRate({
        client_id: clientId, kind: kind || null, first_month: kind ? first || null : null, last_month: kind ? last || null : null,
      });
      if (!res.success || !res.data) { setError(res.error || "Couldn't save the provident fund rate."); return; }
      show(res.data);
      setSaved(true);
    } catch (e) {
      setError(failureSentence(e, "Couldn't save the provident fund rate.", "write"));
    } finally {
      setBusy(false);
    }
  }

  const held = data?.recorded ?? null;
  return (
    <div className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm">
      <div>
        <h2 className="text-sm font-semibold text-ps-ink">Provident fund rate</h2>
        <p className="text-2xs text-ps-label mt-0.5">{data?.question ?? "How much of the wages each side pays into the provident fund."}</p>
      </div>
      {error && <Callout tone="problem">{error}</Callout>}
      {data && (
        <>
          <p className="text-xs text-ps-ink">
            {held
              ? `This client is at 10% from ${monthLabel(held.first_month)}${held.last_month ? ` to ${monthLabel(held.last_month)}` : ""}.`
              : "This client is at 12%."}
          </p>
          <fieldset className="grid grid-cols-1 sm:grid-cols-3 gap-3" disabled={busy || !mayWrite}>
            <legend className="sr-only">{data.question}</legend>
            <label className={`${LABEL} sm:col-span-3`}>What this client is
              <select value={kind} onChange={e => { setKind(e.target.value); setSaved(false); }} className={FIELD}>
                <option value="">None of these: 12%</option>
                {data.kinds.map(k => <option key={k.value} value={k.value}>{k.label}: 10%</option>)}
              </select>
            </label>
            {kind && (
              <>
                <label className={LABEL}>First salary month at 10%
                  <input type="month" value={first} min={data.from_month} onChange={e => { setFirst(e.target.value); setSaved(false); }} className={FIELD} />
                </label>
                <label className={LABEL}>Last salary month at 10% (blank if it goes on)
                  <input type="month" value={last} min={first || data.from_month} onChange={e => { setLast(e.target.value); setSaved(false); }} className={FIELD} />
                </label>
              </>
            )}
          </fieldset>
          {mayWrite && (
            <div className="flex items-center gap-3">
              <Button size="sm" flight={flight} disabled={busy} onClick={() => save()}>{busy ? "Saving…" : "Save the rate"}</Button>
              {saved && <span role="status" className="text-2xs text-ps-label">Saved. A run already drafted keeps its figures until it is recomputed.</span>}
            </div>
          )}
          <p className="text-2xs text-ps-hint">{data.note}</p>
        </>
      )}
    </div>
  );
}
