"use client";

import { arrayOrEmpty } from "@/lib/api/shape";
import type { ForeignTaxCreditResult } from "@/lib/data/income-tax";
import { formatPaise } from "@/lib/money/format";
import { Button } from "@/components/ui/button";
import { GapList } from "@/components/ui/callout";

/** The server's working of the credit: each income, the two schedules as the return takes them, and the statement that has to be furnished. */
export function ForeignTaxCreditAnswer({ result, onUse }: { result: ForeignTaxCreditResult; onUse: (withTreatyPaise: number, withoutTreatyPaise: number) => void }) {
  const incomes = arrayOrEmpty<ForeignTaxCreditResult["incomes"][number]>(result.incomes);
  const fsi = arrayOrEmpty<ForeignTaxCreditResult["schedule_fsi"][number]>(result.schedule_fsi);
  const tr = arrayOrEmpty<ForeignTaxCreditResult["schedule_tr"][number]>(result.schedule_tr);
  return (
    <div className="space-y-3">
      {incomes.map(x => (
        <div key={x.key} className="bg-ps-bg rounded-lg p-3 text-xs space-y-1">
          <div className="flex justify-between gap-2"><strong>{x.name}, {x.country}</strong><span>{formatPaise(x.credit_paise)}</span></div>
          <p className="text-3xs text-ps-label">
            Tax paid there {formatPaise(x.tax_paid_paise)} · counted {formatPaise(x.tax_counted_paise)} · tax payable here {formatPaise(x.indian_tax_paise)}
          </p>
          {arrayOrEmpty<string>(x.workings).map((w, i) => <p key={i} className="text-3xs text-ps-hint">{w}</p>)}
        </div>
      ))}
      {incomes.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-ps-border pt-2">
          <p className="text-xs font-semibold">Credit for tax paid abroad: {formatPaise(result.credit_paise)}</p>
          <Button variant="secondary" size="sm" type="button" onClick={() => onUse(result.relief_with_treaty_paise, result.relief_without_treaty_paise)}>
            Use this credit in the computation
          </Button>
        </div>
      )}
      {fsi.length > 0 && (
        <div className="space-y-2">
          <p className="text-2xs font-semibold text-ps-body">Schedule FSI, in whole rupees</p>
          <div className="overflow-x-auto">
            <table className="w-full text-2xs">
              <thead className="bg-ps-bg text-ps-label">
                <tr>{["Country and head", "Income (b)", "Tax paid outside India (c)", "Tax payable in India (d)", "Relief (e)", "Article (f)"].map((h, i) => (
                  <th key={h} className={`px-2 py-1.5 font-medium ${i === 0 || i === 5 ? "text-left" : "text-right"}`}>{h}</th>))}</tr>
              </thead>
              <tbody>
                {fsi.flatMap(c => [...arrayOrEmpty<typeof c.lines[number]>(c.lines).map(l => ({ ...l, name: `${c.country}: ${l.label}`, sum: false })),
                  { ...c.total, name: `${c.country}: total`, article: "", sum: true }].map(l => (
                  <tr key={`${c.country_code}-${l.name}`} className={`border-t border-ps-border ${l.sum ? "font-semibold" : ""}`}>
                    <td className="px-2 py-1.5">{l.name}</td>
                    {[l.income, l.tax_outside, l.tax_in_india, l.relief].map((v, i) => <td key={i} className="px-2 py-1.5 text-right font-mono">{v.toLocaleString("en-IN")}</td>)}
                    <td className="px-2 py-1.5">{l.article || "—"}</td>
                  </tr>
                )))}
              </tbody>
            </table>
          </div>
          <p className="text-2xs font-semibold text-ps-body">Schedule TR, in whole rupees</p>
          <div className="overflow-x-auto">
            <table className="w-full text-2xs">
              <thead className="bg-ps-bg text-ps-label">
                <tr>{["Country code", "Country", "Taxpayer number", "Tax paid outside India", "Relief", "Claimed under"].map((h, i) => (
                  <th key={h} className={`px-2 py-1.5 font-medium ${i === 3 || i === 4 ? "text-right" : "text-left"}`}>{h}</th>))}</tr>
              </thead>
              <tbody>
                {tr.map(r => (
                  <tr key={r.country_code} className="border-t border-ps-border">
                    <td className="px-2 py-1.5">{r.country_code}</td><td className="px-2 py-1.5">{r.country}</td><td className="px-2 py-1.5">{r.tax_id || "—"}</td>
                    <td className="px-2 py-1.5 text-right font-mono">{r.tax_outside.toLocaleString("en-IN")}</td><td className="px-2 py-1.5 text-right font-mono">{r.relief.toLocaleString("en-IN")}</td>
                    <td className="px-2 py-1.5">{r.relief_under}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {result.refund && <p className="text-2xs text-ps-body">Schedule TR item 4: {formatPaise(result.refund.amount_paise)} of foreign tax was returned, credited here in {result.refund.said}.</p>}
      <GapList gaps={arrayOrEmpty<string>(result.gaps)} title="What could not be established" />
      <GapList gaps={arrayOrEmpty<string>(result.statement?.says)} tone="note" title={result.statement ? `${result.statement.form}, before the credit is allowed` : undefined} />
      <GapList gaps={arrayOrEmpty<string>(result.caveats)} tone="note" />
    </div>
  );
}
