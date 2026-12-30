"use client";

/**
 * LossAssessmentModal — the loss as assessed, and the order that assessed it (POST-A-367; Form 3CD clause 32(a), column 7: "Amounts as
 * assessed (give reference to relevant order)").
 *
 * The amount and the order are asked together because the column quotes them together, and the server refuses one without the other in
 * its own words; a REASON is required and kept in the audit log with what the record held. Clearing an assessment recorded against the
 * wrong loss is the second button. The dialog says before the click that an assessment changes nothing a computation offers: what a year
 * may set off is still the loss as returned less earlier years' uses, so a reduced loss is corrected on the loss itself.
 *
 * It holds no rule: the amount goes through the one rupee parser and every refusal is the server's. Nothing is filed.
 * CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
 */
import { useState } from "react";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Field, Input, Textarea } from "@/components/ui/field";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { returnYearText } from "@/lib/income-tax/assessmentYear";
import { formatWhole } from "@/lib/money/format";
import { toast } from "@/components/ui/use-toast";
import type { Body } from "@/lib/api/contract";

/** The longest order reference the server keeps (migration 856). */
const MAX_ORDER_CHARS = 200;

export function LossAssessmentModal({
  lossName,
  held,
  busy,
  error,
  onSave,
  onClose,
}: {
  lossName: string;
  /** The assessment on record, if any: it fills the boxes and offers the Clear button. */
  held: { amountPaise: number; order: string } | null;
  busy: boolean;
  /** The server's sentence when the last attempt was refused. */
  error?: string | null;
  /** Return the request's promise: it is what lets the button ignore a second click made in the same moment. `null`s clear it. */
  onSave: (amountPaise: number | null, order: string | null, reason: string) => unknown;
  onClose: () => void;
}) {
  const [amount, setAmount] = useState(held ? rupeeInputFromPaise(held.amountPaise) : "");
  const [order, setOrder] = useState(held?.order ?? "");
  const [reason, setReason] = useState("");
  const why = reason.trim();
  const ref = order.trim();
  const paise = paiseFromRupeeInput(amount);
  const amountProblem =
    amount.trim() === "" ? null
    : paise === null || paise < 0 ? "Enter the amount in rupees, for example 800000 or 800000.50 (commas only where an amount is usually grouped, as in 8,00,000)."
    : null;
  const orderProblem = ref.length > MAX_ORDER_CHARS ? `Keep the order reference to ${MAX_ORDER_CHARS} characters.` : null;
  const ready = paise !== null && paise >= 0 && ref !== "" && !orderProblem && why !== "";

  return (
    <Modal
      title={held ? "Change the assessment of this loss" : "Record the assessment of this loss"}
      onClose={() => { if (!busy) onClose(); }}
      maxWidthClass="max-w-md"
      note={lossName}
    >
      <div className="space-y-3">
        <p className="text-xs text-ps-body">
          Form 3CD clause 32(a) shows each loss as returned and as assessed, with the order that assessed it. Record the amount the
          assessment (or an appellate order) allowed and that order. This changes nothing a computation offers: what a year may set off is
          still the loss as returned less what earlier years used. Your reason is kept in the audit log.
        </p>
        <Field label="Amount of the loss as assessed (₹)" error={amountProblem ?? undefined}>
          <Input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="800000" autoComplete="off" />
        </Field>
        <Field label="Order that assessed it" hint="Its section, number and date, for example: s.143(3) order dated 12-03-2026, DIN …"
          error={orderProblem ?? undefined}>
          <Input value={order} onChange={(e) => setOrder(e.target.value)} autoComplete="off" />
        </Field>
        <Field label="Why is this being recorded?" hint="Kept in the audit log.">
          <Textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={3}
            placeholder="For example: the assessment order has been received" />
        </Field>

        {error && (
          <p role="alert" className="text-xs text-state-problem bg-state-problem-surface rounded px-2 py-1.5">
            {error}
          </p>
        )}

        <div className="flex flex-wrap justify-end gap-2 pt-1">
          <button disabled={busy} type="button" onClick={onClose} className="text-xs px-3 py-1.5 border border-ps-border rounded-md hover:bg-ps-muted bg-white">
            Cancel
          </button>
          {held && (
            <Button type="button" variant="plain" size="none" onClick={() => onSave(null, null, why)} disabled={busy || why === ""}
              className="text-xs px-3 py-1.5 border border-state-problem-border text-state-problem rounded-md hover:bg-state-problem-surface disabled:opacity-50">
              Clear the assessment
            </Button>
          )}
          {/* The shared button holds a synchronous guard from the click until the promise settles, so a second click in the same moment is
              ignored. */}
          <Button type="button" variant="plain" size="none" onClick={() => onSave(paise ?? 0, ref, why)} disabled={busy || !ready}
            className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded-md hover:bg-gold-hover disabled:opacity-50">
            {busy ? "Saving…" : "Record"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

/** The loss fields the line and the dialog read. */
export interface AssessedLoss {
  id: string;
  loss_type: string;
  assessment_year: string;
  assessed_amount_paise?: number | null;
  assessment_order_reference?: string | null;
}

type Envelope = { success?: boolean; data?: { message?: string } | null; error?: string | null };

/**
 * The line under a loss that states its assessment, and the control that records it: kept out of the computation screen so that file
 * does not grow. `apiFetch` is the screen's own (it normalises a refusal's sentence); `onSaved` reads the losses again, so the screen never
 * works out what the record now holds.
 */
export function LossAssessment({ loss, canEdit, apiFetch, onSaved }: {
  loss: AssessedLoss;
  canEdit: boolean;
  apiFetch: (path: string, opts?: RequestInit) => Promise<Envelope>;
  onSaved: () => unknown;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const held = loss.assessed_amount_paise != null && loss.assessment_order_reference
    ? { amountPaise: loss.assessed_amount_paise, order: loss.assessment_order_reference } : null;

  async function save(amountPaise: number | null, order: string | null, reason: string) {
    setBusy(true);
    setError(null);
    try {
      const res = await apiFetch(`/api/itr/bf-losses/${encodeURIComponent(loss.id)}/assessment`, {
        method: "POST", body: JSON.stringify({ assessed_amount_paise: amountPaise, assessment_order_reference: order, reason } satisfies Body<"POST /api/itr/bf-losses/{loss_id}/assessment">),
      });
      if (!res?.success) {
        setError(res?.error ?? "The assessment was not recorded.");
        return;
      }
      setOpen(false);
      toast({ title: res.data?.message ?? "The assessment was recorded." });
      await onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The assessment was not recorded.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div data-loss-assessment>
      <p className={`text-3xs ${held ? "text-ps-label" : "text-ps-hint"}`}>
        {held ? `Assessed at ${formatWhole(held.amountPaise)} by ${held.order}` : "Assessment: not recorded"}
      </p>
      {canEdit && (
        <Button type="button" variant="plain" size="none" onClick={() => { setError(null); setOpen(true); }}
          className="text-3xs text-brand-dark underline mt-1">
          {held ? "Change the assessment" : "Record the assessment"}
        </Button>
      )}
      {open && (
        <LossAssessmentModal lossName={`${loss.loss_type.replace(/_/g, " ")} loss, ${returnYearText(loss.assessment_year)}`} held={held} busy={busy}
          error={error} onSave={save} onClose={() => { if (!busy) { setOpen(false); setError(null); } }} />
      )}
    </div>
  );
}
