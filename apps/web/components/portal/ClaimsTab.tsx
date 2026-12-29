"use client";

/**
 * AN EMPLOYEE'S OWN EXPENSE CLAIMS (POST-B-149): claiming with the bill, dividing a flexible benefit, and, for somebody colleagues report to, deciding theirs. Who is asking
 * is never sent: the server resolves it from the sign-in.
 */
import { useCallback, useEffect, useState } from "react";
import { claimsApi, type ClaimRow, type FlexiblePlan, type MyClaims } from "@/lib/api/claims";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { ClaimForm, claimInWords, claimState, DecideClaim, OpenBill, openBill, readTheParts, PlanInWords, PlanParts } from "@/components/payroll/claimShared";
import { LABEL, LINK } from "@/components/payroll/leaveShared";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";

const card = "bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm";

export function ClaimsTab() {
  const years = financialYearChoicesAround(null, 3);
  const [fy, setFy] = useState(years[0]);
  const [data, setData] = useState<MyClaims | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const { flight } = useSingleFlight();

  const load = useCallback(async () => {
    setError(null);
    try {
      const res = await claimsApi.mine(fy);
      const read = objectWithLists<MyClaims>(res.data, "kinds", "claims", "waiting");
      if (read) setData(read); else setError("Couldn't read your claims.");
    } catch (e) {
      setError(failureSentence(e, "Couldn't read your claims.", "read"));
    }
  }, [fy]);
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
  async function show(c: ClaimRow) {
    setError(null);
    try {
      await openBill(() => claimsApi.myBill(c.id));
    } catch (e) {
      setError(failureSentence(e, "The bill could not be opened.", "read"));
    }
  }

  if (!data) {
    return error
      ? <div className="space-y-3"><Callout tone="problem">{error}</Callout><button type="button" className={LINK} onClick={() => { void load(); }}>Try again</button></div>
      : <LoadingRegion label="Loading your claims"><SkeletonText lines={3} /></LoadingRegion>;
  }
  const nothing = data.kinds.length === 0 && data.claims.length === 0 && data.waiting.length === 0 && !data.plan;
  return (
    <div className="space-y-4">
      {error && <Callout tone="problem">{error}</Callout>}
      {note && !error && <p role="status" className="text-xs text-ps-body">{note}</p>}
      {data.waiting.length > 0 && (
        <section aria-label="For you to decide" className={card}>
          <h2 className="text-sm font-semibold text-ps-ink">For you to decide ({data.waiting.length})</h2>
          {data.waiting.map((c) => (
            <DecideClaim key={c.id} row={c} busy={busy} choosesMonth={false} certificate={null} onOpenBill={() => show(c)}
              onDecide={(body) => write(() => claimsApi.decideForColleague(c.id, body), body.approve ? "Approved." : "Refused.")} />
          ))}
        </section>
      )}
      <section aria-label="Your claims" className={card}>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <h2 className="text-sm font-semibold text-ps-ink">Your claims</h2>
          <label className={LABEL}>Year the money was spent in
            <Select value={fy} onChange={(e) => { setData(null); setAsking(false); setFy(e.target.value); }} size="sm" className="mt-1">
              {years.map((y) => <option key={y} value={y}>{y}</option>)}
            </Select>
          </label>
        </div>
        {nothing && <EmptyState className="py-4" title="Nothing to claim yet" description="Your employer has not set up anything you can claim for here." />}
        {asking
          ? <ClaimForm kinds={data.kinds} busy={busy} action="Send the claim" onCancel={() => setAsking(false)}
              onSend={(form, onProgress) => write(() => claimsApi.claim(form, onProgress), "Sent. You will see here when it is decided.", () => setAsking(false))} />
          : data.kinds.length > 0 && <Button size="sm" onClick={() => setAsking(true)}>Claim an expense</Button>}
        {data.claims.length > 0 && (
          <ul className="space-y-3 text-xs text-ps-body">
            {data.claims.map((c) => (
              <li key={c.id}>
                <span className="font-medium text-ps-ink">{claimInWords(c, false)}</span> <span className="text-ps-label">· {claimState(c)}</span>
                <div className="mt-1 flex flex-wrap gap-3">
                  {c.has_bill && <OpenBill name={c.bill_name} onOpen={() => show(c)} />}
                  {c.status === "asked" && (
                    <Button variant="plain" size="none" flight={flight} disabled={busy} className={LINK} onClick={() => write(() => claimsApi.withdraw(c.id), "Taken back.")}>Take it back</Button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
      {data.plan && (
        <MyFlexibleBenefit key={`${data.plan.id}-${JSON.stringify(data.plan.parts)}`} plan={data.plan} kinds={data.kinds.filter((k) => k.is_flexible)} rule={data.unclaimed} busy={busy}
          onSave={(choices) => write(() => claimsApi.choose(fy, choices), "Your choice is saved.")} />
      )}
    </div>
  );
}

function MyFlexibleBenefit({ plan, kinds, rule, busy, onSave }: {
  plan: FlexiblePlan; kinds: { id: string; name: string }[]; rule: string; busy: boolean; onSave: (choices: Record<string, number>) => Promise<void>;
}) {
  const chosen = Object.fromEntries(plan.parts.map((p) => [p.kind_id, p.chosen_paise]));
  const [parts, setParts] = useState<Record<string, string>>(() => Object.fromEntries(Object.entries(chosen).map(([k, v]) => [k, rupeeInputFromPaise(v)])));
  const [problem, setProblem] = useState<string | null>(null);
  const { flight } = useSingleFlight();
  const mayChoose = plan.choose_by !== null && plan.choose_by >= todayIstISO() && !plan.payout_month;
  async function save() {
    const choices = readTheParts(parts);
    if (choices === null) { setProblem("Each part is an amount, or left empty."); return; }
    setProblem(null);
    await onSave(choices);
  }
  return (
    <section aria-label="Your flexible benefit" className={card}>
      <h2 className="text-sm font-semibold text-ps-ink">Your flexible benefit for {plan.financial_year}</h2>
      <PlanInWords plan={plan} />
      <p className="text-2xs text-ps-label">{rule}</p>
      {mayChoose && (
        <fieldset disabled={busy} className="space-y-3">
          <p className="text-xs text-ps-body">You can divide it until {formatDate(plan.choose_by ?? "")}. You then claim each part with its bills.</p>
          {problem && <Callout tone="problem">{problem}</Callout>}
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1"><PlanParts kinds={kinds} start={chosen} onChange={setParts} /></div>
          <Button size="sm" flight={flight} disabled={busy} onClick={() => save()}>{busy ? "Saving…" : "Save how it is divided"}</Button>
        </fieldset>
      )}
    </section>
  );
}
