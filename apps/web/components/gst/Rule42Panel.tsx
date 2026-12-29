"use client";

/**
 * CGST RULE 42 ON THE GSTR-3B SCREEN (POST-B-093): the common credit on inputs and input services attributable to exempt supplies
 * (D1) and to non-business use (D2), worked out head by head by the server from the T to T4 the CA declares and the period's exempt
 * and total turnover from the books. The figures typed are amounts of input tax for the period; nothing here is computed in the
 * browser, posted or filed here: "Prepare the reversal" opens the entry, and it reaches Table 4(B)(1) when the CA posts it (POST-B-101).
 */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { formatPaise } from "@/lib/money/format";
import { computeRule42TrueUp, computeRule42Working, type Rule42HeadInput, type Rule42TrueUp, type Rule42Working } from "@/lib/data/gst";
import { DateInput } from "@/components/ui/date-input";
import { Input } from "@/components/ui/field";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { financialYearOfMonth } from "@/lib/dates/periods";
import { formatDate } from "@/lib/dates/format";

const HEADS = [["igst", "IGST"], ["cgst", "CGST"], ["sgst", "SGST/UTGST"]] as const;
const LETTERS = [
  ["t", "T: all input tax on inputs and input services"],
  ["t1", "T1: used only for non-business purposes"],
  ["t2", "T2: used only for exempt supplies"],
  ["t3", "T3: blocked under section 17(5)"],
  ["t4", "T4: used only for taxable supplies (zero-rated included)"],
] as const;
type Letter = (typeof LETTERS)[number][0];
type Head = (typeof HEADS)[number][0];

const EMPTY: Record<Head, Record<Letter, string>> = {
  igst: { t: "", t1: "", t2: "", t3: "", t4: "" },
  cgst: { t: "", t1: "", t2: "", t3: "", t4: "" },
  sgst: { t: "", t1: "", t2: "", t3: "", t4: "" },
};

/** The financial year a GSTR-3B period (MMYYYY) falls in, by the one rule the product reads it with. */
function financialYearOf(period: string): string {
  return financialYearOfMonth(`${period.slice(2)}-${period.slice(0, 2)}`);
}

export function Rule42Panel({ clientId, period, onPrepare }: {
  clientId: string; period: string;
  /** Opens the reversal entry with this working's figure (POST-B-101); absent for a reader who may not post. */
  onPrepare?: (heads: { igst_paise: number; cgst_paise: number; sgst_paise: number }) => void;
}) {
  // The period's working, or the year-end true-up of Rule 42(2) for the financial year the period falls in.
  const [mode, setMode] = useState<"period" | "year">("period");
  const [yearTyped, setYearTyped] = useState({ reversedIgst: "", reversedCgst: "", reversedSgst: "", exempt: "", total: "" });
  const [paidOn, setPaidOn] = useState("");
  const [trueUp, setTrueUp] = useState<Rule42TrueUp | null>(null);
  const [typed, setTyped] = useState(EMPTY);
  const [nonBusiness, setNonBusiness] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [working, setWorking] = useState<Rule42Working | null>(null);
  // A "Paid on" the box cannot read is said and refused, never sent as "today" (the one rule every date box follows).
  const dates = useDateProblems();

  async function compute() {
    setError(null);
    const declared = {} as Record<Head, Rule42HeadInput>;
    for (const [head, label] of HEADS) {
      const row = {} as Rule42HeadInput;
      for (const [letter] of LETTERS) {
        const paise = paiseFromRupeeInput(typed[head][letter]);
        if (paise === null || paise < 0) { setError(`${label} ${letter.toUpperCase()} is not an amount.`); return; }
        row[letter] = paise;
      }
      declared[head] = row;
    }
    if (mode === "year") {
      if (dates.first) { dates.refuseWith(setError); return; }
      const amounts = {} as Record<keyof typeof yearTyped, number>;
      const names = { reversedIgst: "IGST reversed in the year", reversedCgst: "CGST reversed in the year",
                      reversedSgst: "SGST/UTGST reversed in the year", exempt: "The year's exempt turnover", total: "The year's total turnover" };
      for (const key of Object.keys(names) as (keyof typeof yearTyped)[]) {
        const paise = paiseFromRupeeInput(yearTyped[key]);
        if (paise === null || paise < 0) { setError(`${names[key]} is not an amount.`); return; }
        amounts[key] = paise;
      }
      setBusy(true);
      try {
        setTrueUp(await computeRule42TrueUp(clientId, financialYearOf(period), declared, nonBusiness,
          { igst: amounts.reversedIgst, cgst: amounts.reversedCgst, sgst: amounts.reversedSgst },
          { exempt: amounts.exempt, total: amounts.total }, paidOn || null));
      } catch (e) {
        setTrueUp(null);
        setError(e instanceof Error ? e.message : "The Rule 42 true-up could not be computed.");
      } finally {
        setBusy(false);
      }
      return;
    }
    setBusy(true);
    try {
      setWorking(await computeRule42Working(clientId, period, declared, nonBusiness));
    } catch (e) {
      setWorking(null);
      setError(e instanceof Error ? e.message : "The Rule 42 working could not be computed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="Rule 42 working" className="rounded-xl border border-ps-border bg-white shadow-sm p-4 space-y-3">
      <div>
        <p className="text-sm font-semibold text-ps-ink">Rule 42: common credit on inputs and input services</p>
        <p className="text-xs text-ps-label mt-0.5">
          For a client making both taxable and exempt supplies. Enter this period&apos;s input tax as you have determined it (Rule 42(1)(g));
          the exempt and total turnover are read from the books. Nothing is posted or filed.
        </p>
      </div>
      <div role="group" aria-label="Rule 42 working for" className="inline-flex rounded-lg border border-ps-border p-0.5 text-xs">
        {([["period", "This period"], ["year", `Year-end true-up, ${financialYearOf(period)}`]] as const).map(([m, label]) => (
          <button key={m} type="button" aria-pressed={mode === m} onClick={() => { setMode(m); setError(null); }}
            className={`rounded-md px-2.5 py-1 ${mode === m ? "bg-brand text-white" : "text-ps-label hover:text-ps-body"}`}>{label}</button>
        ))}
      </div>
      {mode === "year" && (
        <p className="text-xs text-ps-label">
          Rule 42(2): enter the year&apos;s own input tax below, what the year&apos;s returns reversed as D1 + D2, and the year&apos;s exempt and
          total turnover. A further reversal carries interest under section 50(1) from 1 April after the year to the day it is paid.
        </p>
      )}
      <div className="overflow-x-auto">
        <table className="min-w-[36rem] w-full text-xs">
          <thead className="bg-ps-bg"><tr className="text-left text-ps-label"><th className="py-1 pr-2 font-medium">Amount (₹)</th>
            {HEADS.map(([h, label]) => <th key={h} className="py-1 px-2 font-medium">{label}</th>)}</tr></thead>
          <tbody>
            {LETTERS.map(([letter, label]) => (
              <tr key={letter}>
                <td className="py-1 pr-2 text-ps-body">{label}</td>
                {HEADS.map(([h, headLabel]) => (
                  <td key={h} className="py-1 px-2">
                    <Input aria-label={`${headLabel} ${label}`} inputMode="decimal" value={typed[h][letter]}
                      onChange={(e) => setTyped((t) => ({ ...t, [h]: { ...t[h], [letter]: e.target.value } }))}
                      size="sm" className="text-right px-2 py-1" />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <label className="flex items-start gap-2 text-xs text-ps-body">
        <input type="checkbox" checked={nonBusiness} onChange={(e) => setNonBusiness(e.target.checked)} className="mt-0.5" />
        <span>Common inputs are also used partly for non-business purposes (adds D2, five per cent of the common credit, Rule 42(1)(j)).</span>
      </label>
      {mode === "year" && (
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3 text-xs">
          {([["reversedIgst", "IGST reversed in the year (₹)"], ["reversedCgst", "CGST reversed in the year (₹)"],
             ["reversedSgst", "SGST/UTGST reversed in the year (₹)"], ["exempt", "The year's exempt turnover (₹)"],
             ["total", "The year's total turnover (₹)"]] as const).map(([key, label]) => (
            <label key={key} className="flex flex-col gap-1 text-ps-body">
              <span>{label}</span>
              <Input inputMode="decimal" value={yearTyped[key]}
                onChange={(e) => setYearTyped((y) => ({ ...y, [key]: e.target.value }))}
                size="sm" className="text-right px-2 py-1 w-auto" />
            </label>
          ))}
          <label className="flex flex-col gap-1 text-ps-body">
            <span>Paid on (for the interest; blank is today)</span>
            <DateInput className="py-1.5 w-auto" id="rule42-paid-on" aria-label="Paid on" value={paidOn}
              onChange={(v) => setPaidOn(v)} onStateChange={dates.watch("paidOn", "Paid on")} />
          </label>
        </div>
      )}
      <Button onClick={compute} disabled={busy}>{busy ? "Working…" : mode === "year" ? "Work out the true-up" : "Work out Rule 42"}</Button>
      {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      {mode === "year" && trueUp && (
        <div className="space-y-2 text-xs">
          <div className="overflow-x-auto">
            <table className="min-w-[30rem] w-full">
              <thead className="bg-ps-bg"><tr className="text-left text-ps-label"><th className="py-1 pr-2 font-medium" />
                {HEADS.map(([h, label]) => <th key={h} className="py-1 px-2 font-medium text-right">{label}</th>)}</tr></thead>
              <tbody>
                {(["final_paise", "reversed_monthly_paise", "further_reversal_paise", "credit_back_paise"] as const).map((k) => (
                  <tr key={k}>
                    <td className="py-1 pr-2 text-ps-body">{{ final_paise: "The year's D1 + D2", reversed_monthly_paise: "Reversed in the year",
                      further_reversal_paise: "To reverse further", credit_back_paise: "To claim back as credit" }[k]}</td>
                    {HEADS.map(([h]) => <td key={h} className="py-1 px-2 text-right tabular-nums">{formatPaise(trueUp.heads[h][k])}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-ps-ink font-medium">
            To reverse further: {formatPaise(trueUp.further_reversal_paise)}; to claim back: {formatPaise(trueUp.credit_back_paise)}; by {trueUp.by_return}.
          </p>
          <p className="text-ps-body">
            Interest under section {trueUp.interest.section} to {formatDate(trueUp.interest_to)}: {formatPaise(trueUp.interest.interest_paise)}. {trueUp.interest.basis}
          </p>
          <ul className="list-disc pl-4 text-ps-label space-y-0.5">
            {[...trueUp.caveats, ...trueUp.interest.caveats].map((c) => <li key={c}>{c}</li>)}
          </ul>
        </div>
      )}
      {mode === "period" && working && (
        <div className="space-y-2 text-xs">
          <p className="text-ps-body">
            Exempt turnover {formatPaise(working.exempt_turnover_paise)} of {formatPaise(working.total_turnover_paise)} in the State
            ({working.turnover_source === "books" ? "from the books" : "as entered"}).
          </p>
          <div className="overflow-x-auto">
            <table className="min-w-[30rem] w-full">
              <thead className="bg-ps-bg"><tr className="text-left text-ps-label"><th className="py-1 pr-2 font-medium" />
                {HEADS.map(([h, label]) => <th key={h} className="py-1 px-2 font-medium text-right">{label}</th>)}</tr></thead>
              <tbody>
                {(["c2", "d1", "d2", "reversal", "c3"] as const).map((k) => (
                  <tr key={k}>
                    <td className="py-1 pr-2 text-ps-body">{{ c2: "C2: common credit", d1: "D1: to exempt supplies", d2: "D2: to non-business use",
                      reversal: "To reverse (D1 + D2)", c3: "C3: eligible common credit" }[k]}</td>
                    {HEADS.map(([h]) => <td key={h} className="py-1 px-2 text-right tabular-nums">{formatPaise(working.heads[h][k])}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <p className="text-ps-ink font-medium">To reverse this period: {formatPaise(working.reversal_total_paise)}</p>
            {onPrepare && working.reversal_total_paise > 0 && (
              <Button size="sm" variant="outline" onClick={() => onPrepare({ igst_paise: working.heads.igst.reversal,
                cgst_paise: working.heads.cgst.reversal, sgst_paise: working.heads.sgst.reversal })}>Prepare the reversal</Button>
            )}
          </div>
          <p className="text-ps-label">{working.how_to_declare}</p>
          <ul className="list-disc pl-4 text-ps-label space-y-0.5">{working.caveats.map((c) => <li key={c}>{c}</li>)}</ul>
        </div>
      )}
    </section>
  );
}
