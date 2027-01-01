"use client";

/**
 * SECTION 89 RELIEF ON GRATUITY, COMPENSATION OR A COMMUTED PENSION (POST-B-166): the year's average rate of tax against the average of the years just before.
 * Every rate and every rule is the server's. Nothing here is saved.
 */
import { useState } from "react";
import { api, type InLieuReliefResult } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { financialYearOfMonth } from "@/lib/dates/periods";
import { useDirtyFields, useReportDirty } from "@/lib/forms/useDirtyFields";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, unreadableBoxesSentence } from "@/lib/money/rupeeInput";
import { yearsBefore } from "@/lib/payroll/inLieu";
import { Button } from "@/components/ui/button";
import { Callout, GapList } from "@/components/ui/callout";
import { Input, Select } from "@/components/ui/field";
import { YearPicker } from "@/components/ui/year-picker";
const LABEL = "text-2xs text-ps-label block";
type Regime = "" | "new" | "old";
type Year = { income: string; regime: Regime };
const BLANK: Year = { income: "", regime: "" };

function Box({ label, value, onChange, hint, whole }: { label: string; value: string; onChange: (v: string) => void; hint?: string; whole?: boolean }) {
  return (
    <label className={LABEL}>{label}
      <Input type="text" inputMode={whole ? "numeric" : "decimal"} value={value} onChange={(e) => onChange(whole ? e.target.value.replace(/[^0-9]/g, "") : e.target.value)} size="sm" className="mt-1" />
      {hint && <span className="text-3xs text-ps-hint">{hint}</span>}
    </label>
  );
}

export function InLieuRelief({ employeeId, clientId, onDirtyChange }: { employeeId: string; clientId: string; onDirtyChange: (dirty: boolean) => void }) {
  const [kind, setKind] = useState("");
  const [fy, setFy] = useState(() => financialYearOfMonth(null));
  const [amount, setAmount] = useState("");
  const [income, setIncome] = useState("");
  const [newRegime, setNewRegime] = useState(true);
  const [service, setService] = useState("");
  const [unexpired, setUnexpired] = useState("");
  const [claimed, setClaimed] = useState(false);
  const [form, setForm] = useState("");
  const [years, setYears] = useState<Record<string, Year>>({});
  const [result, setResult] = useState<InLieuReliefResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const { dirty } = useDirtyFields({ kind, fy, amount, income, newRegime, service, unexpired, claimed, form, years });
  useReportDirty(onDirtyChange, dirty);
  const asked = yearsBefore(fy, 3);
  const set = (year: string, patch: Partial<Year>) => setYears((v) => ({ ...v, [year]: { ...(v[year] ?? BLANK), ...patch } }));

  async function compute() {
    const unreadable = unreadableBoxesSentence([["The payment in the total income", amount], ["Total income of the year of receipt", income],
      ...asked.map((y): [string, string] => [`Total income of ${y}`, years[y]?.income ?? ""])]);
    if (unreadable) { setResult(null); setErr(unreadable); return; }
    if (!kind) { setResult(null); setErr("Choose what was paid: the relief is worked differently for each."); return; }
    setBusy(true); setErr(null);
    try {
      const res = await api.payroll.inLieuRelief(employeeId, {
        client_id: clientId, kind, receipt_fy: fy, amount_in_income_paise: paiseFromRupeeInput(amount) ?? 0, total_income_receipt_year_paise: paiseFromRupeeInput(income) ?? 0,
        use_new_regime: newRegime, service_years: service === "" ? null : Number(service), unexpired_years: unexpired === "" ? null : Number(unexpired),
        voluntary_retirement_exemption_claimed: kind === "compensation" && claimed, form_10e_acknowledgement: form.trim() || null,
        earlier: asked.map((y) => ({ fy: y, total_income_paise: paiseFromRupeeInput(years[y]?.income ?? ""), use_new_regime: years[y]?.regime ? years[y].regime === "new" : null })),
      });
      const read = res.success ? objectWithLists<InLieuReliefResult>(res.data, "per_year") : null;
      if (!read) throw new Error(res.error ?? "That did not compute.");
      setResult(read);
    } catch (e) {
      setResult(null);
      setErr(failureSentence(e, "That did not compute.", "read"));
    } finally { setBusy(false); }
  }

  return (
    <section aria-label="Relief on gratuity, compensation or a commuted pension" className="space-y-3 border-t border-ps-border pt-4">
      <div>
        <h3 className="text-xs font-semibold text-ps-ink">On gratuity, compensation or a commuted pension</h3>
        <p className="text-3xs text-ps-hint mt-0.5">The year&apos;s average rate of tax is compared with the average of the two or three years before it, each with an equal part of the payment added.</p>
      </div>
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        <label className={LABEL}>What was paid
          <Select value={kind} onChange={(e) => setKind(e.target.value)} size="sm" className="mt-1">
            <option value="">Choose</option>
            <option value="compensation">Compensation for ending the employment</option>
            <option value="gratuity">Gratuity</option>
            <option value="commuted_pension">Commuted pension</option>
            <option value="other">Anything else in lieu of salary</option>
          </Select>
        </label>
        <label className={LABEL}>Year of receipt<YearPicker className="mt-1" value={fy} onChange={setFy} /></label>
        <Box label="The payment in the total income" value={amount} onChange={setAmount} hint="Leave out any part that is exempt." />
        <Box label="Total income of the year of receipt" value={income} onChange={setIncome} hint="With the payment in it." />
        {(kind === "compensation" || kind === "gratuity") && <Box whole label="Completed years of service" value={service} onChange={setService} />}
        {kind === "compensation" && <Box whole label="Years of the term left to run" value={unexpired} onChange={setUnexpired} />}
        <Box label="Form 10E acknowledgement" value={form} onChange={setForm} hint="Form No. 39 from tax year 2026-27. Nothing here files it." />
        <label className="text-2xs text-ps-label flex items-center gap-1.5 mt-5">
          <input type="checkbox" checked={newRegime} onChange={(e) => setNewRegime(e.target.checked)} />New regime in the year of receipt
        </label>
      </div>
      {kind === "compensation" && (
        <label className="text-2xs text-ps-label flex items-center gap-1.5">
          <input type="checkbox" checked={claimed} onChange={(e) => setClaimed(e.target.checked)} />
          It is voluntary-retirement money, and the exemption for it was claimed in this or another year
        </label>
      )}
      {kind !== "other" && asked.map((y) => (
        <div key={y} className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <Box label={`Total income of ${y}`} value={years[y]?.income ?? ""} onChange={(v) => set(y, { income: v })} />
          <label className={LABEL}>{`Regime in ${y}`}
            <Select value={years[y]?.regime ?? ""} onChange={(e) => set(y, { regime: e.target.value as Regime })} size="sm" className="mt-1">
              <option value="">Not stated</option><option value="new">New regime</option><option value="old">Old regime</option>
            </Select>
          </label>
        </div>
      ))}
      <Button size="sm" variant="outline" onClick={() => compute()} disabled={busy}>{busy ? "Computing…" : "Compute the relief"}</Button>
      {err && <Callout tone="problem">{err}</Callout>}
      {result && (
        <div className="space-y-2">
          {result.available
            ? <p className="text-xs text-ps-ink">Relief: <strong>{formatPaise(result.relief_paise ?? 0)}</strong>. The year&apos;s average rate is {result.receipt_year_rate_percent} and the earlier years&apos; is {result.average_rate_percent}.</p>
            : <Callout tone="attention">{result.blocked_reason || "The server did not say why there is no relief."}</Callout>}
          {result.per_year.map((y) => (
            <p key={y.fy} className="text-2xs text-ps-label">{y.fy}: tax of {formatPaise(y.tax_paise)} on {formatPaise(y.income_with_its_part_paise)}, {y.rate_percent}, {y.regime} regime.</p>
          ))}
          <GapList gaps={result.gaps ?? []} tone="withheld" title="What is not known" />
          {(result.notes ?? []).map((n, i) => <p key={i} className="text-2xs text-ps-label">{n}</p>)}
        </div>
      )}
    </section>
  );
}
