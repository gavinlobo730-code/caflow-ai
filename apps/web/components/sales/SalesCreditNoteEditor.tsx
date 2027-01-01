"use client";

/**
 * SalesCreditNoteEditor — dedicated create/edit experience for Sales Credit
 * Notes, mirroring SalesDebitNoteEditor's architecture (InvoiceWorkspaceLayout,
 * dirty-guard, live GST preview, per-line Unit, EntityLookup invoice picker).
 * No business logic is duplicated: totals shown here are a preview (lib/
 * invoices/gst.ts's previewTotals, matches credit_notes.py's
 * _compute_line_gst exactly — same rule as sales_invoices.py); the backend
 * remains authoritative and recomputes everything on save.
 *
 * Unlike a Sales Debit Note, a credit note DOES have a ceiling: it corrects
 * a supply's value and cannot be worth more than that supply (CGST Act §34;
 * the server refuses one that is). What the invoice still OWES is not that
 * ceiling (POST-A-585): goods sent back after the customer paid leave them in
 * credit, so the summary says what of the note is more than is owed and that
 * it stays as their credit.
 *
 * Deliberately mirrors the Sales Invoice baseline, not the Purchase Credit
 * Note: no attachment/upload section (the Sales Invoice editor has none
 * either — parity means matching the baseline, not exceeding it).
 *
 * Once issued, a credit note is immutable except `notes` (CGST Act §34 —
 * correct it with a fresh note, not an edit); there is deliberately no
 * Cancel/reversal path, unlike Sales Invoices.
 */
import { useState, useRef, useEffect, useMemo } from "react";
import { useInclusivePrices, type AmountsAre } from "@/components/invoices/useInclusivePrices";
import { AmountsAreNote, AmountsAreSwitch, InclusivePriceCell } from "@/components/invoices/AmountsAre";
import { recentFirst, useRecentPartyIds } from "@/lib/lookups/recentParties";
import { api } from "@/lib/api";
import { DocumentCostCentre, LineCostCentre, useCostCentres } from "@/components/journal/LineCostCentre";
import { NoteAgainstItsDocument, NoteCurrencyPanel } from "@/components/documents/NoteCurrencyPanel";
import { useNoteCurrency, type StoredNoteCurrency } from "@/lib/notes/useNoteCurrency";
import { withoutAmounts } from "@/lib/invoices/linesInCurrency";
import { withCentreOnEvery } from "@/lib/accounting/documentCentre";
import { Trash2, Plus, Loader2, AlertCircle } from "lucide-react";
import { InvoiceWorkspaceLayout } from "@/components/invoices/InvoiceWorkspaceLayout";
import { DocumentRegistrationField, useDocumentRegistrations } from "@/components/invoices/DocumentRegistrationField";
import { registrationPayload, shownGstin } from "@/lib/invoices/documentRegistration";
import { CustomerLookup } from "@/components/lookups/CustomerLookup";
import { EntityLookup } from "@/components/lookups/EntityLookup";
import { HsnLookup } from "@/components/lookups/HsnLookup";
import { ServiceCataloguePicker } from "@/components/lookups/ServiceCataloguePicker";
import { GoodsReturnedChoice } from "@/components/inventory/GoodsReturnedChoice";
import type { GoodsReturned } from "@/lib/inventory/goodsReturned";
import { serviceToLine, type ServiceCatalogueItem } from "@/lib/catalogue/service";
import { UQC_CODES } from "@/lib/constants/uqc";
import { hasChanges, useUnsavedChanges } from "@/lib/invoices/dirtyState";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { toNoteLinePayload } from "@/lib/invoices/lineItemPayload";
import { priceListRate } from "@/lib/sales/priceListRate";
import { chargeLabel, type ChargeKind } from "@/lib/invoices/charges";
import { ChargeKindSelect } from "@/components/invoices/ChargeCells";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import {
  apiCall, getAuthToken, cessInputsFromStored, fmt, gstRateOptions, gstRateToPercent, linesCarryCess,
  previewTotals, isValidLine,
  type Customer, type InvoiceLine,
} from "@/lib/invoices/shared";
import { editedChoice, editedText } from "@/lib/forms/editedValue";
import { validateSalesCreditNoteEditor } from "@/lib/sales/salesCreditNoteEditor";

import { todayIstISO } from "@/lib/dates/format";
import { Callout } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select, Textarea } from "@/components/ui/field";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { mainAction } from "@/lib/keys/onScreen";
import type { Body } from "@/lib/api/contract";
import { useTaxHeads } from "@/lib/gst/useTaxHeads";
import { gstRatePercentFromSelect, rateNotChosen } from "@/lib/invoices/rateChosen";
import { TaxHeadsChoice } from "@/components/gst/TaxHeadsChoice";
const EMPTY_LINE: InvoiceLine = { description: "", hsn_sac: "", qty: "1", rate: "", gst_rate: null, unit: "" };

type EditorLine = InvoiceLine & { _k: number; product?: ServiceCatalogueItem | null };

function todayISO(): string {
  return todayIstISO();
}

/** Open invoices this customer has — the "Against Invoice" picker. Filtered
 * (query-side) to non-draft, non-cancelled: a credit note corrects an
 * invoice that was actually issued (CGST Act §34), matching the same
 * status filter Sales Debit Note's "Against Invoice" picker applies. */
export interface OpenInvoiceOption {
  id: string;
  invoice_no: string;
  total_paise: number;
  paid_paise: number;
  credited_paise: number;
  debit_note_paise: number;
  txn_currency: string;
}

function invoiceOutstanding(inv: OpenInvoiceOption): number {
  return (inv.total_paise + (inv.debit_note_paise ?? 0)) - inv.paid_paise - (inv.credited_paise ?? 0);
}

/** Server line shape (from GET /api/credit-notes/{id}). */
export interface SalesCreditNoteLineDetail {
  id?: string;
  description: string;
  hsn_sac: string | null;
  quantity: number;
  unit?: string | null;
  rate_paise: number;
  gst_rate_bps: number;
  /** Compensation cess limbs (migration 615). A bigint may arrive as a string. */
  cess_rate_bps?: number | string | null;
  cess_specific_paise_per_unit?: number | string | null;
  service_catalogue_id?: string | null;
  cost_centre_id?: string | null;
  /** The charge on the invoice this line corrects (POST-B-199), or null on an ordinary line. */
  charge_kind?: ChargeKind | null;
}

export interface SalesCreditNoteDetail extends StoredNoteCurrency {
  id: string;
  customer_id: string;
  credit_note_no: string;
  credit_note_date: string;
  sales_invoice_id?: string | null;
  reason?: string | null;
  /** Whether the goods on the note physically came back (null = not stated). The server obeys it. */
  goods_returned?: boolean | null;
  is_interstate?: boolean;
  /** The client's GST registration it is issued under (POST-B-091); null is the main registration. */
  registration_gstin?: string | null;
  status: string;
  notes?: string | null;
  taxable_amount_paise?: number;
  cgst_paise?: number;
  sgst_paise?: number;
  igst_paise?: number;
  cess_paise?: number;
  total_gst_paise?: number;
  total_paise?: number;
  applied_paise?: number;
  journal_entry_id?: string | null;
  created_at?: string | null;
  /** CGST §34(2) — derived by the server on every read from the SUPPLY's own
   * financial year, never stored (it changes the day GSTR-9 is furnished). A
   * warning, not a bar: the note is still a lawful commercial credit, it just
   * cannot reduce output tax. The sentence is the server's; nothing here
   * decides when it appears. */
  section_34_2_warning?: string | null;
  lines: SalesCreditNoteLineDetail[];
}

function detailLinesToEditorLines(lines: SalesCreditNoteDetail["lines"]): EditorLine[] {
  return lines.map((l, i) => ({
    description: l.description ?? "",
    hsn_sac: l.hsn_sac ?? "",
    qty: String(l.quantity ?? 1),
    rate: String((l.rate_paise ?? 0) / 100),
    gst_rate: gstRateToPercent(l.gst_rate_bps),
    // Compensation cess (migration 615), rehydrated because a draft's save re-sends every line and the server derives the cess
    // from what is sent: a limb the editor did not carry would be a cess silently taken off a note nobody meant to change.
    ...cessInputsFromStored(l),
    unit: l.unit ?? "",
    serviceCatalogueId: l.service_catalogue_id ?? null,
    costCentreId: l.cost_centre_id ?? undefined,
    chargeKind: l.charge_kind ?? null,
    _k: i,
  }));
}

export function SalesCreditNoteEditor({
  clientId, clientName, customers, existing, duplicateSeed, onDone, onCancel,
}: {
  clientId: string;
  clientName?: string;
  customers: Customer[];
  /** Set → edit an existing draft/issued note (PATCH). Absent/null → create (POST). */
  existing?: SalesCreditNoteDetail | null;
  /** "Duplicate credit note" prefill — create mode only. sales_invoice_id is
   * deliberately NOT copied (see lib/sales/salesCreditNoteDuplicateSeed.ts). */
  duplicateSeed?: SalesCreditNoteDetail | null;
  onDone: (message: string) => void;
  onCancel: () => void;
}) {
  const today = todayISO();
  const isEdit = !!existing;
  // The customers this client invoiced most recently go to the top of the picker (POST-A-155); nothing is pre-selected.
  const recentCustomerIds = useRecentPartyIds(api.customers.recent, clientId, !isEdit);
  const recentCustomers = useMemo(() => recentFirst(recentCustomerIds, customers), [recentCustomerIds, customers]);
  const initialLines: EditorLine[] =
    existing && (existing.lines ?? []).length > 0 ? detailLinesToEditorLines(existing.lines)
    // A copy is against no document yet, so it is in rupees: amounts in another currency are not copied into it (POST-A-585).
    : duplicateSeed && (duplicateSeed.lines ?? []).length > 0
      ? ((duplicateSeed.txn_currency ?? "INR") === "INR" ? detailLinesToEditorLines(duplicateSeed.lines) : withoutAmounts(detailLinesToEditorLines(duplicateSeed.lines)))
    : [{ ...EMPTY_LINE, _k: 0 }];

  const [customerId, setCustomerId] = useState(existing?.customer_id ?? duplicateSeed?.customer_id ?? "");
  const [cnDate, setCnDate] = useState(existing?.credit_note_date ?? today);
  const [reason, setReason] = useState(existing?.reason ?? duplicateSeed?.reason ?? "");
  // A copy of a note does not copy its answer: whether goods came back is a fact about THIS return, asked again.
  const [goodsReturned, setGoodsReturned] = useState<GoodsReturned>(existing?.goods_returned ?? null);
  const isCopy = !!duplicateSeed;
  const [notes, setNotes] = useState(existing?.notes ?? "");
  const [invoiceId, setInvoiceId] = useState(existing?.sales_invoice_id ?? "");
  const [openInvoices, setOpenInvoices] = useState<OpenInvoiceOption[]>([]);
  // A read of the customer's invoices that did not come is not a customer with none (POST-A-527): the picker says so.
  const [openInvoicesUnread, setOpenInvoicesUnread] = useState(false);
  // Once issued, everything except notes is frozen — a correction goes
  // through a fresh note (CGST Act §34), not an edit (routers/
  // credit_notes.py's update_credit_note enforces this identically).
  const isLocked = isEdit && existing?.status !== "draft";
  // WHICH OF THE CLIENT'S GST REGISTRATIONS ISSUES IT (POST-B-091): the invoice's, for a note against one (the server records it
  // so and nothing is sent); the one chosen, for a note against none. Null until the person chooses.
  const registrations = useDocumentRegistrations(clientId);
  const storedRegistration = existing?.registration_gstin ?? null;
  const [registrationChoice, setRegistrationChoice] = useState<string | null>(null);
  const chosenRegistration = registrationChoice ?? shownGstin(registrations.list, storedRegistration);
  const registrationSent = invoiceId ? {} : registrationPayload(registrations.list, chosenRegistration, storedRegistration);
  const registrationOnCreate = invoiceId ? {} : registrationPayload(registrations.list, chosenRegistration, null);
  // IGST, or CGST with SGST: what the document it corrects or the two States say, unless the person says otherwise (POST-A-998).
  const heads = useTaxHeads({ clientId, side: "sale", partyId: customerId, documentId: invoiceId, registrationGstin: invoiceId ? "" : chosenRegistration ?? "",
    stored: existing ? { partyId: existing.customer_id ?? "", documentId: existing.sales_invoice_id ?? "", isInterstate: !!existing.is_interstate } : null });
  const { isInterstate } = heads;
  const [lines, setLines] = useState<EditorLine[]>(initialLines);
  const [priceNotice, setPriceNotice] = useState<string | null>(null);
  // Compensation cess reaches a handful of trades, so its two columns are revealed rather than always shown, and are on from the
  // start whenever the note already carries cess (migration 615), so the fields are never hidden from a note that has them.
  const costCentres = useCostCentres(clientId);
  const [showCess, setShowCess] = useState<boolean>(() => linesCarryCess(initialLines));
  const keyRef = useRef(initialLines.length);
  const nextKey = () => keyRef.current++;
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [attempted, setAttempted] = useState(false);
  // A date typed as text that is not a date reads as blank to the form; the
  // save has to know which it was (frontend_ux-19).
  const dates = useDateProblems();

  async function loadOpenInvoices(custId: string) {
    if (!custId) { setOpenInvoices([]); setOpenInvoicesUnread(false); return; }
    const supabase = getSupabaseClient();
    const { data, error } = await selectAll(() => supabase
      .from("client_sales_invoices")
      .select("id, invoice_no, total_paise, paid_paise, credited_paise, debit_note_paise, txn_currency")
      .eq("client_id", clientId)
      .eq("customer_id", custId)
      .in("status", ["issued", "partially_paid", "paid"])
      .order("invoice_date", { ascending: false })
      .order("id"));
    // The pager hands a failure back as `error` and does not throw.
    setOpenInvoicesUnread(!!error);
    setOpenInvoices(error ? [] : data ?? []);
  }

  useEffect(() => {
    if (customerId) loadOpenInvoices(customerId);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- load once for the initial customer (create from duplicate seed, or edit)
  }, []);

  // Rehydrate each existing line's Product/Service picker — same fix as
  // SalesDebitNoteEditor.tsx (detailLinesToEditorLines only keeps the id).
  useEffect(() => {
    // An edit, and ALSO a copy of a note (POST-A-371): a copy's lines carry only the item's id, and the question "did the goods come
    // back?" is asked only of a note whose lines name a good, which needs the item.
    if (!(isEdit && existing?.id) && !isCopy) return;
    const ids = Array.from(new Set(
      initialLines.map((l) => l.serviceCatalogueId).filter((id): id is string => !!id),
    ));
    if (!ids.length) return;
    let cancelled = false;
    (async () => {
      try {
        const supabase = getSupabaseClient();
        const { data } = await supabase
          .from("service_catalogue")
          .select("*")
          .eq("client_id", clientId)
          .in("id", ids);
        if (cancelled || !data?.length) return;
        const byId = new Map((data as ServiceCatalogueItem[]).map((s) => [s.id, s]));
        const withProducts = (prev: EditorLine[]): EditorLine[] =>
          prev.map((l) => (l.serviceCatalogueId && byId.has(l.serviceCatalogueId) && !l.product
            ? { ...l, product: byId.get(l.serviceCatalogueId) }
            : l));
        setLines(withProducts);
        initialSnapshot.current = { ...initialSnapshot.current, lines: withProducts(initialSnapshot.current.lines) };
      } catch {
        // Best-effort: a failed lookup just leaves those lines' pickers blank.
      }
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- mount-once per loaded note
  }, [isEdit, existing?.id, clientId, isCopy]);

  // ── Dirty detection ──────────────────────────────────────────────────────
  const initialSnapshot = useRef({
    customerId: existing?.customer_id ?? duplicateSeed?.customer_id ?? "",
    cnDate: existing?.credit_note_date ?? today,
    reason: existing?.reason ?? duplicateSeed?.reason ?? "",
    goodsReturned: (existing?.goods_returned ?? null) as GoodsReturned,
    notes: existing?.notes ?? "",
    invoiceId: existing?.sales_invoice_id ?? "",
    headsPicked: null as boolean | null,
    lines: initialLines,
    registrationChoice: null as string | null,
    rateBasis: existing?.rate_basis ?? null,
    booksRate: existing?.books_rate == null ? "" : String(existing.books_rate),
  });
  // THE NOTE IS IN ITS INVOICE'S CURRENCY (POST-A-585): read with the list it is picked from, or off the note itself while that list is being read.
  const picked = openInvoices.find((d) => d.id === invoiceId);
  const documentCurrency = !invoiceId ? "INR" : picked?.txn_currency ?? (invoiceId === existing?.sales_invoice_id ? existing.txn_currency : null) ?? "INR";
  const currency = useNoteCurrency({
    kind: "credit_note", clientId, documentId: invoiceId, currency: documentCurrency, noteDate: cnDate, stored: existing, locked: isLocked, lines,
    putLines: (change, opened) => {
      setLines(change);
      if (opened) initialSnapshot.current = { ...initialSnapshot.current, lines: change(initialSnapshot.current.lines) };
    },
  });
  const currentSnapshot = { customerId, cnDate, reason, goodsReturned, notes, invoiceId, headsPicked: heads.picked, lines, registrationChoice, rateBasis: currency.basis, booksRate: currency.rate };
  // The question is asked only of a note that names goods; a line's item says so. No rule here: the server decides what each answer does.
  const namesGoods = lines.some((l) => l.product?.kind === "good");
  const goodsAnswer = namesGoods && goodsReturned !== null ? goodsReturned : undefined;
  const dirty = hasChanges(initialSnapshot.current, currentSnapshot);
  const { confirmLeave } = useUnsavedChanges(dirty && !saving, undefined, confirmDialog);

  // ── Live preview totals + validation — total is NOT rupee-rounded (the
  // backend applies no round-off to a credit note, unlike a Sales Invoice).
  const totals = previewTotals(currency.linesRead, isInterstate, false);
  // No tax and no total is drawn while a line has no rate: 18% was what a new line started on (POST-A-998).
  const noRate = rateNotChosen(currency.linesRead, isValidLine);
  const withTax = (minor: number) => (noRate ? "—" : currency.money(minor));
  const validation = validateSalesCreditNoteEditor({ customerId, creditNoteDate: cnDate, lines: currency.linesRead });

  function onCustomerChange(id: string) {
    if (isEdit) return; // customer is part of the note's identity once created — same lock rationale as Sales Debit Note
    setCustomerId(id);
    setInvoiceId("");
    loadOpenInvoices(id);
  }

  function setLine(idx: number, patch: Partial<EditorLine>) {
    setLines((prev) => prev.map((l, i) => (i === idx ? { ...l, ...patch } : l)));
  }
  // "Amounts are" for the whole note (POST-A-587): each typed price including GST is worked back by the server, through the
  // route the invoice uses, on the per-line helper's terms: not on a note that is no longer a draft. Not stored: the note keeps the rate before GST.
  const [amountsAre, setAmountsAre] = useState<AmountsAre>("excluding");
  const inclusiveOffered = !isLocked && !currency.foreign;
  const inclusiveLines = useMemo(() => lines.map((l) => ({ _k: l._k, qty: l.qty, gstRatePercent: l.gst_rate,
    cessPercent: l.cessPercent, cessPerUnit: l.cessPerUnit })), [lines]);
  const inclusive = useInclusivePrices({
    clientId, documentKind: "invoice", active: inclusiveOffered && amountsAre === "including", lines: inclusiveLines,
    writeRate: (key, rate) => setLines((prev) => prev.map((l) => (l._k === key ? { ...l, rate } : l))),
  });
  const inclusiveOn = inclusiveOffered && amountsAre === "including";
  function removeLine(idx: number) {
    if (lines.length <= 1) return;
    setLines((prev) => prev.filter((_, i) => i !== idx));
  }
  /** Fills the line from the catalogue, then from the customer's price list where it has one (POST-B-205). */
  function onPickProduct(idx: number, item: ServiceCatalogueItem) {
    const prefill = serviceToLine(item);
    const key = lines[idx]?._k;
    setLine(idx, { ...prefill, ...(currency.foreign ? { rate: lines[idx]?.rate ?? "" } : {}), product: item, serviceCatalogueId: item.id });
    setPriceNotice(currency.foreign && prefill.rate ? `The catalogue's rate is in rupees, so it is not put on this note. Type the rate in ${currency.currency}.` : null);
    if (!customerId || currency.foreign || key === undefined) return;
    void priceListRate(clientId, customerId, item.id).then(({ rate, note }) => {
      if (rate !== null) setLines((prev) => prev.map((l) => (l._k === key && l.serviceCatalogueId === item.id && l.rate === prefill.rate ? { ...l, rate } : l)));
      setPriceNotice(note);
    });
  }
  // The invoice's freight, packing or insurance, corrected: an amount, at the code and rate the invoice charged it at.
  function addCharge() {
    setLines((prev) => [...prev, { ...EMPTY_LINE, qty: "1", chargeKind: "freight", _k: nextKey() }]);
  }
  function addLine() {
    setLines((prev) => [...prev, { ...EMPTY_LINE, _k: nextKey() }]);
  }

  // ── Save ─────────────────────────────────────────────────────────────────
  async function save() {
    // Re-entrancy guard, belt-and-braces alongside `disabled={busy}` below: a
    // fast double-click can fire this handler a second time before React has
    // re-rendered the button as disabled, and this endpoint has no
    // server-side idempotency check of its own — a genuine second POST
    // creates a genuine second credit note, confirmed live as two identical
    // ₹1,486 credit notes from what looked like one click.
    if (saving) return;
    setAttempted(true);
    if (dates.first) { dates.refuseWith(setError); return; }
    // A price including GST the server has not worked back is not a rate: nothing is saved on a guess (POST-A-587).
    const waiting = inclusive.unresolved();
    if (waiting.length) {
      setError(`The price including GST on line ${waiting.join(", ")} has not been worked back to a rate before GST yet. Wait for it, or correct what it says under the price.`);
      return;
    }
    const unready = isLocked ? null : currency.problem();
    if (unready) { setError(unready); return; }
    if (!isLocked && !validation.ok) {
      setError(validation.errors.customer ?? validation.errors.creditNoteDate ?? validation.errors.lines ?? "Fix the highlighted fields.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const token = await getAuthToken();
      const linePayload = currency.linesRead.filter(isValidLine).map(toNoteLinePayload);

      if (isEdit && existing) {
        const patchPayload = isLocked
          ? { notes: editedText(notes, existing.notes) }
          : {
              customer_id: customerId,
              credit_note_date: cnDate,
              // A DRAFT may take these two away (POST-A-399, the sixth slice): an emptied box that had a value on file is sent as null and the server clears it
              // on a draft. `x || undefined` sent nothing, so a note whose party was changed (which empties this box) went on pointing at the old party's document.
              sales_invoice_id: editedChoice(invoiceId, existing.sales_invoice_id),
              reason: editedText(reason, existing.reason),
              goods_returned: goodsAnswer,
              is_interstate: isInterstate,
              notes: editedText(notes, existing.notes),
              lines: linePayload,
              ...registrationSent,
              ...currency.answer,
            };
        const upd = await apiCall(`/api/credit-notes/${existing.id}`, "PATCH", patchPayload satisfies Body<"PATCH /api/credit-notes/{cn_id}">, token);
        if (!upd.success) throw new Error(upd.error ?? "Failed to update credit note");
      } else {
        const result = await apiCall(
          "/api/credit-notes/",
          "POST",
          {
            client_id: clientId,
            customer_id: customerId,
            credit_note_date: cnDate,
            sales_invoice_id: invoiceId || undefined,
            reason: reason.trim() || undefined,
            goods_returned: goodsAnswer,
            is_interstate: heads.said,
            // The box says "Internal notes" and the create used to leave it out, so a note typed on a new credit note was dropped without a word (POST-A-399); the server stores it now.
            notes: notes.trim() || undefined,
            lines: linePayload,
            ...registrationOnCreate,
            ...currency.answer,
          } satisfies Body<"POST /api/credit-notes/">,
          token,
        );
        if (!result.success) throw new Error(result.error ?? "Failed to create credit note");
      }
      onDone(isEdit ? "Credit note updated" : "Credit note saved as draft");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save credit note");
    } finally {
      setSaving(false);
    }
  }

  async function handleCancel() {
    if (await confirmLeave()) onCancel();
  }

  const busy = saving;
  const fieldErr = (msg?: string) => (!isLocked && attempted && msg ? <p className="mt-1 text-3xs text-state-problem">{msg}</p> : null);

  const toolbar = (
    <>
      <button onClick={handleCancel} disabled={busy} className="mr-auto text-xs px-3 py-1.5 text-ps-label hover:text-ps-body disabled:opacity-50">
        Cancel
      </button>
      <Button variant="plain" size="none" spinner={false} {...mainAction()} onClick={save} disabled={busy} className="text-xs px-3.5 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50 inline-flex items-center gap-1.5">
        {saving && <Loader2 size={12} className="animate-spin" />} {isEdit ? "Save Changes" : "Save Draft"}
      </Button>
    </>
  );

  const summary = (
    <div className="bg-white rounded-xl border border-ps-border p-4 space-y-2 text-xs shadow-sm">
      <p className="font-semibold text-ps-body">Summary{currency.foreign ? ` (${currency.currency})` : ""}</p>
      <Row label="Taxable value" value={currency.money(totals.taxable_paise)} />
      {isInterstate ? (
        <Row label="IGST" value={withTax(totals.igst_paise)} />
      ) : (
        <>
          <Row label="CGST" value={withTax(totals.cgst_paise)} />
          <Row label="SGST" value={withTax(totals.sgst_paise)} />
        </>
      )}
      {/* Its own row, below the GST heads and never folded into them: Compensation Act s.11(2) proviso. */}
      {totals.cess_paise > 0 && <Row label="Compensation cess" value={withTax(totals.cess_paise)} />}
      <p className="text-3xs text-ps-hint">
        {heads.unknown ? "Which GST applies is not known yet." : isInterstate ? "Interstate — IGST" : "Intra-state — CGST + SGST"}
      </p>
      <div className="flex justify-between font-semibold text-ps-ink border-t border-ps-border pt-1.5 mt-1">
        <span>Credit Note Total</span>
        <span className="font-mono">{withTax(totals.grand_total_paise)}</span>
      </div>
      {noRate && <p className="text-3xs text-state-attention">{noRate}</p>}
      {!isLocked && picked && (
        <NoteAgainstItsDocument kind="credit_note" note={currency} totals={totals} openPaise={invoiceOutstanding(picked)} />
      )}
      <p className="text-3xs text-ps-hint pt-1">
        Preview — GST is confirmed by the server on save.
      </p>
      {!isLocked && attempted && !validation.ok && (
        <div className="flex items-start gap-1.5 text-3xs text-state-problem bg-state-problem-surface rounded px-2 py-1.5">
          <AlertCircle size={12} className="mt-px shrink-0" />
          <span>{validation.errors.customer ?? validation.errors.creditNoteDate ?? validation.errors.lines}</span>
        </div>
      )}
    </div>
  );

  return (
    <InvoiceWorkspaceLayout
      breadcrumbs={[
        { label: clientName || "Client", href: `/clients/${clientId}` },
        { label: "Sales", href: `/clients/${clientId}/sales?tab=credit-notes` },
        { label: isEdit ? `Edit ${existing?.credit_note_no || "Credit Note"}` : "New Credit Note" },
      ]}
      title={isEdit ? `Edit ${existing?.credit_note_no || "Credit Note"}` : "New Credit Note"}
      statusPill={<span className="px-2 py-0.5 rounded-full text-3xs font-medium bg-ps-muted text-ps-label">{isEdit ? (existing?.status ?? "draft") : "Draft"}</span>}
      dirtyHint={dirty ? <span className="inline-flex items-center gap-1"><span className="h-1.5 w-1.5 rounded-full bg-state-attention" /> Unsaved changes</span> : undefined}
      toolbar={toolbar}
      summary={summary}
    >
      <div className="space-y-5">
        {/* Party + metadata */}
        <section className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
          <div className="grid grid-cols-2 lg:grid-cols-3 gap-3 max-sm:grid-cols-1">
            <div className="max-sm:col-span-2">
              <label className="block text-xs font-medium text-ps-label mb-1">Customer *</label>
              <CustomerLookup customers={customers} recent={recentCustomers} value={customerId} onChange={onCustomerChange} ariaLabel="Customer" disabled={isEdit} />
              {isEdit && <p className="mt-1 text-3xs text-ps-hint">Customer can&apos;t be changed once a credit note exists.</p>}
              {fieldErr(validation.errors.customer)}
            </div>
            <div className="max-sm:col-span-2">
              <label htmlFor="sales-cn-date" className="block text-xs font-medium text-ps-label mb-1">CN Date *</label>
              <DateInput id="sales-cn-date" value={cnDate} onChange={setCnDate} onStateChange={dates.watch("cnDate", "Credit note date")} disabled={isLocked}
                size="sm" />
              {!dates.problems.cnDate && fieldErr(validation.errors.creditNoteDate)}
              {isLocked && <p className="mt-1 text-3xs text-ps-hint">Frozen once issued — issue a fresh credit note to correct (CGST Act §34).</p>}
            </div>
            <div className="max-sm:col-span-2">
              <label className="block text-xs font-medium text-ps-label mb-1">Against Invoice (optional)</label>
              <EntityLookup
                items={openInvoices}
                value={invoiceId}
                onChange={setInvoiceId}
                getId={(i) => i.id}
                getLabel={(i) => i.invoice_no}
                getSecondary={(i) => `${fmt(invoiceOutstanding(i))} outstanding${i.txn_currency && i.txn_currency !== "INR" ? `, billed in ${i.txn_currency}` : ""}`}
                getSearchFields={(i) => [i.invoice_no]}
                clearable
                disabled={!customerId || isLocked}
                placeholder="— Standalone / Select invoice —"
                ariaLabel="Against invoice"
              />
              {openInvoicesUnread && (
                <p role="alert" className="mt-1 text-3xs text-state-problem">
                  The customer&apos;s invoices could not be read, so none can be chosen here. That is not a customer with none: pick the customer again to read them before you issue a standalone note.
                </p>
              )}
            </div>
            <DocumentRegistrationField id="sales-cn-registration" registrations={registrations} stored={storedRegistration}
              value={chosenRegistration} onChange={setRegistrationChoice} disabled={isLocked}
              follows={invoiceId ? "Recorded under the registration of the invoice it corrects: the tax it changes was declared in that registration's return." : null}
              note={isLocked ? "Frozen once issued (CGST Act §34)." : null} />
            <div className="col-span-2 max-sm:col-span-1">
              <label className="block text-xs font-medium text-ps-label mb-1">Reason</label>
              <Input aria-label="Reason" value={reason} onChange={(e) => setReason(e.target.value)} disabled={isLocked} placeholder="Goods returned / rate correction / excess billed"
                size="sm" />
            </div>
            {namesGoods && (
              <div className="col-span-2 max-sm:col-span-1 lg:col-span-3">
                <GoodsReturnedChoice kind="credit_note" value={goodsReturned} onChange={setGoodsReturned} disabled={isLocked} />
              </div>
            )}
            <div className="max-sm:col-span-2">
              <TaxHeadsChoice heads={heads} disabled={isLocked} />
            </div>
            <div className="col-span-2 max-sm:col-span-1 lg:col-span-3">
              <label className="block text-xs font-medium text-ps-label mb-1">Notes</label>
              <Textarea aria-label="Notes" value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Internal notes — not shown to the customer" rows={2}
                size="sm" />
            </div>
          </div>
        </section>

        <NoteCurrencyPanel note={currency} disabled={isLocked} noteDate={cnDate} />

        {/* Line items */}
        <section className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
          <div className="mb-2 flex items-center justify-between gap-3">
            <h2 className="whitespace-nowrap text-xs font-semibold text-ps-body">Line items</h2>
            {!isLocked && (
              <div className="flex flex-wrap items-center justify-end gap-x-4 gap-y-1">
                {inclusiveOffered && <AmountsAreSwitch id="scn-amounts-are" value={amountsAre} onChange={setAmountsAre} />}
                <label className="flex items-center gap-1.5 cursor-pointer select-none">
                <input
                    type="checkbox"
                    checked={showCess}
                    onChange={(e) => setShowCess(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-ps-border-strong accent-brand-dark"
                  />
                  <span className="text-2xs text-ps-label">Compensation cess</span>
                </label>
              </div>
            )}
          </div>
          {inclusiveOn && <AmountsAreNote />}
          <DocumentCostCentre centres={costCentres} lines={lines} posted={isLocked} onChange={(id) => setLines((prev) => withCentreOnEvery(prev, id))} />
          {isLocked && (
            <p className="mb-2 text-3xs text-ps-hint">
              Frozen once issued — issue a fresh credit note to correct a quantity, rate, or item (CGST Act §34).
            </p>
          )}
          <fieldset disabled={isLocked} className="border-0 p-0 m-0 min-w-0">
          <div className="overflow-x-auto">
            <table className={`ps-stack w-full text-xs ${showCess ? "min-w-[920px]" : "min-w-[760px]"}`}>
              <thead>
                <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                  <th className="pb-2 text-left font-semibold w-36">Product/Service *</th>
                  <th className="pb-2 text-left font-semibold">Description</th>
                  <th className="pb-2 text-left font-semibold w-24">HSN/SAC</th>
                  <th className="pb-2 text-right font-semibold w-20">Qty</th>
                  <th className="pb-2 text-left font-semibold w-16">Unit</th>
                  <th className="pb-2 text-right font-semibold w-24">{inclusiveOn ? "Price incl. GST" : "Rate"} ({currency.symbol})</th>
                  <th className="pb-2 text-right font-semibold w-20">GST %</th>
                  {/* GST (Compensation to States) Act 2017 s.8(2) levies "on the basis of value, quantity or on such basis": two
                      limbs, added. Per unit of THIS LINE'S UQC; nothing converts tonnes to kilograms. */}
                  {showCess && (
                    <>
                      <th className="pb-2 text-right font-semibold w-20" title="Compensation cess, ad valorem">Cess %</th>
                      <th className="pb-2 text-right font-semibold w-24" title="Compensation cess per unit of this line's UQC">Cess/unit</th>
                    </>
                  )}
                  <th className="pb-2 text-right font-semibold w-24">Amount</th>
                  <th className="pb-2 w-6" />
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {lines.map((line, idx) => {
                  const read = currency.linesRead[idx] ?? line;
                  const g = previewTotals([read], isInterstate, false);
                  const invalid = !isLocked && attempted && !isValidLine(read) && (line.description.trim() || line.rate || line.hsn_sac);
                  return (
                    <tr key={line._k} className={invalid ? "bg-state-problem-surface/40" : undefined}>
                      <td data-label="Product/Service *" data-stack="wide" className="py-1.5 pr-2">
                        {/* Links this line to a Product/Service for inventory
                            stock-in tracking on issue (goods only — optional,
                            a return with no pick just never restocks anything). */}
                        {line.chargeKind ? (
                          <ChargeKindSelect value={line.chargeKind} ariaLabel={`Line ${idx + 1} charge`} onChange={(chargeKind) => setLine(idx, { chargeKind })} />
                        ) : (
                          <ServiceCataloguePicker clientId={clientId} value={line.product} onPick={(item) => onPickProduct(idx, item)} size="sm" ariaLabel={`Line ${idx + 1} product or service`} />
                        )}
                      </td>
                      <td data-label="Description" data-stack="wide" className="py-1.5 pr-2">
                        <Input value={line.description} onChange={(e) => setLine(idx, { description: e.target.value })} placeholder={line.chargeKind ? chargeLabel(line.chargeKind) : "Item description"} aria-label={`Line ${idx + 1} description`}
                          size="sm" className="px-2 py-1" />
                        <LineCostCentre centres={costCentres} value={line.costCentreId ?? ""} disabled={isLocked} ariaLabel={`Line ${idx + 1} cost centre`} onChange={(id) => setLine(idx, { costCentreId: id || undefined })} />
                      </td>
                      <td data-label="HSN/SAC" className="py-1.5 px-1">
                        <HsnLookup clientId={clientId} value={line.hsn_sac} onChange={(v) => setLine(idx, { hsn_sac: v })}
                          onPick={(p) => { if (p.gst_rate_bps != null) setLine(idx, { gst_rate: p.gst_rate_bps / 100 }); }}
                          size="sm" chrome="plain" placeholder="Set HSN/SAC" ariaLabel="HSN or SAC code" />
                      </td>
                      <td data-label="Qty" className="py-1.5 px-1">
                        {line.chargeKind ? <span className="block text-right text-ps-hint">—</span> : (
                        <Input type="number" min="0" step="0.001" value={line.qty} onChange={(e) => setLine(idx, { qty: e.target.value })} aria-label={`Line ${idx + 1} quantity`}
                          size="sm" className="figure-box min-w-[4.25rem] text-right px-2 py-1" />
                        )}
                      </td>
                      <td data-label="Unit" className="py-1.5 px-1">
                        {line.chargeKind ? <span className="text-ps-hint">—</span> : (
                        <Select value={line.unit || ""} onChange={(e) => setLine(idx, { unit: e.target.value })} aria-label={`Line ${idx + 1} unit`}
                          size="row">
                          <option value="">— no unit —</option>
                          {UQC_CODES.map((u) => <option key={u.code} value={u.code}>{u.code}</option>)}
                        </Select>
                        )}
                      </td>
                      <td data-label={`${inclusiveOn ? "Price incl. GST" : "Rate"} (${currency.symbol})`} className="py-1.5 px-1">
                        {inclusiveOn ? (
                          <InclusivePriceCell lineNumber={idx + 1} typed={inclusive.typed[line._k] ?? ""} state={inclusive.states[line._k]}
                            rateText={line.rate} onType={(t) => inclusive.type(line._k, t)} />
                        ) : (
                        <Input type="number" min="0" step="0.01" value={line.rate} onChange={(e) => setLine(idx, { rate: e.target.value })} placeholder="0.00" aria-label={`Line ${idx + 1} rate`}
                          size="sm" className="figure-box min-w-[5.5rem] text-right px-1 py-1" />
                        )}
                      </td>
                      <td data-label="GST %" className="py-1.5 px-1">
                        <Select value={line.gst_rate ?? ""} onChange={(e) => setLine(idx, { gst_rate: gstRatePercentFromSelect(e.target.value) })} aria-label={`Line ${idx + 1} GST rate`}
                          size="row">
                          <option value="">Choose</option>
                          {gstRateOptions(line.gst_rate).map((r) => <option key={r} value={r}>{r}%</option>)}
                        </Select>
                      </td>
                      {showCess && (
                        <>
                          <td data-label="Cess %" className="py-1.5 px-1">
                            <Input type="number" min="0" step="0.01" value={line.cessPercent ?? ""}
                              onChange={(e) => setLine(idx, { cessPercent: e.target.value })}
                              placeholder="0" aria-label={`Line ${idx + 1} compensation cess percent`}
                              size="sm" className="text-right px-2 py-1" />
                          </td>
                          <td data-label="Cess/unit" className="py-1.5 px-1">
                            {line.chargeKind ? <span className="block text-right text-ps-hint">—</span> : (
                            <Input type="number" min="0" step="0.01" value={line.cessPerUnit ?? ""}
                              onChange={(e) => setLine(idx, { cessPerUnit: e.target.value })}
                              placeholder="0.00" aria-label={`Line ${idx + 1} compensation cess per unit`}
                              size="sm" className="text-right px-2 py-1" />
                            )}
                          </td>
                        </>
                      )}
                      <td data-label="Amount" className="py-1.5 px-2 text-right text-ps-body"><span className="block font-mono">{line.gst_rate !== null && g.grand_total_paise > 0 ? currency.money(g.grand_total_paise) : "—"}</span></td>
                      <td data-stack="remove" className="py-1.5">
                        {lines.length > 1 && (
                          <button onClick={() => removeLine(idx)} className="text-ps-hint hover:text-state-problem" aria-label="Remove line">
                            <Trash2 size={13} />
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1">
            <button type="button" onClick={addLine} className="inline-flex items-center gap-1 text-xs font-medium text-link hover:text-link-hover disabled:opacity-40 disabled:cursor-not-allowed max-lg:py-1.5">
              <Plus size={13} /> Add line
            </button>
            <button type="button" onClick={addCharge} className="inline-flex items-center gap-1 text-xs font-medium text-link hover:text-link-hover disabled:opacity-40 disabled:cursor-not-allowed max-lg:py-1.5">
              <Plus size={13} /> Add freight, packing or insurance
            </button>
          </div>
          </fieldset>
          {priceNotice && <p className="mt-2 text-xs text-ps-label">{priceNotice}</p>}
          {fieldErr(validation.errors.lines)}
        </section>

        {currency.notice && !isLocked && <Callout tone="attention">{currency.notice}</Callout>}
        {error && <Callout tone="problem">{error}</Callout>}
      </div>
    </InvoiceWorkspaceLayout>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between text-ps-label">
      <span>{label}</span>
      <span className="font-mono">{value}</span>
    </div>
  );
}
