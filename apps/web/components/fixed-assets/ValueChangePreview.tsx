"use client";

/** What a revaluation or an impairment does, before it is recorded and after (POST-B-222). Every figure and sentence is the server's. */
import type { ReactNode } from "react";
import type { LedgerLeg, ValueChangePreview, ValueMoves } from "@/lib/api/assetValues";
import { formatMonthYear } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";

/** Up is shown with its plus, so a rise and a fall are told apart by more than their colour. */
export const signed = (paise: number): string => (paise > 0 ? `+${formatPaise(paise)}` : formatPaise(paise));

interface Row extends ValueMoves { asset_id: string; asset_code: string | null; asset_name: string | null }

/** Each asset from what it stood at to what it stands at, and where the difference went. A column nothing falls in is not drawn. */
export function MovesTable({ rows, more }: { rows: readonly Row[]; more?: { heading: string; of: (row: Row) => ReactNode } }) {
  const went = ([["Revaluation surplus", (r) => r.surplus_paise], ["Profit and loss", (r) => r.gain_paise - r.loss_paise], ["Retained earnings", (r) => r.earnings_paise]] as
    [string, (r: Row) => number][]).filter(([, of]) => rows.some((r) => of(r) !== 0));
  return (
    <div className="overflow-x-auto rounded-lg border border-ps-border">
      <table className="w-full text-xs">
        <thead><tr className="bg-ps-bg text-ps-label">
          <th scope="col" className="px-3 py-2 text-left font-semibold">Asset</th>
          <th scope="col" className="px-3 py-2 text-right font-semibold">Stood at</th>
          <th scope="col" className="px-3 py-2 text-right font-semibold">Stands at</th>
          {went.map(([heading]) => <th key={heading} scope="col" className="px-3 py-2 text-right font-semibold">{heading}</th>)}
          {more && <th scope="col" className="px-3 py-2 text-right font-semibold">{more.heading}</th>}
        </tr></thead>
        <tbody className="divide-y divide-ps-border">
          {rows.map((r) => (
            <tr key={r.asset_id}>
              <th scope="row" className="px-3 py-2 text-left font-normal text-ps-ink">{r.asset_code ? `${r.asset_code}, ` : ""}{r.asset_name}</th>
              <td className="px-3 py-2 text-right font-mono text-ps-label">{formatPaise(r.stood_at_paise)}</td>
              <td className="px-3 py-2 text-right font-mono font-semibold text-ps-ink">{formatPaise(r.stands_at_paise)}</td>
              {went.map(([heading, of]) => <td key={heading} className="px-3 py-2 text-right font-mono text-ps-ink">{signed(of(r))}</td>)}
              {more && <td className="px-3 py-2 text-right font-mono text-ps-label">{more.of(r)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function LedgerEntry({ legs }: { legs: readonly LedgerLeg[] }) {
  if (legs.length === 0) return null;
  return (
    <div className="overflow-x-auto rounded-lg border border-ps-border">
      <table className="w-full text-xs">
        <caption className="px-3 py-2 text-left text-xs font-semibold text-ps-ink">The entry it posts</caption>
        <thead><tr className="bg-ps-bg text-ps-label">
          <th scope="col" className="px-3 py-2 text-left font-semibold">Ledger</th>
          <th scope="col" className="px-3 py-2 text-right font-semibold">Debit</th>
          <th scope="col" className="px-3 py-2 text-right font-semibold">Credit</th>
        </tr></thead>
        <tbody className="divide-y divide-ps-border">
          {legs.map((l) => (
            <tr key={`${l.account_id}:${l.debit_paise > 0}`}>
              <td className="px-3 py-2 text-ps-ink">{l.account_name}</td>
              <td className="px-3 py-2 text-right font-mono text-ps-ink">{l.debit_paise ? formatPaise(l.debit_paise) : ""}</td>
              <td className="px-3 py-2 text-right font-mono text-ps-ink">{l.credit_paise ? formatPaise(l.credit_paise) : ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ValueChangePreviewPanel({ shown }: { shown: ValueChangePreview }) {
  const charges = new Map(shown.assets.map((a) => [a.asset_id, a]));
  const charged = shown.assets.some((a) => a.first_month);
  const notes = [...shown.notes, ...shown.assets.flatMap((a) => a.notes.map((n) => (shown.assets.length > 1 ? `${a.asset_code ?? a.asset_name}: ${n}` : n)))];
  return (
    <section aria-label="What it does" className="space-y-3">
      <MovesTable rows={shown.assets} more={charged && shown.charges_from ? {
        heading: `Charge for ${formatMonthYear(shown.charges_from)}`,
        of: (r) => { const a = charges.get(r.asset_id); return a?.month_charge_paise == null ? "—" : `${formatPaise(a.month_charge_before_paise ?? 0)} → ${formatPaise(a.month_charge_paise)}`; },
      } : undefined} />
      <LedgerEntry legs={shown.entry} />
      {notes.length > 0 && <ul className="list-disc space-y-1 pl-5 text-xs text-ps-label">{notes.map((n) => <li key={n}>{n}</li>)}</ul>}
    </section>
  );
}
