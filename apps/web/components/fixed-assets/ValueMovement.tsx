"use client";

/** What a revaluation or an impairment moved, class by class, and what the notes say of it (POST-B-222): under the fixed-assets movement on the note and on the register's report.
 *  Nothing at all for a client that has neither. */
import { formatPaise } from "@/lib/money/format";

export interface ValueMoved { revaluation_paise?: number; accum_on_revaluation_paise?: number; impairment_paise?: number; closing_impairment_paise?: number }

const COLUMNS: readonly [string, keyof ValueMoved][] = [
  ["Cost revalued by", "revaluation_paise"], ["Its depreciation by", "accum_on_revaluation_paise"], ["Impairment in the year", "impairment_paise"], ["Impairment to date", "closing_impairment_paise"],
];
const moved = (row: ValueMoved): boolean => COLUMNS.some(([, key]) => (row[key] ?? 0) !== 0);

export function ValueMovement({ classes, totals, disclosures }: { classes: readonly (ValueMoved & { asset_class: string })[]; totals: ValueMoved; disclosures?: readonly string[] | null }) {
  const said = disclosures ?? [];
  if (!moved(totals) && said.length === 0) return null;
  return (
    <section aria-label="Revaluation and impairment" className="space-y-2">
      {moved(totals) && (
        <div className="overflow-x-auto rounded-lg border border-ps-border bg-white">
          <table className="w-full text-2xs">
            <caption className="px-3 py-2 text-left text-xs font-semibold text-ps-ink">Revaluation and impairment <span className="font-normal text-ps-label">(counted in the closing figures above)</span></caption>
            <thead><tr className="bg-ps-bg text-ps-label">
              <th scope="col" className="px-3 py-2 text-left font-semibold">Class</th>
              {COLUMNS.map(([heading]) => <th key={heading} scope="col" className="px-2 py-2 text-right font-semibold">{heading}</th>)}
            </tr></thead>
            <tbody className="divide-y divide-ps-border">
              {classes.filter(moved).map((c) => (
                <tr key={c.asset_class}>
                  <td className="px-3 py-1.5 text-ps-ink">{c.asset_class}</td>
                  {COLUMNS.map(([, key]) => <td key={key} className="px-2 py-1.5 text-right font-mono text-ps-label">{formatPaise(c[key] ?? 0)}</td>)}
                </tr>
              ))}
              <tr className="bg-ps-bg font-semibold text-ps-ink">
                <td className="px-3 py-1.5">Total</td>
                {COLUMNS.map(([, key]) => <td key={key} className="px-2 py-1.5 text-right font-mono">{formatPaise(totals[key] ?? 0)}</td>)}
              </tr>
            </tbody>
          </table>
        </div>
      )}
      {said.length > 0 && <ul className="list-disc space-y-1 pl-5 text-xs text-ps-label">{said.map((s) => <li key={s}>{s}</li>)}</ul>}
    </section>
  );
}
