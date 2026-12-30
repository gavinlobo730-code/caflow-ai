"use client";

/**
 * The client Sales screen's Receipts tab (with its receipt form), in a file of its own and loaded when the tab is opened (POST-A-133). Moved unchanged
 * from `app/clients/[id]/sales/page.tsx`.
 */
import { PAYMENT_MODES } from "@/lib/payments/modes";
import { useState, useEffect, useCallback, useMemo } from "react";
import { recentFirst, useRecentPartyIds } from "@/lib/lookups/recentParties";
import { api } from "@/lib/api";
import { Plus, X, Upload } from "lucide-react";
import FinancialYearPicker from "@/components/FinancialYearPicker";
import { getSupabaseClient } from "@/lib/supabase/client";
import { PaymentAccountPicker } from "@/components/banking/PaymentAccountPicker";
import { ReversedMark } from "@/components/banking/ReversedMark";
import { ChequeReturnedModal, mayBeReturned } from "@/components/banking/ChequeReturnedModal";
import { postingAccountNotice } from "@/lib/accounting/postingAccountNotice";
import { selectAll } from "@/lib/supabase/selectAll";
import { fetchActiveBankAccounts } from "@/lib/banking/activeBankAccounts";
import { formatPaise, formatMoney } from "@/lib/services/formatting";
import { bpsFromPercentInput, paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { amountReader, currencyAmountHint } from "@/lib/money/currencyAmount";
import { DataTable } from "@/components/ui/data-table";
import type { Column, FilterDef } from "@/lib/table/types";
import { CustomerLookup } from "@/components/lookups/CustomerLookup";
import CsvImportModal from "@/components/LazyCsvImportModal";
import type { ImportResult, ImportRow } from "@/components/CsvImportModal";
import { importRowKeys, wasReplayed } from "@/lib/api/importRowKeys";
import AllocateReceiptModal from "@/components/sales/AllocateReceiptModal";
import ApplyForeignAdvanceModal from "@/components/allocation/ApplyForeignAdvanceModal";
import { AdvanceVoucherPanel } from "@/components/sales/AdvanceVoucherPanel";
import { unallocatedOf } from "@/lib/sales/receiptAllocation";
import { buildReceipts, RECEIPT_IMPORT_COLUMNS } from "@/lib/imports/mappers";
import { statedRate } from "@/lib/invoices/statedRate";
import { apiCall, apiGet, getAuthToken, fmt, STATUS_BADGE, type Customer, type SalesInvoice, type CurrencyOption, HELD_DIALOG_MS } from "@/lib/invoices/shared";
import { usePermissions } from "@/lib/auth/AuthContext";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { StateLookup } from "@/components/lookups/StateLookup";
import { Callout } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";
import { PapersButton } from "@/components/documents/RecordPapers";
import { DateInput } from "@/components/ui/date-input";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { DocumentRegistrationField, useDocumentRegistrations } from "@/components/invoices/DocumentRegistrationField";
import { registrationPayload, shownGstin } from "@/lib/invoices/documentRegistration";
import { useSaveKey } from "@/lib/api/saveKey";
import { Toast, fyRange, Receipt } from "@/components/sales/salesShared";
import { statusWords } from "@/lib/text/statusWords";
import { mainAction } from "@/lib/keys/onScreen";
import { useAsksForNew } from "@/lib/keys/useAsksForNew";

/** A receipt in a currency other than the rupee (POST-A-752). A receipt with no currency recorded is a rupee one, as the server writes it. */
function isForeignReceipt(r: Receipt): boolean {
  return Boolean(r.txn_currency) && r.txn_currency !== "INR";
}

// ── Receipts Tab ───────────────────────────────────────────────────────────

export default function Receipts({
  clientId,
  financialYear,
  onFinancialYearChange,
  openDoc,
}: {
  clientId: string;
  financialYear: string;
  onFinancialYearChange: (fy: string) => void;
  /** ACC-22 — the document a ledger drill-through arrived at, ringed in the
   *  table below. Null when the screen was opened any other way. */
  openDoc?: string | null;
}) {
  // Reversing a receipt asks `accounting` `approve`, a Partner's alone (POST-A-455).
  const mayReverse = usePermissions().can("accounting", "approve");
  const [receipts, setReceipts] = useState<Receipt[]>([]);
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [loading, setLoading] = useState(true);
  // True when the LAST receipt fetch failed (thrown OR a non-null PostgREST
  // error from selectAll, which never throws) rather than genuinely finding no
  // receipts — otherwise a failed load reads identically to an empty FY (M17).
  const [loadFailed, setLoadFailed] = useState(false);
  const [showForm, setShowForm] = useState(false);
  useAsksForNew(() => setShowForm(true));
  const [showImport, setShowImport] = useState(false);
  // SALES-14. PATCH /api/receipts/{id}/allocate has existed and been correct
  // since task H3 and no screen called it — so this table showed an
  // "Unallocated" column and an "Unallocated only" filter every month, and
  // offered no way to apply the money to the invoice it was for.
  const [allocating, setAllocating] = useState<Receipt | null>(null);
  const [vouchersFor, setVouchersFor] = useState<Receipt | null>(null);
  const [returnedFor, setReturnedFor] = useState<Receipt | null>(null);
  const [toast, setToast] = useState<{ msg: string; type: "success" | "error" } | null>(null);
  // POST-A-752. A foreign-currency receipt relieves each invoice at the invoice's own booked rate and books the gap from the rate the
  // money came in at to the foreign exchange account, so its Allocated and Unallocated do not add up to its Amount. The difference is
  // the server's own record (`fx_adjustments`, written with the receipt in one transaction, migration 781), served by the receipts API
  // and shown beside the two columns. `failed` keeps an unread difference apart from a nil one: the server writes no record for a nil.
  const [fx, setFx] = useState<{ byReceipt: Map<string, number>; failed: boolean }>({ byReceipt: new Map(), failed: false });

  const load = useCallback(async () => {
    setLoading(true);
    setLoadFailed(false);
    const supabase = getSupabaseClient();
    const { start, end } = fyRange(financialYear);

    try {
      const [{ data: recData, error: recError }, { data: custData }] = await Promise.all([
        selectAll(() => supabase
          .from("receipts")
          // tds_paise and unallocated_paise: the SETTLEMENT value is amount +
          // customer-deducted TDS (a §194J receipt of ₹98,000 cash + ₹2,000 TDS
          // settles ₹1,00,000 of invoices), and unallocated_paise is what the
          // server actually recorded rather than a subtraction done here.
          // Every column, so a column the database gained with this release cannot make the whole list fail while the release is going out.
          .select("*, customers(name)")
          .eq("client_id", clientId)
          .gte("receipt_date", start)
          .lte("receipt_date", end)
          .order("receipt_date", { ascending: false })
          .order("id")),
        selectAll(() => supabase
          .from("customers")
          .select("id, name, gstin, state_code, pan, tan, email, phone, city, state, opening_balance_paise, credit_days, is_active")
          .eq("client_id", clientId)
          .eq("is_active", true)
          .order("name")
          .order("id")),
      ]);
      // selectAll returns the PostgREST error without throwing — surface it so
      // a failed fetch isn't rendered as an empty FY (audit M17).
      if (recError) throw recError;

      const mapped: Receipt[] = ((recData ?? []) as unknown as Array<
        Receipt & { customers: { name: string } | null }
      >).map((r) => ({
        ...r,
        customer_name: r.customers?.name ?? "—",
      }));

      setReceipts(mapped);
      // The realised exchange differences, asked of the server only where a receipt in view is in a foreign currency. The browser
      // reads no FX record table (POST-A-299): the server reads `fx_adjustments` under the caller's own client scope.
      if (mapped.some(isForeignReceipt)) {
        const byReceipt = new Map<string, number>();
        let failed = false;
        try {
          const res = await apiGet(`/api/receipts/exchange-differences?client_id=${encodeURIComponent(clientId)}`, await getAuthToken());
          const rows = (res.data as { differences?: unknown } | null)?.differences;
          if (!res.success || !Array.isArray(rows)) failed = true;
          else for (const row of rows as Array<{ receipt_id?: unknown; base_delta_paise?: unknown }>) {
            if (typeof row.receipt_id === "string" && typeof row.base_delta_paise === "number") byReceipt.set(row.receipt_id, row.base_delta_paise);
          }
        } catch {
          failed = true;
        }
        setFx({ byReceipt, failed });
      } else {
        setFx({ byReceipt: new Map(), failed: false });
      }
      setCustomers((custData as Customer[]) ?? []);
    } catch {
      setReceipts([]);
      setFx({ byReceipt: new Map(), failed: false });
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId, financialYear]);

  useEffect(() => { load(); }, [load]);

  function showToast(msg: string, type: "success" | "error") {
    setToast({ msg, type });
    setTimeout(() => setToast(null), 4000);
  }

  /** Reverse a receipt (task #102): rolls back its invoice allocation(s) and
   * reverses its posted journal server-side. Partner-only on the backend
   * (accounting.approve) — the frontend just calls it and surfaces whatever
   * error string comes back. */
  async function reverseReceipt(r: Receipt) {
    const ok = await confirmDialog({
      title: `Reverse ${r.receipt_no}?`,
      message:
        "This reverses the receipt's posted journal entry and rolls back its invoice allocation(s) — " +
        "the invoice(s) it settled become outstanding again. The receipt stays on record as reversed. This cannot be undone.",
      confirmLabel: "Reverse Receipt",
      danger: true,
    });
    if (!ok) return;
    try {
      const token = await getAuthToken();
      const result = await apiCall(`/api/receipts/${r.id}/reverse`, "POST",
        { reversal_date: todayIstISO() }, token, { timeoutMs: HELD_DIALOG_MS });
      if (!result.success) throw new Error(result.error ?? "Failed to reverse receipt");
      showToast(`${r.receipt_no} reversed — journal and allocations rolled back`, "success");
      load();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Failed to reverse receipt", "error");
    }
  }

  /** Bulk-import unallocated receipts through the EXISTING /api/receipts/ endpoint. */
  // POST-A-620: each row carries a key made from the row itself, so running the same file again (after an answer that never arrived,
  // or a page closed half way) makes no second receipt: the server returns the first answer and says it is a replay, and the row is
  // reported as made by the earlier run rather than counted again.
  async function handleImport(rows: ImportRow[]): Promise<ImportResult> {
    const { records, errors } = buildReceipts(rows, clientId, customers);
    const token = await getAuthToken();
    const keys = await importRowKeys("receipt", clientId, records);
    let imported = 0;
    const already: string[] = [];
    // The row in a person's words: the customer's name and the day, never the customer's id.
    const rowWords = (r: (typeof records)[number]) =>
      `Receipt from "${customers.find((c) => c.id === r.customer_id)?.name ?? "a customer"}" on ${formatDate(r.receipt_date)}`;
    for (const [i, rec] of records.entries()) {
      const result = await apiCall("/api/receipts/", "POST", rec, token, { saveKey: keys[i] });
      if (!result.success) errors.push(`${rowWords(rec)}: ${result.error ?? "failed to create"}`);
      else if (wasReplayed(result.data)) already.push(rowWords(rec));
      else imported++;
    }
    if (imported > 0) load();
    return { imported, errors, skipped: already.length, skippedDetail: already };
  }

  // ── DataTable columns / filters ───────────────────────────────────────────
  const anyForeign = useMemo(() => receipts.some(isForeignReceipt), [receipts]);
  const columns: Column<Receipt>[] = useMemo(() => [
    { key: "receipt_no", header: "Receipt No", accessor: (r) => r.receipt_no, searchable: true, sortable: true, sticky: true, hideable: false,
      render: (r) => <span className="font-mono font-medium text-ps-ink">{r.receipt_no}<ReversedMark row={r} phoneOnly /></span> },
    { key: "receipt_date", header: "Date", accessor: (r) => r.receipt_date, sortable: true,
      render: (r) => <span className="text-ps-label whitespace-nowrap">{formatDate(r.receipt_date)}</span> },
    { key: "customer_name", header: "Customer", accessor: (r) => r.customer_name ?? "", searchable: true,
      render: (r) => <span className="text-ps-body">{r.customer_name}</span> },
    { key: "amount_paise", header: "Amount", accessor: (r) => r.amount_paise, sortable: true, align: "right", exportValue: (r) => formatPaise(r.amount_paise),
      render: (r) => <span className="font-mono font-semibold text-ps-ink">{fmt(r.amount_paise)}</span> },
    { key: "payment_mode", header: "Mode", accessor: (r) => r.payment_mode, searchable: true,
      render: (r) => (
        <div className="flex flex-col items-start gap-0.5">
          <span className="px-1.5 py-0.5 rounded-full text-3xs font-medium bg-ps-muted text-ps-label uppercase">
            {r.payment_mode}
          </span>
          {/* D14: a posting that could not be attributed to one of the
              client's own accounts went to the firm's GENERAL Bank ledger.
              The double entry is right and the sub-ledger is not, and until
              now nothing said so on any screen.

              VISIBLE TEXT, not a dot with a tooltip. A hover title is unread
              by a keyboard user, invisible in a screenshot and invisible on a
              printed list, and this is a thing the CA is meant to ACT on —
              open the receipt and set the account — rather than a footnote.
              The full sentence is the `title`, and the posting confirmation
              carries it in full at the moment it is cheapest to fix.

              The rule is `domain/accounting/payment_account.row_notice`; this
              is its pinned mirror, needed because this tab reads PostgREST
              and never sees the API's stamped answer. */}
          {postingAccountNotice(r.bank_account_id, r.payment_mode) && (
            <span
              className="text-3xs text-state-attention whitespace-nowrap"
              title={postingAccountNotice(r.bank_account_id, r.payment_mode) ?? undefined}
            >
              general ledger
            </span>
          )}
        </div>
      ) },
    { key: "allocated_paise", header: "Allocated", accessor: (r) => r.allocated_paise ?? 0, align: "right", exportValue: (r) => formatPaise(r.allocated_paise ?? 0),
      render: (r) => <span className="font-mono text-state-ready">{fmt(r.allocated_paise ?? 0)}</span> },
    { key: "unallocated_paise", header: "Unallocated", accessor: unallocatedOf, align: "right",
      exportValue: (r) => formatPaise(unallocatedOf(r)),
      render: (r) => <span className="font-mono text-state-attention">{fmt(unallocatedOf(r))}</span> },
    // POST-A-752: shown only when a foreign-currency receipt is in view. The figure is the server's record, a gain positive; a rupee
    // receipt has none, a foreign one with no record had none, and one whose record could not be read says so rather than a nil.
    // On a phone it is one of the card's details, not its main figure: the last right-aligned column would otherwise take that place
    // from Unallocated, which it has always held.
    ...(anyForeign ? [{ key: "fx_difference", header: "Exchange difference", accessor: (r: Receipt) => fx.byReceipt.get(r.id) ?? 0,
      align: "right" as const, card: "more" as const,
      exportValue: (r: Receipt) => !isForeignReceipt(r) ? "" : fx.failed && !fx.byReceipt.has(r.id) ? "not read" : formatPaise(fx.byReceipt.get(r.id) ?? 0),
      render: (r: Receipt) => {
        if (!isForeignReceipt(r)) return <span className="text-ps-hint">—</span>;
        const delta = fx.byReceipt.get(r.id);
        if (delta === undefined) {
          return fx.failed
            ? <span className="text-3xs text-state-attention whitespace-nowrap">not read</span>
            : <span className="font-mono text-ps-label">nil</span>;
        }
        return delta >= 0
          ? <span className="font-mono text-state-ready whitespace-nowrap">{fmt(delta)} gain</span>
          : <span className="font-mono text-state-problem whitespace-nowrap">{fmt(-delta)} loss</span>;
      } }] : []),
    { key: "is_reversed", header: "Status", accessor: (r) => (r.cheque_returned_on ? "Cheque returned" : r.is_reversed ? "Reversed" : "Active"),
      render: (r) => <ReversedMark row={r} /> },
  ], [anyForeign, fx]);

  const filters: FilterDef<Receipt>[] = useMemo(() => [
    { key: "unallocated", label: "Unallocated only", type: "boolean", accessor: (r) => unallocatedOf(r) > 0,
      trueLabel: "Unallocated", falseLabel: "Fully allocated" },
  ], []);

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      {toast && <Toast msg={toast.msg} type={toast.type} />}

      <div className="flex items-center justify-between">
        <p className="text-xs font-semibold text-ps-body">
          {receipts.length} receipt{receipts.length !== 1 ? "s" : ""} in FY {financialYear}
        </p>
        <div className="flex gap-2">
          <button
            onClick={() => setShowImport(true)}
            className="flex items-center gap-1.5 text-xs border border-ps-border text-ps-label px-3 py-1.5 rounded-lg hover:bg-ps-bg"
          >
            <Upload size={12} /> Import
          </button>
          <button
            onClick={() => setShowForm(true)}
            className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover"
          >
            <Plus size={12} /> Record Receipt
          </button>
        </div>
      </div>

      {showImport && (
        <CsvImportModal
          title="Import Receipts"
          columns={RECEIPT_IMPORT_COLUMNS}
          templateFilename="receipts-template.csv"
          onImport={handleImport}
          skippedHeading="Already recorded by an earlier run of this file (no second receipt was made):"
          onClose={() => setShowImport(false)}
        />
      )}

      {showForm && (
        <ReceiptForm
          clientId={clientId}
          customers={customers}
          onSaved={() => { setShowForm(false); load(); showToast("Receipt recorded", "success"); }}
          onCancel={() => setShowForm(false)}
        />
      )}

      {anyForeign && (
        <Callout tone={fx.failed ? "attention" : "note"}>
          On a foreign-currency receipt, Allocated is the receivable each invoice is relieved of at its own booked rate, while Amount and
          Unallocated are at the rate the money was received at. The gap is the exchange difference, booked to the foreign exchange
          account, so Allocated + Unallocated + Exchange difference is the Amount, with any TDS withheld added.
          {fx.failed && " The exchange differences could not be read just now, so a foreign-currency receipt shows \"not read\" until the list is refreshed."}
        </Callout>
      )}

      {/* Table — shared DataTable (search, sort, filters, pagination, export, prefs) */}
      <DataTable
        data={receipts}
        columns={columns}
        filters={filters}
        getRowId={(r) => r.id}
        highlightRowId={openDoc ?? null}
        loading={loading}
        onRefresh={load}
        searchPlaceholder="Search receipt no., customer, or mode…"
        initialSort={{ key: "receipt_date", dir: "desc" }}
        exportFilename="receipts"
        persistKey="sales.receipts"
        emptyTitle={`No receipts in FY ${financialYear}`}
        emptyDescription="A receipt records money a customer has paid and settles the invoices it covers."
        emptyAction={
          <EmptyStateActions>
            <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="Record Receipt"
              onClick={() => setShowForm(true)} />
            <EmptyStateAction requires={["accounting", "write"]} variant="secondary" icon={<Upload size={14} />} label="Import from CSV"
              onClick={() => setShowImport(true)} />
          </EmptyStateActions>
        }
        toolbarExtra={<FinancialYearPicker value={financialYear} onChange={onFinancialYearChange} />}
        error={loadFailed ? "Couldn't load receipts — the request failed or timed out." : null}
        onRetry={load}
        rowActions={(r) => (
          <div className="flex items-center gap-3">
            {/* A foreign receipt is only ever added to, so with nothing left of it there is nothing to apply. */}
            {!r.is_reversed && (!isForeignReceipt(r) || unallocatedOf(r) > 0) && (
              <button onClick={() => setAllocating(r)}
                className="text-2xs text-link hover:text-link-hover hover:underline">
                Apply
              </button>
            )}
            {/* Offered on a reversed receipt too: a voucher issued for it is still the document the customer holds. */}
            <button onClick={() => setVouchersFor(r)} className="text-2xs text-link hover:text-link-hover hover:underline">
              Vouchers
            </button>
            <PapersButton kind="receipt" recordId={r.id} label={r.receipt_no} />
            {mayReverse && !r.is_reversed && mayBeReturned(r.payment_mode) && (
              <button onClick={() => setReturnedFor(r)} className="text-2xs text-link hover:text-link-hover hover:underline whitespace-nowrap">
                Cheque returned
              </button>
            )}
            {mayReverse && !r.is_reversed && (
              <Button variant="plain" size="none" onClick={() => reverseReceipt(r)}
                className="text-2xs text-state-problem hover:text-state-problem/80 hover:underline">
                Reverse
              </Button>
            )}
          </div>
        )}
      />

      {vouchersFor && (
        <AdvanceVoucherPanel clientId={clientId} receiptId={vouchersFor.id} receiptNo={vouchersFor.receipt_no} onClose={() => setVouchersFor(null)} />
      )}
      {returnedFor && (
        <ChequeReturnedModal kind="receipt" onClose={() => setReturnedFor(null)}
          doc={{ id: returnedFor.id, no: returnedFor.receipt_no, date: returnedFor.receipt_date, amountPaise: returnedFor.amount_paise, tdsPaise: returnedFor.tds_paise ?? 0 }}
          onDone={(m) => { setReturnedFor(null); load(); showToast(m, "success"); }} />
      )}
      {allocating && isForeignReceipt(allocating) && (
        <ApplyForeignAdvanceModal kind="receipt" paidId={allocating.id} onClose={() => setAllocating(null)}
          onSaved={(msg) => { setAllocating(null); load(); showToast(msg, "success"); }} />
      )}
      {allocating && !isForeignReceipt(allocating) && (
        <AllocateReceiptModal
          receipt={allocating}
          clientId={clientId}
          onClose={() => setAllocating(null)}
          onSaved={(msg) => { setAllocating(null); load(); showToast(msg, "success"); }}
        />
      )}
    </div>
  );
}

// ── Receipt Form ───────────────────────────────────────────────────────────

function ReceiptForm({
  clientId,
  customers,
  onSaved,
  onCancel,
}: {
  clientId: string;
  customers: Customer[];
  onSaved: () => void;
  onCancel: () => void;
}) {
  // The key this form sends with its save (POST-B-279): a second press after a lost answer makes no second receipt.
  const saveKey = useSaveKey();
  const today = todayIstISO();
  const [customerId, setCustomerId] = useState("");
  // The customers this client invoiced most recently go to the top of the picker (POST-A-155); nothing is pre-selected.
  const recentCustomerIds = useRecentPartyIds(api.customers.recent, clientId, true);
  const recentCustomers = useMemo(() => recentFirst(recentCustomerIds, customers), [recentCustomerIds, customers]);
  const [receiptDate, setReceiptDate] = useState(today);
  // A date typed as text that is not a date reads as blank to the form; the
  // save has to know which it was (frontend_ux-19).
  const dates = useDateProblems();
  const [amount, setAmount] = useState("");
  // TDS THE CUSTOMER WITHHELD (SALES-07). `ReceiptIn.tds_paise` and
  // `receipt_service` have handled this since the model was written — the
  // journal is Dr Bank + Dr TDS Receivable / Cr Trade Receivables, and the
  // SETTLEMENT is amount + TDS — and this form never sent it. So a ₹1,00,000
  // invoice settled by a ₹90,000 receipt with ₹10,000 withheld under §194J
  // was recorded as ₹90,000 received, leaving ₹10,000 outstanding on an
  // invoice the customer has paid in full and no TDS Receivable to claim
  // credit for under §199.
  const [tds, setTds] = useState("");
  // The same tax in the receipt's currency, on a foreign receipt only (POST-B-339): it settles the invoice, and `tds` beside it is the
  // rupee credit as the certificate shows it. Two figures the CA has, and neither is worked out from the other.
  const [tdsForeign, setTdsForeign] = useState("");
  // WHAT THE RECEIPT WRITES OFF (POST-B-172): the rest of the invoices the customer will not pay, books-only, to Bad Debts or
  // Discount Allowed. No GST effect: reducing the tax on the supply is a credit note, a separate document.
  const [writeoff, setWriteoff] = useState("");
  const [writeoffKind, setWriteoffKind] = useState<"" | "bad_debt" | "discount">("");
  const [paymentMode, setPaymentMode] = useState("bank");
  // WHICH ACCOUNT THE MONEY WAS RECEIVED INTO (SALES-08). The API has accepted
  // ReceiptIn.bank_account_id since the model was written and this form never
  // sent it, so every receipt posted to one firm-wide Bank ledger regardless of
  // which of the client's accounts actually took the money.
  const [bankAccountId, setBankAccountId] = useState("");
  const [bankAccounts, setBankAccounts] = useState<{ id: string; bank_name: string; account_no: string }[]>([]);
  const [bankAccountsUnreadable, setBankAccountsUnreadable] = useState(false);
  // GSTR-1 TABLE 11A (migration 286). CGST s.13(2) charges tax on an advance
  // for SERVICES when it is received; Notification 66/2017-Central Tax removed
  // the charge for goods. So these fields are asked for only where the client
  // is marked as one whose advances bear tax — otherwise they would be three
  // more boxes on every receipt of every goods client, which is how a field
  // that matters stops being filled in.
  //
  // The columns have existed since migration 286 and gst_advance_service has
  // read them since; nothing ever wrote them, so Table 11 was empty for every
  // client on the platform.
  const [advanceTaxApplicable, setAdvanceTaxApplicable] = useState(false);
  // WHICH OF THE CLIENT'S GST REGISTRATIONS RECEIVED IT (POST-B-091, migration 795): offered only where the client holds two or
  // more; for a client whose advances bear tax it is the registration whose Table 11 declares the advance.
  const registrations = useDocumentRegistrations(clientId);
  const [registrationChoice, setRegistrationChoice] = useState<string | null>(null);
  const chosenRegistration = registrationChoice ?? shownGstin(registrations.list, null);
  const [clientStateCode, setClientStateCode] = useState("");
  const [advanceRate, setAdvanceRate] = useState("");
  const [advancePos, setAdvancePos] = useState("");

  useEffect(() => {
    if (!clientId) return;
    (async () => {
      const sb = getSupabaseClient();
      const [accounts, { data: cli }] = await Promise.all([
        // Asked of the server (POST-A-010), which asks the caller's Banking
        // permission; a refusal leaves the picker empty and says so.
        fetchActiveBankAccounts(clientId).catch(() => null),
        sb.from("clients")
          .select("gst_advance_tax_applicable, state_code")
          .eq("id", clientId)
          .maybeSingle(),
      ]);
      setBankAccounts(accounts ?? []);
      setBankAccountsUnreadable(accounts === null);
      const c = cli as { gst_advance_tax_applicable?: boolean | null; state_code?: string | null } | null;
      setAdvanceTaxApplicable(Boolean(c?.gst_advance_tax_applicable));
      setClientStateCode(c?.state_code ?? "");
      setAdvancePos((prev) => prev || (c?.state_code ?? ""));
    })();
  }, [clientId]);
  const [referenceNo, setReferenceNo] = useState("");
  const [openInvoices, setOpenInvoices] = useState<SalesInvoice[]>([]);
  // A read of the customer's open invoices that did not come is not a customer with none (POST-A-527): a receipt recorded now would be an advance.
  const [openInvoicesUnread, setOpenInvoicesUnread] = useState(false);
  const [allocations, setAllocations] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Multi-Currency (Phase 3 backend, UI added here). A receipt is either
  // wholly domestic or wholly foreign — the backend rejects allocating a
  // foreign receipt against an INR invoice or vice versa (currency
  // mismatch), so the open-invoice list below is filtered to the selected
  // currency to make that mismatch unreachable from the UI.
  const [currency, setCurrency] = useState("");
  const [exchangeRate, setExchangeRate] = useState("");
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
        const list = await apiGet(`/api/currencies?active_only=true`, token);
        if (!cancelled && list.success) setCurrencies((list.data as CurrencyOption[]) ?? []);
      } catch {
        // Best-effort: multi-currency is optional; on failure the form stays INR-only.
      }
    })();
    return () => { cancelled = true; };
  }, [clientId]);

  const isForeign = currency !== "" && currency !== "INR";
  const rateNum = parseFloat(exchangeRate);

  // How many decimals the currency has, null until the master has said, and the reader of every box in the receipt's own currency.
  const currencyUnit = isForeign ? currencies.find((c) => c.code === currency)?.minor_unit ?? null : 2;
  const readAmount = amountReader(isForeign, currencyUnit);

  function fmtAmt(paise: number): string {
    return isForeign ? formatMoney(paise, currency, currencyUnit) : fmt(paise);
  }

  // Load open invoices for selected customer, then keep only those in the
  // receipt's own currency (INR when domestic, matching code when foreign).
  useEffect(() => {
    if (!customerId) { setOpenInvoices([]); setOpenInvoicesUnread(false); return; }
    async function loadInvoices() {
      const supabase = getSupabaseClient();
      const { data, error } = await selectAll(() => supabase
        .from("client_sales_invoices")
        // `outstanding_paise` (migration 278, a GENERATED column: total +
        // debit notes − paid − credited) is what a CA allocates against.
        .select("id, invoice_no, invoice_date, total_paise, outstanding_paise, status, txn_currency, exchange_rate, txn_total, paid_txn")
        .eq("client_id", clientId)
        .eq("customer_id", customerId)
        .in("status", ["issued", "partially_paid"])
        .order("invoice_date")
        .order("id"));
      // The pager hands a failure back as `error` and does not throw.
      setOpenInvoicesUnread(!!error);
      setOpenInvoices(error ? [] : (data as SalesInvoice[]) ?? []);
    }
    loadInvoices();
  }, [customerId, clientId]);

  const visibleInvoices = openInvoices.filter(
    (inv) => (inv.txn_currency || "INR").toUpperCase() === (currency || "INR").toUpperCase()
  );

  // WHAT THE INVOICE STILL OWES, not what it was for (SALES-26). This showed
  // the invoice TOTAL and said so in its own comment, so a CA allocating a
  // receipt read the figure from before every earlier payment: a ₹5,00,000
  // invoice with ₹4,90,000 already received offered ₹5,00,000 to allocate
  // against, and the save path's over-allocation refusal was the only thing
  // between that and a wrong entry.
  //
  // INR takes `outstanding_paise` — migration 278's generated column, which is
  // total plus debit notes less paid less credited, so it already carries the
  // §34 notes. A FOREIGN receipt allocates in the invoice's own currency, and
  // there is no generated column in that unit, so it is txn_total − paid_txn;
  // that figure does NOT net a foreign-currency credit note, which is why the
  // INR path is not made to match it.
  function invoiceOutstanding(inv: SalesInvoice): number {
    if (isForeign) {
      return Math.max(0, (inv.txn_total ?? 0) - (inv.paid_txn ?? 0));
    }
    return inv.outstanding_paise ?? inv.total_paise;
  }

  // Integer paise through the exact parser, never Math.round(parseFloat(x)*100).
  // A receipt is cash the client actually banked: parseFloat("1,25,000") is 1,
  // so a CA recording a receipt the way Indian amounts are grouped would have
  // allocated one rupee against a 1.25 lakh invoice and left it looking unpaid.
  // null here means "not an amount", which the save path refuses below rather
  // than treating as zero.
  const amountPaise = readAmount(amount);
  const tdsPaise = paiseFromRupeeInput(tds || "0");
  const tdsForeignMinor = isForeign ? readAmount(tdsForeign) : 0;
  const writeoffPaise = paiseFromRupeeInput(writeoff || "0");
  // What can be applied against invoices. IT Act §198 deems the tax deducted
  // to be income received, and §199 gives the deductee credit for it — so the
  // customer who banked ₹90,000 and deposited ₹10,000 to the government has
  // discharged ₹1,00,000 of the invoice, and the settlement is the sum.
  // On a foreign receipt the sum is in its own currency, so the tax counted is the one given in that currency.
  const settlingTax = isForeign ? tdsForeignMinor : tdsPaise;
  const settlementPaise =
    amountPaise === null || settlingTax === null || writeoffPaise === null ? null : amountPaise + settlingTax + (isForeign ? 0 : writeoffPaise);
  // What the customer converted the tax at, for the CA to check the two figures against each other. Shown, never sent or used.
  const customersRate = isForeign && tdsPaise && tdsForeignMinor
    ? statedRate(tdsPaise, tdsForeignMinor, currencyUnit ?? 2) : null;
  const allocationPaise = Object.fromEntries(
    Object.entries(allocations).map(([id, v]) => [id, readAmount(v)]),
  ) as Record<string, number | null>;
  const badAllocation = Object.entries(allocationPaise).find(([, v]) => v === null)?.[0];
  const totalAllocated = Object.values(allocationPaise)
    .reduce<number>((s, v) => s + (v ?? 0), 0);

  async function handleSave() {
    if (dates.first) { dates.refuseWith(setError); return; }
    if (!customerId) { setError("Select a customer"); return; }
    if (tdsForeignMinor === null || (isForeign && (amountPaise === null || badAllocation))) {
      setError(currencyUnit === null ? `How ${currency} is counted could not be read, so its amounts cannot be. Reload the page and try again.`
        : `${amountPaise === null ? "The amount" : badAllocation ? "An allocation" : "The tax withheld"} is not an amount. ${currencyAmountHint(currency, currencyUnit)}`);
      return;
    }
    if (amountPaise === null) {
      setError("Amount must be a number of rupees, e.g. 125000 or 125000.50 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    if (badAllocation) {
      setError("An allocation is not an amount in rupees — enter it as 125000 or "
               + "125000.50 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    if (amountPaise <= 0) { setError("Amount must be greater than zero"); return; }
    if (tdsPaise === null) {
      setError("TDS must be a number of rupees, e.g. 10000 or 10000.50 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    // The server refuses it too. Said here as well so the CA sees which box is empty while it is still on the screen.
    if (isForeign && (tdsForeignMinor > 0) !== (tdsPaise > 0)) {
      setError(`Give the tax withheld twice: in ${currency}, which settles the invoice, and in rupees, as the certificate or Form 26AS shows it.`);
      return;
    }
    if (writeoffPaise === null) {
      setError("The amount written off must be a number of rupees, e.g. 2000 or 2000.50.");
      return;
    }
    if (writeoffPaise > 0 && !writeoffKind) {
      setError("Say whether the amount written off is a bad debt or a discount allowed.");
      return;
    }
    if (!receiptDate) { setError("Receipt date required"); return; }
    if (isForeign && (!exchangeRate.trim() || !(rateNum > 0))) {
      setError(`Enter a valid exchange rate for ${currency} → INR`);
      return;
    }

    setSaving(true); setError(null);
    try {
      const token = await getAuthToken();

      // Build allocations array for the API
      // Built from the SAME parsed figures the screen totalled, so what is
      // saved cannot differ from what the CA was shown adding up.
      const allocationsList = Object.entries(allocationPaise)
        .filter(([, v]) => (v ?? 0) > 0)
        .map(([invoiceId, v]) => ({
          sales_invoice_id: invoiceId,
          allocated_paise: v as number,
        }));

      const result = await apiCall(
        "/api/receipts/",
        "POST",
        {
          client_id: clientId,
          customer_id: customerId,
          receipt_date: receiptDate,
          amount_paise: amountPaise,
          ...(tdsPaise > 0 ? { tds_paise: tdsPaise } : {}),
          ...(isForeign && tdsForeignMinor > 0 ? { tds_txn: tdsForeignMinor } : {}),
          // Sent only when something is written off, with what it is; the server applies the rules (POST-B-172).
          ...(!isForeign && writeoffPaise > 0 ? { writeoff_paise: writeoffPaise, writeoff_kind: writeoffKind } : {}),
          payment_mode: paymentMode,
          bank_account_id: bankAccountId || undefined,
          reference_no: referenceNo.trim() || undefined,
          allocations: allocationsList.length > 0 ? allocationsList : undefined,
          currency: isForeign ? currency : undefined,
          exchange_rate: isForeign ? exchangeRate : undefined,
          // Table 11A. Sent only for a client whose advances bear tax. The
          // inter/intra split is NOT sent: it is derived, and it is derived on
          // the SERVER (domain/gst/place_of_supply.py), because IGST Act ss.7
          // and 8 are a statutory rule and this codebase keeps those out of the
          // browser.
          //
          // It used to be computed here as `advancePos !== clientStateCode`,
          // and the comment that stood in this place said the split was derived
          // "rather than asked as a third question" — which was the right
          // instinct on the wrong side of the wire. `clients.state_code` is
          // nullable, so for a client with none recorded that comparison was
          // true for every place of supply and EVERY advance was declared
          // inter-state: IGST in Table 11A where CGST and SGST were due, on a
          // return the CA files. The server can see the client's GSTIN, which
          // carries the state under CGST s.25, and refuses to decide when it
          // cannot — an advance whose treatment is undecided is named in the
          // advances report rather than defaulted.
          ...(advanceTaxApplicable && advanceRate !== "" && advancePos
            ? {
                gst_rate_bps: bpsFromPercentInput(advanceRate),
                place_of_supply: advancePos,
              }
            : {}),
          ...registrationPayload(registrations.list, chosenRegistration, null),
        },
        token
      , { timeoutMs: HELD_DIALOG_MS, saveKey: saveKey.current() });
      if (!result.success) throw new Error(result.error ?? "Failed to record receipt");
      saveKey.renew();

      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to record receipt");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="bg-white rounded-xl border border-ps-border p-5 space-y-4 shadow-sm">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-ps-ink">Record Receipt</h3>
        <button aria-label="Close the form" onClick={onCancel} className="text-ps-hint hover:text-ps-label"><X size={16} /></button>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-3 gap-3 max-sm:grid-cols-1">
        <div className="col-span-2 max-sm:col-span-1 lg:col-span-1">
          <label className="block text-xs font-medium text-ps-label mb-1">Customer *</label>
          <CustomerLookup
            customers={customers}
            recent={recentCustomers}
            value={customerId}
            onChange={setCustomerId}
            ariaLabel="Customer"
          />
        </div>
        <div>
          <label htmlFor="receipt-date" className="block text-xs font-medium text-ps-label mb-1">Receipt Date *</label>
          <DateInput
            id="receipt-date"
            value={receiptDate}
            onChange={setReceiptDate}
            onStateChange={dates.watch("receiptDate", "Receipt date")}
            className="w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">Amount ({isForeign ? currency : "₹"}) *</label>
          <input aria-label={`Amount (${isForeign ? currency : "₹"})`}
            type="number"
            min="0"
            step="0.01"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            placeholder="0.00"
            className="w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand text-right font-mono"
          />
        </div>
        {/* TDS THE CUSTOMER WITHHELD. On a foreign receipt it is asked for in both
            currencies, beside the exchange rate below (POST-B-339).
            The settlement is amount + TDS: §198 deems the tax deducted to be
            income received and §199 gives the deductee credit for it, so a
            customer who banked ₹90,000 and deposited ₹10,000 has settled the
            whole ₹1,00,000 invoice. */}
        {!isForeign && (
          <div>
            <label className="block text-xs font-medium text-ps-label mb-1">TDS withheld (₹)</label>
            <input aria-label="TDS withheld (₹)"
              type="number"
              min="0"
              step="0.01"
              value={tds}
              onChange={(e) => { setTds(e.target.value); setError(null); }}
              placeholder="0.00"
              className="w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand text-right font-mono"
            />
            <p className="mt-1 text-3xs text-ps-hint">
              {tdsPaise !== null && tdsPaise > 0 && amountPaise !== null
                ? `Settles ${fmtAmt(amountPaise + tdsPaise)} of invoices — the cash plus the tax deducted (IT Act §199).`
                : "What the customer deducted at source and paid to the government, if any."}
            </p>
          </div>
        )}
        {/* THE REST WRITTEN OFF (POST-B-172). Hidden on a foreign receipt, which the server refuses it on. */}
        {!isForeign && (
          <div>
            <label className="block text-xs font-medium text-ps-label mb-1">Write off the rest (₹, optional)</label>
            <div className="flex gap-2 max-sm:flex-col">
              <input aria-label="Amount written off (₹)" type="text" inputMode="decimal" autoComplete="off" value={writeoff}
                onChange={(e) => { setWriteoff(e.target.value); setError(null); }} placeholder="0.00"
                className="w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand text-right font-mono" />
              <select aria-label="What the amount written off is" value={writeoffKind}
                onChange={(e) => { setWriteoffKind(e.target.value as "" | "bad_debt" | "discount"); setError(null); }}
                className="w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand bg-white">
                <option value="">Choose…</option>
                <option value="bad_debt">A bad debt</option>
                <option value="discount">A discount allowed</option>
              </select>
            </div>
            <p className="mt-1 text-3xs text-ps-hint">
              For a shortfall the customer will not pay. It is booked to Bad Debts or Discount Allowed and changes no GST; to reduce the
              tax on the supply, raise a credit note instead. The whole receipt, with what is written off, is applied to invoices.
            </p>
          </div>
        )}
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">Payment Mode</label>
          <select aria-label="Payment Mode"
            value={paymentMode}
            onChange={(e) => setPaymentMode(e.target.value)}
            className="w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
          >
            {PAYMENT_MODES.map((m) => (
              <option key={m} value={m}>{m.toUpperCase()}</option>
            ))}
          </select>
        </div>
        {/* The SAME picker the two vendor-payment doors now use (ACC-03), so
            the "not specified" option cannot say one thing here and something
            neutral there — that sentence is the disclosure that the posting
            falls through to the firm's generic Bank ledger. Rows are passed in
            rather than re-fetched: this form already reads them alongside the
            client's own advance-tax flags in one round trip. */}
        <PaymentAccountPicker
          clientId={clientId}
          value={bankAccountId}
          onChange={setBankAccountId}
          label="Deposited Into"
          paymentMode={paymentMode}
          accounts={bankAccounts}
          accountsUnreadable={bankAccountsUnreadable}
        />
        <div>
          <label className="block text-xs font-medium text-ps-label mb-1">Reference No.</label>
          <input aria-label="Reference No."
            value={referenceNo}
            onChange={(e) => setReferenceNo(e.target.value)}
            placeholder="UTR / cheque no."
            className="w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
          />
        </div>
      </div>

      {/* GSTR-1 Table 11A — only for a client whose advances bear tax. CGST
          s.13(2) charges an advance for SERVICES when it is received;
          Notification 66/2017-Central Tax removed the charge for goods, so on
          most clients these three boxes would be noise on every receipt.

          The inter/intra split is DERIVED from the place of supply against the
          client's own state (IGST Act ss.7, 8) rather than asked — it is not an
          independent fact, and a third box a CA can contradict is a third box
          that gets it wrong. */}
      <DocumentRegistrationField id="receipt-registration" registrations={registrations} stored={null}
        value={chosenRegistration} onChange={setRegistrationChoice}
        note={advanceTaxApplicable ? "The registration whose GSTR-1 Table 11 declares this advance." : null} />
      {advanceTaxApplicable && (
        <div className="rounded-lg border border-state-attention-border bg-state-attention-surface px-3 py-2.5">
          <p className="text-2xs font-medium text-state-attention mb-2">
            Advance — GSTR-1 Table 11A
            <span className="ml-1 font-normal">
              Fill these in for any part of this receipt that is NOT settling an
              invoice. Without them the advance is recorded but cannot be
              declared: the rate and the place of supply are what the row is
              declared at, and neither can be guessed without guessing the tax.
            </span>
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">GST rate on the advance</label>
              <input aria-label="GST rate on the advance"
                value={advanceRate}
                onChange={(e) => setAdvanceRate(e.target.value)}
                inputMode="decimal"
                placeholder="18"
                className="w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
              />
              <p className="mt-1 text-3xs text-ps-hint">Per cent, e.g. 18.</p>
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Place of supply</label>
              <StateLookup
                placeOfSupply
                value={advancePos}
                onChange={setAdvancePos}
                placeholder="— Select —"
                ariaLabel="Place of supply for the advance"
              />
              {/* A PREVIEW of what the server will conclude, never the stored
                  answer — that is derived in domain/gst/place_of_supply.py from
                  the client's own GSTIN. Shown so a CA is not surprised, and
                  honest about the one case where nobody can decide. */}
              <p className={`mt-1 text-3xs ${advancePos && !clientStateCode ? "text-state-attention" : "text-ps-hint"}`}>
                {!advancePos
                  ? "Decides CGST+SGST against IGST."
                  : clientStateCode
                    ? (advancePos === clientStateCode
                        ? "Intra-state — CGST + SGST."
                        : "Inter-state — IGST.")
                    : "This client has no state recorded, so whether the advance is "
                      + "inter-state cannot be decided (IGST Act ss.7, 8) and Table 11A "
                      + "will report it undeclared. Record the client's GSTIN or state."}
              </p>
            </div>
          </div>
        </div>
      )}

      {/* Multi-Currency (Phase 3 backend, UI added here). A receipt settles
          against invoices in ONE currency only — the backend rejects mixing
          a foreign receipt with an INR invoice (and vice versa) — so this
          picker also drives which open invoices are offered for allocation
          below. */}
      {mcActive && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 max-sm:grid-cols-1">
          <div>
            <label className="block text-xs font-medium text-ps-label mb-1">Currency</label>
            <select aria-label="Currency"
              value={currency}
              onChange={(e) => { setCurrency(e.target.value); setExchangeRate(""); setAllocations({}); setTds(""); setTdsForeign(""); }}
              className="w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
            >
              <option value="">INR (default)</option>
              {currencies.filter((c) => c.code !== "INR").map((c) => (
                <option key={c.code} value={c.code}>
                  {c.code}{c.display_name ? ` — ${c.display_name}` : ""}
                </option>
              ))}
            </select>
          </div>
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
                className="w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand text-right font-mono"
              />
              <p className="mt-1 text-3xs text-ps-hint">
                Rate on the day cash was received — may differ from an invoice&apos;s booking rate; the
                difference posts as Realized FX Gain/Loss.
              </p>
            </div>
          )}
          {isForeign && (
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Indian TDS withheld ({currency})</label>
              <input aria-label={`Indian TDS withheld (${currency})`} type="text" inputMode="decimal" autoComplete="off" value={tdsForeign}
                onChange={(e) => { setTdsForeign(e.target.value); setError(null); }} placeholder="0.00"
                className="w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand text-right font-mono" />
              <p className="mt-1 text-3xs text-ps-hint">
                {tdsForeignMinor !== null && tdsForeignMinor > 0 && amountPaise !== null
                  ? `Settles ${fmtAmt(amountPaise + tdsForeignMinor)} of invoices, the money and the tax. Apply all of it below.`
                  : "What the customer deducted under Indian law. Tax another country deducted is not TDS and does not belong here."}
              </p>
            </div>
          )}
          {isForeign && (
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">The same tax in rupees</label>
              <input aria-label="The same tax in rupees" type="text" inputMode="decimal" autoComplete="off" value={tds}
                onChange={(e) => { setTds(e.target.value); setError(null); }} placeholder="0.00"
                className="w-full px-3 py-1.5 text-xs border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand text-right font-mono" />
              <p className="mt-1 text-3xs text-ps-hint">
                {customersRate
                  ? `That is ₹${customersRate} to 1 ${currency}, the customer's rate. This is the credit booked, so check it against the certificate.`
                  : "As the customer's certificate or Form 26AS shows it. It is the credit booked to TDS Receivable."}
              </p>
            </div>
          )}
        </div>
      )}

      {openInvoicesUnread && (
        <p role="alert" className="text-xs text-state-problem">
          This customer&apos;s open invoices could not be read, so none can be allocated here. That is not a customer with none: pick the customer
          again to read them before you record the receipt, or it is recorded as an advance.
        </p>
      )}
      {/* Allocate against open invoices */}
      {visibleInvoices.length > 0 && (
        <div className="space-y-2">
          <p className="text-xs font-medium text-ps-label">Allocate against open invoices (optional)</p>
          <div className="space-y-1.5">
            {visibleInvoices.map((inv) => (
              <div key={inv.id} className="flex items-center gap-3">
                <span className="text-xs text-ps-label flex-1">
                  {inv.invoice_no} — {formatDate(inv.invoice_date)} — {fmtAmt(invoiceOutstanding(inv))} due
                  {isForeign && inv.exchange_rate && (
                    <span className="ml-1 text-3xs text-ps-hint">(booked @ {inv.exchange_rate})</span>
                  )}
                  <span className={`ml-2 px-1.5 py-0.5 rounded-full text-3xs font-medium ${STATUS_BADGE[inv.status]}`}>
                    {statusWords(inv.status)}
                  </span>
                </span>
                <input aria-label={`Amount to apply to ${inv.invoice_no}`}
                  type="number"
                  min="0"
                  step="0.01"
                  value={allocations[inv.id] ?? ""}
                  onChange={(e) => setAllocations((prev) => ({ ...prev, [inv.id]: e.target.value }))}
                  placeholder={isForeign ? `${currency} 0.00` : "₹ 0.00"}
                  className="w-28 px-2 py-1 text-xs border border-ps-border rounded focus:outline-none focus:ring-1 focus:ring-brand text-right font-mono"
                />
              </div>
            ))}
          </div>
          {totalAllocated > 0 && (
            <p className="text-xs text-ps-label">
              Allocated: {fmtAmt(totalAllocated)}
              {/* Against the SETTLEMENT, not the cash. The server's own
                  over-allocation refusal is `amount + tds`, so measuring the
                  unallocated figure against the cash alone showed a receipt
                  with TDS as over-allocated on a screen the server would
                  accept.

                  With no readable amount there is no unallocated figure to show.
                  Printing one computed from a coerced zero would tell the CA
                  the whole receipt is unallocated, which is not what is wrong. */}
              {settlementPaise !== null && ` / Unallocated: ${fmtAmt(settlementPaise - totalAllocated)}`}
            </p>
          )}
        </div>
      )}

      {error && <Callout tone="problem">{error}</Callout>}
      <div className="flex gap-3 justify-end">
        <button onClick={onCancel} className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg">Cancel</button>
        <Button variant="plain" size="none" {...mainAction()}
          onClick={handleSave}
          disabled={saving}
          className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50"
        >
          {saving ? "Saving…" : "Record Receipt"}
        </Button>
      </div>
    </div>
  );
}
