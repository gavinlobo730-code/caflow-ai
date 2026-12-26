import type { DepositDueWorksheet } from "@/lib/data/tds";
import { formatPaise } from "@/lib/services/formatting";

/** The month's payable tax in the groups that may share a challan (POST-A-904). The server decides the groups and says why. */
export function ChallansToPay({ sheet }: { sheet: DepositDueWorksheet }) {
  const groups = sheet.challan_groups ?? [];
  const unplaced = sheet.not_placed_on_a_challan;
  if (groups.length === 0 && !unplaced) return null;
  return (
    <div className="mx-5 my-4">
      <h3 className="text-xs font-semibold text-ps-ink">Challans to pay</h3>
      {sheet.challan_note && <p className="text-2xs text-ps-label mt-0.5">{sheet.challan_note}</p>}
      {groups.length > 0 && (
        <div className="overflow-x-auto mt-2 border border-ps-border rounded-lg">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-ps-border bg-ps-bg text-left text-ps-label">
                <th className="px-3 py-2 font-medium">Payees</th>
                <th className="px-3 py-2 font-medium">Major head</th>
                <th className="px-3 py-2 font-medium">Sections</th>
                <th className="px-3 py-2 font-medium text-right">Tax</th>
                <th className="px-3 py-2 font-medium text-right">Interest</th>
                <th className="px-3 py-2 font-medium text-right">Payable now</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {groups.map(g => (
                <tr key={`${g.residence}-${g.payee_kind}`} className="align-top">
                  <td className="px-3 py-2 text-ps-ink">{g.label}</td>
                  <td className="px-3 py-2 font-mono text-ps-label">{g.major_head}</td>
                  <td className="px-3 py-2 text-ps-label">
                    {g.sections.map(s => <div key={s.section}><span className="font-mono text-brand">{s.section}</span> {formatPaise(s.payable_paise)}</div>)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-ps-ink">{formatPaise(g.outstanding_paise)}</td>
                  <td className="px-3 py-2 text-right tabular-nums text-ps-ink">{formatPaise(g.interest_paise)}</td>
                  <td className="px-3 py-2 text-right tabular-nums font-semibold text-ps-ink">{formatPaise(g.payable_paise)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {unplaced && (
        <p className="mt-2 text-xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2">
          {unplaced.message} {formatPaise(unplaced.payable_paise)}: {unplaced.payees.join(", ")}.
        </p>
      )}
    </div>
  );
}
