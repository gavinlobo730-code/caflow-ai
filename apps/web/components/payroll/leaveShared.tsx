"use client";

/** The parts of leave that the practice's screen and the employee's own page both draw (POST-B-154): the days somebody asks for, a request in words, and a balance. */
import { useState } from "react";
import type { LeaveAsked, LeaveBalanceLine, LeaveRequestRow } from "@/lib/api/leave";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { parseQuantity } from "@/lib/money/rupeeInput";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";

export const FIELD = "border border-ps-border rounded-lg px-2 py-1.5 text-xs outline-none focus:border-brand w-full mt-1 bg-white";
export const LABEL = "text-2xs text-ps-label block";
export const LINK = "text-2xs text-link hover:underline disabled:opacity-40";

export const daysInWords = (n: number) => (n === 1 ? "1 day" : `${n} days`);

const SAID: Record<LeaveRequestRow["status"], string> = {
  asked: "Waiting to be decided", approved: "Approved", refused: "Refused", withdrawn: "Taken back", cancelled: "Cancelled",
};

/** "Asha: 2.5 days of Casual leave, 05 Nov 2026 from midday to 07 Nov 2026". */
export function requestInWords(r: LeaveRequestRow, whose: boolean): string {
  const from = `${formatDate(r.first_day)}${r.from_midday ? (r.first_day === r.last_day ? ", second half" : " from midday") : ""}`;
  const until = r.first_day === r.last_day ? (r.until_midday ? ", first half" : "") : ` to ${formatDate(r.last_day)}${r.until_midday ? " until midday" : ""}`;
  return `${whose ? `${r.employee}: ` : ""}${daysInWords(r.days)} of ${r.kind}, ${from}${until}`;
}

export function requestState(r: LeaveRequestRow): string {
  const unpaid = r.status === "approved" && r.unpaid_days ? `, ${r.unpaid_days === r.days ? "without pay" : `${daysInWords(r.unpaid_days)} without pay`}` : "";
  const by = r.decided_by_colleague ? ` by ${r.decided_by_colleague}` : "";
  return `${SAID[r.status]}${unpaid}${by}${r.decision_note ? `. ${r.decision_note}` : ""}`;
}

/** What is left, or why it is not known. A figure nobody recorded is never drawn as nil. */
export function LeftInWords({ line }: { line: LeaveBalanceLine }) {
  if (!line.is_counted) return <span className="text-ps-label">No balance is kept</span>;
  if (line.left === null) return <span className="text-ps-label">Not recorded</span>;
  return <span className={`font-semibold ${line.left > 0 ? "text-ps-ink" : "text-state-problem"}`}>{daysInWords(line.left)}</span>;
}

type Half = "whole" | "first" | "second";

/** The days of one leave. `before` is what a screen asks above them (whose leave it is); `more` is what it asks below. */
export function LeaveDaysForm({ kinds, busy, action, before, more, ready = true, onSend, onCancel }: {
  kinds: { id: string; name: string; half_days: boolean }[]; busy: boolean; action: string; before?: React.ReactNode; more?: React.ReactNode; ready?: boolean;
  onSend: (asked: LeaveAsked) => Promise<void>; onCancel: () => void;
}) {
  const [kindId, setKindId] = useState("");
  const [first, setFirst] = useState("");
  const [last, setLast] = useState("");
  const [firstHalf, setFirstHalf] = useState<Half>("whole");
  const [lastHalf, setLastHalf] = useState<Half>("whole");
  const [reason, setReason] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();
  const halves = kinds.find((k) => k.id === kindId)?.half_days ?? false;
  const one = first !== "" && (last === "" || last === first);

  async function send() {
    if (dates.first) { dates.refuseWith(setProblem); return; }
    if (!first) { setProblem("Type the first day of the leave."); return; }
    setProblem(null);
    await onSend({
      kind_id: kindId, first_day: first, last_day: last || first, from_midday: halves && firstHalf === "second", until_midday: halves && (one ? firstHalf : lastHalf) === "first",
      reason: reason.trim() || null,
    });
  }

  return (
    <fieldset disabled={busy} className="rounded-xl border border-ps-border p-3 space-y-3">
      <legend className="px-1 text-2xs font-semibold text-ps-ink">{action}</legend>
      {problem && <Callout tone="problem">{problem}</Callout>}
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        {before}
        <label className={LABEL}>Kind of leave
          <select value={kindId} onChange={(e) => setKindId(e.target.value)} className={FIELD}>
            <option value="">Choose</option>
            {kinds.map((k) => <option key={k.id} value={k.id}>{k.name}</option>)}
          </select>
        </label>
        <label className={LABEL}>First day
          <DateInput id="leave-first-day" value={first} onChange={setFirst} onStateChange={dates.watch("leave-first-day", "First day")} className={FIELD} />
        </label>
        <label className={LABEL}>Last day (leave empty for one day)
          <DateInput id="leave-last-day" value={last} onChange={setLast} onStateChange={dates.watch("leave-last-day", "Last day")} className={FIELD} />
        </label>
        {halves && (
          <label className={LABEL}>{one || !first ? "That day" : "On the first day"}
            <select value={firstHalf} onChange={(e) => setFirstHalf(e.target.value as Half)} className={FIELD}>
              <option value="whole">The whole day</option>
              {one && <option value="first">The first half</option>}
              <option value="second">{one ? "The second half" : "From midday"}</option>
            </select>
          </label>
        )}
        {halves && !one && first && (
          <label className={LABEL}>On the last day
            <select value={lastHalf} onChange={(e) => setLastHalf(e.target.value as Half)} className={FIELD}>
              <option value="whole">The whole day</option>
              <option value="first">Until midday</option>
            </select>
          </label>
        )}
        <label className={`${LABEL} sm:col-span-2`}>Reason (optional)
          <input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} className={FIELD} />
        </label>
      </div>
      {more}
      <div className="flex items-center gap-3">
        <Button size="sm" flight={flight} disabled={busy || !kindId || !ready} onClick={() => send()}>{busy ? "Saving…" : action}</Button>
        <button type="button" onClick={onCancel} className="text-2xs text-ps-body hover:underline">Cancel</button>
      </div>
    </fieldset>
  );
}

/** A request waiting for somebody: approve it, approve part of it without pay, or refuse it. The server says when the balance does not cover it. */
export function Decide({ row, busy, whose, onDecide }: {
  row: LeaveRequestRow; busy: boolean; whose: boolean; onDecide: (body: { approve: boolean; unpaid_days: number | null; note: string | null }) => Promise<void>;
}) {
  const [unpaid, setUnpaid] = useState("");
  const [note, setNote] = useState("");
  const { flight } = useSingleFlight();
  const typed = unpaid.trim() === "" ? null : parseQuantity(unpaid);
  const wrong = unpaid.trim() !== "" && typed === null;
  return (
    <section aria-label={requestInWords(row, true)} className="border-t border-ps-border pt-3 text-xs text-ps-body space-y-2">
      <p className="font-medium text-ps-ink">{requestInWords(row, whose)}</p>
      {row.reason && <p className="text-2xs text-ps-label">{row.reason}</p>}
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        <label className={LABEL}>Days of it without pay (leave empty if the balance covers it)
          <input type="text" inputMode="decimal" value={unpaid} onChange={(e) => setUnpaid(e.target.value)} className={FIELD} aria-invalid={wrong} />
        </label>
        <label className={LABEL}>Note (optional)
          <input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} className={FIELD} />
        </label>
      </div>
      {wrong && <p role="alert" className="text-2xs text-state-problem">That is not a number of days.</p>}
      <div className="flex items-center gap-3">
        <Button size="sm" flight={flight} disabled={busy || wrong} onClick={() => onDecide({ approve: true, unpaid_days: typed, note: note.trim() || null })}>Approve</Button>
        <Button size="sm" variant="outline" flight={flight} disabled={busy} onClick={() => onDecide({ approve: false, unpaid_days: null, note: note.trim() || null })}>Refuse</Button>
      </div>
    </section>
  );
}
