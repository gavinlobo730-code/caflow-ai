"use client";

/**
 * ObligationRequiredModal — the one prompt for recording that an obligation is NOT REQUIRED of the client, or taking that back
 * (POST-A-267, item 4), shared by /deadlines and a client's Compliance tab.
 *
 * It asks for a REASON and nothing else: whether a client owes an instalment is the CA's statement (a §44AD or §44ADA assessee
 * pays the whole of its advance tax by 15 March), the product holds no threshold and decides nothing, and the server keeps the
 * reason on the obligation and in the audit log. Which obligations may be recorded so is the server's knowledge
 * (`not_requirable_types`), so this is only shown for those. Nothing is filed anywhere by this. CA REVIEW REQUIRED — DO NOT
 * AUTO-SUBMIT.
 */
import { useState } from "react";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";

/** The two monthly TDS deposits, which the door takes only for a month in which no tax was deducted (POST-A-674): their prompt says
 *  so in those words. Which obligations the door takes at all is still the server's (`not_requirable_types`); this only picks the
 *  wording, and the server refuses a month whose books hold tax whatever the screen says. */
export const NO_TAX_DEDUCTED_TYPES: readonly string[] = ["TDS_SALARY_DEPOSIT", "TDS_NON_SALARY_DEPOSIT"];

/** The quarterly TDS statements, which the door takes only for a quarter in which no tax was deducted (POST-A-673): the same prompt,
 *  said of a quarter. Why such a quarter owes no statement is the server's sentence, which its answer carries. */
export const NO_TAX_DEDUCTED_STATEMENT_TYPES: readonly string[] = ["TDS24Q", "TDS26Q", "TDS27Q"];

/** Said beside every "no tax deducted" record; the server's reply says the same (`tds_month_books.WHAT_IT_DOES_NOT_SAY`). */
export const NO_TAX_CAUTION = "This records that nothing was deducted. It does not say whether anything should have been.";

export function ObligationRequiredModal({
  required,
  intro,
  obligationType,
  booksSentence,
  maxReasonChars,
  busy,
  error,
  onConfirm,
  onClose,
}: {
  /** False: record it as not required. True: take a "not required" record back. */
  required: boolean;
  /** One sentence above the field: which obligation this is about. */
  intro?: string;
  /** The obligation's type, which chooses the wording for a monthly TDS deposit. */
  obligationType?: string;
  /** What the books hold for the month, in the server's words (`GET /api/compliance/tds-month-books`), where the screen read it. */
  booksSentence?: string;
  maxReasonChars: number;
  busy: boolean;
  /** The server's sentence when the last attempt was refused. */
  error?: string | null;
  /** Returns the request's promise, which is what lets the confirm button ignore a second click made in the same moment. */
  onConfirm: (reason: string) => unknown;
  onClose: () => void;
}) {
  const quarter = !required && NO_TAX_DEDUCTED_STATEMENT_TYPES.includes(obligationType ?? "");
  const noTax = quarter || (!required && NO_TAX_DEDUCTED_TYPES.includes(obligationType ?? ""));
  const period = quarter ? "quarter" : "month";
  const [reason, setReason] = useState(noTax ? `No tax was deducted in this ${period}.` : "");
  const trimmed = reason.trim();
  const verb = required ? "Required again" : noTax ? "Confirm: no tax was deducted" : "Not required";

  return (
    <Modal title={required ? "Mark this obligation required again"
      : noTax ? `Confirm that no tax was deducted this ${period}` : "Record this obligation as not required"}
      onClose={() => { if (!busy) (onClose)(); }} maxWidthClass="max-w-md" note={intro}>
      <div className="space-y-3">
        {noTax && booksSentence && (
          <p className="text-xs text-ps-ink bg-ps-muted rounded px-2 py-1.5">What the books hold: {booksSentence}</p>
        )}
        <p className="text-xs text-ps-body">
          {required
            ? "The obligation goes back to Not Started, and its due date says again whether it is late."
            : quarter
              ? "A quarter in which no tax was deducted owes no statement on the texts the server quotes when it records this. The "
                + "quarter stays on the calendar but stops counting as open or late anywhere, and nothing is recorded as filed. The "
                + "server checks the books for the quarter first and refuses one in which they hold tax."
            : noTax
              ? "A month in which no tax was deducted has nothing to deposit. The month stays on the calendar but stops counting as "
                + "open or late anywhere, and no payment is recorded. The server checks the books first and refuses a month in which "
                + "they hold tax."
              : "The obligation stays on the calendar but stops counting as open or late anywhere. It is not recorded as filed, and no "
                + "payment is recorded. The reason is your statement of why this client does not owe it."}
        </p>
        {noTax && <p className="text-xs font-medium text-ps-ink">{NO_TAX_CAUTION}</p>}
        <div>
          <label htmlFor="obligation-required-reason" className="text-xs font-medium text-ps-body block mb-1">
            {required ? "Why is it required after all?" : noTax ? "Your statement" : "Why is it not required of this client?"}
          </label>
          <textarea
            id="obligation-required-reason"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            maxLength={maxReasonChars}
            rows={3}
            placeholder={required ? "For example: not presumptive this year"
              : noTax ? `For example: no tax was deducted in this ${period}` : "For example: presumptive under section 44AD"}
            className="w-full px-3 py-1.5 text-sm border border-state-working-border rounded-md focus:outline-none focus:ring-2 focus:ring-brand bg-white"
          />
          <p className="text-3xs text-ps-hint mt-1">Kept on the obligation and in the audit log. Up to {maxReasonChars} characters.</p>
        </div>

        {error && (
          <p role="alert" className="text-xs text-state-problem bg-state-problem-surface rounded px-2 py-1.5">
            {error}
          </p>
        )}

        <div className="flex justify-end gap-2 pt-1">
          <button disabled={busy}
            type="button"
            onClick={onClose}
            className="text-xs px-3 py-1.5 border border-ps-border rounded-md hover:bg-ps-muted bg-white"
          >
            Cancel
          </button>
          <Button
            type="button"
            variant="plain"
            size="none"
            onClick={() => onConfirm(trimmed)}
            disabled={busy || trimmed === ""}
            className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded-md hover:bg-gold-hover disabled:opacity-50"
          >
            {busy ? "Saving…" : verb}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
