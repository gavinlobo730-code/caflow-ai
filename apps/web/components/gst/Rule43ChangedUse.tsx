"use client";

/**
 * The capital goods that came into common use in the period (CGST Rule 43(1)(c), first proviso; POST-B-111): the credit each claims and Tie, the part of it given back.
 * Every figure is the server's. Tie has a button of its own because it turns on no turnover, so it stands where Te could not be worked out.
 */
import type { Rule43Working } from "@/lib/data/gst";
import { formatPaise } from "@/lib/money/format";
import { formatDate } from "@/lib/dates/format";

const sum = (h: { igst: number; cgst: number; sgst: number }) => h.igst + h.cgst + h.sgst;

export function Rule43ChangedUse({ working, onPrepare }: {
  working: Rule43Working;
  /** Opens the reversal entry with Tie; absent for a reader who may not post. */
  onPrepare?: (heads: { igst_paise: number; cgst_paise: number; sgst_paise: number }) => void;
}) {
  const came = working.came_into_common_use ?? [];
  const tie = working.tie_paise;
  if (came.length === 0 || !tie) return null;
  return (
    <div className="px-5 py-3 border-t border-state-attention-border bg-white/70" aria-label="Capital goods that came into common use">
      <p className="text-xs font-semibold text-ps-body mb-1.5">Came into common use this period: {formatPaise(sum(tie))} to give back (Tie)</p>
      <ul className="space-y-1.5">
        {came.map((c) => (
          <li key={c.asset_id} className="text-xs text-ps-body">
            {c.asset_name}, from {formatDate(c.changed_on)}: claims {formatPaise(sum(c.credit_paise))} of credit and gives back {formatPaise(sum(c.tie_paise))}, five percentage points for each of{" "}
            {c.quarters} quarter{c.quarters === 1 ? "" : "s"} or part of one since its invoice.
          </li>
        ))}
      </ul>
      <p className="text-2xs text-ps-label mt-1.5">Tie by head: IGST {formatPaise(tie.igst)}, CGST {formatPaise(tie.cgst)}, SGST {formatPaise(tie.sgst)}.</p>
      {onPrepare && (
        <button type="button" className="mt-1.5 text-xs underline text-link" onClick={() => onPrepare({ igst_paise: tie.igst, cgst_paise: tie.cgst, sgst_paise: tie.sgst })}>
          Prepare the reversal of Tie
        </button>
      )}
    </div>
  );
}
