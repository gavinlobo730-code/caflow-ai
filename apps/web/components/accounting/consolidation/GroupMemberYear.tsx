"use client";

/**
 * What is stated for one company of the group for one year (POST-B-191): its own balance sheet and income where its books are not kept here, the rates where they are in
 * another currency, its cash flows, and the few facts no statement carries. A box left empty is not stated, and the server says what it needs.
 */
import { useState } from "react";
import { GroupMemberCash } from "@/components/accounting/consolidation/GroupMemberCash";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Field, Input, Textarea } from "@/components/ui/field";
import { yearBody, yearForm, type YearForm } from "@/lib/accounting/groupForm";
import { consolidationApi, type GroupMember, type GroupOf, type StatementLine } from "@/lib/api/consolidation";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";

const ROW = "grid grid-cols-3 gap-3 max-sm:grid-cols-1";
const PARTS: [StatementLine["side"], string][] = [["equity_and_liabilities", "Equity and liabilities"], ["assets", "Assets"], ["income", "Income"], ["expenses", "Expenses and tax"]];

export function GroupMemberYear({ clientId, financialYear, group, member, yearEnd, price, onSaved, onCancel }: {
  clientId: string; financialYear: string; group: GroupOf; member: GroupMember; yearEnd: string; price: "paid" | "got" | null; onSaved: () => Promise<void>; onCancel: () => void;
}) {
  const foreign = member.currency !== "INR";
  const about = { unit: group.currencies.find((c) => c.code === member.currency)?.minor_unit ?? 2, foreign, statesItsOwn: !member.member_client_id, integral: member.operation === "integral",
    statesItsCash: !member.member_client_id && member.kind !== "associate", hasAPrice: price !== null };
  const [f, setF] = useState<YearForm>(() => yearForm(group.years.find((y) => y.member_id === member.id && y.financial_year === financialYear) ?? null, about.unit, group.lines));
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  const dates = useDateProblems();
  const set = (part: Partial<YearForm>) => setF((was) => ({ ...was, ...part }));
  const lines = [...group.lines.balance_sheet, ...group.lines.profit_and_loss];

  async function save() {
    if (dates.first) { dates.refuseWith(setProblem); return; }
    const { body, problem: unread } = yearBody(clientId, financialYear, f, group.lines, about);
    if (!body) { setProblem(unread); return; }
    setProblem(null);
    try {
      const res = await consolidationApi.stateYear(member.id, body);
      if (!res.success) throw new Error(res.error ?? "It was not saved.");
      await onSaved();
    } catch (e) {
      setProblem(failureSentence(e, "It was not saved.", "write"));
    }
  }

  const amount = (label: string, key: "broughtForward" | "otherMovement" | "preference" | "preferenceDividend" | "absorbedBefore", hint?: string) => (
    <Field label={label} hint={hint}><Input value={f[key]} className="text-right" onChange={(e) => set({ [key]: e.target.value })} /></Field>
  );
  const others = member.kind === "subsidiary" || member.kind === "associate";
  return (
    <fieldset className="rounded-xl border border-ps-border p-4 space-y-4">
      <legend className="px-1 text-xs font-semibold text-ps-ink">{member.name}, year to {formatDate(yearEnd)}</legend>
      {problem && <Callout tone="problem">{problem}</Callout>}
      {foreign && (
        <div className={ROW}>
          <Field label="Closing rate" hint={`Rupees for one ${member.currency} on the last day.`}><Input value={f.closingRate} inputMode="decimal" className="text-right" onChange={(e) => set({ closingRate: e.target.value })} /></Field>
          <Field label="Average rate of the year"><Input value={f.averageRate} inputMode="decimal" className="text-right" onChange={(e) => set({ averageRate: e.target.value })} /></Field>
          <Field label="Where the rates are from"><Input value={f.rateSource} maxLength={300} onChange={(e) => set({ rateSource: e.target.value })} /></Field>
        </div>
      )}
      {about.statesItsOwn && (
        <div className="space-y-3">
          <h4 className="text-xs font-semibold text-ps-ink">Its own statements{foreign ? `, in ${member.currency}` : ""}</h4>
          <p className="text-2xs text-ps-label">
            Its balance sheet as on the last day, and its income and expenses for the part of the year it was in the group. Type each as its statements show it, with a minus sign only for a figure
            below nil, such as an accumulated loss.{about.integral && " What it bought with money (its fixed assets, its stock) is also asked in rupees, at the rates of the days it was bought, with the depreciation and the cost that follow it."}
          </p>
          <div className="grid grid-cols-2 gap-x-6 gap-y-4 max-lg:grid-cols-1 max-sm:grid-cols-1">
            {PARTS.map(([side, title]) => (
              <div key={side} role="group" aria-label={title} className="space-y-1.5">
                <h5 className="text-2xs font-semibold text-ps-label">{title}</h5>
                {lines.filter((l) => l.side === side).map((l) => (
                  <div key={l.line} className="flex items-center gap-2 text-xs text-ps-body">
                    <span className="flex-1 min-w-0">{l.line}</span>
                    <Input size="sm" className="w-32 text-right" value={f.own[l.line] ?? ""} aria-label={`${l.line}${foreign ? ` in ${member.currency}` : ""}`} onChange={(e) => set({ own: { ...f.own, [l.line]: e.target.value } })} />
                    {about.integral && <Input size="sm" className="w-32 text-right" placeholder={l.at_the_day_bought ? "In rupees" : ""} value={f.rupees[l.line] ?? ""} aria-label={`${l.line} in rupees`} onChange={(e) => set({ rupees: { ...f.rupees, [l.line]: e.target.value } })} />}
                  </div>
                ))}
              </div>
            ))}
          </div>
          <div className={ROW}><Field label="Date of its balance sheet" hint="Only if that is not the client's own year end. Not more than six months apart (AS 21, paragraph 18)."><DateInput value={f.statementTo} aria-label="Date of its balance sheet" near={yearEnd} onChange={(iso) => set({ statementTo: iso })} onStateChange={dates.watch("statementTo", "Date of its balance sheet")} /></Field></div>
        </div>
      )}
      {foreign && (
        <div className={ROW}>
          {amount("Profits of the earlier years, in rupees", "broughtForward", "As they were taken then. Leave it empty where the year before is worked out here.")}
          {amount("What else moved its reserves or capital, in rupees", "otherMovement", "At the rate of its day. A dividend it paid has a minus sign.")}
        </div>
      )}
      {others && (
        <div className={ROW}>
          {amount(`Preference shares held by others${foreign ? `, in ${member.currency}` : ""}`, "preference", "What they are owed of its net assets.")}
          {amount(`The dividend on them${foreign ? `, in ${member.currency}` : ""}`, "preferenceDividend", "For the year, declared or not where it is cumulative (AS 21, paragraph 27).")}
          {amount(member.kind === "associate" ? "The group's share of its losses not taken before this year, in rupees" : "The outside owners' losses taken before this year, in rupees", "absorbedBefore", "Leave it empty where the year before is worked out here.")}
        </div>
      )}
      <GroupMemberCash f={f} set={set} lines={group.lines} currency={member.currency} statesItsCash={about.statesItsCash} price={price} />
      <Field label="What is not on the group's own accounting policies" hint="What it reaches, to be said with the statements (AS 21, paragraph 20)."><Textarea rows={2} maxLength={2000} value={f.policyNote} onChange={(e) => set({ policyNote: e.target.value })} /></Field>
      <div className="flex items-center gap-3">
        <Button size="sm" flight={flight} onClick={() => save()}>Save</Button>
        <button type="button" onClick={onCancel} className="text-2xs text-ps-body hover:underline">Cancel</button>
      </div>
    </fieldset>
  );
}
