"use client";

/**
 * A STATEMENT BY THE CLIENT'S OWN GROUPS OF ACCOUNTS (POST-B-189): the trial balance, the profit and loss or the balance sheet for the dates its own screen has chosen, as groups that open into
 * their sub-groups and accounts. Every figure and every total is the server's, from the same reading the ordinary statement is drawn from; what the law prints is not changed by a group.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { ChevronDown, ChevronRight, Download } from "lucide-react";
import { Callout } from "@/components/ui/callout";
import { downloadCsv } from "@/components/ui/data-table";
import { EmptyState, ErrorState } from "@/components/ui/states";
import { StatementSkeleton } from "@/components/ui/skeleton";
import { chartGroupsApi, type AccountKind, type GroupedStatement, type GroupedStatementName } from "@/lib/api/chartGroups";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { fmt } from "@/components/accounting/books/shared";
import { everyGroup, groupRowsForAFile, rowsDrawn } from "@/lib/reports/byGroup";
import { toCsv } from "@/lib/table/process";

const KINDS: AccountKind[] = ["Asset", "Liability", "Equity", "Revenue", "Expense"];
const CLOSING = [["total_debit_paise", "Debit"], ["total_credit_paise", "Credit"]] as const;
const PERIODIC = [["opening_debit_paise", "Opening Dr"], ["opening_credit_paise", "Opening Cr"], ["period_debit_paise", "Period Dr"], ["period_credit_paise", "Period Cr"], ["total_debit_paise", "Closing Dr"],
  ["total_credit_paise", "Closing Cr"]] as const;

/** Whether the statement in this address is asked for by group. It is in the address, so it can be linked and is kept by "My reports". */
export function useByGroup(): { byGroup: boolean; setByGroup: (on: boolean) => void } {
  const params = useSearchParams();
  const router = useRouter();
  return {
    byGroup: params.get("grouped") === "1",
    setByGroup: (on) => {
      const next = new URLSearchParams(params.toString());
      if (on) next.set("grouped", "1"); else next.delete("grouped");
      router.replace(`?${next.toString()}`, { scroll: false });
    },
  };
}

export function ByGroupSwitch({ value, onChange, plain }: { value: boolean; onChange: (on: boolean) => void; plain: string }) {
  const chip = (on: boolean) => `px-2.5 py-1 text-xs ${on ? "bg-ps-muted font-medium text-ps-ink" : "bg-white text-ps-label hover:text-ps-body"}`;
  return (
    <div role="group" aria-label="How the accounts are laid out" className="inline-flex overflow-hidden rounded border border-ps-border">
      <button type="button" aria-pressed={!value} onClick={() => onChange(false)} className={chip(!value)}>{plain}</button>
      <button type="button" aria-pressed={value} onClick={() => onChange(true)} className={`border-l border-ps-border ${chip(value)}`}>By group</button>
    </div>
  );
}

export function StatementByGroup({ clientId, what, columns, basis, ready, onDrillDown }: {
  clientId: string;
  what: GroupedStatementName;
  /** The windows the statement's own screen chose. A trial balance has one. */
  columns: { label: string; start: string; end: string }[];
  basis: string;
  ready: boolean;
  onDrillDown: (accountId: string) => void;
}) {
  const [answer, setAnswer] = useState<GroupedStatement | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const path = usePathname();
  const asked = JSON.stringify(columns.map((c) => ({ start: c.start, end: c.end })));

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder" || !ready) return;
    setProblem(null);
    try {
      const res = await chartGroupsApi.statement(clientId, what, JSON.parse(asked) as { start: string; end: string }[], basis);
      if (!res.success || !res.data) throw new Error(res.error ?? "The statement could not be read.");
      setAnswer(objectWithLists<GroupedStatement>(res.data, "rows", "totals"));
    } catch (e) {
      setAnswer(null);
      setProblem(failureSentence(e, "The statement could not be read.", "read"));
    }
  }, [clientId, what, asked, basis, ready]);
  useEffect(() => { setAnswer(null); void load(); }, [load]);
  useEffect(() => { setOpen(new Set()); }, [clientId]);

  const trial = what === "trial-balance";
  const periodic = trial && Boolean((answer?.totals ?? [])[0]?.start_date);
  const figures: { key: string; label: string }[] = trial ? (periodic ? PERIODIC : CLOSING).map(([key, label]) => ({ key, label })) : columns.map((c, i) => ({ key: String(i), label: c.label }));
  const drawn = useMemo(() => rowsDrawn(answer?.rows ?? [], open), [answer, open]);

  if (problem) return <ErrorState message={problem} onRetry={() => void load()} />;
  if (!answer) return <StatementSkeleton sections={2} rowsPerSection={3} />;
  if ((answer.rows ?? []).length === 0) return <EmptyState title="Nothing is posted in these dates" description="Record a sale, a purchase, a bank line or a journal for this client and it appears here once posted." />;

  const gap = trial ? (answer.totals ?? [])[0]?.period_gap : null;
  const total = (kind: AccountKind, i: number) => Number((answer.totals ?? [])[i]?.[kind] ?? 0);
  const groupsAt = `${path.split("/reports")[0].split("/accounting")[0]}/accounting?tab=coa&view=groups`;
  const cell = (n: number) => (n === 0 && trial ? "—" : fmt(n));
  return (
    <div className="space-y-3">
      {!answer.has_groups && (
        <Callout tone="note">This client has no groups yet, so each account stands by itself. <Link href={groupsAt} className="text-link underline">Make its groups</Link>.</Callout>
      )}
      {typeof gap === "string" && gap && <Callout tone="attention">{gap}</Callout>}
      <div className="flex flex-wrap items-center gap-3 text-xs print:hidden">
        <button type="button" onClick={() => setOpen(everyGroup(answer.rows ?? []))} className="text-link hover:underline">Open every group</button>
        <button type="button" onClick={() => setOpen(new Set())} className="text-link hover:underline">Close every group</button>
        <button type="button" onClick={() => downloadCsv(`${what}-by-group.csv`, toCsv(groupRowsForAFile(answer.rows ?? [], figures.map((f) => f.key)), [
          { key: "what", header: "Row", accessor: (r) => r.what }, { key: "code", header: "Code", accessor: (r) => r.code }, { key: "name", header: "Group or account", accessor: (r) => r.name },
          ...figures.map((f) => ({ key: f.key, header: `${f.label} (₹)`, accessor: (r: Record<string, string>) => r[f.key] ?? "" }))]))}
          className="inline-flex items-center gap-1 text-link hover:underline"><Download size={12} aria-hidden /> Save as a file</button>
      </div>
      <div className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm">
        <table className="w-full min-w-[560px] text-xs">
          <thead>
            <tr className="border-b border-ps-border bg-ps-bg text-3xs text-ps-label">
              <th className="px-4 py-2 text-left font-semibold">Group or account</th>
              {figures.map((f) => <th key={f.key} className="whitespace-nowrap px-4 py-2 text-right font-semibold">{f.label} (₹)</th>)}
            </tr>
          </thead>
          <tbody>
            {KINDS.map((kind) => {
              const rows = drawn.filter((r) => r.kind === kind);
              if (rows.length === 0) return null;
              return [
                <tr key={kind}><td colSpan={figures.length + 1} className="bg-ps-bg px-4 py-2 text-3xs font-semibold uppercase tracking-wide text-ps-body"><div>{answer.kinds?.[kind] ?? kind}</div></td></tr>,
                ...rows.map((r) => (
                  <tr key={`${r.row}-${r.id}`} className="border-t border-ps-border">
                    <td className="px-4 py-1.5" style={{ paddingLeft: `${16 + r.depth * 18}px` }}>
                      {r.row === "group" ? (
                        <button type="button" aria-expanded={open.has(r.id)} className="inline-flex items-center gap-1 text-left font-medium text-ps-ink hover:underline"
                          onClick={() => setOpen((was) => { const next = new Set(was); if (next.has(r.id)) next.delete(r.id); else next.add(r.id); return next; })}>
                          {open.has(r.id) ? <ChevronDown size={12} aria-hidden /> : <ChevronRight size={12} aria-hidden />}{r.name}
                        </button>
                      ) : r.id.startsWith("__") ? <span className="italic text-ps-body">{r.name}</span> : (
                        <button type="button" onClick={() => onDrillDown(r.id)} className="text-left text-ps-body hover:text-link hover:underline">{r.name}</button>
                      )}
                    </td>
                    {figures.map((f) => <td key={f.key} className={`px-4 py-1.5 text-right font-mono ${r.row === "group" ? "font-medium text-ps-ink" : "text-ps-label"}`}>{cell(r.figures[f.key] ?? 0)}</td>)}
                  </tr>
                )),
                trial ? null : (
                  <tr key={`${kind}-total`} className="border-t border-ps-border font-semibold">
                    <td className="px-4 py-2 text-ps-ink">Total {(answer.kinds?.[kind] ?? kind).toLowerCase()}</td>
                    {columns.map((c, i) => <td key={c.start + c.end} className="px-4 py-2 text-right font-mono text-ps-ink">{fmt(total(kind, i))}</td>)}
                  </tr>
                ),
              ];
            })}
          </tbody>
          <tfoot>
            {trial && (
              <tr className="border-t-2 border-ps-border-strong bg-ps-bg font-bold">
                <td className="px-4 py-3 text-ps-ink">Total</td>
                {figures.map((f) => <td key={f.key} className="px-4 py-3 text-right font-mono text-ps-ink">{fmt(Number((answer.totals ?? [])[0]?.[f.key] ?? 0))}</td>)}
              </tr>
            )}
            {what === "profit-loss" && (
              <tr className="border-t-2 border-ps-border-strong bg-ps-bg font-bold">
                <td className="px-4 py-3 text-ps-ink">Income less expenses</td>
                {columns.map((c, i) => <td key={c.start + c.end} className="px-4 py-3 text-right font-mono text-ps-ink">{fmt(Number((answer.totals ?? [])[i]?.net_profit_paise ?? 0))}</td>)}
              </tr>
            )}
          </tfoot>
        </table>
      </div>
      {what !== "profit-loss" && (answer.totals ?? []).some((t) => t.is_balanced === false) && <Callout tone="problem">The two sides do not agree. Check for entries that are not posted.</Callout>}
      <p className="text-2xs text-ps-hint">The groups are this client&apos;s own. They change no entry, and the statements in the Schedule III form are laid out by each account&apos;s own mapping.</p>
    </div>
  );
}
