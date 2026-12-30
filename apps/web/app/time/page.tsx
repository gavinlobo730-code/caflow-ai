"use client";

import { ClientLookup } from "@/components/lookups/ClientLookup";
import { readRateInput } from "@/lib/time/rateInput";
import { useState, useEffect, useCallback, useRef, Suspense } from "react";
import { useSearchParams } from "next/navigation";
import {
  Play, Square, Plus, Trash2, Clock, AlertCircle,
  Loader2, X, IndianRupee, Download,
} from "lucide-react";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  listTimeEntries,
  getRunningTimer,
  startTimer,
  stopTimer,
  createManualEntry,
  deleteTimeEntry,
  formatDuration,
  formatElapsed,
  getMyTimeSummary,
} from "@/lib/data/timeTracking";
import { getClients } from "@/lib/data/clients";
import type { TimeEntry, Client, TimeSummary } from "@/lib/types";
import { formatDate, formatTime } from "@/lib/dates/format";
import { arrayOrEmpty } from "@/lib/api/shape";
import { formatPaise } from "@/lib/money/format";
import { usePermissions } from "@/lib/auth/AuthContext";
import { EngagementPicker } from "@/components/time/EngagementPicker";
import { UnbilledWorkPanel } from "@/components/time/UnbilledWorkPanel";
import { BillingRatesPanel } from "@/components/time/BillingRatesPanel";
import { EngagementBudgetsPanel } from "@/components/time/EngagementBudgetsPanel";
import { MyWeekPanel } from "@/components/time/MyWeekPanel";
import { TeamWeeksPanel } from "@/components/time/TeamWeeksPanel";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { PageHeader } from "@/components/ui/page-header";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { ListWindowNotice } from "@/components/lists/ListWindowNotice";
import { windowDescription } from "@/lib/lists/window";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { SectionPlaceholder } from "@/components/ui/page-frame";

type Tab = "mine" | "week" | "team" | "unbilled" | "rates";

// useSearchParams() is read inside a Suspense boundary or the static build refuses the page.
export default function TimeTrackingPage() {
  return (
    <Suspense fallback={<SectionPlaceholder label="Loading your time" />}>
      <TimeTrackingScreen />
    </Suspense>
  );
}

function TimeTrackingScreen() {
  const mayDeleteTime = usePermissions().can("time_entry", "delete");
  const { can } = usePermissions();
  // The unbilled-work total and the billing rates are fee economics: Partner-only
  // on the server (`billing:read` / `billing:write`), and the tabs are offered only
  // to somebody the server will answer. The server is what refuses; this is courtesy.
  const canSeeBilling = can("billing", "read");
  const canEditRates = can("billing", "write");
  const canApproveTime = can("time_entry", "approve");
  const TABS = ([["mine", "Time", true], ["week", "My week", true], ["team", "Approve weeks", canApproveTime], ["unbilled", "Unbilled work", canSeeBilling],
    ["rates", "Billing rates", canSeeBilling]] as [Tab, string, boolean][]).filter(([, , offered]) => offered);
  const [chosen, setTab] = useState<Tab>("mine");
  // A tab this person is not offered is never drawn, whatever the address asks for.
  const tab = TABS.some(([id]) => id === chosen) ? chosen : "mine";
  // A notice opens this screen at a tab and a week (`?tab=week&week=2026-12-21`), also while it is already open.
  const asked = useSearchParams();
  const askedTab = asked.get("tab"), askedWeek = asked.get("week");
  useEffect(() => { if (askedTab) setTab(askedTab as Tab); }, [askedTab, askedWeek]);
  const [rateNotice, setRateNotice] = useState<string | null>(null);
  const [entries, setEntries] = useState<TimeEntry[]>([]);
  // The list is a WINDOW over the entries (the latest N); the server says
  // whether older ones exist and how far the window may grow.
  const [entryWindow, setEntryWindow] = useState({ limit: 100, maxLimit: 500, hasMore: false });
  const [showingMore, setShowingMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [clients, setClients] = useState<Client[]>([]);

  // Timer state
  const [isRunning, setIsRunning] = useState(false);
  const [runningEntry, setRunningEntry] = useState<TimeEntry | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const entryWindowRef = useRef({ limit: 100, maxLimit: 500, hasMore: false });
  // Whose entries the list shows. The server chooses them, because the list is the latest of what there is and an older entry of one client is not among them.
  const [entriesOf, setEntriesOf] = useState("");

  // Start timer form
  const [showStart, setShowStart] = useState(false);
  const [startClientId, setStartClientId] = useState("");
  const [startEngagementId, setStartEngagementId] = useState("");
  const [startDescription, setStartDescription] = useState("");
  const [startBillable, setStartBillable] = useState(true);
  const [starting, setStarting] = useState(false);

  // Manual entry form
  const [showManual, setShowManual] = useState(false);
  const [manualClientId, setManualClientId] = useState("");
  const [manualEngagementId, setManualEngagementId] = useState("");
  const [manualDescription, setManualDescription] = useState("");
  const [manualStarted, setManualStarted] = useState("");
  const [manualEnded, setManualEnded] = useState("");
  const [manualBillable, setManualBillable] = useState(true);
  const [manualHourlyRate, setManualHourlyRate] = useState("");
  const [manualSaving, setManualSaving] = useState(false);

  // Export
  const [exportClientId, setExportClientId] = useState("");
  const [exportDateFrom, setExportDateFrom] = useState("");
  const [exportDateTo, setExportDateTo] = useState("");
  const [exporting, setExporting] = useState<"csv" | "xlsx" | null>(null);

  // POST-A-156: the tiles are the SERVER's sums for a period of Indian days it decides (this week, this month or a chosen range),
  // not a sum of the entries listed below, which are at most the latest 500 and no period at all.
  const [summaryPeriod, setSummaryPeriod] = useState<"week" | "month" | "range">("week");
  const [rangeFrom, setRangeFrom] = useState("");
  const [rangeTo, setRangeTo] = useState("");
  const [summary, setSummary] = useState<TimeSummary | null>(null);
  const [summaryProblem, setSummaryProblem] = useState<string | null>(null);
  // A range's two boxes report what they hold, so "Show hours" refuses a day that is not one in its own sentence.
  const rangeDates = useDateProblems();
  const summaryAsk = useRef<{ period: "week" | "month" | "range"; date_from?: string; date_to?: string }>({ period: "week" });
  // Which request is the latest: a slow answer to an earlier period must not land over a later one's (POST-A-156 review).
  const summarySeq = useRef(0);

  const clientMap = new Map(clients.map(c => [c.id, c.client_name]));

  /** Ask for a period (or the one last asked for, after an entry changed). A refusal is said and the old figures are not kept. */
  const loadSummary = useCallback(async (ask?: { period: "week" | "month" | "range"; date_from?: string; date_to?: string }) => {
    if (ask) summaryAsk.current = ask;
    const mine = ++summarySeq.current;
    try {
      const got = await getMyTimeSummary(summaryAsk.current);
      if (mine !== summarySeq.current) return;
      setSummary(got);
      setSummaryProblem(null);
    } catch (e: unknown) {
      if (mine !== summarySeq.current) return;
      setSummary(null);
      setSummaryProblem(e instanceof Error ? e.message : "The time summary could not be read.");
    }
  }, []);

  const loadTimer = useCallback(async () => {
    try {
      const state = await getRunningTimer();
      setIsRunning(state.is_running);
      setRunningEntry(state.entry ?? null);
      setElapsed(state.elapsed_seconds);
    } catch {
      /* timer check failure is non-fatal */
    }
  }, []);

  const loadEntries = useCallback(async (limit?: number) => {
    try {
      // Re-reads keep the window the person has opened, never snapping back to
      // the first hundred after a timer stop or a delete.
      const win = await listTimeEntries({ limit: limit ?? entryWindowRef.current.limit, client_id: entriesOf || undefined });
      setEntries(arrayOrEmpty(win.entries));
      const next = { limit: win.limit, maxLimit: win.max_limit, hasMore: win.has_more === true };
      entryWindowRef.current = next;
      setEntryWindow(next);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to load entries");
    }
  }, [entriesOf]);

  const loadClients = useCallback(async () => {
    try {
      const list = await getClients();
      setClients(list);
    } catch (e) {
      setClients([]);
      setError(e instanceof Error ? e.message : "Failed to load clients");
    }
  }, []);

  useEffect(() => {
    (async () => {
      setLoading(true);
      try {
        await Promise.all([loadTimer(), loadEntries(), loadClients(), loadSummary()]);
      } finally {
        // Each loader already catches its own failure, so this is a backstop —
        // but it is the only thing standing between an unexpected rejection and
        // a page that never leaves its skeleton.
        setLoading(false);
      }
    })();
  }, [loadTimer, loadEntries, loadClients, loadSummary]);

  // Tick interval when timer running
  useEffect(() => {
    if (isRunning) {
      timerRef.current = setInterval(() => {
        setElapsed(s => s + 1);
      }, 1000);
    } else {
      if (timerRef.current) clearInterval(timerRef.current);
    }
    return () => { if (timerRef.current) clearInterval(timerRef.current); };
  }, [isRunning]);

  const handleStartTimer = async () => {
    setStarting(true);
    try {
      const { entry, rate } = await startTimer({
        client_id: startClientId || undefined,
        engagement_id: startEngagementId || undefined,
        description: startDescription || undefined,
        is_billable: startBillable,
      });
      setRunningEntry(entry);
      setIsRunning(true);
      // A started timer is in no total; the summary says so, so it is asked again.
      void loadSummary();
      setElapsed(0);
      setShowStart(false);
      setStartDescription("");
      setStartClientId("");
      setStartEngagementId("");
      // The server's own sentence about the rate (why no engagement was chosen,
      // that the time will be listed as "no rate") — shown, never reworded.
      setRateNotice(rate && (rate.notes ?? []).length ? rate.notes.join(" ") : null);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to start timer");
    } finally {
      setStarting(false);
    }
  };

  const handleStopTimer = async () => {
    if (!runningEntry) return;
    try {
      const { rate } = await stopTimer(runningEntry.id);
      if (rate && rate.source === null && rate.notes.length) setRateNotice(rate.notes.join(" "));
      setIsRunning(false);
      setRunningEntry(null);
      setElapsed(0);
      await Promise.all([loadEntries(), loadSummary()]);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to stop timer");
    }
  };

  const handleManualEntry = async () => {
    if (!manualStarted || !manualEnded) return;
    // An hourly rate is billed against every hour on the entry, so reading it
    // as ₹1 instead of ₹2,500 under-bills the client by the whole engagement.
    // A BLANK box is "no rate typed" — the server then uses the engagement's, or
    // the person's — and is not ₹0, which `readRateInput` keeps apart.
    const typedRate = readRateInput(manualHourlyRate);
    if (typedRate.kind === "invalid") {
      setError(typedRate.message);
      return;
    }
    const hourlyRate = typedRate.kind === "rate" ? typedRate.paise : undefined;
    setManualSaving(true);
    try {
      const { rate } = await createManualEntry({
        client_id: manualClientId || undefined,
        engagement_id: manualEngagementId || undefined,
        description: manualDescription || undefined,
        started_at: manualStarted,
        ended_at: manualEnded,
        is_billable: manualBillable,
        hourly_rate_paise: hourlyRate,
      });
      setRateNotice(rate && (rate.notes ?? []).length ? rate.notes.join(" ") : null);
      setShowManual(false);
      setManualClientId("");
      setManualEngagementId("");
      setManualDescription("");
      setManualStarted("");
      setManualEnded("");
      setManualHourlyRate("");
      await Promise.all([loadEntries(), loadSummary()]);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to save entry");
    } finally {
      setManualSaving(false);
    }
  };

  const handleDelete = async (id: string) => {
    if (!(await confirmDialog({ message: "Delete this time entry?", danger: true, confirmLabel: "Delete" }))) return;
    try {
      await deleteTimeEntry(id);
      await Promise.all([loadEntries(), loadSummary()]);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to delete");
    }
  };

  const handleExport = async (fmt: "csv" | "xlsx") => {
    setExporting(fmt);
    try {
      await api.timeEntries.exportEntries({
        fmt,
        client_id: exportClientId || undefined,
        date_from: exportDateFrom || undefined,
        date_to: exportDateTo || undefined,
      });
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Failed to export");
    } finally {
      setExporting(null);
    }
  };


  return (
    <div className="p-4 sm:p-6 space-y-6 max-w-5xl mx-auto">
      <PageHeader
        title="Time Tracking"
        subtitle="Track billable and non-billable hours"
        actions={
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={() => setShowManual(true)} className="gap-1.5">
              <Plus size={14} /> Manual Entry
            </Button>
            {!isRunning && (
              <Button size="sm" onClick={() => setShowStart(true)} className="gap-1.5 bg-state-ready text-white hover:bg-state-ready/90">
                <Play size={14} /> Start Timer
              </Button>
            )}
          </div>
        }
      />

      {error && (
        <div role="alert" className="flex items-center gap-2 text-sm text-state-problem bg-state-problem-surface border border-state-problem-border rounded-lg px-4 py-3">
          <AlertCircle size={14} /> {error}
          <button aria-label="Dismiss this message" onClick={() => setError(null)} className="ml-auto"><X size={14} /></button>
        </div>
      )}

      {rateNotice && (
        <div role="status" className="flex items-center gap-2 text-sm text-ps-body bg-ps-bg border rounded-lg px-4 py-3">
          <IndianRupee size={14} /> {rateNotice}
          <button onClick={() => setRateNotice(null)} className="ml-auto" aria-label="Dismiss"><X size={14} /></button>
        </div>
      )}

      <div role="tablist" className="flex gap-1 border-b ps-tabs">
        {TABS.map(([id, label]) => (
          <button
            key={id}
            role="tab"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px ${
              tab === id ? "border-brand text-brand" : "border-transparent text-ps-label hover:text-ps-body"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === "week" && <MyWeekPanel week={askedWeek} onChanged={() => { void loadEntries(); }} />}
      {tab === "team" && <TeamWeeksPanel clients={clients} week={askedWeek} />}
      {canSeeBilling && tab === "unbilled" && <UnbilledWorkPanel clients={clients} canEdit={canEditRates} />}
      {canSeeBilling && tab === "rates" && <BillingRatesPanel clients={clients} canEdit={canEditRates} />}
      {canSeeBilling && tab === "rates" && <EngagementBudgetsPanel clients={clients} canEdit={canEditRates} />}

      {tab === "mine" && (<>
      {/* Live Timer */}
      {isRunning && runningEntry && (
        <Card className="border-state-ready-border bg-state-ready-surface">
          <CardContent className="py-4 flex items-center justify-between gap-4">
            <div className="flex items-center gap-3">
              <div className="w-3 h-3 rounded-full bg-state-ready-solid animate-pulse" />
              <div>
                <p className="text-sm font-semibold text-state-ready">Timer Running</p>
                <p className="text-xs text-state-ready">
                  {runningEntry.client_id ? (clientMap.get(runningEntry.client_id) ?? "Unknown client") : "No client"}
                  {runningEntry.description ? ` — ${runningEntry.description}` : ""}
                </p>
              </div>
            </div>
            <div className="flex items-center gap-4">
              <span className="font-mono text-2xl font-bold text-state-ready">{formatElapsed(elapsed)}</span>
              <Button
                size="sm"
                variant="outline"
                onClick={handleStopTimer}
                className="gap-1.5 border-state-ready text-state-ready hover:bg-state-ready-hover"
              >
                <Square size={13} /> Stop
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Stats: the server's sums for the period chosen here (POST-A-156). */}
      <div className="space-y-2">
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label htmlFor="time-summary-period" className="block text-xs font-medium text-ps-body mb-1">Your hours for</label>
            <select id="time-summary-period" value={summaryPeriod}
              onChange={e => {
                const next = e.target.value as "week" | "month" | "range";
                setSummaryPeriod(next);
                if (next !== "range") { void loadSummary({ period: next }); return; }
                // A range shows nothing until its days are given: the previous period's figures under "A range of days" would be misread.
                summarySeq.current += 1;
                setSummary(null);
                setSummaryProblem(null);
              }}
              className="border rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand/30">
              <option value="week">This week</option>
              <option value="month">This month</option>
              <option value="range">A range of days</option>
            </select>
          </div>
          {summaryPeriod === "range" && (
            <>
              <div>
                <label className="block text-xs font-medium text-ps-body mb-1">First day</label>
                <DateInput aria-label="Hours from" value={rangeFrom} onChange={v => setRangeFrom(v)}
                  onStateChange={rangeDates.watch("hours-from", "First day")}
                  className="border rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              <div>
                <label className="block text-xs font-medium text-ps-body mb-1">Last day</label>
                <DateInput aria-label="Hours to" anchor={rangeFrom || null} notBefore={rangeFrom || null}
                  value={rangeTo} onChange={v => setRangeTo(v)}
                  onStateChange={rangeDates.watch("hours-to", "Last day")}
                  className="border rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand/30" />
              </div>
              <Button variant="outline" size="sm" disabled={!rangeFrom || !rangeTo}
                onClick={() => {
                  if (rangeDates.first) {
                    summarySeq.current += 1;
                    summaryAsk.current = { period: "range" };
                    setSummary(null);
                    rangeDates.refuseWith(setSummaryProblem);
                    return;
                  }
                  void loadSummary({ period: "range", date_from: rangeFrom, date_to: rangeTo });
                }}>
                Show hours
              </Button>
            </>
          )}
        </div>
        {summaryProblem && <p role="alert" className="text-xs text-state-problem">{summaryProblem}</p>}
        {!summary && !summaryProblem && summaryPeriod === "range" && (
          <p className="text-xs text-ps-hint">Choose the first and the last day, then Show hours.</p>
        )}
        {summary && (
          <p className="text-xs text-ps-hint" data-testid="time-summary-window">
            Your own finished time from {formatDate(summary.date_from)} to {formatDate(summary.date_to)}, by the day each entry started,
            in India (the entries listed below may include other members&apos;)
            {summary.running > 0
              ? `. ${summary.running} timer${summary.running === 1 ? " is" : "s are"} still running and not counted.`
              : "."}
          </p>
        )}
      </div>
      <div className="grid grid-cols-3 gap-4 max-sm:grid-cols-1">
        <Card>
          <CardContent className="py-4">
            <p className="text-xs text-ps-label">Total Hours</p>
            <p className="text-2xl font-bold text-ps-ink mt-1" data-testid="time-total">{summary ? formatDuration(summary.total_minutes) : "—"}</p>
            <p className="text-xs text-ps-hint">
              {summary ? `${summary.entries_count} finished entr${summary.entries_count === 1 ? "y" : "ies"}` : "Not read"}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="py-4">
            <p className="text-xs text-ps-label">Billable Hours</p>
            <p className="text-2xl font-bold text-brand mt-1" data-testid="time-billable">{summary ? formatDuration(summary.billable_minutes) : "—"}</p>
            <p className="text-xs text-ps-hint">
              {summary && summary.total_minutes > 0 ? `${Math.round((summary.billable_minutes / summary.total_minutes) * 100)}% of total` : "—"}
            </p>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="py-4">
            <p className="text-xs text-ps-label">Non-Billable</p>
            <p className="text-2xl font-bold text-ps-label mt-1" data-testid="time-non-billable">{summary ? formatDuration(summary.non_billable_minutes) : "—"}</p>
            <p className="text-xs text-ps-hint">
              {summary && summary.total_minutes > 0 ? `${Math.round((summary.non_billable_minutes / summary.total_minutes) * 100)}% of total` : "—"}
            </p>
          </CardContent>
        </Card>
      </div>

      {/* Export */}
      <Card>
        <CardContent className="py-3 flex flex-wrap items-end gap-3">
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">Client</label>
            <ClientLookup ariaLabel="Client to export"
              clients={clients}
              value={exportClientId}
              onChange={setExportClientId}
              placeholder="All clients"
              clearable
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">From</label>
            <DateInput aria-label="Export from"
              value={exportDateFrom}
              onChange={v => setExportDateFrom(v)}
              className="border rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand/30"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-ps-body mb-1">To</label>
            <DateInput aria-label="Export to"
              anchor={exportDateFrom || null} notBefore={exportDateFrom || null}
              value={exportDateTo}
              onChange={v => setExportDateTo(v)}
              className="border rounded-lg px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-brand/30"
            />
          </div>
          <div className="flex gap-2 ml-auto">
            <Button variant="outline" size="sm" onClick={() => handleExport("csv")} disabled={exporting !== null} className="gap-1.5">
              {exporting === "csv" ? <Loader2 className="animate-spin" size={13} /> : <Download size={13} />} Export CSV
            </Button>
            <Button variant="outline" size="sm" onClick={() => handleExport("xlsx")} disabled={exporting !== null} className="gap-1.5">
              {exporting === "xlsx" ? <Loader2 className="animate-spin" size={13} /> : <Download size={13} />} Export XLSX
            </Button>
          </div>
        </CardContent>
      </Card>

      {/* Entries List */}
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-3 pb-3">
          <CardTitle className="text-sm font-semibold">Recent Entries</CardTitle>
          <div className="w-64 max-w-full"><ClientLookup ariaLabel="Show the entries of one client" placeholder="Every client" clearable clients={clients} value={entriesOf} onChange={setEntriesOf} /></div>
        </CardHeader>
        <CardContent className="p-0">
          {loading ? (
            <SectionPlaceholder label="Loading time entries" rows={5} cols={5} />
          ) : entries.length === 0 ? (
            <EmptyState
              className="py-12"
              icon={<Clock size={28} />}
              title={entriesOf ? "No time is recorded for this client" : "No time entries yet"}
              description="Start a timer when you begin work for a client, or add the hours afterwards as a manual entry."
              action={
                <EmptyStateActions>
                  {!isRunning && <EmptyStateAction requires={["time_entry", "write"]} icon={<Play size={14} />} label="Start Timer" onClick={() => setShowStart(true)} />}
                  <EmptyStateAction requires={["time_entry", "write"]} icon={<Plus size={14} />} label="Manual Entry" variant="secondary" onClick={() => setShowManual(true)} />
                </EmptyStateActions>
              }
            />
          ) : (
            <div className="divide-y">
              {entries.map((e) => (
                <div key={e.id} className="flex items-center gap-4 px-5 py-3 hover:bg-ps-bg">
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-medium text-ps-ink truncate">
                        {e.client_id ? (clientMap.get(e.client_id) ?? "Unknown") : "No client"}
                      </span>
                      {e.is_billable ? (
                        <Badge className="text-3xs px-1.5 py-0 bg-brand-surface text-brand">Billable</Badge>
                      ) : (
                        <Badge className="text-3xs px-1.5 py-0 bg-ps-muted text-ps-label">Non-billable</Badge>
                      )}
                    </div>
                    {e.description && (
                      <p className="text-xs text-ps-label truncate mt-0.5">{e.description}</p>
                    )}
                    <p className="text-2xs text-ps-hint mt-0.5">
                      {formatDate(e.started_at)} {formatTime(e.started_at)}
                      {e.ended_at ? ` → ${formatTime(e.ended_at)}` : ""}
                    </p>
                  </div>
                  <div className="text-right shrink-0 flex items-center gap-3">
                    <div>
                      <p className="text-sm font-semibold text-ps-ink">
                        {e.duration_minutes ? formatDuration(e.duration_minutes) : "—"}
                      </p>
                      {/* What the SERVER says this time is worth. It used to be multiplied
                          here from `hourly_rate_paise`, which no timer-started entry
                          carried, so the figure was simply absent — and an entry with no
                          rate looked the same as one worth nothing. */}
                      {e.is_billable && e.ended_at && (
                        e.value_paise === null || e.value_paise === undefined ? (
                          <p className="text-2xs text-state-problem">No rate</p>
                        ) : (
                          <p className="text-2xs text-ps-label flex items-center justify-end gap-0.5">
                            {formatPaise(e.value_paise)}
                          </p>
                        )
                      )}
                    </div>
                    {mayDeleteTime && (
                      <Button aria-label="Delete this time entry" variant="plain" size="none"
                        onClick={() => handleDelete(e.id)}
                        className="p-1.5 rounded text-ps-hint hover:text-state-problem hover:bg-state-problem-hover transition-colors"
                      >
                        <Trash2 size={13} />
                      </Button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
          <div className="px-5">
            <ListWindowNotice
              hasMore={entryWindow.hasMore}
              what={windowDescription(entries.length, "entries", "latest")}
              limit={entryWindow.limit}
              maxLimit={entryWindow.maxLimit}
              busy={showingMore}
              elsewhere="The export has all of them."
              onShowMore={async (next) => {
                setShowingMore(true);
                try { await loadEntries(next); } finally { setShowingMore(false); }
              }}
            />
          </div>
        </CardContent>
      </Card>

      </>)}

      {/* Start Timer Dialog */}
      {showStart && (
        <Modal title="Start Timer" onClose={() => { if (!starting) setShowStart(false); }}>
            <div className="space-y-3">
              <div>
                <label className="block text-xs font-medium text-ps-body mb-1">Client</label>
                <ClientLookup ariaLabel="Client"
                  clients={clients}
                  value={startClientId}
                  onChange={setStartClientId}
                  placeholder="No client"
                  clearable
                />
              </div>
              <EngagementPicker
                id="start-engagement"
                clientId={startClientId}
                value={startEngagementId}
                onChange={setStartEngagementId}
              />
              <div>
                <label className="block text-xs font-medium text-ps-body mb-1">Description</label>
                <input aria-label="Description"
                  value={startDescription}
                  onChange={e => setStartDescription(e.target.value)}
                  className="w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand/30"
                  placeholder="What are you working on?"
                />
              </div>
              <div className="flex items-center gap-2">
                <input
                  type="checkbox"
                  id="billable-start"
                  checked={startBillable}
                  onChange={e => setStartBillable(e.target.checked)}
                  className="rounded"
                />
                <label htmlFor="billable-start" className="text-sm text-ps-body">Billable</label>
              </div>
            </div>
            <div className="flex gap-2 justify-end pt-1">
              <Button variant="outline" size="sm" onClick={() => setShowStart(false)}>Cancel</Button>
              <Button
                size="sm"
                onClick={handleStartTimer}
                disabled={starting}
                className="bg-state-ready text-white hover:bg-state-ready/90 gap-1.5"
              >
                {starting ? <Loader2 className="animate-spin" size={13} /> : <Play size={13} />}
                Start
              </Button>
            </div>
        </Modal>
      )}

      {/* Manual Entry Dialog */}
      {showManual && (
        <Modal title="Manual Time Entry" onClose={() => { if (!manualSaving) setShowManual(false); }}>
            <div className="space-y-3">
              <div>
                <label className="block text-xs font-medium text-ps-body mb-1">Client</label>
                <ClientLookup ariaLabel="Client"
                  clients={clients}
                  value={manualClientId}
                  onChange={setManualClientId}
                  placeholder="No client"
                  clearable
                />
              </div>
              <EngagementPicker
                id="manual-engagement"
                clientId={manualClientId}
                value={manualEngagementId}
                onChange={setManualEngagementId}
              />
              <div>
                <label className="block text-xs font-medium text-ps-body mb-1">Description</label>
                <input aria-label="Description"
                  value={manualDescription}
                  onChange={e => setManualDescription(e.target.value)}
                  className="w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand/30"
                  placeholder="What did you work on?"
                />
              </div>
              <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                <div>
                  <label className="block text-xs font-medium text-ps-body mb-1">Start *</label>
                  <input aria-label="Start"
                    type="datetime-local"
                    value={manualStarted}
                    onChange={e => setManualStarted(e.target.value)}
                    className="w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand/30"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-ps-body mb-1">End *</label>
                  <input aria-label="End"
                    type="datetime-local"
                    value={manualEnded}
                    onChange={e => setManualEnded(e.target.value)}
                    className="w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand/30"
                  />
                </div>
              </div>
              <div className="flex items-center gap-4">
                <div className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    id="billable-manual"
                    checked={manualBillable}
                    onChange={e => setManualBillable(e.target.checked)}
                    className="rounded"
                  />
                  <label htmlFor="billable-manual" className="text-sm text-ps-body">Billable</label>
                </div>
                {manualBillable && (
                  <div className="flex-1">
                    <input aria-label="Hourly rate (₹)"
                      type="number"
                      min="0"
                      step="0.01"
                      value={manualHourlyRate}
                      onChange={e => setManualHourlyRate(e.target.value)}
                      className="w-full border rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-brand/30"
                      placeholder="Rate ₹/hr"
                      title="Leave empty to use the engagement's rate, or your own"
                    />
                  </div>
                )}
              </div>
            </div>
            <div className="flex gap-2 justify-end pt-1">
              <Button disabled={manualSaving} variant="outline" size="sm" onClick={() => setShowManual(false)}>Cancel</Button>
              <Button
                size="sm"
                onClick={handleManualEntry}
                disabled={manualSaving || !manualStarted || !manualEnded}
              >
                {manualSaving ? <Loader2 className="animate-spin mr-1" size={13} /> : null}
                Save Entry
              </Button>
            </div>
        </Modal>
      )}
    </div>
  );
}
