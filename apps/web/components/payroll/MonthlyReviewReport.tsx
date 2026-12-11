"use client";

import { useState } from "react";
import { istToday } from "@/lib/dateMath";
import { MonthlyReview } from "@/components/payroll/MonthlyReview";

/** One client's monthly payroll review, for Reports: what changed against the month before, the cost by department and
 *  the bank advice, for a month the CA picks (the firm's Payroll reports pick a run instead). Everything is the server's,
 *  read by MonthlyReview; nothing here writes. */
export default function MonthlyReviewReport({ clientId }: { clientId: string }) {
  const now = istToday();
  const [month, setMonth] = useState(`${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`);
  return (
    <div className="space-y-4">
      <label className="flex items-center gap-2 text-xs text-ps-label">
        Payroll month
        <input aria-label="Payroll month" type="month" value={month} onChange={(e) => setMonth(e.target.value)}
          className="border border-ps-border rounded-lg px-3 py-1.5 text-sm text-ps-ink outline-none focus:border-brand" />
      </label>
      {month && <MonthlyReview clientId={clientId} month={month} />}
    </div>
  );
}
