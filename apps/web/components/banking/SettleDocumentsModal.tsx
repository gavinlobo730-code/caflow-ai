"use client";
// Settle one bank line across several invoices/bills, with TDS
//
// Moved verbatim out of app/clients/[id]/bank/page.tsx on 2026-09-03, when
// the bank module was rebuilt around ENTRIES (docs/architecture/09-bank-entries.md).
// The 4,964-line page was the reason small changes went unreviewed; each tab
// is its own file now. Behaviour here is unchanged by the move.

import { useEffect, useMemo, useState, ReactNode } from "react";
import { recentFirst, useRecentPartyIds } from "@/lib/lookups/recentParties";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { CustomerLookup } from "@/components/lookups/CustomerLookup";
import { VendorLookup } from "@/components/lookups/VendorLookup";
import { api } from "@/lib/api";
import { TransactionListSkeleton } from "@/components/ui/skeleton";
import { fmt, rsToP, QueueTxn } from "@/components/banking/shared";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { Callout } from "@/components/ui/callout";
import { Input } from "@/components/ui/field";
import { topLevelNotesFrom } from "@/lib/purchases/registerNotes";
import { formatDate } from "@/lib/dates/format";
import { formatMoney } from "@/lib/services/formatting";
import { rateGiven } from "@/lib/services/currencyPreview";
import { arrayOrEmpty } from "@/lib/api/shape";
import type { ApiResp } from "@/lib/api/index";
import type { CurrencyOption } from "@/lib/invoices/gst";
import { amountReader, currencyAmountHint, currencyInputFromMinor } from "@/lib/money/currencyAmount";

// ── Bank settlement modal ───────────────────────────────────────────────────
// Allocates ONE bank transaction across one or more sales invoices (a credit
// transaction) or purchase bills (a debit transaction) for a single customer/
// vendor — reached from "Settle invoices / TDS" in the Bank Match Queue.
//
// TDS
//   The everyday Indian receipt: a customer settles a ₹1,00,000 invoice,
//   withholds 10% under s.194J of the Income-tax Act 1961, and remits ₹90,000.
//   The invoice is settled IN FULL; only the cash is short. The backend has
//   always supported this (match_and_settle_multi's `tds_paise` raises the
//   allocation cap accordingly) but the modal never collected the figure, so it
//   was always zero and the case had no route through the UI at all.
//
//   TDS is entered by the CA, never inferred. When the modal is opened from a
//   short match suggestion the field is PRE-FILLED with the shortfall the
//   backend measured — a starting figure to confirm or correct, not a decision.

export interface SplitDoc {
  id: string; no: string; date: string; currency: string;
  /** What it still owes in the smallest unit of ITS OWN currency: paise where that is rupees. The database's own sum. */
  open: number;
  /** The rate it is in the books at, as recorded; null on a rupee document that carries none. */
  rate: string | null;
}
export interface SplitParty { id: string; name: string; gstin?: string | null }
export interface SettlePrefill {
  partyId: string;
  docId: string | null;
  tdsPaise: number;
}

/** What a document still owes in its own currency: the generated column of that unit (migrations 278 and 955). */
function openIn(r: { txn_currency: string | null; outstanding_paise: number; txn_outstanding: number | null }): number {
  return Math.max(0, (r.txn_currency || "INR") === "INR" ? r.outstanding_paise : r.txn_outstanding ?? 0);
}

export function MultiInvoiceMatchModal({ txn, clientId, prefill, onClose, onDone, modeSwitch }: {
  txn: QueueTxn; clientId: string; prefill?: SettlePrefill | null;
  onClose: () => void; onDone: () => void;
  /** The across-ledgers / across-documents switch, owned by the caller so both
   *  split editors show the same one in the same place. */
  modeSwitch?: ReactNode;
}) {
  const isCredit = txn.credit_paise > 0;
  const txnAmount = isCredit ? txn.credit_paise : txn.debit_paise;
  const entityType: "sales_invoice" | "purchase_bill" = isCredit ? "sales_invoice" : "purchase_bill";
  const docLabel = isCredit ? "invoice" : "bill";

  const [parties, setParties] = useState<SplitParty[]>([]);
  // The parties this client used most recently go to the top of the picker (POST-A-155); nothing is pre-selected.
  const recentPartyIds = useRecentPartyIds(isCredit ? api.customers.recent : api.vendors.recent, clientId, true);
  const recentParties = useMemo(() => recentFirst(recentPartyIds, parties), [recentPartyIds, parties]);
  const [partyId, setPartyId] = useState(prefill?.partyId ?? "");
  const [docs, setDocs] = useState<SplitDoc[]>([]);
  // A read that did not come is not a party with no documents, nor a client with no parties (POST-A-527): this modal posts to the ledger.
  const [partiesUnread, setPartiesUnread] = useState(false);
  const [docsUnread, setDocsUnread] = useState(false);
  const [loadingDocs, setLoadingDocs] = useState(false);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [amounts, setAmounts] = useState<Record<string, string>>({});   // rupees, per doc id
  // How many decimals each currency has, read only where a document in another currency is on the list. A code it does not hold stays unread.
  const [units, setUnits] = useState<Record<string, number>>({});
  // TDS withheld by the customer, in rupees as typed. Only meaningful on a
  // credit (a receipt): TDS the client itself withholds on a vendor payment is
  // already carried in the bill's net_payable_paise, so it must not be added a
  // second time here — the backend applies tds_paise to sales invoices only.
  const [tds, setTds] = useState(
    prefill?.tdsPaise ? (prefill.tdsPaise / 100).toFixed(2) : "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [recordedNotes, setRecordedNotes] = useState<string[] | null>(null);

  useEffect(() => {
    (async () => {
      const supabase = getSupabaseClient();
      if (isCredit) {
        const { data, error } = await selectAll<SplitParty>(() =>
          supabase.from("customers").select("id, name, gstin").eq("client_id", clientId).eq("is_active", true).order("name"));
        // The pager hands a failure back as `error` and does not throw.
        setPartiesUnread(!!error);
        setParties(error ? [] : data ?? []);
      } else {
        const { data, error } = await selectAll<SplitParty>(() =>
          supabase.from("vendors").select("id, name, gstin").eq("client_id", clientId).eq("is_active", true).order("name"));
        setPartiesUnread(!!error);
        setParties(error ? [] : data ?? []);
      }
    })();
  }, [clientId, isCredit]);

  useEffect(() => {
    setChecked(new Set()); setAmounts({}); setDocs([]); setError(null); setDocsUnread(false);
    if (!partyId) return;
    (async () => {
      setLoadingDocs(true);
      const supabase = getSupabaseClient();
      if (isCredit) {
        const { data, error } = await selectAll<{
          id: string; invoice_no: string; invoice_date: string;
          outstanding_paise: number; status: string; txn_currency: string | null; txn_outstanding: number | null; exchange_rate: number | string | null;
        }>(() =>
          supabase.from("client_sales_invoices")
            .select("id, invoice_no, invoice_date, outstanding_paise, status, txn_currency, txn_outstanding, exchange_rate")
            .eq("client_id", clientId).eq("customer_id", partyId).is("deleted_at", null)
            .neq("status", "cancelled").neq("status", "draft").order("invoice_date"));
        setDocsUnread(!!error);
        setDocs((error ? [] : data ?? []).map((r) => ({
          id: r.id, no: r.invoice_no, date: r.invoice_date, currency: r.txn_currency || "INR", open: openIn(r), rate: r.exchange_rate == null ? null : String(Number(r.exchange_rate)),
        })).filter((d) => d.open > 0));
      } else {
        const { data, error } = await selectAll<{
          id: string; bill_no: string; bill_date: string; outstanding_paise: number; status: string; txn_currency: string | null; txn_outstanding: number | null; exchange_rate: number | string | null;
        }>(() =>
          supabase.from("purchase_bills")
            .select("id, bill_no, bill_date, outstanding_paise, status, txn_currency, txn_outstanding, exchange_rate")
            .eq("client_id", clientId).eq("vendor_id", partyId).is("deleted_at", null)
            .not("status", "in", "(cancelled,draft)").order("bill_date"));
        setDocsUnread(!!error);
        setDocs((error ? [] : data ?? []).map((r) => ({
          id: r.id, no: r.bill_no, date: r.bill_date, currency: r.txn_currency || "INR", open: openIn(r), rate: r.exchange_rate == null ? null : String(Number(r.exchange_rate)),
        })).filter((d) => d.open > 0));
      }
      setLoadingDocs(false);
    })();
  }, [partyId, clientId, isCredit]);

  const anyAbroad = docs.some((d) => d.currency !== "INR");
  useEffect(() => {
    if (!anyAbroad) return;
    let live = true;
    (async () => {
      const res = await (api.currencies.list() as Promise<ApiResp<CurrencyOption[]>>).catch(() => {
        // A failed read leaves every other currency unread, and an amount in it is refused in words rather than guessed at two decimals.
        return null;
      });
      if (live) setUnits(Object.fromEntries(arrayOrEmpty<CurrencyOption>(res?.data).map((c) => [c.code, c.minor_unit])));
    })();
    return () => { live = false; };
  }, [anyAbroad]);
  const unitOf = (d: SplitDoc): number | null => (d.currency === "INR" ? 2 : units[d.currency] ?? null);
  const money = (minor: number, d: SplitDoc) => (d.currency === "INR" ? fmt(minor) : formatMoney(minor, d.currency, unitOf(d)));

  // Opened from a short match suggestion: tick the document the backend
  // matched and allocate its FULL outstanding — the point of the TDS field is
  // that the document clears even though less cash arrived. Runs once the docs
  // for the prefilled party have loaded, and only while nothing is ticked, so
  // it never fights the CA's own selection.
  const prefillDocId = prefill?.docId ?? null;
  useEffect(() => {
    if (!prefillDocId || docs.length === 0 || checked.size > 0) return;
    const doc = docs.find((d) => d.id === prefillDocId);
    if (!doc || doc.currency !== "INR") return;
    setChecked(new Set([doc.id]));
    setAmounts({ [doc.id]: (doc.open / 100).toFixed(2) });
    // `checked` is deliberately excluded: this must fire when the docs arrive,
    // not re-run every time the selection changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefillDocId, docs]);

  // One reading of the allocation fields, shared by the running total, the
  // auto-fill and the payload — so what the CA is shown adding up and what is
  // posted are the same numbers.
  //
  // This was `rsToP(parseFloat(amounts[id] || "0") || 0)`, and parseFloat
  // ("1,25,000") is 1: a CA allocating a settlement the way Indian amounts are
  // grouped posted ₹1 against the invoice and left the rest outstanding, with
  // no error anywhere. `|| 0` did the same for "12abc" (→ 12) and a blank.
  // rsToP now refuses, and an unreadable field blocks the save rather than
  // silently allocating zero.
  const allocOf = (id: string): number | null => {
    const doc = docs.find((d) => d.id === id);
    return !doc || doc.currency === "INR" ? rsToP(amounts[id] ?? "") : amountReader(true, unitOf(doc))(amounts[id] ?? "");
  };
  const badAllocIds = Array.from(checked).filter((id) => allocOf(id) === null);
  const totalAllocatedPaise = Array.from(checked)
    .reduce((sum, id) => sum + (allocOf(id) ?? 0), 0);
  // Mirror of bank_posting_service.match_and_settle_multi's settlement_cap: the
  // documents that can be settled total the cash received PLUS any TDS the
  // customer withheld, because the withheld amount discharges the receivable
  // just as cash does (it lands in TDS receivable instead of the bank).
  const tdsParsed = rsToP(tds);
  const tdsPaise = isCredit ? Math.max(tdsParsed ?? 0, 0) : 0;
  const settlementCap = txnAmount + tdsPaise;
  const remaining = settlementCap - totalAllocatedPaise;
  const checkedCurrencies = new Set(Array.from(checked).map((id) => docs.find((d) => d.id === id)?.currency ?? "INR"));
  const currency = checkedCurrencies.size === 1 ? Array.from(checkedCurrencies)[0] : null;
  const isForeign = currency != null && currency !== "INR";
  /** What the bank's rupees come to for 1 unit of the currency, once every amount is typed. */
  const given = isForeign && badAllocIds.length === 0 ? rateGiven(txnAmount, totalAllocatedPaise, units[currency] ?? null) : null;

  function toggle(doc: SplitDoc) {
    setChecked((prev) => {
      const next = new Set(prev);
      if (next.has(doc.id)) {
        next.delete(doc.id);
        setAmounts((a) => { const na = { ...a }; delete na[doc.id]; return na; });
      } else {
        next.add(doc.id);
        const alreadyAllocated = Array.from(next).filter((id) => id !== doc.id)
          .reduce((sum, id) => sum + (allocOf(id) ?? 0), 0);
        if (doc.currency !== "INR") {
          // The line's rupees say nothing of how many dollars they are, so none are filled in: all that is owed, offered for a line that paid part, would post the rest as an
          // exchange gain.
          setAmounts((a) => ({ ...a, [doc.id]: "" }));
          return next;
        }
        const remainingBefore = Math.max(settlementCap - alreadyAllocated, 0);
        const fill = Math.min(doc.open, remainingBefore);
        setAmounts((a) => ({ ...a, [doc.id]: (fill / 100).toFixed(2) }));
      }
      return next;
    });
  }

  async function save() {
    if (checked.size === 0) { setError(`Select at least one ${docLabel}.`); return; }
    if (badAllocIds.length > 0) {
      const nos = badAllocIds.map((id) => docs.find((d) => d.id === id)?.no ?? id).join(", ");
      const first = docs.find((d) => d.id === badAllocIds[0]);
      const unit = first && first.currency !== "INR" ? unitOf(first) : undefined;
      setError(first && unit !== undefined ? `The amount against ${nos} can't be read. ${unit === null ? `How many decimals ${first.currency} has could not be read: close this and open it again.` : currencyAmountHint(first.currency, unit)}`
        : `The amount against ${nos} isn't a number. Type it in rupees, like 125000 or 1,25,000.50.`);
      return;
    }
    const nothingOn = Array.from(checked).filter((id) => allocOf(id) === 0);
    if (nothingOn.length > 0) {
      setError(`Say how much of this ${isCredit ? "money" : "payment"} is for ${nothingOn.map((id) => docs.find((d) => d.id === id)?.no ?? id).join(", ")}${isForeign ? `, in ${currency}` : ""}, or untick it.`);
      return;
    }
    if (isCredit && tds.trim() !== "" && tdsParsed === null) {
      setError("The TDS amount isn't a number. Type it in rupees, like 10000 or 10000.50.");
      return;
    }
    if (checkedCurrencies.size > 1) { setError(`Select ${docLabel}s in a single currency.`); return; }
    if (isForeign && tdsPaise > 0) {
      setError(`Tax withheld on a ${currency} invoice is stated in ${currency} and in rupees. Record the receipt under Receipts, which asks for both, then tie this bank line to it.`);
      return;
    }
    if (!isForeign && totalAllocatedPaise > settlementCap) {
      setError(tdsPaise > 0
        ? "Total allocated exceeds the amount received plus TDS."
        : "Total allocated exceeds the transaction amount.");
      return;
    }
    setSaving(true); setError(null);
    try {
      const res = await api.banking.matchMulti(txn.id, {
        entity_type: entityType,
        allocations: Array.from(checked).map((id) => ({ entity_id: id, allocated_paise: allocOf(id) ?? 0 })),
        tds_paise: tdsPaise > 0 ? tdsPaise : undefined,
        currency: isForeign ? currency! : undefined,
      }) as { success: boolean; error?: string | null; data?: { purchase_payment?: unknown } | null };
      if (!res.success) { setError(res.error ?? `Could not settle these ${docLabel}s.`); return; }
      // What the TDS register said about an advance this payment left (POST-B-170), in the sentences the Payments screen shows. The dialog
      // stays with them until it is closed; with none it closes as before.
      const notes = topLevelNotesFrom(res.data?.purchase_payment).map((n) => n.text);
      if (notes.length > 0) { setRecordedNotes(notes); return; }
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : `Could not settle these ${docLabel}s.`);
    } finally {
      // One release covering all three exits. The success path never lowered
      // it at all, which was harmless only because onDone() unmounts this
      // modal — a fact this function should not have to rely on.
      setSaving(false);
    }
  }

  if (recordedNotes) {
    return (
      <Modal title="Payment recorded" note={<>{txn.description} · {fmt(txnAmount)} debit</>} onClose={onDone} maxWidthClass="max-w-lg"
        footer={<Button variant="plain" size="none" onClick={onDone} className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover">Close</Button>}>
        <Callout tone="note" title="The payment is recorded. About the tax withheld on it:">
          {recordedNotes.map((n) => <p key={n} className="mt-1">{n}</p>)}
        </Callout>
      </Modal>
    );
  }

  return (
    <Modal
      title={`Settle ${docLabel}s`}
      note={<>{txn.description} · {fmt(txnAmount)} {isCredit ? "credit" : "debit"}</>}
      // A request in flight ignores Escape, a click outside and the X as it ignores Cancel (the shared dialog's rule since POST-A-130).
      onClose={() => { if (!saving) onClose(); }}
      maxWidthClass="max-w-lg"
      footer={
        <>
          <button onClick={onClose} disabled={saving} className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50">Cancel</button>
          <Button variant="plain" size="none" onClick={save} disabled={saving || checked.size === 0 || (!isForeign && remaining < 0)} className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-40">
            {saving ? "Settling…" : `Confirm allocation`}
          </Button>
        </>
      }
    >
      {modeSwitch && <div>{modeSwitch}</div>}
      <div className="space-y-3">
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">{isCredit ? "Customer" : "Vendor"} *</label>
          {isCredit ? (
            <CustomerLookup customers={parties} recent={recentParties} value={partyId} onChange={setPartyId} ariaLabel="Customer" placeholder={`Select customer…`} />
          ) : (
            <VendorLookup vendors={parties} recent={recentParties} value={partyId} onChange={setPartyId} ariaLabel="Vendor" placeholder={`Select vendor…`} />
          )}
          {partiesUnread && (
            <p role="alert" className="text-3xs text-state-problem mt-1">
              The list of {isCredit ? "customers" : "vendors"} could not be read, so none can be chosen. That is not a client with none: close this and open it again.
            </p>
          )}
          <p className="text-3xs text-ps-hint mt-1">All selected {docLabel}s must belong to this one {isCredit ? "customer" : "vendor"}.</p>
        </div>

        {partyId && (
          loadingDocs ? (
            <TransactionListSkeleton rows={3} />
          ) : docsUnread ? (
            <p role="alert" className="text-xs text-state-problem text-center py-6">
              The open {docLabel}s could not be read, so none are listed. That is not {isCredit ? "a customer" : "a vendor"} with none: choose the {isCredit ? "customer" : "vendor"} again to read them.
            </p>
          ) : docs.length === 0 ? (
            <p className="text-xs text-ps-hint text-center py-6">No open {docLabel}s for this {isCredit ? "customer" : "vendor"}.</p>
          ) : (
            <div className="border border-ps-border rounded-lg divide-y divide-ps-border">
              {docs.map((d) => (
                <div key={d.id} className="flex items-center gap-2 px-3 py-2">
                  <input aria-label={`Settle ${d.no}`} type="checkbox" checked={checked.has(d.id)} onChange={() => toggle(d)} className="h-3.5 w-3.5 rounded border-ps-disabled shrink-0" />
                  <div className="min-w-0 flex-1">
                    <p className="text-xs font-medium text-ps-ink truncate">{d.no}</p>
                    <p className="text-3xs text-ps-hint">{formatDate(d.date)} · Outstanding {money(d.open, d)}</p>
                  </div>
                  {checked.has(d.id) && d.currency !== "INR" && unitOf(d) !== null && (
                    <Button variant="plain" size="none" onClick={() => setAmounts((a) => ({ ...a, [d.id]: currencyInputFromMinor(d.open, unitOf(d) ?? 2) }))}
                      className="text-3xs text-link hover:underline shrink-0">All of it</Button>
                  )}
                  {checked.has(d.id) && (
                    <Input aria-label={`Amount to settle on ${d.no}`} placeholder={d.currency === "INR" ? undefined : d.currency}
                      type="number" min="0" step="0.01" value={amounts[d.id] ?? ""}
                      onChange={(e) => setAmounts((a) => ({ ...a, [d.id]: e.target.value }))}
                      size="sm" className="w-24 text-right font-mono px-2 py-1"
                    />
                  )}
                </div>
              ))}
            </div>
          )
        )}

        {/* TDS — receipts only. On a vendor payment the withholding is already
            inside the bill's net payable, so adding it here would double it. */}
        {isCredit && (
          <div>
            <label className="block text-xs font-medium text-ps-label mb-1">
              TDS withheld by the customer (₹)
            </label>
            <Input aria-label="TDS withheld by the customer (₹)"
              type="number" min="0" step="0.01" value={tds}
              onChange={(e) => setTds(e.target.value)}
              className="font-mono" placeholder="0.00" />
            <p className="text-3xs text-ps-hint mt-1">
              {tdsPaise > 0
                ? `Invoices totalling ${fmt(settlementCap)} can be settled from this ${fmt(txnAmount)} receipt — the ${fmt(tdsPaise)} withheld clears the receivable too.`
                : "Leave blank unless the customer deducted tax at source. Enter the amount deducted, not the rate."}
            </p>
          </div>
        )}

        {isForeign && checked.size > 0 && (
          <p className="rounded-lg bg-ps-bg px-3 py-2 text-xs text-ps-label">
            {given === null ? `Say how much ${currency} the bank's ${fmt(txnAmount)} ${isCredit ? "came from" : "paid"}.` : (
              <>
                The bank {isCredit ? "gave" : "took"} {fmt(txnAmount)} for {formatMoney(totalAllocatedPaise, currency ?? "INR", units[currency ?? ""] ?? null)}, which is Rs {given} to 1 {currency}.
                {" "}{Array.from(checked).map((id) => docs.find((d) => d.id === id)).filter((d): d is SplitDoc => !!d?.rate).map((d) => `${d.no} is in the books at Rs ${d.rate}.`).join(" ")}
                {" "}The difference is an exchange gain or loss.
              </>
            )}
          </p>
        )}

        {!isForeign && checked.size > 0 && (
          <div className={`rounded-lg px-3 py-2 text-xs ${remaining < 0 ? "bg-state-problem-surface text-state-problem" : "bg-ps-bg text-ps-label"}`}>
            Allocated {fmt(totalAllocatedPaise)} of {fmt(settlementCap)}
            {tdsPaise > 0 && ` (${fmt(txnAmount)} received + ${fmt(tdsPaise)} TDS)`}
            {remaining > 0 && ` — ${fmt(remaining)} will remain unallocated on the ${isCredit ? "receipt" : "payment"}.`}
            {remaining < 0 && (tdsPaise > 0 ? " — exceeds the receipt plus TDS." : " — exceeds the transaction amount.")}
          </div>
        )}
        {error && <p role="alert" className="text-xs text-state-problem bg-state-problem-surface rounded px-3 py-2">{error}</p>}
      </div>
    </Modal>
  );
}
