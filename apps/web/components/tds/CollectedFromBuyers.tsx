import type { DepositDueWorksheet } from "@/lib/data/tds";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/services/formatting";

/** The month's income tax collected from buyers (TCS; POST-A-590): a deposit of its own beside the TDS one, on its own challan. Every figure and sentence is the server's. */
export function CollectedFromBuyers({ sheet }: { sheet: DepositDueWorksheet | null | undefined }) {
  if (!sheet) return null;
  const { totals } = sheet;
  return (
    <section className="mx-5 my-4 rounded-lg border border-ps-border px-3 py-3 text-xs" aria-label="Tax collected from buyers (TCS)">
      <h3 className="font-semibold text-ps-ink">Tax collected from buyers (TCS)</h3>
      <p className="mt-0.5 text-2xs text-ps-label">Due {formatDate(sheet.due_date)}. {sheet.covers}</p>
      <dl className="mt-2 grid grid-cols-2 gap-x-6 gap-y-1 sm:grid-cols-5">
        {([["Collected", totals.tax_paise], ["Deposited", totals.deposited_paise], ["Still to deposit", totals.outstanding_paise], ["Interest", totals.interest_paise],
           ["Payable now", totals.payable_paise]] as const).map(([label, paise]) => (
          <div key={label}><dt className="text-ps-label">{label}</dt><dd className="font-medium tabular-nums text-ps-ink">{formatPaise(paise)}</dd></div>
        ))}
      </dl>
      {sheet.statutory_gaps.map((g) => <p key={g.kind} className="mt-2 text-state-attention">{g.message}</p>)}
    </section>
  );
}
