"use client";
/**
 * The order EPFO takes a client's monthly PF returns in, and the months that were not run here.
 *
 * EPFO blocks a wage month while an earlier one is pending (its circulars of 26-09-2025 and 08-10-2025), so a CA needs the order BEFORE taking a
 * file to the portal. Which months are waiting, and every sentence here, are the server's: a run being finalised says the books closed, not that
 * anybody uploaded anything. The declare form records a month run elsewhere, or one with no employees, as the CA's own statement (POST-B-165).
 */
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { EpfoOrder } from "@/lib/api";
import { objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { usePermissions } from "@/lib/auth/AuthContext";
import { formatMonthYear } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { DateInput } from "@/components/ui/date-input";
import { istToday, toLocalISO } from "@/lib/dateMath";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { Field, Input, Select } from "@/components/ui/field";

export function EpfoFilingOrder({ clientId }: { clientId: string }) {
  const { can } = usePermissions();
  const mayDeclare = can("payroll", "write");
  const [order, setOrder] = useState<EpfoOrder | null>(null);
  // A queue that could not be read is not an empty queue (POST-A-515 (d)).
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(false);
  const [month, setMonth] = useState("");
  const [kind, setKind] = useState("");
  const [state, setState] = useState("");
  const [doneOn, setDoneOn] = useState("");
  const [fileId, setFileId] = useState("");
  const [trrn, setTrrn] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dates = useDateProblems();

  const load = useCallback(async () => {
    setFailed(false);
    try {
      const res = await api.payroll.ecrSequence(clientId);
      setOrder(objectWithLists<EpfoOrder>(res?.data, "filings", "outstanding", "unknown_between", "declared_kinds"));
    } catch { setFailed(true); }
  }, [clientId]);
  useEffect(() => { load(); }, [load]);

  function start(forMonth: string) {
    setMonth(forMonth); setKind(""); setState(""); setDoneOn(""); setFileId(""); setTrrn(""); setError(null); setOpen(true);
  }

  async function declare() {
    if (state === "done" && dates.first) { dates.refuseWith(setError); return; }
    if (!month || !kind || !state) { setError("Enter the month, what happened in it, and whether it is done."); return; }
    if (state === "done" && !doneOn) { setError("Enter the date the portal shows for it."); return; }
    setSaving(true); setError(null);
    try {
      const done = state === "done";
      const res = await api.payroll.declareEcrMonth(clientId, {
        wage_month: month, kind, done, done_on: done ? doneOn : null,
        return_file_id: done && fileId.trim() ? fileId.trim() : null, trrn: done && trrn.trim() ? trrn.trim() : null,
      });
      if (!res.success) { setError(res.error || "The month was not declared."); return; }
      setOpen(false);
      await load();
    } catch (e) {
      setError(failureSentence(e, "The month was not declared.", "write"));
    } finally { setSaving(false); }
  }

  async function withdraw(id: string, wageMonth: string) {
    if (!(await confirmDialog({ message: `Withdraw the declaration for ${formatMonthYear(wageMonth)}? The month then counts as not recorded.` }))) return;
    setSaving(true); setError(null);
    try {
      const res = await api.payroll.withdrawEcrDeclaration(id);
      if (!res.success) { setError(res.error || "The declaration was not withdrawn."); return; }
      await load();
    } catch (e) {
      setError(failureSentence(e, "The declaration was not withdrawn.", "write"));
    } finally { setSaving(false); }
  }

  if (failed) {
    return (
      <div role="status" className="rounded-xl border border-state-attention-border bg-state-attention-surface p-3">
        <p className="text-2xs font-semibold text-ps-ink">EPFO filing order</p>
        <p className="text-2xs text-ps-label mt-1">
          The filing order could not be read, so it is not shown here. It is not empty; reopen this tab to read it again.
        </p>
      </div>
    );
  }
  if (!order?.note) return null;
  const chosen = order.declared_kinds.find((k) => k.value === kind);

  return (
    <div className={`rounded-xl border p-3 ${order.outstanding.length || order.unknown_between.length
      ? "border-state-attention-border bg-state-attention-surface" : "border-ps-border bg-white"}`}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-2xs font-semibold text-ps-ink">EPFO filing order</p>
          <p className="text-2xs text-ps-label mt-1">{order.note}</p>
        </div>
        {mayDeclare && (
          <button onClick={() => (open ? setOpen(false) : start(order.unknown_between[0] ?? ""))}
            className="flex-shrink-0 px-2.5 py-1.5 text-xs border border-ps-border bg-white rounded-lg hover:bg-ps-bg text-ps-body">
            {open ? "Cancel" : "Declare a month"}
          </button>
        )}
      </div>
      {order.filings.length > 0 && (
        <ul className="mt-2 space-y-0.5">
          {order.filings.map((f) => (
            <li key={f.id} className="text-2xs text-ps-label">
              {f.description}{" "}
              {f.declared_kind && mayDeclare && (
                <Button variant="plain" size="none" onClick={() => withdraw(f.id, f.wage_month)} disabled={saving}
                  aria-label={`Withdraw the declaration for ${f.wage_month}`}
                  className="text-2xs text-state-problem hover:underline disabled:opacity-50">Withdraw</Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {error && <div className="mt-2"><Callout tone="problem">{error}</Callout></div>}
      {open && (
        <div className="mt-3 border-t border-ps-border pt-3 grid grid-cols-1 sm:grid-cols-3 gap-3">
          <Field label="Wage month" htmlFor="declared-month" size="sm">
            <Input id="declared-month" type="month" value={month} onChange={(e) => setMonth(e.target.value)} size="sm" />
          </Field>
          <Field label="What happened" htmlFor="declared-kind" size="sm">
            <Select value={kind} onChange={(e) => { setKind(e.target.value); setState(""); }} size="sm">
              <option value="">Choose</option>
              {order.declared_kinds.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
            </Select>
          </Field>
          <Field label="Is it done?" htmlFor="declared-state" size="sm">
            <Select value={state} onChange={(e) => setState(e.target.value)} disabled={!chosen} size="sm">
              <option value="">Choose</option>
              {chosen && <option value="done">{chosen.done}</option>}
              {chosen && <option value="pending">{chosen.pending}</option>}
            </Select>
          </Field>
          {state === "done" && (
            <>
              <Field label="Date on the portal" htmlFor="declared-on" size="sm">
                <DateInput id="declared-on" value={doneOn} onChange={setDoneOn} max={toLocalISO(istToday())}
                  onStateChange={dates.watch("done", "Date on the portal", { afterMax: true })}
                  className="w-full border border-ps-border rounded-lg px-2.5 py-1.5 text-xs" />
              </Field>
              {chosen?.takes_return_file_id && (
                <Field label="Return File ID (optional)" htmlFor="declared-file" size="sm">
                  <Input value={fileId} onChange={(e) => setFileId(e.target.value)} size="sm" />
                </Field>
              )}
              <Field label="TRRN (optional)" htmlFor="declared-trrn" size="sm">
                <Input value={trrn} onChange={(e) => setTrrn(e.target.value)} size="sm" />
              </Field>
            </>
          )}
          <div className="sm:col-span-3 flex items-center justify-between gap-3">
            <p className="text-2xs text-ps-label">This records what you say happened. Nothing is sent to EPFO.</p>
            <Button variant="plain" size="none" onClick={declare} disabled={saving}
              className="px-2.5 py-1.5 text-xs bg-brand-dark text-white rounded-lg hover:bg-brand disabled:opacity-50">
              {saving ? "Saving…" : "Declare"}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
