"use client";

/**
 * InvoiceEditor — the Batch 3 create/edit experience, replacing the legacy embedded
 * InvoiceForm. It composes the Batch 2 workspace shell (breadcrumbs, header, sticky
 * toolbar, two-column body + sticky summary) and reuses ALL existing infrastructure:
 * the sales-invoice create/PATCH/issue/send endpoints, the HSN/Customer/State lookups,
 * payment-term math, and the pure preview + validation domain (lib/invoices/gst).
 *
 * No business logic is duplicated: totals shown here are a preview (the backend is
 * authoritative), and Save & Issue / Save & Send chain the existing endpoints.
 */
import { useState, useEffect, useRef, useMemo } from "react";
import { Trash2, CheckCircle, Send, AlertCircle, Plus, Calculator } from "lucide-react";
import { InclusivePriceDialog } from "@/components/invoices/InclusivePriceDialog";
import { useInclusivePrices, type AmountsAre } from "@/components/invoices/useInclusivePrices";
import { AmountsAreNote, AmountsAreSwitch, InclusivePriceCell } from "@/components/invoices/AmountsAre";
import { InvoiceWorkspaceLayout } from "@/components/invoices/InvoiceWorkspaceLayout";
import { HsnLookup } from "@/components/lookups/HsnLookup";
import { ServiceCataloguePicker } from "@/components/lookups/ServiceCataloguePicker";
import type { ComboboxHandle } from "@/components/ui/combobox";
import { serviceToLine, type ServiceCatalogueItem } from "@/lib/catalogue/service";
import { UQC_CODES } from "@/lib/constants/uqc";
import { getSupabaseClient } from "@/lib/supabase/client";
import { CustomerLookup } from "@/components/lookups/CustomerLookup";
import { StateLookup } from "@/components/lookups/StateLookup";
import { formatMoney } from "@/lib/services/formatting";
import { baseTotalOfHeads } from "@/lib/services/currencyPreview";
import { recentFirst, useRecentPartyIds } from "@/lib/lookups/recentParties";
import { toInvoiceLinePayload } from "@/lib/invoices/lineItemPayload";
import { gstRatePercentFromSelect, rateNotChosen } from "@/lib/invoices/rateChosen";
import { joinSentences, stockEffectProblem } from "@/lib/documents/stockEffect";
import { computeLineGst, discountPaise, gstRateBpsFromPercent,
         quantityFromInput, splitLineGst } from "@/lib/money/gstLine";
import { lineCess } from "@/lib/money/cessLine";
import { bpsFromPercentInput, paiseFromRupeeInput } from "@/lib/money/rupeeInput";
import { minorFromCurrencyInput } from "@/lib/money/currencyAmount";
import { amountAsTyped, linesAsHundredths, linesAsTyped, withoutAmounts } from "@/lib/invoices/linesInCurrency";
import { chargeLabel, followTheirLines, withTheLineEachGoesWith } from "@/lib/invoices/charges";
import { ChargeGoesWith, ChargeKindSelect, ChargesNote } from "@/components/invoices/ChargeCells";
import { KeptDocuments } from "@/components/documents/KeptDocuments";
import { RecordedRateHint } from "@/components/invoices/RecordedRateHint";
import { PlatformSale } from "@/components/invoices/PlatformSale";
import { TaxCollected, useTaxCollected } from "@/components/invoices/TaxCollected";
import { tcsAsked, tcsFrom, tcsOfACopy, tcsProblem } from "@/lib/invoices/tcs";
import { WhereItGoes } from "@/components/invoices/WhereItGoes";
import { documentsToSend, type KeptDocument } from "@/lib/documents/keptDocuments";
import { useDocumentCurrencies } from "@/lib/invoices/useDocumentCurrencies";
import { api } from "@/lib/api";
import { DocumentCostCentre, LineCostCentre, useCostCentres } from "@/components/journal/LineCostCentre";
import { withCentreOnEvery } from "@/lib/accounting/documentCentre";
import {
  PAYMENT_TERM_PRESETS, CUSTOM_TERM, termLabelForDays, daysForTermLabel,
} from "@/lib/sales/paymentTerms";
import { addDaysISO, diffDaysISO } from "@/lib/sales/dateMath";
import { hasChanges, useUnsavedChanges } from "@/lib/invoices/dirtyState";
import {
  INVOICE_TYPES, SUPPLY_TYPES, classificationFrom, classificationQuestion, ecommerceFrom, isNonStandard,
  toClassificationPayload, toDestinationPayload, toEcommercePayload, type InvoiceType, type SupplyType,
} from "@/lib/invoices/classification";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { invoiceBreadcrumbs } from "@/lib/invoices/workspaceNav";

import {
  apiCall, apiGet, getAuthToken, fmt,
  gstRateOptions, gstRateToPercent, INDIAN_STATES, STATUS_BADGE,
  percentBpsOf, previewTotals, validateInvoiceEditor, isValidLine,
  type Customer, type InvoiceDetail, type InvoiceLine,
} from "@/lib/invoices/shared";
import { Callout } from "@/components/ui/callout";
import { ActivityMini } from "@/components/documents/ActivityMini";
import { IssueReadinessPanel } from "@/components/invoices/IssueReadinessPanel";
import { LineRateNotices } from "@/components/gst/RateListNotes";
import { ClassificationNotice } from "@/components/invoices/ClassificationNotice";
import { IncomeLedgerPicker, IncomeLedgersUnread, useIncomeLedgers } from "@/components/invoices/incomeLedgers";
import { DocumentRegistrationField, useDocumentRegistrations } from "@/components/invoices/DocumentRegistrationField";
import { documentOptions, registrationPayload, shownGstin, supplierStateFor } from "@/lib/invoices/documentRegistration";
import { applyInvoiceDraft, draftLinesOf, editorLinesOf, invoiceRestoreNote, linkInvoiceCatalogue, validateInvoiceDraft, type InvoiceDraftFields } from "@/lib/invoices/invoiceDraft";
import { priceListRate } from "@/lib/sales/priceListRate";
import { useUnsentDraft } from "@/lib/drafts/useUnsentDraft";
import { DraftOffer } from "@/components/ui/draft-offer";
import { HELD_SENTENCE, holdsTheIssue, type ReadinessState } from "@/lib/invoices/issueReadiness";
import { editorMode } from "@/lib/invoices/editorMode";
import { formatPaise } from "@/lib/money/format";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select, Textarea } from "@/components/ui/field";
import { useSingleFlight } from "@/lib/async/useSingleFlight";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { removedDateProblem } from "@/lib/dates/removedDate";
import { removedEvidenceProblem } from "@/lib/forms/removedEvidence";
import { formatDate, todayIstISO } from "@/lib/dates/format";
import { editedChoice, editedText } from "@/lib/forms/editedValue";
import { useSaveKey } from "@/lib/api/saveKey";
import { mainAction } from "@/lib/keys/onScreen";
import type { Body } from "@/lib/api/contract";
import { useTaxHeads } from "@/lib/gst/useTaxHeads";

type SaveAction = "draft" | "issue" | "send";

function customerStateCode(c: Customer | undefined): string {
  if (!c) return "";
  return (c.state_code || (c.gstin ? c.gstin.slice(0, 2) : "")) ?? "";
}
function stateNameForCode(code: string): string {
  if (!code) return "";
  return INDIAN_STATES.find((s) => s.code === code)?.name ?? code;
}

const EMPTY_LINE: InvoiceLine = { description: "", hsn_sac: "", qty: "1", rate: "", gst_rate: null, unit: "" };

// A stable per-row key so React reconciles line rows by identity, not array
// index — otherwise a mid-list delete would reuse a row's DOM/caret/ref for a
// different logical line. `_k` is presentational only (ignored by the payload
// mapper and all totals/validation, which read the InvoiceLine fields).
// `product` is likewise presentational only — it just lets the row's
// Product/Service cell display the current pick; toInvoiceLinePayload
// explicitly picks fields rather than spreading, so it never reaches the API.
// `serviceCatalogueId` (on the shared InvoiceLine type) DOES reach the API
// (as service_catalogue_id) — kept separate from `product` so the link
// survives a re-edit even when `product` isn't rehydrated as a full object
// on load (see initialLines below).
// `id` is the server line id, round-tripped so a locked (issued) edit can
// build the line_units map keyed by it (the only per-line change allowed once
// issued). Absent on a brand-new line; never sent by toInvoiceLinePayload.
type EditorLine = InvoiceLine & { _k: number; id?: string; product?: ServiceCatalogueItem | null };

/** existing.lines / duplicateSeed.lines are the same InvoiceDetail shape —
 * shared so the two seeding paths below can't drift apart. */
function detailLinesToEditorLines(lines: InvoiceDetail["lines"]): EditorLine[] {
  return withTheLineEachGoesWith(lines.map((l, i) => ({
    description: l.description ?? "",
    hsn_sac: l.hsn_sac ?? "",
    qty: String(l.quantity ?? 1),
    rate: String((l.rate_paise ?? 0) / 100),
    gst_rate: gstRateToPercent(l.gst_rate_bps),
    unit: l.unit ?? "",
    // Round-tripped (not just presentational `product`, which isn't
    // rehydrated here) so re-editing and resaving an invoice doesn't
    // silently drop the delete-guard link — update_invoice deletes and
    // reinserts every line from whatever gets sent back.
    serviceCatalogueId: l.service_catalogue_id ?? null,
    // The order line this line bills (POST-A-104), rehydrated for the same reason: update_invoice deletes and reinserts every line
    // from whatever is sent back, so a link the editor did not carry would silently stop the line billing its order.
    salesOrderLineId: l.sales_order_line_id ?? null,
    // The sales ledger it posts to (POST-B-177), rehydrated for the same reason: dropped, the next save would put the line back on its item's.
    incomeAccountId: l.income_account_id ?? null,
    costCentreId: l.cost_centre_id ?? null,
    chargeKind: l.charge_kind ?? null,
    // §15(3)(a) — rehydrated for the same reason serviceCatalogueId is:
    // update_invoice deletes and reinserts every line from whatever is sent
    // back, so a discount the editor did not carry would be silently dropped
    // on the next save, raising the taxable value of an invoice nobody meant
    // to change.
    discountPercent: l.discount_percent_bps == null
      ? undefined : String(l.discount_percent_bps / 100),
    // Compensation cess (migration 374), rehydrated for exactly the reason
    // the discount above is: update_invoice deletes and reinserts every line
    // from whatever is sent back, so a cess the editor did not carry would be
    // silently dropped on the next save — under-declaring a tax the client
    // still owes, on an invoice nobody meant to change.
    cessPercent: !l.cess_rate_bps ? undefined : String(l.cess_rate_bps / 100),
    cessPerUnit: !l.cess_specific_paise_per_unit
      ? undefined : String(l.cess_specific_paise_per_unit / 100),
    id: l.id,
    _k: i,
  })));
}

export function InvoiceEditor({
  clientId,
  clientName,
  clientStateCode,
  customers,
  existing,
  duplicateSeed,
  onDone,
  onCancel,
}: {
  clientId: string;
  clientName?: string;
  clientStateCode: string;
  customers: Customer[];
  existing?: InvoiceDetail | null;
  /** "Duplicate invoice" pre-fill (customer + lines + supply context only —
   * never the number, dates or payment state) for an otherwise-blank new
   * invoice. Ignored once `existing` is set (edit mode). */
  duplicateSeed?: InvoiceDetail | null;
  /** Called after a successful save with a human message (the caller navigates). */
  /** `kind` is "warning" when the message carries something the CA must read (POST-A-092: the stock was not all recorded). */
  onDone: (message: string, kind?: "warning") => void;
  /** Called when the user cancels (the caller navigates; guarded by dirty check). */
  onCancel: () => void;
}) {
  // The key this editor sends with the save that creates its invoice (POST-B-279): a second press after a lost answer makes no second invoice.
  const saveKey = useSaveKey();
  const today = todayIstISO();
  const isEdit = !!existing;
  // Once an invoice is issued, the backend only accepts reference_no/notes/
  // due_date/credit_days (+ per-line units) on PATCH (services/sales_invoices
  // _SOFT_UPDATE_FIELDS) — customer, number, date, supply state and all line
  // amounts are frozen; a correction to those needs a Credit Note (CGST Act
  // §34). isLocked mirrors that here so the full-page editor opens for an
  // issued invoice (parity with the Purchase Bill editor) but shows the frozen
  // fields disabled with an inline reason, rather than letting the CA fill in a
  // full edit only to have it rejected on save. Cancelled invoices never reach
  // this component — the edit route redirects them away.
  const isLocked = isEdit && existing?.status !== "draft";
  // The customers this client invoiced most recently go to the top of the picker (POST-A-155); nothing is pre-selected.
  const recentCustomerIds = useRecentPartyIds(api.customers.recent, clientId, !isLocked);
  const recentCustomers = useMemo(() => recentFirst(recentCustomerIds, customers), [recentCustomerIds, customers]);

  const initialLines: EditorLine[] =
    existing && (existing.lines ?? []).length > 0 ? detailLinesToEditorLines(existing.lines)
    : duplicateSeed && (duplicateSeed.lines ?? []).length > 0 ? detailLinesToEditorLines(duplicateSeed.lines)
    : [{ ...EMPTY_LINE, _k: 0 }];

  const [customerId, setCustomerId] = useState(existing?.customer_id ?? duplicateSeed?.customer_id ?? "");
  // accounting-20 — the server's sentence about where the last picked line's rate came
  // from, shown only when the customer is on a price list.
  const [priceNotice, setPriceNotice] = useState<string | null>(null);
  // SUGGESTED FROM THE FIRM'S OWN SERIES, AND STILL EDITABLE (SALES-12).
  // GET /api/sales-invoices/next-number reads invoice_settings (migration 126)
  // — prefix, financial year, padding, starting number — and returns the next
  // number in the series for this client. Until 2026-09-12 those settings
  // existed, had a settings screen, and were read by nothing: the CA typed
  // every number from scratch and Rule 46(b)'s CONSECUTIVE limb was unguarded.
  //
  // Everything about the series is decided server-side. This component asks,
  // pre-fills, and renders what comes back — the suggestion, a refusal
  // (`format_problem`) and a warning (`sequence_warning`). It computes none of
  // them, and must not start to.
  const [invoiceNo, setInvoiceNo] = useState(existing?.invoice_no ?? "");
  // Once the CA edits the box, stop overwriting it. Editing is the whole point
  // of "Automatic (Manual Override)" — a client arriving mid-year with a series
  // already running, an import, a correction — and a suggestion that keeps
  // reasserting itself is worse than none.
  const numberTouched = useRef(false);
  // The last value this component filled in by itself. A suggestion the CA has
  // not replaced may be REPLACED AGAIN when the invoice date moves the series —
  // 31 March and 1 April are different financial years and therefore different
  // numbers — and without this the box would keep the March number on an April
  // invoice, which is the exact fault SALES-24 was about, arriving by a
  // different road.
  const lastAutoFilled = useRef<string | null>(null);
  // apex-sales-purchases-11: WHICH (client, date) that suggestion was fetched
  // for. setInvoiceNo(d.suggested_number) below re-triggers the very effect
  // that just ran — invoiceNo is one of its dependencies — and without this the
  // second run asked the server the identical question it had just answered.
  // A bare "typed === lastAutoFilled.current" check would be enough to skip
  // THAT re-run, but it would also skip a REAL one: the CA changes the invoice
  // date without ever touching the box, the effect fires because invoiceDate
  // changed, and the on-screen number (still the old auto-fill) still equals
  // lastAutoFilled.current — exactly the SALES-24 case the ref above exists
  // to keep fresh. Recording the (client, date) the suggestion was FOR lets
  // the skip fire only when nothing has actually changed since.
  const lastAutoFilledFor = useRef<{ clientId: string; invoiceDate: string } | null>(null);
  const [numberSeries, setNumberSeries] = useState<{
    suggested_number: string | null;
    series_head: string;
    fy_label: string;
    gap: string | null;
    format_problem: string | null;
    sequence_warning: string | null;
  } | null>(null);
  // The next number is being asked for (POST-A-682): the box says so, in the line its notes use, so nothing jumps when the
  // answer arrives.
  const [numberPending, setNumberPending] = useState(false);
  const [invoiceDate, setInvoiceDate] = useState(existing?.invoice_date ?? today);
  const [dueDate, setDueDate] = useState(existing?.due_date ?? "");
  const [referenceNo, setReferenceNo] = useState(existing?.reference_no ?? "");
  const [creditDays, setCreditDays] = useState<string>(
    existing
      ? (existing.credit_days != null
          ? String(existing.credit_days)
          : (existing.due_date ? String(diffDaysISO(existing.invoice_date, existing.due_date) ?? "") : ""))
      : "",
  );
  const [supplyStateCode, setSupplyStateCode] = useState(existing?.supply_state_code ?? duplicateSeed?.supply_state_code ?? "");
  const [isInterstate, setIsInterstate] = useState(existing?.is_interstate ?? duplicateSeed?.is_interstate ?? false);
  // WHICH OF THE CLIENT'S GST REGISTRATIONS ISSUES IT (POST-B-091). Null until the person chooses: the box then shows what the
  // invoice stores (none is the main registration). The state the preview is supplied from is the chosen registration's.
  const registrations = useDocumentRegistrations(clientId);
  const storedRegistration = existing?.registration_gstin ?? null;
  const [registrationChoice, setRegistrationChoice] = useState<string | null>(null);
  const chosenRegistration = registrationChoice ?? shownGstin(registrations.list, storedRegistration);
  const supplierState = supplierStateFor(registrations.list, chosenRegistration, clientStateCode);
  // GSTR-1 classification (migration 268). These three decide which table of the
  // return the invoice lands in — nil-rated and exempt supplies belong in table 8
  // rather than as taxable turnover, and an SEZ supply is zero-rated. The
  // classifier that reads them (domain/gst/classifier.py) has always been right;
  // until this form existed nothing ever told it anything but the defaults.
  const initialClassification = classificationFrom(existing ?? duplicateSeed);
  const [supplyType, setSupplyType] = useState<SupplyType>(initialClassification.supplyType);
  const [invoiceType, setInvoiceType] = useState<InvoiceType>(initialClassification.invoiceType);
  const [isReverseCharge, setIsReverseCharge] = useState(initialClassification.isReverseCharge);
  // A sale through an e-commerce platform (POST-B-094): who pays its tax, and the other side's GSTIN. Frozen at issue with the rest.
  const initialEcommerce = ecommerceFrom(existing ?? duplicateSeed);
  const [ecommerceSupply, setEcommerceSupply] = useState(initialEcommerce.ecommerceSupply);
  const [ecommerceGstin, setEcommerceGstin] = useState(initialEcommerce.ecommerceGstin);
  const initialTcs = existing ? tcsFrom(existing) : tcsOfACopy(duplicateSeed);   // income tax collected from the buyer (POST-A-590)
  const [tcs, setTcs] = useState(initialTcs);
  const initialDestination = { deliveryAddress: (existing ?? duplicateSeed)?.delivery_address ?? "", destinationCountry: (existing ?? duplicateSeed)?.destination_country ?? "" };
  const [destination, setDestination] = useState(initialDestination);
  // THE SHIPPING BILL an export is refunded against (migration 349) — GSTR-1
  // Table 6A's sbnum / sbdt / sbpcode, which the builder used to emit as three
  // empty strings because there was nowhere to record them.
  //
  // NOT frozen at issue, unlike the classification above. Customs issues the
  // shipping bill AFTER the invoice, often days later when the goods actually
  // ship; locked with the rest of the Rule 46 content there would be no moment
  // at which a CA could record it. None of the three is a Rule 46 particular —
  // they are customs's reference for the consignment — so CGST s.34 is
  // untouched. The server agrees: _SOFT_UPDATE_FIELDS carries them.
  const [shippingBillNo, setShippingBillNo] = useState(
    existing?.shipping_bill_no ?? "");
  const [shippingBillDate, setShippingBillDate] = useState(
    existing?.shipping_bill_date ?? "");
  const [portCode, setPortCode] = useState(existing?.port_code ?? "");
  // Invoice-level round-off to the nearest ₹1 is opt-in (migration 247) — an
  // invoice shows its exact calculated amount unless the CA turns this on.
  const [roundOffEnabled, setRoundOffEnabled] = useState(
    existing?.round_off_enabled ?? duplicateSeed?.round_off_enabled ?? false,
  );
  // A document-level discount under CGST §15(3)(a), allocated PRO-RATA across
  // the lines before tax — GST is charged per line at the line's own rate, so a
  // bill-level discount that stayed at bill level could not be taxed at all on
  // an invoice whose lines carry different rates. The server does the
  // allocation (domain/gst/discount.py); the preview mirrors it through
  // lib/money/gstLine.applyDiscountsToLines, and the two are pinned by
  // shared/gst-parity-vectors.json.
  const [docDiscount, setDocDiscount] = useState(() => {
    // Rehydrated for the same reason the line discount is: the PATCH resends
    // every line, and a footer discount the editor did not carry would be
    // dropped on the next save. The percentage is preferred when the invoice
    // has one, because it is what the CA typed; otherwise the stored amount.
    const src = existing ?? duplicateSeed;
    if (!src) return "";
    if (src.discount_percent_bps != null) return String(src.discount_percent_bps / 100);
    if (src.discount_paise) return String(src.discount_paise / 100);
    return "";
  });
  // "%" or "₹". A percentage off the bill and a flat amount off the bill are
  // both ordinary on an Indian invoice, and the difference is not derivable
  // from the number typed.
  const [docDiscountMode, setDocDiscountMode] = useState<"percent" | "amount">(
    (existing ?? duplicateSeed)?.discount_percent_bps == null
      && (existing ?? duplicateSeed)?.discount_paise ? "amount" : "percent",
  );
  const [termCustom, setTermCustom] = useState<boolean>(() => {
    if (creditDays === "") return false;
    const n = parseInt(creditDays, 10);
    return termLabelForDays(Number.isNaN(n) ? null : n) === CUSTOM_TERM;
  });
  const [notes, setNotes] = useState(existing?.notes ?? duplicateSeed?.notes ?? "");
  const [lines, setLines] = useState<EditorLine[]>(initialLines);
  // The purchase order or work order behind the invoice (POST-B-202). A copy of an invoice starts with none: they are that invoice's papers.
  const [kept, setKept] = useState<KeptDocument[]>(existing?.attachments ?? []);
  const [linkNotAdded, setLinkNotAdded] = useState(false);
  // The line (by its key) whose "price including GST" box is open, or null. The key and not the position, so a line added
  // or removed while the box is open cannot make the answer land on a different line.
  const [inclusiveFor, setInclusiveFor] = useState<number | null>(null);
  // "Amounts are" for the whole invoice (POST-A-587). Not stored: the invoice keeps the rate before GST, as ever.
  const [amountsAre, setAmountsAre] = useState<AmountsAre>("excluding");
  // Compensation cess reaches a handful of trades — aerated waters, pan
  // masala, tobacco, coal, motor vehicles — so its two columns are revealed
  // rather than always shown; six extra cells on every line of every invoice
  // would cost every other client to serve those. ON from the start whenever
  // the invoice being edited already carries cess, so the fields can never be
  // hidden from the document that has them.
  const [showLedger, setShowLedger] = useState(false);
  const [showCess, setShowCess] = useState<boolean>(
    () => initialLines.some((l) => l.cessPercent || l.cessPerUnit));
  // The sales-ledger column (POST-B-177) is revealed the same way: asked for, or on whenever a line posts to a ledger of its own.
  const linesNameALedger = lines.some((l) => l.incomeAccountId);
  const ledgerColumn = showLedger || linesNameALedger;
  const incomeLedgers = useIncomeLedgers(clientId, ledgerColumn);
  const costCentres = useCostCentres(clientId);
  // Each revealed column adds its own room and the table scrolls: held at one width they squeezed the description, the unit and the GST rate until they could not be read.
  const lineTableWidth = showCess ? (ledgerColumn ? "min-w-[1260px]" : "min-w-[1092px]") : ledgerColumn ? "min-w-[1084px]" : "min-w-[916px]";
  const keyRef = useRef(initialLines.length); // next stable row key
  const nextKey = () => keyRef.current++;
  const [saving, setSaving] = useState<SaveAction | null>(null);
  const { flight } = useSingleFlight();
  // POST-A-125. A new invoice that was saved as a draft and then refused at the issue is a DRAFT ON THE SERVER, and the editor must
  // know its id: without it the next click on Save & Issue creates a second invoice with the same number. `readiness` is the
  // server's pre-flight answer for the draft as last saved, and `checkNonce` asks again after every attempt.
  const [createdDraftId, setCreatedDraftId] = useState<string | null>(null);
  // What is still the NEW invoice's once a draft exists on the server (the currency, the series suggestion): `lib/invoices/editorMode`.
  const mode = editorMode(isEdit, createdDraftId);
  const [readiness, setReadiness] = useState<ReadinessState>({ status: "loading" });
  const [checkNonce, setCheckNonce] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [attempted, setAttempted] = useState(false);
  // The CA pressed Issue or Send at least once (POST-A-682): a thing the draft may lack but the issue may not is said quietly
  // until then and as a warning after.
  const [issueTried, setIssueTried] = useState(false);
  // A date typed as text that is not a date reads as blank to the form; the
  // save has to know which it was (frontend_ux-19).
  const dates = useDateProblems();

  // Multi-Currency (create-only) — mirrors the legacy form. A copy of a foreign invoice is in that currency; its rate of exchange is not copied.
  const foreign = (inv?: InvoiceDetail | null) => (inv?.txn_currency && inv.txn_currency !== "INR" ? inv.txn_currency : null);
  const storedCurrency = isEdit ? foreign(existing) : null;
  const copiedCurrency = isEdit ? null : foreign(duplicateSeed);
  const [currency, setCurrency] = useState(
    () => storedCurrency ?? copiedCurrency ?? "",
  );
  const [exchangeRate, setExchangeRate] = useState(
    isEdit && existing?.exchange_rate ? String(existing.exchange_rate) : "",
  );
  const { mcActive, currencies } = useDocumentCurrencies({
    clientId, isEdit, storedCurrency, copiedCurrency, read: async (path) => apiGet(path, await getAuthToken()),
    onStoredUnit: (unit) => openedAt((l) => linesAsTyped(l, unit), (d) => amountAsTyped(d, unit)),
    onCopiedUnit: (unit) => {
      if (unit !== null) { openedAt((l) => linesAsTyped(l, unit), (d) => amountAsTyped(d, unit)); return; }
      setCurrency("");
      openedAt(withoutAmounts, () => "");
      setRestoreNote(`The invoice copied was in ${copiedCurrency}, which this client cannot use on a new invoice now. This copy is in rupees and its amounts are empty.`);
    },
  });
  /** The amounts the form OPENED with, once their currency is known: nobody typed the change, so it is not an unsaved one. */
  function openedAt(read: <L extends { rate: string; cessPerUnit?: string }>(lines: readonly L[]) => L[], readAmount: (text: string) => string) {
    const discount = (text: string, mode: string) => (mode === "amount" ? readAmount(text) : text);
    setLines((prev) => read(prev));
    setDocDiscount((prev) => discount(prev, docDiscountMode));
    initialSnapshot.current = { ...initialSnapshot.current, lines: read(initialSnapshot.current.lines), docDiscount: discount(initialSnapshot.current.docDiscount, docDiscountMode) };
    setPristineDraft((p) => ({ ...p, lines: read(p.lines), docDiscount: discount(p.docDiscount, p.docDiscountMode) }));
  }

  // THE NEXT NUMBER IN THE FIRM'S SERIES, and whether the one on screen is a
  // legal, consecutive member of it. One debounced request answers both, so a
  // CA typing gets the sequence warning at the same moment as everything else
  // rather than only after Save.
  //
  // Keyed on the invoice DATE as well as the client, because the date decides
  // the financial year and the year is part of the number (SALES-24: a March
  // invoice keyed in April belongs to March's series). Not on `isEdit`: an
  // issued invoice's number is frozen and a draft being edited already has
  // one, so the suggestion is skipped and only the validation is wanted.
  useEffect(() => {
    if (!clientId || isLocked) return;
    const typed = invoiceNo.trim();
    // apex-sales-purchases-11: this effect's own setInvoiceNo(d.suggested_number)
    // below re-triggers it, because invoiceNo is a dependency. If the box still
    // reads exactly what WE last put there, and the (client, date) it was
    // suggested for hasn't moved on, nothing has changed since that answer
    // arrived — asking again would be the identical request. See
    // lastAutoFilledFor's own comment for why the (client, date) check matters.
    if (typed && typed === lastAutoFilled.current
        && lastAutoFilledFor.current?.clientId === clientId
        && lastAutoFilledFor.current?.invoiceDate === invoiceDate) {
      return;
    }
    let cancelled = false;
    const asksForANumber = mode.mayFillTheNumber && !numberTouched.current && !typed;
    if (asksForANumber) setNumberPending(true);
    const t = setTimeout(() => {
      (async () => {
        try {
          const token = await getAuthToken();
          const p = new URLSearchParams({ client_id: clientId });
          if (invoiceDate) p.set("invoice_date", invoiceDate);
          if (typed) p.set("invoice_no", typed);
          const res = await apiGet(`/api/sales-invoices/next-number?${p.toString()}`, token);
          if (cancelled || !res.success) return;
          const d = res.data as NonNullable<typeof numberSeries>;
          setNumberSeries(d);
          // Pre-fill only an untouched box on a NEW invoice. An edit already
          // carries the number the document was issued or drafted with, and
          // replacing it would silently renumber somebody's invoice.
          const replaceable = !typed || typed === lastAutoFilled.current;
          if (mode.mayFillTheNumber && !numberTouched.current && replaceable && d.suggested_number
              && d.suggested_number !== typed) {
            lastAutoFilled.current = d.suggested_number;
            lastAutoFilledFor.current = { clientId, invoiceDate };
            setInvoiceNo(d.suggested_number);
            // Keep the dirty-check snapshot in lockstep — the same technique
            // the line-item rehydration effect below uses — so a brand-new
            // invoice form does not read as "Unsaved changes" the instant it
            // auto-fills a number nobody has typed yet. Guarded by the same
            // !isEdit the outer condition already established: an edit's
            // snapshot must keep the number the document was actually saved
            // with, not whatever the series suggests next.
            initialSnapshot.current = { ...initialSnapshot.current, invoiceNo: d.suggested_number };
          }
        } catch {
          // Best-effort. The number stays typeable and the server refuses an
          // illegal one on save regardless — a suggestion service that is down
          // must not stop an invoice being raised.
        } finally {
          if (!cancelled) setNumberPending(false);
        }
      })();
    }, typed ? 400 : 0);
    return () => { cancelled = true; clearTimeout(t); if (asksForANumber) setNumberPending(false); };
  }, [clientId, invoiceDate, invoiceNo, isEdit, isLocked, mode.mayFillTheNumber]);

  // Rehydrate each existing line's Product/Service picker. detailLinesToEditorLines
  // deliberately keeps only serviceCatalogueId from the server (not the full
  // catalogue object — see its own comment), so on load every line's picker
  // shows blank ("+ Add Product/Service") even though a product IS linked,
  // right up until the CA re-picks something. One batched by-id lookup fixes
  // that without ever making `product` reach the API (toInvoiceLinePayload
  // still only reads serviceCatalogueId). Not filtered to is_active — an
  // invoice can reference a since-archived preset, and its name should still
  // show, especially since the picker itself is disabled in locked mode.
  useEffect(() => {
    if (!isEdit || !existing?.id) return;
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
        // Keep the dirty-check snapshot in lockstep — otherwise this
        // rehydration itself would flip the editor to "Unsaved changes".
        initialSnapshot.current = { ...initialSnapshot.current, lines: withProducts(initialSnapshot.current.lines) };
      } catch {
        // Best-effort: a failed lookup just leaves those lines' pickers blank,
        // same as before this fix — never blocks editing.
      }
    })();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- mount-once per loaded invoice; initialLines is derived from `existing` and stable for its lifetime
  }, [isEdit, existing?.id, clientId]);

  const isForeign = currency !== "" && currency !== "INR";
  // How many decimals the currency has; null until the master has said. Every sum and the save read `linesRead`, the boxes show `lines`.
  const currencyUnit = isForeign ? currencies.find((c) => c.code === currency)?.minor_unit ?? null : 2;
  // A charge for freight or packing is read as the line it goes with: that line's code, rate and cess (POST-B-199).
  const linesRead = useMemo(() => linesAsHundredths(followTheirLines(lines), currencyUnit), [lines, currencyUnit]);

  // ── Dirty detection (Batch 2 carry-forward: real "Unsaved changes" indicator) ──
  const initialSnapshot = useRef({
    customerId: existing?.customer_id ?? duplicateSeed?.customer_id ?? "",
    invoiceNo: existing?.invoice_no ?? "",
    invoiceDate: existing?.invoice_date ?? today,
    dueDate: existing?.due_date ?? "",
    referenceNo: existing?.reference_no ?? "",
    creditDays, supplyStateCode: existing?.supply_state_code ?? duplicateSeed?.supply_state_code ?? "",
    isInterstate: existing?.is_interstate ?? duplicateSeed?.is_interstate ?? false,
    notes: existing?.notes ?? duplicateSeed?.notes ?? "",
    roundOffEnabled: existing?.round_off_enabled ?? duplicateSeed?.round_off_enabled ?? false,
    // Same source as the state above, so changing a dropdown registers as an
    // unsaved change and navigating away warns instead of dropping it.
    supplyType: initialClassification.supplyType,
    invoiceType: initialClassification.invoiceType,
    isReverseCharge: initialClassification.isReverseCharge,
    ...initialEcommerce, tcs: initialTcs, ...initialDestination,
    shippingBillNo: existing?.shipping_bill_no ?? "",
    shippingBillDate: existing?.shipping_bill_date ?? "",
    portCode: existing?.port_code ?? "",
    lines: initialLines, currency, exchangeRate, kept, docDiscount, docDiscountMode,
    registrationChoice: null as string | null,
  });
  const currentSnapshot = { customerId, invoiceNo, invoiceDate, dueDate, referenceNo, creditDays, supplyStateCode, isInterstate, notes, roundOffEnabled, supplyType, invoiceType, isReverseCharge, ecommerceSupply, ecommerceGstin, tcs, ...destination, shippingBillNo, shippingBillDate, portCode, lines, currency, exchangeRate, kept, docDiscount, docDiscountMode, registrationChoice };
  const dirty = hasChanges(initialSnapshot.current, currentSnapshot) || linkNotAdded;
  const { confirmLeave } = useUnsavedChanges(dirty && saving === null, undefined, confirmDialog);

  // ── An unsent draft, offered back after a reload (POST-B-290) ─────────────
  // The raw fields in this tab's sessionStorage; `lib/invoices/invoiceDraft` says what is kept. Compared with what THIS form opened with, or last
  // saved, and never with `dirty` above: a copied invoice opens with lines already on it.
  const draftFields: InvoiceDraftFields = {
    customerId, typedNumber: isEdit || numberTouched.current ? invoiceNo : "", invoiceDate, dueDate, referenceNo, creditDays, termCustom,
    supplyStateCode, isInterstate, supplyType, invoiceType, isReverseCharge, ecommerceSupply, ecommerceGstin, tcs, ...destination,
    shippingBillNo, shippingBillDate, portCode, roundOffEnabled,
    docDiscount, docDiscountMode, notes, currency, exchangeRate, registrationChoice: registrationChoice ?? "", kept, lines: draftLinesOf(lines),
  };
  const [pristineDraft, setPristineDraft] = useState<InvoiceDraftFields>(draftFields);
  const draft = useUnsentDraft<InvoiceDraftFields>({
    kind: "sales-invoice", clientId,
    // An invoice saved as a draft and then refused at the issue is that draft from then on: offered back as a new one it would be raised twice.
    entityId: existing?.id ?? createdDraftId ?? (duplicateSeed ? `copy-${duplicateSeed.id}` : "new"),
    fields: draftFields, dirty: !isLocked && hasChanges(pristineDraft, draftFields), validate: validateInvoiceDraft, enabled: !isLocked,
  });
  const [restoreNote, setRestoreNote] = useState<string | null>(null);

  /** Called from the banner's button and from nowhere else. */
  function restoreDraft() {
    const offered = draft.restore();
    if (!offered) return;
    const applied = applyInvoiceDraft(offered, {
      isEdit: mode.currencyIsFrozen, current: { currency, exchangeRate },
      customerIds: new Set(customers.map((c) => c.id)),
      currencyCodes: new Set(mcActive ? currencies.filter((c) => c.code !== "INR").map((c) => c.code) : []),
      registrationGstins: new Set(documentOptions(registrations.list, storedRegistration).map((r) => r.gstin)),
    });
    const f = applied.fields;
    setCustomerId(f.customerId);
    if (f.typedNumber) { numberTouched.current = true; setInvoiceNo(f.typedNumber); }
    setInvoiceDate(f.invoiceDate); setDueDate(f.dueDate); setReferenceNo(f.referenceNo); setCreditDays(f.creditDays); setTermCustom(f.termCustom);
    setSupplyStateCode(f.supplyStateCode); setIsInterstate(f.isInterstate); setSupplyType(f.supplyType); setInvoiceType(f.invoiceType);
    setIsReverseCharge(f.isReverseCharge); setEcommerceSupply(f.ecommerceSupply); setEcommerceGstin(f.ecommerceGstin); setTcs(f.tcs); setDestination({ deliveryAddress: f.deliveryAddress, destinationCountry: f.destinationCountry }); setShippingBillNo(f.shippingBillNo); setShippingBillDate(f.shippingBillDate); setPortCode(f.portCode);
    setRoundOffEnabled(f.roundOffEnabled); setDocDiscount(f.docDiscount); setDocDiscountMode(f.docDiscountMode); setNotes(f.notes);
    setCurrency(f.currency); setExchangeRate(f.exchangeRate); setRegistrationChoice(f.registrationChoice || null); setKept(f.kept);
    const restored: EditorLine[] = f.lines.length ? editorLinesOf(f.lines, nextKey) : [{ ...EMPTY_LINE, _k: nextKey() }];
    setLines(restored);
    setAmountsAre("excluding");   // a price including GST is not kept: the rate it was worked back to is
    setShowCess(restored.some((l) => l.cessPercent || l.cessPerUnit));
    setError(null);
    setAttempted(false);
    setRestoreNote(invoiceRestoreNote(applied, { catalogueMissing: 0 }));
    const ids = [...new Set(restored.flatMap((l) => (l.serviceCatalogueId ? [l.serviceCatalogueId] : [])))];
    if (!ids.length) return;
    (async () => {
      const { data, error: unread } = await getSupabaseClient().from("service_catalogue").select("*").eq("client_id", clientId).in("id", ids);
      if (unread || !data) return;   // a failed lookup says nothing about any id: the lines stay as restored
      const linked = linkInvoiceCatalogue(restored, new Map((data as ServiceCatalogueItem[]).map((s) => [s.id, s])));
      // Only a line still holding the id the restore gave it: one the person has picked again since is theirs.
      const was = new Map(restored.map((l, i) => [l._k, { id: l.serviceCatalogueId, now: linked.lines[i] }]));
      setLines((prev) => prev.map((l) => {
        const w = was.get(l._k);
        return w && w.id === l.serviceCatalogueId ? { ...l, product: w.now.product, serviceCatalogueId: w.now.serviceCatalogueId } : l;
      }));
      if (linked.missing > 0) setRestoreNote(invoiceRestoreNote(applied, { catalogueMissing: linked.missing }));
    })();
  }

  // ── The customer's credit position (SALES-25 b) ─────────────────────────
  //
  // ASKED AS THE CUSTOMER IS CHOSEN, not only at save. The server assesses the
  // same three inputs through the same module either way, so a warning here
  // and a refusal at save cannot disagree — a screen must never invite a CA to
  // type something the server will refuse.
  //
  // `invoice_paise: 0` deliberately: this answers "what does this customer owe
  // against their limit", which is the useful question BEFORE the lines are
  // typed. What THIS invoice does to that figure is assessed at save, where
  // the total is final.
  const [creditPosition, setCreditPosition] = useState<
    { state?: string; limit_paise?: number | null; outstanding_paise?: number } | null>(null);
  useEffect(() => {
    if (!clientId || !customerId) { setCreditPosition(null); return; }
    let live = true;
    (async () => {
      try {
        const token = await getAuthToken();
        const q = new URLSearchParams({ client_id: clientId, customer_id: customerId });
        const res = await apiGet(`/api/sales-invoices/credit-position?${q}`, token);
        if (live) setCreditPosition(res.success ? (res.data as typeof creditPosition) : null);
      } catch {
        // Never fatal: a credit limit is a commercial nicety and the invoice
        // is the statutory document. A failed lookup shows nothing rather than
        // blocking the form.
        if (live) setCreditPosition(null);
      }
    })();
    return () => { live = false; };
  }, [clientId, customerId]);

  // ── Live preview totals + validation ────────────────────────────────────────
  // The typed document discount, in the units the API takes. Both go through
  // lib/money/rupeeInput — the one parser — which REFUSES anything that is not
  // a number rather than coercing it to 0. A discount silently read as zero is
  // an invoice charging tax the customer was told they would not pay.
  const documentDiscount = useMemo(() => {
    const raw = docDiscount.trim();
    if (!raw) return undefined;
    return docDiscountMode === "percent"
      ? { percentBps: bpsFromPercentInput(raw) }
      : { amountPaise: currencyUnit === null ? null : minorFromCurrencyInput(raw, currencyUnit) };
  }, [docDiscount, docDiscountMode, currencyUnit]);

  const totals = useMemo(
    () => previewTotals(linesRead, isInterstate, !isForeign && roundOffEnabled, documentDiscount),
    [linesRead, isInterstate, isForeign, roundOffEnabled, documentDiscount],
  );
  // No tax and no total is drawn while a line has no rate: 18% was what a new line started on (POST-A-998). A charge takes its line's.
  const noRate = rateNotChosen(linesRead, (l) => isValidLine(l) && !l.chargeKind);
  const withTax = (minor: number) => (noRate ? "—" : fmtAmt(minor));
  const taxCollected = useTaxCollected(tcs, {
    client_id: clientId, customer_id: customerId, invoice_date: invoiceDate, taxable_paise: totals.taxable_paise, payable_paise: noRate ? 0 : totals.grand_total_paise - totals.round_off_paise,
    currency: isForeign ? currency : null, supply_state_code: supplyStateCode || null, supply_type: supplyType, invoice_type: invoiceType,
    destination_country: destination.destinationCountry || null, round_off_enabled: !isForeign && roundOffEnabled,
  }, totals, isLocked ? existing ?? null : null);
  const { owed } = taxCollected;
  const validation = useMemo(
    // The place of supply and the GSTR-1 classification are validated HERE, at
    // the keyboard, and not only when the return is built (SALES-16/29). The
    // server refuses the same two things at issue; this is the same refusal
    // early enough that the invoice is still a draft.
    () => validateInvoiceEditor({
      customerId, invoiceNo, invoiceDate, lines: linesRead, isForeign, exchangeRate,
      supplyStateCode, supplyType, isReverseCharge,
    }),
    [customerId, invoiceNo, invoiceDate, linesRead, isForeign, exchangeRate,
     supplyStateCode, supplyType, isReverseCharge],
  );
  // The INR total the save will store: each head converted at the typed rate and the results added, the save's own rule
  // (lib/services/currencyPreview, pinned to the server). Nothing for a rate it cannot read or a currency the master has not
  // described; a foreign invoice is never rupee-rounded, so there is no round-off head.
  const basePaise = isForeign && !noRate && totals.grand_total_paise > 0
    ? baseTotalOfHeads(
        [totals.taxable_paise, totals.cgst_paise, totals.sgst_paise, totals.igst_paise, totals.cess_paise],
        exchangeRate, currencies.find((c) => c.code === currency)?.minor_unit)
    : null;

  function fmtAmt(minor: number): string {
    return isForeign ? formatMoney(minor, currency, currencyUnit) : fmt(minor);
  }

  const termValue = termCustom
    ? CUSTOM_TERM
    : (creditDays === "" ? "" : termLabelForDays(Number.isNaN(parseInt(creditDays, 10)) ? null : parseInt(creditDays, 10)));
  const gstAuto = !!(supplierState && supplyStateCode);
  const heads = useTaxHeads({ clientId, side: "sale", partyId: gstAuto ? "" : customerId, registrationGstin: chosenRegistration ?? "", place: supplyStateCode ?? "" });  // with no place picked the server answers, or says whose State to record (POST-A-998)
  // Only show a "@ x%" on the GST head rows when every posted line shares one
  // rate — otherwise the summed amount is a blend and a single % would mislead.
  const rateSet = Array.from(new Set(lines.filter(isValidLine).map((l) => l.gst_rate)));
  const uniformRate: number | null = rateSet.length === 1 ? rateSet[0] : null;

  function deriveInterstate(supplyState: string, fallback: boolean, from: string = supplierState): boolean {
    if (from && supplyState) return from !== supplyState;
    return fallback;
  }

  // Another registration is another state the invoice is supplied from, so whether it is inter-State is worked out again.
  function onRegistrationChange(gstin: string) {
    setRegistrationChoice(gstin);
    const from = supplierStateFor(registrations.list, gstin, clientStateCode);
    setIsInterstate((prev) => deriveInterstate(supplyStateCode ?? "", prev, from));
  }

  // ── Field handlers (identical semantics to the legacy form) ───────────────────
  function onCustomerChange(id: string) {
    setCustomerId(id);
    setPriceNotice(null);
    if (isEdit) return;
    const cust = customers.find((c) => c.id === id);
    if (!cust) return;
    // The terms the last customer filled in are not this one's: where none are recorded for this one, they go (POST-A-998).
    const before = customers.find((c) => c.id === customerId)?.credit_days, days = cust.credit_days;
    if (days != null || (before != null && creditDays === String(before))) {
      setCreditDays(days == null ? "" : String(days)); setTermCustom(days != null && termLabelForDays(days) === CUSTOM_TERM); setDueDate(days == null ? "" : addDaysISO(invoiceDate, days));
    }
    const custState = customerStateCode(cust);
    if (custState) {
      setSupplyStateCode(custState);
      setIsInterstate((prev) => deriveInterstate(custState, prev));
    }
  }
  function onTermChange(label: string) {
    if (label === CUSTOM_TERM) { setTermCustom(true); return; }
    const d = daysForTermLabel(label);
    if (d == null) return;
    setTermCustom(false);
    setCreditDays(String(d));
    if (invoiceDate) setDueDate(addDaysISO(invoiceDate, d));
  }
  function onInvoiceDateChange(v: string) {
    setInvoiceDate(v);
    const n = parseInt(creditDays, 10);
    if (!Number.isNaN(n) && v) setDueDate(addDaysISO(v, n));
  }
  function onCreditDaysChange(v: string) {
    setCreditDays(v);
    const n = parseInt(v, 10);
    if (!Number.isNaN(n) && invoiceDate) setDueDate(addDaysISO(invoiceDate, n));
  }
  function onDueDateChange(v: string) {
    setDueDate(v);
    const n = diffDaysISO(invoiceDate, v);
    if (n != null && n >= 0) setCreditDays(String(n));
    setTermCustom(true);
  }
  function onSupplyStateChange(code: string) {
    setSupplyStateCode(code);
    setIsInterstate((prev) => deriveInterstate(code, prev));
  }

  // ── Line ops + keyboard (spreadsheet-style navigation) ────────────────────────
  const descRefs = useRef<(HTMLInputElement | null)[]>([]);
  const [focusRow, setFocusRow] = useState<number | null>(null);
  useEffect(() => {
    if (focusRow != null) { descRefs.current[focusRow]?.focus(); setFocusRow(null); }
  }, [focusRow]);

  // Product/Service is the first cell of every line (UX refinement to the
  // Final Invoice Workflow Alignment): "Add line" and Tab-off-the-last-column
  // both land here, mirroring descRefs/focusRow above.
  const productRefs = useRef<(ComboboxHandle | null)[]>([]);
  const [focusProductRow, setFocusProductRow] = useState<number | null>(null);
  useEffect(() => {
    if (focusProductRow != null) { productRefs.current[focusProductRow]?.focus(); setFocusProductRow(null); }
  }, [focusProductRow]);

  function setLine(idx: number, patch: Partial<EditorLine>) {
    setLines((prev) => prev.map((l, i) => (i === idx ? { ...l, ...patch } : l)));
  }
  // Every line's price including GST, worked back by the server (POST-A-587). Not on a locked invoice, nor a foreign-currency
  // one: an export carries no GST to be included, the reason the per-line helper is not offered there either.
  const inclusiveOffered = !isLocked && !isForeign;
  const inclusiveLines = useMemo(() => followTheirLines(lines).map((l) => ({ _k: l._k, qty: l.qty, gstRatePercent: l.gst_rate,
    discountPercent: l.discountPercent, cessPercent: l.cessPercent, cessPerUnit: l.cessPerUnit })), [lines]);
  const inclusive = useInclusivePrices({
    clientId, documentKind: "invoice", active: inclusiveOffered && amountsAre === "including", lines: inclusiveLines,
    writeRate: (key, rate) => setLines((prev) => prev.map((l) => (l._k === key ? { ...l, rate } : l))),
  });
  const inclusiveOn = inclusiveOffered && amountsAre === "including";
  function removeLine(idx: number) {
    if (lines.length <= 1) return;
    setLines((prev) => prev.filter((_, i) => i !== idx));
  }
  // A Product/Service picked on THIS row fully pre-prices it (description,
  // HSN/SAC, GST, unit, rate — description stays editable afterwards). The
  // values are copied, not linked, so a later edit/archive of the preset
  // can't change a past invoice.
  //
  // accounting-20 — and for a customer on a PRICE LIST the rate box is then offered the
  // list's rate for that item. The server answers (`resolve`: the list, the
  // catalogue, or neither, and why); this only places the answer, and ONLY on a
  // line that is still the one just picked with its rate still the catalogue
  // pre-fill. A rate the CA has typed in the meantime is never overwritten by a
  // slower answer, a failed answer leaves the catalogue rate in place, and the
  // invoice keeps whatever rate the line ends up with — a price list changes no
  // tax and the save path never asks for one.
  function onPickProduct(idx: number, item: ServiceCatalogueItem) {
    const prefill = serviceToLine(item);
    const key = lines[idx]?._k;
    // The catalogue and the price lists are in rupees: put on a dollar invoice, 500 would be read as 500 dollars.
    setLine(idx, { ...prefill, ...(isForeign ? { rate: lines[idx]?.rate ?? "" } : {}), product: item, serviceCatalogueId: item.id, incomeAccountId: item.income_account_id ?? null });
    setPriceNotice(isForeign && prefill.rate ? "The catalogue's rate is in rupees, so it is not put on this invoice. Type the rate in the invoice's currency." : null);
    if (!customerId || isLocked || isForeign || key === undefined) return;
    void priceListRate(clientId, customerId, item.id).then(({ rate, note }) => {
      // Only a line still holding the catalogue's rate for that same item: a rate typed meanwhile is the person's.
      if (rate !== null) setLines((prev) => prev.map((l) => (l._k === key && l.serviceCatalogueId === item.id && l.rate === prefill.rate ? { ...l, rate } : l)));
      setPriceNotice(note);
    });
  }
  // QuickBooks-style "Add line": appends a blank row whose FIRST field is the
  // Product/Service selector (not a free-text description) — the previous
  // "blank line" workflow (Description as the entry point) does not return.
  function addLine() {
    const newIdx = lines.length;
    setLines((prev) => [...prev, { ...EMPTY_LINE, _k: nextKey() }]);
    setFocusProductRow(newIdx);
  }
  // A charge made with the supply: freight to begin with, taxed as the line it goes with.
  function addCharge() {
    setLines((prev) => [...prev, { ...EMPTY_LINE, qty: "1", chargeKind: "freight", goesWith: null, _k: nextKey() }]);
  }
  function onLineKeyDown(e: React.KeyboardEvent, idx: number) {
    if (e.key !== "Enter" || e.shiftKey) return;
    e.preventDefault();
    // Enter moves to the next row's description if one exists. It never
    // creates a row — only "Add line" and end-of-row Tab do (see onGstKeyDown).
    if (idx < lines.length - 1) setFocusRow(idx + 1);
  }
  // Spreadsheet-style Tab: GST% is the last editable column. Tabbing off it
  // always lands on the NEXT row's Product/Service cell — creating that row
  // first if this is the last one — instead of the browser's native tab
  // order, which would otherwise hit the delete button first.
  function onGstKeyDown(e: React.KeyboardEvent, idx: number) {
    if (e.key !== "Tab" || e.shiftKey) return;
    e.preventDefault();
    const nextIdx = idx + 1;
    if (idx === lines.length - 1) {
      setLines((prev) => [...prev, { ...EMPTY_LINE, _k: nextKey() }]);
    }
    setFocusProductRow(nextIdx);
  }

  // The shipping bill block is drawn for a supply that leaves India, and ONLY then are its number, date and port code things the person can see, judge and put right. The server refuses a
  // shipping bill date after today and a port code that is not six characters, so a value typed while the block was drawn and left behind when the supply type was changed back would be sent
  // from a box that is no longer there, and refused for a field nobody can see (found by the independent reads of the eighteenth slice, the date first and then the other two): the three are
  // sent when the block is drawn and none of them when it is not, and the block's own condition below is this one.
  const showsShippingBill = (supplyType === "zero_rated" || supplyStateCode === "96") && invoiceType === "Regular";

  // A shipping bill date on file is replaced and not emptied (POST-A-388). The PATCH routes read their body with `exclude_none`, so a box the person emptied sends nothing, the stored date stays, and
  // the screen said the invoice was saved. A shipping bill is the evidence of the export (CGST Rule 96(1) matches the refund against it), so the screen does not offer taking it away: it says so
  // beside the button. The sentence is a pure function of the date on file (the snapshot the form opened with, or last saved) and the box, so it is derived and latched here, never copied into
  // `error`; the box's own sentence for text that is not a day comes first (an unreadable box hands up "" too), and a box that is not drawn is not one the person can empty.
  const shippingBillCleared = showsShippingBill && !dates.problems.shippingBillDate
    ? removedDateProblem("The shipping bill date", initialSnapshot.current.shippingBillDate, shippingBillDate)
    : null;
  const shippingBillRefusal = useDateRefusal(shippingBillCleared);
  // The editor is long and its Save is in the toolbar, so the sentence (drawn at the foot, where the form's answers are) is brought into view when it appears: a press that changes nothing
  // visible is the failure this exists to end.
  const shippingBillRefusalRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (shippingBillRefusal.shown) shippingBillRefusalRef.current?.scrollIntoView?.({ block: "nearest" });
  }, [shippingBillRefusal.shown]);

  // The shipping bill's NUMBER and its PORT CODE are the same evidence in text, and were the same defect (POST-A-399, the remainder): an emptied box sent nothing, the stored value stayed and the
  // screen said the invoice was saved. They are corrected and not removed, said the same way and for the same reason as the date; one sentence at a time, the number's first. A box that is not
  // drawn is not one the person can empty.
  const shippingEvidenceCleared = showsShippingBill
    ? removedEvidenceProblem("The shipping bill number", initialSnapshot.current.shippingBillNo, shippingBillNo, "number")
      ?? removedEvidenceProblem("The port code", initialSnapshot.current.portCode, portCode, "code")
    : null;
  const shippingEvidenceRefusal = useDateRefusal(shippingEvidenceCleared);
  const shippingEvidenceRefusalRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (shippingEvidenceRefusal.shown) shippingEvidenceRefusalRef.current?.scrollIntoView?.({ block: "nearest" });
  }, [shippingEvidenceRefusal.shown]);

  // A due date on file is corrected and not emptied either (POST-A-399), for a different reason than the shipping bill's. Every invoice carries a due date (a create that names none resolves one
  // from the customer's terms, or thirty days), the collections queue and the ageing read it, and the PATCH route reads an omitted or null date as "not sent": a box the person emptied would leave
  // the stored date exactly as it was and the screen would say the invoice was updated. So the screen says so beside the button, the same way, and a date the invoice never had (nothing on file) is
  // not this rule's. Derived from the date on file and the box, latched, and never copied into `error`.
  const dueDateCleared = !dates.problems.dueDate
    ? removedDateProblem("The due date", initialSnapshot.current.dueDate, dueDate)
    : null;
  const dueDateRefusal = useDateRefusal(dueDateCleared);
  const dueDateRefusalRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (dueDateRefusal.shown) dueDateRefusalRef.current?.scrollIntoView?.({ block: "nearest" });
  }, [dueDateRefusal.shown]);

  // What the server holds after a save that went through is what was SENT. The shipping bill fields go only while their block is drawn (`shippingBillSent`), so values typed into a block
  // that was not drawn at that save are still unsaved: they stay out of the snapshot, which is also what "on file" above reads, and they still count as an unsaved change.
  function snapshotOfWhatWasSaved() {
    return showsShippingBill ? currentSnapshot : {
      ...currentSnapshot,
      shippingBillNo: initialSnapshot.current.shippingBillNo,
      shippingBillDate: initialSnapshot.current.shippingBillDate,
      portCode: initialSnapshot.current.portCode,
    };
  }

  // ── Save flow: create/PATCH → (issue) → (send), reusing existing endpoints ─────
  async function save(action: SaveAction) {
    setAttempted(true);
    if (action !== "draft") setIssueTried(true);
    if (dates.first) { dates.refuseWith(setError); return; }
    // A price including GST the server has not worked back is not a rate: nothing is saved on a guess (POST-A-587).
    const waiting = inclusive.unresolved();
    if (waiting.length) {
      setError(`The price including GST on line ${waiting.join(", ")} has not been worked back to a rate before GST yet. Wait for it, or correct what it says under the price.`);
      return;
    }
    if (linkNotAdded) { setError("A document link is typed and not added. Press Add link, or empty the two boxes."); return; }
    // The date on file cannot be emptied (above). Said beside the button as a derived sentence; a server answer left over from an earlier press is not shown next to it.
    if (shippingBillCleared) { setError(null); shippingBillRefusal.refuse(); return; }
    if (shippingEvidenceCleared) { setError(null); shippingEvidenceRefusal.refuse(); return; }
    if (dueDateCleared) { setError(null); dueDateRefusal.refuse(); return; }
    const shippingBillSent = showsShippingBill ? {
      shipping_bill_no: shippingBillNo.trim() || undefined,
      shipping_bill_date: shippingBillDate || undefined,
      port_code: portCode.trim().toUpperCase() || undefined,
    } : {};
    // Locked (issued) edit only touches soft fields — the frozen fields are the
    // already-saved invoice and needn't (and might not) satisfy current
    // create-time validation, e.g. a line saved before service_catalogue_id
    // became mandatory (migration 206). Skip the create-time gate and PATCH the
    // soft fields directly.
    if (!isLocked && !validation.ok) {
      setError(validation.errors.customer ?? validation.errors.invoiceNo ?? validation.errors.invoiceDate ?? validation.errors.lines ?? validation.errors.exchangeRate ?? validation.errors.supplyState ?? validation.errors.supplyType ?? "Fix the highlighted fields.");
      return;
    }
    if (!isLocked && tcsProblem(tcs)) { setError(tcsProblem(tcs)); return; }
    // Pre-check email for Save & Send so we never issue and then fail to deliver.
    const custEmail = customers.find((c) => c.id === customerId)?.email ?? null;
    if (action === "send" && !custEmail) {
      setError("This customer has no email on file. Add one, or use Save & Issue.");
      return;
    }
    const linePayload = linesRead.filter(isValidLine).map(toInvoiceLinePayload);
    // §15(3)(a) at document level. Sent as ONE of percent or amount, never
    // both: the server's discount_for takes the percentage when both arrive,
    // and sending a derived amount beside a typed percentage is how a form's
    // preview becomes the document.
    const docDiscountPayload =
      documentDiscount === undefined
        ? {}
        : documentDiscount.percentBps != null
          ? { discount_percent_bps: documentDiscount.percentBps }
          : documentDiscount.amountPaise != null
            ? { discount_paise: documentDiscount.amountPaise }
            : {};
    setSaving(action);
    setError(null);
    try {
      const token = await getAuthToken();
      const patchId = existing?.id ?? createdDraftId;
      let invoiceId = patchId ?? "";
      let creditWarning: string | null = null;
      // POST-A-092: what the issue says about the stock the invoice should have taken out, when that was not all recorded.
      let stockWarning: string | null = null;
      const trimmedInvoiceNo = invoiceNo.trim();

      if (patchId) {
        if (isLocked) {
          // Issued invoice: only soft fields change (reference/notes/due date/
          // terms + per-line units); everything else is frozen and needs a
          // Credit Note (CGST Act §34). Send ONLY those keys — the backend
          // rejects a non-draft PATCH that carries any locked field, even
          // unchanged (the guard is "was the key present", not "did it change"),
          // so mirroring isLocked here keeps a soft-field edit from failing on
          // fields the CA never touched.
          const lineUnits = Object.fromEntries(
            lines.filter((l) => l.id && !l.chargeKind).map((l) => [l.id as string, l.unit || ""]),
          );
          // A reference or a note the person EMPTIED is sent as null so the server clears it (POST-A-399): `x.trim() || undefined` sent nothing, the stored value stayed and the screen said
          // the invoice was updated. What was on file is the snapshot the form opened with, or last saved; a box that was empty then and is empty now sends nothing. The due date is not
          // cleared this way: an emptied one is refused above, so what is sent here is a date or nothing.
          const upd = await apiCall(`/api/sales-invoices/${patchId}`, "PATCH", {
            reference_no: editedText(referenceNo, initialSnapshot.current.referenceNo),
            notes: editedText(notes, initialSnapshot.current.notes),
            due_date: dueDate || undefined,
            credit_days: creditDays !== "" ? parseInt(creditDays, 10) : undefined,
            // Sent even on an ISSUED invoice — see the state declaration above.
            // This is the only moment the shipping bill exists to be recorded.
            ...shippingBillSent,
            line_units: Object.keys(lineUnits).length ? lineUnits : undefined,
          } satisfies Body<"PATCH /api/sales-invoices/{invoice_id}">, token);
          if (!upd.success) throw new Error(upd.error ?? "Failed to update invoice");
          onDone(`${trimmedInvoiceNo || "Invoice"} updated`);
          return;
        }
        const upd = await apiCall(`/api/sales-invoices/${patchId}`, "PATCH", {
          customer_id: customerId,
          invoice_no: trimmedInvoiceNo,
          invoice_date: invoiceDate,
          // The reference and the note are cleared when the person emptied them (POST-A-399), as on the issued invoice above; an emptied due date was refused before this point.
          due_date: dueDate || undefined,
          reference_no: editedText(referenceNo, initialSnapshot.current.referenceNo),
          credit_days: creditDays !== "" ? parseInt(creditDays, 10) : undefined,
          // A DRAFT may be without a place of supply (the server refuses to ISSUE without one and resolves one from the customer when none is stored), so an
          // emptied box that had one on file is sent as null and cleared (POST-A-399, the sixth slice); `x || undefined` sent nothing and the old state stayed.
          supply_state_code: editedChoice(supplyStateCode, initialSnapshot.current.supplyStateCode),
          notes: editedText(notes, initialSnapshot.current.notes),
          is_inter_state: isInterstate,
          round_off_enabled: roundOffEnabled,
          // Draft only. The issued-invoice PATCH above deliberately omits these:
          // the server's _SOFT_UPDATE_FIELDS rejects them once issued, because
          // changing which GSTR-1 table an issued invoice belongs to needs a
          // credit note (CGST §34), not a silent edit.
          ...toClassificationPayload({ supplyType, invoiceType, isReverseCharge }),
          ...toEcommercePayload({ ecommerceSupply, ecommerceGstin }), tcs: tcsAsked(tcs),
          ...toDestinationPayload(destination, showsShippingBill),
          ...shippingBillSent,
          lines: linePayload,
          attachments: documentsToSend(kept),
          ...docDiscountPayload,
          ...registrationPayload(registrations.list, chosenRegistration, storedRegistration),
        } satisfies Body<"PATCH /api/sales-invoices/{invoice_id}">, token);
        if (!upd.success) throw new Error(upd.error ?? "Failed to update invoice");
        // The draft on the server is what the editor shows now, so a failed issue below leaves nothing unsaved.
        initialSnapshot.current = snapshotOfWhatWasSaved();
        draft.clear();
        setPristineDraft(draftFields);
      } else {
        const created = await apiCall("/api/sales-invoices/", "POST", {
          client_id: clientId,
          customer_id: customerId,
          invoice_no: trimmedInvoiceNo,
          invoice_date: invoiceDate,
          due_date: dueDate || undefined,
          reference_no: referenceNo.trim() || undefined,
          credit_days: creditDays !== "" ? parseInt(creditDays, 10) : undefined,
          supply_state_code: supplyStateCode || undefined,
          is_inter_state: isInterstate,
          notes: notes.trim() || undefined,
          round_off_enabled: roundOffEnabled,
          ...toClassificationPayload({ supplyType, invoiceType, isReverseCharge }),
          ...toEcommercePayload({ ecommerceSupply, ecommerceGstin }), tcs: tcsAsked(tcs),
          ...toDestinationPayload(destination, showsShippingBill),
          ...shippingBillSent,
          lines: linePayload,
          attachments: documentsToSend(kept),
          ...docDiscountPayload,
          currency: isForeign ? currency : undefined,
          exchange_rate: isForeign ? exchangeRate : undefined,
          ...registrationPayload(registrations.list, chosenRegistration, null),
        } satisfies Body<"POST /api/sales-invoices/">, token, { saveKey: saveKey.current() });
        if (!created.success) throw new Error(created.error ?? "Failed to create invoice");
        // Saved: the next document this editor makes gets a key of its own (POST-B-279), and the tab's copy of the typing is not wanted.
        saveKey.renew();
        draft.clear();
        setPristineDraft(draftFields);
        const inv = created.data as {
          id: string; invoice_no: string;
          // SALES-25 (b). ALWAYS present, and `state: "not_set"` is a
          // different answer from "there is no problem" — see
          // domain/sales/credit_limit.py.
          credit_limit?: { state?: string; message?: string | null };
        };
        invoiceId = inv?.id ?? "";
        if (invoiceId) {
          setCreatedDraftId(invoiceId);
          initialSnapshot.current = snapshotOfWhatWasSaved();
        }
        // A firm that switched BLOCKING on never reaches here — the server
        // 422s and the catch below shows the same sentence. This is the
        // warning case, which is the default: the invoice IS saved, as a
        // draft, so the CA can still change it.
        creditWarning = inv?.credit_limit?.state === "would_exceed"
          ? (inv.credit_limit.message ?? null) : null;
      }

      if (action === "issue" || action === "send") {
        // CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. Posts the journal atomically; a
        // failure leaves the invoice a re-tryable draft (server guarantee).
        const iss = await apiCall(`/api/sales-invoices/${invoiceId}/issue`, "POST", undefined, token);
        if (!iss.success) throw new Error(iss.error ?? "Saved as draft, but posting failed. It remains a draft — retry.");
        stockWarning = stockEffectProblem(iss.data);
      }
      if (action === "send") {
        const snd = await apiCall(`/api/sales-invoices/${invoiceId}/send`, "POST", { to_email: custEmail } satisfies Body<"POST /api/sales-invoices/{invoice_id}/send">, token);
        if (!snd.success) {
          // The invoice IS issued — only delivery failed. Return to the list with a
          // warning rather than stranding the user on an already-issued invoice.
          onDone(joinSentences([`${trimmedInvoiceNo || "Invoice"} issued — email failed to send; use Send from the invoice.`, stockWarning]),
                 stockWarning ? "warning" : undefined);
          return;
        }
      }

      const label = trimmedInvoiceNo || "Invoice";
      const saved = action === "draft" ? `${label} saved as draft`
        : action === "send" ? `${label} issued and emailed`
        : `${label} issued`;
      // The credit-limit sentence rides on the SAME message rather than a
      // second toast: two notices about one save is how a CA learns to dismiss
      // both, and this one names four figures they would otherwise look up.
      onDone(joinSentences([saved, creditWarning, stockWarning]), stockWarning ? "warning" : undefined);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save invoice");
    } finally {
      setSaving(null);
      setCheckNonce((n) => n + 1);
    }
  }

  async function handleCancel() {
    if (await confirmLeave()) onCancel();
  }

  const busy = saving !== null;
  // POST-A-125: the server says the draft AS LAST SAVED cannot be issued, and nothing has changed since, so the click can only fail.
  // With unsaved changes the answer describes an older draft and the chain below (save, then issue, which asks again) stands.
  const issueHeld = holdsTheIssue(readiness, dirty);
  const heldTitle = issueHeld ? HELD_SENTENCE : undefined;
  // What the panel's "fix" buttons do: take the CA to the field. The server names the field and this maps it to a control.
  function focusField(field: "invoice_no" | "supply_state") {
    const target = field === "invoice_no" ? document.getElementById("inv-invoice-no")
      : document.querySelector<HTMLElement>("#inv-supply-state input, #inv-supply-state button");
    target?.scrollIntoView?.({ block: "center" });
    target?.focus?.();
  }
  // In locked mode the frozen fields aren't validated (see save()) — never
  // surface a create-time field error on a field the CA can't change here.
  const fieldErr = (msg?: string) => (!isLocked && attempted && msg ? <p className="mt-1 text-3xs text-state-problem">{msg}</p> : null);

  // ── Toolbar (workspace shell slot) ────────────────────────────────────────────
  // Locked (issued) edit: the only outcome is saving the soft-field changes —
  // Save Draft / Save & Issue / Save & Send don't apply to an already-issued
  // invoice, so this collapses to a single "Save Changes" (mirrors the Purchase
  // Bill editor's locked toolbar).
  const toolbar = isLocked ? (
    <>
      <button
        onClick={handleCancel}
        disabled={busy}
        className="mr-auto text-xs px-3 py-1.5 text-ps-label hover:text-ps-body disabled:opacity-50"
      >
        Cancel
      </button>
      <Button variant="plain" size="none" flight={flight} {...mainAction()}
        onClick={() => save("draft")}
        disabled={busy}
        className="text-xs px-3.5 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50 inline-flex items-center gap-1.5"
      >
        Save Changes
      </Button>
    </>
  ) : (
    <>
      <button
        onClick={handleCancel}
        disabled={busy}
        className="mr-auto text-xs px-3 py-1.5 text-ps-label hover:text-ps-body disabled:opacity-50"
      >
        Cancel
      </button>
      {/* ONE flight over the three: Save Draft, Save & Send and Save & Issue
          pressed on the same tick are two documents, and `busy` — React state —
          lags the click by a render (frontend_ux-09). Button supplies the
          spinner for the one that was pressed. */}
      <Button variant="plain" size="none" flight={flight}
        onClick={() => save("draft")}
        disabled={busy}
        className="text-xs px-3 py-1.5 border border-ps-border rounded-lg hover:bg-ps-bg text-ps-label disabled:opacity-50 inline-flex items-center gap-1.5"
      >
        Save Draft
      </Button>
      <Button variant="plain" size="none" flight={flight} icon={<Send size={12} />}
        onClick={() => save("send")}
        disabled={busy || issueHeld}
        title={heldTitle}
        className="text-xs px-3 py-1.5 border border-state-ready-border text-state-ready rounded-lg hover:bg-state-ready-hover disabled:opacity-50 inline-flex items-center gap-1.5"
      >
        Save &amp; Send
      </Button>
      <Button variant="plain" size="none" flight={flight} icon={<CheckCircle size={12} />}
        onClick={() => save("issue")}
        disabled={busy || issueHeld}
        {...mainAction(heldTitle)}
        className="text-xs px-3.5 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-50 inline-flex items-center gap-1.5"
      >
        Save &amp; Issue
      </Button>
    </>
  );

  // ── Sticky summary panel ──────────────────────────────────────────────────────
  const outstanding = isEdit && existing && owed ? owed.total - (existing.paid_paise ?? 0) : null;
  const summary = (
    <>
    <div className="bg-white rounded-xl border border-ps-border p-4 space-y-2 text-xs shadow-sm">
      <p className="font-semibold text-ps-body">Summary{isForeign ? ` (${currency})` : ""}</p>
      {/* CGST §15(3)(a): the discount is EXCLUDED from the value of supply, so the gross and the deduction are both shown. Showing only the net would hide
          the relief the section makes conditional on the invoice recording it. */}
      {(totals.discount_paise ?? 0) > 0 && (
        <>
          <Row label="Gross value" value={fmtAmt(totals.gross_paise ?? 0)} />
          <Row label="Less: discount" value={`-${fmtAmt(totals.discount_paise ?? 0)}`} />
        </>
      )}
      <Row label="Taxable value" value={fmtAmt(totals.taxable_paise)} />
      {!isLocked && (
        <div className="flex items-center gap-2 pt-1">
          <label htmlFor="inv-doc-discount" className="text-2xs text-ps-label whitespace-nowrap">
            Discount on bill
          </label>
          <Input id="inv-doc-discount" type="text" inputMode="decimal" value={docDiscount}
            onChange={(e) => setDocDiscount(e.target.value)}
            placeholder="0"
            size="sm" className="w-16 text-right px-2 py-1 text-2xs" />
          <Select value={docDiscountMode} aria-label="Discount on bill unit"
            onChange={(e) => setDocDiscountMode(e.target.value as "percent" | "amount")}
            size="sm" className="pl-1.5 py-1 text-2xs w-auto">
            <option value="percent">%</option>
            <option value="amount">{isForeign ? currency : "₹"}</option>
          </Select>
        </div>
      )}
      {docDiscount.trim() !== "" && (totals.discount_paise ?? 0) === 0 && (
        <p className="text-3xs text-state-problem">
          {/* The preview refuses rather than capping: the server returns 422 on a discount larger than the bill, and a capped figure could not be saved. */}
          That discount is more than the invoice is worth, or is not a number. The
          figures above ignore it.
        </p>
      )}
      {isInterstate ? (
        <Row label={uniformRate != null ? `IGST @ ${uniformRate}%` : "IGST"} value={withTax(totals.igst_paise)} />
      ) : (
        <>
          <Row label={uniformRate != null ? `CGST @ ${uniformRate / 2}%` : "CGST"} value={withTax(totals.cgst_paise)} />
          <Row label={uniformRate != null ? `SGST @ ${uniformRate / 2}%` : "SGST"} value={withTax(totals.sgst_paise)} />
        </>
      )}
      {/* Its own row, below the three GST heads and never folded into them: GST (Compensation to States) Act 2017 s.11(2), proviso — credit of this cess
          "shall be utilised only towards payment of cess", so it is a separate head all the way to the challan. */}
      {totals.cess_paise > 0 && (
        <Row label="Compensation cess" value={fmtAmt(totals.cess_paise)} />
      )}
      {/* Below the tax heads and in none of them: it is the buyer's income tax, collected with the price (Income-tax Act 2025, s.394). */}
      {tcs.kind && <Row label="TCS (income tax)" value={taxCollected.figure ? fmt(taxCollected.figure.taxPaise) : "—"} />}
      {!isForeign && !noRate && roundOffEnabled && owed && owed.roundOff !== 0 && (
        <Row label="Round-off" value={`${owed.roundOff < 0 ? "-" : ""}${fmt(Math.abs(owed.roundOff))}`} />
      )}
      {!isForeign && !isLocked && (
        <label className="flex items-center gap-2 pt-1 cursor-pointer select-none">
          <input
            type="checkbox"
            checked={roundOffEnabled}
            onChange={(e) => setRoundOffEnabled(e.target.checked)}
            className="h-3.5 w-3.5 rounded border-ps-border-strong accent-brand-dark"
          />
          <span className="text-2xs text-ps-label">Round total to nearest ₹1</span>
        </label>
      )}
      <div className="flex justify-between font-semibold text-ps-ink border-t border-ps-border pt-1.5 mt-1">
        <span>Grand Total{isForeign ? ` (${currency})` : ""}</span>
        <span className="font-mono">{owed ? withTax(owed.total) : "—"}</span>
      </div>
      {noRate && <p className="text-3xs text-state-attention">{noRate}</p>}
      {isForeign && basePaise != null && (
        <Row label="INR total at this rate" value={fmt(basePaise)} muted />
      )}
      <div className="border-t border-ps-border pt-2 mt-1 space-y-1.5">
        <Row label="Due date" value={formatDate(dueDate)} />
        {outstanding != null && <Row label="Outstanding" value={fmtAmt(outstanding)} />}
      </div>
      <p className="text-3xs text-ps-hint pt-1">
        Preview — GST, round-off and the exact total are confirmed by the server on save.
      </p>
      {!isLocked && attempted && !validation.ok && (
        <div className="flex items-start gap-1.5 text-3xs text-state-problem bg-state-problem-surface rounded px-2 py-1.5">
          <AlertCircle size={12} className="mt-px shrink-0" />
          <span>{validation.errors.customer ?? validation.errors.invoiceNo ?? validation.errors.invoiceDate ?? validation.errors.lines ?? validation.errors.exchangeRate ?? validation.errors.supplyState ?? validation.errors.supplyType}</span>
        </div>
      )}
    </div>
    {/* POST-A-125: what stands between the draft AS SAVED and its issue, as the server lists it. Not shown once issued. */}
    {!isLocked && (
      <IssueReadinessPanel invoiceId={existing?.id ?? createdDraftId} checkNonce={checkNonce} unsavedChanges={dirty}
        onState={setReadiness} onFix={focusField} />
    )}
    {/* The invoice's own latest events, read by the component (the editor asks for nothing): POST-A-150. */}
    {isEdit && existing?.id && <ActivityMini clientId={clientId} entityType="sales_invoice" entityId={existing.id} />}
    </>
  );

  return (
    <InvoiceWorkspaceLayout
      breadcrumbs={invoiceBreadcrumbs(clientId, clientName, isEdit ? `Edit ${existing?.invoice_no ?? ""}` : "New Invoice")}
      title={isEdit ? `Edit ${existing?.invoice_no ?? "Invoice"}` : "New Sales Invoice"}
      statusPill={
        <span className={`px-2 py-0.5 rounded-full text-3xs font-medium ${STATUS_BADGE[existing?.status ?? "draft"] ?? STATUS_BADGE.draft}`}>
          {(existing?.status ?? "draft").replace("_", " ")}
        </span>
      }
      dirtyHint={dirty ? <span className="inline-flex items-center gap-1"><span className="h-1.5 w-1.5 rounded-full bg-state-attention" /> Unsaved changes</span> : undefined}
      toolbar={toolbar}
      summary={summary}
    >
      <div className="space-y-5">
        {/* An unsent draft is OFFERED, never applied. */}
        {draft.offer && <DraftOffer what="sales invoice" savedAt={draft.offer.savedAt} onRestore={restoreDraft} onDiscard={draft.discard} />}
        {restoreNote && <Callout tone="attention">{restoreNote}</Callout>}

        {/* Party + metadata */}
        <section className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 max-sm:grid-cols-1">
            <div className="col-span-2 max-sm:col-span-1">
              <label className="block text-xs font-medium text-ps-label mb-1">Customer *</label>
              <CustomerLookup customers={customers} recent={recentCustomers} value={customerId} onChange={onCustomerChange} ariaLabel="Customer" disabled={isLocked} />
              {isLocked && <p className="mt-1 text-3xs text-ps-hint">Customer can&apos;t be changed once issued — issue a Credit Note to correct (CGST Act §34).</p>}
              {/* Shown only where a limit is RECORDED. `state: "not_set"` is
                  the answer for every customer nobody has set one for, and a
                  line saying "no limit" on all of them is a line the CA stops
                  reading. */}
              {creditPosition && creditPosition.state !== "not_set"
                && creditPosition.limit_paise != null && (
                <p className="mt-1 text-3xs text-ps-hint">
                  {/* `formatPaise`, not the local `fmt` — that renders 0 as an
                      em dash, and "Credit limit —" reads as no limit when it
                      is a limit of zero, which means cash only. */}
                  Credit limit {formatPaise(creditPosition.limit_paise)}
                  {" · "}{formatPaise(creditPosition.outstanding_paise ?? 0)} already open
                </p>
              )}
              {fieldErr(validation.errors.customer)}
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Invoice Number *</label>
              <Input id="inv-invoice-no" value={invoiceNo}
                onChange={(e) => { numberTouched.current = true; setInvoiceNo(e.target.value); }}
                disabled={isLocked}
                placeholder="e.g. INV-0001" aria-label="Invoice number" maxLength={16}
                size="sm" className="font-mono" />
              {fieldErr(validation.errors.invoiceNo)}
              {/* The notes under the box keep their space (POST-A-682): it used to be empty until the server answered and
                  then a two-line note pushed the form down. While the next number is asked for, the space says so. */}
              <div className="min-h-[2.25rem]">
              {!isLocked && numberPending && !numberSeries && (
                <p className="mt-1 text-3xs text-ps-hint">Getting the next number…</p>
              )}
              {/* CGST Rule 46(b), server-decided, in three registers.
                  `gap` says the firm's own numbering settings cannot produce a
                  legal number at all — a settings problem, not the CA's.
                  `format_problem` is a refusal the save will repeat.
                  `sequence_warning` is the CONSECUTIVE limb: said once, never
                  blocking, because a gap has legitimate causes. */}
              {!isLocked && numberSeries?.gap && (
                <p className="mt-1 text-3xs text-state-attention">{numberSeries.gap}</p>
              )}
              {!isLocked && !validation.errors.invoiceNo && numberSeries?.format_problem && (
                <p className="mt-1 text-3xs text-state-problem">{numberSeries.format_problem}</p>
              )}
              {!isLocked && !numberSeries?.format_problem && numberSeries?.sequence_warning && (
                <p className="mt-1 text-3xs text-state-attention">{numberSeries.sequence_warning}</p>
              )}
              {!isLocked && mode.mayFillTheNumber && !numberSeries?.gap && !numberSeries?.format_problem
                && !numberSeries?.sequence_warning && numberSeries?.suggested_number && (
                <p className="mt-1 text-3xs text-ps-hint">
                  Next in your series ({numberSeries.series_head}…) — edit it if this
                  client&apos;s numbering differs.
                </p>
              )}
              {isLocked && (
                <p className="mt-1 text-3xs text-ps-hint">Frozen once issued.</p>
              )}
              </div>
            </div>
            <div>
              <label htmlFor="inv-date" className="block text-xs font-medium text-ps-label mb-1">Invoice Date *</label>
              <DateInput id="inv-date" value={invoiceDate} onChange={onInvoiceDateChange} onStateChange={dates.watch("invoiceDate", "Invoice date")}
                disabled={isLocked}
                size="sm" />
              {!dates.problems.invoiceDate && fieldErr(validation.errors.invoiceDate)}
              {isLocked && <p className="mt-1 text-3xs text-ps-hint">Frozen once issued — issue a Credit Note to correct (CGST Act §34).</p>}
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Payment Terms</label>
              <Select aria-label="Payment Terms" value={termValue} onChange={(e) => onTermChange(e.target.value)}
                size="sm">
                {termValue === "" && <option value="">— Select —</option>}
                {PAYMENT_TERM_PRESETS.map((t) => <option key={t.label} value={t.label}>{t.label}</option>)}
                <option value={CUSTOM_TERM}>Custom</option>
              </Select>
              {termCustom && (
                <Input type="number" min={0} value={creditDays} onChange={(e) => onCreditDaysChange(e.target.value)}
                  placeholder="Credit days" aria-label="Custom credit days"
                  size="sm" className="mt-1" />
              )}
            </div>
            <div>
              <label htmlFor="inv-due-date" className="block text-xs font-medium text-ps-label mb-1">Due Date</label>
              <DateInput id="inv-due-date" value={dueDate ?? ""} onChange={onDueDateChange} onStateChange={dates.watch("dueDate", "Due date")}
                anchor={dueDate || invoiceDate} notBefore={invoiceDate}
                size="sm" />
              <p className="mt-1 text-3xs text-ps-hint">{dueDate ? "Auto-set from terms; edit for a custom date." : "With no due date, the invoice is never overdue and its age is counted from its own date."}</p>
            </div>
            <DocumentRegistrationField id="inv-registration" registrations={registrations} stored={storedRegistration}
              value={chosenRegistration} onChange={onRegistrationChange} disabled={isLocked}
              note={isLocked ? "Frozen once issued (CGST Rule 46)." : "The state it is supplied from, and the return it is declared in."} />
            <div id="inv-supply-state">
              <label className="block text-xs font-medium text-ps-label mb-1">Supply State</label>
              <StateLookup placeOfSupply value={supplyStateCode ?? ""} onChange={onSupplyStateChange}
                placeholder="— Select —" ariaLabel="Supply state" disabled={isLocked} />
              {fieldErr(validation.errors.supplyState)}
              {/* Rule 46(n). The server refuses to ISSUE without one, so say so
                  here — a draft may be incomplete, an issued invoice may not,
                  and finding out at the GSTR-1 build is six weeks too late.
                  A quiet hint while the draft is written, and the warning once
                  the CA has tried to issue it (POST-A-682, the owner's decision
                  of 7-12-2026): a draft is allowed to be incomplete, and an
                  amber line on every new invoice read as something wrong. */}
              {!isLocked && !(supplyStateCode ?? "").trim() && (
                <p data-supply-state-hint={issueTried ? "warning" : "quiet"}
                  className={`mt-1 text-3xs ${issueTried ? "text-state-attention" : "text-ps-hint"}`}>
                  Needed to issue — CGST Rule 46(n). Defaults from the customer&apos;s
                  state or GSTIN, and failing that the client&apos;s own state
                  (IGST §12(2)(b)(ii)).
                </p>
              )}
              {isLocked && <p className="mt-1 text-3xs text-ps-hint">Frozen once issued (CGST Act §34).</p>}
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Reference</label>
              <Input aria-label="Reference" value={referenceNo} onChange={(e) => setReferenceNo(e.target.value)} placeholder="PO number, ref…"
                size="sm" />
            </div>
            <div className="flex flex-col justify-end pb-1.5">
              <label className={`flex items-center gap-2 text-xs text-ps-label ${isLocked ? "opacity-50" : "cursor-pointer"}`}>
                <input type="checkbox" checked={isInterstate} disabled={isLocked} onChange={(e) => setIsInterstate(e.target.checked)} className="rounded" />
                Interstate (IGST)
              </label>
              <p className="mt-1 text-3xs text-ps-hint">
                {isLocked ? "Frozen once issued (CGST Act §34)."
                  : gstAuto ? `Auto: ${stateNameForCode(supplierState)} → ${stateNameForCode(supplyStateCode)} = ${isInterstate ? "IGST" : "CGST + SGST"}`
                  : heads.unread ?? heads.answer?.said ?? "Worked out from the place of supply."}
              </p>
            </div>
          </div>

          {/* GSTR-1 classification (migration 268). These decide which table of
              the return this invoice lands in. Frozen once issued, matching the
              server's _SOFT_UPDATE_FIELDS — changing the table an issued invoice
              belongs to needs a credit note (CGST §34), not a silent edit. */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-3 mt-3 pt-3 border-t border-ps-border max-sm:grid-cols-1">
            <div>
              <label htmlFor="inv-supply-type" className="block text-xs font-medium text-ps-label mb-1">Supply Type</label>
              <Select id="inv-supply-type" value={supplyType} disabled={isLocked}
                onChange={(e) => setSupplyType(e.target.value as SupplyType)}
                size="sm">
                {SUPPLY_TYPES.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </Select>
              <p className="mt-1 text-3xs text-ps-hint">
                {isLocked ? "Frozen once issued (CGST Act §34)." : SUPPLY_TYPES.find((o) => o.value === supplyType)?.note}
              </p>
            </div>
            <div>
              <label htmlFor="inv-invoice-type" className="block text-xs font-medium text-ps-label mb-1">Invoice Type</label>
              <Select id="inv-invoice-type" value={invoiceType} disabled={isLocked}
                onChange={(e) => setInvoiceType(e.target.value as InvoiceType)}
                size="sm">
                {INVOICE_TYPES.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </Select>
              <p className="mt-1 text-3xs text-ps-hint">
                {isLocked ? "Frozen once issued (CGST Act §34)." : INVOICE_TYPES.find((o) => o.value === invoiceType)?.note}
              </p>
            </div>
            <div className="flex flex-col justify-end pb-1.5">
              <label className={`flex items-center gap-2 text-xs text-ps-label ${isLocked ? "opacity-50" : "cursor-pointer"}`}>
                <input type="checkbox" checked={isReverseCharge} disabled={isLocked}
                  onChange={(e) => setIsReverseCharge(e.target.checked)} className="rounded" />
                Reverse charge
              </label>
              <p className="mt-1 text-3xs text-ps-hint">
                {isLocked ? "Frozen once issued (CGST Act §34)." : "The recipient pays the tax, not this client (CGST §9(3)/(4))."}
              </p>
            </div>
          </div>

          <PlatformSale supply={ecommerceSupply} gstin={ecommerceGstin} locked={isLocked}
            onSupply={(v) => { setEcommerceSupply(v); if (!v) setEcommerceGstin(""); }} onGstin={setEcommerceGstin} />
          <TaxCollected state={tcs} onChange={setTcs} answer={taxCollected} invoiceDate={invoiceDate} locked={isLocked} />
          <WhereItGoes value={destination} isExport={showsShippingBill} locked={isLocked} onChange={setDestination} />

          {/* THE SHIPPING BILL — GSTR-1 Table 6A (migration 349).
              Shown for a supply that leaves India: a zero-rated supply, or one
              whose place of supply is 96 (outside India). NOT for an SEZ supply
              or a deemed export, which are Tables 6B and 6C and have no
              shipping bill.

              Editable after issue, unlike everything above it. Customs issues
              the shipping bill AFTER the invoice, so freezing these at issue
              would mean they could never be recorded at all. */}
          {showsShippingBill && (
            <div className="mt-3 pt-3 border-t border-ps-border">
              <p className="text-xs font-medium text-ps-label mb-2">
                Shipping bill
                <span className="ml-1 font-normal text-ps-hint">
                  — GSTR-1 Table 6A. On an export made on payment of IGST this is
                  what the refund is matched against (CGST Rule 96(1)); customs
                  issues it after the invoice, so it can still be filled in once
                  the invoice is issued.
                </span>
              </p>
              <div className="grid grid-cols-1 lg:grid-cols-3 gap-3 max-sm:grid-cols-1">
                <div>
                  <label htmlFor="inv-sb-no" className="block text-xs font-medium text-ps-label mb-1">Shipping bill no.</label>
                  <Input id="inv-sb-no" type="text" value={shippingBillNo}
                    onChange={(e) => setShippingBillNo(e.target.value)}
                    size="sm" />
                </div>
                <div>
                  <label htmlFor="inv-sb-date" className="block text-xs font-medium text-ps-label mb-1">Shipping bill date</label>
                  {/* The anchor is the invoice date and only picks the year of a short date typed here (15/4); it is not a side: customs normally issues the bill AFTER the invoice but nothing here
                      reads how far before it one may be dated, so the box is bounded by today in India (a day that has happened) and by nothing relative to the anchor. */}
                  <DateInput id="inv-sb-date" value={shippingBillDate}
                    notAfter={todayIstISO()}
                    onChange={setShippingBillDate} onStateChange={dates.watch("shippingBillDate", "Shipping bill date", { afterMax: true })}
                    anchor={invoiceDate} near={invoiceDate || null}
                    size="sm" />
                </div>
                <div>
                  <label htmlFor="inv-port-code" className="block text-xs font-medium text-ps-label mb-1">Port code</label>
                  <Input id="inv-port-code" type="text" value={portCode} maxLength={6}
                    onChange={(e) => setPortCode(e.target.value.toUpperCase())}
                    placeholder="INMAA1"
                    size="sm" className="uppercase" />
                  <p className="mt-1 text-3xs text-ps-hint">
                    ICEGATE port code, 6 characters.
                  </p>
                </div>
              </div>
            </div>
          )}

          {/* Anything other than a plain domestic taxable sale is worth seeing
              before issuing — these are the invoices that get filed in the wrong
              GSTR-1 table when nobody looks. Presentational only. */}
          {!isLocked && isNonStandard({ supplyType, invoiceType, isReverseCharge }) && (
            <p className="mt-3 text-2xs text-state-attention bg-state-attention-surface border border-state-attention-border rounded-lg px-3 py-2">
              This invoice is not an ordinary domestic taxable sale, so it will be reported
              in a different part of GSTR-1. Check the classification before issuing —
              it cannot be changed afterwards without a credit note.
            </p>
          )}
          {!isLocked && <ClassificationNotice question={classificationQuestion({ supplyType, invoiceType, isReverseCharge }, supplyStateCode, totals, { ecommerceSupply, ecommerceGstin, invoiceDate })} />}

          {/* Multi-currency (create-only) */}
          {!mode.currencyIsFrozen && mcActive && (
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mt-3 pt-3 border-t border-ps-border max-sm:grid-cols-1">
              <div>
                <label className="block text-xs font-medium text-ps-label mb-1">Currency</label>
                <Select aria-label="Currency" value={currency} onChange={(e) => { setCurrency(e.target.value); setExchangeRate(""); }}
                  size="sm">
                  <option value="">INR (default)</option>
                  {currencies.filter((c) => c.code !== "INR").map((c) => (
                    <option key={c.code} value={c.code}>{c.code}{c.display_name ? ` — ${c.display_name}` : ""}</option>
                  ))}
                </Select>
              </div>
              {isForeign && (
                <div>
                  <label className="block text-xs font-medium text-ps-label mb-1">Exchange Rate *</label>
                  <Input aria-label="Exchange Rate" type="number" min="0" step="0.0001" value={exchangeRate} onChange={(e) => setExchangeRate(e.target.value)}
                    placeholder={`1 ${currency} = ? INR`}
                    size="sm" className="text-right font-mono" />
                  {fieldErr(validation.errors.exchangeRate)}
                </div>
              )}
            </div>
          )}
          {mode.currencyIsFrozen && isForeign && (
            <div className="mt-3 bg-brand-surface border border-brand-light rounded-lg px-3 py-2 text-2xs text-brand">
              Foreign-currency invoice ({currency}, rate {exchangeRate || "—"}) — currency and rate are frozen after creation.
            </div>
          )}
        </section>

        {/* Line items — Product/Service-driven (Final Invoice Workflow
            Alignment, refined). Product/Service is the FIRST cell of every
            line — there is no separate header-level "+ Add Product/Service"
            control and no separate "custom line" path: every line traces
            back to a Product/Service, existing or newly created inline, or
            is left to plain manual entry via the still-editable Description
            cell. "Add line" and end-of-row Tab both create a new row whose
            first field is the Product/Service selector, never a blank
            Description box. */}
        <section className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
          <div className="mb-2 flex items-center justify-between gap-3">
            <h2 className="whitespace-nowrap text-xs font-semibold text-ps-body">Line items</h2>
            {!isLocked && (
              <div className="flex flex-wrap items-center justify-end gap-x-4 gap-y-1">
                {inclusiveOffered && <AmountsAreSwitch id="inv-amounts-are" value={amountsAre} onChange={setAmountsAre} />}
                <label className="flex items-center gap-1.5 cursor-pointer select-none">
                  <input
                    type="checkbox"
                    checked={showCess}
                    onChange={(e) => setShowCess(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-ps-border-strong accent-brand-dark"
                  />
                  <span className="text-2xs text-ps-label">Compensation cess</span>
                </label>
                <label className="flex items-center gap-1.5 cursor-pointer select-none">
                  <input type="checkbox" checked={ledgerColumn} disabled={linesNameALedger} onChange={(e) => setShowLedger(e.target.checked)}
                    title={linesNameALedger ? "Shown because a line posts to a ledger other than Sales" : undefined}
                    className="h-3.5 w-3.5 rounded border-ps-border-strong accent-brand-dark" />
                  <span className="text-2xs text-ps-label">Sales ledger</span>
                </label>
              </div>
            )}
          </div>
          {inclusiveOn && <AmountsAreNote />}
          <DocumentCostCentre centres={costCentres} lines={lines} posted={isLocked} onChange={(id) => setLines((prev) => withCentreOnEvery(prev, id))} />
          {isLocked && (
            <p className="mb-2 text-3xs text-ps-hint">
              Frozen once issued — issue a Credit Note to correct a quantity, rate, or item (CGST Act §34). Units stay editable.
            </p>
          )}
          <div className="overflow-x-auto">
            <table className={`ps-stack w-full text-xs ${lineTableWidth}`}>
              <thead>
                <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                  <th className="pb-2 text-left font-semibold w-40">Product/Service *</th>
                  <th className="pb-2 text-left font-semibold">Description</th>
                  <th className="pb-2 text-left font-semibold w-28">HSN/SAC</th>
                  <th className="pb-2 text-right font-semibold w-20">Qty</th>
                  <th className="pb-2 text-left font-semibold w-16">Unit</th>
                  <th className="pb-2 text-right font-semibold w-28">{inclusiveOn ? "Price incl. GST" : "Rate"} ({isForeign ? currency : "₹"})</th>
                  <th className="pb-2 text-right font-semibold w-20">GST %</th>
                  {/* CGST §15(3)(a) — a discount given before or at the time of
                      supply and RECORDED IN THE INVOICE is excluded from the
                      value of supply. A percentage, because a trade discount
                      comes off a price list; the API also takes a flat amount,
                      for an importer or an integration. */}
                  <th className="pb-2 text-right font-semibold w-20">Disc %</th>
                  {/* GST (Compensation to States) Act 2017 s.8(2) levies "on
                      the basis of VALUE, QUANTITY or on such basis" — hence
                      two columns, added rather than compared. Coal is per
                      tonne, aerated waters are a percentage, cigarettes are
                      both. Per unit of THIS LINE'S UQC: nothing converts
                      tonnes to kilograms. */}
                  {showCess && (
                    <>
                      <th className="pb-2 text-right font-semibold w-20" title="Compensation cess, ad valorem">Cess %</th>
                      <th className="pb-2 text-right font-semibold w-24" title="Compensation cess per unit of this line's UQC">Cess/unit</th>
                    </>
                  )}
                  {ledgerColumn && <th className="pb-2 text-left font-semibold w-36">Sales ledger</th>}
                  <th className="pb-2 text-right font-semibold w-24">Amount</th>
                  <th className="pb-2 w-6" />
                </tr>
              </thead>
              <tbody className="divide-y divide-ps-border">
                {lines.map((line, idx) => {
                  // Same canonical mirror the summary uses, so the per-line
                  // column and the invoice total can never disagree with the
                  // server (or with each other).
                  // The line's own §15(3)(a) discount, applied here too — an
                  // Amount column that ignored it would disagree with the
                  // summary the moment a discount was typed. The DOCUMENT
                  // discount is deliberately NOT in this figure: it is a
                  // deduction from the bill, allocated pro-rata, and showing a
                  // share of it against one row would make the column stop
                  // being qty x rate less this line's own discount.
                  const lineTotal = (() => {
                    const read = linesRead[idx];
                    const heads = computeLineGst({ ...read, gst_rate: read.gst_rate ?? 0 }, isInterstate);
                    const bps = percentBpsOf(read.discountPercent);
                    // Compensation cess rides on whatever taxable value the
                    // §15(3)(a) branch below settles on, and is added to the
                    // Amount column because the customer pays it. Omitting it
                    // would make this column disagree with the summary the
                    // moment a cess rate was typed — the same trap the
                    // discount comment above records.
                    const cessOn = (taxable: number) => lineCess(
                      taxable,
                      quantityFromInput(read.qty),
                      percentBpsOf(read.cessPercent) ?? 0,
                      read.cessPerUnit?.trim()
                        ? (paiseFromRupeeInput(read.cessPerUnit.trim()) ?? 0) : 0,
                    ).cess_paise;
                    if (bps === null) {
                      return heads.line_total_paise + cessOn(heads.taxable_paise);
                    }
                    const d = discountPaise(heads.taxable_paise, bps);
                    if (d === null) {
                      return heads.line_total_paise + cessOn(heads.taxable_paise);
                    }
                    const net = splitLineGst(
                      heads.taxable_paise - d,
                      gstRateBpsFromPercent(read.gst_rate ?? 0),
                      isInterstate,
                    );
                    return net.line_total_paise + cessOn(heads.taxable_paise - d);
                  })();
                  const taxed = linesRead[idx];
                  const invalid = !isLocked && attempted && !isValidLine(line) && (line.description.trim() || line.rate || line.hsn_sac);
                  return (
                    <tr key={line._k} className={invalid ? "bg-state-problem-surface/40" : undefined}>
                      <td data-label="Product/Service *" data-stack="wide" className="py-1.5 pr-2">
                        {line.chargeKind ? (
                          <ChargeKindSelect value={line.chargeKind} disabled={isLocked} ariaLabel={`Line ${idx + 1} charge`}
                            onChange={(chargeKind) => setLine(idx, { chargeKind })} />
                        ) : (
                        <ServiceCataloguePicker
                          ref={(el) => { productRefs.current[idx] = el; }}
                          clientId={clientId}
                          value={line.product}
                          onPick={(item) => onPickProduct(idx, item)}
                          size="sm"
                          disabled={isLocked}
                          ariaLabel={`Line ${idx + 1} product or service`}
                        />
                        )}
                      </td>
                      <td data-label="Description" data-stack="wide" className="py-1.5 pr-2">
                        {/* Plain, editable — NOT a search box (Final Invoice
                            Workflow Alignment). Description is filled by
                            picking a Product/Service on this row and stays
                            freely editable afterwards; it never searches
                            history. */}
                        <Input ref={(el) => { descRefs.current[idx] = el; }}
                          value={line.description} onChange={(e) => setLine(idx, { description: e.target.value })}
                          onKeyDown={(e) => onLineKeyDown(e, idx)}
                          disabled={isLocked}
                          placeholder={line.chargeKind ? chargeLabel(line.chargeKind) : "Description"} aria-label={`Line ${idx + 1} description`}
                          size="sm" className="px-2 py-1" />
                        <LineCostCentre centres={costCentres} value={line.costCentreId ?? ""} disabled={isLocked} ariaLabel={`Line ${idx + 1} cost centre`} onChange={(id) => setLine(idx, { costCentreId: id || undefined })} />
                        {/* POST-A-104: a line raised from a sales order bills that order's line, and its quantity is checked against what
                            the order has left when it is saved and again when it is issued. Said on the line, with a way to stop. */}
                        {line.salesOrderLineId && (
                          <p className="mt-0.5 text-xs text-ps-label" data-testid={`line-${idx + 1}-bills-an-order`}>
                            Bills a line of a sales order
                            {!isLocked && (
                              <>
                                {" · "}
                                <button type="button" className="underline hover:text-ps-ink"
                                  onClick={() => setLine(idx, { salesOrderLineId: undefined })}>
                                  stop billing the order
                                </button>
                              </>
                            )}
                          </p>
                        )}
                      </td>
                      <td data-label="HSN/SAC" className="py-1.5 pr-2">
                        {/* Auto-filled from the Product/Service pick; renders
                            as static text + "Change" (chrome="plain"), not
                            an always-visible dropdown — the invoice-level
                            override for this line, searching the firm's own
                            HSN/SAC Library (never writes back to the
                            Product/Service master). */}
                        {line.chargeKind ? (
                          <ChargeGoesWith charge={line} lines={lines} disabled={isLocked} ariaLabel={`Line ${idx + 1} goes with`}
                            onChange={(goesWith) => setLine(idx, { goesWith })} />
                        ) : (
                        <HsnLookup clientId={clientId} value={line.hsn_sac} onChange={(v) => setLine(idx, { hsn_sac: v })}
                          onPick={(p) => {
                            const patch: Partial<InvoiceLine> = {};
                            if (p.gst_rate_bps != null) patch.gst_rate = gstRateToPercent(p.gst_rate_bps);
                            if (p.uqc) patch.unit = p.uqc;
                            setLine(idx, patch);
                          }}
                          size="sm" chrome="plain" placeholder="Set HSN/SAC" ariaLabel="HSN or SAC code" disabled={isLocked} />
                        )}
                      </td>
                      <td data-label="Qty" className="py-1.5 pr-2">
                        {line.chargeKind ? <span className="block text-right text-ps-hint">—</span> : (
                        <Input type="number" min="0" step="0.001" value={line.qty} onChange={(e) => setLine(idx, { qty: e.target.value })}
                          onKeyDown={(e) => onLineKeyDown(e, idx)} disabled={isLocked} aria-label={`Line ${idx + 1} quantity`}
                          size="sm" className="figure-box min-w-[4.25rem] text-right px-2 py-1" />
                        )}
                      </td>
                      <td data-label="Unit" className="py-1.5 pr-2">
                        {/* Unit (UQC) only for goods — CGST Rule 46(i) requires
                            it for goods lines, not services. `line.product`
                            is only populated by a pick THIS session (existing
                            lines aren't rehydrated with the full product), so
                            a saved good line is recognised by already having
                            a unit value once one has been set. Its own column
                            (not squeezed into the Qty cell) — that used to
                            shrink the Qty input to a sliver whenever a goods
                            line made the Unit select appear alongside it. */}
                        {!line.chargeKind && (line.product?.kind === "good" || !!line.unit) ? (
                          <Select value={line.unit} onChange={(e) => setLine(idx, { unit: e.target.value })}
                            aria-label={`Line ${idx + 1} unit`}
                            size="row" className="text-ps-label">
                            <option value="">Unit</option>
                            {UQC_CODES.map((u) => <option key={u.code} value={u.code}>{u.code}</option>)}
                          </Select>
                        ) : (
                          <span className="text-ps-hint">—</span>
                        )}
                      </td>
                      <td data-label={`${inclusiveOn ? "Price incl. GST" : "Rate"} (${isForeign ? currency : "₹"})`} className="py-1.5 pr-2">
                        {inclusiveOn ? (
                          <InclusivePriceCell lineNumber={idx + 1} typed={inclusive.typed[line._k] ?? ""} state={inclusive.states[line._k]}
                            rateText={line.rate} onType={(t) => inclusive.type(line._k, t)} onKeyDown={(e) => onLineKeyDown(e, idx)} />
                        ) : (
                        <div className="flex items-center gap-1">
                          <Input type="number" min="0" step="0.01" value={line.rate} onChange={(e) => setLine(idx, { rate: e.target.value })}
                            onKeyDown={(e) => onLineKeyDown(e, idx)} disabled={isLocked} placeholder="0.00" aria-label={`Line ${idx + 1} rate`}
                            size="sm" className="figure-box min-w-[5.5rem] text-right px-1 py-1" />
                          {/* A price that includes GST, worked back by the server (POST-A-490). Not offered on a locked invoice, nor
                              on a foreign-currency one: an export carries no GST to be included, and the rate there is not in rupees. */}
                          {!isLocked && !isForeign && (
                            <button type="button" onClick={() => setInclusiveFor(line._k)} tabIndex={-1}
                              aria-label={`Line ${idx + 1}: work out the rate from a price including GST`}
                              title="Work out the rate from a price including GST" data-inclusive-open=""
                              className="shrink-0 rounded p-1 max-lg:p-1.5 text-ps-hint hover:bg-ps-bg hover:text-brand focus:outline-hidden focus-visible:ring-2 focus-visible:ring-brand">
                              <Calculator size={13} aria-hidden />
                            </button>
                          )}
                        </div>
                        )}
                      </td>
                      <td data-label="GST %" className="py-1.5 pr-2">
                        {/* Last editable column: spreadsheet-style Tab here
                            always lands on the NEXT row's Product/Service
                            cell, creating that row first if this is the last
                            one (see onGstKeyDown). */}
                        {line.chargeKind ? <span className="block text-ps-label">{taxed.gst_rate !== null && (taxed.hsn_sac || taxed.gst_rate) ? `${taxed.gst_rate}%` : "—"}</span> : (
                        <Select value={line.gst_rate ?? ""} onChange={(e) => setLine(idx, { gst_rate: gstRatePercentFromSelect(e.target.value) })}
                          onKeyDown={(e) => onGstKeyDown(e, idx)}
                          disabled={isLocked}
                          aria-label={`Line ${idx + 1} GST rate`}
                          size="sm" className="pl-2 py-1">
                          <option value="">Choose</option>
                          {gstRateOptions(line.gst_rate).map((r) => <option key={r} value={r}>{r}%</option>)}
                        </Select>
                        )}
                      </td>
                      <td data-label="Disc %" className="py-1.5 pr-2">
                        <Input type="number" min="0" max="100" step="0.01"
                          value={line.discountPercent ?? ""}
                          onChange={(e) => setLine(idx, { discountPercent: e.target.value })}
                          onKeyDown={(e) => onLineKeyDown(e, idx)} disabled={isLocked}
                          placeholder="0" aria-label={`Line ${idx + 1} discount percent`}
                          size="sm" className="text-right px-2 py-1" />
                      </td>
                      {showCess && (
                        <>
                          <td data-label="Cess %" className="py-1.5 pr-2">
                            {line.chargeKind ? <span className="block text-right text-ps-label">{taxed.cessPercent?.trim() ? `${taxed.cessPercent.trim()}%` : "—"}</span> : (
                            <Input type="number" min="0" step="0.01"
                              value={line.cessPercent ?? ""}
                              onChange={(e) => setLine(idx, { cessPercent: e.target.value })}
                              onKeyDown={(e) => onLineKeyDown(e, idx)} disabled={isLocked}
                              placeholder="0" aria-label={`Line ${idx + 1} compensation cess percent`}
                              size="sm" className="text-right px-2 py-1" />
                            )}
                          </td>
                          <td data-label="Cess/unit" className="py-1.5 pr-2">
                            {line.chargeKind ? <span className="block text-right text-ps-hint">—</span> : (
                            <Input type="number" min="0" step="0.01"
                              value={line.cessPerUnit ?? ""}
                              onChange={(e) => setLine(idx, { cessPerUnit: e.target.value })}
                              onKeyDown={(e) => onLineKeyDown(e, idx)} disabled={isLocked}
                              placeholder="0.00" aria-label={`Line ${idx + 1} compensation cess per unit`}
                              size="sm" className="text-right px-2 py-1" />
                            )}
                          </td>
                        </>
                      )}
                      {ledgerColumn && (
                        <td data-label="Sales ledger" data-stack="wide" className="py-1.5 pr-2">
                          <IncomeLedgerPicker from={incomeLedgers} value={line.incomeAccountId ?? ""} disabled={isLocked}
                            onChange={(id) => setLine(idx, { incomeAccountId: id || null })}
                            ariaLabel={`Line ${idx + 1} sales ledger`} placeholder="Item's own, or Sales" />
                        </td>
                      )}
                      <td data-label="Amount" className="py-1.5 px-2 text-right text-ps-body"><span className="block font-mono">{taxed.gst_rate !== null && lineTotal > 0 ? fmtAmt(lineTotal) : "—"}</span></td>
                      <td data-stack="remove" className="py-1.5">
                        {lines.length > 1 && !isLocked && (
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
          {!isLocked && (
            <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1">
              <button
                type="button"
                onClick={addLine}
                className="inline-flex items-center gap-1 text-xs font-medium text-link hover:text-link-hover max-lg:py-1.5"
              >
                <Plus size={13} /> Add line
              </button>
              <button type="button" onClick={addCharge}
                className="inline-flex items-center gap-1 text-xs font-medium text-link hover:text-link-hover max-lg:py-1.5">
                <Plus size={13} /> Add freight, packing or insurance
              </button>
            </div>
          )}
          {lines.some((l) => l.chargeKind) && <ChargesNote />}
          {ledgerColumn && <IncomeLedgersUnread of={incomeLedgers} />}
          {fieldErr(validation.errors.lines)}
          {!isLocked && <LineRateNotices on={invoiceDate} lines={lines} side="sale" onUse={(idx, gst_rate) => setLine(idx, { gst_rate })} />}
          {!isLocked && <RecordedRateHint lines={lines} invoiceDate={invoiceDate} onUse={(idx, gst_rate) => setLine(idx, { gst_rate })} />}
          {priceNotice && !isLocked && (
            <p className="mt-2 text-xs text-ps-label" role="status">{priceNotice}</p>
          )}
        </section>

        {/* Notes */}
        <section className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
          <label className="block text-xs font-medium text-ps-label mb-1">Notes</label>
          <Textarea aria-label="Notes" value={notes} onChange={(e) => setNotes(e.target.value)} rows={2}
            placeholder="Optional notes shown on the invoice (terms, PO reference…)"
            size="sm" />
          {isEdit && !isLocked && (
            <p className="mt-2 text-3xs text-ps-hint">
              Editing a draft. GST is recomputed by the backend on save.
            </p>
          )}
          {isLocked && (
            <p className="mt-2 text-3xs text-ps-hint">
              This invoice is issued — only reference, notes, payment terms, due date and line units can still change.
              To correct the amount, dates, customer or line items, issue a Credit Note instead (CGST Act §34).
            </p>
          )}
        </section>

        <section className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
          <KeptDocuments clientId={clientId} value={kept} onChange={setKept} readOnly={isLocked} onUnadded={setLinkNotAdded} />
        </section>

        {error && <Callout tone="problem">{error}</Callout>}
        {shippingBillRefusal.shown && <div ref={shippingBillRefusalRef}><Callout tone="problem">{shippingBillRefusal.shown}</Callout></div>}
        {shippingEvidenceRefusal.shown && <div ref={shippingEvidenceRefusalRef} data-removed-evidence><Callout tone="problem">{shippingEvidenceRefusal.shown}</Callout></div>}
        {dueDateRefusal.shown && <div ref={dueDateRefusalRef}><Callout tone="problem">{dueDateRefusal.shown}</Callout></div>}
      </div>
      {(() => {
        const at = inclusiveFor === null ? -1 : lines.findIndex((l) => l._k === inclusiveFor);
        if (at < 0) return null;
        const line = lines[at];
        return (
          <InclusivePriceDialog
            clientId={clientId}
            lineNumber={at + 1}
            line={{ qty: line.qty, gstRatePercent: line.gst_rate, discountPercent: line.discountPercent,
              cessPercent: line.cessPercent, cessPerUnit: line.cessPerUnit }}
            onUse={(rate) => setLine(at, { rate })}
            onClose={() => setInclusiveFor(null)}
          />
        );
      })()}
    </InvoiceWorkspaceLayout>
  );
}

function Row({ label, value, muted }: { label: string; value: string; muted?: boolean }) {
  return (
    <div className={`flex justify-between ${muted ? "text-ps-hint" : "text-ps-label"}`}>
      <span>{label}</span>
      <span className="font-mono">{value}</span>
    </div>
  );
}
