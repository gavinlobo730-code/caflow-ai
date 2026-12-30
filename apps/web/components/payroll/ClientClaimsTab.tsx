"use client";

/**
 * A CLIENT'S EXPENSE CLAIMS FOR A FINANCIAL YEAR (POST-B-149): what waits to be decided, each person's flexible benefit, and every claim with what became of it. An approved
 * claim is a line of the payroll run of its month; whether it was paid is read from the released payslip, and one a payslip left out is said and can be moved on.
 */
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { claimsApi, type ClaimableKind, type ClaimKind, type ClaimRow, type ClaimSetup, type ClaimYear, type FlexiblePlan } from "@/lib/api/claims";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { financialYearChoicesAround } from "@/lib/dates/periods";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { downloadCsv } from "@/lib/export/csv";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { ClaimForm, claimInWords, claimState, DecideClaim, OpenBill, openBill, readTheParts, PlanInWords, PlanParts } from "@/components/payroll/claimShared";
import { LABEL, LINK } from "@/components/payroll/leaveShared";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select } from "@/components/ui/field";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";

type Person = { id: string; name: string };
type Send = () => Promise<{ success: boolean; error?: string | null }>;
const card = "bg-white rounded-xl border border-ps-border p-4 space-y-3 shadow-sm";
const claimable = (k: ClaimKind, setup: ClaimSetup): ClaimableKind => ({
  id: k.id, name: k.name, is_flexible: k.is_flexible, needs_bill: k.needs_bill, month_limit_paise: k.month_limit_paise, year_limit_paise: k.year_limit_paise,
  tax_words: setup.tax_words[k.tax_free],
});

export function ClientClaimsTab({ clientId }: { clientId: string }) {
  const { can } = usePermissions();
  const mayWrite = can("payroll", "write");
  const years = financialYearChoicesAround();
  const [fy, setFy] = useState(years[0]);
  const [data, setData] = useState<ClaimYear | null>(null);
  const [setup, setSetup] = useState<ClaimSetup | null>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState<"claim" | "plan" | string | null>(null);
  const { flight } = useSingleFlight();

  const load = useCallback(async () => {
    setError(null);
    try {
      const [res, rules, roll] = await Promise.all([claimsApi.year(clientId, fy), claimsApi.setup(clientId), api.payroll.listEmployees(clientId) as Promise<{ data?: unknown }>]);
      const read = objectWithLists<ClaimYear>(res.data, "claims", "plans");
      const kinds = objectWithLists<ClaimSetup>(rules.data, "kinds", "natures");
      if (!read || !kinds) { setError("Couldn't read the client's expense claims."); return; }
      setData(read);
      setSetup(kinds);
      setPeople(arrayOrEmpty<Person>(roll?.data));
    } catch (e) {
      setError(failureSentence(e, "Couldn't read the client's expense claims.", "read"));
    }
  }, [clientId, fy]);
  useEffect(() => { void load(); }, [load]);

  async function write(send: Send, said: string) {
    setBusy(true); setError(null); setNote(null);
    try {
      const res = await send();
      if (!res.success) { setError(res.error || "That did not save."); return; }
      setOpen(null);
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
      await openBill(() => claimsApi.bill(clientId, c.id));
    } catch (e) {
      setError(failureSentence(e, "The bill could not be opened.", "read"));
    }
  }
  async function register() {
    setError(null); setNote(null);
    try {
      const res = await claimsApi.register(clientId, fy);
      if (!res.success || !res.data) throw new Error(res.error || "The register was not made.");
      if (!res.data.rows) { setNote(`No claim for work expenses of ${fy} has been paid yet.`); return; }
      downloadCsv(res.data.file_name, res.data.csv);
    } catch (e) {
      setError(failureSentence(e, "The register was not made.", "read"));
    }
  }

  const waiting = (data?.claims ?? []).filter((c) => c.status === "asked");
  const decided = (data?.claims ?? []).filter((c) => c.status !== "asked");
  const active = (setup?.kinds ?? []).filter((k) => k.is_active);
  const flexible = active.filter((k) => k.is_flexible);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <label className={LABEL}>Year the money was spent in
          <Select value={fy} onChange={(e) => { setData(null); setFy(e.target.value); }} size="sm" className="mt-1">
            {years.map((y) => <option key={y} value={y}>{y}</option>)}
          </Select>
        </label>
        {mayWrite && active.length > 0 && open !== "claim" && <Button size="sm" onClick={() => setOpen("claim")}>Record a claim</Button>}
        {mayWrite && flexible.length > 0 && open !== "plan" && <Button size="sm" variant="outline" onClick={() => setOpen("plan")}>Give a flexible benefit</Button>}
        {decided.length > 0 && <Button size="sm" variant="outline" flight={flight} disabled={busy} onClick={() => register()}>Register of work expenses</Button>}
      </div>
      {error && <Callout tone="problem">{error}</Callout>}
      {note && !error && <p role="status" className="text-2xs text-ps-label">{note}</p>}
      {!data && !error && <LoadingRegion label="Loading the client's expense claims"><SkeletonText lines={5} /></LoadingRegion>}
      {data && setup && active.length === 0 && data.claims.length === 0 && (
        <EmptyState title="Nothing may be claimed yet" description="Under Setup, say what this client's staff may claim for. They then claim in the employee portal, and their claims show here." />
      )}
      {setup && open === "claim" && (
        <RecordClaim people={people} kinds={active.map((k) => claimable(k, setup))} busy={busy} onCancel={() => setOpen(null)}
          onSend={(form, onProgress) => { form.set("client_id", clientId); return write(() => claimsApi.record(form, onProgress), "The claim is recorded and waits to be decided."); }} />
      )}
      {setup && open === "plan" && (
        <PlanForm key={`new-${fy}`} fy={fy} people={people} kinds={flexible} busy={busy} rule={setup.unclaimed} onCancel={() => setOpen(null)}
          onSave={(body) => write(() => claimsApi.savePlan({ client_id: clientId, financial_year: fy, ...body }), "The flexible benefit is saved.")} />
      )}
      {waiting.length > 0 && (
        <section aria-label="Waiting to be decided" className={card}>
          <h2 className="text-sm font-semibold text-ps-ink">Waiting to be decided ({waiting.length})</h2>
          {waiting.map((c) => (mayWrite
            ? <DecideClaim key={c.id} row={c} busy={busy} choosesMonth certificate={setup?.certificate ?? null} onOpenBill={() => show(c)}
                onDecide={(body) => write(() => claimsApi.decide(clientId, c.id, body), body.approve ? "Approved. A payroll already drafted for that month must be made again to pay it." : "Refused.")} />
            : <p key={c.id} className="text-xs text-ps-body">{claimInWords(c, true)}</p>))}
        </section>
      )}
      {data && (data.plans ?? []).length > 0 && (
        <section aria-label="Flexible benefits" className={card}>
          <h2 className="text-sm font-semibold text-ps-ink">Flexible benefits of {fy}</h2>
          {setup && <p className="text-2xs text-ps-label">{setup.unclaimed}</p>}
          {data.plans.map((p) => (
            <Plan key={p.id} plan={p} kinds={flexible} busy={busy} mayWrite={mayWrite} open={open === p.id} onOpen={() => setOpen(open === p.id ? null : p.id)}
              onSave={(body) => write(() => claimsApi.savePlan({ client_id: clientId, financial_year: fy, ...body }), "The flexible benefit is saved.")}
              onPay={(month) => write(() => claimsApi.payWhatIsLeft(clientId, p.id, month), month ? "What was not claimed is set to be paid." : "It is no longer set to be paid.")} />
          ))}
        </section>
      )}
      {decided.length > 0 && (
        <section aria-label="Decided" className={card}>
          <h2 className="text-sm font-semibold text-ps-ink">Decided, for money spent in {fy}</h2>
          <ul className="space-y-3 text-xs text-ps-body">
            {decided.map((c) => (
              <Decided key={c.id} row={c} busy={busy} mayWrite={mayWrite} onOpenBill={() => show(c)}
                onCancel={(why) => write(() => claimsApi.cancel(clientId, c.id, why), "Cancelled. It is not paid.")}
                onMonth={(month) => write(() => claimsApi.payIn(clientId, c.id, month), "Moved.")} />
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function RecordClaim({ people, kinds, busy, onSend, onCancel }: {
  people: Person[]; kinds: ClaimableKind[]; busy: boolean; onCancel: () => void; onSend: React.ComponentProps<typeof ClaimForm>["onSend"];
}) {
  const [who, setWho] = useState("");
  return (
    <ClaimForm kinds={kinds} busy={busy} action="Record the claim" ready={who !== ""} onCancel={onCancel} onSend={(form, onProgress) => { form.set("employee_id", who); return onSend(form, onProgress); }}
      before={(
        <label className={LABEL}>Employee
          <Select value={who} onChange={(e) => setWho(e.target.value)} size="sm" className="mt-1">
            <option value="">Choose</option>
            {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </Select>
        </label>
      )} />
  );
}

function Decided({ row, busy, mayWrite, onOpenBill, onCancel, onMonth }: {
  row: ClaimRow; busy: boolean; mayWrite: boolean; onOpenBill: () => Promise<void>; onCancel: (why: string) => Promise<void>; onMonth: (month: string | null) => Promise<void>;
}) {
  const [doing, setDoing] = useState<"cancel" | "month" | null>(null);
  const [why, setWhy] = useState("");
  const [month, setMonth] = useState("");
  const { flight } = useSingleFlight();
  const canChange = mayWrite && row.status === "approved" && row.payment !== "paid";
  return (
    <li>
      <span className="font-medium text-ps-ink">{claimInWords(row, true)}</span>{" "}
      <span className={row.payment === "left_out" ? "text-state-problem" : "text-ps-label"}>· {claimState(row)}</span>
      <div className="mt-1 flex flex-wrap items-center gap-3">
        {row.has_bill && <OpenBill name={row.bill_name} onOpen={onOpenBill} />}
        {canChange && doing === null && (
          <>
            <button type="button" disabled={busy} className={LINK} onClick={() => setDoing("month")}>Pay it in another month…</button>
            <button type="button" disabled={busy} className={LINK} onClick={() => setDoing("cancel")}>Cancel it…</button>
          </>
        )}
      </div>
      {doing && (
        <div className="mt-1 flex flex-wrap items-end gap-3">
          {doing === "month"
            ? <label className={LABEL}>Salary month that pays it (empty: the next one)<Input type="month" value={month} onChange={(e) => setMonth(e.target.value)} size="sm" className="mt-1" /></label>
            : <label className={LABEL}>Why it is cancelled<Input value={why} maxLength={500} onChange={(e) => setWhy(e.target.value)} size="sm" className="mt-1" /></label>}
          <Button size="sm" variant="secondary" flight={flight} disabled={busy || (doing === "cancel" && !why.trim())} onClick={() => (doing === "month" ? onMonth(month || null) : onCancel(why.trim()))}>
            {doing === "month" ? "Move it" : "Cancel the claim"}
          </Button>
          <button type="button" onClick={() => setDoing(null)} className="text-2xs text-ps-body hover:underline">Close</button>
        </div>
      )}
    </li>
  );
}

type PlanBody = { employee_id: string; total_paise: number; choices: Record<string, number>; choose_by: string | null };

function PlanForm({ fy, people, plan, kinds, busy, rule, onSave, onCancel }: {
  fy: string; people?: Person[]; plan?: FlexiblePlan; kinds: { id: string; name: string }[]; busy: boolean; rule?: string; onSave: (body: PlanBody) => Promise<void>; onCancel: () => void;
}) {
  const chosen = Object.fromEntries((plan?.parts ?? []).map((p) => [p.kind_id, p.chosen_paise]));
  const [who, setWho] = useState(plan?.employee_id ?? "");
  const [total, setTotal] = useState(plan ? rupeeInputFromPaise(plan.total_paise) : "");
  const [by, setBy] = useState(plan?.choose_by ?? "");
  const [parts, setParts] = useState<Record<string, string>>(() => Object.fromEntries(Object.entries(chosen).map(([k, v]) => [k, rupeeInputFromPaise(v)])));
  const [problem, setProblem] = useState<string | null>(null);
  const dates = useDateProblems();
  const { flight } = useSingleFlight();

  async function save() {
    if (dates.first) { dates.refuseWith(setProblem); return; }
    const paise = paiseFromRupeeInput(total);
    const choices = readTheParts(parts);
    if (paise === null || paise <= 0 || choices === null) { setProblem("The sum for the year, and each part of it, is an amount."); return; }
    setProblem(null);
    await onSave({ employee_id: who, total_paise: paise, choices, choose_by: by || null });
  }
  return (
    <fieldset disabled={busy} className="rounded-xl border border-ps-border p-3 space-y-3">
      <legend className="px-1 text-2xs font-semibold text-ps-ink">{plan ? `Change the flexible benefit of ${plan.name ?? "this person"}` : `Give a flexible benefit for ${fy}`}</legend>
      {problem && <Callout tone="problem">{problem}</Callout>}
      {rule && <p className="text-2xs text-ps-label">{rule}</p>}
      <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
        {people && (
          <label className={LABEL}>Employee
            <Select value={who} onChange={(e) => setWho(e.target.value)} size="sm" className="mt-1">
              <option value="">Choose</option>
              {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          </label>
        )}
        <label className={LABEL}>For the whole year (₹)
          <Input type="text" inputMode="decimal" value={total} onChange={(e) => setTotal(e.target.value)} size="sm" className="mt-1" />
        </label>
        <PlanParts kinds={kinds} start={chosen} onChange={setParts} />
        <label className={LABEL}>Last day they may divide it themselves in the portal (empty: only here)
          <DateInput id="flexible-choose-by" value={by} onChange={setBy} onStateChange={dates.watch("flexible-choose-by", "Last day they may divide it")} size="sm" className="mt-1" />
        </label>
      </div>
      <div className="flex items-center gap-3">
        <Button size="sm" flight={flight} disabled={busy || !who || !total.trim()} onClick={() => save()}>{busy ? "Saving…" : "Save"}</Button>
        <button type="button" onClick={onCancel} className="text-2xs text-ps-body hover:underline">Cancel</button>
      </div>
    </fieldset>
  );
}

function Plan({ plan, kinds, busy, mayWrite, open, onOpen, onSave, onPay }: {
  plan: FlexiblePlan; kinds: { id: string; name: string }[]; busy: boolean; mayWrite: boolean; open: boolean; onOpen: () => void;
  onSave: (body: PlanBody) => Promise<void>; onPay: (month: string | null) => Promise<void>;
}) {
  const [month, setMonth] = useState("");
  const { flight } = useSingleFlight();
  return (
    <section aria-label={plan.name ?? "An employee"} className="border-t border-ps-border pt-3 space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-medium text-ps-ink">{plan.name ?? "An employee"}</p>
        {mayWrite && plan.payment !== "paid" && <button type="button" className={LINK} aria-expanded={open} onClick={onOpen}>{open ? "Close" : "Change…"}</button>}
      </div>
      <PlanInWords plan={plan} />
      {plan.parts.length === 0 && <p className="text-2xs text-ps-label">Nobody has divided it yet, so nothing can be claimed from it.</p>}
      {open && !plan.payout_month && <PlanForm fy={plan.financial_year} plan={plan} kinds={kinds} busy={busy} onSave={onSave} onCancel={onOpen} />}
      {open && !plan.payout_month && plan.left_paise > 0 && (
        <div className="flex flex-wrap items-end gap-3">
          <label className={LABEL}>Salary month that pays what is left
            <Input type="month" value={month} onChange={(e) => setMonth(e.target.value)} size="sm" className="mt-1" />
          </label>
          <Button size="sm" variant="secondary" flight={flight} disabled={busy || !month} onClick={() => onPay(month)}>Pay what is left</Button>
        </div>
      )}
      {open && plan.payout_month && <Button size="sm" variant="secondary" flight={flight} disabled={busy} onClick={() => onPay(null)}>Do not pay it in that month</Button>}
    </section>
  );
}
