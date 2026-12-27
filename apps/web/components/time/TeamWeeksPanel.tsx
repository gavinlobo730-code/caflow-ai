"use client";

/**
 * Everybody's week, for whoever may approve time (POST-B-325): who has sent theirs, what is in it, and approving it or sending it back.
 *
 * Who may decide which week is the server's answer on each row (nobody approves their own but a Partner; a week with time for a client the approver is not
 * assigned to is somebody else's), and its reason is shown where a button is not. What is decided is the week as it was read: one taken back and sent again
 * since is refused, and the list is read again.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { arrayOrEmpty } from "@/lib/api/shape";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { promptDialog } from "@/components/ui/confirm-dialog";
import { WeekPicker } from "@/components/time/WeekPicker";
import { STATUS_CLASS } from "@/components/time/MyWeekPanel";
import { failureSentence } from "@/lib/api/failureSentence";
import { formatDuration, listTimeEntries } from "@/lib/data/timeTracking";
import { formatDate, formatTime } from "@/lib/dates/format";
import { readTeamWeek, waitingElsewhere, type TeamMemberWeek, type TeamWeek } from "@/lib/time/timesheets";
import type { Client, TimeEntry } from "@/lib/types";

type Opened = { userId: string; entries: TimeEntry[] | null; more: boolean; problem: string | null };

export function TeamWeeksPanel({ clients, week: asked }: { clients: Client[]; week: string | null }) {
  const [team, setTeam] = useState<TeamWeek | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [saving, setSaving] = useState<string | null>(null);
  const [reading, setReading] = useState(false);
  const [opened, setOpened] = useState<Opened | null>(null);
  const seq = useRef(0);
  const clientName = new Map(clients.map((c) => [c.id, c.client_name]));

  const load = useCallback(async (day: string | null, keepProblem = false) => {
    const mine = ++seq.current;
    setReading(true);
    try {
      const res = await api.timesheets.team(day);
      const read = res.success ? readTeamWeek(res.data) : null;
      if (mine !== seq.current) return;
      if (!read) throw new Error(res.error ?? "The team's weeks could not be read.");
      setTeam(read);
      setOpened(null);
      if (!keepProblem) setProblem(null);
    } catch (e) {
      if (mine === seq.current) setProblem(failureSentence(e, "The team's weeks could not be read.", "read"));
    } finally {
      if (mine === seq.current) setReading(false);
    }
  }, []);

  useEffect(() => { void load(asked); }, [load, asked]);

  async function open(member: TeamMemberWeek) {
    if (!team) return;
    if (opened?.userId === member.userId) { setOpened(null); return; }
    setOpened({ userId: member.userId, entries: null, more: false, problem: null });
    try {
      const got = await listTimeEntries({ user_id: member.userId, date_from: team.weekStart, date_to: team.weekEnd, limit: 200 });
      setOpened((now) => (now?.userId === member.userId ? { ...now, entries: arrayOrEmpty<TimeEntry>(got.entries), more: got.has_more === true } : now));
    } catch (e) {
      setOpened((now) => (now?.userId === member.userId ? { ...now, problem: failureSentence(e, "Their entries could not be read.", "read") } : now));
    }
  }

  async function decide(member: TeamMemberWeek, decision: "approve" | "return") {
    if (!team || saving) return;
    let note: string | null = null;
    if (decision === "return") {
      note = await promptDialog({
        title: `Send back ${member.name}'s week?`, message: "They can change its time again. Say what is to be corrected.", label: "What is to be corrected",
        required: true, multiline: true, confirmLabel: "Send back",
      });
      if (note === null) return;
    }
    setSaving(member.userId);
    setProblem(null);
    let failed = false;
    try {
      const res = await api.timesheets.decide({ user_id: member.userId, week_start: team.weekStart, decision, note, submitted_at: member.submittedAt });
      if (!res.success) throw new Error(res.error ?? "The week could not be decided.");
    } catch (e) {
      failed = true;
      setProblem(failureSentence(e, "The week could not be decided."));
    }
    // Read again either way: a refusal usually means the week changed since it was read.
    await load(team.weekStart, failed);
    setSaving(null);
  }

  const elsewhere = waitingElsewhere(team);

  return (
    <div className="space-y-4" data-team-weeks>
      {problem && <p role="alert" className="text-sm text-state-problem">{problem}</p>}
      {!team ? (!problem && <LoadingRegion label="Reading the team's weeks"><SkeletonText lines={5} /></LoadingRegion>) : (
        <Card>
          <CardContent className="py-5 space-y-4">
            <WeekPicker weekStart={team.weekStart} weekEnd={team.weekEnd} disabled={reading || saving !== null} onPick={(w) => { void load(w); }} />
            {elsewhere.length > 0 && (
              <div className="flex flex-wrap items-center gap-2 text-xs text-ps-body">
                <span>Also waiting:</span>
                {elsewhere.map((w) => (
                  <button key={w.weekStart} type="button" className="text-link hover:underline" disabled={reading || saving !== null} onClick={() => { void load(w.weekStart); }}>
                    week of {formatDate(w.weekStart)} ({w.count})
                  </button>
                ))}
                {team.waitingMore && <span className="text-ps-hint">and more after these.</span>}
              </div>
            )}
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead><tr className="bg-ps-bg text-left text-xs text-ps-label">
                  <th className="px-3 py-2 font-medium">Member</th>
                  <th className="px-3 py-2 font-medium">Status</th>
                  <th className="px-3 py-2 font-medium text-right">Recorded</th>
                  <th className="px-3 py-2 font-medium text-right">Billable</th>
                  <th className="px-3 py-2 font-medium"><span className="sr-only">Actions</span></th>
                </tr></thead>
                <tbody className="divide-y">
                  {team.members.map((m) => (
                    <MemberRows key={m.userId} member={m} saving={saving} busy={reading || saving !== null} opened={opened?.userId === m.userId ? opened : null}
                      clientName={clientName} onOpen={() => open(m)} onDecide={(d) => decide(m, d)} />
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}

function MemberRows({ member: m, saving, busy, opened, clientName, onOpen, onDecide }: {
  member: TeamMemberWeek; saving: string | null; busy: boolean; opened: Opened | null; clientName: Map<string, string>;
  onOpen: () => Promise<void>; onDecide: (decision: "approve" | "return") => Promise<void>;
}) {
  return (
    <>
      <tr data-member={m.userId}>
        <td className="px-3 py-2 text-ps-ink">{m.name}</td>
        <td className="px-3 py-2">
          <span className={`font-medium ${STATUS_CLASS[m.status]}`}>{m.statusWords}</span>
          {m.status === "approved" && m.decidedByName && <span className="text-ps-hint"> by {m.decidedByName}</span>}
          {m.status === "returned" && m.note && <span className="block text-2xs text-ps-hint">{m.note}</span>}
          {m.whyNot && <span className="block text-2xs text-ps-hint">{m.whyNot}</span>}
          {m.unpriced ? <span className="block text-2xs text-state-attention">{m.unpriced} billable {m.unpriced === 1 ? "entry has" : "entries have"} no rate</span> : null}
        </td>
        <td className="px-3 py-2 text-right whitespace-nowrap">{m.minutes === null ? "—" : formatDuration(m.minutes)}</td>
        <td className="px-3 py-2 text-right whitespace-nowrap">{m.billableMinutes === null ? "—" : formatDuration(m.billableMinutes)}</td>
        <td className="px-3 py-2">
          <div className="flex justify-end gap-2">
            <Button variant="outline" size="sm" aria-expanded={opened !== null} onClick={onOpen}>{opened ? "Hide" : "Entries"}</Button>
            {m.canSendBack && <Button variant="outline" size="sm" disabled={busy} onClick={() => onDecide("return")}>Send back</Button>}
            {m.canApprove && <Button size="sm" disabled={busy} onClick={() => onDecide("approve")}>{saving === m.userId ? "Saving…" : "Approve"}</Button>}
          </div>
        </td>
      </tr>
      {opened && (
        <tr data-member-entries={m.userId}>
          <td colSpan={5} className="px-3 py-3 bg-ps-bg">
            {opened.problem ? <p role="alert" className="text-sm text-state-problem">{opened.problem}</p>
              : !opened.entries ? <LoadingRegion label="Reading their entries"><SkeletonText lines={2} /></LoadingRegion>
                : opened.entries.length === 0 ? <p className="text-sm text-ps-hint">Nothing is recorded in this week on a client you can see.</p>
                  : (
                    <ul className="space-y-1">
                      {opened.entries.map((e) => (
                        <li key={e.id} className="flex flex-wrap gap-x-3 text-xs text-ps-body">
                          <span className="whitespace-nowrap">{formatDate(e.started_at)} {formatTime(e.started_at)}</span>
                          <span className="font-medium text-ps-ink">{e.client_id ? (clientName.get(e.client_id) ?? "Unknown client") : "No client"}</span>
                          <span className="flex-1 min-w-0 truncate">{e.description ?? ""}</span>
                          <span className="whitespace-nowrap">{e.ended_at ? formatDuration(e.duration_minutes ?? 0) : "Running"}{e.is_billable ? "" : ", not billable"}</span>
                        </li>
                      ))}
                      {opened.more && <li className="text-2xs text-ps-hint">Only the latest 200 entries are listed.</li>}
                    </ul>
                  )}
          </td>
        </tr>
      )}
    </>
  );
}
