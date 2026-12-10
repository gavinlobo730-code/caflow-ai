"use client";

/**
 * MarkFiledModal — the one prompt for recording that an obligation was filed,
 * shared by /deadlines (single row and bulk), a client's Compliance tab and
 * Practice → Compliance.
 *
 * It asks for the DATE the return was filed on the portal. For a GSTR-1 or GSTR-3B
 * the server REQUIRES that date and, with it, records the filing so the period
 * locks; the lock message later quotes it to whoever tries to post into the
 * period, so it is something the CA states rather than something the software
 * stamps. THE BOX STARTS EMPTY: it used to be prefilled with today as "the
 * commonest answer", but a filing is often recorded days after the portal, so a date offered from the clock was the wrong date for whoever
 * pressed Confirm without reading it (PRE-A-015, the thirteenth slice). A day
 * after today is refused at the box (`notAfter`, so a short form is read in the
 * past) and the button waits for a date. The ARN is optional throughout. Which
 * returns lock is the server's knowledge, not this component's: it says what the
 * server will do in general terms and the answer that comes back says what it
 * did (lib/compliance/filingOutcome).
 *
 * Nothing is filed anywhere by this: it records what the CA has already done on
 * the portal. CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
 */
import { useState } from "react";
import { Modal } from "@/components/ui/modal";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { todayIstISO } from "@/lib/dates/format";

export interface MarkFiledValues { filedDate: string; arn: string }

export function MarkFiledModal({
  title = "Mark as Filed",
  intro,
  showArn = true,
  initialArn = "",
  busy,
  error,
  onConfirm,
  onClose,
}: {
  title?: string;
  /** One sentence above the fields — which obligation(s) this is about. */
  intro?: string;
  /** Bulk marking collects no per-row ARN. */
  showArn?: boolean;
  /** An ARN already on the row, so re-opening does not lose it. */
  initialArn?: string;
  busy: boolean;
  /** The server's sentence when the last attempt was refused. */
  error?: string | null;
  onConfirm: (v: MarkFiledValues) => void;
  onClose: () => void;
}) {
  const [filedDate, setFiledDate] = useState("");
  const [arn, setArn] = useState(initialArn);
  // The filing date locks a period, so text that is not a date must not read as
  // "no date" and quietly leave the button to the server (frontend_ux-19).
  const dates = useDateProblems();

  return (
    // Escape, a click on the backdrop and the header's X all reach Modal's onClose: none of them closes the prompt over filings still out (POST-A-395).
    <Modal title={title} onClose={() => { if (!busy) onClose(); }} maxWidthClass="max-w-md"
      note={intro}>
      <div className="space-y-3">
        <div>
          <label htmlFor="mark-filed-date" className="text-xs font-medium text-ps-body block mb-1">
            Filed on
          </label>
          <DateInput
            id="mark-filed-date"
            value={filedDate}
            notAfter={todayIstISO()}
            onChange={setFiledDate}
            onStateChange={dates.watch("filedDate", "Filed on", { afterMax: true })}
            className="w-full px-3 py-1.5 text-sm border border-state-working-border rounded-md focus:outline-none focus:ring-2 focus:ring-brand bg-white"
          />
          <p className="text-3xs text-ps-hint mt-1">
            The date it was filed on the portal. Recording a GSTR-1 or GSTR-3B as filed
            also stops new invoices, bills, credit and debit notes and journals being
            dated in that period, and the lock quotes this date.
          </p>
        </div>

        {showArn && (
          <div>
            <label htmlFor="mark-filed-arn" className="text-xs font-medium text-ps-body block mb-1">
              ARN / acknowledgement number
            </label>
            <input
              id="mark-filed-arn"
              value={arn}
              onChange={(e) => setArn(e.target.value)}
              placeholder="Optional"
              className="w-full px-3 py-1.5 text-sm border border-state-working-border rounded-md focus:outline-none focus:ring-2 focus:ring-brand bg-white"
            />
          </div>
        )}

        {error && (
          <p role="alert" className="text-xs text-state-problem bg-state-problem-surface rounded px-2 py-1.5">
            {error}
          </p>
        )}

        <div className="flex justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={onClose}
            disabled={busy}
            className="text-xs px-3 py-1.5 border border-ps-border rounded-md hover:bg-ps-muted bg-white disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => onConfirm({ filedDate, arn: arn.trim() })}
            disabled={busy || !filedDate || !!dates.first}
            className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded-md hover:bg-gold-hover disabled:opacity-50"
          >
            {busy ? "Saving…" : "Confirm Filed"}
          </button>
        </div>
      </div>
    </Modal>
  );
}
