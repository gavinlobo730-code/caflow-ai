"use client";

/**
 * "Cheque returned" on a receipt or a supplier payment (POST-B-234), for a client whose statement is not in the product or has not come yet.
 *
 * The CA gives the day the bank returned it. The server reverses the receipt or payment on that day, owes again what it settled, and keeps the day
 * and the reason on the record. The bank's charge is offered here only for somebody who will not import the statement: imported, it is a line
 * of its own and would be booked twice.
 */
import { useState } from "react";
import { api } from "@/lib/api";
import { failureSentence } from "@/lib/api/failureSentence";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { formatPaise } from "@/lib/money/format";
import { todayIstISO } from "@/lib/dates/format";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Input } from "@/components/ui/field";
import { Modal } from "@/components/ui/modal";

export interface ReturnableDocument { id: string; no: string; date: string; amountPaise: number; tdsPaise: number }

/** The ways of paying the bank can return: a cheque, and "bank", which does not say. The server decides; this only keeps the action off a cash row. */
export const mayBeReturned = (mode: string | null | undefined): boolean => mode === "cheque" || mode === "bank";

export function ChequeReturnedModal({ kind, doc, onClose, onDone }: {
  kind: "receipt" | "payment";
  doc: ReturnableDocument;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const [day, setDay] = useState("");
  const [reason, setReason] = useState("");
  const [charge, setCharge] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dates = useDateProblems();
  const settled = kind === "receipt" ? "invoices" : "bills";

  async function save() {
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!day) { setError("Give the day the bank returned it."); return; }
    const chargePaise = charge.trim() === "" ? 0 : paiseFromRupeeInput(charge);
    if (chargePaise === null || chargePaise < 0) { setError("The bank's charge is not a rupee amount."); return; }
    setSaving(true);
    setError(null);
    try {
      const res = await api.banking.chequeReturned(kind, doc.id, { returned_on: day, reason: reason.trim() || null, charge_paise: chargePaise });
      if (!res.success || !res.data) throw new Error(res.error || "The return was not recorded.");
      onDone(`${doc.no} recorded as a returned cheque. What it settled is owed again.${res.data.charge_note ? ` ${res.data.charge_note}` : ""}`);
    } catch (e) {
      setError(failureSentence(e, "The return was not recorded."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal title="Cheque returned" note={`${doc.no} · ${formatPaise(doc.amountPaise)}`} maxWidthClass="max-w-md"
      onClose={() => { if (!saving) onClose(); }}
      footer={
        <>
          <button type="button" onClick={onClose} disabled={saving} className="rounded-lg border border-ps-border px-3 py-1.5 text-xs text-ps-label hover:bg-ps-bg">Cancel</button>
          <Button size="sm" onClick={save} disabled={saving}>{saving ? "Recording…" : "Record the return"}</Button>
        </>
      }>
      <div className="space-y-3">
        <p className="text-xs text-ps-label">
          The {kind} is reversed on that day and the {settled} it settled are owed again.
          {doc.tdsPaise > 0 ? ` The TDS of ${formatPaise(doc.tdsPaise)} recorded with it is taken back too.` : ""} It stays on record as returned. This cannot be undone.
        </p>
        <label className="block text-2xs text-ps-label">
          Day the bank returned it
          <DateInput id="cheque-returned-on" value={day} onChange={setDay} min={doc.date} max={todayIstISO()}
            onStateChange={dates.watch("returnedOn", "Day the bank returned it")} size="sm" className="mt-0.5 block" />
        </label>
        <label className="block text-2xs text-ps-label">
          Why (optional)
          <Input value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} placeholder="Funds insufficient" size="sm" className="mt-0.5 block" />
        </label>
        <label className="block text-2xs text-ps-label">
          Bank&apos;s charge (₹, optional)
          <Input inputMode="decimal" value={charge} onChange={(e) => setCharge(e.target.value)} size="sm" className="mt-0.5 block tabular-nums" />
          <span className="mt-1 block text-3xs text-ps-hint">
            Leave it empty if you will import this bank&apos;s statement: the charge is a line on it, and would be booked twice. No GST credit is taken here.
          </span>
        </label>
        {error && <p role="alert" className="text-2xs text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}
