"use client";
import { FigureTile } from "@/components/ui/figure-tile";

import { useState, useEffect, useCallback } from "react";
import {
  CheckSquare, Clock, AlertTriangle, CheckCircle2,
  Calendar, ExternalLink, Activity, InboxIcon, ListChecks,
} from "lucide-react";
import Link from "next/link";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import { getTasks, getTasksWindow, getTaskCounts } from "@/lib/data/tasks";
import { getTeamWorkload } from "@/lib/data/analytics";
import { getUserProfile } from "@/lib/data/getFirmId";
import { getMyObligations, type MyObligations } from "@/lib/data/compliance";
import { usePermissions } from "@/lib/auth/AuthContext";
import type { Task, TaskStatus, TeamWorkload } from "@/lib/types";
import type { TaskCounts } from "@/lib/data/tasks";
import { daysBetweenLocalISO } from "@/lib/dateMath";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { Callout } from "@/components/ui/callout";
import { PageHeader } from "@/components/ui/page-header";
import { ListWindowNotice } from "@/components/lists/ListWindowNotice";
import { windowDescription } from "@/lib/lists/window";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { SectionPlaceholder } from "@/components/ui/page-frame";
import { PRODUCT_NAME } from "@/lib/brand";

const STATUS_COLORS: Record<TaskStatus, string> = {
  todo: "bg-ps-muted text-ps-label",
  in_progress: "bg-state-working-surface text-state-working",
  waiting_client: "bg-state-waiting-surface text-state-waiting",
  review_required: "bg-state-attention-surface text-state-attention",
  completed: "bg-state-ready-surface text-state-ready",
};

const STATUS_LABEL: Record<TaskStatus, string> = {
  todo: "To Do",
  in_progress: "In Progress",
  waiting_client: "Waiting Client",
  review_required: "Review",
  completed: "Completed",
};

const PRIORITY_COLORS: Record<string, string> = {
  critical: "bg-sev-critical-surface text-sev-critical",
  high: "bg-sev-high-surface text-sev-high",
  medium: "bg-sev-medium-surface text-sev-medium",
  low: "bg-sev-low-surface text-sev-low",
};

function isToday(dateStr?: string) {
  if (!dateStr) return false;
  return dateStr === todayIstISO();
}

function isThisWeek(dateStr?: string) {
  if (!dateStr) return false;
  const diff = daysBetweenLocalISO(todayIstISO(), dateStr);
  return diff !== null && diff >= 0 && diff <= 7;
}

function isOverdue(dateStr?: string) {
  if (!dateStr) return false;
  return dateStr < todayIstISO();
}

function TaskRow({ task }: { task: Task }) {
  return (
    <div className="flex items-center gap-3 px-4 py-2.5 hover:bg-ps-bg rounded-lg transition-colors">
      <Badge className={`text-3xs px-1.5 py-0 shrink-0 ${STATUS_COLORS[task.status]}`}>
        {STATUS_LABEL[task.status]}
      </Badge>
      <div className="flex-1 min-w-0">
        <p className="text-sm text-ps-ink truncate font-medium">{task.title}</p>
        {task.client_name && (
          <p className="text-2xs text-ps-hint truncate">{task.client_name}</p>
        )}
      </div>
      <div className="shrink-0 text-right">
        {task.priority && (
          <Badge className={`text-3xs px-1.5 py-0 ${PRIORITY_COLORS[task.priority]}`}>
            {task.priority}
          </Badge>
        )}
        {task.due_date && (
          <p className={`text-2xs mt-0.5 ${isOverdue(task.due_date) ? "text-state-problem font-medium" : "text-ps-hint"}`}>
            {formatDate(task.due_date)}
          </p>
        )}
      </div>
    </div>
  );
}

const MY_OBLIGATIONS_SHOWN = 8;

const ROLE_WORD: Record<string, string> = { preparer: "Preparer", reviewer: "Reviewer", approver: "Approver" };

/** The obligation half of "my obligations and my tasks" (POST-A-206): the returns and deposits the person is named on, from the
 *  obligation store Deadlines shows. It says what it read and what it did not: an obligation nobody is named on is on nobody's list,
 *  and a failed read is said in words, never shown as "none". */
function MyObligationsCard({ data, error, onWorked }: { data: MyObligations | null; error: string | null; onWorked: () => void }) {
  const { can } = usePermissions();
  const mayWork = can("task", "write");
  const [working, setWorking] = useState<string | null>(null);
  const [workNote, setWorkNote] = useState<string | null>(null);
  const work = async (id: string) => {
    setWorking(id); setWorkNote(null);
    try {
      const res = await api.complianceOps.workAsTask(id);
      if (!res?.success || !res.data) throw new Error(res?.error || "The task could not be made.");
      setWorkNote(res.data.created
        ? `A task with ${res.data.checklist.total} stages is on your list. Ticking the last stage sends it for review.`
        : "This obligation already has an open task; it is on the list of whoever it is assigned to.");
      onWorked();
    } catch (e) {
      setWorkNote(e instanceof Error ? e.message : "The task could not be made.");
    } finally {
      setWorking(null);
    }
  };
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-sm flex items-center gap-1.5">
          <ListChecks size={13} className="text-ps-label" /> My Obligations
          {data && data.overdue > 0 && (
            <Badge className="ml-1 text-3xs px-1.5 py-0 bg-state-problem-surface text-state-problem">{data.overdue} overdue</Badge>
          )}
        </CardTitle>
      </CardHeader>
      <CardContent className="px-2 space-y-1">
        {error ? (
          <p className="text-sm text-state-problem text-center py-4">Your obligations could not be read: {error}</p>
        ) : data === null ? (
          <LoadingRegion label="Reading your obligations" noticeClassName="justify-center text-center">
            <SkeletonText lines={3} className="px-2 py-3" />
          </LoadingRegion>
        ) : data.obligations.length === 0 ? (
          <p className="text-sm text-ps-hint text-center py-4">You are not named as preparer, reviewer or approver on any open obligation.</p>
        ) : (
          data.obligations.slice(0, MY_OBLIGATIONS_SHOWN).map((o) => (
            <div key={o.id} className="flex items-center gap-3 px-4 py-2.5 rounded-lg">
              <div className="flex-1 min-w-0">
                <p className="text-sm text-ps-ink truncate font-medium">{o.label}</p>
                <p className="text-2xs text-ps-hint truncate">
                  {o.clientName ?? "Client not named"} · {o.roles.map((r) => ROLE_WORD[r] ?? r).join(", ")}
                  {o.status ? ` · ${o.status}` : ""}
                </p>
              </div>
              <div className="shrink-0 text-right">
                <p className={`text-2xs ${o.overdue ? "text-state-problem font-medium" : "text-ps-hint"}`}>
                  {o.dueDate ? formatDate(o.dueDate) : "No due date"}{o.overdue ? " · overdue" : ""}
                </p>
                {o.workedAsTaskId ? (
                  <p className="text-3xs text-ps-hint">Being worked as a colleague&apos;s task</p>
                ) : mayWork ? (
                  <Button variant="plain" size="none" onClick={() => work(o.id)} disabled={working === o.id}
                    className="text-3xs text-link hover:underline">Work as a task</Button>
                ) : null}
              </div>
            </div>
          ))
        )}
        {data && data.total > MY_OBLIGATIONS_SHOWN && (
          <p className="text-2xs text-ps-hint text-center py-1">
            {data.total - MY_OBLIGATIONS_SHOWN} more not shown here. The rest are on <Link href="/deadlines" className="underline">Deadlines</Link>.
          </p>
        )}
        {workNote && <p role="status" className="text-2xs text-ps-body text-center py-1">{workNote}</p>}
        {data && data.shownAsYourTasks > 0 && (
          <p className="text-2xs text-ps-hint text-center py-1">
            {data.shownAsYourTasks} more {data.shownAsYourTasks === 1 ? "is" : "are"} on your list as {data.shownAsYourTasks === 1 ? "a task" : "tasks"}, with {data.shownAsYourTasks === 1 ? "its" : "their"} stages.
          </p>
        )}
        {data && data.unassigned > 0 && (
          <p className="text-2xs text-ps-hint text-center py-1">
            {data.unassigned} open {data.unassigned === 1 ? "obligation has" : "obligations have"} nobody named on {data.unassigned === 1 ? "it" : "them"}, so {data.unassigned === 1 ? "it is" : "they are"} on nobody&apos;s list. Deadlines shows {data.unassigned === 1 ? "it" : "them"}.
          </p>
        )}
      </CardContent>
    </Card>
  );
}

/** The window holds 50 open tasks, soonest due first. This says so when a
 *  section is short of what the exact counts say exists, instead of the section
 *  looking complete. `known` is the database's own count for the section. */
function MoreNotShown({ known, shown, what }: { known: number; shown: number; what: string }) {
  const n = known - shown;
  if (n <= 0) return null;
  return (
    <p className="text-2xs text-ps-hint text-center py-2">
      {n} {shown > 0 ? "more " : ""}{what} not shown here. The rest are on All Tasks.
    </p>
  );
}

const OPEN_TASK_WINDOW = 50;
const THIS_WEEK_SHOWN = 8;
const RECENT_DONE_SHOWN = 5;

export default function WorkPage() {
  const [counts, setCounts] = useState<TaskCounts | null>(null);
  const [activeTasks, setActiveTasks] = useState<Task[]>([]);
  const [activeHasMore, setActiveHasMore] = useState(false);
  const [recentDone, setRecentDone] = useState<Task[]>([]);
  const [workload, setWorkload] = useState<TeamWorkload | null>(null);
  const [loadingTasks, setLoadingTasks] = useState(true);
  const [loadingWorkload, setLoadingWorkload] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [isManager, setIsManager] = useState(false);
  const { can, resolved } = usePermissions();
  const mayReadObligations = resolved && can("compliance", "read");
  const mayReadWorkload = resolved && can("workload", "read");
  const [myObligations, setMyObligations] = useState<MyObligations | null>(null);
  const [obligationsError, setObligationsError] = useState<string | null>(null);

  useEffect(() => {
    if (!mayReadObligations) return;
    let live = true;
    setObligationsError(null);
    getMyObligations()
      .then((d) => { if (live) setMyObligations(d); })
      .catch((e: unknown) => { if (live) setObligationsError(e instanceof Error ? e.message : "the server did not answer"); });
    return () => { live = false; };
  }, [mayReadObligations]);

  const load = useCallback(async () => {
    setLoadingTasks(true);
    setLoadingWorkload(true);
    setError(null);

    const t0 = Date.now();

    // The team's workload is asked for beside the tasks, and only for somebody who may read it.
    const workloadPromise = !mayReadWorkload ? Promise.resolve(setLoadingWorkload(false)) : getTeamWorkload()
      .then((wl) => { setWorkload(wl); setIsManager(true); })
      .catch(() => { setIsManager(false); })
      .finally(() => setLoadingWorkload(false));

    try {
      const { authUserId, userId } = await getUserProfile();

      // Three server-side queries in parallel: aggregate counts + active tasks + recently done.
      const [taskCounts, active, done] = await Promise.all([
        getTaskCounts(authUserId, userId),
        getTasksWindow({ assignedTo: authUserId, assigneeId: userId, excludeStatus: "completed", limit: OPEN_TASK_WINDOW }),
        getTasks({ assignedTo: authUserId, assigneeId: userId, status: "completed", limit: RECENT_DONE_SHOWN }),
      ]);

      setCounts(taskCounts);
      setActiveTasks(active.tasks);
      setActiveHasMore(active.hasMore);
      setRecentDone(done);

      if (process.env.NODE_ENV === "development") {
         
        console.debug(`[${PRODUCT_NAME}/work-page] total load: ${Date.now() - t0}ms`);
      }
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load tasks");
    } finally {
      setLoadingTasks(false);
      void workloadPromise;
    }
  }, [mayReadWorkload]);

  useEffect(() => { load(); }, [load]);

  // Client-side splits of the 50-row active window for the display sections.
  const todayTasks = activeTasks.filter(t => isToday(t.due_date));
  const thisWeekTasks = activeTasks.filter(t => !isToday(t.due_date) && isThisWeek(t.due_date));
  const overdueTasks = activeTasks.filter(t => isOverdue(t.due_date));

  const isEmpty = !loadingTasks && counts !== null && counts.active === 0;

  return (
    <div className="p-4 sm:p-6 space-y-6 max-w-5xl mx-auto">
      <PageHeader
        title="My Work"
        subtitle="Your personal task view"
        actions={
          <Link href="/tasks">
            <Button variant="outline" size="sm" className="gap-1.5 text-xs">
              <ExternalLink size={12} /> All Tasks
            </Button>
          </Link>
        }
      />

      {error && <Callout tone="problem">{error}</Callout>}

      {loadingTasks ? (
        <SectionPlaceholder label="Loading your work" shape="list" rows={6} />
      ) : isEmpty ? (
        <div className="flex flex-col items-center justify-center py-20 gap-3 text-center">
          <div className="w-12 h-12 rounded-full bg-ps-muted flex items-center justify-center">
            <InboxIcon size={20} className="text-ps-hint" />
          </div>
          <div>
            <p className="text-sm font-medium text-ps-body">No tasks assigned to you</p>
            <p className="text-xs text-ps-hint mt-1">Tasks assigned to you will appear here.</p>
          </div>
          <Link href="/tasks">
            <Button variant="outline" size="sm" className="gap-1.5 text-xs mt-1">
              <ExternalLink size={12} /> Browse All Tasks
            </Button>
          </Link>
        </div>
      ) : (
        <>
          <ListWindowNotice
            hasMore={activeHasMore}
            what={windowDescription(activeTasks.length, "open tasks", "first", "soonest due first")}
            limit={OPEN_TASK_WINDOW}
            maxLimit={OPEN_TASK_WINDOW}
            elsewhere="The counts below are exact; the lists below show these only."
          />

          {/* Stat cards — sourced from COUNT(*) queries, accurate even beyond the 50-row fetch window */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <FigureTile icon={<CheckSquare size={11} className="text-ps-label" />} label="My Tasks" value={counts?.active ?? 0} note="active" />
            <FigureTile icon={<Clock size={11} className="text-ps-label" />} label="Due Today" value={counts?.due_today ?? 0} note="tasks"
              tone={(counts?.due_today ?? 0) > 0 ? "attention" : undefined} />
            <FigureTile icon={<AlertTriangle size={11} className="text-ps-label" />} label="Overdue" value={counts?.overdue ?? 0} note="tasks"
              tone={(counts?.overdue ?? 0) > 0 ? "problem" : undefined} />
            <FigureTile icon={<CheckCircle2 size={11} className="text-ps-label" />} label="Done" value={counts?.completed_recent ?? 0} note="last 7 days" tone="ready" />
          </div>

          {mayReadObligations && <MyObligationsCard data={myObligations} error={obligationsError}
            onWorked={() => {
              getMyObligations().then(setMyObligations)
                .catch((e: unknown) => setObligationsError(e instanceof Error ? e.message : "the server did not answer"));
              load();
            }} />}

          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            {/* Due Today */}
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm flex items-center gap-1.5">
                  <Clock size={13} className="text-state-attention" /> Due Today
                  {todayTasks.length > 0 && (
                    <Badge className="ml-1 text-3xs px-1.5 py-0 bg-state-attention-surface text-state-attention">{todayTasks.length}</Badge>
                  )}
                </CardTitle>
              </CardHeader>
              <CardContent className="px-2">
                {todayTasks.length === 0 && (counts?.due_today ?? 0) <= 0 ? (
                  <p className="text-sm text-ps-hint text-center py-4">Nothing due today</p>
                ) : (
                  todayTasks.map(t => <TaskRow key={t.id} task={t} />)
                )}
                <MoreNotShown known={counts?.due_today ?? 0} shown={todayTasks.length} what="tasks due today are" />
              </CardContent>
            </Card>

            {/* Overdue */}
            <Card className={overdueTasks.length > 0 ? "border-state-problem-border" : ""}>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm flex items-center gap-1.5">
                  <AlertTriangle size={13} className="text-state-problem" /> Overdue
                  {overdueTasks.length > 0 && (
                    <Badge className="ml-1 text-3xs px-1.5 py-0 bg-state-problem-surface text-state-problem">{overdueTasks.length}</Badge>
                  )}
                </CardTitle>
              </CardHeader>
              <CardContent className="px-2">
                {overdueTasks.length === 0 && (counts?.overdue ?? 0) <= 0 ? (
                  <p className="text-sm text-ps-hint text-center py-4">No overdue tasks</p>
                ) : (
                  overdueTasks.map(t => <TaskRow key={t.id} task={t} />)
                )}
                <MoreNotShown known={counts?.overdue ?? 0} shown={overdueTasks.length} what="overdue tasks are" />
              </CardContent>
            </Card>

            {/* Due This Week */}
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm flex items-center gap-1.5">
                  <Calendar size={13} className="text-brand" /> Due This Week
                  {thisWeekTasks.length > 0 && (
                    <Badge className="ml-1 text-3xs px-1.5 py-0 bg-brand-surface text-brand">{thisWeekTasks.length}</Badge>
                  )}
                </CardTitle>
              </CardHeader>
              <CardContent className="px-2">
                {thisWeekTasks.length === 0 ? (
                  <p className="text-sm text-ps-hint text-center py-4">
                    {activeHasMore ? "None among the tasks read here" : "Nothing else due this week"}
                  </p>
                ) : (
                  thisWeekTasks.slice(0, THIS_WEEK_SHOWN).map(t => <TaskRow key={t.id} task={t} />)
                )}
                <MoreNotShown known={thisWeekTasks.length} shown={Math.min(thisWeekTasks.length, THIS_WEEK_SHOWN)} what="tasks due this week are" />
              </CardContent>
            </Card>

            {/* Recently Completed */}
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm flex items-center gap-1.5">
                  <CheckCircle2 size={13} className="text-state-ready" /> Recently Completed (latest {RECENT_DONE_SHOWN})
                </CardTitle>
              </CardHeader>
              <CardContent className="px-2">
                {recentDone.length === 0 ? (
                  <p className="text-sm text-ps-hint text-center py-4">No completed tasks yet</p>
                ) : (
                  recentDone.map(t => <TaskRow key={t.id} task={t} />)
                )}
              </CardContent>
            </Card>
          </div>

          {/* Team Overview — managers only; independent loading state */}
          {loadingWorkload ? null : isManager && workload ? (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-ps-body flex items-center gap-1.5">
                  <Activity size={13} /> Team Overview
                </h2>
                <Link href="/team/workload">
                  <Button variant="ghost" size="sm" className="text-xs gap-1.5">
                    Full Workload <ExternalLink size={11} />
                  </Button>
                </Link>
              </div>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
                <Card>
                  <CardContent className="py-3">
                    <p className="text-xs text-ps-label">Team Members</p>
                    <p className="text-xl font-bold text-ps-ink mt-0.5">{workload.members.length}</p>
                  </CardContent>
                </Card>
                <Card>
                  <CardContent className="py-3">
                    <p className="text-xs text-ps-label">Active Tasks</p>
                    <p className="text-xl font-bold text-ps-ink mt-0.5">{workload.total_active_tasks}</p>
                  </CardContent>
                </Card>
                <Card className={workload.overloaded_count > 0 ? "border-state-problem-border" : ""}>
                  <CardContent className="py-3">
                    <p className="text-xs text-ps-label">Overloaded</p>
                    <p className={`text-xl font-bold mt-0.5 ${workload.overloaded_count > 0 ? "text-state-problem" : "text-ps-ink"}`}>
                      {workload.overloaded_count}
                    </p>
                  </CardContent>
                </Card>
                <Card>
                  <CardContent className="py-3">
                    <p className="text-xs text-ps-label">Avg Utilisation</p>
                    <p className="text-xl font-bold text-ps-ink mt-0.5">{workload.avg_utilisation_pct === null ? "—" : `${workload.avg_utilisation_pct}%`}</p>
                    {workload.utilisation_counts && <p className="text-3xs text-ps-hint mt-1">{workload.utilisation_counts}</p>}
                  </CardContent>
                </Card>
              </div>
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}
