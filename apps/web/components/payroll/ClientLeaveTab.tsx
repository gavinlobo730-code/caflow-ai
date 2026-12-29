"use client";

/**
 * A CLIENT'S LEAVE FOR A CALENDAR YEAR (POST-B-154): what waits to be decided, what each person has left of each kind, and every request. What somebody brought in
 * reads "Not recorded" until it is typed, and so does what is left. Approved leave reaches pay only through the attendance sheet, which is filled from it and checked there.
 */
import { useCallback, useEffect, useState } from "react";
import { leaveApi, type LeaveBalanceLine, type LeavePerson, type LeaveRequestRow, type LeaveYear } from "@/lib/api/leave";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { todayIstISO } from "@/lib/dates/format";
import { parseQuantity } from "@/lib/money/rupeeInput";
import { Decide, LABEL, LeaveDaysForm, LeftInWords, LINK, requestInWords, requestState } from "@/components/payroll/leaveShared";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";

type Kinds = { id: string; name: string; half_days: boolean }[];
const card = "bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm";

export function ClientLeaveTab({ clientId }: { clientId: string }) {
  const { can } = usePermissions();
  const mayWrite = can("payroll", "write");
  const thisYear = Number(todayIstISO().slice(0, 4));
  const [year, setYear] = useState(thisYear);
  const [data, setData] = useState<LeaveYear | null>(null);
  const [kinds, setKinds] = useState<Kinds>([]);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [recording, setRecording] = useState(false);
  const [opened, setOpened] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [res, setup] = await Promise.all([leaveApi.year(clientId, year), leaveApi.setup(clientId)]);
      const read = objectWithLists<LeaveYear>(res.data, "people", "requests");
      const rules = objectWithLists<{ kinds: (Kinds[number] & { is_active: boolean })[] }>(setup.data, "kinds");
      if (!read || !rules) { setError("Couldn't read the client's leave."); return; }
      setData(read);
      setKinds(rules.kinds.filter((k) => k.is_active));
    } catch (e) {
      setError(failureSentence(e, "Couldn't read the client's leave.", "read"));
    }
  }, [clientId, year]);
  useEffect(() => { void load(); }, [load]);

  async function write(send: () => Promise<{ success: boolean; error?: string | null }>, said: string, done?: () => void) {
    setBusy(true); setError(null); setNote(null);
    try {
      const res = await send();
      if (!res.success) { setError(res.error || "That did not save."); return; }
      done?.();
      setNote(said);
      await load();
    } catch (e) {
      setError(failureSentence(e, "That did not save.", "write"));
    } finally {
      setBusy(false);
    }
  }

  const waiting = (data?.requests ?? []).filter((r) => r.status === "asked");
  const decided = (data?.requests ?? []).filter((r) => r.status !== "asked");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className={LABEL}>Calendar year
          <Select value={year} onChange={(e) => { setData(null); setYear(Number(e.target.value)); }} size="sm" className="mt-1">
            {[thisYear + 1, thisYear, thisYear - 1, thisYear - 2].map((y) => <option key={y} value={y}>{y}</option>)}
          </Select>
        </label>
        {mayWrite && kinds.length > 0 && !recording && <Button size="sm" onClick={() => setRecording(true)}>Record a leave</Button>}
      </div>
      {error && <Callout tone="problem">{error}</Callout>}
      {note && !error && <p role="status" className="text-2xs text-ps-label">{note}</p>}
      {!data && !error && <LoadingRegion label="Loading the client's leave"><SkeletonText lines={5} /></LoadingRegion>}
      {data && kinds.length === 0 && (
        <EmptyState title="No kinds of leave yet" description="Add this client's kinds of leave, weekly off and holidays under Setup. Balances and requests then show here." />
      )}
      {data && recording && (
        <RecordLeave people={data.people} kinds={kinds} busy={busy} onCancel={() => setRecording(false)}
          onSend={(body) => write(() => leaveApi.record(clientId, body), body.approve ? "The leave is recorded as approved." : "The leave is recorded and waits to be decided.", () => setRecording(false))} />
      )}
      {waiting.length > 0 && (
        <section aria-label="Waiting to be decided" className={card}>
          <h2 className="text-sm font-semibold text-ps-ink">Waiting to be decided ({waiting.length})</h2>
          {waiting.map((r) => (mayWrite
            ? <Decide key={r.id} row={r} busy={busy} whose onDecide={(body) => write(() => leaveApi.decide(clientId, r.id, body), body.approve ? "Approved." : "Refused.")} />
            : <p key={r.id} className="text-xs text-ps-body">{requestInWords(r, true)}</p>))}
        </section>
      )}
      {data && kinds.length > 0 && (
        <section aria-label="Balances" className={card}>
          <h2 className="text-sm font-semibold text-ps-ink">What each person has left</h2>
          {data.people.length === 0 && <p className="text-xs text-ps-label">This client has no active employee.</p>}
          {data.people.map((p) => (
            <Person key={p.employee_id} person={p} people={data.people} year={year} busy={busy} mayWrite={mayWrite} open={opened === p.employee_id}
              onOpen={() => setOpened(opened === p.employee_id ? null : p.employee_id)}
              onOpening={(line, days) => write(() => leaveApi.saveOpening(clientId, p.employee_id, { kind_id: line.kind_id, year, days }), `What ${p.name} brought into ${year} is saved.`)}
              onColleague={(id) => write(() => leaveApi.saveReportsTo(clientId, p.employee_id, id), id ? "They decide this person's leave in the employee portal." : "The practice decides this person's leave.")} />
          ))}
        </section>
      )}
      {decided.length > 0 && (
        <section aria-label="Decided" className={card}>
          <h2 className="text-sm font-semibold text-ps-ink">Decided in {year}</h2>
          <ul className="space-y-2 text-xs text-ps-body">
            {decided.map((r) => <Decided key={r.id} row={r} busy={busy} mayWrite={mayWrite} onCancel={() => write(() => leaveApi.cancel(clientId, r.id), "Cancelled. Its days are back in the balance.")} />)}
          </ul>
        </section>
      )}
    </div>
  );
}

function Decided({ row, busy, mayWrite, onCancel }: { row: LeaveRequestRow; busy: boolean; mayWrite: boolean; onCancel: () => Promise<void> }) {
  const { flight } = useSingleFlight();
  async function ask() {
    const sure = await confirmDialog({ title: "Cancel this leave?", message: "Its days go back to the balance. An attendance sheet already saved is not changed.", confirmLabel: "Cancel the leave", cancelLabel: "Keep it" });
    if (sure) await onCancel();
  }
  return (
    <li>
      <span className="font-medium text-ps-ink">{requestInWords(row, true)}</span> <span className="text-ps-label">· {requestState(row)}</span>
      {mayWrite && row.status === "approved" && (
        <Button variant="plain" size="none" flight={flight} disabled={busy} className={`${LINK} ml-3`} onClick={() => ask()}>Cancel it…</Button>
      )}
    </li>
  );
}

function Person({ person, people, year, busy, mayWrite, open, onOpen, onOpening, onColleague }: {
  person: LeavePerson; people: LeavePerson[]; year: number; busy: boolean; mayWrite: boolean; open: boolean; onOpen: () => void;
  onOpening: (line: LeaveBalanceLine, days: number | null) => Promise<void>; onColleague: (id: string | null) => Promise<void>;
}) {
  const boss = people.find((p) => p.employee_id === person.reports_to_employee_id);
  return (
    <section aria-label={person.name} className="border-t border-ps-border pt-3 text-xs text-ps-body">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-medium text-ps-ink">{person.name}</p>
        <button type="button" className={LINK} aria-expanded={open} onClick={onOpen}>{open ? "Close" : "How it is worked out…"}</button>
      </div>
      <dl className="mt-1 flex flex-wrap gap-x-6 gap-y-1">
        {(person.balances ?? []).map((b) => (
          <div key={b.kind_id} className="flex gap-1.5"><dt className="text-ps-label">{b.name}</dt><dd><LeftInWords line={b} /></dd></div>
        ))}
      </dl>
      {open && (
        <div className="mt-2 space-y-2">
          {(person.balances ?? []).filter((b) => b.is_counted).map((b) => (
            <Working key={`${b.kind_id}-${b.opening}`} line={b} year={year} busy={busy} mayWrite={mayWrite} onSave={(days) => onOpening(b, days)} />
          ))}
          <label className={LABEL}>Who decides this person&apos;s leave in the employee portal
            <Select value={person.reports_to_employee_id ?? ""} disabled={busy || !mayWrite} onChange={(e) => { void onColleague(e.target.value || null); }} size="sm" className="mt-1 max-w-xs">
              <option value="">The practice, here</option>
              {people.filter((p) => p.employee_id !== person.employee_id).map((p) => <option key={p.employee_id} value={p.employee_id}>{p.name}</option>)}
            </Select>
          </label>
          {boss && <p className="text-2xs text-ps-label">{boss.name} sees the request in the employee portal once they have access to it. It can still be decided here.</p>}
        </div>
      )}
    </section>
  );
}

function Working({ line, year, busy, mayWrite, onSave }: { line: LeaveBalanceLine; year: number; busy: boolean; mayWrite: boolean; onSave: (days: number | null) => Promise<void> }) {
  const [typed, setTyped] = useState(line.opening_recorded && line.opening !== null ? String(line.opening) : "");
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  async function save() {
    const days = typed.trim() === "" ? null : parseQuantity(typed);
    if (typed.trim() !== "" && days === null) { setProblem("That is not a number of days."); return; }
    setProblem(null);
    await onSave(days);
  }
  return (
    <div className="rounded-lg border border-ps-border p-2 space-y-1.5">
      <p className="text-2xs text-ps-body">
        <span className="font-semibold text-ps-ink">{line.name}</span>: brought into {year} {line.opening === null ? "not recorded" : line.opening}, given so far {line.given ?? "not known"},
        taken {line.taken ?? 0}{line.asked ? `, asked for ${line.asked}` : ""}.
      </p>
      {line.why && <p className="text-2xs text-ps-label">{line.why}</p>}
      {mayWrite && (
        <div className="flex flex-wrap items-end gap-2">
          <label className={LABEL}>Brought into {year}, in days
            <Input type="text" inputMode="decimal" value={typed} disabled={busy} onChange={(e) => setTyped(e.target.value)} size="sm" className="mt-1 max-w-28"
              placeholder={line.opening === null ? "Not recorded" : String(line.opening)} />
          </label>
          <Button size="sm" variant="secondary" flight={flight} disabled={busy} onClick={() => save()}>Save</Button>
        </div>
      )}
      {problem && <p role="alert" className="text-2xs text-state-problem">{problem}</p>}
    </div>
  );
}

function RecordLeave({ people, kinds, busy, onSend, onCancel }: {
  people: LeavePerson[]; kinds: Kinds; busy: boolean; onCancel: () => void;
  onSend: (body: Parameters<typeof leaveApi.record>[1]) => Promise<void>;
}) {
  const [who, setWho] = useState("");
  const [approve, setApprove] = useState(true);
  const [unpaid, setUnpaid] = useState("");
  const [note, setNote] = useState("");
  const typed = unpaid.trim() === "" ? null : parseQuantity(unpaid);
  const wrong = unpaid.trim() !== "" && typed === null;
  return (
    <LeaveDaysForm kinds={kinds} busy={busy} action="Record the leave" ready={who !== "" && !(approve && wrong)} onCancel={onCancel}
      onSend={(asked) => onSend({ ...asked, employee_id: who, approve, unpaid_days: approve ? typed : null, note: approve ? note.trim() || null : null })}
      before={(
        <label className={LABEL}>Employee
          <Select value={who} onChange={(e) => setWho(e.target.value)} size="sm" className="mt-1">
            <option value="">Choose</option>
            {people.map((p) => <option key={p.employee_id} value={p.employee_id}>{p.name}</option>)}
          </Select>
        </label>
      )}
      more={(
        <div className="space-y-2">
          <label className="flex items-start gap-2 text-xs text-ps-body">
            <input type="checkbox" checked={approve} onChange={(e) => setApprove(e.target.checked)} className="mt-0.5" /> The employer has already approved it
          </label>
          {approve && (
            <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
              <label className={LABEL}>Days of it without pay (leave empty if the balance covers it)
                <Input type="text" inputMode="decimal" value={unpaid} onChange={(e) => setUnpaid(e.target.value)} size="sm" className="mt-1" aria-invalid={wrong} />
              </label>
              <label className={LABEL}>Who approved it, or a note (optional)
                <Input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} size="sm" className="mt-1" />
              </label>
              {wrong && <p role="alert" className="text-2xs text-state-problem">That is not a number of days.</p>}
            </div>
          )}
        </div>
      )} />
  );
}
