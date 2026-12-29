"use client";

/**
 * ONE EMPLOYEE'S AMOUNTS OF THE CLIENT'S OWN PAY HEADS (POST-A-086): given from a salary month, changed by giving a new amount from a later one, and ended.
 * A month already released keeps what it paid, and the server refuses a change that would reach into one.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type EmployeePayHeadAmount, type EmployeePayHeads } from "@/lib/api";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { usePermissions } from "@/lib/auth/AuthContext";
import { useDirtyFields, useReportDirty } from "@/lib/forms/useDirtyFields";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { monthLabel } from "@/lib/purchases/rentMonths";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/states";
import { AmountOrFormula } from "@/components/payroll/PayHeadFormula";

const FIELD = "border border-ps-border rounded-lg px-2 py-1.5 text-xs outline-none focus:border-brand w-full mt-1";
const LABEL = "text-2xs text-ps-label block";

export function OwnPayHeadsSection({ employeeId, clientId, onDirtyChange }: { employeeId: string; clientId: string; onDirtyChange: (dirty: boolean) => void }) {
  const { can } = usePermissions();
  const mayWrite = can("payroll", "write");
  const [data, setData] = useState<EmployeePayHeads | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [head, setHead] = useState("");
  const [amount, setAmount] = useState("");
  const [byFormula, setByFormula] = useState(false);
  const [from, setFrom] = useState("");
  const [ending, setEnding] = useState<{ id: string; on: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const { flight } = useSingleFlight();
  const { dirty, markSaved } = useDirtyFields({ head, amount, from, byFormula });
  useReportDirty(onDirtyChange, dirty);
  const asked = useRef(0);

  const load = useCallback(async () => {
    const mine = ++asked.current;
    try {
      const res = await api.payroll.employeePayHeads(clientId, employeeId);
      if (asked.current !== mine) return;
      const read = res.data ? objectWithLists<EmployeePayHeads>(res.data, "amounts") : null;
      if (read) setData(read); else setErr(res.error ?? "Couldn't read this employee's own pay heads.");
    } catch (e) {
      if (asked.current === mine) setErr(failureSentence(e, "Couldn't read this employee's own pay heads.", "read"));
    }
  }, [clientId, employeeId]);
  useEffect(() => { void load(); }, [load]);

  async function write(send: () => Promise<{ success: boolean; error?: string | null }>, done: () => void) {
    setBusy(true);
    setErr(null);
    try {
      const res = await send();
      if (!res.success) { setErr(res.error ?? "That did not save."); return; }
      done();
      await load();
    } catch (e) {
      setErr(failureSentence(e, "That did not save.", "write"));
    } finally {
      setBusy(false);
    }
  }

  async function give() {
    const paise = byFormula ? null : paiseFromRupeeInput(amount);
    if (!byFormula && (paise === null || paise <= 0)) { setErr("The amount is not an amount."); return; }
    await write(() => api.payroll.givePayHead(head, { client_id: clientId, employee_ids: [employeeId], amount_paise: paise, from_month: from }),
      () => { setHead(""); setAmount(""); setFrom(""); setByFormula(false); markSaved(); });
  }

  async function remove(r: EmployeePayHeadAmount) {
    const sure = await confirmDialog({ title: "Remove this amount?", message: "Use this only for one recorded by mistake. To stop one, end it instead.", confirmLabel: "Remove" });
    if (sure) await write(() => api.payroll.removePayHeadAmount(clientId, r.id), () => setEnding(null));
  }

  const heads = arrayOrEmpty<EmployeePayHeads["heads"][number]>(data?.heads);
  const offered = heads.filter((h) => h.is_active);
  const amounts = data?.amounts ?? [];
  const named = (id: string) => heads.find((h) => h.id === id);
  return (
    <div className="space-y-4">
      {err ? <Callout tone="problem">{err}</Callout> : null}
      {!data && !err ? <LoadingRegion label="Loading this employee's own pay heads"><SkeletonText lines={2} /></LoadingRegion> : null}
      {data && offered.length === 0 && amounts.length === 0
        ? <EmptyState className="py-4" title="This client has no pay heads of its own" description="Make them in payroll Setup, then give them here or to several people at once." /> : null}
      {mayWrite && offered.length > 0 ? (
        <fieldset disabled={busy} className="rounded-xl border border-ps-border p-3">
          <legend className="px-1 text-2xs font-semibold text-ps-ink">Give a pay head</legend>
          <div className="grid grid-cols-3 gap-3 max-sm:grid-cols-1">
            <label className={LABEL}>Pay head
              <select value={head} onChange={(e) => { setHead(e.target.value); setByFormula(false); }} className={FIELD}>
                <option value="">Choose</option>
                {offered.map((h) => <option key={h.id} value={h.id}>{h.name} ({h.side === "earning" ? "allowance" : "deduction"})</option>)}
              </select>
            </label>
            {(named(head)?.formulas ?? []).length > 0 && <label className={LABEL}>How the amount is found<AmountOrFormula byFormula={byFormula} onChange={setByFormula} className={FIELD} /></label>}
            {!byFormula && (
              <label className={LABEL}>Amount a month (₹)
                <input type="text" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} className={FIELD} />
              </label>
            )}
            <label className={LABEL}>First salary month
              <input type="month" value={from} onChange={(e) => setFrom(e.target.value)} className={FIELD} />
            </label>
          </div>
          <p className="mt-2 text-2xs text-ps-label">To change an amount, give the same pay head again from the month it changes.</p>
          <div className="mt-3 flex justify-end">
            <Button size="sm" flight={flight} onClick={() => give()} disabled={busy || !head || (!byFormula && !amount.trim()) || !from}>{busy ? "Saving…" : "Give it"}</Button>
          </div>
        </fieldset>
      ) : null}
      {data && offered.length > 0 && amounts.length === 0
        ? <EmptyState className="py-4" title="None given to this employee" description="Their pay is basic pay, HRA, DA and the fixed allowances." /> : null}
      {amounts.map((r) => (
        <div key={r.id} className="rounded-xl border border-ps-border p-3 text-xs text-ps-body">
          <p className="font-medium text-ps-ink">
            {named(r.head_id)?.name ?? "A pay head"}: {r.amount_paise === null ? "worked out each month by its formula" : `${formatPaise(r.amount_paise)} a month`}{named(r.head_id)?.side === "deduction" ? ", deducted" : ""}
          </p>
          <p className="text-2xs text-ps-label mt-0.5">From {monthLabel(r.from_month)}{r.last_month ? `, last in ${monthLabel(r.last_month)}` : ", until it is changed or ended"}</p>
          {mayWrite && ending?.id !== r.id ? (
            <div className="mt-2 flex gap-3 text-2xs">
              {!r.last_month ? <button type="button" disabled={busy} onClick={() => setEnding({ id: r.id, on: "" })} className="text-link hover:underline">End it…</button> : null}
              <Button variant="plain" size="none" flight={flight} onClick={() => remove(r)} disabled={busy} className="text-state-problem hover:underline">Remove</Button>
            </div>
          ) : null}
          {mayWrite && ending?.id === r.id ? (
            <div className="mt-2 flex items-end gap-2">
              <label className={LABEL}>Last salary month it applies to
                <input type="month" value={ending.on} min={r.from_month} onChange={(e) => setEnding({ id: r.id, on: e.target.value })} className={FIELD} />
              </label>
              <Button size="sm" flight={flight} disabled={busy || !ending.on}
                onClick={() => write(() => api.payroll.endPayHeadAmount(clientId, r.id, ending.on), () => setEnding(null))}>End it</Button>
              <button type="button" onClick={() => setEnding(null)} className="px-2 py-1.5 text-2xs text-ps-body hover:underline">Keep it</button>
            </div>
          ) : null}
        </div>
      ))}
    </div>
  );
}
