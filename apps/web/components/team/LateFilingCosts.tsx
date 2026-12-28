"use client";

/**
 * What the late filings on a member's clients cost (POST-B-344, its last measure): one line a filing, with the fee and the interest the law charges for the delay.
 * The server works every figure and says why where it has none; that is shown as a dash with the reason, never as nothing owed.
 */
import type { LateFiling } from "@/lib/api";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import { Modal } from "@/components/ui/modal";

export interface MemberLateCost { late: number; with_a_figure: number; fee_paise: number; interest_paise: number; total_paise: number }

/** The one line under a member's count: what those with a figure cost, and how many have none. */
export function lateCostSummary(cost: MemberLateCost | undefined): string {
  if (!cost) return "";
  const without = cost.late - cost.with_a_figure;
  if (!cost.with_a_figure) return "what they cost is not known";
  return `${formatPaise(cost.total_paise)} in fee and interest${without ? `; ${without} without a figure` : ""}`;
}

export function LateFilingCostsDialog({ memberName, memberId, filings, cost, onClose }: {
  memberName: string; memberId: string; filings: LateFiling[]; cost: MemberLateCost | undefined; onClose: () => void;
}) {
  const mine = filings.filter((f) => f.members.includes(memberId));
  return (
    <Modal title={`Late filings on ${memberName}'s clients`} maxWidthClass="max-w-4xl" onClose={onClose}>
      <div className="space-y-3">
        <p className="text-xs text-ps-body">
          What the law charges for each delay, worked from the return as it was saved here. It is not what the client paid. A client two members carry counts
          for both.
        </p>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-ps-border bg-ps-bg text-left text-ps-label">
                <th className="py-1.5 pl-2 pr-3 font-medium">Client</th>
                <th className="py-1.5 pr-3 font-medium">Filing</th>
                <th className="py-1.5 pr-3 font-medium">Due and filed</th>
                <th className="py-1.5 pr-3 text-right font-medium">Fee</th>
                <th className="py-1.5 text-right font-medium">Interest</th>
              </tr>
            </thead>
            <tbody>
              {mine.map((f) => (
                <tr key={f.id} className="border-b border-ps-border/60 align-top">
                  <td className="py-1.5 pl-2 pr-3 text-ps-ink">{f.client_name}</td>
                  <td className="py-1.5 pr-3 text-ps-body">
                    {f.what}
                    {(f.cost.why || f.cost.basis) && <span className="block text-3xs text-ps-hint">{[f.cost.basis, f.cost.why].filter(Boolean).join(" ")}</span>}
                  </td>
                  <td className="py-1.5 pr-3 text-ps-body whitespace-nowrap">
                    {formatDate(f.due_date)}, filed {formatDate(f.filed_date)}
                    <span className="block text-3xs text-ps-hint">{f.days_late === 1 ? "1 day late" : `${f.days_late} days late`}</span>
                  </td>
                  <td className="py-1.5 pr-3 text-right tabular-nums text-ps-ink">{f.cost.fee_paise === null ? "—" : formatPaise(f.cost.fee_paise)}</td>
                  <td className="py-1.5 text-right tabular-nums text-ps-ink">{f.cost.interest_paise === null ? "—" : formatPaise(f.cost.interest_paise)}</td>
                </tr>
              ))}
              {cost && cost.with_a_figure > 0 && (
                <tr className="font-semibold text-ps-ink">
                  <td className="py-1.5 pl-2" colSpan={3}>Total of those with a figure ({cost.with_a_figure} of {cost.late})</td>
                  <td className="py-1.5 pr-3 text-right tabular-nums">{formatPaise(cost.fee_paise)}</td>
                  <td className="py-1.5 text-right tabular-nums">{formatPaise(cost.interest_paise)}</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </Modal>
  );
}
