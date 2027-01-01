"use client";

import { Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/field";
import { blankImprovement, improvementYears, type ImprovementRow } from "@/lib/income-tax/improvements";

/** The improvements made to an asset that was sold, each with its amount and the year it was made. `years` is offered from the two dates above it. */
export function GainImprovements({ rows, onChange, purchaseFY, saleFY, label = "" }: {
  rows: ImprovementRow[];
  onChange: (rows: ImprovementRow[]) => void;
  purchaseFY: string;
  saleFY: string;
  /** Said before each box's own name, where two of these forms can be told apart only by it. */
  label?: string;
}) {
  const years = improvementYears(purchaseFY, saleFY);
  const set = (key: number, patch: Partial<ImprovementRow>) => onChange(rows.map(r => (r.key === key ? { ...r, ...patch } : r)));
  return (
    <div>
      <p className="text-xs font-medium text-ps-body mb-1">Improvements — optional</p>
      <div className="space-y-2">
        {rows.map((r, i) => (
          <div key={r.key} className="flex items-center gap-2">
            <Input aria-label={`${label}Cost of improvement ${i + 1} (₹)`} type="number" min="0" value={r.cost_rs} placeholder="Cost (₹)"
              onChange={e => set(r.key, { cost_rs: e.target.value })} />
            <Select aria-label={`${label}Year of improvement ${i + 1}`} value={r.financial_year} onChange={e => set(r.key, { financial_year: e.target.value })}>
              <option value="">{years.length === 0 && !r.financial_year ? "Year: enter both dates first" : "Year not stated"}</option>
              {r.financial_year && !years.includes(r.financial_year) && <option value={r.financial_year}>FY {r.financial_year}</option>}
              {years.map(y => <option key={y} value={y}>FY {y}</option>)}
            </Select>
            <Button variant="plain" size="none" onClick={() => onChange(rows.filter(x => x.key !== r.key))} aria-label={`${label}Remove improvement ${i + 1}`}
              className="p-1.5 text-ps-hint hover:text-state-problem"><Trash2 className="w-3.5 h-3.5" /></Button>
          </div>
        ))}
      </div>
      <Button variant="outline" size="sm" className="mt-2 flex items-center gap-1" onClick={() => onChange([...rows, blankImprovement()])}>
        <Plus className="w-3.5 h-3.5" /> Add an improvement
      </Button>
      <p className="text-2xs text-ps-label mt-1">
        Each improvement is indexed from the year it was made, so give its year. Nothing spent before 1 April 2001 counts.
      </p>
    </div>
  );
}
