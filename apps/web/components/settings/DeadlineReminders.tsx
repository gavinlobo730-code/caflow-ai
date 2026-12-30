"use client";

/**
 * The deadline half of a firm's rule for reminding its clients (POST-B-322): which filings, how many days before, and in what words. Nothing is chosen until the
 * firm chooses it. The list of filings, the days a reminder is due and the count of those sent are all the server's.
 */
import type { DeadlineGroup, DeadlineStanding } from "@/lib/api";
import { Field, Input, Textarea } from "@/components/ui/field";
import { formatDate } from "@/lib/dates/format";
import { ListSearch, NoMatchRow, SortTh } from "@/components/ui/list-tools";
import { useList } from "@/lib/table/useList";

export interface DeadlineChoice { kinds: string[]; days: string; message: string }

/** "7, 1" as the whole numbers it holds, or null where a part of it is not one. */
export function daysFromText(text: string): number[] | null {
  const parts = text.split(",").map((p) => p.trim()).filter(Boolean);
  if (!parts.length || parts.some((p) => !/^\d{1,2}$/.test(p))) return null;
  return parts.map(Number);
}

export function DeadlineChoiceFields({ offered, value, onChange }: { offered: DeadlineGroup[]; value: DeadlineChoice; onChange: (v: DeadlineChoice) => void }) {
  const chosen = new Set(value.kinds);
  const set = (kinds: string[], on: boolean) => {
    const next = new Set(chosen);
    kinds.forEach((k) => { if (on) next.add(k); else next.delete(k); });
    onChange({ ...value, kinds: Array.from(next) });
  };
  return (
    <div className="space-y-4">
      <div>
        <p className="text-sm font-medium text-ps-ink">Coming deadlines</p>
        <p className="text-xs text-ps-label">Tick the filings your clients should be reminded of before they fall due. None is ticked until you choose.</p>
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        {offered.map((g) => {
          const kinds = g.kinds.map((k) => k.kind);
          const all = kinds.every((k) => chosen.has(k));
          return (
            <fieldset key={g.group} className="rounded-lg border border-ps-border p-3">
              <legend className="px-1 text-xs font-semibold text-ps-body">{g.group}</legend>
              <button type="button" onClick={() => set(kinds, !all)} className="mb-1 text-3xs text-link hover:underline">
                {all ? "Clear all" : "Tick all"}<span className="sr-only"> of {g.group}</span>
              </button>
              <div className="space-y-1">
                {g.kinds.map((k) => (
                  <label key={k.kind} className="flex items-start gap-2 text-xs text-ps-body">
                    <input type="checkbox" checked={chosen.has(k.kind)} onChange={(e) => set([k.kind], e.target.checked)}
                      className="mt-0.5 h-3.5 w-3.5 rounded border-ps-border-strong text-brand focus:ring-brand" />
                    {k.name}
                  </label>
                ))}
              </div>
            </fieldset>
          );
        })}
      </div>
      <Field label="Days before the deadline" hint="Up to three numbers with commas between them. 7, 1 reminds a week before and again the day before.">
        <Input value={value.days} onChange={(e) => onChange({ ...value, days: e.target.value })} maxLength={12} />
      </Field>
      <Field label="Your words for deadlines (optional)" hint="They open the email. What is due, and on which day, is always added after them.">
        <Textarea rows={4} value={value.message} onChange={(e) => onChange({ ...value, message: e.target.value })} maxLength={1000} />
      </Field>
    </div>
  );
}

function nextText(d: DeadlineStanding, ruleOn: boolean): string {
  if (!d.next_on) return "None left before it is due";
  return ruleOn ? formatDate(d.next_on) : "Not while the rule is off";
}

export function ComingDeadlines({ deadlines, ruleOn }: { deadlines: DeadlineStanding[]; ruleOn: boolean }) {
  const list = useList(deadlines, {
    what: (d) => `${d.client_name ?? "Client"} ${d.what}`,
    due: (d) => d.due_date,
    sent: (d) => d.reminders_sent,
    next: (d) => nextText(d, ruleOn),
  });
  return (
    <section className="space-y-2">
      <h2 className="text-sm font-semibold text-ps-body">Coming deadlines</h2>
      {deadlines.length === 0 ? (
        <p className="text-xs text-ps-hint">The open deadlines of the kinds you ticked, due in the next 45 days, are listed here once the rule is saved.</p>
      ) : (
        <>
          <ListSearch list={list} label="Search the coming deadlines" of="the practice" className="px-0 pt-0" />
        <div className="overflow-x-auto rounded-xl border border-ps-border bg-white shadow-sm">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-ps-border bg-ps-bg text-ps-label">
                <SortTh list={list} by="what" className="px-4 py-2 text-left font-semibold">Client and filing</SortTh>
                <SortTh list={list} by="due" className="px-3 py-2 text-left font-semibold">Due</SortTh>
                <SortTh list={list} by="sent" className="px-3 py-2 text-left font-semibold">Reminded</SortTh>
                <th className="px-4 py-2 text-left font-semibold">Next reminder</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {list.rows.map((d) => (
                <tr key={d.id}>
                  <td className="px-4 py-2"><span className="block text-ps-ink">{d.what}</span><span className="text-ps-label">{d.client_name ?? "Client"}</span></td>
                  <td className="whitespace-nowrap px-3 py-2 text-ps-label">{formatDate(d.due_date)}</td>
                  <td className="whitespace-nowrap px-3 py-2 text-ps-label">
                    {d.reminders_sent}{d.last_reminded_on ? `, last ${formatDate(d.last_reminded_on)}` : ""}
                  </td>
                  <td className="whitespace-nowrap px-4 py-2 text-ps-label">{nextText(d, ruleOn)}</td>
                </tr>
              ))}

              <NoMatchRow list={list} span={4} />
            </tbody>
          </table>
        </div>
        </>
      )}
    </section>
  );
}
