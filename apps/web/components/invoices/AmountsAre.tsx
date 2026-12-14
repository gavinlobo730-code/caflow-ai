"use client";

/**
 * The document's "Amounts are" switch and the price box a line shows while it is on "Including GST" (POST-A-587). The
 * figures are the server's (`useInclusivePrices`); these draw them and decide nothing.
 */
import type { KeyboardEvent } from "react";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import type { AmountsAre, InclusiveLineState } from "@/components/invoices/useInclusivePrices";
import { PRODUCT_NAME } from "../../lib/brand.ts";

export function AmountsAreSwitch({ id, value, onChange }: { id: string; value: AmountsAre; onChange: (v: AmountsAre) => void }) {
  return (
    <label htmlFor={id} className="flex items-center gap-1.5 text-2xs text-ps-label">
      Amounts are
      <select id={id} value={value} onChange={(e) => onChange(e.target.value as AmountsAre)} data-amounts-are=""
        className="rounded border border-ps-border bg-white px-1.5 py-1 text-2xs text-ps-ink focus:outline-none focus:ring-1 focus:ring-brand">
        <option value="excluding">Before GST</option>
        <option value="including">Including GST</option>
      </select>
    </label>
  );
}

/** One sentence under the table while the switch is on, saying what happens to what is typed. */
export function AmountsAreNote() {
  return (
    <p className="mb-2 text-3xs text-ps-hint" data-amounts-are-note="">
      Type each line&apos;s price including GST. {PRODUCT_NAME} works out the rate before GST on the server, and the document
      stores that rate and the tax separately, as it always does.
    </p>
  );
}

export function InclusivePriceCell({ lineNumber, typed, state, rateText, disabled, onType, onKeyDown }: {
  lineNumber: number;
  typed: string;
  state: InclusiveLineState | undefined;
  /** The line's rate before GST as it stands, shown so the person sees what will be stored. */
  rateText: string;
  disabled?: boolean;
  onType: (text: string) => void;
  onKeyDown?: (e: KeyboardEvent<HTMLInputElement>) => void;
}) {
  // The rate box as it stands, read by the one reader; a box it cannot read shows nothing rather than a figure.
  const rateBefore = paiseFromRupeeInput(rateText);
  return (
    <div className="min-w-0" data-inclusive-price="">
      <input type="text" inputMode="decimal" value={typed} onChange={(e) => onType(e.target.value)} onKeyDown={onKeyDown}
        disabled={disabled} placeholder="incl. GST" aria-label={`Line ${lineNumber} price including GST`}
        className="w-full min-w-0 px-2 py-1 border border-ps-border rounded focus:outline-none focus:ring-1 focus:ring-brand text-right text-xs disabled:bg-ps-bg disabled:text-ps-hint" />
      <div className="mt-0.5 text-right text-3xs leading-tight" aria-live="polite">
        {state?.pending ? (
          <span className="text-ps-hint">Working out…</span>
        ) : state?.problem ? (
          <span className="text-state-problem">{state.problem}</span>
        ) : state?.answer ? (
          <>
            <span className="text-ps-label">Before GST {formatPaise(state.answer.rate_paise)}</span>
            {!state.answer.exact && <span className="block text-state-attention">{state.answer.sentence}</span>}
          </>
        ) : rateBefore !== null && rateBefore > 0 ? (
          <span className="text-ps-hint">Before GST now {formatPaise(rateBefore)}</span>
        ) : null}
      </div>
    </div>
  );
}
