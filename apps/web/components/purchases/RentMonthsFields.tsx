"use client";

import { RENT_MONTH_COUNTS, rentMonthChoices } from "@/lib/purchases/rentMonths";
import { Select } from "@/components/ui/field";

/**
 * The months a rent bill is for (POST-A-723): drawn on the purchase bill editor only where the server's TDS preview says the supplier's
 * section is tested month by month (s.194-I), or the bill already records months. "" is "the bill's own month", and the count waits for a
 * month to be chosen. What is chosen is checked again by the server.
 */
export function RentMonthsFields({ billDate, recorded, from, count, locked, onFrom, onCount }: {
  billDate: string;
  recorded?: string | null;
  from: string;
  count: number;
  locked: boolean;
  onFrom: (value: string) => void;
  onCount: (value: number) => void;
}) {
  return (
    <div className="col-span-2 max-sm:col-span-1">
      <div className="grid grid-cols-2 max-sm:grid-cols-1 gap-3">
        <div>
          <label htmlFor="pb-rent-from" className="block text-xs font-medium text-ps-label mb-1">Rent for</label>
          <Select id="pb-rent-from" value={from} onChange={(e) => onFrom(e.target.value)} disabled={locked} size="sm">
            <option value="">The bill&apos;s own month</option>
            {rentMonthChoices(billDate, recorded).map((c) => (
              <option key={c.value} value={c.value}>{c.label}</option>
            ))}
          </Select>
        </div>
        <div>
          <label htmlFor="pb-rent-count" className="block text-xs font-medium text-ps-label mb-1">Months</label>
          <Select id="pb-rent-count" value={from ? count : 1} onChange={(e) => onCount(Number(e.target.value))} disabled={locked || !from}
            size="sm">
            {RENT_MONTH_COUNTS.map((n) => <option key={n} value={n}>{n === 1 ? "1 month" : `${n} months`}</option>)}
          </Select>
        </div>
      </div>
      <p className="mt-1 text-3xs text-ps-hint">
        {locked
          ? "Frozen once received."
          : "Rent TDS is tested on each month's rent to this landlord against ₹50,000 (s.194-I). A bill for several months is spread evenly over them."}
      </p>
    </div>
  );
}
