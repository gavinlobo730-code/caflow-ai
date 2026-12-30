"use client";

/**
 * THE CLIENT'S LEAVE RULES (POST-B-154): its weekly off, its holidays and its own kinds of leave. How a kind gives days, what the law says and where a rule gives less
 * are the server's words; this shows them and keeps the CA's answers.
 */
import { useCallback, useEffect, useState } from "react";
import { leaveApi, type LeaveGives, type LeaveHoliday, type LeaveKind, type LeaveKindInput, type LeaveSetup } from "@/lib/api/leave";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { parseQuantity } from "@/lib/money/rupeeInput";
import { daysInWords, LABEL, LINK } from "@/components/payroll/leaveShared";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";

type Sent = Promise<{ success: boolean; error?: string | null }>;

const inputOf = (k: LeaveKind): LeaveKindInput => ({
  name: k.name, counts_as: k.counts_as, gives: k.gives, days: k.days, work_days: k.work_days, needs_days: k.needs_days, carries: k.carries, carry_most: k.carry_most,
  half_days: k.half_days, holidays_inside_count: k.holidays_inside_count, counts_as_worked: k.counts_as_worked, paid_on_leaving: k.paid_on_leaving, from_year: k.from_year,
  is_active: k.is_active,
});

/** What a kind gives, in one line. */
function givesInWords(k: LeaveKind): string {
  const gives = k.gives === "year" ? `${daysInWords(Number(k.days))} on 1 January` : k.gives === "month" ? `${daysInWords(Number(k.days))} every month`
    : k.gives === "work" ? `1 day for every ${k.work_days} worked${k.needs_days ? `, after ${daysInWords(k.needs_days)} of work` : ""}` : "No balance is kept";
  if (k.gives === "none") return gives;
  return `${gives}. ${k.carries ? (k.carry_most === null ? "What is left is carried forward whole" : `Up to ${daysInWords(Number(k.carry_most))} carried forward`) : "Nothing is carried forward"}`
    + (k.paid_on_leaving ? ". Paid for on leaving" : "");
}

export function LeaveRulesCard({ clientId }: { clientId: string }) {
  const { can } = usePermissions();
  const mayWrite = can("payroll", "write");
  const [data, setData] = useState<LeaveSetup | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: string | null; draft: LeaveKindInput } | null>(null);
  const [busy, setBusy] = useState(false);
  const { flight } = useSingleFlight();
  const year = Number(todayIstISO().slice(0, 4));

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await leaveApi.setup(clientId);
      const read = objectWithLists<LeaveSetup>(res.data, "kinds", "holidays", "counts_as", "gives", "weekdays");
      if (read) setData(read); else setError("Couldn't read the client's leave rules.");
    } catch (e) {
      setError(failureSentence(e, "Couldn't read the client's leave rules.", "read"));
    }
  }, [clientId]);
  useEffect(() => { void load(); }, [load]);

  async function write(sendIt: () => Sent, said: string, done?: () => void) {
    setBusy(true); setError(null); setNote(null);
    try {
      const res = await sendIt();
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

  async function remove(k: LeaveKind) {
    const sure = await confirmDialog({ title: `Remove ${k.name}?`, message: "Its balances go with it. A kind somebody has asked for cannot be removed, only switched off.", confirmLabel: "Remove" });
    if (sure) await write(() => leaveApi.removeKind(clientId, k.id), `${k.name} is removed.`);
  }

  const fresh = (more: Partial<LeaveKindInput>): LeaveKindInput => ({
    name: "", counts_as: "casual", gives: "year", days: null, work_days: null, needs_days: null, carries: false, carry_most: null, half_days: true, holidays_inside_count: false,
    counts_as_worked: false, paid_on_leaving: false, from_year: year, ...more,
  });

  return (
    <div className="bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm">
      <div>
        <h2 className="text-sm font-semibold text-ps-ink">Leave rules</h2>
        <p className="text-2xs text-ps-label mt-0.5">This client&apos;s kinds of leave, weekly off and holidays. Balances and requests are on the Leave tab. Leave is counted by calendar year.</p>
      </div>
      {error && <Callout tone="problem">{error}</Callout>}
      {note && !error && <p role="status" className="text-2xs text-ps-label">{note}</p>}
      {!data && !error && <LoadingRegion label="Loading the leave rules"><SkeletonText lines={3} /></LoadingRegion>}
      {data && (
        <>
          <WeeklyOff key={JSON.stringify(data.settings)} setup={data} disabled={busy || !mayWrite}
            onSave={(body) => write(() => leaveApi.saveSettings(clientId, body), "The weekly off is saved.")} />
          {data.kinds.length === 0 && <EmptyState className="py-4" title="No kinds of leave yet" description="Until one is added, leave is only what is typed on the attendance sheet." />}
          {data.kinds.map((k) => (
            <section key={k.id} aria-label={k.name} className="border-t border-ps-border pt-3 text-xs text-ps-body">
              <p className="font-medium text-ps-ink">{k.name}
                <span className="font-normal text-ps-label"> · {data.counts_as.find((c) => c.key === k.counts_as)?.label ?? "Leave"} on the attendance sheet{k.is_active ? "" : ", switched off"}</span>
              </p>
              <p className="text-2xs text-ps-label mt-0.5">{givesInWords(k)}. Kept from {k.from_year}.</p>
              {(k.short_of_the_code ?? []).length > 0 && <Callout tone="note">This gives a worker less than the Code: {k.short_of_the_code.join("; ")}.</Callout>}
              {mayWrite && (
                <div className="mt-1.5 flex flex-wrap gap-3">
                  <button type="button" disabled={busy} className={LINK} onClick={() => setEditing({ id: k.id, draft: inputOf(k) })}>Change…</button>
                  <Button variant="plain" size="none" flight={flight} disabled={busy} className={LINK}
                    onClick={() => write(() => leaveApi.changeKind(clientId, k.id, { ...inputOf(k), is_active: !k.is_active }), `${k.name} is switched ${k.is_active ? "off. Nobody can ask for it" : "on"}.`)}>
                    {k.is_active ? "Switch it off" : "Switch it on"}
                  </Button>
                  <Button variant="plain" size="none" flight={flight} disabled={busy} className="text-2xs text-state-problem hover:underline" onClick={() => remove(k)}>Remove</Button>
                </div>
              )}
            </section>
          ))}
          {mayWrite && !editing && (
            <div className="space-y-2">
              <div className="flex flex-wrap gap-2">
                <Button size="sm" variant="secondary" onClick={() => setEditing({ id: null, draft: fresh({}) })}>Add a kind of leave</Button>
                {!data.kinds.some((k) => k.gives === "work") && (
                  <Button size="sm" variant="secondary" onClick={() => setEditing({ id: null, draft: fresh(data.the_code) })}>Add earned leave as the Code has it</Button>
                )}
              </div>
              <p className="text-2xs text-ps-label">{data.the_codes_words}</p>
            </div>
          )}
          {editing && (
            <KindForm key={editing.id ?? "new"} setup={data} start={editing.draft} isNew={!editing.id} busy={busy} onCancel={() => setEditing(null)}
              onSave={(draft) => write(() => (editing.id ? leaveApi.changeKind(clientId, editing.id, draft) : leaveApi.addKind(clientId, draft)), `${draft.name.trim()} is saved.`,
                () => setEditing(null))} />
          )}
          <Holidays key={JSON.stringify(data.holidays)} holidays={data.holidays} thisYear={year} disabled={busy || !mayWrite} mayWrite={mayWrite}
            onSave={async (of, days) => {
              let late = 0;
              await write(async () => {
                const res = await leaveApi.saveHolidays(clientId, of, days);
                late = res.data?.approved_on_new_holidays ?? 0;
                return res;
              }, "The holidays are saved.");
              if (late) setNote(`The holidays are saved. ${late === 1 ? "1 approved leave covers" : `${late} approved leaves cover`} a day that is now a holiday and still counts it: cancel and record it again to give the day back.`);
            }} />
        </>
      )}
    </div>
  );
}

function WeeklyOff({ setup, disabled, onSave }: { setup: LeaveSetup; disabled: boolean; onSave: (body: { weekly_off: number[]; month_days: number | null }) => Promise<void> }) {
  const [off, setOff] = useState<number[]>(setup.settings.weekly_off);
  const [fixed, setFixed] = useState(setup.settings.month_days === null ? "" : String(setup.settings.month_days));
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  async function save() {
    const days = fixed.trim() === "" ? null : parseQuantity(fixed);
    if (fixed.trim() !== "" && (days === null || !Number.isInteger(days))) { setProblem("The days of every month are a whole number, or empty."); return; }
    setProblem(null);
    await onSave({ weekly_off: off, month_days: days });
  }
  return (
    <fieldset disabled={disabled} className="space-y-2">
      <legend className="text-2xs font-semibold text-ps-ink">Weekly off</legend>
      <div className="flex flex-wrap gap-3">
        {setup.weekdays.map((d, i) => (
          <label key={d} className="flex items-center gap-1.5 text-xs text-ps-body">
            <input type="checkbox" checked={off.includes(i)} onChange={() => setOff((was) => (was.includes(i) ? was.filter((x) => x !== i) : [...was, i]))} /> {d}
          </label>
        ))}
      </div>
      <label className={LABEL}>Days every month is paid on (leave empty to count the month&apos;s own working days)
        <Input type="text" inputMode="numeric" value={fixed} onChange={(e) => setFixed(e.target.value)} size="sm" className="mt-1 max-w-40" placeholder="26" />
      </label>
      {problem && <Callout tone="problem">{problem}</Callout>}
      <Button size="sm" variant="secondary" flight={flight} disabled={disabled} onClick={() => save()}>Save the weekly off</Button>
    </fieldset>
  );
}

type Typed = Record<"days" | "work_days" | "needs_days" | "carry_most" | "from_year", string>;
const shown = (n: number | null) => (n === null || n === undefined ? "" : String(Number(n)));

function KindForm({ setup, start, isNew, busy, onSave, onCancel }: {
  setup: LeaveSetup; start: LeaveKindInput; isNew: boolean; busy: boolean; onSave: (draft: LeaveKindInput) => Promise<void>; onCancel: () => void;
}) {
  const [d, setD] = useState<LeaveKindInput>(start);
  const [t, setT] = useState<Typed>({ days: shown(start.days), work_days: shown(start.work_days), needs_days: shown(start.needs_days), carry_most: shown(start.carry_most), from_year: shown(start.from_year) });
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  const set = (more: Partial<LeaveKindInput>) => setD((was) => ({ ...was, ...more }));
  const box = (key: keyof Typed, label: string) => (
    <label className={LABEL}>{label}
      <Input type="text" inputMode="decimal" value={t[key]} onChange={(e) => setT((was) => ({ ...was, [key]: e.target.value }))} size="sm" className="mt-1" />
    </label>
  );
  const tick = (key: "carries" | "half_days" | "holidays_inside_count" | "counts_as_worked" | "paid_on_leaving", label: string) => (
    <label className="flex items-start gap-2 text-xs text-ps-body">
      <input type="checkbox" checked={d[key]} onChange={(e) => set({ [key]: e.target.checked })} className="mt-0.5" /> {label}
    </label>
  );
  const counted = d.gives !== "none";

  async function save() {
    const asked: [keyof Typed, string, boolean][] = [["days", "How many days", d.gives === "year" || d.gives === "month"], ["work_days", "Days of work for one day of leave", d.gives === "work"],
      ["needs_days", "Days of work before any can be taken", d.gives === "work"], ["carry_most", "Most carried forward", counted && d.carries], ["from_year", "First calendar year", true]];
    const read: Partial<Record<keyof Typed, number | null>> = {};
    for (const [key, label, wanted] of asked) {
      read[key] = wanted && t[key].trim() !== "" ? parseQuantity(t[key]) : null;
      if (wanted && t[key].trim() !== "" && read[key] === null) { setProblem(`${label}: that is not a number.`); return; }
    }
    if (!read.from_year) { setProblem("Type the first calendar year whose balance is kept here."); return; }
    setProblem(null);
    await onSave({ ...d, days: read.days ?? null, work_days: read.work_days ?? null, needs_days: read.needs_days ?? null, carry_most: read.carry_most ?? null, from_year: read.from_year });
  }

  return (
    <fieldset disabled={busy} className="rounded-xl border border-ps-border p-3 space-y-3">
      <legend className="px-1 text-2xs font-semibold text-ps-ink">{isNew ? "Add a kind of leave" : `Change ${start.name}`}</legend>
      {problem && <Callout tone="problem">{problem}</Callout>}
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        <label className={LABEL}>Name
          <Input value={d.name} maxLength={60} onChange={(e) => set({ name: e.target.value })} size="sm" className="mt-1" />
        </label>
        <label className={LABEL}>On the attendance sheet it is
          <Select value={d.counts_as} onChange={(e) => set({ counts_as: e.target.value as LeaveKindInput["counts_as"], ...(e.target.value === "unpaid" ? { gives: "none" as LeaveGives } : {}) })} size="sm" className="mt-1">
            {setup.counts_as.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
          </Select>
        </label>
        <label className={LABEL}>How the days are given
          <Select value={d.gives} disabled={d.counts_as === "unpaid"} onChange={(e) => set({ gives: e.target.value as LeaveGives })} size="sm" className="mt-1">
            {setup.gives.map((g) => <option key={g.key} value={g.key}>{g.label}</option>)}
          </Select>
        </label>
        {(d.gives === "year" || d.gives === "month") && box("days", d.gives === "year" ? "Days a year" : "Days a month")}
        {d.gives === "work" && box("work_days", "Days of work for one day of leave")}
        {d.gives === "work" && box("needs_days", "Days of work before any can be taken")}
        {box("from_year", "First calendar year kept here")}
      </div>
      <p className="text-2xs text-ps-label">{setup.how[d.gives]}</p>
      <div className="space-y-1.5">
        {counted && tick("carries", "What is left is carried to the next year")}
        {counted && d.carries && box("carry_most", "The most that is carried forward, in days (leave empty for no limit)")}
        {tick("half_days", "Half a day can be taken")}
        {tick("holidays_inside_count", "A holiday or weekly off inside a leave counts as leave")}
        {tick("counts_as_worked", "Days of this leave count toward the days of work another kind asks for first")}
        {counted && tick("paid_on_leaving", "What is left is paid for when somebody leaves")}
      </div>
      <div className="flex items-center gap-3">
        <Button size="sm" flight={flight} disabled={busy || !d.name.trim()} onClick={() => save()}>{busy ? "Saving…" : "Save"}</Button>
        <button type="button" onClick={onCancel} className="text-2xs text-ps-body hover:underline">Cancel</button>
      </div>
    </fieldset>
  );
}

function Holidays({ holidays, thisYear, disabled, mayWrite, onSave }: {
  holidays: LeaveHoliday[]; thisYear: number; disabled: boolean; mayWrite: boolean; onSave: (year: number, days: LeaveHoliday[]) => Promise<void>;
}) {
  const [year, setYear] = useState(thisYear);
  const [on, setOn] = useState("");
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();
  const kept = holidays.filter((h) => h.on_date.startsWith(`${year}-`));

  async function add() {
    if (dates.first) { dates.refuseWith(setProblem); return; }
    if (!on || !name.trim()) { setProblem("Type the day and what the holiday is."); return; }
    setProblem(null);
    const of = Number(on.slice(0, 4));
    await onSave(of, [...holidays.filter((h) => h.on_date.startsWith(`${of}-`) && h.on_date !== on), { on_date: on, name: name.trim() }]);
  }

  return (
    <section aria-label="Holidays" className="border-t border-ps-border pt-3 space-y-2">
      <div className="flex flex-wrap items-end gap-3">
        <h3 className="text-2xs font-semibold text-ps-ink">Holidays</h3>
        <Select aria-label="Year of the holidays" value={year} onChange={(e) => setYear(Number(e.target.value))} size="sm" className="pl-2 py-1 w-auto">
          {[thisYear - 1, thisYear, thisYear + 1].map((y) => <option key={y} value={y}>{y}</option>)}
        </Select>
      </div>
      {kept.length === 0 && <p className="text-2xs text-ps-label">No holidays are recorded for {year}. A leave over one would count it.</p>}
      <ul className="text-xs text-ps-body space-y-1">
        {kept.map((h) => (
          <li key={h.on_date} className="flex flex-wrap items-center gap-3">
            <span>{formatDate(h.on_date)} · {h.name}</span>
            {mayWrite && (
              <Button variant="plain" size="none" flight={flight} disabled={disabled} className={LINK} aria-label={`Remove ${h.name}`}
                onClick={() => onSave(year, kept.filter((x) => x.on_date !== h.on_date))}>Remove</Button>
            )}
          </li>
        ))}
      </ul>
      {mayWrite && (
        <fieldset disabled={disabled} className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <label className={LABEL}>Day
            <DateInput id="leave-holiday-on" value={on} onChange={setOn} onStateChange={dates.watch("leave-holiday-on", "Day of the holiday")} size="sm" className="mt-1" />
          </label>
          <label className={LABEL}>Holiday
            <Input value={name} maxLength={80} onChange={(e) => setName(e.target.value)} size="sm" className="mt-1" />
          </label>
          {problem && <div className="sm:col-span-2"><Callout tone="problem">{problem}</Callout></div>}
          <div><Button size="sm" variant="secondary" flight={flight} disabled={disabled} onClick={() => add()}>Add the holiday</Button></div>
        </fieldset>
      )}
    </section>
  );
}
