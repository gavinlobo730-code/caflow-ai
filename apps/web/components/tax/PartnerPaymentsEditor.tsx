"use client";

import { Plus } from "lucide-react";
import type { Dispatch, SetStateAction } from "react";
import { NEW_PARTNER, type PartnerRow } from "@/lib/tax/partnerPayments";
import { actWords } from "@/lib/incomeTax/actWords";

const BOX = "text-xs px-2 py-1.5 border border-ps-border rounded-lg";

/** The salary and interest a firm paid its partners, for a goods-carriage client (the proviso to section 44AE(3)). It collects facts:
 *  what section 40(b) lets the firm deduct is worked out by the server, with its working. */
export function PartnerPaymentsEditor({ financialYear, rows, setRows, bookProfit, setBookProfit }: {
  financialYear: string;
  rows: PartnerRow[];
  setRows: Dispatch<SetStateAction<PartnerRow[]>>;
  bookProfit: string;
  setBookProfit: (v: string) => void;
}) {
  const say = actWords(financialYear);
  const set = (i: number, change: Partial<PartnerRow>) => setRows(all => all.map((r, j) => (j === i ? { ...r, ...change } : r)));
  return (
    <div className="space-y-2 border-t border-ps-border pt-2">
      <div className="flex items-center justify-between">
        <p className="text-2xs font-semibold text-ps-body">
          Partners&apos; salary and interest
          <span className="font-normal text-ps-hint">{say(" — a firm's only, taken off within the limits of section 40(b)")}</span>
        </p>
        <button type="button" onClick={() => setRows(all => [...all, { ...NEW_PARTNER }])}
          className="text-2xs text-link hover:text-link-hover flex items-center gap-1">
          <Plus className="w-3 h-3" /> Add partner
        </button>
      </div>
      {rows.map((r, i) => (
        <div key={i} className="grid grid-cols-12 max-sm:grid-cols-1 gap-2 items-center">
          <input aria-label={`Salary for the year (₹), partner ${i + 1}`} type="text" inputMode="decimal" value={r.salary}
            placeholder="Salary (₹)" onChange={e => set(i, { salary: e.target.value })} className={`sm:col-span-3 ${BOX}`} />
          <input aria-label={`Interest for the year (₹), partner ${i + 1}`} type="text" inputMode="decimal" value={r.interest}
            placeholder="Interest (₹)" onChange={e => set(i, { interest: e.target.value })} className={`sm:col-span-3 ${BOX}`} />
          <input aria-label={`Rate of interest a year (%), partner ${i + 1}`} type="text" inputMode="decimal" value={r.rate}
            placeholder="Rate %" onChange={e => set(i, { rate: e.target.value })} className={`sm:col-span-2 ${BOX}`} />
          <label className="sm:col-span-3 flex items-center gap-1.5 text-2xs text-ps-body">
            <input type="checkbox" checked={r.working} onChange={e => set(i, { working: e.target.checked })} />
            Working partner
          </label>
          <button type="button" aria-label={`Remove partner ${i + 1}`} onClick={() => setRows(all => all.filter((_, j) => j !== i))}
            className="sm:col-span-1 text-2xs text-ps-hint hover:text-state-problem">
            ×
          </button>
        </div>
      ))}
      {rows.length > 0 && (
        <div>
          <label htmlFor="partner-book-profit" className="text-3xs text-ps-label mb-1 block">Book profit for the year (₹)</label>
          <input id="partner-book-profit" type="text" inputMode="decimal" value={bookProfit} onChange={e => setBookProfit(e.target.value)}
            className={`w-full ${BOX}`} />
          <p className="text-3xs text-ps-hint mt-1">
            The profit in the profit and loss account, worked out as the Act does, with the partners&apos; salary added back. The limit on
            their salary is a share of it, so without it no salary is taken off. Type a loss with a minus sign.
          </p>
        </div>
      )}
    </div>
  );
}
