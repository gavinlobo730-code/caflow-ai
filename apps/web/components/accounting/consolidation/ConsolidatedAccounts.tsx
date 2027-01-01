"use client";

/**
 * A CLIENT'S CONSOLIDATED ACCOUNTS (POST-B-191, POST-A-982): the companies of its group, what is stated for each for the year, what is taken out between them, and the statements.
 *
 * Nothing here posts to a ledger. While anything is missing there are no statements, and what is missing is listed by company: a group with a company left out by
 * accident is not the group. What only the cash flow statement needs is listed apart and holds back that statement alone. The same component is the report in Reports, where the forms are not offered.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import ReportExportButtons from "@/components/accounting/ReportExportButtons";
import { GroupAdjustments } from "@/components/accounting/consolidation/GroupAdjustments";
import { GroupMembers } from "@/components/accounting/consolidation/GroupMembers";
import { GroupStatements } from "@/components/accounting/consolidation/GroupStatements";
import { Callout } from "@/components/ui/callout";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { ErrorState } from "@/components/ui/states";
import { consolidationApi, type GroupOf, type GroupYear } from "@/lib/api/consolidation";
import { failureSentence } from "@/lib/api/failureSentence";
import { objectWithLists } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";

export function ConsolidatedAccounts({ clientId, financialYear, onFinancialYearChange }: { clientId: string; financialYear: string; onFinancialYearChange: (year: string) => void }) {
  const mayWrite = usePermissions().can("accounting", "write");
  const [group, setGroup] = useState<GroupOf | null>(null);
  const [year, setYear] = useState<GroupYear | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const asked = useRef(0);

  const load = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    const mine = ++asked.current;
    setProblem(null);
    try {
      const [who, what] = await Promise.all([consolidationApi.group(clientId), consolidationApi.statements(clientId, financialYear)]);
      if (mine !== asked.current) return;
      if (!who.success || !who.data) throw new Error(who.error ?? "The group could not be read.");
      if (!what.success || !what.data) throw new Error(what.error ?? "The group could not be worked out.");
      setGroup(objectWithLists<GroupOf>(who.data, "members", "years", "currencies"));
      setYear(objectWithLists<GroupYear>(what.data, "problems", "notes", "members", "left_out", "adjustments", "not_in_it", "cash_flow_problems", "cash_flow_notes"));
    } catch (e) {
      if (mine !== asked.current) return;
      setYear(null);
      setProblem(failureSentence(e, "The group could not be worked out.", "read"));
    }
  }, [clientId, financialYear]);
  useEffect(() => { void load(); }, [load]);

  const current = year?.financial_year === financialYear ? year : null;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="max-w-2xl">
          <h2 className="text-sm font-semibold text-ps-ink">Consolidated accounts</h2>
          <p className="text-2xs text-ps-label mt-0.5">
            One balance sheet, statement of profit and loss and cash flow statement for the client, the companies it controls (AS 21), its associates (AS 23) and the companies it controls with
            others (AS 27), under section 129(3) of the Companies Act. The client&apos;s own books and statements are not changed.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <FinancialYearPicker value={financialYear} onChange={onFinancialYearChange} ariaLabel="Year of the consolidated accounts" />
          {current?.ready && <ReportExportButtons clientId={clientId} formats={["pdf", "xlsx"]} download={(format) => consolidationApi.download(clientId, financialYear, format)} />}
        </div>
      </div>
      {problem && <ErrorState title="The consolidated accounts did not load" message={problem} onRetry={() => void load()} />}
      {!problem && (!group || !current) && <LoadingRegion label="Working out the group"><SkeletonText lines={6} /></LoadingRegion>}
      {!problem && group && current && (
        <>
          <GroupMembers clientId={clientId} financialYear={financialYear} group={group} year={current} mayWrite={mayWrite} onChanged={load} />
          {current.problems.length > 0 && (
            <Callout tone="attention" title="What is needed before the group can be added up">
              <ul className="space-y-1">{current.problems.map((p) => <li key={`${p.member_id}-${p.words}`}><span className="font-medium">{p.name}:</span> {p.words}</li>)}</ul>
            </Callout>
          )}
          {current.statements && current.cash_flow_problems.length > 0 && (
            <Callout tone="withheld" title="What is needed before there can be a cash flow statement">
              <ul className="space-y-1">{current.cash_flow_problems.map((p) => <li key={`${p.member_id}-${p.words}`}><span className="font-medium">{p.name}:</span> {p.words}</li>)}</ul>
            </Callout>
          )}
          {!current.no_members && <GroupAdjustments clientId={clientId} financialYear={financialYear} group={group} adjustments={current.adjustments} mayWrite={mayWrite} onChanged={load} />}
          {current.statements && (
            <section className="bg-white rounded-xl border border-ps-border p-4 space-y-4 shadow-sm" aria-label="Consolidated statements">
              <GroupStatements year={{ ...current, statements: current.statements }} />
              <Said title="Read with the statements" lines={[
                ...current.notes, ...current.cash_flow_notes, ...current.left_out.map((x) => `${x.name} is not consolidated. ${x.ground} ${x.reason}`), ...(current.no_year_before ? [current.no_year_before] : []),
              ]} />
              <Said title="What is not in them" lines={current.not_in_it} />
            </section>
          )}
        </>
      )}
    </div>
  );
}

function Said({ title, lines }: { title: string; lines: string[] }) {
  if (lines.length === 0) return null;
  return (
    <div>
      <h4 className="text-xs font-semibold text-ps-ink">{title}</h4>
      <ul className="mt-1 space-y-1 text-2xs text-ps-label list-disc pl-4">{lines.map((x) => <li key={x}>{x}</li>)}</ul>
    </div>
  );
}
