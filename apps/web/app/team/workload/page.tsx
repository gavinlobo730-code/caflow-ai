"use client";

import { useState, useEffect, useCallback } from "react";
import {
  AlertTriangle, TrendingDown, Activity, Users,
  Loader2, RefreshCw, Pencil, UserPlus,
} from "lucide-react";
import { api } from "@/lib/api";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { getTeamWorkload } from "@/lib/data/analytics";
import { getClients } from "@/lib/data/clients";
import { OpenWorkPanel } from "@/components/team/OpenWorkPanel";
import { FilingEffortPanel } from "@/components/team/FilingEffortPanel";
import type { Client, TeamWorkload, WorkloadMember } from "@/lib/types";
import { Callout } from "@/components/ui/callout";
import Link from "next/link";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import type { WorkloadInsight, CapacityRiskPayload } from "@/lib/api";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { Input } from "@/components/ui/field";
import { SectionPlaceholder } from "@/components/ui/page-frame";

function UtilisationBar({ pct }: { pct: number | null }) {
  if (pct === null) return <p className="text-2xs text-state-attention">Weekly hours and task limit are not recorded, so there is no utilisation. Record them with the pencil.</p>;
  const clamped = Math.min(100, Math.max(0, pct));
  const color =
    clamped > 90 ? "bg-sev-critical" :
    clamped > 70 ? "bg-sev-medium" :
    clamped < 20 ? "bg-ps-border-strong" :
    "bg-sev-ok";
  return (
    <div className="flex items-center gap-2">
      <div className="flex-1 h-1.5 bg-ps-muted rounded-full overflow-hidden">
        <div className={`h-full rounded-full transition-all ${color}`} style={{ width: `${clamped}%` }} />
      </div>
      <span className="text-2xs text-ps-label w-8 text-right">{clamped}%</span>
    </div>
  );
}

function fmtHours(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m > 0 ? `${h}h ${m}m` : `${h}h`;
}

function CapacityModal({ member, onClose, onSaved }: {
  member: WorkloadMember;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [weeklyHours, setWeeklyHours] = useState(member.weekly_capacity_hours === null ? "" : String(member.weekly_capacity_hours));
  const [maxTasks, setMaxTasks] = useState(member.max_concurrent_tasks === null ? "" : String(member.max_concurrent_tasks));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSave() {
    const hours = parseInt(weeklyHours);
    const tasks = parseInt(maxTasks);
    if (!hours || hours < 1 || !tasks || tasks < 1) {
      setError("Enter valid values (minimum 1)");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await api.workload.setCapacity({
        user_id: member.user_id,
        weekly_capacity_hours: hours,
        max_concurrent_tasks: tasks,
      });
      onSaved();
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to save capacity");
    } finally {
      setSaving(false);
    }
  }

  return (
    // The shared dialog (POST-A-130): named, modal, Tab kept inside, focus given back. Its close (Escape, a click beside it, its ×) and its
    // Cancel are held while its own request is out.
    <Modal title={`Edit Capacity — ${member.user_name}`} maxWidthClass="max-w-sm" onClose={() => { if (!saving) onClose(); }}
      footer={<>
        <Button disabled={saving} variant="outline" size="sm" onClick={onClose}>Cancel</Button>
        <Button size="sm" onClick={handleSave} disabled={saving}>
          {saving ? <Loader2 className="animate-spin mr-1" size={13} /> : null}
          Save
        </Button>
      </>}>
    {error && <Callout tone="problem">{error}</Callout>}
    <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
      <div>
        <label className="block text-xs font-medium text-ps-body mb-1">Weekly Hours</label>
        <Input aria-label="Weekly Hours"
          type="number" min="1" max="100"
          value={weeklyHours}
          onChange={e => setWeeklyHours(e.target.value)}
        />
      </div>
      <div>
        <label className="block text-xs font-medium text-ps-body mb-1">Max Concurrent Tasks</label>
        <Input aria-label="Max Concurrent Tasks"
          type="number" min="1" max="100"
          value={maxTasks}
          onChange={e => setMaxTasks(e.target.value)}
        />
      </div>
    </div>
    </Modal>
  );
}

function MemberCard({ member, onEditCapacity }: { member: WorkloadMember; onEditCapacity: (m: WorkloadMember) => void }) {
  const initials = member.user_name.split(" ").map(n => n[0]).join("").slice(0, 2).toUpperCase();
  return (
    <Card className={`transition-shadow hover:shadow-md ${
      member.is_overloaded ? "border-state-problem-border bg-state-problem-surface/30" :
      member.is_underutilised ? "border-state-attention-border bg-state-attention-surface/20" :
      ""
    }`}>
      <CardContent className="py-4 px-5 space-y-3">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-full bg-brand text-white flex items-center justify-center text-2xs font-bold shrink-0">
              {initials}
            </div>
            <div className="min-w-0">
              <p className="text-sm font-semibold text-ps-ink truncate">{member.user_name}</p>
              <p className="text-2xs text-ps-label">{member.role}</p>
            </div>
          </div>
          <div className="flex gap-1 shrink-0">
            {member.is_overloaded && (
              <Badge className="text-3xs px-1.5 py-0 bg-state-problem-surface text-state-problem gap-0.5">
                <AlertTriangle size={9} /> Overloaded
              </Badge>
            )}
            {member.is_underutilised && !member.is_overloaded && (
              <Badge className="text-3xs px-1.5 py-0 bg-state-attention-surface text-state-attention gap-0.5">
                <TrendingDown size={9} /> Underutilised
              </Badge>
            )}
            <button
              onClick={() => onEditCapacity(member)}
              title="Edit capacity"
              className="p-1 rounded text-ps-hint hover:text-brand hover:bg-brand-surface transition-colors"
            >
              <Pencil size={12} />
            </button>
          </div>
        </div>

        <UtilisationBar pct={member.utilisation_pct} />
        <p className="text-2xs text-ps-label">
          {member.weekly_capacity_hours === null
            ? `${fmtHours(member.minutes_logged_this_week)} logged this week`
            : `${fmtHours(member.minutes_logged_this_week)} logged of ${member.weekly_capacity_hours}h weekly capacity · max ${member.max_concurrent_tasks} tasks`}
        </p>
        {/* What their open work is EXPECTED to take, where anybody estimated it —
            the recorded minutes are the server's total and the tasks that carry
            none are counted beside it, never averaged over. */}
        {(member.estimated_open_minutes ?? 0) > 0 || (member.open_tasks_without_estimate ?? 0) > 0 ? (
          <p className="text-2xs text-ps-label">
            {(member.estimated_open_minutes ?? 0) > 0
              ? `${fmtHours(member.estimated_open_minutes ?? 0)} of open work estimated`
              : "No estimates recorded on open work"}
            {(member.open_tasks_without_estimate ?? 0) > 0 && (member.estimated_open_minutes ?? 0) > 0
              ? ` · ${member.open_tasks_without_estimate} tasks with none` : ""}
          </p>
        ) : null}

        <div className="grid grid-cols-4 gap-2 text-center">
          <div>
            <p className="text-lg font-bold text-ps-ink">{member.active_tasks}</p>
            <p className="text-3xs text-ps-hint">Active</p>
          </div>
          <div>
            <p className={`text-lg font-bold ${member.overdue_tasks > 0 ? "text-state-problem" : "text-ps-ink"}`}>
              {member.overdue_tasks}
            </p>
            <p className="text-3xs text-ps-hint">Overdue</p>
          </div>
          <div>
            <p className="text-lg font-bold text-ps-ink">{member.due_this_week}</p>
            <p className="text-3xs text-ps-hint">This Week</p>
          </div>
          <div>
            <p className="text-lg font-bold text-state-ready">{member.completed_this_week}</p>
            <p className="text-3xs text-ps-hint">Completed</p>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

/**
 * `CapacityRiskPayload` plus the overdue split by source, served since
 * sweep-team-hub-04 (`domain/practice/capacity_risk.overdue_tasks` /
 * `.overdue_compliance` — the two always sum to `overdue_items`). Declared
 * here rather than in `lib/api` so this file's own type doesn't have to wait
 * on that module: the open-work lists on this page show tasks and never a
 * filing, so the headline below needs to say how much of "already overdue" it
 * could ever show a CA there.
 */
type CapacityRiskWithOverdueSplit = CapacityRiskPayload & {
  overdue_tasks: number;
  overdue_compliance: number;
};

/**
 * The next thirteen weeks, and which of them the practice is about to be short
 * for.
 *
 * WHY THIS IS A SEPARATE PANEL FROM THE MEMBER CARDS BELOW. Those answer "who
 * is loaded today"; this answers "which week is about to hurt", and an Indian
 * practice's problem is almost always the second. A partner knows March is
 * bad; what they cannot see from any other screen is that the week of 8
 * December is four times an ordinary week because sixty clients' GSTR-3B and a
 * quarterly TDS statement land in it together, and that it is four weeks away.
 *
 * EVERY FIGURE HERE IS SERVED. The bars are `items_due` against the served
 * median, `is_peak` is the server's answer and not a threshold this file
 * keeps, and the hours shown are the ones a workflow step recorded — nothing
 * is averaged over the tasks that carry none, which is most of them, and the
 * count of those is shown beside the figure rather than hidden behind it.
 */
function CapacityRiskPanel() {
  const [risk, setRisk] = useState<CapacityRiskWithOverdueSplit | null>(null);
  const [showGaps, setShowGaps] = useState(false);

  useEffect(() => {
    let live = true;
    api.workload.capacityRisk()
      .then((res) => {
        if (!live || !res?.success) return;
        setRisk(objectWithLists<CapacityRiskWithOverdueSplit>(
          res.data, "weeks", "peak_weeks", "not_forecast"));
      })
      .catch(() => { /* the panel simply does not appear */ });
    return () => { live = false; };
  }, []);

  if (!risk || (risk.weeks ?? []).length === 0) return null;

  const busiest = Math.max(1, ...risk.weeks.map((w) => w.items_due));
  const totalHours = risk.weeks.reduce((n, w) => n + w.estimated_hours, 0);
  const unestimated = risk.weeks.reduce((n, w) => n + w.items_without_an_estimate, 0);

  return (
    <Card>
      <CardContent className="py-5 space-y-4">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div>
            <h2 className="text-sm font-semibold text-ps-ink">The next 13 weeks</h2>
            <p className="text-xs text-ps-label mt-0.5">
              Open tasks and unfiled obligations by the week they fall due.
              {risk.median_week_items != null
                ? ` An ordinary week here is ${risk.median_week_items}.`
                : " Too few weeks carry work yet to call any of them unusual."}
            </p>
          </div>
          <div className="text-right shrink-0">
            <p className="text-xs text-ps-label">
              {risk.people} {risk.people === 1 ? "person" : "people"} ·{" "}
              {risk.configured_weekly_hours === null ? "no weekly hours recorded" : `${risk.configured_weekly_hours}h recorded a week`}
              {risk.configured_weekly_hours !== null && (risk.people_without_hours ?? 0) > 0 ? ` · ${risk.people_without_hours} with none recorded` : ""}
            </p>
            {risk.overdue_items > 0 && (
              <p className="text-xs text-state-problem mt-0.5">
                {/* sweep-team-hub-04: this used to be one combined figure, and
                    the open-work lists only ever show the task half of it — a
                    filing has no assignee and no row there. Split so each
                    number links to the place that can actually show it. */}
                {risk.overdue_tasks > 0 && (
                  <Link href="#open-tasks" className="underline hover:no-underline">
                    {risk.overdue_tasks} {risk.overdue_tasks === 1 ? "task" : "tasks"}
                  </Link>
                )}
                {risk.overdue_tasks > 0 && risk.overdue_compliance > 0 && ", "}
                {risk.overdue_compliance > 0 && (
                  <Link href="/deadlines" className="underline hover:no-underline">
                    {risk.overdue_compliance} {risk.overdue_compliance === 1 ? "filing" : "filings"}
                  </Link>
                )}
                {" already overdue, on top of all of it"}
              </p>
            )}
          </div>
        </div>

        {/* One bar per week, every week — including the empty ones, so a
            partner can see the quiet week they could move work into. */}
        <div className="flex items-end gap-1.5 h-24">
          {risk.weeks.map((w, i) => (
            <div key={w.week_start} className="flex-1 min-w-0 flex flex-col justify-end items-center gap-1 group relative">
              <span className="text-3xs text-ps-hint tabular-nums">
                {w.items_due > 0 ? w.items_due : ""}
              </span>
              <div
                className={`w-full rounded-t transition-colors ${
                  w.is_peak ? "bg-state-attention" : "bg-ps-border group-hover:bg-ps-hint"
                }`}
                style={{ height: `${Math.round((w.items_due / busiest) * 100)}%`, minHeight: w.items_due > 0 ? 3 : 1 }}
                title={`${w.week_start}: ${w.items_due} due (${w.tasks_due} tasks, ${w.compliance_due} filings)`}
              />
              {/* A phone has room for every second week's date; the bar's own title names each. */}
              <span className={`text-3xs text-ps-hint whitespace-nowrap ${i % 2 ? "max-sm:invisible" : ""}`}>
                {w.week_start.slice(8, 10)}/{w.week_start.slice(5, 7)}
              </span>
            </div>
          ))}
        </div>

        {risk.peak_weeks.length > 0 && (
          <Callout tone="attention">
            {risk.peak_weeks.length === 1 ? "One week carries" : `${risk.peak_weeks.length} weeks carry`}{" "}
            more than {risk.peak_multiple}× an ordinary week:{" "}
            {risk.peak_weeks.map((d) => d.slice(8, 10) + "/" + d.slice(5, 7)).join(", ")}.
          </Callout>
        )}

        <div className="flex items-center justify-between gap-3 flex-wrap text-xs text-ps-label border-t border-ps-border pt-3">
          <span>
            {/* Recorded effort and the count with none, side by side. An
                average over the second would make the first meaningless. */}
            {totalHours > 0
              ? `${totalHours.toFixed(1)}h estimated across the quarter`
              : "No effort estimates recorded"}
            {unestimated > 0 && `, ${unestimated} items carry none`}
            {risk.undated_items > 0 && ` · ${risk.undated_items} open with no due date`}
            {risk.obligations_folded_into_tasks > 0 &&
              ` · ${risk.obligations_folded_into_tasks} filings counted once as their task`}
          </span>
          <button
            type="button"
            onClick={() => setShowGaps((v) => !v)}
            className="text-brand-dark hover:underline shrink-0"
          >
            {showGaps ? "Hide what this cannot see" : "What this cannot see"}
          </button>
        </div>

        {/* A flat profile must not be read as a quiet quarter. */}
        {showGaps && (
          <ul className="space-y-1 border-t border-ps-border pt-3">
            {risk.not_forecast.map((sentence) => (
              <li key={sentence} className="text-xs text-ps-label flex gap-2.5">
                <span className="text-ps-hint shrink-0">•</span>
                <span>{sentence}</span>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

export default function WorkloadPage() {
  const [workload, setWorkload] = useState<TeamWorkload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [editingMember, setEditingMember] = useState<WorkloadMember | null>(null);
  // Bumped when a filing-time figure changes, so the forecast above it is read again with the new figure.
  const [forecastVersion, setForecastVersion] = useState(0);
  // Only names for the task lists below; a failure to load them costs the lists
  // their client names and nothing else.
  const [clients, setClients] = useState<Client[]>([]);
  // ⚠️ ONLY THE UNASSIGNED BACKLOG IS RENDERED, AND THAT IS DELIBERATE.
  // `GET /api/intelligence/workload-insights` had no caller anywhere, and
  // `compute_workload_insights` emits three kinds: `overload`, `idle` and
  // `unassigned_backlog`. The first two restate what the member grouping
  // below already says from the same underlying tasks and capacities, and
  // rendering both would make the page a second authority on who is
  // overloaded — the two would disagree the first time either test changed.
  // The THIRD is the one no screen in this product can state: an open task
  // with no assignee belongs to nobody, so it appears on no member's card and
  // in no utilisation figure, and it is exactly the work that goes missing.
  const [unassigned, setUnassigned] = useState<WorkloadInsight | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getTeamWorkload();
      setWorkload(data);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load workload data");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    let live = true;
    getClients()
      .then((list) => { if (live) setClients(arrayOrEmpty<Client>(list)); })
      .catch(() => { /* task rows simply show no client name */ });
    return () => { live = false; };
  }, []);

  // Fetched apart from the workload itself: an insights endpoint that is slow,
  // refused or down must not cost the page its member cards, which are the
  // thing it exists for.
  useEffect(() => {
    let live = true;
    api.intelligence.workloadInsights()
      .then((res) => {
        if (!live || !res?.success) return;
        const found = arrayOrEmpty<WorkloadInsight>(res.data?.insights)
          .find((i) => i.type === "unassigned_backlog");
        setUnassigned(found ?? null);
      })
      .catch(() => { /* the strip simply does not appear */ });
    return () => { live = false; };
  }, []);

  const overloaded = workload?.members?.filter(m => m.is_overloaded) ?? [];
  const underutilised = workload?.members?.filter(m => m.is_underutilised) ?? [];
  const healthy = workload?.members?.filter(m => !m.is_overloaded && !m.is_underutilised) ?? [];

  return (
    <div className="p-4 sm:p-6 space-y-6 max-w-6xl mx-auto">
      <PageHeader
        title="Team Workload"
        subtitle="Capacity and task distribution across the team"
        actions={
          <Button variant="outline" size="sm" onClick={load} disabled={loading} className="gap-1.5">
            <RefreshCw size={13} className={loading ? "animate-spin" : ""} /> Refresh
          </Button>
        }
      />

      {error && <Callout tone="problem">{error}</Callout>}

      {unassigned && (
        <Link
          // The backlog it names is the "Unassigned" section further down THIS
          // page: Work Allocation, which used to hold it, is merged in here
          // (practice_management-24) and its URL redirects.
          href="#unassigned-tasks"
          className="flex items-center justify-between gap-3 rounded-lg border border-state-attention-border bg-state-attention-surface px-4 py-3 hover:border-state-attention transition-colors"
        >
          <span className="flex items-center gap-2 text-sm text-state-attention">
            <UserPlus size={14} className="shrink-0" />
            {unassigned.detail}
          </span>
          <span className="text-xs font-medium text-state-attention shrink-0">Allocate →</span>
        </Link>
      )}

      {/* Rendered unconditionally rather than inside the `workload` branch: the
          forecast is its own fetch and a slow or refused workload read must not
          take the one answer no other screen gives with it. */}
      <CapacityRiskPanel key={forecastVersion} />
      <FilingEffortPanel onChanged={() => setForecastVersion((v) => v + 1)} />

      {loading && !workload ? (
        <SectionPlaceholder label="Loading workload data" shape="dashboard" />
      ) : workload ? (
        <>
          {/* Summary stats */}
          <div className="grid grid-cols-2 md:grid-cols-5 gap-4">
            <Card>
              <CardContent className="py-4">
                <p className="text-xs text-ps-label">Team Members</p>
                <p className="text-2xl font-bold text-ps-ink mt-1">{workload.members?.length ?? 0}</p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="py-4">
                <p className="text-xs text-ps-label">Active Tasks</p>
                <p className="text-2xl font-bold text-ps-ink mt-1">{workload.total_active_tasks}</p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="py-4">
                <p className="text-xs text-ps-label">Overdue Tasks</p>
                <p className={`text-2xl font-bold mt-1 ${workload.total_overdue_tasks > 0 ? "text-state-problem" : "text-ps-ink"}`}>
                  {workload.total_overdue_tasks}
                </p>
              </CardContent>
            </Card>
            <Card className={workload.overloaded_count > 0 ? "border-state-problem-border" : ""}>
              <CardContent className="py-4">
                <p className="text-xs text-ps-label">Overloaded</p>
                <p className={`text-2xl font-bold mt-1 ${workload.overloaded_count > 0 ? "text-state-problem" : "text-ps-ink"}`}>
                  {workload.overloaded_count}
                </p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="py-4">
                <p className="text-xs text-ps-label">Avg Utilisation</p>
                <p className="text-2xl font-bold text-ps-ink mt-1">{workload.avg_utilisation_pct === null ? "—" : `${workload.avg_utilisation_pct}%`}</p>
                {workload.utilisation_counts && <p className="text-3xs text-ps-hint mt-1">{workload.utilisation_counts}</p>}
              </CardContent>
            </Card>
          </div>

          {/* Alerts */}
          {(overloaded.length > 0 || underutilised.length > 0) && (
            <div className="space-y-2">
              {overloaded.length > 0 && (
                <div className="flex items-start gap-2 bg-state-problem-surface border border-state-problem-border rounded-lg px-4 py-3">
                  <AlertTriangle size={14} className="text-state-problem mt-0.5 shrink-0" />
                  <p className="text-sm text-state-problem">
                    <strong>{overloaded.map(m => m.user_name).join(", ")}</strong>
                    {overloaded.length === 1 ? " is" : " are"} overloaded. Consider redistributing tasks.
                  </p>
                </div>
              )}
              {underutilised.length > 0 && (
                <div className="flex items-start gap-2 bg-state-attention-surface border border-state-attention-border rounded-lg px-4 py-3">
                  <TrendingDown size={14} className="text-state-attention mt-0.5 shrink-0" />
                  <p className="text-sm text-state-attention">
                    <strong>{underutilised.map(m => m.user_name).join(", ")}</strong>
                    {underutilised.length === 1 ? " has" : " have"} low workload and can take on more tasks.
                  </p>
                </div>
              )}
            </div>
          )}

          {/* Member cards — grouped */}
          {overloaded.length > 0 && (
            <div className="space-y-3">
              <h2 className="text-sm font-semibold text-state-problem flex items-center gap-1.5">
                <AlertTriangle size={13} /> Overloaded ({overloaded.length})
              </h2>
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                {overloaded.map(m => <MemberCard key={m.user_id} member={m} onEditCapacity={setEditingMember} />)}
              </div>
            </div>
          )}

          {healthy.length > 0 && (
            <div className="space-y-3">
              <h2 className="text-sm font-semibold text-ps-body flex items-center gap-1.5">
                <Activity size={13} /> Healthy Workload ({healthy.length})
              </h2>
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                {healthy.map(m => <MemberCard key={m.user_id} member={m} onEditCapacity={setEditingMember} />)}
              </div>
            </div>
          )}

          {underutilised.length > 0 && (
            <div className="space-y-3">
              <h2 className="text-sm font-semibold text-state-attention flex items-center gap-1.5">
                <TrendingDown size={13} /> Underutilised ({underutilised.length})
              </h2>
              <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                {underutilised.map(m => <MemberCard key={m.user_id} member={m} onEditCapacity={setEditingMember} />)}
              </div>
            </div>
          )}

          {workload.members?.length === 0 && (
            <Card>
              <EmptyState
                icon={<Users size={32} />}
                title="No team members found"
                description="Workload is worked out for each person on your team, so add them first."
                action={
                  <EmptyStateActions>
                    <EmptyStateAction requires={["team", "write"]} label="Go to Team" href="/team" />
                  </EmptyStateActions>
                }
              />
            </Card>
          )}

          {/* Who has which open task, and the work nobody has — with the reassign
              flow. This is the retired Work Allocation screen, on this page's own
              figures: one capacity model, not a count divided by a role constant. */}
          <OpenWorkPanel
            members={arrayOrEmpty<WorkloadMember>(workload.members)}
            unassigned={workload.unassigned}
            clients={clients}
            onChanged={load}
          />
        </>
      ) : null}

      {editingMember && (
        <CapacityModal
          member={editingMember}
          onClose={() => setEditingMember(null)}
          onSaved={() => { setEditingMember(null); load(); }}
        />
      )}
    </div>
  );
}
