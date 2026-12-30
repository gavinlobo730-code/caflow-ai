"use client";

/** LLP Form 8, the Statement of Account and Solvency: the year-end statements in the form's own lines, and what the books do not say (POST-A-614). */
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { toast } from "@/components/ui/use-toast";
import { usePermissions } from "@/lib/auth/AuthContext";
import { objectWithLists } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, unreadableBoxesSentence, type TypedBox } from "@/lib/money/rupeeInput";
import { boxOf, LLP, saidFrom, saidText, saveLlp, type Form8, type Form8Answers, type FormLine, type Turnover } from "@/lib/llp/llpAnnual";
import { FilingFacts, HowToFile } from "./FilingFacts";
import { useLlpForm } from "./useLlpForm";
import type { Body } from "@/lib/api/contract";

const NAME = "LLP Form 8";
const shape = (data: unknown) => objectWithLists<Form8>(data, "lines", "accounts", "turnover_kinds", "said", "gaps", "steps", "totals", "appropriation");

const SIDES: readonly (readonly [FormLine["side"], string])[] = [["liability", "Contribution and liabilities"], ["asset", "Assets"], ["income", "Income"], ["expense", "Expenses"]];

interface Draft {
  lines: Record<string, string>; now: Record<string, string>; before: Record<string, string>; able: string; charges: string; contingent: string; rows: { description: string; amount: string }[];
  toPartners: string; toPartnersBefore: string;
}

/** What went to the partners is typed as a plain amount: of a year's loss it is the part of the loss they bore, which the form takes as a minus. */
const unsigned = (recorded: number | null | undefined) => boxOf(recorded === null || recorded === undefined ? recorded : Math.abs(recorded));

function draftOf(a: Form8Answers): Draft {
  const boxes = (kinds: Turnover | undefined) => Object.fromEntries(Object.entries(kinds ?? {}).map(([k, v]) => [k, boxOf(v)]));
  return {
    lines: { ...(a.account_lines ?? {}) }, now: boxes(a.turnover), before: boxes(a.turnover_before), able: saidText(a.able_to_pay), charges: saidText(a.charges_filed), contingent: saidText(a.has_contingent),
    rows: (a.contingent ?? []).map((r) => ({ description: r.description, amount: boxOf(r.amount_paise) })), toPartners: unsigned(a.to_partners_paise), toPartnersBefore: unsigned(a.to_partners_before_paise),
  };
}

export function Form8Panel({ clientId, year }: { clientId: string; year: string }) {
  const { can } = usePermissions();
  const mayWrite = can("mca", "write");
  const { form, error, saving, load, save } = useLlpForm<Form8>(clientId, "form-8", year, shape);
  const [d, setD] = useState<Draft>(() => draftOf({}));
  const [err, setErr] = useState<string | null>(null);
  const [everyAccount, setEveryAccount] = useState(false);
  useEffect(() => { if (form) { setD(draftOf(form.answers)); setErr(null); } }, [form]);

  if (error) return <Callout tone="problem" title="Form 8 could not be prepared">{error} <Button variant="outline" size="sm" onClick={load}>Try again</Button></Callout>;
  if (!form) return <LoadingRegion label="Preparing Form 8"><SkeletonText lines={8} /></LoadingRegion>;

  const label = Object.fromEntries(form.lines.map((l) => [l.key, l.label]));
  const accounts = form.accounts.filter((a) => a.choices.length > 0 && (everyAccount || !a.line || a.chosen));
  const [now, before] = form.totals;
  const lossNow = now.profit_after_tax_paise < 0, lossBefore = before.profit_after_tax_paise < 0;

  async function keep() {
    if (!form) return;
    const boxes: TypedBox[] = [
      ...form.turnover_kinds.flatMap((k): TypedBox[] => [[`${k.label}, this year`, d.now[k.key] ?? ""], [`${k.label}, last year`, d.before[k.key] ?? ""]]),
      ["To the partners, this year", d.toPartners], ["To the partners, last year", d.toPartnersBefore], ...d.rows.map((r, i): TypedBox => [`Contingent liability ${i + 1}`, r.amount]),
    ];
    const unreadable = unreadableBoxesSentence(boxes);
    if (unreadable) { setErr(unreadable); return; }
    if (d.contingent === "yes" && d.rows.some((r) => !r.description.trim() || !r.amount.trim())) { setErr("Contingent liabilities: give each a description and an amount, or take the row out."); return; }
    const typedSum = (text: string, loss = false) => { const p = text.trim() ? paiseFromRupeeInput(text) : null; return p !== null && loss ? 0 - p : p; };
    const kinds = (typed: Record<string, string>) => Object.fromEntries(form.turnover_kinds.map((k) => [k.key, typedSum(typed[k.key] ?? "")]));
    const refusal = await save(() => saveLlp(LLP["form-8"](clientId, year), "PUT", {
      account_lines: Object.fromEntries(Object.entries(d.lines).filter(([, line]) => line)), turnover: kinds(d.now), turnover_before: kinds(d.before), able_to_pay: saidFrom(d.able), charges_filed: saidFrom(d.charges),
      has_contingent: saidFrom(d.contingent), contingent: d.contingent === "yes" ? d.rows.map((r) => ({ description: r.description.trim(), amount_paise: typedSum(r.amount) as number })) : [],
      to_partners_paise: typedSum(d.toPartners, lossNow), to_partners_before_paise: typedSum(d.toPartnersBefore, lossBefore),
    } satisfies Body<"PUT /api/llp/{client_id}/form-8">));
    setErr(refusal);
    if (!refusal) toast({ title: "Form 8 saved." });
  }
  const yesNo = (key: "able" | "charges" | "contingent", text: string) => (
    <Field label={text}>
      <Select value={d[key]} disabled={!mayWrite} onChange={(e) => setD((was) => ({ ...was, [key]: e.target.value }))}><option value="">Not said yet</option><option value="yes">Yes</option><option value="no">No</option></Select>
    </Field>
  );
  const row = (at: number, part: Partial<Draft["rows"][number]>) => setD((was) => ({ ...was, rows: was.rows.map((r, i) => (i === at ? { ...r, ...part } : r)) }));

  return (
    <div className="space-y-6">
      <FilingFacts name={NAME} form={form} />
      <section aria-label="Lines waiting for the CA" className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-sm font-semibold text-ps-ink">{everyAccount ? "Which line each account is on" : "Accounts that need a line"}</h4>
          <Button variant="ghost" size="sm" onClick={() => setEveryAccount((was) => !was)}>{everyAccount ? "Show only those that need one" : "Show every account"}</Button>
        </div>
        {accounts.length === 0 ? <p className="text-sm text-ps-label">Every account has its line on the form.</p> : (
          <ul className="divide-y divide-ps-border rounded-lg border border-ps-border bg-white">{accounts.map((a) => (
            <li key={a.account_id} className="grid items-center gap-2 px-3 py-2 text-sm sm:grid-cols-[2fr_1fr_2fr]">
              <span><span className="font-medium text-ps-ink">{a.name}</span>{a.asks && <span className="block text-xs text-ps-label">{a.asks}</span>}</span>
              <span className="tabular-nums sm:text-right">{formatPaise(a.paise)}{a.year !== form.financial_year && <span className="block text-xs text-ps-label">in {a.year} only</span>}</span>
              <Select size="sm" aria-label={`Line of the form for ${a.name}`} disabled={!mayWrite} value={d.lines[a.account_id] ?? a.line ?? ""}
                onChange={(e) => setD((was) => ({ ...was, lines: { ...was.lines, [a.account_id]: e.target.value } }))}>
                <option value="">Choose the line</option>{a.choices.map((key) => <option key={key} value={key}>{label[key] ?? key}</option>)}
              </Select>
            </li>
          ))}</ul>
        )}
      </section>
      <section aria-label="The Statement" className="space-y-2">
        <h4 className="text-sm font-semibold text-ps-ink">The Statement as at {formatDate(form.as_at)}</h4>
        <div className="ps-table-scroll rounded-lg border border-ps-border bg-white">
          <table className="w-full text-sm">
            <thead><tr className="bg-ps-bg text-left text-xs text-ps-label"><th className="px-3 py-2">Line</th><th className="px-3 py-2 text-right">FY {form.financial_year}</th><th className="px-3 py-2 text-right">FY {form.year_before}</th></tr></thead>
            {SIDES.map(([side, heading]) => (
              <tbody key={side}>
                <tr className="border-t border-ps-border bg-ps-bg"><th scope="colgroup" colSpan={3} className="px-3 py-1.5 text-left text-xs font-semibold text-ps-ink">{heading}</th></tr>
                {form.lines.filter((l) => l.side === side).map((l) => (
                  <tr key={l.key} className="border-t border-ps-border">
                    <td className="px-3 py-1.5">{l.label}</td><td className="px-3 py-1.5 text-right tabular-nums">{formatPaise(l.now_paise)}</td><td className="px-3 py-1.5 text-right tabular-nums">{formatPaise(l.before_paise)}</td>
                  </tr>
                ))}
              </tbody>
            ))}
            <tbody>
              {([["Total of each side of the balance sheet", "liabilities_paise"], ["Profit before tax", "profit_before_tax_paise"], ["Profit after tax", "profit_after_tax_paise"]] as const).map(([text, key]) => (
                <tr key={key} className="border-t border-ps-border bg-ps-bg font-medium"><td className="px-3 py-2">{text}</td><td className="px-3 py-2 text-right tabular-nums">{formatPaise(now[key])}</td><td className="px-3 py-2 text-right tabular-nums">{formatPaise(before[key])}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        {form.first_statement && <p className="text-xs text-ps-label">The books hold nothing for {form.year_before}, so this is prepared as the LLP&apos;s first Statement. If it filed one before, bring that year&apos;s balances over first.</p>}
        {form.said.map((s) => <p key={s} className="text-xs text-ps-label">{s}</p>)}
      </section>
      <section aria-label="What the books do not say" className="space-y-3">
        <h4 className="text-sm font-semibold text-ps-ink">What the books do not say</h4>
        <div className="ps-table-scroll rounded-lg border border-ps-border bg-white">
          <table className="w-full text-sm">
            <thead><tr className="bg-ps-bg text-left text-xs text-ps-label"><th className="px-3 py-2">Turnover (₹)</th><th className="px-3 py-2">FY {form.financial_year}</th><th className="px-3 py-2">FY {form.year_before}</th></tr></thead>
            <tbody>{form.turnover_kinds.map((k) => (
              <tr key={k.key} className="border-t border-ps-border">
                <td className="px-3 py-1.5">{k.label}</td>
                <td className="px-3 py-1.5"><Input size="sm" inputMode="decimal" className="w-36 text-right" disabled={!mayWrite} aria-label={`${k.label}, this year`} value={d.now[k.key] ?? ""} onChange={(e) => setD((was) => ({ ...was, now: { ...was.now, [k.key]: e.target.value } }))} /></td>
                <td className="px-3 py-1.5"><Input size="sm" inputMode="decimal" className="w-36 text-right" disabled={!mayWrite} aria-label={`${k.label}, last year`} value={d.before[k.key] ?? ""} onChange={(e) => setD((was) => ({ ...was, before: { ...was.before, [k.key]: e.target.value } }))} /></td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={lossNow ? "Part of this year's loss borne by the partners' accounts (₹)" : "Part of this year's profit put to the partners' accounts (₹)"} hint={form.appropriation[0] ? `The rest, ${formatPaise(form.appropriation[0].to_reserves_paise)}, is in reserves and surplus.` : undefined}>
            <Input inputMode="decimal" disabled={!mayWrite} value={d.toPartners} onChange={(e) => setD((was) => ({ ...was, toPartners: e.target.value }))} />
          </Field>
          <Field label={lossBefore ? "The same of last year's loss (₹)" : "The same of last year's profit (₹)"}>
            <Input inputMode="decimal" disabled={!mayWrite} value={d.toPartnersBefore} onChange={(e) => setD((was) => ({ ...was, toPartnersBefore: e.target.value }))} />
          </Field>
          {yesNo("able", "Able to pay its debts in full as they fall due (the designated partners say this)")}
          {yesNo("charges", "Every charge created, changed or satisfied has been filed")}
          {yesNo("contingent", "Any contingent liability")}
        </div>
        {d.contingent === "yes" && (
          <div className="space-y-2">
            {d.rows.map((r, i) => (
              <div key={i} className="grid items-center gap-2 sm:grid-cols-[3fr_1fr_auto]">
                <Input size="sm" aria-label={`Contingent liability ${i + 1}, what it is`} placeholder="What it is" disabled={!mayWrite} value={r.description} onChange={(e) => row(i, { description: e.target.value })} />
                <Input size="sm" inputMode="decimal" aria-label={`Contingent liability ${i + 1}, amount`} placeholder="Amount (₹)" disabled={!mayWrite} value={r.amount} onChange={(e) => row(i, { amount: e.target.value })} />
                {mayWrite && <Button variant="ghost" size="sm" aria-label={`Take out contingent liability ${i + 1}`} onClick={() => setD((was) => ({ ...was, rows: was.rows.filter((_, at) => at !== i) }))}>Take out</Button>}
              </div>
            ))}
            {mayWrite && <Button variant="outline" size="sm" onClick={() => setD((was) => ({ ...was, rows: [...was.rows, { description: "", amount: "" }] }))}>Add a contingent liability</Button>}
          </div>
        )}
      </section>
      <Callout tone={form.audit.needed === null ? "attention" : "note"} title="Audit">{form.audit.words} {form.audit.rule}</Callout>
      {err && <Callout tone="problem">{err}</Callout>}
      {mayWrite && <Button disabled={saving} onClick={keep}>{saving ? "Saving…" : "Save Form 8"}</Button>}
      <HowToFile name={NAME} form={form} />
    </div>
  );
}
