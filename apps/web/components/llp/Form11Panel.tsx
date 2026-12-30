"use client";

/** LLP Form 11, the annual return: the partners' record laid out in the form's own order, and what only the CA can say for the year (POST-A-614). */
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { toast } from "@/components/ui/use-toast";
import { usePermissions } from "@/lib/auth/AuthContext";
import { objectWithLists } from "@/lib/api/shape";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, unreadableBoxesSentence, type TypedBox } from "@/lib/money/rupeeInput";
import { boxOf, LLP, saveLlp, type CompoundingRow, type Form11, type PenaltyRow } from "@/lib/llp/llpAnnual";
import { FilingFacts, HowToFile } from "./FilingFacts";
import { useLlpForm } from "./useLlpForm";
import type { Body } from "@/lib/api/contract";

const NAME = "LLP Form 11";
const shape = (data: unknown) => objectWithLists<Form11>(data, "partners", "summary", "gaps", "steps");
type Figures = Record<string, { agreed: string; received: string }>;

export function Form11Panel({ clientId, year }: { clientId: string; year: string }) {
  const { can } = usePermissions();
  const mayWrite = can("mca", "write");
  const { form, error, saving, load, save } = useLlpForm<Form11>(clientId, "form-11", year, shape);
  const [figures, setFigures] = useState<Figures>({});
  const [penalties, setPenalties] = useState<PenaltyRow[]>([]);
  const [compounding, setCompounding] = useState<CompoundingRow[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const dates = useDateProblems();

  useEffect(() => {
    if (!form) return;
    const said = form.answers.partner_figures ?? {};
    setFigures(Object.fromEntries(form.partners.map((p) => [p.id, { agreed: boxOf(said[p.id]?.obligation_paise), received: boxOf(said[p.id]?.received_paise) }])));
    setPenalties(form.answers.penalties ?? []);
    setCompounding(form.answers.compounding ?? []);
    setErr(null);
  }, [form]);

  if (error) return <Callout tone="problem" title="Form 11 could not be prepared">{error} <Button variant="outline" size="sm" onClick={load}>Try again</Button></Callout>;
  if (!form) return <LoadingRegion label="Preparing Form 11"><SkeletonText lines={6} /></LoadingRegion>;

  async function keep() {
    if (!form) return;
    if (dates.first) { dates.refuseWith(setErr); return; }
    const boxes = form.partners.flatMap((p): TypedBox[] => [[`${p.name}, agreed`, figures[p.id]?.agreed ?? ""], [`${p.name}, received`, figures[p.id]?.received ?? ""]]);
    const unreadable = unreadableBoxesSentence(boxes);
    if (unreadable) { setErr(unreadable); return; }
    if (penalties.some((r) => !r.on || !r.section.trim() || !r.offence.trim() || !r.penalty.trim())) { setErr("Penalties: fill every box of the row, or take the row out."); return; }
    if (compounding.some((r) => !r.section.trim() || !r.offence.trim())) { setErr("Compounding: give the section and the offence, or take the row out."); return; }
    const typedSum = (text: string) => (text.trim() ? paiseFromRupeeInput(text) : null);
    const said = Object.fromEntries(Object.entries(figures).filter(([, v]) => v.agreed.trim() || v.received.trim())
      .map(([id, v]) => [id, { obligation_paise: typedSum(v.agreed), received_paise: typedSum(v.received) }]));
    const refusal = await save(() => saveLlp(LLP["form-11"](clientId, year), "PUT", {
      partner_figures: said, penalties, compounding: compounding.map((r) => ({ ...r, compounded_on: r.compounded_on || null })),
    } satisfies Body<"PUT /api/llp/{client_id}/form-11">));
    setErr(refusal);
    if (!refusal) toast({ title: "Form 11 saved." });
  }
  const figure = (id: string, key: "agreed" | "received", label: string) => (
    <Input size="sm" inputMode="decimal" aria-label={label} disabled={!mayWrite} className="w-32 text-right" value={figures[id]?.[key] ?? ""}
      onChange={(e) => setFigures((was) => ({ ...was, [id]: { ...(was[id] ?? { agreed: "", received: "" }), [key]: e.target.value } }))} />
  );
  const change = <T,>(set: (make: (was: T[]) => T[]) => void, at: number, part: Partial<T>) => set((was) => was.map((row, i) => (i === at ? { ...row, ...part } : row)));

  return (
    <div className="space-y-6">
      <FilingFacts name={NAME} form={form} />
      <section aria-label="Partners in the year" className="space-y-2">
        <h4 className="text-sm font-semibold text-ps-ink">Partners from {formatDate(form.from)} to {formatDate(form.to)}</h4>
        <p className="text-xs text-ps-label">The portal fills these in from the LLP&apos;s earlier filings. If it shows something else, a Form 3 or Form 4 was missed. Type a figure on the right only if it was different on the last day of the year.</p>
        <div className="ps-table-scroll rounded-lg border border-ps-border bg-white">
          <table className="w-full text-sm">
            <thead><tr className="bg-ps-bg text-left text-xs text-ps-label">
              <th className="px-3 py-2">Partner</th><th className="px-3 py-2">From</th><th className="px-3 py-2">Left</th><th className="px-3 py-2 text-right">Agreed</th><th className="px-3 py-2 text-right">Received</th>
              <th className="px-3 py-2">Agreed that day (₹)</th><th className="px-3 py-2">Received by that day (₹)</th>
            </tr></thead>
            <tbody>
              {form.partners.map((p) => (
                <tr key={p.id} className="border-t border-ps-border">
                  <td className="px-3 py-2"><span className="font-medium text-ps-ink">{p.name}</span>{p.designated && <span className="block text-xs text-ps-label">Designated partner</span>}</td>
                  <td className="px-3 py-2">{formatDate(p.appointed_on)}</td><td className="px-3 py-2">{formatDate(p.ceased_on)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{formatPaise(p.obligation_paise)}</td><td className="px-3 py-2 text-right tabular-nums">{formatPaise(p.received_paise)}</td>
                  <td className="px-3 py-2">{figure(p.id, "agreed", `Agreed by ${p.name} at the year end`)}</td><td className="px-3 py-2">{figure(p.id, "received", `Received from ${p.name} by the year end`)}</td>
                </tr>
              ))}
              <tr className="border-t border-ps-border bg-ps-bg font-medium">
                <td className="px-3 py-2" colSpan={3}>On the last day: {form.partner_count} {form.partner_count === 1 ? "partner" : "partners"}, {form.designated_count} designated</td>
                <td className="px-3 py-2 text-right tabular-nums">{formatPaise(form.obligation_paise)}</td><td className="px-3 py-2 text-right tabular-nums">{formatPaise(form.received_paise)}</td><td colSpan={2} />
              </tr>
            </tbody>
          </table>
        </div>
      </section>
      <section aria-label="Summary of partners" className="space-y-2">
        <h4 className="text-sm font-semibold text-ps-ink">Summary of partners on the last day of the year</h4>
        <div className="ps-table-scroll rounded-lg border border-ps-border bg-white">
          <table className="w-full text-sm">
            <thead><tr className="bg-ps-bg text-left text-xs text-ps-label">
              <th className="px-3 py-2">Kind</th><th className="px-3 py-2 text-right">Partners</th><th className="px-3 py-2 text-right">Designated, resident in India</th><th className="px-3 py-2 text-right">Other designated</th><th className="px-3 py-2 text-right">Total</th>
            </tr></thead>
            <tbody>{form.summary.map((r) => (
              <tr key={r.key} className="border-t border-ps-border tabular-nums">
                <td className="px-3 py-1.5">{r.label}</td><td className="px-3 py-1.5 text-right">{r.partners}</td><td className="px-3 py-1.5 text-right">{r.designated_resident}</td>
                <td className="px-3 py-1.5 text-right">{r.designated_others}</td><td className="px-3 py-1.5 text-right">{r.total}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        <p className="text-sm text-ps-body">Turnover of the year is {formatPaise(form.turnover_paise)}, so &ldquo;turnover exceeds ₹5 crore&rdquo; is {form.turnover_above_five_crore ? "Yes" : "No"}.</p>
        <p className="text-sm text-ps-body">Certified by: {form.certified_by.words} <span className="block text-xs text-ps-label">{form.certified_by.rule}</span></p>
      </section>
      <section aria-label="Penalties and compounding" className="space-y-3">
        <h4 className="text-sm font-semibold text-ps-ink">Penalties and offences compounded in the year</h4>
        {penalties.map((r, i) => (
          <div key={i} className="grid items-center gap-2 sm:grid-cols-[1fr_1fr_2fr_1fr_auto]">
            <Select size="sm" aria-label={`Penalty ${i + 1}, on whom`} disabled={!mayWrite} value={r.on} onChange={(e) => change(setPenalties, i, { on: e.target.value })}>
              <option value="">On whom</option><option value="llp">The LLP</option>{form.partners.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
            <Input size="sm" aria-label={`Penalty ${i + 1}, section`} placeholder="Section" disabled={!mayWrite} value={r.section} onChange={(e) => change(setPenalties, i, { section: e.target.value })} />
            <Input size="sm" aria-label={`Penalty ${i + 1}, offence`} placeholder="Offence" disabled={!mayWrite} value={r.offence} onChange={(e) => change(setPenalties, i, { offence: e.target.value })} />
            <Input size="sm" aria-label={`Penalty ${i + 1}, what was imposed`} placeholder="What was imposed" disabled={!mayWrite} value={r.penalty} onChange={(e) => change(setPenalties, i, { penalty: e.target.value })} />
            {mayWrite && <Button variant="ghost" size="sm" aria-label={`Take out penalty ${i + 1}`} onClick={() => setPenalties((was) => was.filter((_, at) => at !== i))}>Take out</Button>}
          </div>
        ))}
        {compounding.map((r, i) => (
          <div key={i} className="grid items-center gap-2 sm:grid-cols-[1fr_2fr_1fr_auto]">
            <Input size="sm" aria-label={`Compounding ${i + 1}, section`} placeholder="Section" disabled={!mayWrite} value={r.section} onChange={(e) => change(setCompounding, i, { section: e.target.value })} />
            <Input size="sm" aria-label={`Compounding ${i + 1}, offence`} placeholder="Offence" disabled={!mayWrite} value={r.offence} onChange={(e) => change(setCompounding, i, { offence: e.target.value })} />
            <DateInput aria-label={`Compounding ${i + 1}, date`} disabled={!mayWrite} value={r.compounded_on ?? ""} onStateChange={dates.watch(`compounded-${i}`, `Compounding ${i + 1}, date`)}
              onChange={(day) => change(setCompounding, i, { compounded_on: day })} size="sm" />
            {mayWrite && <Button variant="ghost" size="sm" aria-label={`Take out compounding ${i + 1}`} onClick={() => setCompounding((was) => was.filter((_, at) => at !== i))}>Take out</Button>}
          </div>
        ))}
        {mayWrite && (
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" size="sm" onClick={() => setPenalties((was) => [...was, { on: "", section: "", offence: "", penalty: "" }])}>Add a penalty</Button>
            <Button variant="outline" size="sm" onClick={() => setCompounding((was) => [...was, { section: "", offence: "", compounded_on: null }])}>Add an offence compounded</Button>
          </div>
        )}
      </section>
      {err && <Callout tone="problem">{err}</Callout>}
      {mayWrite && <Button disabled={saving} onClick={keep}>{saving ? "Saving…" : "Save Form 11"}</Button>}
      <HowToFile name={NAME} form={form} />
    </div>
  );
}
