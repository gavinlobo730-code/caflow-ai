"use client";

/**
 * TEAM PERFORMANCE (POST-B-344, migration 802): each member's work for a financial year as plain figures, counted by the server
 * for the caller's own clients. There is no combined score: the owner chose plain figures. A measure nothing in the product
 * records is named with why under the table, never shown as a zero, and a moment that was not recorded is counted apart.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type TeamAppraisal, type TeamPerformance, type TeamPerformanceMember } from "@/lib/api";
import { AppraisalDialog, appraisalSummary } from "@/components/team/Appraisals";
import { IncrementToPayrollDialog } from "@/components/team/IncrementToPayroll";
import { usePermissions } from "@/lib/auth/AuthContext";
import { arrayOrEmpty, objectOrNull } from "@/lib/api/shape";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { formatDate } from "@/lib/dates/format";
import { YearPicker } from "@/components/ui/year-picker";
import { PageHeader } from "@/components/ui/page-header";
import { LoadingRegion, Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";
import { pageFrameClass } from "@/components/ui/page-frame";

/** Minutes as hours and minutes, for a person to read. */
function hoursText(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h} h ${m} m` : `${h} h`;
}

function Cell({ main, sub }: { main: string; sub?: string }) {
  return (
    <td className="py-2 pr-4 align-top">
      <span className="text-ps-ink tabular-nums">{main}</span>
      {sub && <span className="block text-3xs text-ps-hint">{sub}</span>}
    </td>
  );
}

function tasksCell(m: TeamPerformanceMember) {
  const extra = [m.tasks_overdue ? `${m.tasks_overdue} overdue` : "", m.tasks_open ? `${m.tasks_open} open` : "",
                 m.tasks_done_when_unrecorded ? `${m.tasks_done_when_unrecorded} done, day not recorded` : ""].filter(Boolean);
  return <Cell main={m.tasks_due ? `${m.tasks_on_time} on time · ${m.tasks_late} late` : "—"}
               sub={m.tasks_due ? `${m.tasks_due} due${extra.length ? `; ${extra.join(", ")}` : ""}` : "none due"} />;
}

/** What a reviewer sent back, and how many times in all where one came back more than once. */
function sentBack(m: TeamPerformanceMember): string {
  if (!m.filings_sent_back) return "";
  const more = m.times_sent_back > m.filings_sent_back ? `, ${m.times_sent_back} times in all` : "";
  return `${m.filings_sent_back} sent back from review${more}`;
}

/** The member's hours on engagements that have an hour budget, and how many of those are over it. */
function budgetText(m: TeamPerformanceMember): string {
  if (!m.budgets_worked) return m.minutes_logged ? "none on an engagement with an hour budget" : "";
  const over = m.budgets_over ? `${m.budgets_over} over budget` : "none over budget";
  return `${hoursText(m.minutes_on_budgets)} on ${m.budgets_worked} with an hour budget; ${over}`;
}

function filingsCell(m: TeamPerformanceMember) {
  const extra = [m.filings_overdue ? `${m.filings_overdue} overdue` : "", m.filings_open ? `${m.filings_open} open` : "",
                 m.filings_filed_undated ? `${m.filings_filed_undated} filed, date not recorded` : "",
                 m.filings_not_required ? `${m.filings_not_required} not required` : "", sentBack(m)].filter(Boolean);
  return <Cell main={m.filings_due ? `${m.filings_on_time} on time · ${m.filings_late} late` : "—"}
               sub={m.filings_due ? `${m.filings_due} prepared or due${extra.length ? `; ${extra.join(", ")}` : ""}` : "none due"} />;
}

export default function TeamPerformancePage() {
  const [fy, setFy] = useState(() => financialYearChoicesAround()[0]);
  const [data, setData] = useState<TeamPerformance | null>(null);
  const [error, setError] = useState("");
  const ticket = useRef(0);
  // POST-A-589: the year's appraisals beside the figures, and the box a Partner records one in.
  const [appraisals, setAppraisals] = useState<Record<string, TeamAppraisal>>({});
  const [payrollNote, setPayrollNote] = useState("");
  const [appraising, setAppraising] = useState<TeamPerformanceMember | null>(null);
  const [carrying, setCarrying] = useState<TeamPerformanceMember | null>(null);
  const { can } = usePermissions();
  const waitsForPayroll = (a: TeamAppraisal | undefined) => Boolean(a?.increment_monthly_paise && a.increment_effective_from && !a.in_payroll) && can("payroll", "write");
  const [appraisalError, setAppraisalError] = useState("");
  useEffect(() => {
    let live = true;
    setAppraisals({}); setAppraisalError("");
    api.team.appraisals(fy).then((res) => {
      if (!live) return;
      if (!res?.success) { setAppraisalError(res?.error || "The year's appraisals could not be read."); return; }
      const d = objectOrNull<{ appraisals: TeamAppraisal[]; payroll_note: string }>(res.data);
      setAppraisals(Object.fromEntries(arrayOrEmpty<TeamAppraisal>(d?.appraisals).map((a) => [a.member_id, a])));
      setPayrollNote(String(d?.payroll_note ?? ""));
    }).catch((e) => { if (live) setAppraisalError(e instanceof Error ? e.message : "The year's appraisals could not be read."); });
    return () => { live = false; };
  }, [fy]);

  const load = useCallback(async () => {
    const mine = ++ticket.current;
    setError("");
    try {
      const res = await api.team.performance(fy);
      if (mine !== ticket.current) return;
      if (!res?.success) throw new Error(res?.error ?? "The team's figures did not load.");
      const d = objectOrNull<TeamPerformance>(res.data);
      setData(d ? { ...d, members: arrayOrEmpty(d.members), not_counted: arrayOrEmpty(d.not_counted) } : null);
    } catch (e) {
      if (mine !== ticket.current) return;
      setData(null);
      setError(e instanceof Error ? e.message : "The team's figures did not load.");
    }
  }, [fy]);

  useEffect(() => { setData(null); load(); }, [load]);

  const members = data?.members ?? [];

  return (
    <div className={pageFrameClass("data", "space-y-5")}>
      <PageHeader title="Team performance" back={{ href: "/team", label: "Team" }}
        subtitle="Each member's work for the year as plain figures, counted for the clients you can see. There is no combined score." />
      <div className="flex items-center gap-3">
        <YearPicker value={fy} onChange={setFy} size="sm" className="w-auto" />
        {data && <span className="text-xs text-ps-hint">Overdue as of {formatDate(data.as_of)}{data.scoped ? " · your clients only" : ""}</span>}
      </div>
      {error && <p role="alert" className="text-sm text-state-problem">{error}</p>}
      {appraisalError && <p role="alert" className="text-sm text-state-problem">{appraisalError} The figures below are unaffected.</p>}
      {data === null && !error ? (
        <LoadingRegion label="Counting the team's work">
          <Skeleton className="h-40 w-full" />
        </LoadingRegion>
      ) : data && members.length === 0 ? (
        <EmptyState title="No member to show" description="Invite the team from the Team page; each member's work appears here as it is assigned and done." />
      ) : data ? (
        <div className="bg-white rounded-xl border border-ps-border overflow-x-auto shadow-sm">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-ps-label border-b border-ps-border bg-ps-bg">
                <th className="py-2 px-4 font-medium">Member</th>
                <th className="py-2 pr-4 font-medium">Tasks due in the year</th>
                <th className="py-2 pr-4 font-medium">Filings they prepare</th>
                <th className="py-2 pr-4 font-medium">How long work waited</th>
                <th className="py-2 pr-4 font-medium">Hours logged</th>
                <th className="py-2 pr-4 font-medium">Clients</th>
                <th className="py-2 pr-4 font-medium">Late on their clients</th>
                <th className="py-2 pr-4 font-medium">Appraisal</th>
              </tr>
            </thead>
            <tbody>
              {members.map((m) => (
                <tr key={m.user_id} className="border-b border-ps-border/60">
                  <td className="py-2 px-4 align-top">
                    <span className="text-ps-ink font-medium">{m.name || m.email}</span>
                    <span className="block text-3xs text-ps-hint">{m.role}{m.is_active ? "" : " · no longer active"}</span>
                  </td>
                  {tasksCell(m)}
                  {filingsCell(m)}
                  <Cell main={m.wait_median_days == null ? "—" : `${m.wait_median_days} days`}
                        sub={m.wait_measured || m.wait_unmeasured
                          ? `median of ${m.wait_measured}${m.wait_unmeasured ? `; ${m.wait_unmeasured} with no start recorded` : ""}`
                          : "nothing completed"} />
                  <Cell main={hoursText(m.minutes_logged)} sub={budgetText(m) || undefined} />
                  <Cell main={String(m.clients_carried)} />
                  <Cell main={`${m.client_filings_late} late`}
                        sub={m.client_filings_overdue ? `${m.client_filings_overdue} still overdue` : undefined} />
                  <td className="py-2 pr-4 align-top">
                    <span className="text-ps-ink">{appraisalSummary(appraisals[m.user_id]).main}</span>
                    <span className="block text-3xs text-ps-hint">{appraisalSummary(appraisals[m.user_id]).sub}</span>
                    <button type="button" onClick={() => setAppraising(m)} className="mt-1 text-3xs text-link hover:underline">
                      {appraisals[m.user_id] ? "Change" : "Appraise"}
                    </button>
                    {waitsForPayroll(appraisals[m.user_id]) && (
                      <button type="button" onClick={() => setCarrying(m)} className="ml-3 mt-1 text-3xs text-link hover:underline">Carry into payroll</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {appraising && (
        <AppraisalDialog memberName={appraising.name || appraising.email || "this member"} memberId={appraising.user_id}
          financialYear={fy} existing={appraisals[appraising.user_id]} payrollNote={payrollNote}
          onClose={() => setAppraising(null)}
          onSaved={(a) => { setAppraisals((all) => ({ ...all, [a.member_id]: a })); setAppraising(null); }} />
      )}
      {carrying && (
        <IncrementToPayrollDialog memberName={carrying.name || carrying.email || "this member"} memberId={carrying.user_id} financialYear={fy}
          onClose={() => setCarrying(null)}
          onCarried={() => {
            const id = carrying.user_id;
            setAppraisals((all) => (all[id] ? { ...all, [id]: { ...all[id], in_payroll: true } } : all)); setCarrying(null);
          }} />
      )}
      {data?.sent_back_note && <p className="text-xs text-ps-label">{data.sent_back_note}</p>}
      {data && (data.not_counted ?? []).length > 0 && (
        <div className="text-xs text-ps-label">
          <p className="font-medium text-ps-body">Not counted yet</p>
          <ul className="mt-1 list-disc pl-5 space-y-0.5">
            {(data.not_counted ?? []).map((n) => <li key={n.measure}><span className="text-ps-body">{n.measure}:</span> {n.why}</li>)}
          </ul>
        </div>
      )}
    </div>
  );
}
