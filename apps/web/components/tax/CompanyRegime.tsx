"use client";

import { useState } from "react";
import { Input, Select } from "@/components/ui/field";
import { actWords } from "@/lib/incomeTax/actWords";
import { rupeeInputFromPaise } from "@/lib/money/rupeeInput";

const AMOUNTS = { notMade: "", exemptionLeaves: "", specified: "", anonymous: "" };
type Key = keyof typeof AMOUNTS;

/**
 * What a company is asked before its tax is worked: the rates it chose, what of its income it did not manufacture where it chose the 15%, and whether it
 * is registered as a charity (POST-A-961, POST-A-962). None of these is on the client's record, so each is the CA's answer to this computation.
 */
export function useCompanyRegime() {
  const [regime, setRegime] = useState("");   // the company's own choice, on no record here: it starts unsaid
  const [charity, setCharity] = useState(false);
  const [amounts, setAmounts] = useState(AMOUNTS);
  const setAmount = (key: Key, text: string) => setAmounts(a => ({ ...a, [key]: text }));
  return {
    regime, setRegime, charity, setCharity, amounts, setAmount,
    typed: [["Income not from manufacture", amounts.notMade], ["Income the exemption leaves", amounts.exemptionLeaves],
            ["Specified income", amounts.specified], ["Anonymous donations", amounts.anonymous]] as [string, string][],
    /** The trust worksheet's three figures, which are this company's own once it is registered. */
    useWorksheet: (f: Record<string, number>) => setAmounts(a => ({
      ...a, exemptionLeaves: rupeeInputFromPaise(f.trust_income_paise ?? 0), specified: rupeeInputFromPaise(f.specified_income_115bbi_paise ?? 0),
      anonymous: rupeeInputFromPaise(f.anonymous_donations_115bbc_paise ?? 0) })),
    payload: (toPaise: (text: string) => number): Record<string, unknown> => ({
      company_regime: regime || null,
      company_other_income_paise: regime === "115BAB" && amounts.notMade.trim() ? toPaise(amounts.notMade) : null,
      company_is_registered_charity: charity,
      ...(charity ? { trust_income_paise: toPaise(amounts.exemptionLeaves),
                      specified_income_115bbi_paise: toPaise(amounts.specified), anonymous_donations_115bbc_paise: toPaise(amounts.anonymous) } : {}),
    }),
  };
}
type CompanyRegimeState = ReturnType<typeof useCompanyRegime>;

/** The company's choice of rates, where the screen offers an individual a regime. */
export function CompanyRegimePicker({ state: s, fy }: { state: CompanyRegimeState; fy: string }) {
  const say = actWords(fy);
  return (
    <>
      <label className="text-3xs text-ps-label mb-1 block">Company Regime</label>
      <Select aria-label="Company regime" size="sm" value={s.regime} onChange={e => s.setRegime(e.target.value)}>
        <option value="">Choose</option>
        <option value="normal">Normal rates — 25% or 30%</option>
        <option value="115BAA">{say("§115BAA — 22%")}</option>
        <option value="115BAB">{say("§115BAB — 15%, new manufacturing")}</option>
      </Select>
    </>
  );
}

/** The two questions, with the amounts each needs. */
export function CompanyQuestions({ state: s, fy }: { state: CompanyRegimeState; fy: string }) {
  const say = actWords(fy);
  const amount = (key: Key, label: string, note?: string) => (
    <div key={key}>
      <label className="text-3xs text-ps-label mb-1 block">{label}</label>
      <Input aria-label={label} size="sm" inputMode="decimal" value={s.amounts[key]} onChange={e => s.setAmount(key, e.target.value)} />
      {note && <p className="text-3xs text-ps-hint mt-0.5">{note}</p>}
    </div>
  );
  return (
    <div className="space-y-3">
      {s.regime === "115BAB" && (
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          {amount("notMade", "Income not from manufacture, taxed at 22% (₹)",
            "Part of the income entered below, with no expense taken off it. A short-term gain on an asset that is not depreciated goes here too.")}
        </div>
      )}
      <label className="flex items-center gap-2 text-2xs text-ps-body">
        <input type="checkbox" checked={s.charity} onChange={e => s.setCharity(e.target.checked)} />
        {say("This company is registered as a charity (§12AB)")}
      </label>
      {s.charity && (
        <>
          <p className="text-3xs text-ps-hint">The charity worksheet, under Working papers below, works these three out and fills them in.
            Book profit, where it is asked for, leaves out the income the exemption covers and the spending from it.</p>
          <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
            {amount("exemptionLeaves", "Income the exemption leaves, at the company's rates (₹)")}
            {amount("specified", say("Specified income, taxed at 30% — §115BBI (₹)"))}
            {amount("anonymous", say("Anonymous donations, taxed at 30% — §115BBC (₹)"))}
          </div>
        </>
      )}
    </div>
  );
}
