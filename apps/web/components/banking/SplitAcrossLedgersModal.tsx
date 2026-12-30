"use client";

/**
 * Allocate ONE bank line across several GL accounts (Tier 1.2).
 *
 * WHY IT EXISTS
 *   One debit on a statement is often several things: a ₹47,200 payment to a
 *   landlord is ₹40,000 of rent, ₹5,000 of maintenance and ₹2,200 of parking.
 *   The backend has been able to record that since migration 256 — the table,
 *   an atomic replace RPC, domain validation, a service, both endpoints and a
 *   frontend client method — and nothing in the UI ever called it. There were
 *   zero call sites. This is the screen for it.
 *
 *   The button that said "Split across several" opened a different thing: the
 *   settlement modal, which splits a line across INVOICES or BILLS. Both are
 *   real and both are needed, so the two now sit behind one button with a mode
 *   switch at the top rather than two similarly-named controls.
 *
 * THE ONE INVARIANT, ON SCREEN
 *   The legs must sum EXACTLY to what the bank moved. There is no rounding plug
 *   and no auto-balancing — domain/banking/splits refuses anything else, and
 *   the RPC refuses it again inside the transaction. So the figure this modal
 *   keeps in front of the reader is what is still UNALLOCATED, counting down to
 *   zero, rather than a validation message that appears once they press Save.
 *
 *   Save is disabled until it reaches zero. The server is still the authority —
 *   its refusals are shown verbatim, because they name the shortfall in rupees.
 *
 * RUPEES IN, PAISE OUT
 *   The reader types rupees; every amount crosses the wire as integer paise,
 *   and the running total is computed in paise. Nothing here adds floats.
 */

import * as React from "react";
import { Plus, Trash2 } from "lucide-react";
import { AccountLookup, type AccountLike } from "@/components/lookups/AccountLookup";
import { formatPaise } from "@/lib/services/formatting";
import { rupeeInputFromPaise } from "@/lib/money/rupeeInput";
import { api, type BankSplitPart } from "@/lib/api";
import { BankLineGstFacts } from "@/components/banking/BankLineGstFacts";
import { GST_RATE_OPTIONS } from "@/components/banking/shared";
import { Modal } from "@/components/ui/modal";
import {
  NO_PART_GST, partGstBody, partGstOf, rupeesToPaise, filledLegs, unallocatedPaise, splitBlock, takeTheRestPaise,
  type SplitLeg, type SplitBlock,
} from "@/lib/banking/splitLegs";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/field";
import { LineCostCentre, type CentresRead } from "@/components/journal/LineCostCentre";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";

interface SplitsResponse {
  splits?: BankSplitPart[];
  editable?: boolean;
}

/** The words for a reason. The DECISION is splitBlock's, so the disabled Save
 *  button and the sentence explaining it can never disagree — this only says
 *  it out loud, and is the only place that needs a rupee formatter. */
function reasonText(b: SplitBlock): string {
  switch (b.code) {
    case "no-amount":    return "This line has no amount to split.";
    case "too-few":      return "A split needs at least two ledgers.";
    case "no-ledger":    return "Every line needs a ledger.";
    case "unreadable":   return "One line's amount isn't a rupee figure — enter it like 47200 or 47200.50.";
    case "non-positive": return "Every line needs a positive amount — they all move the same way as the bank line.";
    case "short":        return `${formatPaise(b.paise)} still unallocated.`;
    case "over":         return `${formatPaise(b.paise)} more than the bank moved.`;
  }
}

const carriesGst = (l: SplitLeg): boolean => (l.gst?.rateBps ?? "") !== "" && l.gst?.rateBps !== "0";

const blankLeg = (n: number): SplitLeg => ({ key: `leg-${n}`, account_id: "", amount: "", narration: "" });

export function SplitAcrossLedgersModal({
  txnId, description, amountPaise, isCredit, accounts, centres, onClose, onDone, modeSwitch,
}: {
  txnId: string;
  description: string;
  amountPaise: number;
  isCredit: boolean;
  accounts: AccountLike[];
  centres: CentresRead;
  onClose: () => void;
  onDone: () => void;
  /** The across-ledgers / across-invoices switch, owned by the caller so both
   *  modals show the same one. */
  modeSwitch?: React.ReactNode;
}) {
  const [legs, setLegs] = React.useState<SplitLeg[]>([blankLeg(1), blankLeg(2)]);
  const [seq, setSeq] = React.useState(3);
  const [loading, setLoading] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [editable, setEditable] = React.useState(true);
  const [wasSplit, setWasSplit] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  // Load whatever allocation the line already has, so re-opening it EDITS
  // rather than starting again. Replacing a split silently is the failure this
  // avoids — the endpoint is a PUT over the whole set.
  React.useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const res = (await api.banking.splits.get(txnId)) as { data?: SplitsResponse };
        if (!alive) return;
        const existing = res?.data?.splits ?? [];
        if (existing.length > 0) {
          setWasSplit(true);
          setLegs(existing.map((s, i) => ({
            key: `leg-${i + 1}`,
            account_id: s.account_id,
            amount: rupeeInputFromPaise(s.amount_paise),
            narration: s.narration ?? "",
            gst: partGstOf(s),
            costCentreId: s.cost_centre_id ?? undefined,
          })));
          setSeq(existing.length + 1);
        }
        if (res?.data?.editable === false) setEditable(false);
      } catch (e) {
        if (alive) setError(e instanceof Error ? e.message : "Could not read the current split.");
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => { alive = false; };
  }, [txnId]);

  const filled = filledLegs(legs);
  const left = unallocatedPaise(filled, amountPaise);
  const block = splitBlock(legs, amountPaise);
  const blocked = block ? reasonText(block) : null;

  const update = (key: string, patch: Partial<SplitLeg>) =>
    setLegs((ls) => ls.map((l) => (l.key === key ? { ...l, ...patch } : l)));

  /** Put the rest of the line on this leg. The arithmetic a CA would otherwise
   *  do on the last row, which is where the paise go missing. */
  const takeTheRest = (key: string) => {
    const rest = takeTheRestPaise(legs, key, amountPaise);
    if (rest === null) return;
    update(key, { amount: rupeeInputFromPaise(rest) });
  };

  async function save() {
    if (blocked) return;
    setSaving(true);
    setError(null);
    try {
      await api.banking.splits.replace(txnId, filled.map((l) => ({
        account_id: l.account_id,
        // `blocked` is splitBlock's verdict, and it refuses an unreadable leg
        // before this runs — so every amount here has already parsed.
        amount_paise: rupeesToPaise(l.amount) ?? 0,
        narration: l.narration.trim() || null,
        ...partGstBody(l.gst),
        ...(l.costCentreId ? { cost_centre_id: l.costCentreId } : {}),
      })));
      onDone();
    } catch (e) {
      // Verbatim: the server's messages name the shortfall in rupees, which is
      // more use than "could not save".
      setError(e instanceof Error ? e.message : "Could not save the split.");
    } finally {
      setSaving(false);
    }
  }

  /** Clear the allocation and return the line to an ordinary one-ledger
   *  posting. An empty list is a legitimate operation, not a delete. */
  async function clearSplit() {
    setSaving(true);
    setError(null);
    try {
      await api.banking.splits.replace(txnId, []);
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not clear the split.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal
      title="Split across ledgers"
      note={<span className="block truncate" title={description}>{description} · {formatPaise(amountPaise)} {isCredit ? "received" : "spent"}</span>}
      // A request in flight ignores Escape, a click outside and the X as it ignores Cancel (the shared dialog's rule since POST-A-130).
      onClose={() => { if (!saving) onClose(); }}
      maxWidthClass="max-w-2xl"
      footer={
        <>
          {/* The figure that has to reach zero, kept in front of the reader
              rather than produced as a validation error on Save. */}
          <p className={`mr-auto text-xs font-mono ${left === 0 ? "text-state-ready" : "text-state-attention"}`}>
            {left === 0 ? "Fully allocated" : left > 0
              ? `${formatPaise(left)} unallocated`
              : `${formatPaise(-left)} over`}
          </p>
          {/* Only when the amount is NOT the problem — otherwise the figure to
              its left is already saying the same thing twice. */}
          {left === 0 && blocked && (
            <p className="text-3xs text-ps-hint truncate">{blocked}</p>
          )}
          <div className="ml-auto flex items-center gap-2">
            {wasSplit && editable && (
              <Button variant="plain" size="none" onClick={clearSplit} disabled={saving}
                className="text-xs px-3 py-1.5 text-state-problem hover:underline disabled:opacity-50">
                Clear the split
              </Button>
            )}
            <button onClick={onClose} disabled={saving}
              className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label">
              Cancel
            </button>
            <Button variant="plain" size="none"
              onClick={save}
              disabled={!editable || saving || Boolean(blocked)}
              title={blocked ?? "Save this allocation"}
              className="text-xs px-3 py-1.5 rounded-lg font-medium text-brand-dark bg-gold hover:bg-gold-hover disabled:opacity-40 disabled:cursor-not-allowed">
              {saving ? "Saving…" : "Save the split"}
            </Button>
          </div>
        </>
      }
    >
      {modeSwitch && <div>{modeSwitch}</div>}

      <div className="space-y-2">
        {loading ? (
          <LoadingRegion label="Loading the current split" className="py-6" noticeClassName="justify-center text-center"><SkeletonText lines={3} /></LoadingRegion>
        ) : (
          <>
            {!editable && (
              <p className="text-2xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded px-3 py-2">
                This line already has a journal, so its split is frozen. Undo the posting first.
              </p>
            )}
            {legs.map((l, i) => (
              <div key={l.key} className="flex items-start gap-2">
                <div className="flex-1 min-w-0">
                  <AccountLookup
                    accounts={accounts}
                    value={l.account_id}
                    onChange={(id) => update(l.key, { account_id: id })}
                    disabled={!editable || saving}
                    size="sm"
                    ariaLabel={`Ledger for line ${i + 1}`}
                    placeholder="Choose a ledger…"
                  />
                  <Input
                    type="text"
                    value={l.narration}
                    disabled={!editable || saving}
                    onChange={(e) => update(l.key, { narration: e.target.value })}
                    placeholder="What this part was for (optional)"
                    aria-label={`Note for line ${i + 1}`}
                    size="sm" className="mt-1 px-2 py-1 text-2xs"
                  />
                  <LineCostCentre centres={centres} value={l.costCentreId ?? ""} disabled={!editable || saving} ariaLabel={`Cost centre for line ${i + 1}`}
                    onChange={(id) => update(l.key, { costCentreId: id === "" ? undefined : id })} />
                  {/* The GST inside this part (POST-B-230): the part's amount includes it, and each part answers for itself. */}
                  <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
                    <Select value={l.gst?.rateBps ?? ""} disabled={!editable || saving} aria-label={`GST inside line ${i + 1}`}
                      onChange={(e) => update(l.key, { gst: { ...(l.gst ?? NO_PART_GST), rateBps: e.target.value } })}
                      size="sm" className="text-ps-body pl-1.5 py-1 text-2xs w-auto">
                      <option value="">No GST split</option>
                      {GST_RATE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                    </Select>
                    {carriesGst(l) && (
                      <label className="flex items-center gap-1.5 text-2xs text-ps-label">
                        <input type="checkbox" checked={l.gst?.interstate ?? false} disabled={!editable || saving}
                          onChange={(e) => update(l.key, { gst: { ...(l.gst ?? NO_PART_GST), interstate: e.target.checked } })}
                          className="h-3.5 w-3.5 rounded border-ps-disabled" />
                        IGST (inter-state)
                      </label>
                    )}
                    {carriesGst(l) && l.gst && (
                      <BankLineGstFacts isReceipt={isCredit} interstate={l.gst.interstate} disabled={!editable || saving} value={l.gst}
                        onChange={(facts) => update(l.key, { gst: { ...(l.gst ?? NO_PART_GST), ...facts } })} />
                    )}
                  </div>
                </div>
                <div className="w-32 shrink-0">
                  <Input
                    type="number" min="0" step="0.01" inputMode="decimal"
                    value={l.amount}
                    disabled={!editable || saving}
                    onChange={(e) => update(l.key, { amount: e.target.value })}
                    aria-label={`Amount for line ${i + 1}`}
                    size="sm" className="text-right font-mono"
                  />
                  <button
                    type="button"
                    onClick={() => takeTheRest(l.key)}
                    disabled={!editable || saving}
                    className="mt-1 w-full text-3xs text-brand hover:underline disabled:opacity-40">
                    Take the rest
                  </button>
                </div>
                <button
                  type="button"
                  onClick={() => setLegs((ls) => (ls.length > 2 ? ls.filter((x) => x.key !== l.key) : ls))}
                  disabled={!editable || saving || legs.length <= 2}
                  aria-label={`Remove line ${i + 1}`}
                  title={legs.length <= 2 ? "A split needs at least two ledgers" : "Remove this line"}
                  className="mt-1.5 text-ps-hint hover:text-state-problem disabled:opacity-30 shrink-0">
                  <Trash2 size={14} />
                </button>
              </div>
            ))}

            {legs.some(carriesGst) && (
              <p className="text-3xs text-ps-hint">
                Each amount includes its GST: the ledger takes the part before tax and the GST goes to its own ledger{isCredit ? "" : ", unless the credit is blocked"}.
              </p>
            )}
            <button
              type="button"
              onClick={() => { setLegs((ls) => [...ls, blankLeg(seq)]); setSeq((n) => n + 1); }}
              disabled={!editable || saving}
              className="inline-flex items-center gap-1 text-xs px-2.5 py-1 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label disabled:opacity-50">
              <Plus size={12} /> Add a ledger
            </button>
          </>
        )}

        {error && <p className="text-2xs text-state-problem">{error}</p>}
      </div>
    </Modal>
  );
}
