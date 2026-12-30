"use client";

/**
 * A State's Labour Welfare Fund as the firm read it (POST-B-159). Two States are worked out from their own Acts; for any other the firm records the fixed sums, the
 * months the State counts the staff on, the last day the money is paid by and the notification it read them in. The server owns every rule: which States may be
 * recorded, what a set must hold, and that a released month is never changed under. This page shows what it says and sends what was typed.
 */
import { useCallback, useEffect, useState } from "react";
import { Plus, Scale, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { Input, Select, Textarea } from "@/components/ui/field";
import { Modal } from "@/components/ui/modal";
import { TableSkeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";
import { api, type LwfAmounts, type LwfFirmAnswer } from "@/lib/api/index";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { PRODUCT_NAME } from "@/lib/brand";
import { MONTH_ABBREVIATIONS as MONTHS, formatDate, todayIstISO } from "@/lib/dates/format";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { formatPaise } from "@/lib/services/formatting";
import type { Answer } from "@/lib/api/contract";
const AFTER = ["the same month", "the month after", ...Array.from({ length: 10 }, (_, i) => `${i + 2} months after`)];
type LeftOut = Answer<"PUT /api/payroll/labour-welfare-fund/amounts", "leaves_out">;
const EMPTY = { state: "", from: "", employee: "", employer: "", months: [] as number[], after: 1, day: "", reaches: "", people: "1", out: [] as LeftOut, reference: "", notified: "", note: "" };

/** The server's answer with its lists in place, or null for anything else. */
const answerFrom = (data: unknown) => objectWithLists<LwfFirmAnswer>(data, "recorded", "held_here", "leaves_out");

function RecordAState({ answer, onClose, onSaved }: { answer: LwfFirmAnswer; onClose: () => void; onSaved: (a: LwfFirmAnswer | null) => void }) {
  const [form, setForm] = useState(EMPTY);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const dates = useDateProblems();
  const missing = !form.from || !form.notified ? "Fill in the day the amounts began and the date of the notification." : null;
  const refusal = useDateRefusal(dates.first ?? missing);
  const set = (part: Partial<typeof EMPTY>) => setForm((f) => ({ ...f, ...part }));
  const toggled = <T,>(list: T[], value: T) => (list.includes(value) ? list.filter((x) => x !== value) : [...list, value]);

  async function save() {
    setError(null);
    if (!form.state) { setError("Choose the State."); return; }
    if (dates.first ?? missing) { refusal.refuse(); return; }
    const employee = paiseFromRupeeInput(form.employee || "0");
    const employer = paiseFromRupeeInput(form.employer || "0");
    if (employee === null || employer === null) { setError("Type each amount in rupees, for example 60."); return; }
    if (!/^\d{1,2}$/.test(form.day.trim()) || !/^\d{1,4}$/.test(form.people.trim())) { setError("Type the day of the month it is paid by, and from how many people the Act reaches a business, as whole numbers."); return; }
    setSaving(true);
    try {
      const res = await api.payroll.saveLabourWelfareFundAmounts({
        state: form.state, effective_from: form.from, employee_paise: employee, employer_paise: employer, count_months: form.months, pay_by_months: form.after,
        pay_by_day: Number(form.day.trim()), establishment: form.reaches.trim(), from_people: Number(form.people.trim()), leaves_out: form.out,
        notification_reference: form.reference.trim(), notification_date: form.notified, note: form.note.trim() || null,
      });
      if (!res.success) { setError(res.error ?? "Nothing was recorded."); return; }
      onSaved(answerFrom(res.data));
    } catch (e) {
      setError(e instanceof Error ? e.message : "The request failed.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title="Record a State's Labour Welfare Fund" maxWidthClass="max-w-2xl" onClose={() => { if (!saving) onClose(); }}
      footer={<>
        <Button variant="outline" size="sm" onClick={onClose} disabled={saving}>Cancel</Button>
        <Button size="sm" onClick={save} disabled={saving}>{saving ? "Saving…" : "Record these amounts"}</Button>
      </>}>
      <div className="space-y-4">
        <p className="text-xs text-ps-label">Only a fixed sum a person can be recorded. If the State charges a share of the wages, or different sums by wage, leave it: payroll keeps naming the gap.</p>
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <label className="block text-2xs text-ps-label">State
            <Select aria-label="Labour Welfare Fund State" value={form.state} onChange={(e) => set({ state: e.target.value })} size="sm" className="mt-1">
              <option value="">Choose…</option>
              {Object.entries(answer.may_be_recorded).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
            </Select>
          </label>
          <div>
            <label htmlFor="lwf-from" className="block text-2xs text-ps-label mb-1">These amounts began on</label>
            <DateInput id="lwf-from" value={form.from} onChange={(v) => set({ from: v })} onStateChange={dates.watch("from", "These amounts began on")} size="sm" />
          </div>
          <label className="block text-2xs text-ps-label">From each employee (₹)
            <Input aria-label="From each employee (₹)" inputMode="decimal" value={form.employee} onChange={(e) => set({ employee: e.target.value })} size="sm" className="mt-1" />
          </label>
          <label className="block text-2xs text-ps-label">From the employer for each (₹)
            <Input aria-label="From the employer for each (₹)" inputMode="decimal" value={form.employer} onChange={(e) => set({ employer: e.target.value })} size="sm" className="mt-1" />
          </label>
        </div>
        <div>
          <p className="text-2xs text-ps-label mb-1">Everyone on the register is counted on the last day of, and it is taken from the pay of</p>
          <div className="flex flex-wrap gap-1">
            {MONTHS.map((m, i) => (
              <button key={m} type="button" aria-pressed={form.months.includes(i + 1)} onClick={() => set({ months: toggled(form.months, i + 1).sort((a, b) => a - b) })}
                className={`text-2xs px-2 py-1 rounded border ${form.months.includes(i + 1) ? "bg-brand text-white border-brand" : "border-ps-border text-ps-label hover:bg-ps-bg"}`}>{m}</button>
            ))}
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <label className="block text-2xs text-ps-label">Last day it can be paid on
            <Input aria-label="Last day it can be paid on" inputMode="numeric" value={form.day} onChange={(e) => set({ day: e.target.value })} size="sm" className="mt-1" placeholder="14" />
            <span className="text-3xs text-ps-hint">If the text says &quot;before the 15th&quot;, that is the 14th.</span>
          </label>
          <label className="block text-2xs text-ps-label">Of which month
            <Select aria-label="Of which month" value={form.after} onChange={(e) => set({ after: Number(e.target.value) })} size="sm" className="mt-1">
              {AFTER.map((words, i) => <option key={words} value={i}>{words}{i === 0 ? "" : " the count"}</option>)}
            </Select>
          </label>
        </div>
        <label className="block text-2xs text-ps-label">Who the Act reaches, in its own words
          <Textarea aria-label="Who the Act reaches, in its own words" rows={2} value={form.reaches} onChange={(e) => set({ reaches: e.target.value })} size="sm" className="mt-1"
            placeholder="a factory, or a shop or commercial establishment that employs ten or more people" />
          <span className="text-3xs text-ps-hint">Each client is asked whether it is one of these, under Payroll, Setup. Nothing is taken from anybody&apos;s pay until that is answered.</span>
        </label>
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <label className="block text-2xs text-ps-label">Reaches an ordinary business from this many people
            <Input aria-label="Reaches an ordinary business from this many people" inputMode="numeric" value={form.people} onChange={(e) => set({ people: e.target.value })} size="sm" className="mt-1" />
          </label>
          <fieldset>
            <legend className="text-2xs text-ps-label mb-1">People the Act leaves out</legend>
            {arrayOrEmpty<{ value: string; label: string }>(answer.leaves_out).map((o) => (
              <label key={o.value} className="flex items-center gap-1.5 text-2xs text-ps-body">
                <input type="checkbox" checked={form.out.includes(o.value as LeftOut[number])} onChange={() => set({ out: toggled(form.out, o.value as LeftOut[number]) })} />{o.label}
              </label>
            ))}
          </fieldset>
        </div>
        <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
          <label className="block text-2xs text-ps-label">Notification or section you read
            <Input aria-label="Notification or section you read" value={form.reference} onChange={(e) => set({ reference: e.target.value })} size="sm" className="mt-1" />
          </label>
          <div>
            <label htmlFor="lwf-notified" className="block text-2xs text-ps-label mb-1">Its date</label>
            <DateInput id="lwf-notified" value={form.notified} onChange={(v) => set({ notified: v })} notAfter={todayIstISO()}
              onStateChange={dates.watch("notified", "Its date", { afterMax: true })} size="sm" />
          </div>
        </div>
        <label className="block text-2xs text-ps-label">Note (optional)
          <Input aria-label="Labour Welfare Fund note" value={form.note} onChange={(e) => set({ note: e.target.value })} size="sm" className="mt-1" />
        </label>
        {(refusal.shown ?? error) && <p role="alert" className="text-xs text-state-problem">{refusal.shown ?? error}</p>}
      </div>
    </Modal>
  );
}

export function LabourWelfareFundAmounts({ mayChange }: { mayChange: boolean }) {
  const [answer, setAnswer] = useState<LwfFirmAnswer | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setFailed(null);
    try {
      const res = await api.payroll.labourWelfareFundAmounts();
      const read = res.success ? answerFrom(res.data) : null;
      if (read) setAnswer(read); else setFailed(res.error ?? "What is recorded for the Labour Welfare Fund could not be read.");
    } catch (e) {
      setFailed(e instanceof Error ? e.message : "What is recorded for the Labour Welfare Fund could not be read.");
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function remove(row: LwfAmounts) {
    setBusy(true);
    try {
      const ok = await confirmDialog({
        title: `Remove ${row.name}'s amounts from ${formatDate(row.effective_from)}?`,
        message: "With none left, payroll takes nothing there and names the gap on every run. Released months keep what they took.", confirmLabel: "Remove", danger: true });
      if (!ok) return;
      const res = await api.payroll.removeLabourWelfareFundAmounts(row.state, row.effective_from);
      if (res.success) setAnswer(answerFrom(res.data)); else setFailed(res.error ?? "Nothing was removed.");
    } catch (e) {
      setFailed(e instanceof Error ? e.message : "The request failed.");
    } finally {
      setBusy(false);
    }
  }

  const recorded = arrayOrEmpty<LwfAmounts>(answer?.recorded);

  return (
    <section className="mt-8" aria-labelledby="lwf-heading">
      <div className="flex items-start justify-between gap-3 mb-3">
        <div>
          <h2 id="lwf-heading" className="text-sm font-semibold text-ps-ink">Labour Welfare Fund</h2>
          <p className="text-xs text-ps-label mt-0.5">
            {answer && <>{PRODUCT_NAME} works it out for {arrayOrEmpty<string>(answer.held_here).join(" and ")} from their own Acts. </>}
            For any other State that has one, payroll takes nothing and names the gap, until you record that State&apos;s fixed sums here.
          </p>
        </div>
        {mayChange && answer && recorded.length > 0 && <Button variant="outline" size="sm" onClick={() => setOpen(true)}><Plus size={14} />Record a State</Button>}
      </div>
      {failed && <Callout tone="problem" className="mb-3">{failed}</Callout>}
      {!answer && !failed && <TableSkeleton rows={2} />}
      {answer && recorded.length === 0 && (
        <EmptyState className="py-8 bg-white border border-ps-border rounded-xl shadow-sm" icon={<Scale size={24} />} title="No other State is recorded"
          description="Read the State's own notification first: a figure from memory is a wrong deduction in somebody's pay."
          action={<EmptyStateActions><EmptyStateAction requires={["payroll", "write"]} icon={<Plus size={14} />} label="Record a State" onClick={() => setOpen(true)} /></EmptyStateActions>} />
      )}
      <div className="space-y-3">
        {recorded.map((r) => (
          <div key={`${r.state}|${r.effective_from}`} className="bg-white border border-ps-border rounded-xl px-4 py-3 shadow-sm flex items-start justify-between gap-3">
            <div className="text-xs text-ps-label space-y-0.5">
              <p className="text-sm font-semibold text-ps-ink">{r.name}, from {formatDate(r.effective_from)}</p>
              <p className="text-ps-body">{formatPaise(r.employee_paise)} from each employee and {formatPaise(r.employer_paise)} from the employer, counted on the last day of {r.count_months.map((m) => MONTHS[m - 1]).join(", ")} and paid {r.paid}.</p>
              <p>Reaches {r.establishment}.</p>
              <p>{r.notification_reference}, dated {formatDate(r.notification_date)}{r.note ? `. ${r.note}` : ""}</p>
            </div>
            {mayChange && (
              <Button variant="plain" size="none" spinner={false} disabled={busy} onClick={() => remove(r)} aria-label={`Remove ${r.name} from ${formatDate(r.effective_from)}`}
                className="text-ps-hint hover:text-state-problem shrink-0"><Trash2 size={15} /></Button>
            )}
          </div>
        ))}
      </div>
      {open && answer && <RecordAState answer={answer} onClose={() => setOpen(false)} onSaved={(a) => { setAnswer(a); setOpen(false); }} />}
    </section>
  );
}
