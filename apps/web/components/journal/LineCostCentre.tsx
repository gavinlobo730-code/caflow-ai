"use client";

/**
 * WHICH COST CENTRE A JOURNAL LINE BELONGS TO (POST-B-182). It is drawn only where the client has centres. A retired centre is not offered, and one the line already has stays on the list, so
 * opening an entry to correct something else does not take its department away. A list that cannot be read hides nothing the line holds: it says so.
 */
import { useEffect, useState } from "react";
import { api, type CostCentre } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";

export interface CentresRead { list: CostCentre[]; unread: boolean }

export function useCostCentres(clientId: string | undefined): CentresRead {
  const [read, setRead] = useState<CentresRead>({ list: [], unread: false });
  useEffect(() => {
    if (!clientId) return;
    let current = true;
    api.accounting.costCentres(clientId, true)
      .then((res) => { if (current) setRead({ list: arrayOrEmpty<CostCentre>(res.data?.cost_centres), unread: !res.success }); })
      .catch(() => { if (current) setRead({ list: [], unread: true }); });   // said under the line, where a line holds a centre
    return () => { current = false; };
  }, [clientId]);
  return read;
}

export function LineCostCentre({ centres, value, disabled, onChange }: { centres: CentresRead; value: string; disabled: boolean; onChange: (id: string) => void }) {
  if (centres.unread) return value ? <p className="mt-1 text-2xs text-ps-hint">This line has a cost centre. The list of centres could not be read, so its name is not shown; it is kept.</p> : null;
  const offered = centres.list.filter((c) => c.is_active || c.id === value);
  if (offered.length === 0) return null;
  return (
    <select value={value} disabled={disabled} aria-label="Cost centre" onChange={(e) => onChange(e.target.value)} className="mt-1 w-full rounded border border-ps-border bg-white px-2 py-1 text-xs text-ps-body disabled:bg-ps-bg">
      <option value="">No cost centre</option>
      {offered.map((c) => <option key={c.id} value={c.id}>{c.name}{c.is_active ? "" : " (retired)"}</option>)}
    </select>
  );
}
