"use client";

/**
 * THE GROUP'S BALANCE SHEET AND STATEMENT OF PROFIT AND LOSS (POST-B-191), with a column for each company and one for what consolidation takes out or adds, so that
 * a figure of the group can be followed back to the books it came from. Every figure and every total is served; nothing is added up here.
 */
import { useState } from "react";
import { Callout } from "@/components/ui/callout";
import type { GroupStatement, GroupYear, StatementRow, StatementSection } from "@/lib/api/consolidation";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/services/formatting";

const NUM = "py-1.5 pr-4 text-right tabular-nums whitespace-nowrap";
const HEAD = "text-right font-medium py-2 pr-4 whitespace-nowrap";
const perCent = (bps: number | null) => (bps === null ? "—" : `${(bps / 100).toFixed(2)}%`);
const figure = (paise: number | null | undefined) => (paise ? formatPaise(paise) : "—");

export function GroupStatements({ year }: { year: GroupYear & { statements: GroupStatement } }) {
  const [each, setEach] = useState(true);
  const s = year.statements;
  const columns = each ? s.columns : s.columns.filter((c) => c.key === "total");
  const before = year.no_year_before === null;
  const sheet = s.balance_sheet;
  const span = columns.length + (before ? 2 : 1);

  const line = (r: StatementRow, strong = false) => (
    <tr key={r.label} className={`border-t border-ps-border ${strong ? "font-medium text-ps-ink" : ""}`}>
      <td className="py-1.5 px-2">{r.label}</td>
      {columns.map((c) => <td key={c.key} className={`${NUM} ${c.key === "total" ? "text-ps-ink" : ""}`}>{figure(r.amounts[c.key])}</td>)}
      {before && <td className={NUM}>{figure(r.before_paise)}</td>}
    </tr>
  );
  const part = (label: string, amount: number, was: number | null) => (
    <tr key={label} className="text-ps-label">
      <td className="py-1 pl-6 pr-2">{label}</td>
      {columns.map((c) => <td key={c.key} className={NUM}>{c.key === "total" ? figure(amount) : ""}</td>)}
      {before && <td className={NUM}>{figure(was)}</td>}
    </tr>
  );
  const heading = (title: string) => <tr key={`h-${title}`} className="border-t border-ps-border bg-ps-bg"><td colSpan={span} className="py-2 px-2 text-2xs font-semibold text-ps-ink"><div>{title}</div></td></tr>;
  const sections = (of: StatementSection[]) => of.flatMap((x) => [
    <tr key={`s-${x.title}`} className="border-t border-ps-border"><td colSpan={span} className="pt-2 pb-1 px-2 text-2xs text-ps-label"><div>{x.title}</div></td></tr>,
    ...x.rows.flatMap((r) => [line(r), ...(r.parts ?? []).map((p) => part(p.label, p.amount_paise, p.before_paise))]),
    ...(x.total ? [line(x.total, true)] : []),
  ]);

  return (
    <div className="space-y-4">
      {sheet.out_of_balance_paise !== 0 && (
        <Callout tone="problem" title="The balance sheet does not balance">
          The two sides differ by {formatPaise(Math.abs(sheet.out_of_balance_paise))}, because one of the statements added up does not balance.
        </Callout>
      )}
      <label className="flex items-center gap-2 text-xs text-ps-body"><input type="checkbox" checked={each} onChange={(e) => setEach(e.target.checked)} />Show each company&apos;s column</label>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[640px] text-xs text-ps-body">
          <thead>
            <tr className="text-3xs uppercase tracking-wide text-ps-label bg-ps-bg">
              <th scope="col" className="text-left font-medium py-2 px-2">Year to {formatDate(year.to)}</th>
              {columns.map((c) => <th scope="col" key={c.key} className={HEAD}>{c.name}</th>)}
              {before && <th scope="col" className={HEAD}>Group, the year before</th>}
            </tr>
          </thead>
          <tbody>
            {heading("Equity and liabilities")}
            {sections(sheet.equity_and_liabilities)}
            {line(sheet.total_equity_and_liabilities, true)}
            {heading("Assets")}
            {sections(sheet.assets)}
            {line(sheet.total_assets, true)}
            {heading("Profit and loss")}
            {sections(s.profit_and_loss.sections)}
            {s.profit_and_loss.results.map((r) => line(r, true))}
          </tbody>
        </table>
      </div>
      {s.translation_reserve && s.translation_reserve.opening_paise !== null && (
        <p className="text-xs text-ps-body">
          Foreign currency translation reserve: {formatPaise(s.translation_reserve.opening_paise)} at the beginning of the year, {formatPaise(s.translation_reserve.movement_paise)} in it,{" "}
          {formatPaise(s.translation_reserve.closing_paise)} at its end (AS 11, paragraph 40 (b)).
        </p>
      )}
      <Enterprises rows={s.by_enterprise} />
    </div>
  );
}

function Enterprises({ rows }: { rows: GroupStatement["by_enterprise"] }) {
  return (
    <div className="overflow-x-auto">
      <h4 className="text-xs font-semibold text-ps-ink pb-1">Net assets and profit or loss, by enterprise</h4>
      <table className="w-full min-w-[560px] text-xs text-ps-body">
        <thead>
          <tr className="text-3xs uppercase tracking-wide text-ps-label bg-ps-bg">
            <th scope="col" className="text-left font-medium py-2 px-2">Name</th><th scope="col" className={HEAD}>Net assets</th><th scope="col" className={HEAD}>Of the whole</th>
            <th scope="col" className={HEAD}>Profit or loss</th><th scope="col" className={HEAD}>Of the whole</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.kind}-${r.name}`} className={`border-t border-ps-border ${r.kind === "total" ? "font-medium text-ps-ink" : ""}`}>
              <td className="py-1.5 px-2">{r.name}</td><td className={NUM}>{figure(r.net_assets_paise)}</td><td className={NUM}>{perCent(r.net_assets_bps)}</td>
              <td className={NUM}>{figure(r.profit_paise)}</td><td className={NUM}>{perCent(r.profit_bps)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
