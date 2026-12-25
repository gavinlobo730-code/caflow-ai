/**
 * A composition dealer's outward supplies as CMP-08's Table 3 and GSTR-4's Table 5 have them from 1 November 2026 (Notification
 * 05/2026-Central Tax, paras 27 and 50; POST-A-748, POST-C-049): split by value into goods and services, with the e-commerce row said to
 * be unread. The figures and the sentences are the server's.
 */
import { formatPaise } from "@/lib/money/format";
import type { CompositionOutwardRowsData } from "@/lib/api";

export function CompositionOutwardRows({ rows, row }: { rows: CompositionOutwardRowsData; row: string }) {
  return (
    <div className="border border-ps-border rounded-lg p-3 space-y-1.5" aria-label="Outward rows from 1 November 2026">
      <p className="text-2xs font-semibold text-ps-body">{row} as the form has it from 1 November 2026</p>
      <div className="ps-table-scroll">
        <table className="w-full text-2xs">
          <tbody>
            <tr><td className="py-1 pr-3 text-ps-body">1. Outward supplies of goods (incl. exempt)</td>
              <td className="py-1 text-right font-mono">{formatPaise(rows.goods_paise)}</td></tr>
            <tr><td className="py-1 pr-3 text-ps-body">1(a). Outward supplies of services (incl. exempt), not through an operator under s.9(5)</td>
              <td className="py-1 text-right font-mono">{formatPaise(rows.services_paise)}</td></tr>
            <tr><td className="py-1 pr-3 text-ps-body">1(b). Services through an e-commerce operator who pays the tax under s.9(5)</td>
              <td className="py-1 text-right font-mono">
                {rows.services_through_an_operator_paise === null ? "not read" : formatPaise(rows.services_through_an_operator_paise)}
              </td></tr>
            {rows.unclassified_paise !== 0 && (
              <tr><td className="py-1 pr-3 text-state-attention">Not told goods or services</td>
                <td className="py-1 text-right font-mono text-state-attention">{formatPaise(rows.unclassified_paise)}</td></tr>
            )}
          </tbody>
        </table>
      </div>
      {rows.notes.map((n, i) => <p key={i} className="text-2xs text-ps-label">{n}</p>)}
    </div>
  );
}
