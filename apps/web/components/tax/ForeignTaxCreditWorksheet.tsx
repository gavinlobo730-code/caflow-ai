"use client";

import { useCallback, useEffect, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { getWorksheet, saveWorksheet, type ForeignTaxCreditResult, type WorksheetChoices, type WorksheetResponse } from "@/lib/data/income-tax";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { assessmentYearChoicesAround } from "@/lib/dates/periods";
import { returnYearText } from "@/lib/income-tax/assessmentYear";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { actWords } from "@/lib/incomeTax/actWords";
import { bpsFromPercentInput, paiseFromRupeeInput, plainDecimalText, rupeeInputFromPaise, unreadableBoxesSentence, type TypedBox } from "@/lib/money/rupeeInput";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Select } from "@/components/ui/field";
import { ForeignTaxCreditAnswer } from "@/components/tax/ForeignTaxCreditAnswer";

interface CountryRow { key: string; code: string; relief: string; taxId: string }
interface IncomeRow {
  key: string; country: string; head: string; description: string; income: string; allYears: string; currency: string; foreignTax: string; paidOn: string;
  rate: string; treatyRate: string; gross: string; article: string; disputed: boolean; settledOn: string; basis: string; statedTax: string;
}
/** What the computation on the same screen came to, for the button that copies it. */
export interface ComputedYear { totalIncomePaise: number; taxPaise: number; minimumTax: boolean }

let _seq = 0;
const nextKey = () => { _seq += 1; return `f${Date.now().toString(36)}${_seq}`; };
const newCountry = (over: Partial<CountryRow> = {}): CountryRow => ({ key: nextKey(), code: "", relief: "treaty", taxId: "", ...over });
const newIncome = (over: Partial<IncomeRow> = {}): IncomeRow => ({
  key: nextKey(), country: "", head: "other_sources", description: "", income: "", allYears: "", currency: "", foreignTax: "", paidOn: "", rate: "", treatyRate: "",
  gross: "", article: "", disputed: false, settledOn: "", basis: "average", statedTax: "", ...over,
});

const text = (v: unknown) => (typeof v === "string" ? v : "");
const boxText = (v: unknown) => (typeof v === "number" ? rupeeInputFromPaise(v) : "");

function incomesFrom(payload: unknown): IncomeRow[] {
  return arrayOrEmpty<Record<string, unknown>>(objectOrNull<{ incomes?: unknown }>(payload)?.incomes).map(o => newIncome({
    key: text(o.key) || nextKey(), country: text(o.country), head: text(o.head) || "other_sources", description: text(o.description), income: boxText(o.income_paise),
    allYears: boxText(o.income_all_years_paise), currency: text(o.currency), foreignTax: text(o.foreign_tax), paidOn: text(o.paid_on), rate: text(o.rate),
    treatyRate: boxText(o.treaty_rate_bps).replace(/\.00$/, ""), gross: text(o.gross_income), article: text(o.article), disputed: o.disputed === true,
    settledOn: text(o.settled_on), basis: text(o.basis) || "average", statedTax: boxText(o.stated_tax_paise),
  }));
}

const nameOf = (r: IncomeRow, i: number) => r.description.trim() || `Income ${i + 1}`;
const orNull = (raw: string) => (raw.trim() === "" ? null : paiseFromRupeeInput(raw));

/** The rows as the server takes them, or the first thing that cannot be read. An amount in the foreign currency and the bank's rate go as typed digits, never as a float. */
function incomePayload(rows: IncomeRow[]): { incomes?: Record<string, unknown>[]; error?: string } {
  const boxes = rows.flatMap((r, i): TypedBox[] => [
    [`${nameOf(r, i)}: income`, r.income], [`${nameOf(r, i)}: the whole income`, r.allYears], [`${nameOf(r, i)}: the treaty's rate`, r.treatyRate, "percent"],
    [`${nameOf(r, i)}: the tax payable here`, r.statedTax]]);
  const unread = unreadableBoxesSentence(boxes);
  if (unread) return { error: unread };
  const out: Record<string, unknown>[] = [];
  for (const [i, r] of rows.entries()) {
    const who = nameOf(r, i);
    if (!r.country) return { error: `${who}: choose the country it came from.` };
    if (!r.paidOn) return { error: `${who}: enter the day the foreign tax was paid or deducted.` };
    if (!/^[A-Za-z]{3}$/.test(r.currency.trim())) return { error: `${who}: enter the currency as its three letters, such as USD.` };
    const digits = (raw: string) => (raw.trim() === "" ? null : plainDecimalText(raw.trim()) ?? raw.trim());
    out.push({
      key: r.key, country: r.country, head: r.head, description: r.description.trim(), income_paise: orNull(r.income) ?? 0, income_all_years_paise: orNull(r.allYears),
      currency: r.currency.trim().toUpperCase(), foreign_tax: digits(r.foreignTax) ?? "0", paid_on: r.paidOn, rate: digits(r.rate),
      treaty_rate_bps: r.treatyRate.trim() === "" ? null : bpsFromPercentInput(r.treatyRate), gross_income: digits(r.gross), article: r.article.trim(),
      disputed: r.disputed, settled_on: r.disputed ? r.settledOn || null : null, basis: r.basis, stated_tax_paise: r.basis === "stated" ? orNull(r.statedTax) : null,
    });
  }
  return { incomes: out };
}

/**
 * The credit for tax a resident paid abroad, and the Schedules FSI and TR behind it (POST-C-103).
 *
 * THIS SCREEN DECIDES NOTHING. It collects the countries, each income and what was paid on it, and shows the server's working. "Use this credit" puts the two figures in
 * the computation's own boxes and nothing else; it is the CA's click.
 */
export function ForeignTaxCreditWorksheet({ clientId, fy, useNewRegime, isCompany, computed, onUse }: {
  clientId: string; fy: string; useNewRegime: boolean; isCompany: boolean; computed: ComputedYear | null;
  onUse: (withTreatyPaise: number, withoutTreatyPaise: number) => void;
}) {
  const say = actWords(fy);
  const [countries, setCountries] = useState<CountryRow[]>([]);
  const [incomes, setIncomes] = useState<IncomeRow[]>([]);
  const [year, setYear] = useState({ income: "", tax: "", minimum: "" });
  const [refund, setRefund] = useState({ amount: "", year: "" });
  const [choices, setChoices] = useState<WorksheetChoices>({});
  const [result, setResult] = useState<ForeignTaxCreditResult | null>(null);
  const [saved, setSaved] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [loadSeq, setLoadSeq] = useState(0);
  const dates = useDateProblems();

  const take = useCallback((r: WorksheetResponse<ForeignTaxCreditResult>) => {
    const p = objectOrNull<Record<string, unknown>>(r.payload) ?? {};
    const y = objectOrNull<Record<string, unknown>>(p.year) ?? {};
    const back = objectOrNull<Record<string, unknown>>(p.refund) ?? {};
    setLoadSeq(n => n + 1);
    setCountries(arrayOrEmpty<Record<string, unknown>>(p.countries).map(c => newCountry({ code: text(c.code), relief: text(c.relief) || "treaty", taxId: text(c.tax_id) })));
    setIncomes(incomesFrom(p));
    setYear({ income: boxText(y.total_income_paise), tax: boxText(y.tax_paise), minimum: y.minimum_tax_payable === true ? "yes" : y.minimum_tax_payable === false ? "no" : "" });
    setRefund({ amount: boxText(back.amount_paise), year: text(back.assessment_year) });
    setChoices(objectOrNull<WorksheetChoices>(r.choices) ?? {});
    setResult(objectOrNull<ForeignTaxCreditResult>(r.result));
    setSaved(Boolean(r.saved));
  }, []);

  useEffect(() => {
    if (!clientId || clientId === "_placeholder" || !fy) return;
    let cancelled = false;
    setErr(null);
    getWorksheet<ForeignTaxCreditResult>("foreign_tax_credit", clientId, fy, useNewRegime)
      .then(r => { if (!cancelled) take(r); })
      .catch(e => { if (!cancelled) setErr(e instanceof Error ? e.message : "Could not read the worksheet."); });
    return () => { cancelled = true; };
  }, [clientId, fy, useNewRegime, take]);

  async function workOut() {
    if (dates.first) { dates.refuseWith(setErr); return; }
    if (countries.some(c => !c.code)) { setErr("Choose each country, or remove the empty one."); return; }
    const unread = unreadableBoxesSentence([["Total income", year.income], ["Tax on it", year.tax], ["Foreign tax returned", refund.amount]]);
    if (unread) { setErr(unread); return; }
    const back = orNull(refund.amount);
    if (back && !refund.year) { setErr("Choose the year the credit was given in, for the foreign tax that was returned."); return; }
    const built = incomePayload(incomes);
    if (built.error || !built.incomes) { setErr(built.error ?? "Check the figures."); return; }
    setErr(null);
    try {
      const r = await saveWorksheet<ForeignTaxCreditResult>("foreign_tax_credit", clientId, fy, useNewRegime, {
        countries: countries.map(c => ({ code: c.code, relief: c.relief, tax_id: c.taxId.trim() })), incomes: built.incomes,
        year: { total_income_paise: orNull(year.income), tax_paise: orNull(year.tax), minimum_tax_payable: year.minimum === "" ? null : year.minimum === "yes" },
        refund: back ? { amount_paise: back, assessment_year: refund.year } : null, is_company: isCompany,
      });
      setResult(objectOrNull<ForeignTaxCreditResult>(r.result));
      setSaved(true);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Could not save the worksheet.");
    }
  }

  const list = arrayOrEmpty<{ code: string; name: string }>(choices.countries);
  const heads = arrayOrEmpty<{ key: string; label: string; rate_day: string }>(choices.heads);
  const setCountry = (key: string, patch: Partial<CountryRow>) => setCountries(cs => cs.map(c => (c.key === key ? { ...c, ...patch } : c)));
  const setIncome = (key: string, patch: Partial<IncomeRow>) => setIncomes(rs => rs.map(r => (r.key === key ? { ...r, ...patch } : r)));
  const countryName = (code: string) => list.find(c => c.code === code)?.name ?? code;

  return (
    <div className="space-y-3">
      <p className="text-2xs text-ps-label">
        {say("For a resident who paid tax in another country (§90, §90A and §91). Each income is worked by itself: the credit is the lower of the tax paid there and the tax payable here on it.")}
      </p>

      {countries.map(c => (
        <div key={c.key} className="grid grid-cols-[1fr_1fr_1fr_auto] items-end gap-2 max-sm:grid-cols-1">
          <Field label="Country" size="sm">
            <Select size="sm" value={c.code} onChange={e => setCountry(c.key, { code: e.target.value })}>
              <option value="">Choose a country</option>
              {list.map(o => <option key={o.code} value={o.code}>{o.name}</option>)}
            </Select>
          </Field>
          <Field label="Does India have a tax treaty with it?" size="sm">
            <Select size="sm" value={c.relief} onChange={e => setCountry(c.key, { relief: e.target.value })}>
              <option value="treaty">Yes, with the country</option>
              <option value="treaty_specified">Yes, with a specified territory</option>
              <option value="no_treaty">No</option>
            </Select>
          </Field>
          <Field label="Taxpayer number there" size="sm" hint="Or the passport number, where there is none">
            <Input size="sm" maxLength={75} value={c.taxId} onChange={e => setCountry(c.key, { taxId: e.target.value })} />
          </Field>
          <button type="button" aria-label="Remove this country" onClick={() => setCountries(cs => cs.filter(x => x.key !== c.key))}
            className="p-1.5 text-ps-hint hover:text-state-problem"><Trash2 size={14} /></button>
        </div>
      ))}
      <Button variant="secondary" size="sm" type="button" onClick={() => setCountries(cs => [...cs, newCountry()])}><Plus size={12} /> Add a country</Button>

      {incomes.map((r, i) => (
        <div key={r.key} className="border border-ps-border rounded-lg p-3 space-y-2">
          <div className="flex items-center justify-between">
            <p className="text-2xs font-semibold text-ps-body">{nameOf(r, i)}</p>
            <button type="button" aria-label={`Remove ${nameOf(r, i)}`} onClick={() => setIncomes(rs => rs.filter(x => x.key !== r.key))}
              className="p-1 text-ps-hint hover:text-state-problem"><Trash2 size={14} /></button>
          </div>
          <div className="grid grid-cols-3 gap-2 max-sm:grid-cols-1">
            <Field label="Country it came from" size="sm">
              <Select size="sm" value={r.country} onChange={e => setIncome(r.key, { country: e.target.value })}>
                <option value="">Choose</option>
                {countries.filter(c => c.code).map(c => <option key={c.key} value={c.code}>{countryName(c.code)}</option>)}
              </Select>
            </Field>
            <Field label="Head of income" size="sm">
              <Select size="sm" value={r.head} onChange={e => setIncome(r.key, { head: e.target.value })}>
                {heads.map(h => <option key={h.key} value={h.key}>{h.label}</option>)}
              </Select>
            </Field>
            <Field label="What it is" size="sm">
              <Input size="sm" maxLength={200} value={r.description} placeholder="e.g. Interest, DBS Bank" onChange={e => setIncome(r.key, { description: e.target.value })} />
            </Field>
            <Field label="Income in this year's return (₹)" size="sm" hint={`Converted at the bank's rate of ${heads.find(h => h.key === r.head)?.rate_day ?? "its own day"}`}>
              <Input size="sm" inputMode="decimal" value={r.income} onChange={e => setIncome(r.key, { income: e.target.value })} />
            </Field>
            <Field label="Currency" size="sm">
              <Input size="sm" maxLength={3} value={r.currency} placeholder="USD" onChange={e => setIncome(r.key, { currency: e.target.value.toUpperCase() })} />
            </Field>
            <Field label="Tax paid there, in that currency" size="sm">
              <Input size="sm" inputMode="decimal" value={r.foreignTax} onChange={e => setIncome(r.key, { foreignTax: e.target.value })} />
            </Field>
            <Field label="Paid or deducted on" size="sm">
              <DateInput key={`${loadSeq}:paid:${r.key}`} aria-label="Paid or deducted on" className="w-full text-xs px-2 py-1.5 border border-ps-border rounded-lg" value={r.paidOn}
                onChange={v => setIncome(r.key, { paidOn: v })} onStateChange={dates.watch(`paid-${r.key}`, "Paid or deducted on")} />
            </Field>
            <Field label="State Bank's buying rate (₹)" size="sm" hint="Of the last day of the month before it was paid">
              <Input size="sm" inputMode="decimal" value={r.rate} onChange={e => setIncome(r.key, { rate: e.target.value })} />
            </Field>
            <Field label="Whole income the tax was on (₹)" size="sm" hint="Only where it is taxed here over more than one year">
              <Input size="sm" inputMode="decimal" value={r.allYears} onChange={e => setIncome(r.key, { allYears: e.target.value })} />
            </Field>
            <Field label="Treaty's highest rate (%)" size="sm">
              <Input size="sm" inputMode="decimal" value={r.treatyRate} onChange={e => setIncome(r.key, { treatyRate: e.target.value })} />
            </Field>
            <Field label="Gross income it applies to, in that currency" size="sm">
              <Input size="sm" inputMode="decimal" value={r.gross} onChange={e => setIncome(r.key, { gross: e.target.value })} />
            </Field>
            <Field label="Article of the treaty" size="sm">
              <Input size="sm" maxLength={60} value={r.article} placeholder="e.g. Article 11" onChange={e => setIncome(r.key, { article: e.target.value })} />
            </Field>
            <Field label="Tax payable here on it" size="sm">
              <Select size="sm" value={r.basis} onChange={e => setIncome(r.key, { basis: e.target.value })}>
                <option value="average">At the year&apos;s average rate</option>
                <option value="stated">I will enter it</option>
              </Select>
            </Field>
            {r.basis === "stated" && (
              <Field label="Tax payable here (₹)" size="sm" hint="With surcharge and cess">
                <Input size="sm" inputMode="decimal" value={r.statedTax} onChange={e => setIncome(r.key, { statedTax: e.target.value })} />
              </Field>
            )}
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <label className="flex items-center gap-1.5 text-2xs text-ps-body">
              <input type="checkbox" checked={r.disputed} onChange={e => setIncome(r.key, { disputed: e.target.checked })} />
              The client disputes this tax there
            </label>
            {r.disputed && (
              <Field label="Dispute settled on" size="sm">
                <DateInput key={`${loadSeq}:settled:${r.key}`} aria-label="Dispute settled on" className="w-full text-xs px-2 py-1.5 border border-ps-border rounded-lg" value={r.settledOn}
                  onChange={v => setIncome(r.key, { settledOn: v })} onStateChange={dates.watch(`settled-${r.key}`, "Dispute settled on")} />
              </Field>
            )}
          </div>
        </div>
      ))}
      <Button variant="secondary" size="sm" type="button" disabled={!countries.some(c => c.code)} onClick={() => setIncomes(rs => [...rs, newIncome({ country: countries.find(c => c.code)?.code ?? "" })])}>
        <Plus size={12} /> Add an income
      </Button>

      <div className="grid grid-cols-3 gap-2 border-t border-ps-border pt-3 max-sm:grid-cols-1">
        <Field label="The year's total income (₹)" size="sm">
          <Input size="sm" inputMode="decimal" value={year.income} onChange={e => setYear(y => ({ ...y, income: e.target.value }))} />
        </Field>
        <Field label="Tax, surcharge and cess on it (₹)" size="sm" hint="Before this credit, and with no interest or fee">
          <Input size="sm" inputMode="decimal" value={year.tax} onChange={e => setYear(y => ({ ...y, tax: e.target.value }))} />
        </Field>
        <Field label="Is minimum tax payable?" size="sm">
          <Select size="sm" value={year.minimum} onChange={e => setYear(y => ({ ...y, minimum: e.target.value }))}>
            <option value="">Not stated</option>
            <option value="no">No</option>
            <option value="yes">Yes</option>
          </Select>
        </Field>
        <Field label="Foreign tax returned in the year (₹)" size="sm" hint="Only where a credit was given for it here">
          <Input size="sm" inputMode="decimal" value={refund.amount} onChange={e => setRefund(b => ({ ...b, amount: e.target.value }))} />
        </Field>
        {refund.amount.trim() !== "" && (
          <Field label="Year that credit was given in" size="sm">
            <Select size="sm" value={refund.year} onChange={e => setRefund(b => ({ ...b, year: e.target.value }))}>
              <option value="">Choose</option>
              {assessmentYearChoicesAround().map(y => <option key={y} value={y}>{returnYearText(y)}</option>)}
            </Select>
          </Field>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {computed && (
          <Button variant="secondary" size="sm" type="button" onClick={() => setYear({
            income: rupeeInputFromPaise(computed.totalIncomePaise), tax: rupeeInputFromPaise(computed.taxPaise), minimum: computed.minimumTax ? "yes" : "no" })}>
            Take the income and tax from the computation
          </Button>
        )}
        <Button size="sm" type="button" onClick={workOut}>Save and work out</Button>
        {saved && <span className="text-3xs text-ps-hint">Saved for FY {fy}</span>}
      </div>

      {err && <p role="alert" className="text-xs text-state-problem">{err}</p>}
      {result && (incomes.length > 0 || result.statement) && <ForeignTaxCreditAnswer result={result} onUse={onUse} />}
    </div>
  );
}

export default ForeignTaxCreditWorksheet;
