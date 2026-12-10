"use client";

/**
 * RetractChallanModal — the one prompt for taking a TDS challan recorded in error out of the register (POST-A-362).
 *
 * It asks for a REASON and nothing else. The server requires one, keeps it with the whole challan in the audit log BEFORE the row
 * goes, and refuses in a sentence when it cannot (no reason, a reason past its limit, a locked year, a row somebody else has
 * already retracted): that sentence is shown as written, and this component decides nothing. To correct a challan, retract it and
 * record it again; there is no edit.
 *
 * The screen says what retracting does to the compliance calendar, because it is the part a person does not expect: a monthly
 * deposit that was closed on this challan is reopened when the person may approve Compliance (the server records which challans
 * closed a month and does the reopening), and is only named when they may not, or when the month was closed before the server
 * recorded that. The answer says which, in the server's own sentences.
 *
 * Nothing is filed or un-filed at any portal by this: it corrects the practice's own register. CA REVIEW REQUIRED — DO NOT
 * AUTO-SUBMIT.
 */
import { useState } from "react";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";

export function RetractChallanModal({
  intro,
  busy,
  error,
  onConfirm,
  onClose,
}: {
  /** One sentence above the field: which challan this is about (its serial number, date and amount). */
  intro?: string;
  busy: boolean;
  /** The server's sentence when the last attempt was refused. */
  error?: string | null;
  /** Returns the request's promise, which is what lets the confirm button ignore a second click made in the same moment. */
  onConfirm: (reason: string) => unknown;
  onClose: () => void;
}) {
  const [reason, setReason] = useState("");
  const trimmed = reason.trim();

  return (
    <Modal title="Retract this challan" onClose={() => { if (!busy) (onClose)(); }} maxWidthClass="max-w-md" note={intro}>
      <div className="space-y-3">
        <p className="text-xs text-ps-body">
          This takes the challan out of the register: it no longer counts toward what has been deposited, the deposit worksheet or
          the quarter&apos;s statement. The challan and your reason are kept in the audit log. A monthly deposit on the compliance
          calendar that was closed on this challan is reopened if your access includes approving Compliance; otherwise the answer
          names it and someone who may approve Compliance can reopen it. A month closed before the product recorded which challan closed it is
          named and left as it is.
        </p>
        <div>
          <label htmlFor="retract-challan-reason" className="text-xs font-medium text-ps-body block mb-1">
            Why is it being retracted?
          </label>
          <textarea
            id="retract-challan-reason"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={3}
            placeholder="For example: keyed against the wrong quarter"
            className="w-full px-3 py-1.5 text-sm border border-state-working-border rounded-md focus:outline-none focus:ring-2 focus:ring-brand bg-white"
          />
          <p className="text-3xs text-ps-hint mt-1">Kept with the challan in the audit log.</p>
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
          {/* The shared button: it holds a synchronous guard from the click until the promise settles, so a second click in the same
              moment is ignored (a `busy` flag lags the click by a render and lets both through). */}
          <Button
            type="button"
            variant="plain"
            size="none"
            onClick={() => onConfirm(trimmed)}
            disabled={busy || trimmed === ""}
            className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded-md hover:bg-gold-hover disabled:opacity-50"
          >
            {busy ? "Retracting…" : "Retract challan"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
