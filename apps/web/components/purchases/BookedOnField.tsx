"use client";

import { DateInput, type DateFieldState } from "@/components/ui/date-input";

/**
 * The day a bill enters the books, where it is not the bill's own (POST-A-964). Empty is the ordinary case. A bill whose month's GSTR-3B is filed cannot
 * go in on its own day, so it goes in on a later one and keeps its supplier's date; the server checks both.
 */
export function BookedOnField({ value, billDate, locked, onChange, onState }: {
  value: string;
  billDate: string;
  locked: boolean;
  onChange: (value: string) => void;
  onState: (state: DateFieldState) => void;
}) {
  return (
    <div>
      <label htmlFor="bill-booked-on" className="block text-xs font-medium text-ps-label mb-1">Date in our books</label>
      <DateInput id="bill-booked-on" value={value} onChange={onChange} onStateChange={onState} disabled={locked} notBefore={billDate} anchor={value || billDate}
        className="w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand disabled:bg-ps-bg disabled:text-ps-hint" />
      <p className="mt-1 text-3xs text-ps-hint">
        {locked ? "Frozen once received." : "Leave empty to use the bill date. For a bill that came after its month's GSTR-3B was filed, give a day in the month you are booking it."}
      </p>
    </div>
  );
}
