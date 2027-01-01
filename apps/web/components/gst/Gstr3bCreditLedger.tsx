"use client";

/**
 * The electronic credit ledger a GSTR-3B is set off against (gst-06): what it
 * opened with, where that came from, what the return leaves in it — and the one
 * form a CA uses to key the balance the portal shows.
 *
 * WHAT WAS WRONG
 *     The set-off ran against this return's own Table 4(C) and nothing else, so a
 *     client whose April closed holding Rs 36,54,961.65 of IGST credit opened May
 *     as though April had not happened and was shown a cash payment for tax the
 *     ledger already covered. The server now spends the ledger's opening balance
 *     first (`domain/gst/credit_ledger.py`).
 *
 * THIS SCREEN DECIDES NOTHING. Which balance won, whether it was KNOWN and what is
 * said when it was not are the server's, and every sentence here is one it
 * served. The only thing computed in this file is a typed rupee amount read into
 * paise by `paiseFromRupeeInput`, the one parser.
 *
 * NOT KNOWN IS NOT NIL (POST-A-998). `known: false` means nobody has given the
 * opening balance. There is then no balance to show, no set-off and no cash
 * figure, and the form is open, asking. An empty ledger is an answer, given with
 * one button. A box left blank is not one.
 *
 * NOTHING IS FILED OR POSTED. A keyed balance is an input to a figure the CA
 * reviews; the portal is not contacted.
 */
import { useState } from "react";
import { Landmark } from "lucide-react";
import { api, type CreditBalanceFigures, type CreditLedgerBlock } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Input } from "@/components/ui/field";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { formatPaise } from "@/lib/money/format";
import { paiseFromRupeeInput, rupeeInputFromPaise } from "@/lib/money/rupeeInput";

const HEADS = [
  { key: "igst_paise", label: "IGST" },
  { key: "cgst_paise", label: "CGST" },
  { key: "sgst_paise", label: "SGST" },
  { key: "cess_paise", label: "Cess" },
] as const;

type Draft = Record<(typeof HEADS)[number]["key"], string>;

const BLANK: Draft = { igst_paise: "", cgst_paise: "", sgst_paise: "", cess_paise: "" };

function draftFrom(b: CreditBalanceFigures | null): Draft {
  if (!b) return BLANK;
  return {
    igst_paise: rupeeInputFromPaise(b.igst_paise),
    cgst_paise: rupeeInputFromPaise(b.cgst_paise),
    sgst_paise: rupeeInputFromPaise(b.sgst_paise),
    cess_paise: rupeeInputFromPaise(b.cess_paise),
  };
}

function Row({ label, figures }: { label: string; figures: CreditBalanceFigures | null }) {
  return (
    <tr className="border-t border-ps-border">
      <th scope="row" className="px-3 py-1.5 text-left font-normal text-ps-label">{label}</th>
      {HEADS.map((h) => (
        <td key={h.key} className="px-3 py-1.5 text-right font-mono">{figures ? formatPaise(figures[h.key]) : "—"}</td>
      ))}
      <td className="px-3 py-1.5 text-right font-mono font-medium">{figures ? formatPaise(figures.total_paise) : "—"}</td>
    </tr>
  );
}

export function Gstr3bCreditLedger({
  clientId, period, gstin, ledger, onChanged,
}: {
  clientId: string;
  /** The return's own period key, as the server resolved it. */
  period: string;
  gstin?: string;
  /** The `credit_ledger` block the compute served. Absent from an older backend,
   *  which renders nothing rather than a ledger nobody consulted. */
  ledger?: CreditLedgerBlock | null;
  /** Called after a balance is saved or removed — the caller computes again. */
  onChanged: () => void;
}) {
  // Open from the start where the balance is asked for; otherwise opened by the link.
  const asked = ledger?.opening?.source === "not_recorded";
  const [editing, setEditing] = useState(asked);
  const [draft, setDraft] = useState<Draft | null>(asked ? BLANK : null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Saving and removing the keyed balance share one guard: both rewrite what the
  // next GSTR-3B opens with, and `busy` alone takes a render to reach the DOM.
  // (Declared before the early return below: a hook may not follow a conditional exit.)
  const { flight } = useSingleFlight();

  if (!ledger || !ledger.opening) return null;
  const { opening, closing } = ledger;

  function openForm() {
    setDraft(draftFrom(opening.balance));
    setNote(opening.recorded?.note ?? "");
    setError(null);
    setEditing(true);
  }

  async function save(typed: Draft | null) {
    if (!typed) return;
    const parsed: Record<string, number> = {};
    for (const h of HEADS) {
      if (typed[h.key].trim() === "") { setError(`Type the ${h.label} balance, or 0 where the portal shows none.`); return; }
      const p = paiseFromRupeeInput(typed[h.key]);
      if (p === null) { setError(`${h.label} is not an amount.`); return; }
      parsed[h.key] = p;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await api.gstCreditLedger.setOpening({
        client_id: clientId, period, ...(gstin ? { gstin } : {}),
        igst_paise: parsed.igst_paise, cgst_paise: parsed.cgst_paise,
        sgst_paise: parsed.sgst_paise, cess_paise: parsed.cess_paise,
        ...(note.trim() ? { note: note.trim() } : {}),
      });
      if (!res.success) { setError(res.error ?? "Couldn't record the balance."); return; }
      setEditing(false);
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't record the balance.");
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      const res = await api.gstCreditLedger.clearOpening(clientId, period, gstin);
      if (!res.success) { setError(res.error ?? "Couldn't remove the recorded balance."); return; }
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't remove the recorded balance.");
    } finally {
      setBusy(false);
    }
  }

  const sentences = Array.isArray(opening.sentences) ? opening.sentences : [];

  return (
    <section aria-label="Electronic credit ledger"
             className="rounded-lg border border-ps-border bg-white p-3 space-y-2.5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h4 className="flex items-center gap-1.5 text-sm font-semibold text-ps-ink">
            <Landmark className="h-4 w-4" aria-hidden /> Electronic credit ledger
          </h4>
          <p className="text-2xs text-ps-label">
            Opening balance: {opening.label}. Credit in the ledger pays output tax before any
            cash is due (CGST Act s.49(4)).
          </p>
        </div>
        {!editing && (
          <button type="button" onClick={openForm}
                  className="shrink-0 text-xs text-link hover:underline">
            {opening.source === "recorded" ? "Change the recorded balance" : "Record the portal's balance"}
          </button>
        )}
      </div>

      {opening.known && <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="text-ps-label bg-ps-bg">
              <th className="px-3 py-1 text-left font-normal"><span className="sr-only">Balance</span></th>
              {HEADS.map((h) => (
                <th key={h.key} scope="col" className="px-3 py-1 text-right font-normal">{h.label}</th>
              ))}
              <th scope="col" className="px-3 py-1 text-right font-normal">Total</th>
            </tr>
          </thead>
          <tbody>
            <Row label="Opening" figures={opening.balance} />
            <Row label="Left after this return" figures={closing} />
          </tbody>
        </table>
      </div>}

      {sentences.length > 0 && (
        <Callout tone={opening.known ? "note" : "attention"}>
          <ul className="space-y-1.5">
            {sentences.map((s, i) => <li key={i}>{s}</li>)}
          </ul>
        </Callout>
      )}

      {editing && draft && (
        <div className="rounded-md border border-ps-border bg-ps-bg p-3 space-y-2">
          <p className="text-xs text-ps-label">
            Enter what the portal&apos;s Electronic Credit Ledger shows for this registration when
            this return&apos;s period opened. Nothing is filed or posted — it changes the figures
            on this return, which you still review.
          </p>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 max-sm:grid-cols-1">
            {HEADS.map((h) => (
              <div key={h.key}>
                <label htmlFor={`credit-opening-${h.key}`} className="block text-2xs text-ps-label">
                  {h.label} (₹)
                </label>
                <Input id={`credit-opening-${h.key}`} name={`credit-opening-${h.key}`} inputMode="decimal"
                       autoComplete="off" value={draft[h.key]}
                       onChange={(e) => setDraft({ ...draft, [h.key]: e.target.value })}
                       className="mt-0.5 text-right font-mono px-2 py-1" />
              </div>
            ))}
          </div>
          <div>
            <label htmlFor="credit-opening-note" className="block text-2xs text-ps-label">
              Where you read it (optional)
            </label>
            <Input id="credit-opening-note" name="credit-opening-note" autoComplete="off"
                   maxLength={500} value={note} onChange={(e) => setNote(e.target.value)}
                   placeholder="Electronic Credit Ledger on the portal, 1 May 2026"
                   className="mt-0.5 px-2 py-1" />
          </div>
          {error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="plain" size="none" spinner={false} flight={flight}
                    type="button" onClick={() => save(draft)} disabled={busy}
                    className="rounded bg-gold px-3 py-1.5 text-xs font-medium text-brand-dark hover:bg-gold-hover disabled:opacity-50">
              {busy ? "Saving…" : "Save and compute again"}
            </Button>
            {asked && (
              <Button variant="plain" size="none" spinner={false} flight={flight}
                      type="button" disabled={busy}
                      onClick={() => save({ igst_paise: "0", cgst_paise: "0", sgst_paise: "0", cess_paise: "0" })}
                      className="rounded border border-ps-border-strong bg-white px-3 py-1.5 text-xs font-medium text-ps-body hover:bg-ps-bg disabled:opacity-50">
                The ledger was empty
              </Button>
            )}
            {!asked && (
              <button type="button" onClick={() => setEditing(false)} disabled={busy}
                      className="text-xs text-ps-body hover:underline">
                Cancel
              </button>
            )}
            {opening.source === "recorded" && (
              <Button variant="plain" size="none" spinner={false} flight={flight}
                      type="button" onClick={() => remove()} disabled={busy}
                      className="text-xs text-state-problem hover:underline">
                Remove the recorded balance
              </Button>
            )}
          </div>
        </div>
      )}
      {!editing && error && <p role="alert" className="text-xs text-state-problem">{error}</p>}
    </section>
  );
}
