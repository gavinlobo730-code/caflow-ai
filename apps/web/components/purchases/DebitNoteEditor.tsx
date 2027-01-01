"use client";

/**
 * DebitNoteEditor — dedicated create/edit experience for Purchase Debit
 * Notes, mirroring PurchaseBillEditor's architecture (InvoiceWorkspaceLayout,
 * dirty-changes guard, per-field validation, live GST preview, attachment)
 * instead of the old inline modal on the Purchases page. No business logic
 * is duplicated: totals shown here are a preview (lib/purchases/
 * debitNoteEditor.ts, unit-tested, matches the backend's own
 * _compute_line_gst exactly); the backend remains authoritative and
 * recomputes everything on save.
 *
 * Once issued, a debit note is immutable except notes/document_url (CGST Act
 * §34 — correct it with a fresh note, not an edit); there is deliberately no
 * Cancel/reversal path, unlike Purchase Bills.
 */
import { parseLineAmounts } from "@/lib/money/lineInput";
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
import { Trash2, Plus, Loader2, AlertCircle, Upload } from "lucide-react";
import { InvoiceWorkspaceLayout } from "@/components/invoices/InvoiceWorkspaceLayout";
import { DocumentRegistrationField, useDocumentRegistrations } from "@/components/invoices/DocumentRegistrationField";
import { registrationPayload, shownGstin } from "@/lib/invoices/documentRegistration";
import { VendorLookup, type VendorLike } from "@/components/lookups/VendorLookup";
import { EntityLookup } from "@/components/lookups/EntityLookup";
import { HsnLookup } from "@/components/lookups/HsnLookup";
import { ServiceCataloguePicker } from "@/components/lookups/ServiceCataloguePicker";
import { GoodsReturnedChoice } from "@/components/inventory/GoodsReturnedChoice";
import type { GoodsReturned } from "@/lib/inventory/goodsReturned";
import type { ServiceCatalogueItem } from "@/lib/catalogue/service";
import { UQC_CODES } from "@/lib/constants/uqc";
import { hasChanges, useUnsavedChanges } from "@/lib/invoices/dirtyState";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { apiCall, getAuthToken, cessInputsFromStored, fmt, gstRateOptions, gstRateToPercent, linesCarryCess } from "@/lib/invoices/shared";
import { cessPayload } from "@/lib/invoices/lineItemPayload";
import { blockedCreditFromStored, blockedCreditPayload } from "@/lib/purchases/noteBlockedCredit";
import { NoteLineBlockedCredit } from "@/components/purchases/NoteLineBlockedCredit";
import { editedChoice, editedText } from "@/lib/forms/editedValue";
import { failureSentence, jsonPlain, type UntypedJson, LONG_REQUEST_BOUND_MS } from "@/lib/api/failureSentence";
import { fetchUpload, type UploadProgress as BytesSent } from "@/lib/api/uploadWithProgress";
import { UploadProgress } from "@/components/ui/upload-progress";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { todayIstISO } from "@/lib/dates/format";
import {
  isValidDebitNoteLine, previewDebitNoteTotals, validateDebitNoteEditor,
  type DebitNoteEditorLine,
} from "@/lib/purchases/debitNoteEditor";
import { Callout } from "@/components/ui/callout";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { Input, Select, Textarea } from "@/components/ui/field";
import { useDateProblems } from "@/lib/dates/useDateProblems";
import { explainMfaRefusal } from "@/lib/auth/mfaRefusal";
import { mainAction } from "@/lib/keys/onScreen";
import type { Body } from "@/lib/api/contract";
import { useTaxHeads } from "@/lib/gst/useTaxHeads";
import { chosenRate, gstRatePercentFromSelect, rateNotChosen } from "@/lib/invoices/rateChosen";
import { TaxHeadsChoice } from "@/components/gst/TaxHeadsChoice";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const EMPTY_LINE: DebitNoteEditorLine = { description: "", hsn_sac: "", qty: "1", rate: "", gst_rate: null, unit: "", service_catalogue_id: "" };

type EditorLine = DebitNoteEditorLine & { _k: number; product?: ServiceCatalogueItem | null };

function todayISO(): string {
  return todayIstISO();
}

/** Purchase-side product/service prefill — uses purchase_price_paise, NOT
 * default_rate_paise (the sell price), same fix as PurchaseBillEditor. */
function purchaseServiceToLine(item: ServiceCatalogueItem): Partial<DebitNoteEditorLine> {
  return {
    description: (item.description ?? "").trim(),
    hsn_sac: item.hsn_sac ?? "",
    rate: item.purchase_price_paise ? String(item.purchase_price_paise / 100) : "",
    gst_rate: item.gst_rate_bps == null ? null : item.gst_rate_bps / 100,
    unit: item.unit ?? "",
  };
}

export interface OpenBillOption {
  id: string;
  our_reference: string | null;
  bill_no: string | null;
  net_payable_paise: number;
  paid_paise: number;
  debited_paise: number;
  credit_note_paise: number;
  txn_currency: string;
  is_reverse_charge: boolean;
}

function billOutstanding(b: OpenBillOption): number {
  return b.net_payable_paise + (b.credit_note_paise ?? 0) - b.paid_paise - b.debited_paise;
}

/** Server line shape (from GET /api/debit-notes/{id}). */
export interface DebitNoteLineDetail {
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
  /** CGST Act s.17(5) mark (migration 685): false = the line's credit is blocked, with its clause. Absent = eligible. */
  itc_eligible?: boolean | null;
  blocked_credit_reason?: string | null;
}

export interface DebitNoteDetail extends StoredNoteCurrency {
  id: string;
  vendor_id: string;
  debit_note_no: string;
  debit_note_date: string;
  purchase_bill_id?: string | null;
  reason?: string | null;
  /** Whether the goods on the note physically went back to the supplier (null = not stated). The server obeys it. */
  goods_returned?: boolean | null;
  is_interstate?: boolean;
  /** The client's GST registration it is received under (POST-B-091); null is the main registration. */
  registration_gstin?: string | null;
  is_reverse_charge?: boolean;
  status: string;
  notes?: string | null;
  document_url?: string | null;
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
  lines: DebitNoteLineDetail[];
}

function detailLinesToEditorLines(lines: DebitNoteDetail["lines"]): EditorLine[] {
  return lines.map((l, i) => ({
    description: l.description ?? "",
    hsn_sac: l.hsn_sac ?? "",
    qty: String(l.quantity ?? 1),
    rate: String((l.rate_paise ?? 0) / 100),
    gst_rate: gstRateToPercent(l.gst_rate_bps),
    // Compensation cess (migration 615), rehydrated because a draft's save re-sends every line and the server derives the cess
    // from what is sent: a limb the editor did not carry would be a cess silently taken off a note nobody meant to change.
    ...cessInputsFromStored(l),
    // The s.17(5) mark (POST-A-459), rehydrated for the same reason: a draft's save re-sends every line.
    ...blockedCreditFromStored(l),
    unit: l.unit ?? "",
    service_catalogue_id: l.service_catalogue_id ?? "",
    costCentreId: l.cost_centre_id ?? undefined,
    _k: i,
  }));
}

export function DebitNoteEditor({
  clientId, clientName, vendors, existing, duplicateSeed, onDone, onCancel,
}: {
  clientId: string;
  clientName?: string;
  vendors: VendorLike[];
  /** Set → edit an existing draft/issued note (PATCH). Absent/null → create (POST). */
  existing?: DebitNoteDetail | null;
  /** "Duplicate debit note" prefill — create mode only. purchase_bill_id is
   * deliberately NOT copied (see lib/purchases/debitNoteDuplicateSeed.ts). */
  duplicateSeed?: DebitNoteDetail | null;
  onDone: (message: string) => void;
  onCancel: () => void;
}) {
  const today = todayISO();
  const isEdit = !!existing;
  // The suppliers this client billed against most recently go to the top of the picker (POST-A-155); nothing is pre-selected.
  const recentVendorIds = useRecentPartyIds(api.vendors.recent, clientId, !isEdit);
  const recentVendors = useMemo(() => recentFirst(recentVendorIds, vendors), [recentVendorIds, vendors]);
  const initialLines: EditorLine[] =
    existing && (existing.lines ?? []).length > 0 ? detailLinesToEditorLines(existing.lines)
    // A copy is against no document yet, so it is in rupees: amounts in another currency are not copied into it (POST-A-585).
    : duplicateSeed && (duplicateSeed.lines ?? []).length > 0
      ? ((duplicateSeed.txn_currency ?? "INR") === "INR" ? detailLinesToEditorLines(duplicateSeed.lines) : withoutAmounts(detailLinesToEditorLines(duplicateSeed.lines)))
    : [{ ...EMPTY_LINE, _k: 0 }];

  const [vendorId, setVendorId] = useState(existing?.vendor_id ?? duplicateSeed?.vendor_id ?? "");
  const [dnDate, setDnDate] = useState(existing?.debit_note_date ?? today);
  const [reason, setReason] = useState(existing?.reason ?? duplicateSeed?.reason ?? "");
  // A copy of a note does not copy its answer: whether goods went back is a fact about THIS return, asked again.
  const [goodsReturned, setGoodsReturned] = useState<GoodsReturned>(existing?.goods_returned ?? null);
  const isCopy = !!duplicateSeed;
  const [notes, setNotes] = useState(existing?.notes ?? duplicateSeed?.notes ?? "");
  const [billId, setBillId] = useState(existing?.purchase_bill_id ?? "");
  const [openBills, setOpenBills] = useState<OpenBillOption[]>([]);
  // A read of the vendor's bills that did not come is not a vendor with none (POST-A-527): the picker says so.
  const [openBillsUnread, setOpenBillsUnread] = useState(false);
  const [isReverseCharge, setIsReverseCharge] = useState(existing?.is_reverse_charge ?? duplicateSeed?.is_reverse_charge ?? false);
  // Once issued, everything except notes/document_url is frozen — a
  // correction goes through a fresh note (CGST Act §34), not an edit
  // (routers/debit_notes.py's update_debit_note enforces this identically).
  const isLocked = isEdit && existing?.status !== "draft";
  // WHICH OF THE CLIENT'S GST REGISTRATIONS RECEIVED IT (POST-B-091): the bill's, for a note against one (the server records it
  // so and nothing is sent); the one chosen, for a note against none. Null until the person chooses.
  const registrations = useDocumentRegistrations(clientId);
  const storedRegistration = existing?.registration_gstin ?? null;
  const [registrationChoice, setRegistrationChoice] = useState<string | null>(null);
  const chosenRegistration = registrationChoice ?? shownGstin(registrations.list, storedRegistration);
  const registrationSent = billId ? {} : registrationPayload(registrations.list, chosenRegistration, storedRegistration);
  const registrationOnCreate = billId ? {} : registrationPayload(registrations.list, chosenRegistration, null);
  // IGST, or CGST with SGST: what the document it corrects or the two States say, unless the person says otherwise (POST-A-998).
  const heads = useTaxHeads({ clientId, side: "purchase", partyId: vendorId, documentId: billId, registrationGstin: billId ? "" : chosenRegistration ?? "",
    stored: existing ? { partyId: existing.vendor_id ?? "", documentId: existing.purchase_bill_id ?? "", isInterstate: !!existing.is_interstate } : null });
  const { isInterstate } = heads;
  const [lines, setLines] = useState<EditorLine[]>(initialLines);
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

  // Attachment — plain upload, no AI extraction (a debit note is CA-authored
  // against an existing bill, not scanned from an incoming document).
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [sent, setSent] = useState<BytesSent | null>(null);
  const [documentUrl, setDocumentUrl] = useState<string | null>(existing?.document_url ?? null);

  async function loadOpenBills(vId: string) {
    if (!vId) { setOpenBills([]); setOpenBillsUnread(false); return; }
    const supabase = getSupabaseClient();
    const { data, error } = await selectAll(() => supabase
      .from("purchase_bills")
      .select("id, our_reference, bill_no, net_payable_paise, paid_paise, debited_paise, credit_note_paise, txn_currency, is_reverse_charge")
      .eq("client_id", clientId)
      .eq("vendor_id", vId)
      .in("status", ["received", "partially_paid", "paid"])
      .order("bill_date", { ascending: false })
      .order("id"));
    // The pager hands a failure back as `error` and does not throw.
    setOpenBillsUnread(!!error);
    setOpenBills(error ? [] : data ?? []);
  }

  useEffect(() => {
    if (vendorId) loadOpenBills(vendorId);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- load once for the initial vendor (create from duplicate seed, or edit)
  }, []);

  // Rehydrate each existing line's Product/Service picker — same fix as
  // PurchaseBillEditor.tsx (detailLinesToEditorLines only keeps the id).
  useEffect(() => {
    // An edit, and ALSO a copy of a note (POST-A-371): a copy's lines carry only the item's id, and the question "did the goods come
    // back?" is asked only of a note whose lines name a good, which needs the item.
    if (!(isEdit && existing?.id) && !isCopy) return;
    const ids = Array.from(new Set(
      initialLines.map((l) => l.service_catalogue_id).filter((id): id is string => !!id),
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
          prev.map((l) => (l.service_catalogue_id && byId.has(l.service_catalogue_id) && !l.product
            ? { ...l, product: byId.get(l.service_catalogue_id) }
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
    vendorId: existing?.vendor_id ?? "",
    dnDate: existing?.debit_note_date ?? today,
    reason: existing?.reason ?? "",
    goodsReturned: (existing?.goods_returned ?? null) as GoodsReturned,
    notes: existing?.notes ?? "",
    billId: existing?.purchase_bill_id ?? "",
    headsPicked: null as boolean | null,
    isReverseCharge: existing?.is_reverse_charge ?? false,
    lines: initialLines,
    registrationChoice: null as string | null,
    rateBasis: existing?.rate_basis ?? null,
    booksRate: existing?.books_rate == null ? "" : String(existing.books_rate),
  });
  // THE NOTE IS IN ITS BILL'S CURRENCY (POST-A-585): read with the list it is picked from, or off the note itself while that list is being read.
  const picked = openBills.find((d) => d.id === billId);
  const documentCurrency = !billId ? "INR" : picked?.txn_currency ?? (billId === existing?.purchase_bill_id ? existing.txn_currency : null) ?? "INR";
  const currency = useNoteCurrency({
    kind: "debit_note", clientId, documentId: billId, currency: documentCurrency, noteDate: dnDate, stored: existing, locked: isLocked, lines,
    putLines: (change, opened) => {
      setLines(change);
      if (opened) initialSnapshot.current = { ...initialSnapshot.current, lines: change(initialSnapshot.current.lines) };
    },
  });
  // A note against a bill is under reverse charge where the bill is: the server reads it off the bill, so the box and the total do. A draft kept before they did opens in
  // line with its bill, and that is no change anybody made.
  const asItsBill = isLocked || !picked ? null : !!picked.is_reverse_charge;
  useEffect(() => {
    if (asItsBill === null) return;
    setIsReverseCharge(asItsBill);
    if (billId === existing?.purchase_bill_id) initialSnapshot.current = { ...initialSnapshot.current, isReverseCharge: asItsBill };
  }, [asItsBill, billId, existing?.purchase_bill_id]);
  const currentSnapshot = { vendorId, dnDate, reason, goodsReturned, notes, billId, headsPicked: heads.picked, isReverseCharge, lines, registrationChoice, rateBasis: currency.basis, booksRate: currency.rate };
  // The question is asked only of a note that names goods; a line's item says so. No rule here: the server decides what each answer does.
  const namesGoods = lines.some((l) => l.product?.kind === "good");
  const goodsAnswer = namesGoods && goodsReturned !== null ? goodsReturned : undefined;
  const dirty = hasChanges(initialSnapshot.current, currentSnapshot);
  const { confirmLeave } = useUnsavedChanges(dirty && !saving, undefined, confirmDialog);

  // ── Live preview totals + validation ────────────────────────────────────
  const totals = previewDebitNoteTotals(currency.linesRead, isInterstate);
  // No tax and no total is drawn while a line has no rate: 18% was what a new line started on (POST-A-998).
  const noRate = rateNotChosen(currency.linesRead, isValidDebitNoteLine);
  const withTax = (minor: number) => (noRate ? "—" : currency.money(minor));
  // Under reverse charge the supplier charged no tax, so the note moves its value alone on their account: the tax is the client's own.
  const owed = isReverseCharge ? { ...totals, cgst_paise: 0, sgst_paise: 0, igst_paise: 0, cess_paise: 0, grand_total_paise: totals.taxable_paise } : totals;
  const validation = validateDebitNoteEditor({ vendorId, debitNoteDate: dnDate, lines: currency.linesRead });

  function onVendorChange(id: string) {
    if (isEdit) return; // vendor is part of the note's identity once created — same lock rationale as Purchase Bill
    setVendorId(id);
    setBillId("");
    loadOpenBills(id);
  }

  function setLine(idx: number, patch: Partial<EditorLine>) {
    setLines((prev) => prev.map((l, i) => (i === idx ? { ...l, ...patch } : l)));
  }
  // "Amounts are" for the whole note (POST-A-587): each typed price including GST is worked back by the server, through the
  // route the bill uses, on the per-line helper's terms: not on a note that is no longer a draft, nor under reverse charge (the supplier charges no tax, so the price has none in it). Not stored: the note keeps the rate before GST.
  const [amountsAre, setAmountsAre] = useState<AmountsAre>("excluding");
  const inclusiveOffered = !isLocked && !isReverseCharge && !currency.foreign;
  const inclusiveLines = useMemo(() => lines.map((l) => ({ _k: l._k, qty: l.qty, gstRatePercent: l.gst_rate,
    cessPercent: l.cessPercent, cessPerUnit: l.cessPerUnit })), [lines]);
  const inclusive = useInclusivePrices({
    clientId, documentKind: "bill", active: inclusiveOffered && amountsAre === "including", lines: inclusiveLines,
    writeRate: (key, rate) => setLines((prev) => prev.map((l) => (l._k === key ? { ...l, rate } : l))),
  });
  const inclusiveOn = inclusiveOffered && amountsAre === "including";
  function removeLine(idx: number) {
    if (lines.length <= 1) return;
    setLines((prev) => prev.filter((_, i) => i !== idx));
  }
  function onPickProduct(idx: number, item: ServiceCatalogueItem) {
    // The catalogue's price is in rupees, so it is not put on a note in another currency.
    setLine(idx, { ...purchaseServiceToLine(item), ...(currency.foreign ? { rate: lines[idx]?.rate ?? "" } : {}), product: item, service_catalogue_id: item.id });
  }
  function addLine() {
    setLines((prev) => [...prev, { ...EMPTY_LINE, _k: nextKey() }]);
  }

  async function handleUpload() {
    if (!uploadFile) return;
    setUploading(true);
    setError(null);
    try {
      const formData = new FormData();
      formData.append("file", uploadFile);
      formData.append("client_id", clientId);
      const token = await getAuthToken();
      // Sent through the one upload door, so the screen can say how much of the file has left (POST-A-158).
      const res = await fetchUpload(`${API}/api/debit-notes/upload`, { headers: token ? { Authorization: `Bearer ${token}` } : {}, body: formData, timeoutMs: LONG_REQUEST_BOUND_MS }, "write", setSent);
      const json = await jsonPlain<UntypedJson>(res, "write");
      if (json.success && json.data?.document_url) {
        setDocumentUrl(json.data.document_url as string);
      } else {
        // A refusal at the door (too large, not an allowed kind) is an HTTP status
        // with FastAPI's `{detail}` body, not this API's {success,error} envelope.
        setError(json.error || (typeof json.detail === "string" ? explainMfaRefusal(json.detail) : null) || "Attachment upload failed.");
      }
    } catch (e) {
      // a connection that dropped may have dropped after the file was kept: the sentence says that it is not known (POST-A-410)
      setError(failureSentence(e, "Attachment upload failed.", "write"));
    } finally {
      setSent(null);
      setUploading(false);
    }
  }

  // ── Save ─────────────────────────────────────────────────────────────────
  async function save() {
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
    // An issued note's save sends the note and the attached copy only (the lines are frozen), so the create-time check of its lines (a catalogue item on each) is not asked of it, as the sales note editors do not.
    if (!isLocked && !validation.ok) {
      setError(validation.errors.vendor ?? validation.errors.debitNoteDate ?? validation.errors.lines ?? "Fix the highlighted fields.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const token = await getAuthToken();
      const linePayload = currency.linesRead.filter(isValidDebitNoteLine).map((l) => ({
        description: l.description,
        hsn_sac: l.hsn_sac || undefined,
        quantity: parseLineAmounts(l.qty, l.rate)!.quantity,
        unit: l.unit || undefined,
        // Non-null by construction: the filter above is isValidDebitNoteLine,
        // which is now parseLineAmounts itself. The old form here was
        // Math.round((parseFloat(l.rate) || 0) * 100) — exact for a plain
        // decimal and silently 100 paise for "1,25,000".
        rate_paise: parseLineAmounts(l.qty, l.rate)!.ratePaise,
        gst_rate_percent: chosenRate(l),
        service_catalogue_id: l.service_catalogue_id || undefined,
        ...(l.costCentreId ? { cost_centre_id: l.costCentreId } : {}),
        // The two cess limbs, through the one parser every editor uses (omitted when nothing was typed).
        ...cessPayload(l),
        // The s.17(5) mark (POST-A-459): nothing for an eligible line, the mark and its clause for a blocked one.
        ...blockedCreditPayload(l),
      }));

      if (isEdit && existing) {
        const patchPayload = isLocked
          ? { notes: editedText(notes, existing.notes), document_url: documentUrl || undefined }
          : {
              vendor_id: vendorId,
              debit_note_date: dnDate,
              // A DRAFT may take these two away (POST-A-399, the sixth slice): an emptied box that had a value on file is sent as null and the server clears it
              // on a draft. `x || undefined` sent nothing, so a note whose party was changed (which empties this box) went on pointing at the old party's document.
              purchase_bill_id: editedChoice(billId, existing.purchase_bill_id),
              reason: editedText(reason, existing.reason),
              goods_returned: goodsAnswer,
              is_interstate: isInterstate,
              is_reverse_charge: isReverseCharge,
              notes: editedText(notes, existing.notes),
              document_url: documentUrl || undefined,
              lines: linePayload,
              ...registrationSent,
              ...currency.answer,
            };
        const upd = await apiCall(`/api/debit-notes/${existing.id}`, "PATCH", patchPayload satisfies Body<"PATCH /api/debit-notes/{dn_id}">, token);
        if (!upd.success) throw new Error(upd.error ?? "Failed to update debit note");
      } else {
        const result = await apiCall(
          "/api/debit-notes/",
          "POST",
          {
            client_id: clientId,
            vendor_id: vendorId,
            debit_note_date: dnDate,
            purchase_bill_id: billId || undefined,
            reason: reason.trim() || undefined,
            goods_returned: goodsAnswer,
            is_interstate: heads.said,
            is_reverse_charge: isReverseCharge,
            notes: notes.trim() || undefined,
            document_url: documentUrl || undefined,
            lines: linePayload,
            ...registrationOnCreate,
            ...currency.answer,
          } satisfies Body<"POST /api/debit-notes/">,
          token,
        );
        if (!result.success) throw new Error(result.error ?? "Failed to create debit note");
      }
      onDone(isEdit ? "Debit note updated" : "Debit note saved as draft");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save debit note");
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
      {isReverseCharge && (
        <p className="text-3xs text-state-attention">
          Reverse charge — the GST above was self-assessed by you, not paid to the vendor (CGST Act §9(3)/(4)).
        </p>
      )}
      <div className="flex justify-between font-semibold text-ps-ink border-t border-ps-border pt-1.5 mt-1">
        <span>Debit Note Total</span>
        <span className="font-mono">{withTax(owed.grand_total_paise)}</span>
      </div>
      {noRate && <p className="text-3xs text-state-attention">{noRate}</p>}
      {!isLocked && picked && (
        <NoteAgainstItsDocument kind="debit_note" note={currency} totals={owed} openPaise={billOutstanding(picked)} />
      )}
      <p className="text-3xs text-ps-hint pt-1">
        Preview — GST is confirmed by the server on save.
      </p>
      {!isLocked && attempted && !validation.ok && (
        <div className="flex items-start gap-1.5 text-3xs text-state-problem bg-state-problem-surface rounded px-2 py-1.5">
          <AlertCircle size={12} className="mt-px shrink-0" />
          <span>{validation.errors.vendor ?? validation.errors.debitNoteDate ?? validation.errors.lines}</span>
        </div>
      )}
    </div>
  );

  return (
    <InvoiceWorkspaceLayout
      breadcrumbs={[
        { label: clientName || "Client", href: `/clients/${clientId}` },
        { label: "Purchases", href: `/clients/${clientId}/purchases?tab=debit-notes` },
        { label: isEdit ? `Edit ${existing?.debit_note_no || "Debit Note"}` : "New Debit Note" },
      ]}
      title={isEdit ? `Edit ${existing?.debit_note_no || "Debit Note"}` : "New Debit Note"}
      statusPill={<span className="px-2 py-0.5 rounded-full text-3xs font-medium bg-ps-muted text-ps-label">{isEdit ? (existing?.status ?? "draft") : "Draft"}</span>}
      dirtyHint={dirty ? <span className="inline-flex items-center gap-1"><span className="h-1.5 w-1.5 rounded-full bg-state-attention" /> Unsaved changes</span> : undefined}
      toolbar={toolbar}
      summary={summary}
    >
      <div className="space-y-5">
        <section className="bg-state-attention-surface border border-state-attention-border rounded-lg p-3 space-y-2">
          <p className="text-xs font-medium text-state-attention flex items-center gap-1.5"><Upload size={12} /> Attachment</p>
          {!isLocked && (<>
            <div className="flex items-center gap-2 max-sm:flex-wrap">
              <input aria-label="Attachment to upload" type="file" onChange={(e) => setUploadFile(e.target.files?.[0] ?? null)} className="text-xs text-ps-label" />
              <Button variant="plain" size="none" onClick={handleUpload} disabled={!uploadFile || uploading} className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-40">
                {uploading ? "Uploading…" : "Upload"}
              </Button>
            </div>
            <UploadProgress progress={sent} what="the attachment" />
          </>)}
          {documentUrl && (
            <p className="text-3xs text-state-attention">📎 Attachment on file — supporting evidence for this return.</p>
          )}
        </section>

        {/* Party + metadata */}
        <section className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
          <div className="grid grid-cols-2 lg:grid-cols-3 gap-3 max-sm:grid-cols-1">
            <div className="max-sm:col-span-2">
              <label className="block text-xs font-medium text-ps-label mb-1">Vendor *</label>
              <VendorLookup vendors={vendors} recent={recentVendors} value={vendorId} onChange={onVendorChange} ariaLabel="Vendor" disabled={isEdit} />
              {isEdit && <p className="mt-1 text-3xs text-ps-hint">Vendor can&apos;t be changed once a debit note exists.</p>}
              {fieldErr(validation.errors.vendor)}
            </div>
            <div className="max-sm:col-span-2">
              <label htmlFor="purchase-dn-date" className="block text-xs font-medium text-ps-label mb-1">DN Date *</label>
              <DateInput id="purchase-dn-date" value={dnDate} onChange={setDnDate} onStateChange={dates.watch("dnDate", "Debit note date")} disabled={isLocked}
                size="sm" />
              {!dates.problems.dnDate && fieldErr(validation.errors.debitNoteDate)}
              {isLocked && <p className="mt-1 text-3xs text-ps-hint">Frozen once issued — issue a fresh debit note to correct (CGST Act §34).</p>}
            </div>
            <div className="max-sm:col-span-2">
              <label className="block text-xs font-medium text-ps-label mb-1">Against Bill (optional)</label>
              <EntityLookup
                items={openBills}
                value={billId}
                onChange={setBillId}
                getId={(b) => b.id}
                getLabel={(b) => b.our_reference ?? b.bill_no ?? "—"}
                getSecondary={(b) => `${fmt(billOutstanding(b))} outstanding${b.txn_currency && b.txn_currency !== "INR" ? `, billed in ${b.txn_currency}` : ""}`}
                getSearchFields={(b) => [b.our_reference ?? "", b.bill_no ?? ""]}
                clearable
                disabled={!vendorId || isLocked}
                placeholder="— Standalone / Select bill —"
                ariaLabel="Against bill"
              />
              {openBillsUnread && (
                <p role="alert" className="mt-1 text-3xs text-state-problem">
                  The vendor&apos;s bills could not be read, so none can be chosen here. That is not a vendor with none: pick the vendor again to read them before you issue a standalone note.
                </p>
              )}
            </div>
            <DocumentRegistrationField id="pdn-registration" receiving registrations={registrations} stored={storedRegistration}
              value={chosenRegistration} onChange={setRegistrationChoice} disabled={isLocked}
              follows={billId ? "Recorded under the registration of the bill it corrects: the credit it changes was taken in that registration's return." : null}
              note={isLocked ? "Frozen once issued (CGST Act §34)." : null} />
            <div className="col-span-2 max-sm:col-span-1">
              <label className="block text-xs font-medium text-ps-label mb-1">Reason</label>
              <Input aria-label="Reason" value={reason} onChange={(e) => setReason(e.target.value)} disabled={isLocked} placeholder="Goods returned / rate correction / excess billed"
                size="sm" />
            </div>
            {namesGoods && (
              <div className="col-span-2 max-sm:col-span-1 lg:col-span-3">
                <GoodsReturnedChoice kind="debit_note" value={goodsReturned} onChange={setGoodsReturned} disabled={isLocked} />
              </div>
            )}
            <div className="max-sm:col-span-2">
              <TaxHeadsChoice heads={heads} disabled={isLocked} />
            </div>
            <div className="max-sm:col-span-2 flex flex-col justify-end gap-2 pb-1.5">
              <label className={`flex items-center gap-2 text-xs text-ps-label ${isLocked ? "opacity-50" : "cursor-pointer"}`}>
                <input type="checkbox" checked={isReverseCharge} disabled={isLocked || !!picked} onChange={(e) => setIsReverseCharge(e.target.checked)} className="rounded" />
                Reverse Charge (RCM)
              </label>
              {picked && !isLocked && <p className="text-3xs text-ps-hint">As the bill says: a note against it follows the bill.</p>}
            </div>
            <div className="col-span-2 max-sm:col-span-1 lg:col-span-3">
              <label className="block text-xs font-medium text-ps-label mb-1">Notes</label>
              <Textarea aria-label="Notes" value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Internal notes — not shown to the vendor" rows={2}
                size="sm" />
            </div>
          </div>
        </section>

        <NoteCurrencyPanel note={currency} disabled={isLocked} noteDate={dnDate} />

        {/* Line items */}
        <section className="bg-white rounded-xl border border-ps-border p-4 shadow-sm">
          <div className="mb-2 flex items-center justify-between gap-3">
            <h2 className="whitespace-nowrap text-xs font-semibold text-ps-body">Line items</h2>
            {!isLocked && (
              <div className="flex flex-wrap items-center justify-end gap-x-4 gap-y-1">
                {inclusiveOffered && <AmountsAreSwitch id="pdn-amounts-are" value={amountsAre} onChange={setAmountsAre} />}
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
              Frozen once issued — issue a fresh debit note to correct a quantity, rate, or item (CGST Act §34).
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
                  const g = previewDebitNoteTotals([read], isInterstate);
                  const invalid = !isLocked && attempted && !isValidDebitNoteLine(read) && (line.description.trim() || line.rate || line.hsn_sac);
                  return (
                    <tr key={line._k} className={invalid ? "bg-state-problem-surface/40" : undefined}>
                      <td data-label="Product/Service *" data-stack="wide" className="py-1.5 pr-2">
                        <ServiceCataloguePicker clientId={clientId} value={line.product} onPick={(item) => onPickProduct(idx, item)} size="sm" ariaLabel={`Line ${idx + 1} product or service`} />
                      </td>
                      <td data-label="Description" data-stack="wide" className="py-1.5 pr-2">
                        <Input value={line.description} onChange={(e) => setLine(idx, { description: e.target.value })} placeholder="Item description" aria-label={`Line ${idx + 1} description`}
                          size="sm" className="px-2 py-1" />
                        <NoteLineBlockedCredit index={idx} line={line} documentDate={dnDate} disabled={isLocked} onChange={(patch) => setLine(idx, patch)} />
                        <LineCostCentre centres={costCentres} value={line.costCentreId ?? ""} disabled={isLocked} ariaLabel={`Line ${idx + 1} cost centre`} onChange={(id) => setLine(idx, { costCentreId: id || undefined })} />
                      </td>
                      <td data-label="HSN/SAC" className="py-1.5 px-1">
                        <HsnLookup clientId={clientId} value={line.hsn_sac} onChange={(v) => setLine(idx, { hsn_sac: v })}
                          onPick={(p) => { if (p.gst_rate_bps != null) setLine(idx, { gst_rate: p.gst_rate_bps / 100 }); }}
                          size="sm" chrome="plain" placeholder="Set HSN/SAC" ariaLabel="HSN or SAC code" />
                      </td>
                      <td data-label="Qty" className="py-1.5 px-1">
                        <Input type="number" min="0" step="0.001" value={line.qty} onChange={(e) => setLine(idx, { qty: e.target.value })} aria-label={`Line ${idx + 1} quantity`}
                          size="sm" className="figure-box min-w-[4.25rem] text-right px-2 py-1" />
                      </td>
                      <td data-label="Unit" className="py-1.5 px-1">
                        <Select value={line.unit || ""} onChange={(e) => setLine(idx, { unit: e.target.value })} aria-label={`Line ${idx + 1} unit`}
                          size="row">
                          <option value="">— no unit —</option>
                          {UQC_CODES.map((u) => <option key={u.code} value={u.code}>{u.code}</option>)}
                        </Select>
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
                            <Input type="number" min="0" step="0.01" value={line.cessPerUnit ?? ""}
                              onChange={(e) => setLine(idx, { cessPerUnit: e.target.value })}
                              placeholder="0.00" aria-label={`Line ${idx + 1} compensation cess per unit`}
                              size="sm" className="text-right px-2 py-1" />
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
          <button type="button" onClick={addLine} className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-link hover:text-link-hover disabled:opacity-40 disabled:cursor-not-allowed max-lg:py-1.5">
            <Plus size={13} /> Add line
          </button>
          </fieldset>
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
