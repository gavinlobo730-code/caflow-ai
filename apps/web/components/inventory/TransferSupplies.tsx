"use client";

/**
 * Stock moved between two GST registrations of this client that needs a tax invoice (POST-B-221).
 *
 * CGST Act s.25(4) makes the two registrations distinct persons and Schedule I paragraph 2 makes the movement a supply, so each transfer stays
 * here until an invoice answers for it. The value is Rule 28's, which gives several ways of reaching it and leaves the choice to the facts: the
 * ways, what each asks for, what has to be true for it and every refusal are the server's, and nothing is chosen for the CA. What is prepared is
 * a DRAFT: the CA numbers it and issues it under Sales.
 */
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { FileText } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { DateInput } from "@/components/ui/date-input";
import { Modal } from "@/components/ui/modal";
import { IncomeLedgerPicker, IncomeLedgersUnread, useIncomeLedgers } from "@/components/invoices/incomeLedgers";
import { api, type TransferSupplies as Listing, type TransferSupply } from "@/lib/api";
import { documentHref } from "@/lib/accounting/sourceDocument";
import { failureSentence } from "@/lib/api/failureSentence";
import { usePermissions } from "@/lib/auth/AuthContext";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { formatDate } from "@/lib/dates/format";
import { gstRateOptions, gstRateToPercent } from "@/lib/invoices/gst";
import { formatPaise } from "@/lib/money/format";
import { bpsFromPercentInput, paiseFromRupeeInput } from "@/lib/money/rupeeInput";

const INPUT = "w-full px-2.5 py-1.5 border border-ps-border rounded-lg text-xs bg-white";

/** The answer as this panel can draw it, or null: an answer without its lists is one that was not read, never an empty one. */
function readable(res: { success: boolean; data: Listing | null }): Listing | null {
  const d = res.success ? res.data : null;
  return d && Array.isArray(d.rows) && Array.isArray(d.bases) ? d : null;
}

export function TransferSupplies({ clientId, movedCount }: { clientId: string; /** Goes up after each transfer, so the list is read again. */ movedCount: number }) {
  const mayWrite = usePermissions().can("accounting", "write");
  const [listing, setListing] = useState<Listing | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [preparing, setPreparing] = useState<TransferSupply | null>(null);

  const load = useCallback(async () => {
    try {
      const res = await api.inventory.transferSupplies(clientId);
      const read = readable(res);
      if (!read) throw new Error(res.error ?? "");
      setListing(read); setProblem(null);
    } catch (e) {
      setProblem(failureSentence(e, "The transfers that need a tax invoice could not be read."));
    }
  }, [clientId]);
  useEffect(() => { void load(); }, [load, movedCount]);

  if (problem) return <Callout tone="problem">{problem}</Callout>;
  const rows = listing?.rows ?? [];
  if (!listing || rows.length === 0) return null;

  return (
    <section aria-label="Transfers that need a tax invoice" className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
      <div className="px-5 py-3 border-b border-ps-border flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-ps-ink flex items-center gap-2">
          <FileText size={15} className="text-brand" /> Transfers that need a tax invoice
        </h3>
        <span className="text-xs text-ps-label">{listing.owing === 0 ? "Each has its invoice" : `${listing.owing} without an invoice`}</span>
      </div>
      <ul className="divide-y divide-ps-border">
        {rows.map((r) => (
          <li key={r.id} className="px-5 py-3 flex flex-wrap items-start justify-between gap-x-4 gap-y-2 text-xs">
            <div className="min-w-0 flex-1 basis-60 space-y-0.5">
              <p className="font-medium text-ps-ink break-words">{r.item_name}, {Number(r.quantity)} {r.unit ?? ""}</p>
              <p className="text-ps-label break-words">{formatDate(r.movement_date)}: {r.from_godown ?? "a godown"} ({r.from_gstin}) to {r.to_godown ?? "a godown"} ({r.to_gstin})</p>
              <p className="text-ps-label">Moved at a cost of {formatPaise(r.cost_paise)}</p>
            </div>
            {r.invoice ? (
              <div className="text-ps-label sm:text-right">
                <Link href={documentHref(clientId, "sales", "invoices", r.invoice.id)} className="font-medium text-brand underline break-words">
                  {r.invoice.status === "draft" ? "Draft invoice" : r.invoice.invoice_no}
                </Link>
                <p>{formatPaise(r.invoice.taxable_amount_paise)} before tax{r.invoice.status === "draft" ? ", not issued yet" : ""}</p>
              </div>
            ) : mayWrite ? (
              <Button size="sm" variant="outline" aria-label={`Prepare the invoice for ${r.item_name}, ${formatDate(r.movement_date)}`} onClick={() => setPreparing(r)}>Prepare invoice</Button>
            ) : <span className="text-state-attention">Invoice not prepared yet</span>}
          </li>
        ))}
      </ul>
      <p className="px-5 py-2 border-t border-ps-border text-2xs text-ps-label">{listing.not_listed}</p>
      {preparing && (
        <PrepareInvoice clientId={clientId} supply={preparing} listing={listing} onClose={() => setPreparing(null)}
          onPrepared={() => { setPreparing(null); return load(); }} />
      )}
    </section>
  );
}

function PrepareInvoice({ clientId, supply, listing, onClose, onPrepared }: {
  clientId: string; supply: TransferSupply; listing: Listing; onClose: () => void; onPrepared: () => unknown;
}) {
  const [basis, setBasis] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [amount, setAmount] = useState("");
  const [rate, setRate] = useState(supply.gst_rate_bps === null ? "" : String(gstRateToPercent(supply.gst_rate_bps)));
  const [ledger, setLedger] = useState("");
  const [on, setOn] = useState(supply.movement_date);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const dates = useDateProblems();
  const ledgers = useIncomeLedgers(clientId, true);
  const way = listing.bases.find((b) => b.code === basis);

  async function prepare() {
    if (dates.first) { dates.refuseWith(setProblem, undefined, ""); return; }
    const stated = way?.asks ? paiseFromRupeeInput(amount) : null;
    if (way?.asks && amount.trim() && stated === null) { setProblem(`${way.asks}: enter an amount in rupees, like 1,250 or 1,250.50.`); return; }
    setBusy(true); setProblem(null);
    try {
      const res = await api.inventory.prepareTransferInvoice(supply.id, {
        client_id: clientId, basis, confirmed, stated_paise: stated, income_account_id: ledger || null, invoice_date: on || null,
        gst_rate_bps: bpsFromPercentInput(rate),
      });
      if (!res.success) throw new Error(res.error ?? "The draft invoice was not prepared.");
      onPrepared();
    } catch (e) {
      setProblem(failureSentence(e, "The draft invoice was not prepared."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title="Prepare the tax invoice" maxWidthClass="max-w-xl" onClose={() => { if (!busy) onClose(); }}
      footer={<>
        <button onClick={onClose} disabled={busy} className="px-3 py-1.5 rounded-lg border border-ps-border text-xs text-ps-label disabled:opacity-50">Cancel</button>
        <Button variant="plain" size="none" onClick={prepare} disabled={busy || !way}
          className="px-3 py-1.5 rounded-lg bg-gold text-brand-dark text-xs disabled:opacity-40">Prepare draft</Button>
      </>}>
      <div className="space-y-3 text-xs">
        {problem && <Callout tone="problem">{problem}</Callout>}
        <p className="text-ps-body">
          {supply.item_name}, {Number(supply.quantity)} {supply.unit ?? ""}, moved on {formatDate(supply.movement_date)} at a cost of {formatPaise(supply.cost_paise)}.
          From {supply.from_gstin} to {supply.to_gstin}.
        </p>
        <fieldset className="space-y-2">
          <legend className="font-medium text-ps-ink mb-1">How is the value reached? (CGST Rule 28)</legend>
          {listing.bases.map((b) => (
            <label key={b.code} className="flex items-start gap-2">
              <input type="radio" name="basis" value={b.code} checked={basis === b.code} className="mt-0.5"
                onChange={() => { setBasis(b.code); setConfirmed(false); setProblem(null); }} />
              <span><span className="text-ps-ink">{b.label}</span> <span className="text-ps-label">{b.citation}</span></span>
            </label>
          ))}
        </fieldset>
        {way?.condition && (
          <label className="flex items-start gap-2 rounded-lg border border-state-attention-border bg-state-attention-surface px-3 py-2 text-state-attention">
            <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-0.5" />
            <span>{way.condition}</span>
          </label>
        )}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {way?.asks && (
            <label className="block">
              <span className="block text-ps-label mb-1">{way.asks} (₹)</span>
              <input value={amount} inputMode="decimal" onChange={(e) => setAmount(e.target.value)} className={`${INPUT} text-right tabular-nums`} />
            </label>
          )}
          <label className="block">
            <span className="block text-ps-label mb-1">GST rate</span>
            <select value={rate} onChange={(e) => setRate(e.target.value)} className={INPUT}>
              <option value="">Choose the rate</option>
              {gstRateOptions(rate === "" ? null : Number(rate)).map((r) => <option key={r} value={r}>{r}%</option>)}
            </select>
          </label>
          <label className="block">
            <span className="block text-ps-label mb-1">Invoice date</span>
            <DateInput aria-label="Invoice date" value={on} onChange={setOn} onStateChange={dates.watch("on", "Invoice date")} className={INPUT} />
          </label>
          <div>
            <span className="block text-ps-label mb-1">Sales ledger (optional)</span>
            <IncomeLedgerPicker from={ledgers} value={ledger} onChange={setLedger} ariaLabel="Sales ledger" placeholder="The usual Sales ledger" />
            <IncomeLedgersUnread of={ledgers} />
          </div>
        </div>
        <p className="text-2xs text-ps-label">{listing.what_issuing_does}</p>
      </div>
    </Modal>
  );
}
