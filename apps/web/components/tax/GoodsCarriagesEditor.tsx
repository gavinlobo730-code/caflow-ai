"use client";

import { Plus } from "lucide-react";
import type { Dispatch, SetStateAction } from "react";
import { actWords } from "@/lib/incomeTax/actWords";

/** One goods carriage as typed: section 44AE charges by its weight and the months it was owned. */
export interface Carriage { weight: string; months: string }

/** The goods carriages of a section 44AE client. It collects facts and decides nothing: the rate, the limit of ten and what counts as
 *  a month are the server's. The limit is on what was owned at one time, so where more than ten are listed, because some were
 *  replaced, it asks for that number. */
export function GoodsCarriagesEditor({ financialYear, vehicles, setVehicles, mostOwned, setMostOwned }: {
  financialYear: string;
  vehicles: Carriage[];
  setVehicles: Dispatch<SetStateAction<Carriage[]>>;
  mostOwned: string;
  setMostOwned: (v: string) => void;
}) {
  const say = actWords(financialYear);
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <p className="text-2xs font-semibold text-ps-body">
          Goods carriages
          <span className="font-normal text-ps-hint">
            {" "}{say("— §44AE charges per vehicle per month")}
          </span>
        </p>
        <button type="button"
          onClick={() => setVehicles(v => [...v, { weight: "", months: "12" }])}
          className="text-2xs text-link hover:text-link-hover flex items-center gap-1">
          <Plus className="w-3 h-3" /> Add carriage
        </button>
      </div>
      {vehicles.map((v, i) => (
        <div key={i} className="grid grid-cols-12 gap-2">
          <input aria-label={`Gross vehicle weight (kg), carriage ${i + 1}`} type="text" inputMode="numeric" value={v.weight}
            placeholder="Gross vehicle weight (kg)"
            onChange={e => setVehicles(rows => rows.map((r, j) =>
              j === i ? { ...r, weight: e.target.value } : r))}
            className="col-span-6 text-xs px-2 py-1.5 border border-ps-border rounded-lg" />
          <input aria-label={`Months owned in the year, carriage ${i + 1}`} type="text" inputMode="numeric" value={v.months}
            placeholder="Months owned"
            onChange={e => setVehicles(rows => rows.map((r, j) =>
              j === i ? { ...r, months: e.target.value } : r))}
            className="col-span-5 text-xs px-2 py-1.5 border border-ps-border rounded-lg" />
          <button type="button" aria-label="Remove carriage"
            onClick={() => setVehicles(rows => rows.filter((_, j) => j !== i))}
            className="col-span-1 text-2xs text-ps-hint hover:text-state-problem">
            ×
          </button>
        </div>
      ))}
      {vehicles.length > 10 && (
        <div>
          <label className="text-3xs text-ps-label mb-1 block">Most carriages owned together at any point in the year</label>
          <input aria-label="Most carriages owned together at any point in the year" type="text" inputMode="numeric" value={mostOwned}
            onChange={e => setMostOwned(e.target.value)}
            className="w-full text-xs px-2 py-1.5 border border-ps-border rounded-lg" />
        </div>
      )}
      <p className="text-3xs text-ps-hint">
        A part of a month counts as a whole one. Over 12,000 kg is
        charged per tonne of gross weight; at or under, a flat rate.
      </p>
    </div>
  );
}
