"use client";

import { DateInput, type DateFieldState } from "@/components/ui/date-input";
import { Input } from "@/components/ui/field";

/**
 * The exchange rate a foreign bill's TDS is worked at, and its day (POST-A-859): drawn on the purchase bill editor only where the server's TDS preview says the
 * supplier is outside India, or the bill already records one, and on the payment form for a payment made before its bill (POST-B-136). What the law names and what was used are the preview's own sentence, beside the tax.
 */
export function TdsRateFields({ currency, billDate, rate, day, locked, onRate, onDay, onDayState, noun = "bill" }: {
  currency: string;
  billDate: string;
  rate: string;
  day: string;
  locked: boolean;
  onRate: (value: string) => void;
  onDay: (value: string) => void;
  onDayState: (state: DateFieldState) => void;
  /** What carries the rate: `billDate` is this document's own day. */
  noun?: "bill" | "payment";
}) {
  return (
    <div className="col-span-2 max-sm:col-span-1">
      <div className="grid grid-cols-2 max-sm:grid-cols-1 gap-3">
        <div>
          <label htmlFor="pb-tds-rate" className="block text-xs font-medium text-ps-label mb-1">Exchange rate for the TDS</label>
          <Input id="pb-tds-rate" type="number" min="0" step="0.0001" value={rate} onChange={(e) => onRate(e.target.value)} disabled={locked}
            placeholder={`1 ${currency} = ? INR`} size="sm" className="text-right font-mono" />
        </div>
        <div>
          <label htmlFor="pb-tds-rate-day" className="block text-xs font-medium text-ps-label mb-1">Day of that rate</label>
          <DateInput id="pb-tds-rate-day" value={day} onChange={onDay} onStateChange={onDayState} notAfter={billDate} anchor={day || billDate} disabled={locked}
            size="sm" />
        </div>
      </div>
      <p className="mt-1 text-3xs text-ps-hint">{locked ? "Frozen once received." : `Leave both blank to work the TDS at the ${noun}'s own rate. The books keep the ${noun}'s rate either way.`}</p>
    </div>
  );
}
