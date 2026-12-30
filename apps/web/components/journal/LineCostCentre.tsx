"use client";

/**
 * WHICH COST CENTRE A LINE BELONGS TO: a journal's (POST-B-182), and a bill's, an invoice's, a note's, a bank line's or an employee's (POST-A-965). It is drawn only where
 * the client has centres. A retired centre is not offered, and one the line already has stays, so opening an entry to correct something else does not take its department
 * away. A list that cannot be read hides nothing the line holds: it says so.
 */
import { useEffect, useState } from "react";
import { api, type CostCentre } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { Select } from "@/components/ui/field";
import { sharedCentre } from "@/lib/accounting/documentCentre";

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

/** The centres of a document that is only being read: asked for only where one of its lines names one. */
export function useCentresOf(clientId: string, lines: readonly { cost_centre_id?: string | null }[] | undefined): CentresRead {
  return useCostCentres(lines?.some((l) => l.cost_centre_id) ? clientId : undefined);
}

export function LineCentreName({ centres, id }: { centres: CentresRead; id: string | null | undefined }) {
  const name = centres.list.find((c) => c.id === id)?.name;
  if (!id || (!name && !centres.unread)) return null;
  return <span className="block text-3xs text-ps-hint">{name ? `Cost centre: ${name}` : "Has a cost centre. The list could not be read, so its name is not shown."}</span>;
}

function Options({ centres }: { centres: CostCentre[] }) {
  return <>{centres.map((c) => <option key={c.id} value={c.id}>{c.name}{c.is_active ? "" : " (retired)"}</option>)}</>;
}

/** `inAForm`: beside a form's own boxes and as tall as they are, instead of under another box of a line. */
export function LineCostCentre({ centres, value, disabled, onChange, ariaLabel = "Cost centre", className = "mt-1", inAForm }: {
  centres: CentresRead; value: string; disabled: boolean; onChange: (id: string) => void; ariaLabel?: string; className?: string; inAForm?: "sm" | "md";
}) {
  if (centres.unread) return value ? <p className="mt-1 text-2xs text-ps-hint">This line has a cost centre. The list of centres could not be read, so its name is not shown.</p> : null;
  const offered = centres.list.filter((c) => c.is_active || c.id === value);
  if (offered.length === 0) return null;
  return (
    <Select value={value} disabled={disabled} aria-label={ariaLabel} onChange={(e) => onChange(e.target.value)} size={inAForm ?? "sm"} className={`${className} text-ps-body ${inAForm ? "" : "pl-2 py-1"}`}>
      <option value="">No cost centre</option>
      <Options centres={offered} />
    </Select>
  );
}

const DIFFERENT = "different";

/** One choice for every line of a document, because a bill usually belongs to one department whole. A line can still be given its own. On a document already in the books
 *  it says instead how an amount is moved, where a line names a centre. */
export function DocumentCostCentre({ centres, lines, posted, onChange }: {
  centres: CentresRead; lines: readonly { costCentreId?: string | null }[]; posted: boolean; onChange: (id: string | null) => void;
}) {
  const shared = sharedCentre(lines);
  if (posted) {
    return lines.some((l) => l.costCentreId)
      ? <p className="mb-2 text-2xs text-ps-hint">The cost centres stay as they were posted. To move an amount to another cost centre, pass a journal between the two on the same ledger.</p>
      : null;
  }
  const offered = centres.list.filter((c) => c.is_active || c.id === shared);
  if (centres.unread || offered.length === 0) return null;
  return (
    <label className="mb-2 flex flex-wrap items-center gap-2 text-2xs text-ps-label">
      Cost centre for every line
      <Select value={shared ?? DIFFERENT} onChange={(e) => onChange(e.target.value || null)} size="sm" className="pl-2 py-1 w-auto text-ps-body">
        <option value="">No cost centre</option>
        {shared === null && <option value={DIFFERENT} disabled>Different on the lines</option>}
        <Options centres={offered} />
      </Select>
    </label>
  );
}
