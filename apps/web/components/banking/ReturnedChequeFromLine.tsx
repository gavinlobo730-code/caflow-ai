"use client";

/**
 * "This line is a returned cheque" (POST-B-234).
 *
 * The bank shows the cheque going in on one day and coming back on another, so its return is a statement line of its own. The server lists the
 * cheques the line could be the return of (the same amount, the other direction, on or before the line's day) and the CA says which. The
 * receipt or payment is then undone on the line's day, what it settled is owed again, and this line is in the books against the entry that undid it.
 * Nothing is chosen for them, and an empty list says what was looked for.
 */
import { useState } from "react";
import { api, type ReturnedChequeCandidate, type ReturnedChequeCandidates } from "@/lib/api";
import { arrayOrEmpty, objectWithLists } from "@/lib/api/shape";
import { failureSentence } from "@/lib/api/failureSentence";
import { formatDate } from "@/lib/dates/format";
import { Button } from "@/components/ui/button";

const KIND: Record<ReturnedChequeCandidate["kind"], string> = { receipt: "Receipt", payment: "Payment", bank_line: "Bank line" };

export function ReturnedChequeFromLine({ txnId, disabled, onDone }: { txnId: string; disabled: boolean; onDone: (what: string) => void }) {
  const [found, setFound] = useState<ReturnedChequeCandidates | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function look() {
    setBusy(true);
    setError(null);
    try {
      const res = await api.banking.returnedChequeCandidates(txnId);
      if (!res.success || !res.data) throw new Error(res.error || "The cheques could not be read.");
      setFound(objectWithLists<ReturnedChequeCandidates>(res.data, "cheques"));
    } catch (e) {
      setError(failureSentence(e, "The cheques could not be read.", "read"));
    } finally {
      setBusy(false);
    }
  }

  async function record(c: ReturnedChequeCandidate) {
    setBusy(true);
    setError(null);
    try {
      const res = await api.banking.recordReturnedCheque(txnId, { kind: c.kind, document_id: c.id, reason: reason.trim() || null });
      if (!res.success) throw new Error(res.error || "The return was not recorded.");
      onDone(`${KIND[c.kind]}${c.no ? ` ${c.no}` : ""} recorded as returned`);
    } catch (e) {
      setError(failureSentence(e, "The return was not recorded."));
    } finally {
      setBusy(false);
    }
  }

  const cheques = arrayOrEmpty<ReturnedChequeCandidate>(found?.cheques);
  return (
    <section className="space-y-1.5">
      {!found ? (
        <Button variant="plain" size="none" onClick={look} disabled={disabled || busy}
          className="text-2xs text-link hover:text-link-hover hover:underline disabled:opacity-50">
          {busy ? "Looking…" : "This line is a returned cheque"}
        </Button>
      ) : (
        <>
          <p className="text-2xs font-medium text-ps-label">Which cheque came back on {formatDate(found.returned_on)}?</p>
          {cheques.length === 0 ? (
            <p className="text-2xs text-ps-hint">
              No cheque {found.direction} for this amount in the {found.window_days} days before it still stands. Check the amount, or whether it was recorded
              as cash or UPI.
            </p>
          ) : (
            <>
              <label className="block text-2xs text-ps-label">
                Why the bank returned it (optional)
                <input value={reason} maxLength={200} disabled={busy} onChange={(e) => setReason(e.target.value)} placeholder="Funds insufficient"
                  className="mt-0.5 block w-full rounded-lg border border-ps-border px-2 py-1.5 text-xs" />
              </label>
              <ul className="divide-y divide-ps-border overflow-hidden rounded-lg border border-ps-border">
                {cheques.map((c) => (
                  <li key={`${c.kind}-${c.id}`} className="flex items-center gap-2 px-3 py-1.5">
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-xs text-ps-body">{KIND[c.kind]} {c.no ?? ""}{c.party ? ` · ${c.party}` : ""}</p>
                      <p className="text-3xs text-ps-hint">{formatDate(c.date)}{c.reference_no ? ` · ${c.reference_no}` : ""}</p>
                    </div>
                    <Button variant="plain" size="none" onClick={() => record(c)} disabled={busy}
                      className="shrink-0 rounded-lg border border-state-problem-border px-2.5 py-1 text-2xs text-state-problem hover:bg-state-problem-hover disabled:opacity-50">
                      This one was returned
                    </Button>
                  </li>
                ))}
              </ul>
              <p className="text-3xs text-ps-hint">What it settled is owed again, and any TDS recorded with it is taken back. The bank&apos;s charge, if any, is a line of its own on the statement.</p>
            </>
          )}
        </>
      )}
      {error && <p role="alert" className="text-2xs text-state-problem">{error}</p>}
    </section>
  );
}
