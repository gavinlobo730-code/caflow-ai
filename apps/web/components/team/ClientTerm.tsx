"use client";

import { useState } from "react";
import Link from "next/link";
import { api, type EndedAssignment, type StillHaveIt } from "@/lib/api";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Modal } from "@/components/ui/modal";

/** The last day a member has a client (POST-B-043). The day is included; from the day after it the server gives the member nothing of the client,
 *  and nobody has to remember to take it away. An empty box is no end. */
export function LastDayDialog({ memberId, memberName, clientId, clientName, lastDay, ended, onClose, onSaved }: {
  memberId: string; memberName: string; clientId: string; clientName: string;
  /** The day written now, or null for no end. */
  lastDay: string | null;
  /** The assignment has ended: saving gives the client again. */
  ended: boolean;
  onClose: () => void;
  /** `answer` says who else still has the client because this member gave it to them. */
  onSaved: (lastDay: string | null, answer?: StillHaveIt) => void;
}) {
  const [day, setDay] = useState(ended ? "" : lastDay ?? "");
  const [error, setError] = useState<string | null>(null);
  const dates = useDateProblems();
  const { flight, pending } = useSingleFlight();

  async function save() {
    if (dates.first) { dates.refuseWith(setError); return; }
    setError(null);
    try {
      const res = await api.assignments.setLastDay(memberId, clientId, day || null);
      if (!res.success) { setError(res.error ?? "The last day was not saved."); return; }
      onSaved(day || null, res.data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "The last day was not saved.");
    }
  }

  return (
    <Modal title={ended ? `Give ${clientName} again` : `Last day with ${clientName}`} maxWidthClass="max-w-md" onClose={() => { if (!pending) onClose(); }}
      note={ended ? `${memberName} had this client until ${formatDate(lastDay)}.` : undefined}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={pending}>Cancel</Button>
          <Button size="sm" flight={flight} onClick={save}>{ended ? "Give the client" : "Save"}</Button>
        </div>
      }>
      <div className="space-y-3 text-sm">
        <label className="block text-xs font-medium text-ps-label">Last day (leave empty for no end)
          <DateInput className="py-1.5 w-auto" id="assignment-last-day" aria-label="Last day" value={day} anchor={todayIstISO()} notBefore={todayIstISO()} onChange={(v) => setDay(v)}
            onStateChange={dates.watch("day", "Last day")} />
        </label>
        <p className="text-xs text-ps-hint">
          {memberName} can open this client up to and including this day. From the day after, it is taken away by itself. They are told a few days before,
          and the firm&apos;s Partners are told if any open work is left in their name.
        </p>
        {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}

/** The clients this member had until a day that has gone: who had what, and until when, with the way to give one again. */
export function EndedAssignments({ rows, nameOf, canAssign, onGive }: {
  rows: EndedAssignment[]; nameOf: (clientId: string) => string; canAssign: boolean; onGive: (row: EndedAssignment) => void;
}) {
  if (rows.length === 0) return null;
  return (
    <section aria-label="Ended" className="border-b border-ps-border bg-ps-bg px-4 py-3">
      <h3 className="text-2xs font-semibold uppercase tracking-wide text-ps-hint">Ended</h3>
      <ul className="mt-1 space-y-1">
        {rows.map((r) => (
          <li key={r.client_id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span className="text-ps-body">{nameOf(r.client_id)} <span className="text-xs text-ps-hint">until {formatDate(r.ends_on)}</span></span>
            {canAssign && (
              <Button variant="outline" size="sm" onClick={() => onGive(r)} aria-label={`Give ${nameOf(r.client_id)} again`}>Give again</Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}

export type ThroughTeam = { client_id: string; ends_on: string | null; access: "full" | "read_only" };

/** The clients a member has because their team has them, and by no assignment of their own (POST-B-043). They are changed on the Teams page. */
export function ThroughTeams({ rows, nameOf }: { rows: ThroughTeam[]; nameOf: (clientId: string) => string }) {
  if (rows.length === 0) return null;
  return (
    <section aria-label="Through a team" className="border-b border-ps-border px-4 py-3">
      <h3 className="text-2xs font-semibold uppercase tracking-wide text-ps-hint">Through a team</h3>
      <ul className="mt-1 space-y-1">
        {rows.map((r) => (
          <li key={r.client_id} className="text-sm text-ps-body">
            {nameOf(r.client_id)} <span className="text-xs text-ps-hint">{r.access === "read_only" ? "to look at only" : "to work on"}{r.ends_on ? `, until ${formatDate(r.ends_on)}` : ""}</span>
          </li>
        ))}
      </ul>
      <p className="mt-1 text-xs text-ps-hint">Change these on the <Link href="/team/teams" className="text-link hover:underline">Teams</Link> page. One ticked below as well is theirs as ticked, whatever the team has.</p>
    </section>
  );
}
