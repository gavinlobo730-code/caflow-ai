"use client";

/**
 * Bills brought over from the client's old system, and what an earlier return disallowed on them under §43B(h) (POST-B-124).
 *
 * The disallowance was made in a return prepared elsewhere, so nothing in these books can show it; the CA states the amount once, on the bill.
 * What comes back in the year shown, what came back before and what is left are the server's figures. An empty box is "not said", which is not
 * 0: the working names every bill that has not said.
 */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { api, type CarriedOver43BHBill } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate } from "@/lib/dates/format";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { formatPaise } from "@/lib/services/formatting";

export default function CarriedOver43bh({ clientId, financialYear, bills, onChanged }: {
  clientId: string;
  financialYear: string;
  bills: CarriedOver43BHBill[];
  onChanged: () => Promise<void>;
}) {
  if (bills.length === 0) return null;
  return (
    <section className="bg-white border border-ps-border rounded-xl shadow-sm" aria-label="Bills carried over">
      <div className="px-5 py-4 border-b border-ps-border">
        <h3 className="text-sm font-semibold text-ps-ink">Bills carried over from the old system</h3>
        <p className="text-xs text-ps-label mt-0.5">
          Enter how much of each bill&apos;s deduction the return for its own year disallowed under §43B(h), or 0 where nothing was. It comes back in the
          year the bill is paid, in proportion to what is paid.
        </p>
      </div>
      <ul className="divide-y divide-ps-border">
        {bills.map((b) => <CarriedOverRow key={`${b.bill_id}:${b.disallowed_paise}`} clientId={clientId} financialYear={financialYear} bill={b} onChanged={onChanged} />)}
      </ul>
    </section>
  );
}

function CarriedOverRow({ clientId, financialYear, bill, onChanged }: {
  clientId: string; financialYear: string; bill: CarriedOver43BHBill; onChanged: () => Promise<void>;
}) {
  const mayWrite = usePermissions().can("income_tax", "write");
  const held = bill.disallowed_paise === null ? "" : rupeeInputFromPaise(bill.disallowed_paise);
  const [amount, setAmount] = useState(held);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const save = async () => {
    const paise = amount.trim() === "" ? null : paiseFromRupeeInput(amount);
    if (amount.trim() !== "" && (paise === null || paise < 0)) { setProblem("Enter an amount in rupees, 0 for none, or leave it empty."); return; }
    setBusy(true); setProblem(null);
    try {
      const res = await api.incomeTax.stateEarlierDisallowance({ client_id: clientId, bill_id: bill.bill_id, disallowed_paise: paise });
      if (!res.success) throw new Error(res.error ?? "It was not recorded.");
      await onChanged();
    } catch (e) {
      setProblem(failureSentence(e, "It was not recorded."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <li className="px-5 py-3 flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
      <div className="min-w-0">
        <p className="text-sm font-medium text-ps-ink">{bill.vendor_name}</p>
        <p className="text-xs text-ps-label">
          {bill.bill_no ?? "No number"}, {formatDate(bill.bill_date)} (FY {bill.bill_financial_year}), {formatPaise(bill.total_paise)} owed when brought over
        </p>
        {bill.disallowed_paise !== null && bill.disallowed_paise > 0 && (
          <p className="text-xs text-ps-label mt-0.5">
            <strong className="text-ps-ink">{formatPaise(bill.allowed_this_year_paise ?? 0)}</strong> allowed in FY {financialYear}
            {bill.allowed_before_paise ? `, ${formatPaise(bill.allowed_before_paise)} before` : ""}, {formatPaise(bill.left_paise ?? 0)} still disallowed
          </p>
        )}
        {problem && <p role="alert" className="text-xs text-state-problem mt-1">{problem}</p>}
      </div>
      {mayWrite ? (
        <div className="flex items-end gap-2">
          <label className="text-2xs text-ps-label">
            Disallowed in FY {bill.bill_financial_year} (₹)
            <input inputMode="decimal" value={amount} placeholder="Not said" onChange={(e) => setAmount(e.target.value)}
              className="mt-0.5 block w-32 border border-ps-border rounded-lg px-2 py-1.5 text-sm tabular-nums outline-none focus:border-brand" />
          </label>
          <Button variant="outline" size="sm" type="button" onClick={save} disabled={busy || amount.trim() === held}>{busy ? "Saving…" : "Save"}</Button>
        </div>
      ) : (
        <p className="text-xs text-ps-label">{bill.disallowed_paise === null ? "Not said" : formatPaise(bill.disallowed_paise)}</p>
      )}
    </li>
  );
}
