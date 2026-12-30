"use client";

import { formatPaise } from "@/lib/money/format";
import { formatMoney } from "@/lib/services/formatting";

/**
 * A document in a foreign currency, on its own page (POST-A-585). Its lines and its `txn_…` figures are in that currency; everything else on the page is in rupees at the
 * rate frozen on it. Nothing here works a figure out: each is the server's own.
 */
export interface InItsOwnCurrency {
  txn_currency?: string | null;
  /** How many decimals the currency has; null where the currency list does not hold it, and absent until the server has said. */
  minor_unit?: number | null;
  exchange_rate?: string | number | null;
  txn_taxable?: number | null;
  txn_total_gst?: number | null;
  txn_total?: number | null;
}

export const isAbroad = (d: InItsOwnCurrency | null | undefined): boolean => (d?.txn_currency || "INR") !== "INR";

/** An amount as the document bills it: in its own currency, which is what its lines are in. Each of the two is written by the one module that writes it. */
export function asBilled(d: InItsOwnCurrency, minor: number): string {
  return isAbroad(d) ? formatMoney(minor, d.txn_currency || "INR", d.minor_unit ?? null) : formatPaise(minor);
}

function Line({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-start justify-between gap-3 text-xs">
      <span className="text-ps-hint">{label}</span>
      <span className="text-right text-ps-body font-mono">{value}</span>
    </div>
  );
}

/** The document in its own currency, above the rupee figures. Nothing is drawn for one in rupees. `rest` is what a page adds of its own, and `note` where to do
 *  what this page does not. */
export function OwnCurrencyFigures({ d, what, rest = [], note }: {
  d: InItsOwnCurrency; what: string; rest?: { label: string; value: string }[]; note?: string;
}) {
  if (!isAbroad(d)) return null;
  const all = [
    { label: "Taxable value", value: asBilled(d, d.txn_taxable ?? 0) },
    ...(d.txn_total_gst ? [{ label: "GST", value: asBilled(d, d.txn_total_gst) }] : []),
    { label: "Total", value: asBilled(d, d.txn_total ?? 0) },
    { label: `Rupees to 1 ${d.txn_currency}`, value: String(Number(d.exchange_rate ?? 0)) },
    ...rest,
  ];
  return (
    <section className="space-y-1.5" aria-label={`${what} in ${d.txn_currency}`}>
      <h4 className="text-xs font-semibold text-ps-body">In {d.txn_currency}, the currency it is in</h4>
      {all.map((l) => <Line key={l.label} {...l} />)}
      {note && <p className="text-3xs text-ps-hint">{note}</p>}
    </section>
  );
}
