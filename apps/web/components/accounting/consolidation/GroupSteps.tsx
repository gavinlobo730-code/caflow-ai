"use client";

/**
 * SHARES BOUGHT OR SOLD ON OTHER DAYS (POST-A-982; AS 21, paragraph 15): each day, how much, and what the company was worth then. What it was worth is read from its books
 * where they are kept here, so those two boxes may stay empty.
 */
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Select } from "@/components/ui/field";
import { oneMoreStep, type StepForm } from "@/lib/accounting/groupForm";
import type { useDateProblems } from "@/lib/dates/useDateProblems";

export function GroupSteps({ steps, began, booksHere, dates, onChange }: { steps: StepForm[]; began: string; booksHere: boolean; dates: ReturnType<typeof useDateProblems>; onChange: (steps: StepForm[]) => void }) {
  const change = (key: number, part: Partial<StepForm>) => onChange(steps.map((s) => (s.key === key ? { ...s, ...part } : s)));
  const left = booksHere ? "Leave it empty to read it from its books." : undefined;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <h4 className="text-xs font-semibold text-ps-ink">Shares bought or sold on other days</h4>
        <button type="button" className="text-2xs text-link hover:underline" onClick={() => onChange(oneMoreStep(steps))}>Add a day</button>
      </div>
      {steps.length === 0 && <p className="text-2xs text-ps-label">None. What is held above is what has been held since that day.</p>}
      {steps.map((s, i) => (
        <div key={s.key} role="group" aria-label={`Step ${i + 1}`} className="space-y-1.5">
          <div className="flex items-baseline gap-3 text-2xs text-ps-label"><span>Step {i + 1}</span>
            <button type="button" className="text-state-problem hover:underline" aria-label={`Take step ${i + 1} off`} onClick={() => onChange(steps.filter((x) => x.key !== s.key))}>Take off</button></div>
          <div className="grid grid-cols-5 gap-3 max-lg:grid-cols-2 max-sm:grid-cols-1">
            <Field label="Day" required><DateInput value={s.day} aria-label={`Day of step ${i + 1}`} near={began || null} onChange={(iso) => change(s.key, { day: iso })} onStateChange={dates.watch(`step-${s.key}`, `Day of step ${i + 1}`)} /></Field>
            <Field label="What"><Select value={s.what} onChange={(e) => change(s.key, { what: e.target.value as StepForm["what"] })}><option value="bought">Bought</option><option value="sold">Sold</option></Select></Field>
            <Field label="Per cent of the company" required><Input value={s.percent} inputMode="decimal" className="text-right" onChange={(e) => change(s.key, { percent: e.target.value })} /></Field>
            <Field label="Its net assets that day" hint={left}><Input value={s.equity} className="text-right" onChange={(e) => change(s.key, { equity: e.target.value })} /></Field>
            <Field label="Its profit of that year by then" hint={left}><Input value={s.profit} className="text-right" onChange={(e) => change(s.key, { profit: e.target.value })} /></Field>
          </div>
        </div>
      ))}
    </div>
  );
}
