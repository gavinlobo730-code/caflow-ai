"use client";

/**
 * The member's own week: what they recorded on each day, and sending it for approval (POST-B-325).
 *
 * Once a week is sent its time is kept as it is until the member takes it back or an approver sends it back; the server refuses a change and this screen says
 * so before anybody tries. Every figure, every status and every reason is the server's.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { WeekPicker } from "@/components/time/WeekPicker";
import { failureSentence } from "@/lib/api/failureSentence";
import { formatDuration } from "@/lib/data/timeTracking";
import { formatDate, formatWeekdayDate } from "@/lib/dates/format";
import { readMyWeek, type MyWeek, type WeekStatus } from "@/lib/time/timesheets";

export const STATUS_CLASS: Readonly<Record<WeekStatus, string>> = {
  open: "text-ps-label", submitted: "text-state-attention", approved: "text-state-ready", returned: "text-state-problem",
};

export function MyWeekPanel({ week: asked, onChanged }: { week: string | null; onChanged: () => void }) {
  const [week, setWeek] = useState<MyWeek | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [reading, setReading] = useState(false);
  // A slow answer for an earlier week must not land over a later one's.
  const seq = useRef(0);

  const load = useCallback(async (day: string | null) => {
    const mine = ++seq.current;
    setReading(true);
    try {
      const res = await api.timesheets.mine(day);
      const read = res.success ? readMyWeek(res.data) : null;
      if (mine !== seq.current) return;
      if (!read) throw new Error(res.error ?? "Your week could not be read.");
      setWeek(read);
      setProblem(null);
    } catch (e) {
      if (mine === seq.current) setProblem(failureSentence(e, "Your week could not be read.", "read"));
    } finally {
      if (mine === seq.current) setReading(false);
    }
  }, []);

  useEffect(() => { void load(asked); }, [load, asked]);

  async function change(what: "submit" | "takeBack") {
    if (!week || saving) return;
    if (what === "submit" && !(await confirmDialog({
      title: "Send this week for approval?",
      message: week.entries === 0
        ? "You have recorded no time in this week. Sent as it is, it says you worked no hours."
        : `${formatDuration(week.minutes)} in ${week.entries} ${week.entries === 1 ? "entry" : "entries"}. Its time cannot be changed while it waits or once it is approved; you can take it back until then.`,
      confirmLabel: "Send for approval",
    }))) return;
    setSaving(true);
    setProblem(null);
    try {
      const res = what === "submit" ? await api.timesheets.submitMine(week.weekStart) : await api.timesheets.takeMineBack(week.weekStart);
      const read = res.success ? readMyWeek(res.data) : null;
      if (!read) throw new Error(res.error ?? "The week could not be changed.");
      setWeek(read);
      onChanged();
    } catch (e) {
      setProblem(failureSentence(e, "The week could not be changed."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="space-y-4" data-my-week>
      {problem && <p role="alert" className="text-sm text-state-problem">{problem}</p>}
      {!week ? (!problem && <LoadingRegion label="Reading your week"><SkeletonText lines={5} /></LoadingRegion>) : (
        <Card>
          <CardContent className="py-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <WeekPicker weekStart={week.weekStart} weekEnd={week.weekEnd} disabled={saving || reading} onPick={(w) => { void load(w); }} />
              <p className={`text-sm font-semibold ${STATUS_CLASS[week.status]}`} data-week-status>
                {week.statusWords}
                {week.status === "approved" && week.decidedByName ? ` by ${week.decidedByName}` : ""}
                {week.status === "submitted" && week.submittedAt ? `, sent ${formatDate(week.submittedAt)}` : ""}
              </p>
            </div>
            {week.status === "returned" && week.note && (
              <p role="status" className="text-sm text-ps-body bg-state-problem-surface border border-state-problem-border rounded-lg px-4 py-3">
                {week.decidedByName ?? "Your approver"} sent this week back: {week.note}
              </p>
            )}
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead><tr className="bg-ps-bg text-left text-xs text-ps-label">
                  <th className="px-3 py-2 font-medium">Day</th>
                  <th className="px-3 py-2 font-medium text-right">Recorded</th>
                  <th className="px-3 py-2 font-medium text-right">Billable</th>
                </tr></thead>
                <tbody className="divide-y">
                  {week.days.map((d) => (
                    <tr key={d.day}>
                      <td className="px-3 py-2 text-ps-ink">{formatWeekdayDate(d.day)}</td>
                      <td className="px-3 py-2 text-right">{d.minutes ? formatDuration(d.minutes) : "—"}</td>
                      <td className="px-3 py-2 text-right">{d.billableMinutes ? formatDuration(d.billableMinutes) : "—"}</td>
                    </tr>
                  ))}
                  <tr className="font-semibold">
                    <td className="px-3 py-2">The week</td>
                    <td className="px-3 py-2 text-right" data-week-total>{formatDuration(week.minutes)}</td>
                    <td className="px-3 py-2 text-right">{formatDuration(week.billableMinutes)}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              {week.canTakeBack
                ? <Button variant="outline" onClick={() => change("takeBack")} disabled={saving || reading}>{saving ? "Taking it back…" : "Take it back"}</Button>
                : week.status !== "approved" && <Button onClick={() => change("submit")} disabled={saving || reading || !week.canSubmit}>{saving ? "Sending…" : "Send for approval"}</Button>}
              <p className="text-xs text-ps-hint">
                {week.status === "approved" ? "An approved week is kept as it is. If something is wrong, ask for it to be sent back."
                  : week.status === "submitted" ? "Its time is kept as it is while it waits."
                    : week.whyNot ?? "Time is counted on the day it started, in India."}
              </p>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
