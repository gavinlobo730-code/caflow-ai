"use client";

/** The three terms a deposit's maturity amount turns on, asked off its receipt, and what they give, worked out by the server (POST-A-266). Shown
 *  while the receipt's own amount is not typed. Nothing is picked beforehand, because nothing here knows how a bank compounds. */

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { termsToSend } from "@/lib/loans/fdMaturity";
import { formatPaise } from "@/lib/money/format";
import { Callout } from "@/components/ui/callout";

export interface DepositTermsForm {
  interest_terms: string;
  compounding_months: string;
  days_left_terms: string;
}

const selectCls = "w-full border border-ps-border rounded-lg px-3 py-2 text-sm text-ps-ink focus:outline-none focus:ring-2 focus:ring-brand bg-white";
const DAYS: Array<[string, string]> = [
  ["simple_365", "Simple interest, on a 365-day year"],
  ["simple_actual", "Simple interest, on the actual days of the year (366 in a leap year)"],
];

function Pick({ id, label, value, onChange, children }: { id: string; label: string; value: string; onChange: (v: string) => void; children: React.ReactNode }) {
  return (
    <div>
      <label htmlFor={id} className="block text-xs font-medium text-ps-label mb-1">{label}</label>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)} className={selectCls}>{children}</select>
    </div>
  );
}

export function DepositTerms({ form, onChange, principalPaise, rateBps, startDate, maturityDate }: {
  form: DepositTermsForm; onChange: (part: Partial<DepositTermsForm>) => void;
  principalPaise: number | null; rateBps: number | null; startDate: string; maturityDate: string;
}) {
  const [answer, setAnswer] = useState<{ paise: number; worked: string } | null>(null);
  const [needed, setNeeded] = useState<string | null>(null);
  const { interest_terms, compounding_months, days_left_terms } = termsToSend(form);
  const ready = principalPaise !== null && principalPaise > 0 && rateBps !== null && rateBps > 0 && !!startDate && !!maturityDate && maturityDate > startDate
    && interest_terms !== null && (interest_terms !== "compounded" || compounding_months !== null)
    && (interest_terms !== "at_maturity" || days_left_terms !== null);

  useEffect(() => {
    setAnswer(null);
    setNeeded(null);
    if (!ready || principalPaise === null || rateBps === null || interest_terms === null) return;
    let live = true;
    // Asked once the typing pauses; an answer to what was typed before is dropped.
    const timer = setTimeout(() => {
      api.loansAndDeposits.depositMaturity({ principal_paise: principalPaise, annual_rate_bps: rateBps, start_date: startDate, maturity_date: maturityDate,
        interest_terms, compounding_months, days_left_terms })
        .then((r) => {
          if (!live) return;
          if (r.success && typeof r.data?.maturity_amount_paise === "number") setAnswer({ paise: r.data.maturity_amount_paise, worked: r.data.worked });
          else setNeeded(r.error || "The maturity amount did not come back.");
        })
        .catch((e) => { if (live) setNeeded(failureSentence(e, "The maturity amount could not be worked out. Please try again.", "read")); });
    }, 300);
    return () => { live = false; clearTimeout(timer); };
  }, [ready, principalPaise, rateBps, startDate, maturityDate, interest_terms, compounding_months, days_left_terms]);

  return (
    <div className="space-y-3">
      <p className="text-xs text-ps-label">The receipt shows no maturity amount? Give its terms and the amount is worked out from them. Leave both blank and it is kept as not recorded.</p>
      <Pick id="fd-interest-terms" label="How the interest is paid" value={form.interest_terms} onChange={(v) => onChange({ interest_terms: v })}>
        <option value="">Not stated</option>
        <option value="compounded">Added to the deposit (cumulative)</option>
        <option value="paid_out">Paid out as it falls due</option>
        <option value="at_maturity">Simple interest, paid at maturity</option>
      </Pick>
      {interest_terms === "compounded" && (
        <Pick id="fd-compounding" label="How often it is added" value={form.compounding_months} onChange={(v) => onChange({ compounding_months: v })}>
          <option value="">Choose…</option>
          <option value="1">Every month</option>
          <option value="3">Every quarter</option>
          <option value="6">Every half-year</option>
          <option value="12">Every year</option>
        </Pick>
      )}
      {(interest_terms === "compounded" || interest_terms === "at_maturity") && (
        <Pick id="fd-days-left" label={interest_terms === "compounded" ? "Days left after the last whole period" : "How the days are counted"}
          value={form.days_left_terms} onChange={(v) => onChange({ days_left_terms: v })}>
          <option value="">Choose…</option>
          {DAYS.map(([value, words]) => <option key={value} value={value}>{words}</option>)}
          {interest_terms === "compounded" && <option value="none">No interest for them</option>}
        </Pick>
      )}
      <div aria-live="polite">
        {answer && (
          <div className="bg-ps-bg border border-ps-border rounded-lg px-4 py-3 text-xs space-y-1">
            <p className="text-ps-label font-semibold">Maturity amount from these terms</p>
            <p className="text-ps-ink text-sm font-bold tabular-nums">{formatPaise(answer.paise)}</p>
            <p className="text-ps-label">{answer.worked} Before any tax the bank deducts. The receipt governs: type its amount above if it differs.</p>
          </div>
        )}
        {needed && <Callout tone="note">{needed}</Callout>}
      </div>
    </div>
  );
}
