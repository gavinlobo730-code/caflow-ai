"use client";

/**
 * Whether this company files Form AOC-4 XBRL for a year (POST-B-256). The rule, the figures and every sentence are the server's (`domain/mca/xbrl_class`); what is asked
 * here are the facts no ledger holds. An answer left at "Not said" stays not known, and the panel says what is still missing rather than reading it as no.
 */
import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { YearPicker } from "@/components/ui/year-picker";
import { api, type XbrlClass } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatPaise } from "@/lib/money/format";
import type { Answer } from "@/lib/api/contract";

const said = (v: boolean | null) => (v === null ? "" : v ? "yes" : "no");
const heard = (v: string) => (v === "" ? null : v === "yes");
const HOLDS = { true: "Yes", false: "No", null: "Not known" } as const;

export function XbrlFilingClass({ clientId, year, onYear }: { clientId: string; year: string; onYear?: (year: string) => void }) {
  const mayWrite = usePermissions().can("year_end", "write");
  const { flight } = useSingleFlight();
  const [told, setTold] = useState<XbrlClass | null>(null);
  const [typed, setTyped] = useState({ listed: "", business: "", choice: "" });
  const [problem, setProblem] = useState<string | null>(null);

  const take = useCallback((data: unknown) => {
    const d = objectWithLists<XbrlClass>(data, "limbs", "needed", "businesses");
    if (!d) throw new Error("The answer came back in a shape this screen cannot read.");
    setTold(d);
    setTyped({ listed: said(d.answers.listed_or_subsidiary), business: d.answers.business ?? "", choice: said(d.answers.ind_as_by_choice) });
  }, []);

  useEffect(() => {
    let live = true;
    setTold(null);
    setProblem(null);
    api.xbrl.filingClass(clientId, year).then((res) => {
      if (!live) return;
      if (!res?.success) throw new Error(res?.error ?? "Whether this company files in XBRL could not be worked out.");
      take(res.data);
    }).catch((e) => { if (live) setProblem(failureSentence(e, "Whether this company files in XBRL could not be worked out.", "read")); });
    return () => { live = false; };
  }, [clientId, year, take]);

  async function save() {
    setProblem(null);
    try {
      const res = await api.xbrl.recordFilingClass({ client_id: clientId, financial_year: year, listed_or_subsidiary: heard(typed.listed), business: (typed.business || null) as Answer<"PUT /api/xbrl/filing-class", "business"> | null,
        ind_as_by_choice: heard(typed.choice) });
      if (!res?.success) throw new Error(res?.error ?? "What you said was not kept.");
      take(res.data);
    } catch (e) {
      setProblem(failureSentence(e, "What you said was not kept.", "write"));
    }
  }

  return (
    <section aria-label="Whether this company files in XBRL" className="space-y-3 rounded-xl border border-ps-border bg-white p-4 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-semibold text-ps-ink">Does this company file its accounts in XBRL?</h3>
        {onYear && <YearPicker value={year} onChange={onYear} size="sm" className="w-auto" label="Year whose accounts are filed" />}
      </div>
      {problem && <p role="alert" className="text-xs text-state-problem">{problem}</p>}
      {!told ? (!problem && <LoadingRegion label="Reading whether this company files in XBRL"><SkeletonText lines={3} /></LoadingRegion>) : (
        <>
          <Callout tone={told.must_file === null ? "attention" : "note"}>
            <p>{told.words}</p>
            {told.needed.length > 0 && <p className="mt-1">To settle it, {told.needed.join("; ")}.</p>}
            {told.taxonomy && <p className="mt-1">{told.taxonomy.words}</p>}
          </Callout>
          {told.capital_differs && <Callout tone="attention">{told.capital_differs}</Callout>}
          {told.limbs.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="bg-ps-bg text-left text-ps-label">
                    <th scope="col" className="px-2 py-1 font-medium">Class</th>
                    <th scope="col" className="px-2 py-1 text-right font-medium">This year</th>
                    <th scope="col" className="px-2 py-1 font-medium">In it?</th>
                  </tr>
                </thead>
                <tbody>
                  {told.limbs.map((l) => (
                    <tr key={l.key} className="border-t border-ps-border">
                      <td className="px-2 py-1 text-ps-body">{l.limb} {l.words}</td>
                      <td className="whitespace-nowrap px-2 py-1 text-right tabular-nums text-ps-body">{l.paise === null ? (l.from_books ? "Not in the books" : "") : formatPaise(l.paise)}</td>
                      <td className="whitespace-nowrap px-2 py-1 text-ps-ink">{HOLDS[String(l.holds) as keyof typeof HOLDS]}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {told.rule && mayWrite && (
            <div className="grid grid-cols-1 items-end gap-3 sm:grid-cols-2">
              <Field label="Listed in India, or an Indian subsidiary of a listed company">
                <Select size="sm" value={typed.listed} onChange={(e) => setTyped((t) => ({ ...t, listed: e.target.value }))}>
                  <option value="">Not said</option><option value="yes">Yes</option><option value="no">No</option>
                </Select>
              </Field>
              <Field label="Its business is one the rule exempts">
                <Select size="sm" value={typed.business} onChange={(e) => setTyped((t) => ({ ...t, business: e.target.value }))}>
                  <option value="">Not said</option><option value="none">No, none of these</option>
                  {told.businesses.map((b) => <option key={b.value} value={b.value}>Yes: {b.label}</option>)}
                </Select>
              </Field>
              {told.follows_ind_as && (
                <Field label="It chose to follow Ind AS, and is not required to">
                  <Select size="sm" value={typed.choice} onChange={(e) => setTyped((t) => ({ ...t, choice: e.target.value }))}>
                    <option value="">Not said</option><option value="yes">Yes, it chose to</option><option value="no">No, it is required to</option>
                  </Select>
                </Field>
              )}
              <div><Button size="sm" variant="outline" flight={flight} onClick={save}>Keep these answers for FY {year}</Button></div>
            </div>
          )}
          {told.answered_for && told.answered_for !== year && <p className="text-2xs text-ps-label">Answered for FY {told.answered_for} and used for this year too.</p>}
          {told.rule && (
            <p className="text-2xs text-ps-label">
              Read from {told.rule}. The rule names no day for the capital and no year for the turnover, so both are {told.capital_from === "record" ? "this year's, the capital from the company's record on the MCA screen"
                : "those of the statements being filed"}; the turnover here is the revenue from operations, which may hold other operating revenue. {told.not_checked}
            </p>
          )}
        </>
      )}
    </section>
  );
}
