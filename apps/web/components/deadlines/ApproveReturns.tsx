"use client";

/**
 * ApproveReturns — look at one prepared return and approve it, then the next (POST-B-328).
 *
 * ONE RETURN, ONE CLICK. The dialog walks through the returns that are ready, and each is approved by its own press with its own figures on the screen; there is no button that
 * approves the rest. A return with something to look at is never in the walk: it is approved from the client's own page, where each point is shown.
 * Approving files nothing. CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT.
 */
import { useState } from "react";
import Link from "next/link";
import { approveOne, clientPageOf, type DeskKind, type DeskRow } from "@/lib/api/returnsDesk";
import { failureSentence } from "@/lib/api/failureSentence";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import { Modal } from "@/components/ui/modal";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";

export function ApproveReturns({ kind, queue, figureLabels, onClose }: {
  kind: DeskKind;
  /** The returns that are ready, the one that was clicked first. */
  queue: DeskRow[];
  figureLabels: string[];
  onClose: () => void;
}) {
  const [at, setAt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [approved, setApproved] = useState(0);
  const row = queue[at];

  function next() {
    setError(null);
    if (at + 1 < queue.length) setAt(at + 1); else onClose();
  }

  async function approve() {
    setBusy(true); setError(null);
    try {
      await approveOne(kind, row);
      setApproved(approved + 1);
      next();
    } catch (e) {
      setError(failureSentence(e, "This return was not approved.", "write"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={`Approve ${row.form_label}`} maxWidthClass="max-w-md" onClose={() => { if (!busy) onClose(); }}
      note={queue.length > 1 ? `Return ${at + 1} of ${queue.length}${approved ? `, ${approved} approved` : ""}` : undefined}>
      <div className="space-y-3">
        <div>
          <p className="text-sm font-semibold text-ps-ink">{row.client_name}</p>
          <p className="text-xs text-ps-label">{[row.gstin, row.period_label, row.due_date ? `due ${formatDate(row.due_date)}` : null].filter(Boolean).join(" · ")}</p>
        </div>
        <dl className="divide-y divide-ps-border rounded-md border border-ps-border">
          {figureLabels.map((label, i) => (
            <div key={label} className="flex items-baseline justify-between px-3 py-2">
              <dt className="text-xs text-ps-label">{label}</dt>
              <dd className="text-sm font-semibold tabular-nums text-ps-ink">{row.figures[i] == null ? "Not known" : formatPaise(row.figures[i] as number)}</dd>
            </div>
          ))}
          {row.deductees != null && (
            <div className="flex items-baseline justify-between px-3 py-2">
              <dt className="text-xs text-ps-label">People on the statement</dt>
              <dd className="text-sm font-semibold tabular-nums text-ps-ink">{row.deductees}</dd>
            </div>
          )}
        </dl>
        <p className="text-xs text-ps-body">
          Approving says you have checked this return. It files nothing. To see every figure, <Link href={clientPageOf(kind, row)} className="text-link hover:underline">open the return</Link>.
        </p>
        {error && <Callout tone="problem">{error}</Callout>}
        <div className="flex flex-wrap justify-end gap-2 pt-1">
          {queue.length > 1 && (
            <Button type="button" variant="outline" size="sm" disabled={busy} onClick={next} className="mr-auto">
              {at + 1 < queue.length ? "Skip this one" : "Leave this one"}
            </Button>
          )}
          <Button type="button" variant="outline" size="sm" disabled={busy} onClick={onClose}>Close</Button>
          <Button type="button" size="sm" disabled={busy} onClick={approve}>{busy ? "Approving…" : "Approve this return"}</Button>
        </div>
      </div>
    </Modal>
  );
}
