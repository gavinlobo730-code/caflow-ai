"use client";

/**
 * WHAT EACH COST CENTRE OWNS, OWES AND HAS EARNED, UP TO A DAY (POST-B-182), from the lines tagged with it. It is asked for and not read by itself, because it goes through the whole ledger. The
 * last line is what the rest of the business has put in: a centre's own lines do not balance on their own, and the screen says why in the server's words.
 */
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Field, Select } from "@/components/ui/field";
import { costCentresApi, type CentreSheet } from "@/lib/api/costCentres";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { monthEndsPassed } from "@/lib/dates/periods";
import { formatPaise } from "@/lib/money/format";

const NUM = "py-1.5 pr-4 text-right tabular-nums";
const PARTS = [["asset", "What it owns"], ["liability", "What it owes"], ["equity", "Capital"]] as const;

export function CostCentreBalanceSheet({ clientId, parents }: { clientId: string; parents: { id: string; name: string }[] }) {
  const today = todayIstISO();
  const [asAt, setAsAt] = useState(today);
  const [under, setUnder] = useState("");
  const [sheet, setSheet] = useState<CentreSheet | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();

  async function show() {
    setProblem(null);
    try {
      const res = await costCentresApi.balanceSheet(clientId, asAt, under || null);
      if (!res.success || !res.data) throw new Error(res.error ?? "The balance sheet could not be read.");
      setSheet(objectWithLists<CentreSheet>(res.data, "lines", "columns"));
    } catch (e) {
      setSheet(null);
      setProblem(failureSentence(e, "The balance sheet could not be read.", "read"));
    }
  }

  return (
    <section className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm" aria-label="Balance sheet by cost centre">
      <h3 className="text-sm font-semibold text-ps-ink">Balance sheet by cost centre</h3>
      <div className="flex flex-wrap items-end gap-3">
        <Field label="As at">
          <Select size="sm" value={asAt} onChange={(e) => { setAsAt(e.target.value); setSheet(null); }}>
            <option value={today}>Today, {formatDate(today)}</option>
            {monthEndsPassed(24).filter((d) => d !== today).map((d) => <option key={d} value={d}>{formatDate(d)}</option>)}
          </Select>
        </Field>
        {parents.length > 0 && (
          <Field label="Which centres">
            <Select size="sm" value={under} onChange={(e) => { setUnder(e.target.value); setSheet(null); }}>
              <option value="">The ones at the top, each with those under it</option>
              {parents.map((p) => <option key={p.id} value={p.id}>The ones under {p.name}</option>)}
            </Select>
          </Field>
        )}
        <Button size="sm" flight={flight} onClick={() => show()}>Show it</Button>
      </div>
      {problem && <Callout tone="problem">{problem}</Callout>}
      {sheet && (sheet.lines ?? []).length === 0 && <p className="text-xs text-ps-label">Nothing is on the ledger up to {formatDate(sheet.as_at)}.</p>}
      {sheet && (sheet.lines ?? []).length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[620px] text-xs text-ps-body">
            <thead>
              <tr className="text-3xs uppercase tracking-wide text-ps-label bg-ps-bg">
                <th className="text-left font-medium py-2 px-2">As at {formatDate(sheet.as_at)}</th>
                {sheet.columns.map((c) => <th key={c.cost_centre_id ?? "none"} className="text-right font-medium py-2 pr-4">{c.name}</th>)}
                <th className="text-right font-medium py-2 pr-4">Together</th>
              </tr>
            </thead>
            <tbody>
              {PARTS.map(([kind, title]) => <Part key={kind} title={title} lines={sheet.lines.filter((l) => l.kind === kind)} columns={sheet.columns.length} />)}
              <Totals title="Result of earlier years" amounts={sheet.columns.map((c) => c.result_of_earlier_years_paise)} />
              <Totals title="Result of the year so far" amounts={sheet.columns.map((c) => c.result_of_the_year_paise)} />
              <Totals title="Put in by the rest of the business" amounts={sheet.columns.map((c) => c.owed_to_the_rest_paise)} strong />
            </tbody>
          </table>
        </div>
      )}
      {sheet && <p className="text-2xs text-ps-hint">{sheet.note} An amount below nil on the last line is what the centre has given the rest.</p>}
    </section>
  );
}

function Part({ title, lines, columns }: { title: string; lines: CentreSheet["lines"]; columns: number }) {
  if (lines.length === 0) return null;
  return (
    <>
      <tr className="border-t border-ps-border"><td colSpan={columns + 2} className="pt-2 pb-1 px-2 text-2xs font-semibold text-ps-ink"><div>{title}</div></td></tr>
      {lines.map((l) => (
        <tr key={l.account_id} className="border-t border-ps-border">
          <td className="py-1.5 px-2">{l.account_name}</td>
          {l.amounts_paise.map((a, i) => <td key={i} className={NUM}>{a ? formatPaise(a) : "—"}</td>)}
          <td className={NUM}>{formatPaise(l.total_paise)}</td>
        </tr>
      ))}
    </>
  );
}

function Totals({ title, amounts, strong = false }: { title: string; amounts: number[]; strong?: boolean }) {
  return (
    <tr className={`border-t border-ps-border ${strong ? "font-medium text-ps-ink" : ""}`}>
      <td className="py-1.5 px-2">{title}</td>
      {amounts.map((a, i) => <td key={i} className={NUM}>{formatPaise(a)}</td>)}
      <td className={NUM}>{formatPaise(amounts.reduce((sum, a) => sum + a, 0))}</td>
    </tr>
  );
}
