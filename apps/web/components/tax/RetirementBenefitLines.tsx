"use client";

/**
 * A gratuity, leave encashed, commuted pension, voluntary-retirement or retrenchment sum, entered with its facts so the server works out what is exempt
 * (POST-B-127). The kinds, who paid it and every limit are the server's (`domain/income_tax/retirement_benefits`); a fact that is left out comes back as a
 * question and nothing is exempted for it.
 */
import { Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { arrayOrEmpty } from "@/lib/api/shape";
import type { useDateProblems } from "@/lib/dates/useDateProblems";
import { actWords } from "@/lib/incomeTax/actWords";
import { rupeeInputFromPaise } from "@/lib/money/rupeeInput";

type YesNo = "" | "yes" | "no";
export interface BenefitKind { key: string; label: string; paid_by: { key: string; label: string }[] }
export interface BenefitRow {
  kind: string; paidBy: string; received: string; average: string; years: string; leaveDays: string; retiredOn: string;
  fullPension: string; gratuityToo: YesNo; section25f: string; usedBefore: string; conditionsMet: YesNo;
}

const BLANK: BenefitRow = {
  kind: "gratuity", paidBy: "", received: "", average: "", years: "", leaveDays: "", retiredOn: "", fullPension: "", gratuityToo: "", section25f: "", usedBefore: "",
  conditionsMet: "",
};
const yesNo = (v: unknown): YesNo => (v === true ? "yes" : v === false ? "no" : "");
const answered = (v: YesNo): boolean | null => (v === "" ? null : v === "yes");

export function benefitRowsFrom(saved: unknown): BenefitRow[] {
  return arrayOrEmpty<Record<string, unknown>>(saved).map(o => {
    const boxText = (k: string) => (typeof o[k] === "number" ? rupeeInputFromPaise(o[k] as number) : "");
    const count = (k: string) => (typeof o[k] === "number" && o[k] !== 0 ? String(o[k]) : "");
    return {
      kind: typeof o.kind === "string" ? o.kind : BLANK.kind, paidBy: typeof o.paid_by === "string" ? o.paid_by : "",
      received: boxText("received_paise"), average: boxText("average_monthly_salary_paise"), years: count("years"), leaveDays: count("leave_days"),
      retiredOn: typeof o.retired_on === "string" ? o.retired_on : "", fullPension: boxText("full_commuted_value_paise"), gratuityToo: yesNo(o.gratuity_also_received),
      section25f: boxText("section_25f_paise"), usedBefore: boxText("used_before_paise"), conditionsMet: yesNo(o.vrs_conditions_met),
    };
  });
}

/** The boxes this line asks for. One that is not asked for is not sent, so a figure typed before the kind was changed cannot decide anything. */
function asks(r: BenefitRow) {
  const whole = r.paidBy === "government" || r.paidBy === "fund" || r.paidBy === "approved_scheme";
  const onSalary = !whole && (r.kind === "gratuity" || r.kind === "leave_encashment");
  return {
    paidBy: r.kind !== "voluntary_retirement", onSalary, leave: onSalary && r.kind === "leave_encashment", pension: !whole && r.kind === "commuted_pension",
    retrenchment: !whole && r.kind === "retrenchment", conditions: r.kind === "voluntary_retirement",
  };
}

/** The lines as the server takes them. `amount` and `whole` throw with the line's name on text that cannot be read. */
export function benefitPayload(rows: BenefitRow[], who: string, amount: (text: string, what: string) => number) {
  const whole = (text: string, what: string): number => {
    if (!/^\d*$/.test(text.trim())) throw new Error(`${what} is not a whole number.`);
    return text.trim() === "" ? 0 : Number(text);
  };
  return rows.map((r, i) => {
    const a = asks(r), line = `${who}, retirement benefit ${i + 1}`;
    return {
      kind: r.kind, paid_by: a.paidBy ? r.paidBy : "", received_paise: amount(r.received, `${line}: the amount received`),
      average_monthly_salary_paise: a.onSalary ? amount(r.average, `${line}: the monthly salary`) : 0,
      years: a.onSalary ? whole(r.years, `${line}: the years of service`) : 0,
      leave_days: a.leave ? whole(r.leaveDays, `${line}: the days of leave`) : 0,
      retired_on: a.leave ? r.retiredOn || null : null,
      full_commuted_value_paise: a.pension ? amount(r.fullPension, `${line}: the commuted value of the whole pension`) : 0,
      gratuity_also_received: a.pension ? answered(r.gratuityToo) : null,
      section_25f_paise: a.retrenchment ? amount(r.section25f, `${line}: the sum under section 25F(b)`) : 0,
      used_before_paise: a.onSalary && r.usedBefore.trim() !== "" ? amount(r.usedBefore, `${line}: the amount exempted before`) : null,
      vrs_conditions_met: a.conditions ? answered(r.conditionsMet) : null,
    };
  });
}

function Box({ label, value, onChange, numeric }: { label: string; value: string; onChange: (v: string) => void; numeric?: boolean }) {
  return (
    <div>
      <label className="text-3xs text-ps-label mb-1 block">{label}</label>
      <Input aria-label={label} size="sm" inputMode={numeric ? "numeric" : "decimal"} value={value} onChange={e => onChange(e.target.value)} />
    </div>
  );
}
function YesOrNo({ label, value, onChange }: { label: string; value: YesNo; onChange: (v: YesNo) => void }) {
  return (
    <div>
      <label className="text-3xs text-ps-label mb-1 block">{label}</label>
      <Select aria-label={label} size="sm" value={value} onChange={e => onChange(e.target.value as YesNo)}>
        <option value="">Not stated</option><option value="yes">Yes</option><option value="no">No</option>
      </Select>
    </div>
  );
}

export function RetirementBenefitLines({ rows, kinds, fy, loadSeq, dates, owner, onChange }: {
  rows: BenefitRow[];
  /** The server's kinds, each with who may have paid it. */
  kinds: BenefitKind[];
  fy: string;
  /** Bumped when the worksheet is read afresh, so a date box holding text that is not a date is drawn again. */
  loadSeq: number;
  dates: Pick<ReturnType<typeof useDateProblems>, "watch">;
  /** The employer's own key, so two employers' date boxes are not one. */
  owner: string;
  onChange: (rows: BenefitRow[]) => void;
}) {
  const say = actWords(fy);
  const set = (i: number, patch: Partial<BenefitRow>) => onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <div className="space-y-1.5">
      <p className="text-3xs text-ps-label">{say("Received on leaving or retiring — part of the salary above; the exempt part is worked out (§10(10) to §10(10C))")}</p>
      {rows.map((r, i) => {
        const a = asks(r), paidBy = kinds.find(k => k.key === r.kind)?.paid_by ?? [];
        return (
          <div key={i} className="border border-ps-border rounded-lg p-2 grid grid-cols-2 md:grid-cols-4 gap-2 max-sm:grid-cols-1 items-end">
            <div>
              <label className="text-3xs text-ps-label mb-1 block">Kind of benefit</label>
              <Select aria-label={`Kind of retirement benefit ${i + 1}`} size="sm" value={r.kind} onChange={e => set(i, { kind: e.target.value, paidBy: "" })}>
                {kinds.map(k => <option key={k.key} value={k.key}>{k.label}</option>)}
              </Select>
            </div>
            {a.paidBy && (
              <div>
                <label className="text-3xs text-ps-label mb-1 block">{r.kind === "retrenchment" ? "Under" : "Paid by"}</label>
                <Select aria-label={`Who paid retirement benefit ${i + 1}`} size="sm" value={r.paidBy} onChange={e => set(i, { paidBy: e.target.value })}>
                  <option value="">Not stated</option>
                  {paidBy.map(p => <option key={p.key} value={p.key}>{p.label}</option>)}
                </Select>
              </div>
            )}
            <Box label={`Received (₹), benefit ${i + 1}`} value={r.received} onChange={v => set(i, { received: v })} />
            {a.onSalary && (
              <>
                <Box label={r.paidBy === "gratuity_law" ? "Monthly wages last drawn (₹)" : "Average monthly salary, last ten months (₹)"} value={r.average} onChange={v => set(i, { average: v })} />
                <Box numeric label={r.paidBy === "gratuity_law" ? "Years counted (over six months is a year)" : "Completed years of service"} value={r.years} onChange={v => set(i, { years: v })} />
              </>
            )}
            {a.leave && (
              <>
                <Box numeric label="Days of leave encashed" value={r.leaveDays} onChange={v => set(i, { leaveDays: v })} />
                <div>
                  <label className="text-3xs text-ps-label mb-1 block">Retired on</label>
                  <DateInput key={`${loadSeq}:${owner}:${i}`} className="w-full text-xs px-2 py-1.5 border border-ps-border rounded-lg" value={r.retiredOn} aria-label="Retired on"
                    onChange={v => set(i, { retiredOn: v })} onStateChange={dates.watch(`retired-${owner}-${i}`, "Retired on")} />
                </div>
              </>
            )}
            {a.onSalary && <Box label="Exempted before (₹) — 0 if none" value={r.usedBefore} onChange={v => set(i, { usedBefore: v })} />}
            {a.pension && (
              <>
                <Box label="Commuted value of the whole pension (₹)" value={r.fullPension} onChange={v => set(i, { fullPension: v })} />
                <YesOrNo label="A gratuity was also received" value={r.gratuityToo} onChange={v => set(i, { gratuityToo: v })} />
              </>
            )}
            {a.retrenchment && <Box label="Sum under section 25F(b), Industrial Disputes Act (₹)" value={r.section25f} onChange={v => set(i, { section25f: v })} />}
            {a.conditions && <YesOrNo label={say("First such claim, no §89 relief on it, scheme meets Rule 2BA")} value={r.conditionsMet} onChange={v => set(i, { conditionsMet: v })} />}
            <Button variant="plain" size="none" type="button" aria-label={`Remove retirement benefit ${i + 1}`} className="justify-self-start p-1.5 text-ps-hint hover:text-state-problem"
              onClick={() => onChange(rows.filter((_, j) => j !== i))}>
              <Trash2 size={12} />
            </Button>
          </div>
        );
      })}
      {kinds.length > 0 && (
        <button type="button" className="text-2xs text-link inline-flex items-center gap-1" onClick={() => onChange([...rows, { ...BLANK }])}>
          <Plus size={11} /> Add a retirement benefit
        </button>
      )}
    </div>
  );
}
