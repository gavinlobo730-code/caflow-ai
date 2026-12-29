"use client";

/**
 * The client Purchases screen's Payments tab, in a file of its own and loaded when the tab is opened (POST-A-133). Moved unchanged from
 * `app/clients/[id]/purchases/page.tsx`.
 */
import { PAYMENT_MODES } from "@/lib/payments/modes";
import { usePermissions } from "@/lib/auth/AuthContext";
import { useState, useEffect, useCallback, useMemo } from "react";
import { Plus, AlertCircle, CheckCircle, Upload, X } from "lucide-react";
import { PaymentsImport } from "@/components/purchases/PaymentsImport";
import { RcmDocumentPanel } from "@/components/purchases/RcmDocumentPanel";
import { api } from "@/lib/api";
import { recentFirst, useRecentPartyIds } from "@/lib/lookups/recentParties";
import { topLevelNotesFrom } from "@/lib/purchases/registerNotes";
import { useAdvanceTax } from "@/lib/purchases/advanceTax";
import { tdsRatePayload } from "@/lib/purchases/tdsRate";
import { AdvanceTaxPanel } from "@/components/purchases/AdvanceTaxPanel";
import { TdsRateFields } from "@/components/purchases/TdsRateFields";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { amountReader, currencyAmountHint } from "@/lib/money/currencyAmount";
import { formatMoney } from "@/lib/services/formatting";
import { DataTable } from "@/components/ui/data-table";
import AllocatePaymentModal from "@/components/purchases/AllocatePaymentModal";
import ApplyForeignAdvanceModal from "@/components/allocation/ApplyForeignAdvanceModal";
import { unallocatedOf } from "@/lib/purchases/paymentAllocation";
import type { Column, FilterDef } from "@/lib/table/types";
import { VendorLookup } from "@/components/lookups/VendorLookup";
import { EntityLookup } from "@/components/lookups/EntityLookup";
import { PaymentAccountPicker } from "@/components/banking/PaymentAccountPicker";
import { ReversedMark } from "@/components/banking/ReversedMark";
import { ChequeReturnedModal, mayBeReturned } from "@/components/banking/ChequeReturnedModal";
import { postingAccountNotice } from "@/lib/accounting/postingAccountNotice";
import { Button } from "@/components/ui/button";
import { PapersButton } from "@/components/documents/RecordPapers";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { formatDate } from "@/lib/dates/format";
import { apiCall, apiGet, getAuthToken, HELD_DIALOG_MS } from "@/lib/invoices/shared";
import { useSaveKey } from "@/lib/api/saveKey";
import { fmt, fyRange, toDate, type CurrencyOption } from "@/components/purchases/purchasesShared";
import { mainAction } from "@/lib/keys/onScreen";
import { useAsksForNew } from "@/lib/keys/useAsksForNew";

// ── Payments ───────────────────────────────────────────────────────────────

interface PaymentRow {
  id: string;
  payment_no: string;
  payment_date: string;
  vendor_id: string;
  vendors?: { name: string };
  purchase_bill_id: string | null;
  amount_paise: number;
  payment_mode: string;
  reference_no: string | null;
  is_reversed?: boolean;
  /** The day the bank returned the cheque, and the bank's reason (POST-B-234). */
  cheque_returned_on?: string | null;
  cheque_return_reason?: string | null;
  /** D14 — which of the client's own accounts the money left, so the row can
   *  say when the posting fell back to the firm's general Bank ledger. Already
   *  arrives: this read is `select("*")`. */
  bank_account_id?: string | null;
  // Migration 358. §194/§195 charge at credit or payment, whichever is EARLIER,
  // so the unallocated (advance) part of a payment withholds. tds_base_paise is
  // what it was charged on, and it can be non-zero with tds_paise 0 — a sum that
  // counts toward the year's §194C aggregate without yet crossing it.
  tds_paise?: number | null;
  tds_base_paise?: number | null;
  tds_section?: string | null;
  // What this payment has put against bills, and what is still loose. Both
  // already arrive — the read is `select("*")` — and until 24-09-2026 nothing
  // rendered either, so a stranded advance was invisible once the payment was
  // saved. `unallocated_paise` is the SERVER's own figure, written by
  // create_payment_core and rewritten by update_allocations_core.
  allocated_paise?: number | null;
  unallocated_paise?: number | null;
  /** The currency it was paid in. What is left of one abroad is applied in that currency (POST-A-957). */
  txn_currency?: string | null;
}

const isAbroad = (p: PaymentRow) => !!p.txn_currency && p.txn_currency !== "INR";

export default function Payments({ clientId, financialYear, onFinancialYearChange, openDoc }: { clientId: string; financialYear: string; onFinancialYearChange: (fy: string) => void; openDoc?: string | null }) {
  // The key the payment form sends with its save (POST-B-279): made afresh each time the form opens, so a second press after a lost
  // answer makes no second payment, and the next payment is a save of its own.
  const saveKey = useSaveKey();
  // Reversing a payment asks `accounting` `approve`, a Partner's alone (POST-A-455).
  const { can: canDo } = usePermissions();
  const mayReverse = canDo("accounting", "approve");
  // Recording a payment and applying one to bills ask `accounting` `write` (a Manager or a Partner); both were drawn to an
  // Executive, whose `accounting` is read only (POST-A-455).
  const mayWriteBooks = canDo("accounting", "write");
  const [payments, setPayments] = useState<PaymentRow[]>([]);
  // CGST Act s.31(3)(g). Offered on every payment and never gated here: the
  // section carries no "unregistered" limb, and whether it reaches this
  // payment depends on what the payment settled — which the panel asks the
  // server. A payment it does not reach opens the panel and is told why.
  const [voucherFor, setVoucherFor] = useState<string | null>(null);
  /** The payment whose allocations are being edited. Holds the ROW rather
   *  than the id, because the modal needs the vendor and the amount and
   *  they are already here — a second fetch for a row the table has is the
   *  Singapore-to-Mumbai round trip this codebase keeps removing. */
  const [allocateFor, setAllocateFor] = useState<PaymentRow | null>(null);
  const [returnedFor, setReturnedFor] = useState<PaymentRow | null>(null);
  const [vendors, setVendors] = useState<{ id: string; name: string }[]>([]);
  // The suppliers this client billed against most recently go to the top of the picker (POST-A-155); nothing is pre-selected.
  const recentVendorIds = useRecentPartyIds(api.vendors.recent, clientId, true);
  const recentVendors = useMemo(() => recentFirst(recentVendorIds, vendors), [recentVendorIds, vendors]);
  const [openBills, setOpenBills] = useState<{
    id: string; our_reference: string; bill_no: string | null; net_payable_paise: number;
    // What is STILL PAYABLE — migration 278's generated column, read rather
    // than re-subtracted (CLAUDE.md: the formula lives once, in the schema),
    // and the same figure create_payment_core validates each allocation
    // against, so what the CA is offered and what the server accepts agree.
    outstanding_paise?: number | null;
    bill_date?: string | null;
    txn_currency?: string | null; exchange_rate?: string | null; txn_net_payable?: number | null;
  }[]>([]);
  // A read of the vendor's open bills that did not come is not a vendor with none (POST-A-527): the settle panel says it instead of "no open bills".
  const [openBillsUnread, setOpenBillsUnread] = useState(false);
  const [loading, setLoading] = useState(true);
  // See PurchaseBills.loadFailed (audit M17): a failed payments fetch must show a
  // retryable error, not the same ₹0 "Total Paid (FY)" + "No payments" empty state.
  const [loadFailed, setLoadFailed] = useState(false);
  const [showForm, setShowForm] = useState(false);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);

  const [vendorId, setVendorId] = useState("");
  const [billId, setBillId] = useState("");
  // ONE PAYMENT, SEVERAL BILLS (PUR-22) — bill id -> the rupees typed against
  // it, as text, because lib/money/rupeeInput is the only thing that turns a
  // typed amount into paise and it takes the string. An absent or blank entry
  // is "nothing against this bill", which is NOT the same as a typed 0.
  const [alloc, setAlloc] = useState<Record<string, string>>({});
  const [payDate, setPayDate] = useState(toDate());
  // A date typed as text that is not a date reads as blank to the form; the
  // save has to know which it was (frontend_ux-19).
  const dates = useDateProblems();
  const [amount, setAmount] = useState("");
  // A DISCOUNT THE SUPPLIER ALLOWED AT SETTLEMENT (POST-B-172): the rest of the bills ticked below, books-only to Discount Received.
  const [discount, setDiscount] = useState("");
  const [mode, setMode] = useState("bank");
  // WHICH ACCOUNT THE MONEY LEFT (ACC-03). `PurchasePaymentIn.bank_account_id`
  // has been accepted all along and neither vendor-payment door ever sent one,
  // so every payment posted to the firm's generic Bank ledger whichever of the
  // client's accounts it actually went out of — and the bank match queue,
  // settling the very statement line that names the account, did the same.
  const [payFromAccountId, setPayFromAccountId] = useState("");
  const [refNo, setRefNo] = useState("");

  // Multi-Currency (Phase 3 backend, UI added here). A foreign payment names the
  // one bill it settles, or none: it is then an advance, and the tax on it is
  // worked by the server and shown before the payment is saved (POST-B-136).
  const [currency, setCurrency] = useState("");
  const [exchangeRate, setExchangeRate] = useState("");
  // The rate the TDS on an advance to a supplier outside India is worked at, and its day, as the bill editor has them.
  const [tdsRate, setTdsRate] = useState("");
  const [tdsRateDay, setTdsRateDay] = useState("");
  const [mcActive, setMcActive] = useState(false);
  const [currencies, setCurrencies] = useState<CurrencyOption[]>([]);

  useEffect(() => {
    if (!clientId) return;
    let cancelled = false;
    (async () => {
      try {
        const token = await getAuthToken();
        const pol = await apiGet(`/api/currencies/policy?client_id=${clientId}`, token);
        if (cancelled) return;
        const active = Boolean(pol.success && (pol.data as { active?: boolean } | null)?.active);
        setMcActive(active);
        if (!active) return;
        // Direct Supabase, not /api/currencies — that endpoint is a plain
        // currencies-table select (domain/currency/currency_service.py:
        // list_currencies, no business logic); the policy check above is the
        // real server-side gate and stays backend-routed.
        const supabase = getSupabaseClient();
        const { data } = await supabase
          .from("currencies")
          .select("code, symbol, display_name, minor_unit, is_active")
          .eq("is_active", true)
          .order("code");
        if (!cancelled) setCurrencies((data as CurrencyOption[]) ?? []);
      } catch {
        // Best-effort: multi-currency is optional; on failure the form stays INR-only.
      }
    })();
    return () => { cancelled = true; };
  }, [clientId]);

  const isForeign = currency !== "" && currency !== "INR";
  const rateNum = parseFloat(exchangeRate);

  // How many decimals the currency has, null until the master has said, and the reader of the amount box in the payment's own currency.
  const currencyUnit = isForeign ? currencies.find((c) => c.code === currency)?.minor_unit ?? null : 2;
  const readAmount = amountReader(isForeign, currencyUnit);

  function fmtAmt(paise: number): string {
    return isForeign ? formatMoney(paise, currency, currencyUnit) : fmt(paise);
  }

  const visibleBills = openBills.filter(
    (b) => (b.txn_currency || "INR").toUpperCase() === (currency || "INR").toUpperCase()
  );

  function billDisplayAmt(b: { net_payable_paise: number; txn_net_payable?: number | null }): number {
    return isForeign ? (b.txn_net_payable ?? 0) : b.net_payable_paise;
  }

  // ── One payment, several bills (PUR-22) ──────────────────────────────────
  // Oldest first, which is both the order a practice settles in and the order
  // "Apply oldest first" fills.
  const allocatableBills = isForeign ? [] : [...visibleBills].sort(
    (a, b) => (a.bill_date ?? "").localeCompare(b.bill_date ?? ""));

  function billOpen(b: { outstanding_paise?: number | null; net_payable_paise: number }): number {
    // A bill loaded before migration 278 reached this deployment has no
    // column; falling back to net payable can only offer MORE than is open,
    // and the server refuses an over-allocation, so the CA sees a refusal
    // rather than a silent overpayment.
    return Number(b.outstanding_paise ?? b.net_payable_paise ?? 0);
  }

  /** Paise typed against one bill; null when the text is not an amount. */
  function allocPaise(billIdKey: string): number | null {
    const typed = (alloc[billIdKey] ?? "").trim();
    if (!typed) return 0;
    return paiseFromRupeeInput(typed);
  }

  const allocEntries = allocatableBills
    .map((b) => ({ bill: b, paise: allocPaise(b.id) }))
    .filter((e) => e.paise === null || e.paise > 0);
  const allocInvalid = allocEntries.some((e) => e.paise === null);
  const allocTotal = allocEntries.reduce((s, e) => s + (e.paise ?? 0), 0);
  const amountPaiseTyped = readAmount(amount);
  const discountPaise = paiseFromRupeeInput((discount || "0").trim());
  // What the payment settles: what is paid, plus a discount received (the server's own sum; this only shows it).
  const unallocatedPaise = (amountPaiseTyped ?? 0) + (discountPaise ?? 0) - allocTotal;

  /** What the save sends, and what the TDS preview asks about: one body, so the figure shown is the figure saved. */
  function paymentBody(amtPaise: number) {
    const allocations = isForeign ? [] : allocEntries.map((e) => ({
      purchase_bill_id: e.bill.id, allocated_paise: e.paise as number,
    }));
    return {
      client_id: clientId,
      vendor_id: vendorId,
      payment_date: payDate,
      amount_paise: amtPaise,
      payment_mode: mode,
      reference_no: refNo || undefined,
      bank_account_id: payFromAccountId || undefined,
      // The two shapes are mutually exclusive and the server refuses both
      // together: `purchase_bill_id` for the single foreign settlement,
      // `allocations` for INR. A payment with neither is a pure advance,
      // which §194/§195 charge at payment as the earlier event.
      purchase_bill_id: isForeign ? (billId || undefined) : undefined,
      allocations: allocations.length ? allocations : undefined,
      // Sent only when there is one; the server applies the rules (POST-B-172).
      ...(!isForeign && (discountPaise ?? 0) > 0 ? { discount_paise: discountPaise } : {}),
      currency: isForeign ? currency : undefined,
      exchange_rate: isForeign ? exchangeRate : undefined,
      ...tdsRatePayload({ drawn: isForeign && !billId && asksForTheTdsRate, rate: tdsRate, day: tdsRateDay, recorded: false }),
    };
  }
  // Whether the server said this supplier is outside India, kept while the next answer is on its way so the two boxes do not come and go.
  const [asksForTheTdsRate, setAsksForTheTdsRate] = useState(false);
  const askable = showForm && !!vendorId && !!payDate && (amountPaiseTyped ?? 0) > 0 && !allocInvalid && discountPaise !== null && unallocatedPaise >= 0
    && (!isForeign || rateNum > 0);
  const advanceTax = useAdvanceTax(askable ? paymentBody(amountPaiseTyped as number) : null);
  useEffect(() => {
    if (advanceTax.data) setAsksForTheTdsRate(advanceTax.data.asks_for_the_tds_rate);
  }, [advanceTax.data]);

  /** Fill the payment down the open bills, oldest first, until it runs out. */
  function applyOldestFirst() {
    let left = amountPaiseTyped ?? 0;
    if (left <= 0) return;
    const next: Record<string, string> = {};
    for (const b of allocatableBills) {
      if (left <= 0) break;
      const take = Math.min(left, billOpen(b));
      if (take <= 0) continue;
      // Paise -> the rupee text the box holds. Integer division and remainder,
      // never a float divide: 118000 paise is "1180.00", and 1e-2 arithmetic
      // on a bigint is how a rounding error gets into a settlement.
      next[b.id] = `${Math.trunc(take / 100)}.${String(take % 100).padStart(2, "0")}`;
      left -= take;
    }
    setAlloc(next);
  }

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    const supabase = getSupabaseClient();
    const { start, end } = fyRange(financialYear);
    try {
      const [pmtRes, vendorRes] = await Promise.all([
        selectAll(() => supabase
          .from("purchase_payments")
          .select("*, vendors(name)")
          .eq("client_id", clientId)
          .gte("payment_date", start)
          .lte("payment_date", end)
          .order("payment_date", { ascending: false })
          .order("id")),
        selectAll(() => supabase.from("vendors").select("id, name").eq("client_id", clientId).eq("is_active", true).order("name").order("id")),
      ]);
      setVendors(vendorRes.data ?? []);
      // M17: a failed payments fetch (thrown or non-null PostgREST error) must
      // surface as retryable, not read as an empty FY — otherwise real payments
      // render as ₹0 "Total Paid (FY)".
      if (pmtRes.error) throw pmtRes.error;
      setPayments((pmtRes.data as PaymentRow[]) ?? []);
    } catch {
      setPayments([]);
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId, financialYear]);

  useEffect(() => { load(); }, [load]);

  async function loadOpenBills(vId: string) {
    const supabase = getSupabaseClient();
    const { data, error } = await selectAll(() => supabase
      .from("purchase_bills")
      .select("id, our_reference, bill_no, net_payable_paise, outstanding_paise, bill_date, txn_currency, exchange_rate, txn_net_payable")
      .eq("client_id", clientId)
      .eq("vendor_id", vId)
      .in("status", ["received", "partially_paid"])
      .order("bill_date", { ascending: false })
      .order("id"));
    // The pager hands a failure back as `error` and does not throw.
    setOpenBillsUnread(!!error);
    setOpenBills(error ? [] : data ?? []);
    setBillId("");
    setAlloc({});
    // A discount settles the bills ticked for THIS supplier, so a new supplier starts without one (POST-B-172).
    setDiscount("");
    // Nor with the last one's rate for the tax: whether this supplier has one is the server's to say.
    setAsksForTheTdsRate(false); setTdsRate(""); setTdsRateDay("");
  }

  // Opening or closing the form starts it afresh: a refusal over the date is said in the banner at the top of the tab, and neither it nor
  // the date typed for the last payment may outlive the form it was said about.
  const [importing, setImporting] = useState(false);

  function openPaymentForm() { setMsg(null); setPayDate(toDate()); saveKey.renew(); setShowForm(true); }
  function closePaymentForm() { setMsg(null); setShowForm(false); }
  useAsksForNew(() => { if (mayWriteBooks) openPaymentForm(); });

  async function handleSave() {
    if (dates.first) { dates.refuseWith(setMsg, (text) => ({ type: "err" as const, text })); return; }
    // The box is marked "Date *" and a cleared box reports no problem, so "" went to the server as the payment's date, where the period
    // check raises on text that is not a date and the person got a failure with no sentence, for a payment that posts to the books.
    if (!payDate) { setMsg({ type: "err", text: "Date: enter the date the payment was made." }); return; }
    if (!vendorId) { setMsg({ type: "err", text: "Select a vendor" }); return; }
    const amtPaise = readAmount(amount);
    if (isForeign && amtPaise === null) {
      setMsg({ type: "err", text: currencyUnit === null ? `How ${currency} is counted could not be read, so its amounts cannot be. Reload the page and try again.`
        : `The amount is not an amount. ${currencyAmountHint(currency, currencyUnit)}` });
      return;
    }
    if (amtPaise === null) {
      setMsg({ type: "err", text: "Amount must be a number of rupees, e.g. 125000 or "
                                  + "125000.50 (commas only where an amount is usually grouped, as in 1,25,000)." });
      return;
    }
    if (amtPaise <= 0) { setMsg({ type: "err", text: "Amount must be positive" }); return; }
    if (isForeign && (!exchangeRate.trim() || !(rateNum > 0))) {
      setMsg({ type: "err", text: `Enter a valid exchange rate for ${currency} → INR` });
      return;
    }
    // PUR-22. The server refuses an over-allocation too (create_payment_core
    // checks the sum before it posts anything, then each bill against its live
    // outstanding), so this is the same refusal said sooner — not the rule.
    if (allocInvalid) {
      setMsg({ type: "err", text: "An allocation must be a number of rupees, e.g. 125000 or "
                                  + "125000.50 (commas only where an amount is usually grouped, as in 1,25,000)." });
      return;
    }
    if (discountPaise === null) {
      setMsg({ type: "err", text: "The discount received must be a number of rupees, e.g. 2000 or 2000.50." });
      return;
    }
    if (discountPaise > 0 && (isForeign || !allocEntries.length)) {
      setMsg({ type: "err", text: "A discount received is recorded against the bills it settles: tick the bills to pay." });
      return;
    }
    if (!isForeign && allocTotal > amtPaise + discountPaise) {
      setMsg({ type: "err", text: `Allocated ${fmt(allocTotal)} is more than the payment of `
                                  + `${fmt(amtPaise + discountPaise)}. Reduce an allocation, or raise the amount.` });
      return;
    }
    setSaving(true); setMsg(null);
    try {
      const token = await getAuthToken();
      const result = await apiCall(
        "/api/purchase-payments",
        "POST",
        paymentBody(amtPaise),
        token
      , { timeoutMs: HELD_DIALOG_MS, saveKey: saveKey.current() });
      if (!result.success) throw new Error(result.error ?? "Failed to record payment");
      saveKey.renew();

      // SAY WHAT WAS WITHHELD, IN THE ENGINE'S OWN WORDS. The server decides
      // whether any part of this payment is an advance (§194/§195 charge at
      // credit or payment, whichever is earlier) and how much it carries; the
      // browser holds none of the facts that decide it — not the section, not
      // the year's running aggregate, not the §206AA floor. So the sentence is
      // relayed, never composed here. Same rule as the bill editor's preview.
      const paid = result.data as { tds_paise?: number; tds_why?: string } | null;
      const withheld = Number(paid?.tds_paise ?? 0);
      // The SAME renderer the bill path uses (lib/purchases/registerNotes), so a
      // gap cannot be worded one way on a bill and another on an advance.
      const gapText = topLevelNotesFrom(result.data).map((n) => n.text).join(" ");
      setMsg({
        type: "ok",
        text: withheld > 0
          ? `Payment recorded. ${fmt(withheld)} withheld — ${paid?.tds_why ?? ""}${gapText ? " " + gapText : ""}`.trim()
          : `Payment recorded.${gapText ? " " + gapText : ""}`,
      });
      setShowForm(false);
      setVendorId(""); setBillId(""); setAlloc({}); setAmount(""); setDiscount(""); setRefNo(""); setMode("bank");
      setCurrency(""); setExchangeRate(""); setTdsRate(""); setTdsRateDay("");
      load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Save failed" });
    } finally {
      setSaving(false);
    }
  }

  const totalPaid = payments.reduce((s, p) => s + p.amount_paise, 0);

  /** Reverse a payment (task #102): rolls back its bill's outstanding and
   * reverses its posted journal server-side. Partner-only on the backend
   * (accounting.approve) — mirrors cancelBill's confirm/apiCall pattern. */
  async function reversePayment(p: PaymentRow) {
    const ok = await confirmDialog({
      title: `Reverse ${p.payment_no}?`,
      message:
        "This reverses the payment's posted journal entry and rolls back the linked bill's outstanding — " +
        "the bill becomes payable again. The payment stays on record as reversed. This cannot be undone.",
      confirmLabel: "Reverse Payment",
      danger: true,
    });
    if (!ok) return;
    try {
      const token = await getAuthToken();
      const result = await apiCall(`/api/purchase-payments/${p.id}/reverse`, "POST",
        { reversal_date: toDate() }, token, { timeoutMs: HELD_DIALOG_MS });
      if (!result.success) throw new Error(result.error ?? "Failed to reverse payment");
      setMsg({ type: "ok", text: `${p.payment_no} reversed — journal and bill outstanding rolled back` });
      load();
    } catch (err) {
      setMsg({ type: "err", text: err instanceof Error ? err.message : "Failed to reverse payment" });
    }
  }

  // ── DataTable columns (amount returns integer paise, right-aligned) ──────────
  const paymentColumns: Column<PaymentRow>[] = useMemo(() => [
    { key: "payment_no", header: "Payment No", accessor: (p) => p.payment_no, searchable: true, sticky: true, hideable: false,
      render: (p) => <span className="font-mono text-3xs text-ps-label">{p.payment_no}<ReversedMark row={p} phoneOnly /></span> },
    { key: "payment_date", header: "Date", accessor: (p) => p.payment_date, sortable: true,
      render: (p) => <span className="text-ps-label">{formatDate(p.payment_date)}</span> },
    { key: "vendor", header: "Vendor", accessor: (p) => p.vendors?.name ?? "", searchable: true,
      render: (p) => <span className="font-medium text-ps-ink">{p.vendors?.name ?? "—"}</span> },
    { key: "amount", header: "Amount", accessor: (p) => p.amount_paise, sortable: true, align: "right",
      render: (p) => <span className="font-mono font-semibold text-ps-ink">{fmt(p.amount_paise)}</span> },
    // The amount column is the sum CREDITED to the vendor; this is what was
    // held back out of it, and the two differ exactly on an advance. Shown
    // beside it rather than folded into it, because 26Q reports both.
    { key: "tds", header: "TDS Withheld", accessor: (p) => Number(p.tds_paise ?? 0), sortable: true, align: "right",
      render: (p) => Number(p.tds_paise ?? 0) > 0 ? (
        <span className="font-mono text-state-attention" title={`Section ${p.tds_section ?? ""} — deducted on the advance (credit or payment, whichever is earlier)`}>
          {fmt(Number(p.tds_paise))}
        </span>
      ) : <span className="text-ps-hint">—</span> },
    // WHAT IS STILL LOOSE. A vendor advance — left by a bank-match settlement
    // that exceeded the bills it was told about, or a payment recorded before
    // its bill existed — sat here unnamed and unfixable: the screen showed an
    // unallocated total only while a payment was being TYPED. The figure is
    // the server's own column, never a subtraction (see
    // `lib/purchases/paymentAllocation.unallocatedOf`).
    { key: "unallocated", header: "Unallocated", accessor: (p) => unallocatedOf(p), sortable: true, align: "right",
      render: (p) => unallocatedOf(p) > 0 ? (
        <span className="font-mono text-state-attention"
              title="Not yet applied to any bill — an advance. Use Apply to put it against one.">
          {fmt(unallocatedOf(p))}
        </span>
      ) : <span className="text-ps-hint">—</span> },
    { key: "payment_mode", header: "Mode", accessor: (p) => p.payment_mode, searchable: true,
      // D14 — the vendor-payment side of the same disclosure the Sales tab's
      // receipt rows carry. This read is `select("*")`, so `bank_account_id`
      // already arrives; the rule is `domain/accounting/payment_account.
      // row_notice` and this is its pinned mirror, needed because the read is
      // PostgREST and never sees the API's stamped `posting_account_notice`.
      render: (p) => (
        <div className="flex flex-col items-start gap-0.5">
          <span className="text-ps-label capitalize">{p.payment_mode}</span>
          {postingAccountNotice(p.bank_account_id, p.payment_mode) && (
            <span
              className="text-3xs text-state-attention whitespace-nowrap"
              title={postingAccountNotice(p.bank_account_id, p.payment_mode) ?? undefined}
            >
              general ledger
            </span>
          )}
        </div>
      ) },
    { key: "reference_no", header: "Reference", accessor: (p) => p.reference_no ?? "", searchable: true,
      render: (p) => <span className="text-3xs text-ps-hint">{p.reference_no ?? "—"}</span> },
    { key: "is_reversed", header: "Status", accessor: (p) => (p.cheque_returned_on ? "Cheque returned" : p.is_reversed ? "Reversed" : "Active"),
      render: (p) => <ReversedMark row={p} /> },
  ], []);

  const paymentFilters: FilterDef<PaymentRow>[] = useMemo(() => [
    { key: "vendor", label: "Vendor", type: "select", accessor: (p) => p.vendors?.name ?? "",
      options: vendors.map((v) => ({ value: v.name, label: v.name })) },
    { key: "payment_mode", label: "Mode", type: "select", accessor: (p) => p.payment_mode,
      options: PAYMENT_MODES.map((m) => ({ value: m, label: m })) },
    // The Sales tab has had this filter on receipts since SALES-14; the AP
    // side had neither the column nor the way to act on it.
    { key: "unallocated", label: "Unallocated", type: "select",
      accessor: (p) => (unallocatedOf(p) > 0 ? "Unallocated only" : "Fully applied"),
      options: [{ value: "Unallocated only", label: "Unallocated only" },
                { value: "Fully applied", label: "Fully applied" }] },
  ], [vendors]);

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      {msg && (
        <div className={`flex items-center gap-2 px-4 py-3 rounded-lg text-sm ${msg.type === "ok" ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem"}`}>
          {msg.type === "ok" ? <CheckCircle size={14} /> : <AlertCircle size={14} />}
          {msg.text}
          <button aria-label="Dismiss this message" onClick={() => setMsg(null)} className="ml-auto"><X size={13} /></button>
        </div>
      )}

      <div className="grid grid-cols-2 gap-3">
        <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
          <p className="text-3xs text-ps-label mb-1">Total Paid (FY)</p>
          <p className="text-lg font-bold text-ps-ink tabular-nums">{loadFailed ? "—" : fmt(totalPaid)}</p>
        </div>
        <div className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
          <p className="text-3xs text-ps-label mb-1">Transactions</p>
          <p className="text-lg font-bold text-ps-ink tabular-nums">{loadFailed ? "—" : payments.length}</p>
        </div>
      </div>

      <div className="flex items-center justify-between">
        <p className="text-xs font-semibold text-ps-body">Payments — FY {financialYear}</p>
      </div>

      {showForm && (
        <div className="bg-white rounded-xl border border-ps-border p-5 space-y-4 shadow-sm">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-ps-ink">Record Payment</h3>
            <button aria-label="Close the form" onClick={() => closePaymentForm()}><X size={16} className="text-ps-hint" /></button>
          </div>
          <div className="grid grid-cols-2 lg:grid-cols-3 gap-3 max-sm:grid-cols-1">
            <div className="col-span-2 max-sm:col-span-1 lg:col-span-1">
              <label className="block text-xs font-medium text-ps-label mb-1">Vendor *</label>
              <VendorLookup
                vendors={vendors}
                recent={recentVendors}
                value={vendorId}
                onChange={(id) => { setVendorId(id); if (id) loadOpenBills(id); }}
                ariaLabel="Vendor"
              />
            </div>
            {mcActive && (
              <div>
                <label className="block text-xs font-medium text-ps-label mb-1">Currency</label>
                <select aria-label="Currency"
                  value={currency}
                  onChange={(e) => { setCurrency(e.target.value); setExchangeRate(""); setBillId(""); }}
                  className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                >
                  <option value="">INR (default)</option>
                  {currencies.filter((c) => c.code !== "INR").map((c) => (
                    <option key={c.code} value={c.code}>
                      {c.code}{c.display_name ? ` — ${c.display_name}` : ""}
                    </option>
                  ))}
                </select>
              </div>
            )}
            {isForeign && (
              <div>
                <label className="block text-xs font-medium text-ps-label mb-1">Cash Exchange Rate *</label>
                <input aria-label="Cash Exchange Rate"
                  type="number"
                  min="0"
                  step="0.0001"
                  value={exchangeRate}
                  onChange={(e) => setExchangeRate(e.target.value)}
                  placeholder={`1 ${currency} = ? INR`}
                  className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand text-right font-mono"
                />
              </div>
            )}
            {isForeign && (
              <div>
                <label className="block text-xs font-medium text-ps-label mb-1">
                  Against Bill
                </label>
                <EntityLookup
                  items={visibleBills}
                  value={billId}
                  onChange={setBillId}
                  getId={(b) => b.id}
                  getLabel={(b) => b.our_reference ?? b.bill_no ?? "—"}
                  getSecondary={(b) => fmtAmt(billDisplayAmt(b))}
                  getSearchFields={(b) => [b.our_reference ?? "", b.bill_no ?? ""]}
                  placeholder="— None: paid before its bill —"
                  ariaLabel="Against bill"
                />
                <p className="mt-1 text-3xs text-ps-hint">
                  {openBillsUnread ? "This supplier's open bills could not be read, so none are listed. Pick the supplier again before you record the payment."
                    : "Pick the bill this pays, one per payment. Left blank, the payment is an advance, and the TDS on it is worked out below."}
                </p>
              </div>
            )}
            <div>
              <label htmlFor="vendor-payment-date" className="block text-xs font-medium text-ps-label mb-1">Date *</label>
              <DateInput id="vendor-payment-date" value={payDate} onChange={setPayDate} onStateChange={dates.watch("payDate", "Payment date")} className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Amount ({isForeign ? currency : "₹"}) *</label>
              <input aria-label={`Amount (${isForeign ? currency : "₹"})`} type="number" min="0" step="0.01" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="0.00" className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Mode</label>
              <select aria-label="Mode" value={mode} onChange={(e) => setMode(e.target.value)} className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand">
                {PAYMENT_MODES.map((m) => <option key={m}>{m}</option>)}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Reference No.</label>
              <input aria-label="Reference No." value={refNo} onChange={(e) => setRefNo(e.target.value)} placeholder="UTR / cheque no." className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
            </div>
            <PaymentAccountPicker
              clientId={clientId}
              value={payFromAccountId}
              onChange={setPayFromAccountId}
              label="Paid From"
              paymentMode={mode}
            />
          </div>

          {/* ONE PAYMENT, SEVERAL BILLS (PUR-22). A practice settles a month's
              supplier bills with one NEFT; six payments against one bank line
              means six fabricated references and six journal entries. What is
              not put against a bill is a vendor ADVANCE, and §194/§195 charge
              at credit or payment whichever is earlier, so the server
              withholds on the remainder — which is why it is shown. */}
          {!isForeign && vendorId && (
            <div className="border border-ps-border rounded-lg">
              <div className="flex items-center justify-between px-3 py-2 border-b border-ps-border bg-ps-bg rounded-t-lg">
                <p className="text-xs font-semibold text-ps-body">
                  Settle bills{allocatableBills.length ? ` (${allocatableBills.length} open)` : ""}
                </p>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={applyOldestFirst}
                    disabled={!allocatableBills.length || !((amountPaiseTyped ?? 0) > 0)}
                    className="text-2xs px-2.5 py-1 border border-ps-border bg-white rounded-md hover:bg-ps-muted disabled:opacity-40"
                  >
                    Apply oldest first
                  </button>
                  <button
                    type="button"
                    onClick={() => setAlloc({})}
                    disabled={!Object.keys(alloc).length}
                    className="text-2xs px-2.5 py-1 border border-ps-border bg-white rounded-md hover:bg-ps-muted disabled:opacity-40"
                  >
                    Clear
                  </button>
                </div>
              </div>
              {openBillsUnread ? (
                <p role="alert" className="px-3 py-3 text-2xs text-state-problem">
                  This vendor&apos;s open bills could not be read, so none are listed. That is not a vendor with none: pick the vendor again
                  to read them before you record the payment, or the whole payment is recorded as an advance.
                </p>
              ) : allocatableBills.length === 0 ? (
                <p className="px-3 py-3 text-2xs text-ps-hint">
                  This vendor has no open bills. The whole payment is recorded as an advance.
                </p>
              ) : (
                <div className="max-h-56 overflow-y-auto">
                  <table className="w-full text-xs">
                    <thead className="text-3xs uppercase tracking-wide text-ps-label">
                      <tr className="bg-ps-bg">
                        <th className="text-left font-medium px-3 py-1.5">Bill</th>
                        <th className="text-left font-medium px-3 py-1.5">Date</th>
                        <th className="text-right font-medium px-3 py-1.5">Open</th>
                        <th className="text-right font-medium px-3 py-1.5 w-36">Allocate (₹)</th>
                      </tr>
                    </thead>
                    <tbody>
                      {allocatableBills.map((b) => {
                        const open = billOpen(b);
                        const typed = alloc[b.id] ?? "";
                        const bad = typed.trim() !== "" && paiseFromRupeeInput(typed) === null;
                        return (
                          <tr key={b.id} className="border-t border-ps-border">
                            <td className="px-3 py-1.5 text-ps-ink">{b.our_reference ?? b.bill_no ?? "—"}</td>
                            <td className="px-3 py-1.5 text-ps-label">{formatDate(b.bill_date)}</td>
                            <td className="px-3 py-1.5 text-right tabular-nums text-ps-label">{fmt(open)}</td>
                            <td className="px-3 py-1.5 text-right">
                              <input
                                type="text"
                                inputMode="decimal"
                                value={typed}
                                onChange={(e) => setAlloc((a) => ({ ...a, [b.id]: e.target.value }))}
                                placeholder="0.00"
                                aria-label={`Allocate to ${b.our_reference ?? b.bill_no ?? "bill"}`}
                                aria-invalid={bad || undefined}
                                className={`w-32 px-2 py-1 text-xs border rounded-md text-right font-mono focus:outline-none focus:ring-2 focus:ring-brand ${bad ? "border-state-problem bg-state-problem-surface" : "border-ps-border"}`}
                              />
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
              {/* POST-B-172: a discount settles the rest of ticked bills, and the server refuses one with nothing allocated, so the box is
                  offered only where there are open bills to tick. */}
              {!openBillsUnread && allocatableBills.length > 0 && (
                <div className="flex items-center justify-between gap-3 px-3 py-2 border-t border-ps-border text-xs max-sm:flex-col max-sm:items-stretch">
                  <label className="text-ps-label" htmlFor="payment-discount-received">
                    Discount received (₹, optional)
                    <span className="block text-3xs text-ps-hint">
                      The rest of the ticked bills, which the supplier will not ask for. Booked to Discount Received; no GST changes.
                    </span>
                  </label>
                  <input id="payment-discount-received" aria-label="Discount received (₹)" type="text" inputMode="decimal" autoComplete="off"
                    value={discount} onChange={(e) => setDiscount(e.target.value)} placeholder="0.00"
                    className="w-32 max-sm:w-full px-2 py-1 text-xs border border-ps-border rounded text-right font-mono" />
                </div>
              )}
              <div className="flex items-center justify-between px-3 py-2 border-t border-ps-border text-xs">
                <span className="text-ps-label">Allocated</span>
                <span className="tabular-nums font-semibold text-ps-ink">{fmt(allocTotal)}</span>
              </div>
              <div className="flex items-center justify-between px-3 py-2 border-t border-ps-border text-xs rounded-b-lg">
                <span className="text-ps-label">
                  Unallocated {unallocatedPaise > 0 ? ((discountPaise ?? 0) > 0 ? "(with a discount, apply it all to bills)" : "(recorded as an advance)") : ""}
                </span>
                <span className={`tabular-nums font-semibold ${unallocatedPaise < 0 ? "text-state-problem" : "text-ps-ink"}`}>
                  {fmt(unallocatedPaise)}
                </span>
              </div>
              {unallocatedPaise < 0 && (
                <p className="px-3 pb-2 text-3xs text-state-problem">
                  More is allocated than the payment is for.
                </p>
              )}
            </div>
          )}

          <AdvanceTaxPanel tax={advanceTax} rateFields={isForeign && !billId && asksForTheTdsRate ? (
            <TdsRateFields noun="payment" currency={currency} billDate={payDate} rate={tdsRate} day={tdsRateDay} locked={false}
              onRate={setTdsRate} onDay={setTdsRateDay} onDayState={dates.watch("tdsRateDay", "Day of the rate for the TDS")} />
          ) : null} />

          <div className="flex gap-3 justify-end">
            <button onClick={() => closePaymentForm()} className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg">Cancel</button>
            <Button variant="plain" size="none" {...mainAction()} onClick={handleSave} disabled={saving} className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-40">{saving ? "Saving…" : "Record Payment"}</Button>
          </div>
        </div>
      )}

      {/* Payments table — shared DataTable (search, sort, filters, pagination, export, prefs) */}
      <DataTable
        data={payments}
        columns={paymentColumns}
        filters={paymentFilters}
        getRowId={(p) => p.id}
        highlightRowId={openDoc ?? null}
        loading={loading}
        error={loadFailed ? "Couldn't load payments — the request failed or timed out." : null}
        onRetry={load}
        onRefresh={load}
        searchPlaceholder="Search by payment no, vendor, mode, or reference…"
        initialSort={{ key: "payment_date", dir: "desc" }}
        exportFilename="purchase-payments"
        persistKey="purchases.payments"
        emptyTitle="No payments"
        emptyDescription={`No payment to a vendor is dated in FY ${financialYear}. A payment settles the bills it covers and clears them off what is owed.`}
        emptyAction={
          <EmptyStateActions>
            <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="Record Payment"
              onClick={() => openPaymentForm()} />
            <EmptyStateAction requires={["accounting", "write"]} icon={<Upload size={14} />} label="Import from a spreadsheet" onClick={() => setImporting(true)} />
          </EmptyStateActions>
        }
        toolbarExtra={
          <>
            <FinancialYearPicker value={financialYear} onChange={onFinancialYearChange} />
            {mayWriteBooks && <Button variant="outline" size="sm" className="gap-1.5" onClick={() => setImporting(true)}><Upload size={12} /> Import</Button>}
            {mayWriteBooks && (
              <button onClick={() => (showForm ? closePaymentForm() : openPaymentForm())} className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover"><Plus size={12} /> Record Payment</button>
            )}
          </>
        }
        rowActions={(p) => !p.is_reversed && (
          <div className="flex items-center justify-end gap-3">
            <button onClick={() => setVoucherFor(p.id)}
              className="text-2xs text-link hover:text-link-hover hover:underline whitespace-nowrap">
              Payment voucher
            </button>
            <PapersButton kind="supplier-payment" recordId={p.id} label={p.payment_no} />
            {unallocatedOf(p) > 0 && mayWriteBooks && (
              <button onClick={() => setAllocateFor(p)}
                className="text-2xs text-link hover:text-link-hover hover:underline whitespace-nowrap">
                Apply
              </button>
            )}
            {mayReverse && mayBeReturned(p.payment_mode) && (
              <button onClick={() => setReturnedFor(p)} className="text-2xs text-link hover:text-link-hover hover:underline whitespace-nowrap">
                Cheque returned
              </button>
            )}
            {mayReverse && (
              <Button variant="plain" size="none" onClick={() => reversePayment(p)}
                className="text-2xs text-state-problem hover:underline">
                Reverse
              </Button>
            )}
          </div>
        )}
      />

      {importing && <PaymentsImport clientId={clientId} vendors={vendors} onClose={() => setImporting(false)} onImported={load} />}

      {returnedFor && (
        <ChequeReturnedModal kind="payment" onClose={() => setReturnedFor(null)}
          doc={{ id: returnedFor.id, no: returnedFor.payment_no, date: returnedFor.payment_date, amountPaise: returnedFor.amount_paise, tdsPaise: returnedFor.tds_paise ?? 0 }}
          onDone={(m) => { setReturnedFor(null); setMsg({ type: "ok", text: m }); load(); }} />
      )}
      {allocateFor && isAbroad(allocateFor) && (
        <ApplyForeignAdvanceModal kind="payment" paidId={allocateFor.id} onClose={() => setAllocateFor(null)}
          onSaved={(m) => { setAllocateFor(null); setMsg({ type: "ok", text: m }); load(); }} />
      )}
      {allocateFor && !isAbroad(allocateFor) && (
        <AllocatePaymentModal
          payment={{
            id: allocateFor.id,
            payment_no: allocateFor.payment_no,
            vendor_id: allocateFor.vendor_id,
            vendor_name: allocateFor.vendors?.name,
            amount_paise: allocateFor.amount_paise,
            allocated_paise: allocateFor.allocated_paise ?? undefined,
            unallocated_paise: allocateFor.unallocated_paise ?? undefined,
          }}
          clientId={clientId}
          onClose={() => setAllocateFor(null)}
          onSaved={(m) => { setAllocateFor(null); setMsg({ type: "ok", text: m }); load(); }}
        />
      )}

      {voucherFor && (
        <RcmDocumentPanel
          clientId={clientId}
          kind="payment_voucher"
          purchasePaymentId={voucherFor}
          onClose={() => setVoucherFor(null)}
        />
      )}
    </div>
  );
}
