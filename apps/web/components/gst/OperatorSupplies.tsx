"use client";

/**
 * SUPPLIES THROUGH AN E-COMMERCE OPERATOR, AS THE RETURNS SHOW THEM (POST-B-094): GSTR-3B's Table 3.1.1, and the parts of a filed GSTR-1's Tables 14 and 15
 * the books no longer agree with. The server decides which row a sale is in (`domain/gst/ecommerce_operator`); these only draw what it sent, and
 * draw nothing where it sent none.
 */
import type { GSTR3BWorking } from "@/lib/data/gst";
import { formatPaise } from "@/lib/money/format";

export function OperatorSupplies3b({ supplies }: { supplies: GSTR3BWorking["operator_3_1_1"] }) {
  const own = supplies?.as_operator;
  const through = supplies?.through_operator_paise ?? 0;
  if (!own || (!through && !Object.values(own).some((v) => v))) return null;
  return (
    <section className="bg-white border border-ps-border rounded-xl overflow-hidden shadow-sm">
      <div className="px-5 py-3 bg-ps-bg border-b border-ps-border">
        <h3 className="font-semibold text-ps-ink text-sm">Table 3.1.1 — Supplies through an e-commerce operator who pays the tax</h3>
        <p className="text-xs text-ps-label mt-0.5">CGST Act Section 9(5). Nothing here is repeated in Table 3.1.</p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-ps-border bg-ps-bg text-xs text-ps-label">
              <th className="px-5 py-3 text-left font-medium">Nature of supplies</th>
              <th className="px-5 py-3 text-right font-medium">Taxable value</th>
              <th className="px-5 py-3 text-right font-medium">IGST</th>
              <th className="px-5 py-3 text-right font-medium">CGST</th>
              <th className="px-5 py-3 text-right font-medium">SGST</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ps-border">
            <tr>
              <td className="px-5 py-3 text-ps-body">(i) This client is the operator and pays the tax</td>
              {[own.taxable_value_paise, own.igst_paise, own.cgst_paise, own.sgst_paise].map((v, i) => (
                <td key={i} className="px-5 py-3 text-right font-mono text-ps-body">{formatPaise(v)}</td>
              ))}
            </tr>
            <tr>
              <td className="px-5 py-3 text-ps-body">(ii) Sold through an operator who pays the tax</td>
              <td className="px-5 py-3 text-right font-mono text-ps-body">{formatPaise(through)}</td>
              {["igst", "cgst", "sgst"].map((h) => <td key={h} className="px-5 py-3 text-right font-mono text-ps-hint">—</td>)}
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** The line of the challan for 3.1.1(i)'s tax, which no credit can pay. */
export function OperatorCashLine({ paise }: { paise: number | undefined }) {
  if (!paise || paise <= 0) return null;
  return (
    <div className="flex justify-between">
      <span className="text-ps-label">Table 3.1.1(i) — as the e-commerce operator, payable in cash</span>
      <span className="font-mono">{formatPaise(paise)}</span>
    </div>
  );
}

export function OperatorTableChanges({ changes }: { changes: { table: string; party: string; filed_paise: number; books_paise: number }[] }) {
  if (changes.length === 0) return null;
  return (
    <div className="rounded-xl border border-ps-border p-3">
      <p className="text-xs font-semibold text-ps-ink">Supplies through an e-commerce operator <span className="font-normal text-ps-hint">· {changes.length}</span></p>
      <p className="text-3xs text-ps-hint mt-0.5 max-w-[80ch]">Tables 14 and 15 list these by the other party. Their amendment tables are entered on the portal.</p>
      <div className="ps-table-scroll">
        <table className="w-full text-2xs mt-2">
          <thead>
            <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
              <th className="py-1.5 pr-2">Table</th>
              <th className="py-1.5 pr-2">Other party</th>
              <th className="py-1.5 pr-2 text-right">Value filed</th>
              <th className="py-1.5 text-right">Value in the books</th>
            </tr>
          </thead>
          <tbody>
            {changes.map((c) => (
              <tr key={`${c.table}:${c.party}`} className="border-b border-ps-border">
                <td className="py-1.5 pr-2 text-ps-ink">{c.table}</td>
                <td className="py-1.5 pr-2 font-mono">{c.party}</td>
                <td className="py-1.5 pr-2 text-right font-mono">{formatPaise(c.filed_paise)}</td>
                <td className="py-1.5 text-right font-mono">{formatPaise(c.books_paise)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
