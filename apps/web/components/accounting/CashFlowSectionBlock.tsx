"use client";

import { formatPaise } from "@/lib/services/formatting";
import type { CFSection } from "@/lib/accounting/cashFlowMatrix";

/** One section of the single-period cash flow statement (operating, investing or
 *  financing): its lines and its net cash, each signed, because the direction of a
 *  cash flow is the point of the statement. Below laptop width an amount never
 *  wraps, so a minus sign cannot be left on a line of its own. An inflow and an outflow are money
 *  DIRECTION, so they wear the money tokens and never the ready green or the problem red. */
export default function CashFlowSectionBlock({ title, section, ofWhich }: {
  title: string; section: CFSection; /** One figure inside the total, said under it. */ ofWhich?: { label: string; paise: number };
}) {
  const pos = section.total_paise >= 0;
  return (
    <div className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
      <div className="px-5 py-3 border-b border-ps-border flex items-center justify-between bg-ps-bg">
        <h3 className="text-xs font-semibold text-ps-body">{title}</h3>
        <span className={`text-sm font-bold max-lg:whitespace-nowrap max-lg:pl-3 ${pos ? "text-money-in" : "text-money-out"}`}>{formatPaise(section.total_paise)}</span>
      </div>
      {section.lines.length === 0 ? (
        <p className="px-5 py-4 text-xs text-ps-hint">No transactions in this category</p>
      ) : (
        <table className="w-full text-xs">
          <tbody className="divide-y divide-ps-border">
            {section.lines.map((l) => (
              <tr key={l.account_id} className="hover:bg-ps-bg">
                <td className="px-5 py-2 text-ps-body">{l.account_name}</td>
                <td className={`px-5 py-2 text-right font-mono font-medium max-lg:whitespace-nowrap ${l.amount_paise >= 0 ? "text-money-in" : "text-money-out"}`}>{formatPaise(l.amount_paise)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="border-t border-ps-border bg-ps-bg">
              <td className="px-5 py-2 text-xs font-semibold text-ps-body">Net Cash</td>
              <td className={`px-5 py-2 text-right font-mono text-sm font-bold max-lg:whitespace-nowrap ${pos ? "text-money-in" : "text-money-out"}`}>{formatPaise(section.total_paise)}</td>
            </tr>
            {ofWhich && ofWhich.paise !== 0 && (
              <tr className="bg-ps-bg">
                <td className="px-5 pb-2 pl-8 text-ps-label">{ofWhich.label}</td>
                <td className={`px-5 pb-2 text-right font-mono max-lg:whitespace-nowrap ${ofWhich.paise >= 0 ? "text-money-in" : "text-money-out"}`}>{formatPaise(ofWhich.paise)}</td>
              </tr>
            )}
          </tfoot>
        </table>
      )}
    </div>
  );
}
