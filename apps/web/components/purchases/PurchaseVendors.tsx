"use client";

/**
 * The client Purchases screen's Vendors tab, in a file of its own and loaded when the tab is opened (POST-A-133). Moved unchanged from
 * `app/clients/[id]/purchases/page.tsx`.
 */
import { rowMenuAt, type RowMenuPlace } from "@/lib/ui/rowMenuPosition";
import { arrayOrEmpty } from "@/lib/api/shape";
import { usePermissions } from "@/lib/auth/AuthContext";
import { useState, useEffect, useLayoutEffect, useCallback, useMemo, useRef } from "react";
import { Plus, Upload, AlertCircle, CheckCircle, Trash2, X, MoreHorizontal, Ban, RotateCcw, Pencil, Paperclip } from "lucide-react";
import { api } from "@/lib/api";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { readAtText } from "@/lib/cache/readCache";
import { forgetVendorLists, readVendorList } from "@/lib/data/partyLists";
import { paiseFromRupeeInput, bpsFromPercentInput } from "@/lib/money/rupeeInput";
import { editedChoice, removedIdentifierProblem } from "@/lib/forms/editedValue";
import { DataTable, exportSelectedAction } from "@/components/ui/data-table";
import type { BulkAction, Column, FilterDef } from "@/lib/table/types";
import { Combobox } from "@/components/ui/combobox";
import { InterestThresholdClassSelect } from "@/components/tds/InterestThresholdClassSelect";
import { PaymentKindSelect } from "@/components/tds/PaymentKindSelect";
import { InterestPayeeInstitutionSelect } from "@/components/tds/InterestPayeeInstitutionSelect";
import CsvImportModal from "@/components/LazyCsvImportModal";
import type { ImportRow } from "@/components/CsvImportModal";
import { buildVendors, VENDOR_IMPORT_COLUMNS } from "@/lib/imports/mappers";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { PossibleDuplicatesNotice, type PossibleDuplicate } from "@/components/parties/PossibleDuplicatesNotice";
import { RowMenu } from "@/components/ui/row-menu";
import { RecordPapersDialog } from "@/components/documents/RecordPapers";
import { Modal } from "@/components/ui/modal";
import { gstinProblem } from "@/lib/gst/gstin";
import { Button } from "@/components/ui/button";
import { DateInput } from "@/components/ui/date-input";
import { SupplierTreatyRate } from "@/components/tds/TreatyArticleNote";
import { useDateProblems, useDateRefusal } from "@/lib/dates/useDateProblems";
import { removedDateProblem } from "@/lib/dates/removedDate";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { todayIstISO } from "@/lib/dates/format";
import { apiCall, apiGet, getAuthToken, HELD_DIALOG_MS } from "@/lib/invoices/shared";
import { failureSentence } from "@/lib/api/failureSentence";
import { fmt, TDS_SECTION_NAMES } from "@/components/purchases/purchasesShared";
import { computeTdsAmount, listTdsSections, type TDSAmountResult, type TDSSection } from "@/lib/data/tds";
import { formatPaise } from "@/lib/money/format";
import { mainAction } from "@/lib/keys/onScreen";

// ── Vendors ────────────────────────────────────────────────────────────────

interface VendorRow {
  id: string;
  name: string;
  gstin: string | null;
  state_code: string | null;
  pan: string | null;
  email: string | null;
  phone: string | null;
  tds_applicable: boolean;
  tds_section: string | null;
  tds_rate_bps: number;
  // null is "nobody has established it" — see the form's own note. It is not
  // a synonym for resident, even though deductions default to 26Q.
  residential_status: "resident" | "non_resident" | null;
  country_of_residence: string | null;
  opening_balance_paise: number;
  is_active: boolean;
  // apex-sales-purchases-05: the row already carried these (`.select("*")`
  // below fetches them) — they were just never typed here, because nothing
  // read them back out until the Edit action needed to prefill the form.
  gst_registration_status: string | null;
  gst_registration_ended_on?: string | null;
  tax_identification_number: string | null;
  section_195_nature_of_income: string | null;
  non_resident_payee_class: string | null;
  trc_on_file: boolean | null;
  form_10f_on_file: boolean | null;
  no_pe_declaration_on_file: boolean | null;
  no_pe_declaration_on: string | null;
  /** POST-A-408, migration 845: the day the CA found this supplier's PAN inoperative on the portal; null: not recorded. */
  pan_inoperative_from?: string | null;
  no_pe_declaration_ref: string | null;
  // POST-A-407: the member whose save put the declaration on file (an internal id; the NAME is read on the server, see `declarant`).
  no_pe_declaration_by?: string | null;
  treaty_rate_bps: number | null;
  treaty_rate_condition?: string | null;
  // TDS-30 (migration 454). Which s.194A(3)(i) limit this supplier's interest
  // is tested against; null is "nobody said" and takes the lowest. Optional in
  // the type for a row read before the column existed.
  interest_threshold_class?: string | null;
  tds_payment_kind?: string | null;
  /** POST-A-737: an institution interest paid to bears no TDS; 'none' is the CA's statement, null is nobody said. */
  interest_payee_institution?: string | null;
  // The supplier's credit terms (migrations 202 and 378). Null is "nobody has said", which is not 0 days or no limit. They were
  // set on the firm's Supplier Master until POST-A-678 merged that screen into this one.
  credit_days?: number | null;
  credit_limit_paise?: number | null;
}

// The GSTIN rule is `lib/gst/gstin.gstinProblem` and there is one of it. A
// vendor's GSTIN is half the key `domain/gst/itc_matching` reconciles a
// GSTR-2B on, so a transposition leaves the bill in "missing in 2B" for ever
// while the CA chases a supplier who has done nothing wrong.

interface VendorDependencies {
  can_delete: boolean;
  dependencies: Record<string, number>;
  total: number;
}

export default function Vendors({ clientId }: { clientId: string }) {
  // Adding, importing, editing and reactivating a vendor ask `client` `write` (a Manager or a Partner); deactivating and
  // deleting one ask `client` `delete` (a Partner). Each was offered to every member and came back refused (POST-A-455).
  const { can: canDo } = usePermissions();
  // A supplier is added or edited on the books' pair, as its API route asks (POST-B-349, migration 788).
  const mayEditParty = canDo("accounting", "write");
  const mayRemoveParty = canDo("client", "delete");
  const [vendors, setVendors] = useState<VendorRow[]>([]);
  const [loading, setLoading] = useState(true);
  // See PurchaseBills.loadFailed (audit M17): a failed fetch must not render as
  // "no vendors yet", which on this tab reads as an invitation to re-create
  // vendors that already exist.
  const [loadFailed, setLoadFailed] = useState(false);
  /** When the list on screen was read, while it is the last answer painted ahead of the real read (POST-A-124); null once the real one lands. */
  const [paintedFrom, setPaintedFrom] = useState<number | null>(null);
  // PUR-32 — active vendors of this client whose name the new one resembles.
  const [resemblances, setResemblances] = useState<PossibleDuplicate[]>([]);
  const [showForm, setShowForm] = useState(false);
  // apex-sales-purchases-05: null means the form below is in CREATE mode; set
  // means it is editing this vendor in place, prefilled from its row and
  // saving via PATCH. There was no way back into this form once a vendor
  // existed, so none of a client's vendors could have their §195 residency
  // status or TDS section corrected from inside the client workspace at all
  // — the row menu only ever offered Deactivate/Reactivate/Delete.
  const [editingVendor, setEditingVendor] = useState<VendorRow | null>(null);
  // Counts the times a vendor was opened to edit: opening the vendor that is already on the form is a form opened afresh, though neither `showForm` nor the vendor's id changed.
  const [editOpened, setEditOpened] = useState(0);
  const [showImport, setShowImport] = useState(false);
  const [saving, setSaving] = useState(false);
  const [msg, setMsg] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  // What the last press of Save was answered with (a refusal of a box, the server's sentence), said beside the button; the page's `msg` above is for what happened to the list.
  const [formError, setFormError] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [gstin, setGstin] = useState("");
  const [pan, setPan] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [tdsApplicable, setTdsApplicable] = useState(false);
  const [tdsSection, setTdsSection] = useState("194C");
  // TDS-30. "" is "not stated" and is a real value: the server takes the
  // section's own (lowest) limit for it.
  const [interestThresholdClass, setInterestThresholdClass] = useState("");
  const [tdsPaymentKind, setTdsPaymentKind] = useState("");
  const [interestPayeeInstitution, setInterestPayeeInstitution] = useState("");
  const [tdsRate, setTdsRate] = useState("2");
  const [openingBalance, setOpeningBalance] = useState("");
  // Blank is a real answer for both (no terms or no limit confirmed), so neither box starts with a figure.
  const [creditLimit, setCreditLimit] = useState("");
  const [creditDays, setCreditDays] = useState("");
  // What TDS a bill of a given amount would carry for this supplier, asked of the server's TDS engine (the calculator that was on
  // the Supplier Master). Nothing is saved from it.
  const [billRs, setBillRs] = useState("");
  const [tdsCalc, setTdsCalc] = useState<TDSAmountResult | null>(null);
  const [tdsCalcError, setTdsCalcError] = useState<string | null>(null);
  // The sections a supplier may be marked with are the server's answer, filtered on its own `vendor_eligible` (§192 and §206C are
  // not), and include the clauses of s.194I and s.194J. Null while the list is unread; a failed read is said, never an empty list.
  const [tdsSectionList, setTdsSectionList] = useState<TDSSection[] | null>(null);
  const [tdsSectionsFailed, setTdsSectionsFailed] = useState(false);
  // "" is a real third value — nobody has established this vendor's residence.
  // It is not the same as "resident", and the backend reports it as a gap
  // rather than pretending the question was answered.
  const [residentialStatus, setResidentialStatus] = useState<"" | "resident" | "non_resident">("");
  // CGST Act s.31(3)(f) — whether this supplier is registered under GST.
  // A GSTIN above answers it; this answers it where there is none. The
  // options are SERVED, so the browser never spells the third state: an
  // empty value is "not recorded", which is a different fact from either
  // answer and is what the self-invoice path names as a gap.
  const [gstRegistrationStatus, setGstRegistrationStatus] = useState("");
  /** The day the supplier's registration ended, off the portal's taxpayer search (POST-B-109). Blank: no end recorded. */
  const [gstEndedOn, setGstEndedOn] = useState("");
  const gstDates = useDateProblems();
  const [gstRegistrationOptions, setGstRegistrationOptions] = useState<string[]>([]);
  const [countryOfResidence, setCountryOfResidence] = useState("");
  const [taxIdentificationNumber, setTaxIdentificationNumber] = useState("");
  // s.195 withholding. The backend owns every rule here (CLAUDE.md: zero
  // business logic in the frontend) — these are four facts a human records and
  // one rate a human reads off a treaty.
  const [natureOfIncome, setNatureOfIncome] = useState("");
  // Part II First Schedule payee class — which SURCHARGE ladder §195 takes.
  // Not derivable from the PAN: a foreign supplier commonly has no Indian PAN,
  // and the engine refuses rather than guessing a ladder (migration 348).
  const [payeeClass, setPayeeClass] = useState("");
  const [trcOnFile, setTrcOnFile] = useState(false);
  const [form10fOnFile, setForm10fOnFile] = useState(false);
  const [noPeDeclaration, setNoPeDeclaration] = useState(false);
  // POST-A-407: who the server says put the declaration on file, read when an edit opens. Null until read; `read` false when it could not be.
  const [declarant, setDeclarant] = useState<{ name: string | null; found: boolean; read: boolean } | null>(null);
  const declarantFor = useRef<string | null>(null);
  // Who obtained the declaration and when. §201(1)/(1A) put the consequence of
  // a wrong nil on the deductor, so a ticked box with no date behind it is a
  // claim with no evidence — the register reports it as a gap.
  const [noPeDeclarationOn, setNoPeDeclarationOn] = useState("");
  // POST-A-408: an inoperative PAN deducts as no PAN (Rule 114AAA; rule 162 of the 2026 Rules), from the day the CA found it so.
  const [panInoperative, setPanInoperative] = useState(false);
  const [panInoperativeFrom, setPanInoperativeFrom] = useState("");
  const panDates = useDateProblems();
  // Optional, and a blank date is saved as "no date behind the declaration", which the register reports as a gap: text that is not a date
  // read as blank, so a declaration dated by hand was saved as undated with nothing said (frontend_ux-19). The box is only on the form while
  // the declaration is ticked, and a hidden box takes its problem with it.
  const noPeDates = useDateProblems();
  // A declaration date on file is replaced and not emptied (POST-A-388). The supplier PATCH reads its body with `exclude_none` and this form sends the date as `date || undefined`, so a box the
  // person emptied sent nothing, the stored date stayed, and the screen said the supplier was saved. A signed declaration is the evidence a nil withholding rests on (s.201(1)/(1A) put the
  // consequence of a wrong nil on the deductor), so the form does not offer taking its date away; if there is no declaration the way to say so is the tick, which is why the sentence names it.
  // Derived from the date on file and the box, so it is latched with the box's own sentence and never copied into the form's error; unreadable text has its own sentence, which comes first.
  const noPeCleared = editingVendor && residentialStatus === "non_resident" && noPeDeclaration && !noPeDates.problems.noPe
    ? removedDateProblem("The no-PE declaration date", editingVendor.no_pe_declaration_on, noPeDeclarationOn, "untick the declaration if there is none")
    : null;
  // The sentence about the box is derived from it and said beside Save once a save has been tried, and goes the moment the date is right.
  // The form's ONE date latch speaks for both of its date boxes: the declaration's and, where it is ticked, the day the PAN was found
  // inoperative (POST-A-408).
  const panProblem = panInoperative
    ? (panDates.first ?? (panInoperativeFrom ? null : "Found inoperative from: enter the day from the portal's check, or untick it.")) : null;
  const noPeRefusal = useDateRefusal(noPeDates.first ?? noPeCleared ?? panProblem ?? gstDates.first);
  const clearNoPeRefusal = noPeRefusal.clear;
  const [noPeDeclarationRef, setNoPeDeclarationRef] = useState("");
  const [treatyRate, setTreatyRate] = useState("");
  const [treatyCondition, setTreatyCondition] = useState("");

  // Deactivate/Delete parity with the Customers tab (sales/page.tsx) — see
  // its own comments for the full rationale (deactivate is unconditionally
  // safe and reversible; permanent delete is backend-gated on zero linked
  // accounting records).
  const [deactivateTarget, setDeactivateTarget] = useState<VendorRow | null>(null);
  const [deactivating, setDeactivating] = useState(false);
  const [menu, setMenu] = useState<({ id: string } & RowMenuPlace) | null>(null);
  /** The supplier whose papers are open (POST-A-736): the Udyam certificate behind an MSME status is the one a year end asks for. */
  const [papersOf, setPapersOf] = useState<{ id: string; name: string } | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<VendorRow | null>(null);
  const [deleteDeps, setDeleteDeps] = useState<VendorDependencies | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  // One action at a time: every button that starts work waits for whichever
  // is already running. Guarding each on its own flag alone let two fire at
  // once, and the second could act on what the first was still changing.
  const actionInFlight = deactivating || deleteBusy || saving;

  const load = useCallback(async () => {
    setLoading(true);
    const supabase = getSupabaseClient();
    let painted = false;
    try {
      // Fetch active AND inactive vendors — active/inactive scoping is a
      // client-side DataTable filter (mirrors Customers) so a deactivated
      // vendor stays visible (and reactivatable) instead of vanishing. The last answer is painted at once from the shared read cache and
      // the real read always follows (POST-A-124); a failed read throws, so it is never stored.
      const data = await readVendorList<VendorRow>(clientId, async () => {
        const { data, error } = await selectAll(() => supabase
          .from("vendors")
          .select("*")
          .eq("client_id", clientId)
          .order("name")
          .order("id"));
        if (error) throw error;
        return (data as VendorRow[]) ?? [];
      }, (last, readAt) => { painted = true; setVendors(last); setPaintedFrom(readAt); setLoading(false); });
      setVendors(data);
      setPaintedFrom(null);
      setLoadFailed(false);
    } catch {
      // Was swallowed entirely: a failed fetch rendered as "no vendors yet",
      // which on this tab is an invitation to re-create vendors that exist. A list painted from the last read stays up and says so.
      if (!painted) setVendors([]);
      setLoadFailed(true);
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    let alive = true;
    listTdsSections()
      .then((r) => { if (alive) { setTdsSectionList(arrayOrEmpty(r?.sections)); setTdsSectionsFailed(false); } })
      .catch(() => { if (alive) { setTdsSectionList(null); setTdsSectionsFailed(true); } });
    return () => { alive = false; };
  }, []);
  // `?? true` is for a server one deploy behind, which sends no flag. A section already on file stays offered (named) even when the list
  // is unread or no longer carries it, so opening a supplier never shows its section as unset.
  const tdsSectionOptions = useMemo(() => {
    const label = (sec: string) => TDS_SECTION_NAMES[sec] ? `${sec} — ${TDS_SECTION_NAMES[sec]}` : sec;
    const offered = (tdsSectionList ?? [])
      .filter((sec) => sec.vendor_eligible ?? true)
      .map((sec) => ({ value: sec.section, label: label(sec.section) }));
    if (tdsSection && !offered.some((o) => o.value === tdsSection)) offered.push({ value: tdsSection, label: label(tdsSection) });
    return offered;
  }, [tdsSectionList, tdsSection]);

  // The bill calculator asks the server's TDS engine whenever the amount, the section, the PAN or the limit class changes, and re-derives
  // no rate and no §206AA rule here. A bill it cannot read is said to be unreadable, never computed as a zero.
  const billPaise = billRs.trim() ? paiseFromRupeeInput(billRs) : null;
  const billUnreadable = billRs.trim() !== "" && billPaise === null;
  useEffect(() => {
    if (!tdsApplicable || billPaise === null || !(billPaise > 0) || !tdsSection) {
      setTdsCalc(null);
      setTdsCalcError(null);
      return;
    }
    let cancelled = false;
    computeTdsAmount({
      section: tdsSection, payment_amount_paise: billPaise, pan: pan.trim().toUpperCase() || null,
      threshold_class: interestThresholdClass || null,
    })
      .then((result) => { if (!cancelled) { setTdsCalc(result); setTdsCalcError(null); } })
      .catch((err) => { if (!cancelled) { setTdsCalc(null); setTdsCalcError(err instanceof Error ? err.message : "TDS calculation failed"); } });
    return () => { cancelled = true; };
  }, [tdsApplicable, billPaise, tdsSection, pan, interestThresholdClass]);

  /* The three answers to "is this supplier registered" are the SERVER's list
     (PUR-19). CGST Act s.31(3)(f) reaches only a supply from an UNREGISTERED
     supplier, so this one field decides whether a self-invoice is due — and
     `unrecorded` is a real third state rather than the absence of the other
     two. A copy of the list here would be a second place for it to drift, and
     there is deliberately no hardcoded fallback: an unreachable server leaves
     the box on "Not recorded", which is the truth, where a guessed pair could
     offer a value the server refuses. */
  useEffect(() => {
    let alive = true;
    api.rcmDocuments.registrationStates()
      .then((res) => {
        if (alive && res.success && Array.isArray(res.data)) setGstRegistrationOptions(arrayOrEmpty(res.data));
      })
      .catch(() => { /* leaves the field unset, which is the third state */ });
    return () => { alive = false; };
  }, []);

  // A form opened afresh (a new vendor, or another one to edit) or closed holds nothing of the last press: not what it was answered with, and not the sentence about its boxes.
  useLayoutEffect(() => { setFormError(null); clearNoPeRefusal(); }, [showForm, editingVendor?.id, editOpened, clearNoPeRefusal]);

  /** Bulk-import vendors through /api/vendors/bulk — one request for the whole
   *  file instead of one POST per row. Duplicates (GSTIN/PAN already on file
   *  for this client) are the backend's own guard doing its job, not a
   *  failure — reported as skipped, mirroring how the Customers importer
   *  (sales/page.tsx) surfaces its identical duplicate shape. */
  async function handleImport(rows: ImportRow[]): Promise<{ imported: number; errors: string[]; skipped?: number; skippedDetail?: string[] }> {
    const { records, errors } = buildVendors(rows, clientId);
    if (records.length === 0) return { imported: 0, errors };
    const token = await getAuthToken();

    let imported = 0;
    const skippedDetail: string[] = [];
    const result = await apiCall("/api/vendors/bulk", "POST", { vendors: records }, token);
    forgetVendorLists();  // a write of this family: the cached list is forgotten whatever the answer (POST-A-124)
    if (result.success) {
      const data = result.data as {
        created: unknown[];
        duplicates: { name?: string; existing_id?: string }[];
        errors: { name?: string; error: string }[];
      };
      imported = data.created.length;
      for (const d of data.duplicates) skippedDetail.push(`"${d.name ?? "?"}" already exists — skipped`);
      for (const e of data.errors) errors.push(`Vendor "${e.name ?? "?"}": ${e.error}`);
    } else {
      errors.push(result.error ?? "Bulk import failed");
    }
    if (imported > 0) load();
    return { imported, errors, skipped: skippedDetail.length, skippedDetail };
  }

  /** apex-sales-purchases-05: opens the same form New Vendor uses, prefilled
   * from this row, in edit mode. `tds_rate_bps` is deliberately not
   * reproduced here — see the form's own note (PUR-06) on why that field is
   * dead. `msme_status` / `msmed_agreement_days` are deliberately not on this
   * form at all: they are recorded on the Schedule III ageing screen
   * (`/clients/[id]/reports/ageing`) through
   * POST /api/accounting/schedule-iii/ageing/classify, a judgement with its
   * own RBAC (accounting:write) and its own write path — duplicating it here
   * would be the exact second-write-path CLAUDE.md's PUR-16 already warns
   * against. */
  function openEdit(v: VendorRow) {
    // While a Save is out the form is not swapped for another vendor: the first save's success would close the form just opened (POST-A-395).
    if (saving) return;
    setEditOpened((n) => n + 1);
    setEditingVendor(v);
    setDeclarant(null);
    declarantFor.current = v.id;
    if (v.no_pe_declaration_by) {
      void (async () => {
        let said: { name: string | null; found: boolean; read: boolean } = { name: null, found: false, read: false };
        try {
          const res = await apiGet(`/api/vendors/${v.id}`, await getAuthToken());
          const d = (res.success ? res.data : null) as { no_pe_declarant?: typeof said } | null;
          if (d?.no_pe_declarant) said = d.no_pe_declarant;
        } catch { /* said stays "could not be read" */ }
        if (declarantFor.current === v.id) setDeclarant(said);
      })();
    }
    // A stale "this looks like an existing vendor" banner from an earlier
    // create is about a DIFFERENT vendor and has no place over an edit.
    setResemblances([]);
    setName(v.name);
    setGstin(v.gstin ?? "");
    setPan(v.pan ?? "");
    setEmail(v.email ?? "");
    setPhone(v.phone ?? "");
    setOpeningBalance(v.opening_balance_paise ? String(v.opening_balance_paise / 100) : "");
    setCreditLimit(v.credit_limit_paise != null ? String(v.credit_limit_paise / 100) : "");
    setCreditDays(v.credit_days != null ? String(v.credit_days) : "");
    setBillRs("");
    setTdsApplicable(v.tds_applicable);
    setTdsSection(v.tds_section ?? "194C");
    // The first class is a statement and "" is an absence: the limit is the same and the payment code is not (POST-B-133), so each shows as itself.
    setInterestThresholdClass(v.interest_threshold_class ?? "");
    setTdsPaymentKind(v.tds_payment_kind ?? "");
    setInterestPayeeInstitution(v.interest_payee_institution ?? "");
    setResidentialStatus(v.residential_status ?? "");
    setGstRegistrationStatus(v.gst_registration_status ?? "");
    setGstEndedOn(v.gst_registration_ended_on ?? "");
    setCountryOfResidence(v.country_of_residence ?? "");
    setTaxIdentificationNumber(v.tax_identification_number ?? "");
    setNatureOfIncome(v.section_195_nature_of_income ?? "");
    setPayeeClass(v.non_resident_payee_class ?? "");
    setTrcOnFile(!!v.trc_on_file);
    setForm10fOnFile(!!v.form_10f_on_file);
    setNoPeDeclaration(!!v.no_pe_declaration_on_file);
    setNoPeDeclarationOn(v.no_pe_declaration_on ?? "");
    setPanInoperative(!!v.pan_inoperative_from);
    setPanInoperativeFrom(v.pan_inoperative_from ?? "");
    setNoPeDeclarationRef(v.no_pe_declaration_ref ?? "");
    setTreatyRate(v.treaty_rate_bps != null ? String(v.treaty_rate_bps / 100) : "");
    setTreatyCondition(v.treaty_rate_condition ?? "");
    setMsg(null);
    setShowForm(true);
  }

  async function handleSave() {
    // A new press begins, so what the last one said is no longer true. The answer to a press is said beside Save, under the form it is about: the form is long, and the page's
    // message line is above all of it, out of sight of the button that was pressed.
    setFormError(null);
    if (!name.trim()) { setFormError("Name is required"); return; }
    const gstinIssue = gstinProblem(gstin);
    if (gstinIssue) { setFormError(gstinIssue); return; }
    // Read exactly before anything is saved. The old form was
    // Math.round(parseFloat(x) * 100), which reads "1,25,000" as 1 and a blank
    // field as NaN — JSON.stringify sends that as null, so an opening balance
    // could reach the API as no value at all.
    const opening = paiseFromRupeeInput(openingBalance || "0");
    if (opening === null) {
      setFormError("Opening balance must be an amount in rupees, "
                   + "e.g. 125000 or 125000.50 (commas only where an amount is usually grouped, as in 1,25,000).");
      return;
    }
    const creditLimitPaise = creditLimit.trim() ? paiseFromRupeeInput(creditLimit) : null;
    if (creditLimit.trim() && creditLimitPaise === null) {
      setFormError("Credit limit must be an amount in rupees, e.g. 500000 or 500000.50 "
                   + "(commas only where an amount is usually grouped, as in 5,00,000).");
      return;
    }
    // Blank is "no payment terms confirmed", a different fact from 0 ("due on receipt"); migration 202 took the default of 30 off.
    const creditDaysText = creditDays.trim();
    const creditDaysNumber = creditDaysText ? Number(creditDaysText) : null;
    if (creditDaysNumber !== null && (!Number.isInteger(creditDaysNumber) || creditDaysNumber < 0)) {
      setFormError("Payment terms must be a whole number of days, such as 30, or blank where none are agreed.");
      return;
    }
    if (tdsApplicable && bpsFromPercentInput(tdsRate) === null) {
      setFormError("TDS rate must be a percentage, e.g. 10 or 7.5.");
      return;
    }
    if (residentialStatus === "non_resident" && treatyRate.trim() && bpsFromPercentInput(treatyRate) === null) {
      setFormError("Treaty rate must be a percentage, e.g. 10 or 7.5.");
      return;
    }
    if (noPeDates.first ?? noPeCleared ?? panProblem ?? gstDates.first) { noPeRefusal.refuse(); return; }
    // POST-A-399. A tax identifier on file is corrected and not removed: every return not yet filed reads it for the documents already issued to this
    // supplier. The server refuses the same edit in the same words; this says it beside the button before anything is sent.
    if (editingVendor) {
      const removed = removedIdentifierProblem("GSTIN", editingVendor.gstin, gstin)
        ?? removedIdentifierProblem("PAN", editingVendor.pan, pan)
        ?? (residentialStatus === "non_resident"
          ? removedIdentifierProblem("tax identification number", editingVendor.tax_identification_number, taxIdentificationNumber)
          : null);
      if (removed) { setFormError(removed); return; }
    }
    if (residentialStatus === "non_resident" && natureOfIncome === "business_profits_no_pe" && !noPeDeclaration) {
      setFormError("Withholding nil on business profits rests on the payee having no permanent establishment in India — tick the no-PE declaration, or choose a different nature of income.");
      return;
    }
    setSaving(true);
    setMsg(null);
    try {
      const token = await getAuthToken();
      const cleanGstin = gstin.trim().toUpperCase() || undefined;
      const stateCode = cleanGstin ? cleanGstin.slice(0, 2) : undefined;

      // apex-sales-purchases-05: the same fields, for both CREATE (POST, with
      // client_id) and EDIT (PATCH /api/vendors/{id}, no client_id — the
      // accepted shape is models.parties.VendorUpdateIn, which is this same
      // set of optional fields). One payload shape means Edit can never drift
      // from what New Vendor already saves.
      // POST-A-399. On an EDIT, a box that held a value and was emptied is sent as null and the route clears it (`edited`); an empty box over nothing
      // is not sent. On a create there is nothing on file, so `edited` sends what a create always sent.
      const was = editingVendor;
      const edited = <T,>(now: T | null | undefined, onFile: T | null | undefined) => editedChoice(now, was ? onFile : null);
      const nonResident = residentialStatus === "non_resident";
      const fields = {
        name: name.trim(),
        gstin: cleanGstin,
        state_code: stateCode,
        pan: pan.trim().toUpperCase() || undefined,
        email: edited(email, was?.email),
        phone: edited(phone, was?.phone),
        // POST-A-399: emptied over a value on file is sent as null and cleared; blank over nothing is not sent.
        credit_limit_paise: edited(creditLimitPaise, was?.credit_limit_paise),
        credit_days: edited(creditDaysNumber, was?.credit_days),
        tds_applicable: tdsApplicable,
        tds_section: tdsApplicable ? tdsSection : undefined,
        // TDS-30, POST-B-133. One left "Not stated" over a value on file is sent as null and cleared: another answer in its place would
        // say something nobody said. Both belong to the section, so they go with the tick.
        interest_threshold_class: edited(tdsApplicable ? interestThresholdClass : "", was?.interest_threshold_class),
        tds_payment_kind: edited(tdsApplicable ? tdsPaymentKind : "", was?.tds_payment_kind),
        // POST-A-737. A recorded institution left "Not stated" is taken back with 'none', the server's word for none of them, because
        // a PATCH drops a null. Unlike the limit class it is a fact about the PAYEE, not about the section or whether TDS is ticked,
        // so unticking TDS or changing the section keeps it: only the person choosing "Not stated" takes it back (the review of
        // 18-12-2026: a bank's institution was erased by an untick and its interest then charged at 10%).
        interest_payee_institution:
          interestPayeeInstitution
          || (editingVendor?.interest_payee_institution && editingVendor.interest_payee_institution !== "none"
              ? "none" : undefined),
        residential_status: edited(residentialStatus, was?.residential_status),
        gst_registration_status: edited(gstRegistrationStatus, was?.gst_registration_status),
        gst_registration_ended_on: edited(gstEndedOn, was?.gst_registration_ended_on),
        // Only meaningful for a non-resident; 26Q has no field for either. A box not drawn is not one the person emptied, so it is not sent.
        country_of_residence:
          nonResident ? edited(countryOfResidence.trim().toUpperCase(), was?.country_of_residence) : undefined,
        // The foreign tax number is an identifier: corrected, never emptied (refused above), so an empty box is not sent.
        tax_identification_number:
          nonResident ? taxIdentificationNumber.trim() || undefined : undefined,
        section_195_nature_of_income:
          nonResident ? edited(natureOfIncome, was?.section_195_nature_of_income) : undefined,
        non_resident_payee_class:
          nonResident ? edited(payeeClass, was?.non_resident_payee_class) : undefined,
        trc_on_file: residentialStatus === "non_resident" ? trcOnFile : false,
        form_10f_on_file: residentialStatus === "non_resident" ? form10fOnFile : false,
        // Sent as null when unticked on a supplier that had one, so a PAN that is operative again stops deducting as none.
        pan_inoperative_from: panInoperative ? panInoperativeFrom || undefined : (editingVendor?.pan_inoperative_from ? null : undefined),
        no_pe_declaration_on_file: residentialStatus === "non_resident" ? noPeDeclaration : false,
        no_pe_declaration_on:
          residentialStatus === "non_resident" && noPeDeclaration ? noPeDeclarationOn || undefined : undefined,
        no_pe_declaration_ref:
          residentialStatus === "non_resident" && noPeDeclaration ? noPeDeclarationRef.trim() || undefined : undefined,
        // Read through the exact percentage parser, like every other rate on
        // this form — "10" is 1000 bps and a blank field is genuinely unset,
        // which is what makes the backend refuse rather than assume zero.
        treaty_rate_bps:
          nonResident
            ? edited(treatyRate.trim() ? bpsFromPercentInput(treatyRate) : null, was?.treaty_rate_bps)
            : undefined,
        treaty_rate_condition: nonResident ? edited(treatyCondition || null, was?.treaty_rate_condition) : undefined,
        // tds_rate_bps is deliberately NOT written any more — see the form.
        // The column stays for now so the reads elsewhere keep type-checking;
        // it is dead data either way, since no backend path reads it.
        tds_rate_bps: 0,
        opening_balance_paise: opening,
      };

      const result = editingVendor
        ? await apiCall(`/api/vendors/${editingVendor.id}`, "PATCH", fields, token, { timeoutMs: HELD_DIALOG_MS })
        : await apiCall("/api/vendors/", "POST", { client_id: clientId, ...fields }, token, { timeoutMs: HELD_DIALOG_MS });
      forgetVendorLists();  // a write of this family: the cached list is forgotten whatever the answer (POST-A-124)
      if (!result.success) throw new Error(result.error ?? (editingVendor ? "Failed to save vendor" : "Failed to add vendor"));
      if (!editingVendor) {
        // A vendor already holding this GSTIN (or, with no GSTIN, this PAN)
        // was RETURNED rather than created — nothing typed here was saved.
        // This used to fall through to "Vendor added." (sweep-client-
        // purchases-04). The form stays open with what was typed, and the
        // sentence is the server's. PATCH has no such duplicate branch: it is
        // editing an already-unique row, not minting a new one.
        const dup = result.data as { duplicate?: boolean; duplicate_reason?: string } | null;
        if (dup?.duplicate) {
          setFormError(dup.duplicate_reason
            ?? "Not added — a vendor with this GSTIN or PAN already exists for this client. Nothing was changed.");
          return;
        }
        // PUR-32. The vendor WAS created; this names what it resembles, and is
        // deliberately not a msg of type "err" — the save succeeded.
        setResemblances(
          (result.data as { possible_duplicates?: PossibleDuplicate[] })?.possible_duplicates ?? []);
      }
      setMsg({ type: "ok", text: editingVendor ? "Vendor updated." : "Vendor added." });
      setShowForm(false);
      setEditingVendor(null);
      setName(""); setGstin(""); setPan(""); setEmail(""); setPhone("");
      setTdsApplicable(false); setTdsSection("194C"); setInterestThresholdClass(""); setTdsPaymentKind(""); setInterestPayeeInstitution(""); setTdsRate("2"); setOpeningBalance("");
      setCreditLimit(""); setCreditDays(""); setBillRs("");
      setResidentialStatus(""); setCountryOfResidence(""); setTaxIdentificationNumber("");
      setGstRegistrationStatus(""); setGstEndedOn("");
      setNatureOfIncome(""); setPayeeClass(""); setTrcOnFile(false); setForm10fOnFile(false);
      setNoPeDeclaration(false); setTreatyRate(""); setTreatyCondition("");
      setPanInoperative(false); setPanInoperativeFrom("");
      setNoPeDeclarationOn(""); setNoPeDeclarationRef("");
      load();
    } catch (e) {
      setFormError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  // Deactivation is unconditionally safe (existing bills/payments/journal
  // entries are never touched) so it only needs a confirmation modal, not a
  // dependency check — mirrors Customers' confirmDeactivate exactly, but
  // routed through the real API (not a direct Supabase write) so it leaves
  // an audit trail.
  async function confirmDeactivate() {
    if (!deactivateTarget) return;
    setDeactivating(true);
    // The request is bounded and so may throw (no answer in 45 seconds, a dropped connection): the dialog is let go in the finally, and the
    // thrown sentence says it is not known whether the vendor was deactivated (POST-A-395, the second review).
    try {
      const token = await getAuthToken();
      const result = await apiCall(`/api/vendors/${deactivateTarget.id}`, "DELETE", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      forgetVendorLists();  // a write of this family: the cached list is forgotten whatever the answer (POST-A-124)
      if (!result.success) {
        setMsg({ type: "err", text: result.error ?? "Failed to deactivate vendor" });
        setDeactivateTarget(null);
        return;
      }
      setMsg({ type: "ok", text: "Vendor deactivated." });
      setDeactivateTarget(null);
      load();
    } catch (e) {
      setMsg({ type: "err", text: failureSentence(e, "Failed to deactivate vendor", "write") });
      setDeactivateTarget(null);
    } finally {
      setDeactivating(false);
    }
  }

  async function reactivateVendor(v: VendorRow) {
    const token = await getAuthToken();
    const result = await apiCall(`/api/vendors/${v.id}`, "PATCH", { is_active: true }, token, { timeoutMs: HELD_DIALOG_MS });
    forgetVendorLists();  // a write of this family: the cached list is forgotten whatever the answer (POST-A-124)
    if (!result.success) { setMsg({ type: "err", text: result.error ?? "Failed to reactivate vendor" }); return; }
    setMsg({ type: "ok", text: "Vendor reactivated." });
    load();
  }

  // Open the permanent-delete flow: ask the backend which accounting records (if
  // any) reference this vendor, then show either the blocked or confirm dialog.
  async function startDelete(v: VendorRow) {
    setDeleteTarget(v);
    setDeleteDeps(null);
    const token = await getAuthToken();
    const res = await apiGet(`/api/vendors/${v.id}/dependencies`, token);
    if (res.success) setDeleteDeps(res.data as VendorDependencies);
    else { setMsg({ type: "err", text: res.error || "Could not check vendor dependencies" }); setDeleteTarget(null); }
  }

  // Permanent delete — only reachable when the dependency check returned clean.
  // The backend re-checks and refuses (409) if anything was created meanwhile.
  async function confirmDelete() {
    if (!deleteTarget) return;
    setDeleteBusy(true);
    try {
      const token = await getAuthToken();
      const res = await apiCall(`/api/vendors/${deleteTarget.id}?permanent=true`, "DELETE", undefined, token, { timeoutMs: HELD_DIALOG_MS });
      forgetVendorLists();  // a write of this family: the cached list is forgotten whatever the answer (POST-A-124)
      if (!res.success) {
        setMsg({ type: "err", text: res.error ?? "Failed to delete vendor" });
        return;
      }
      setMsg({ type: "ok", text: "Vendor deleted." });
      setDeleteTarget(null);
      setDeleteDeps(null);
      load();
    } catch (e) {
      setMsg({ type: "err", text: e instanceof Error ? e.message : "Failed to delete vendor" });
    } finally {
      setDeleteBusy(false);
    }
  }

  // Anchor the overflow menu to the viewport (the table scrolls/clips, so an
  // in-flow dropdown would be cut off). Right-align a 176px menu under the button, or above it near the foot of the window (lib/ui/rowMenuPosition).
  function openMenuFor(e: React.MouseEvent, v: VendorRow) {
    setMenu({ id: v.id, ...rowMenuAt(e, 176) });
  }

  const bulkDeactivateVendors = useCallback(async (rows: VendorRow[]): Promise<boolean> => {
    const token = await getAuthToken();
    const targets = rows.filter((v) => v.is_active);
    let deactivated = 0;
    const failures: string[] = [];
    await Promise.all(targets.map(async (v) => {
      try {
        const result = await apiCall(`/api/vendors/${v.id}`, "DELETE", undefined, token);
        forgetVendorLists();  // a write of this family: the cached list is forgotten whatever the answer (POST-A-124)
        if (!result.success) throw new Error(result.error ?? "failed");
        deactivated++;
      } catch (e) {
        failures.push(`${v.name}: ${e instanceof Error ? e.message : "failed"}`);
      }
    }));
    const skipped = rows.length - targets.length;
    const parts: string[] = [];
    if (deactivated) parts.push(`${deactivated} deactivated`);
    if (skipped) parts.push(`${skipped} already inactive`);
    if (failures.length) parts.push(`${failures.length} failed (${failures.slice(0, 3).join("; ")}${failures.length > 3 ? "…" : ""})`);
    setMsg({ type: failures.length ? "err" : "ok", text: parts.join(", ") || "Nothing to do" });
    if (deactivated) load();
    return failures.length === 0;
  }, [load]);

  // No pre-check GET here — the backend re-validates dependencies on every
  // call and returns 409 for any vendor with linked accounting records, so a
  // blocked row is just reported as a failure rather than fetched twice.
  const bulkDeletePermanentVendors = useCallback(async (rows: VendorRow[]): Promise<boolean> => {
    const token = await getAuthToken();
    let deleted = 0;
    const failures: string[] = [];
    await Promise.all(rows.map(async (v) => {
      try {
        const result = await apiCall(`/api/vendors/${v.id}?permanent=true`, "DELETE", undefined, token);
        forgetVendorLists();  // a write of this family: the cached list is forgotten whatever the answer (POST-A-124)
        if (!result.success) throw new Error(result.error ?? "failed");
        deleted++;
      } catch (e) {
        failures.push(`${v.name}: ${e instanceof Error ? e.message : "failed"}`);
      }
    }));
    const text = failures.length
      ? `${deleted} deleted, ${failures.length} failed (${failures.slice(0, 3).join("; ")}${failures.length > 3 ? "…" : ""})`
      : `${deleted} vendor${deleted !== 1 ? "s" : ""} deleted`;
    setMsg({ type: failures.length ? "err" : "ok", text });
    if (deleted) load();
    return failures.length === 0;
  }, [load]);

  // ── DataTable columns (opening balance returns integer paise, right-aligned) ─
  const vendorColumns: Column<VendorRow>[] = useMemo(() => [
    { key: "name", header: "Name", accessor: (v) => v.name, searchable: true, sortable: true, sticky: true, hideable: false,
      render: (v) => <span className="font-medium text-ps-ink">{v.name}</span> },
    { key: "gstin", header: "GSTIN", accessor: (v) => v.gstin ?? "", searchable: true,
      render: (v) => <span className="font-mono text-3xs text-ps-label">{v.gstin ?? "—"}</span> },
    { key: "tds_applicable", header: "TDS", accessor: (v) => v.tds_applicable, align: "center",
      render: (v) => v.tds_applicable ? <span className="px-1.5 py-0.5 rounded-full text-3xs font-medium bg-brand-surface text-brand">Yes</span> : <span className="text-ps-hint">—</span> },
    { key: "tds_section", header: "Section", accessor: (v) => v.tds_section ?? "",
      render: (v) => <span className="text-ps-label">{v.tds_section ?? "—"}</span> },
    // Shown because an unclassified vendor is filed on an ASSUMPTION — 26Q,
    // because that is right for a domestic vendor — and a CA should be able to
    // see which ones those are without opening each record.
    { key: "residential_status", header: "Residence", accessor: (v) => v.residential_status ?? "",
      render: (v) =>
        v.residential_status === "non_resident"
          ? <span className="px-1.5 py-0.5 rounded-full text-3xs font-medium bg-state-attention-surface text-state-attention">
              Non-resident{v.country_of_residence ? ` · ${v.country_of_residence}` : ""}
            </span>
          : v.residential_status === "resident"
            ? <span className="text-ps-label">Resident</span>
            : <span className="text-ps-hint" title="Not established — deductions are reported on 26Q as assumed resident">Not set</span> },

    { key: "opening_balance", header: "Opening Bal", accessor: (v) => v.opening_balance_paise, sortable: true, align: "right",
      render: (v) => <span className="font-mono text-ps-body">{v.opening_balance_paise > 0 ? fmt(v.opening_balance_paise) : "—"}</span> },
    // The supplier's credit terms, as the firm's Supplier Master listed them before POST-A-678 moved it here. Hidden until a person
    // shows them, so the list is as it was; blank is "nobody has said", never 0.
    { key: "credit_limit", header: "Credit limit", accessor: (v) => v.credit_limit_paise ?? null, sortable: true, align: "right", defaultHidden: true,
      render: (v) => <span className="font-mono text-ps-body">{v.credit_limit_paise != null ? formatPaise(v.credit_limit_paise) : "—"}</span> },
    { key: "credit_days", header: "Payment terms", accessor: (v) => v.credit_days ?? null, sortable: true, align: "right", defaultHidden: true,
      render: (v) => <span className="text-ps-label">{v.credit_days != null ? `${v.credit_days} days` : "—"}</span> },
    { key: "email", header: "Email", accessor: (v) => v.email ?? "", searchable: true, defaultHidden: true,
      render: (v) => <span className="text-ps-label">{v.email ?? "—"}</span> },
    { key: "phone", header: "Phone", accessor: (v) => v.phone ?? "", searchable: true, defaultHidden: true,
      render: (v) => <span className="text-ps-label">{v.phone ?? "—"}</span> },
    { key: "is_active", header: "Status", accessor: (v) => (v.is_active ? "active" : "inactive"),
      render: (v) => v.is_active ? (
        <span className="px-2 py-0.5 rounded-full text-3xs font-medium bg-state-ready-surface text-state-ready">Active</span>
      ) : (
        <span className="px-2 py-0.5 rounded-full text-3xs font-medium bg-ps-muted text-ps-label">Inactive</span>
      ) },
  ], []);

  const vendorFilters: FilterDef<VendorRow>[] = useMemo(() => [
    { key: "tds_applicable", label: "TDS", type: "boolean", accessor: (v) => v.tds_applicable, trueLabel: "Applicable", falseLabel: "Not applicable" },
    { key: "residential_status", label: "Residence", type: "select",
      accessor: (v) => v.residential_status ?? "unset", options: [
        { value: "resident", label: "Resident" },
        { value: "non_resident", label: "Non-resident" },
        { value: "unset", label: "Not established" },
      ] },
    { key: "is_active", label: "Status", type: "select", accessor: (v) => (v.is_active ? "active" : "inactive"), options: [
      { value: "active", label: "Active" },
      { value: "inactive", label: "Inactive" },
    ] },
  ], []);

  const vendorBulkActions: BulkAction<VendorRow>[] = useMemo(() => ([
    {
      id: "deactivate",
      label: "Deactivate",
      icon: <Ban size={12} />,
      confirm: "Deactivate the selected vendors? They will no longer be available for new bills. Existing records are unaffected and this can be undone.",
      run: bulkDeactivateVendors,
    },
    {
      id: "delete-permanent",
      label: "Delete permanently",
      icon: <Trash2 size={12} />,
      variant: "danger",
      confirm: "Permanently delete the selected vendors? Any vendor with linked bills, payments, debit notes, credit notes or an opening balance will be skipped. This cannot be undone.",
      run: bulkDeletePermanentVendors,
    },
    exportSelectedAction("vendors-selected.csv", vendorColumns),
  ] satisfies BulkAction<VendorRow>[]).filter((a) => mayRemoveParty || (a.id !== "deactivate" && a.id !== "delete-permanent")),
  [bulkDeactivateVendors, bulkDeletePermanentVendors, vendorColumns, mayRemoveParty]);

  return (
    <div className="space-y-4 max-w-ps-data mx-auto">
      {msg && (
        <div className={`flex items-center gap-2 px-4 py-3 rounded-lg text-sm ${msg.type === "ok" ? "bg-state-ready-surface text-state-ready" : "bg-state-problem-surface text-state-problem"}`}>
          {msg.type === "ok" ? <CheckCircle size={14} /> : <AlertCircle size={14} />}
          {msg.text}
          <button aria-label="Dismiss this message" onClick={() => setMsg(null)} className="ml-auto"><X size={13} /></button>
        </div>
      )}

      {/* PUR-32 — the vendor was saved; this names what it resembles. */}
      <PossibleDuplicatesNotice duplicates={resemblances} noun="supplier"
        onDismiss={() => setResemblances([])} />

      {deactivateTarget && (
        <Modal title="Deactivate Vendor?" maxWidthClass="max-w-md" onClose={() => { if (!deactivating) setDeactivateTarget(null); }}>
            <div className="space-y-2">
              <p className="text-sm text-ps-label">
                <span className="font-medium text-ps-ink">{deactivateTarget.name}</span> will no
                longer be available for new bills.
              </p>
              <p className="text-sm text-ps-label">
                Existing bills and accounting records will remain unchanged. You can reactivate
                this vendor later.
              </p>
            </div>
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setDeactivateTarget(null)}
                disabled={(deactivating) || actionInFlight}
                className="px-4 py-2 text-sm text-ps-label rounded-lg border border-ps-border hover:bg-ps-bg disabled:opacity-50"
              >
                Cancel
              </button>
              <Button variant="plain" size="none"
                onClick={confirmDeactivate}
                disabled={actionInFlight}
                className="px-4 py-2 text-sm font-medium text-white rounded-lg bg-state-problem hover:bg-state-problem/90 disabled:opacity-50"
              >
                {deactivating ? "Deactivating…" : "Deactivate"}
              </Button>
            </div>
        </Modal>
      )}

      {/* Permanent-delete flow: checking → blocked (has records) → confirm (clean) */}
      {deleteTarget && (
        <Modal title={deleteDeps === null ? "Delete vendor" : deleteDeps.can_delete ? "Delete Vendor?" : "Can't delete this vendor"} maxWidthClass="max-w-md"
          onClose={() => { if (!deleteBusy) { setDeleteTarget(null); setDeleteDeps(null); } }}>
            {deleteDeps === null ? (
              <LoadingRegion label="Checking for linked records" noticeClassName="px-6 justify-center text-center"><SkeletonText lines={3} /></LoadingRegion>
            ) : deleteDeps.can_delete ? (
              <>
                <div className="space-y-2">
                  <p className="text-sm text-ps-label">
                    <span className="font-medium text-ps-ink">{deleteTarget.name}</span> has no
                    linked bills, payments, debit notes, credit notes or opening balance.
                  </p>
                  <p className="text-sm text-ps-label">
                    This permanently removes the vendor and cannot be undone.
                  </p>
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    onClick={() => { setDeleteTarget(null); setDeleteDeps(null); }}
                    disabled={deleteBusy}
                    className="px-4 py-2 text-sm text-ps-label rounded-lg border border-ps-border hover:bg-ps-bg disabled:opacity-50"
                  >
                    Cancel
                  </button>
                  <Button variant="plain" size="none"
                    onClick={confirmDelete}
                    disabled={actionInFlight}
                    className="px-4 py-2 text-sm font-medium text-white rounded-lg bg-state-problem hover:bg-state-problem/90 disabled:opacity-50"
                  >
                    {deleteBusy ? "Deleting…" : "Delete permanently"}
                  </Button>
                </div>
              </>
            ) : (
              <>
                <div className="space-y-3">
                  <p className="text-sm text-ps-label">
                    <span className="font-medium text-ps-ink">{deleteTarget.name}</span> has linked
                    accounting records, so it can&apos;t be permanently deleted:
                  </p>
                  <ul className="text-sm text-ps-label space-y-1">
                    {([
                      ["bills", "Bills"],
                      ["payments", "Payments"],
                      ["debit_notes", "Debit notes"],
                      ["credit_notes", "Credit notes"],
                      ["recurring_templates", "Recurring templates"],
                      ["cheques", "Post-dated cheques"],
                      ["old_books", "Vouchers of the client's old books"],
                      ["gst_deducted", "GST deducted from what they were paid"],
                      ["journals", "Lines of manual journals"],
                      ["certificates", "Lower-deduction certificates"],
                      ["tds_register", "TDS deductions typed on the TDS screen"],
                      ["earlier_in_the_year", "Amounts credited earlier in the year, recorded for TDS"],
                      ["opening_balance", "Opening balance"],
                    ] as const)
                      .filter(([k]) => (deleteDeps.dependencies?.[k] ?? 0) > 0)
                      .map(([k, label]) => (
                        <li key={k} className="flex items-center gap-2">
                          <span className="h-1.5 w-1.5 rounded-full bg-state-attention" />
                          {k === "opening_balance"
                            ? "Has an opening balance"
                            : `${label}: ${deleteDeps.dependencies[k]}`}
                        </li>
                      ))}
                  </ul>
                  <p className="text-sm text-ps-label">
                    Deactivate the vendor instead — this keeps all history and removes it from new
                    bills.
                  </p>
                </div>
                <div className="flex justify-end gap-2">
                  <button disabled={actionInFlight}
                    onClick={() => { setDeleteTarget(null); setDeleteDeps(null); }}
                    className="px-4 py-2 text-sm text-ps-label rounded-lg border border-ps-border hover:bg-ps-bg"
                  >
                    Close
                  </button>
                  {deleteTarget.is_active && (
                    <button
                      onClick={() => { const t = deleteTarget; setDeleteTarget(null); setDeleteDeps(null); setDeactivateTarget(t); }}
                      className="px-4 py-2 text-sm font-medium text-brand-dark rounded-lg bg-gold hover:bg-gold-hover"
                    >
                      Deactivate instead
                    </button>
                  )}
                </div>
              </>
            )}
        </Modal>
      )}

      {papersOf && <RecordPapersDialog kind="supplier" recordId={papersOf.id} label={papersOf.name} onClose={() => setPapersOf(null)} />}
      {/* Row actions overflow menu (viewport-anchored to dodge table clipping) */}
      {menu && (() => {
        const v = vendors.find((x) => x.id === menu.id);
        if (!v) return null;
        return (
          <RowMenu place={menu} widthClass="w-44" onClose={() => setMenu(null)}>
              {/* apex-sales-purchases-05: the only way back into a vendor's
                  own record — the create form was drop-only, so a GSTIN
                  typo, a §195 residency status or a TDS section could never
                  be corrected from this tab. */}
              {mayEditParty && (
                <button onClick={() => { setMenu(null); openEdit(v); }} disabled={saving}
                  className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body disabled:opacity-50">
                  <Pencil size={13} /> Edit
                </button>
              )}
              {v.is_active && mayRemoveParty ? (
                <button onClick={() => { setMenu(null); setDeactivateTarget(v); }}
                  className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                  <Ban size={13} /> Deactivate
                </button>
              ) : !v.is_active && mayEditParty ? (
                <Button variant="plain" size="none" onClick={() => { setMenu(null); return reactivateVendor(v); }}
                  className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-state-ready">
                  <RotateCcw size={13} /> Reactivate
                </Button>
              ) : null}
              <button onClick={() => { setMenu(null); setPapersOf({ id: v.id, name: v.name }); }}
                className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-ps-bg text-ps-body">
                <Paperclip size={13} /> Papers
              </button>
              {mayRemoveParty && (
                <button onClick={() => { setMenu(null); startDelete(v); }}
                  className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-state-problem-hover text-state-problem">
                  <Trash2 size={13} /> Delete
                </button>
              )}
          </RowMenu>
        );
      })()}

      <div className="flex items-center justify-between">
        <p className="text-xs font-semibold text-ps-body">{vendors.length} vendor{vendors.length !== 1 ? "s" : ""}</p>
      </div>

      {showImport && (
        <CsvImportModal
          title="Import Vendors"
          columns={VENDOR_IMPORT_COLUMNS}
          templateFilename="vendors-template.csv"
          onImport={handleImport}
          onClose={() => setShowImport(false)}
        />
      )}

      {showForm && (
        <div className="bg-white rounded-xl border border-ps-border p-5 space-y-4 shadow-sm">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-ps-ink">{editingVendor ? `Edit ${editingVendor.name}` : "New Vendor"}</h3>
            <button onClick={() => { setShowForm(false); setEditingVendor(null); }} disabled={saving} aria-label="Close" className="disabled:opacity-50"><X size={16} className="text-ps-hint" /></button>
          </div>
          <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
            <div className="col-span-2 max-sm:col-span-1">
              <label className="block text-xs font-medium text-ps-label mb-1">Name *</label>
              <input aria-label="Name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Vendor legal name" className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">GSTIN</label>
              <input aria-label="GSTIN" value={gstin} onChange={(e) => setGstin(e.target.value.toUpperCase())} placeholder="27AABCS1429B1ZU" maxLength={15} className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand font-mono" />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">PAN</label>
              <input aria-label="PAN" value={pan} onChange={(e) => setPan(e.target.value.toUpperCase())} placeholder="ABCPE1234F" maxLength={10} className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand font-mono" />
            </div>
            <div className="col-span-2 max-sm:col-span-1">
              <label className="flex items-start gap-1.5 text-xs text-ps-label">
                <input type="checkbox" checked={panInoperative} onChange={(e) => setPanInoperative(e.target.checked)} className="rounded mt-0.5" />
                <span>
                  PAN found inoperative on the portal (not linked with Aadhaar)
                  <span className="block text-2xs text-ps-hint">
                    TDS is then deducted at the higher rate, as for no PAN (Rule 114AAA; rule 162 of the 2026 Rules), on documents
                    dated from the day below. Untick it once the PAN is operative again.
                  </span>
                </span>
              </label>
              {panInoperative && (
                <div className="mt-2 max-w-xs">
                  <label htmlFor="pan-inoperative-from" className="block text-xs font-medium text-ps-label mb-1">Found inoperative from</label>
                  <DateInput
                    key={`pan-${editingVendor?.id ?? "new"}-${editOpened}`}
                    id="pan-inoperative-from"
                    value={panInoperativeFrom}
                    notAfter={todayIstISO()}
                    onChange={setPanInoperativeFrom}
                    onStateChange={panDates.watch("pan", "Found inoperative from", { afterMax: true })}
                    className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                  />
                </div>
              )}
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Email</label>
              <input aria-label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Phone</label>
              <input aria-label="Phone" value={phone} onChange={(e) => setPhone(e.target.value)} className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Opening Balance (₹ payable)</label>
              <input aria-label="Opening Balance (₹ payable)" type="number" min="0" step="0.01" value={openingBalance} onChange={(e) => setOpeningBalance(e.target.value)} placeholder="0.00" className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Credit Limit (₹)</label>
              <input aria-label="Credit Limit (₹)" inputMode="decimal" value={creditLimit} onChange={(e) => setCreditLimit(e.target.value)} placeholder="Leave blank for none" className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
            </div>
            <div>
              <label className="block text-xs font-medium text-ps-label mb-1">Payment Terms (days)</label>
              <input aria-label="Payment Terms (days)" type="number" min="0" step="1" value={creditDays} onChange={(e) => setCreditDays(e.target.value)} placeholder="Leave blank if unconfirmed" className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
            </div>
          </div>

          {/* Residential status — IT Act. Decides the charging section as well
              as the quarterly statement: s.194C and its neighbours charge only
              payments "to a resident", so a non-resident payee falls under
              s.195 and is reported on Form 27Q (Rule 31A(1)(b)(i)) rather than
              26Q. The backend refuses to compute s.195, so setting this to
              non-resident with TDS on will be rejected with an explanation —
              that refusal is the point, not a gap in this form. */}
          <div className="bg-ps-bg border border-ps-border rounded-lg p-3 space-y-2">
            <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
              <div>
                <label htmlFor="residential-status" className="block text-xs font-medium text-ps-label mb-1">Residential status (IT Act)</label>
                <select
                  id="residential-status"
                  value={residentialStatus}
                  onChange={(e) => setResidentialStatus(e.target.value as "" | "resident" | "non_resident")}
                  className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                >
                  <option value="">Not established</option>
                  <option value="resident">Resident</option>
                  <option value="non_resident">Non-resident</option>
                </select>
              </div>
              <div>
                <label htmlFor="gst-registration-status" className="block text-xs font-medium text-ps-label mb-1">GST registration (CGST Act s.31(3)(f))</label>
                <select
                  id="gst-registration-status"
                  value={gstRegistrationStatus}
                  onChange={(e) => setGstRegistrationStatus(e.target.value)}
                  className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                >
                  {/* The EMPTY option is the third state and says so: a blank
                      here is "nobody has recorded it", which is why a
                      self-invoice cannot be decided rather than being refused. */}
                  <option value="">Not recorded</option>
                  {gstRegistrationOptions.filter((o) => o !== "unrecorded").map((o) => (
                    <option key={o} value={o}>{o === "registered" ? "Registered" : "Unregistered"}</option>
                  ))}
                </select>
                <p className="text-3xs text-ps-hint mt-1">
                  Only needed where there is no GSTIN above — a GSTIN is the registration. A supplier registered only to deduct GST TDS counts as
                  unregistered here.
                </p>
              </div>
              <div>
                <label htmlFor="gst-registration-ended-on" className="block text-xs font-medium text-ps-label mb-1">GST registration ended on</label>
                <DateInput
                  key={`gst-${editingVendor?.id ?? "new"}-${editOpened}`}
                  id="gst-registration-ended-on"
                  value={gstEndedOn}
                  notAfter={todayIstISO()}
                  onChange={setGstEndedOn}
                  onStateChange={gstDates.watch("gstEnded", "GST registration ended on", { afterMax: true })}
                  className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                />
                <p className="text-3xs text-ps-hint mt-1">
                  Only if it was cancelled: the date the GST portal&apos;s taxpayer search shows. From that day they count as unregistered.
                </p>
              </div>
              {residentialStatus === "non_resident" && (
                <div>
                  <label htmlFor="country-of-residence" className="block text-xs font-medium text-ps-label mb-1">Country (ISO code)</label>
                  <input
                    id="country-of-residence"
                    value={countryOfResidence}
                    onChange={(e) => setCountryOfResidence(e.target.value.toUpperCase())}
                    maxLength={2}
                    placeholder="AE"
                    className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg font-mono focus:outline-none focus:ring-2 focus:ring-brand"
                  />
                </div>
              )}
            </div>
            {residentialStatus === "non_resident" && (
              <div>
                <label htmlFor="foreign-tin" className="block text-xs font-medium text-ps-label mb-1">
                  Tax identification number {pan.trim() ? "(optional — PAN is on file)" : "(needed without a PAN where the rate is below 20%)"}
                </label>
                <input
                  id="foreign-tin"
                  value={taxIdentificationNumber}
                  onChange={(e) => setTaxIdentificationNumber(e.target.value)}
                  placeholder="TIN in the country of residence"
                  className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg font-mono focus:outline-none focus:ring-2 focus:ring-brand"
                />
              </div>
            )}
            {residentialStatus === "" && (
              <p className="text-xs text-ps-label">
                Leave this unset if nobody has established it. Deductions are then reported on
                26Q and flagged as assumed resident, rather than silently filed as certain.
              </p>
            )}
            {residentialStatus === "non_resident" && (
              <div className="space-y-2 pt-1 border-t border-ps-border">
                <p className="text-xs font-medium text-ps-label">
                  §195 withholding (section 393(2) of the Income-tax Act 2025 from FY 2026-27) — the rate in force keys on the nature of the income
                </p>
                <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                  <div>
                    <label htmlFor="nature-of-income" className="block text-xs font-medium text-ps-label mb-1">Nature of income</label>
                    <select
                      id="nature-of-income"
                      value={natureOfIncome}
                      onChange={(e) => setNatureOfIncome(e.target.value)}
                      className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                    >
                      <option value="">Not established</option>
                      <option value="business_profits_no_pe">Business profits — no permanent establishment (nil)</option>
                      <option value="fees_for_technical_services">Fees for technical services</option>
                      <option value="royalty">Royalty</option>
                      <option value="interest">Interest</option>
                      <option value="interest_194lc">Interest — §194LC concessional</option>
                      <option value="dividend">Dividend</option>
                      <option value="ltcg_112">Long-term capital gains — §112</option>
                      <option value="ltcg_112a">Long-term capital gains — §112A</option>
                      <option value="stcg_111a">Short-term capital gains — §111A</option>
                      <option value="other_sums">Other sums chargeable</option>
                    </select>
                  </div>
                  <div>
                    {/* THE SURCHARGE LADDER, and it cannot be read off the PAN.
                        Part II gives a foreign company 2%/5% and an individual
                        10/15/25/37, and a non-resident payee often has no
                        Indian PAN at all. Left unset, the bill REFUSES rather
                        than picking a ladder — there is no safe default, since
                        one over-deducts and the other under-deducts, and an
                        under-deduction disallows the whole expense under
                        §40(a)(i). */}
                    <label htmlFor="payee-class" className="block text-xs font-medium text-ps-label mb-1">Payee class — decides the §195 surcharge</label>
                    <select
                      id="payee-class"
                      value={payeeClass}
                      onChange={(e) => setPayeeClass(e.target.value)}
                      className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                    >
                      <option value="">Not established</option>
                      <option value="foreign_company">Foreign company</option>
                      <option value="individual_huf">Individual or HUF</option>
                      <option value="aop_boi">Association of persons / body of individuals</option>
                      <option value="firm_llp">Firm or LLP</option>
                      <option value="co_operative">Co-operative society</option>
                      <option value="individual_huf_s202">Individual or HUF on the new regime (s.115BAC(1A) or s.202)</option>
                      <option value="aop_boi_s202">AOP / BOI on the new regime (s.115BAC(1A) or s.202)</option>
                      <option value="aop_of_companies">Association of persons of companies only</option>
                    </select>
                    <p className="text-3xs text-ps-hint mt-0.5">
                      &ldquo;On the new regime&rdquo; is a payee taxed under s.115BAC(1A) up to FY 2025-26 or s.202 from FY 2026-27, whose
                      surcharge stops at 25%. Every class has its ladder for FY 2025-26 and FY 2026-27.
                    </p>
                  </div>
                  <div>
                    <label htmlFor="treaty-rate" className="block text-xs font-medium text-ps-label mb-1">DTAA rate (%) — from the treaty</label>
                    <input
                      id="treaty-rate"
                      value={treatyRate}
                      onChange={(e) => setTreatyRate(e.target.value)}
                      placeholder="e.g. 10"
                      disabled={!trcOnFile}
                      className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand disabled:bg-ps-bg disabled:text-ps-hint"
                    />
                  </div>
                </div>
                <div className="flex flex-wrap gap-x-4 gap-y-1">
                  <label className="flex items-center gap-1.5 text-xs text-ps-label">
                    <input type="checkbox" checked={trcOnFile} onChange={(e) => setTrcOnFile(e.target.checked)} className="rounded" />
                    Tax Residency Certificate on file (§90(4); s.159(8) of the 2025 Act)
                  </label>
                  <label className="flex items-center gap-1.5 text-xs text-ps-label">
                    <input type="checkbox" checked={form10fOnFile} onChange={(e) => setForm10fOnFile(e.target.checked)} className="rounded" />
                    Form 10F on file (Rule 21AB; Form No. 41 under rule 75 from tax year 2026-27, or Form No. 41A for a gain paid from
                    4 December 2026 on an investment made before 1 April 2017)
                  </label>
                  <label className="flex items-center gap-1.5 text-xs text-ps-label">
                    <input type="checkbox" checked={noPeDeclaration} onChange={(e) => setNoPeDeclaration(e.target.checked)} className="rounded" />
                    No-PE declaration on file
                  </label>
                </div>
                {noPeDeclaration && (
                  <div className="grid grid-cols-2 gap-3 max-sm:grid-cols-1">
                    <div>
                      <label htmlFor="no-pe-on" className="block text-xs font-medium text-ps-label mb-1">Declaration dated</label>
                      <DateInput
                        key={`${editingVendor?.id ?? "new"}-${editOpened}`}
                        id="no-pe-on"
                        value={noPeDeclarationOn}
                        notAfter={todayIstISO()}
                        onChange={setNoPeDeclarationOn}
                        onStateChange={noPeDates.watch("noPe", "Declaration dated", { afterMax: true })}
                        className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                      />
                    </div>
                    <div>
                      <label htmlFor="no-pe-ref" className="block text-xs font-medium text-ps-label mb-1">Where it is filed</label>
                      <input
                        id="no-pe-ref"
                        value={noPeDeclarationRef}
                        onChange={(e) => setNoPeDeclarationRef(e.target.value)}
                        placeholder="Letter no. / document reference"
                        className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand"
                      />
                    </div>
                  </div>
                )}
                {noPeDeclaration && editingVendor?.no_pe_declaration_on_file && editingVendor.no_pe_declaration_on && (
                  <p className="text-xs text-ps-label">
                    {editingVendor.no_pe_declaration_by
                      ? (declarant === null ? "Recorded here by a member (reading the name…)."
                        : !declarant.read ? "Recorded here by a member whose name could not be read just now."
                        : !declarant.found ? "Recorded here by a member who is no longer in this practice."
                        : `Recorded here by ${declarant.name}.`)
                      : "Not yet recorded by a member who can approve TDS, so the TDS register names this declaration as a gap. "
                        + "It is recorded when someone who may approve TDS saves this supplier with the declaration on file."}
                  </p>
                )}
                {natureOfIncome === "business_profits_no_pe" && (
                  <p className="text-xs text-ps-label">
                    Nothing is withheld: §195 (section 393(2) from FY 2026-27) reaches only a sum chargeable under the Act, and
                    business profits of a payee with no permanent establishment in India are not
                    (GE India Technology Centre v. CIT). The no-PE declaration is the evidence.
                  </p>
                )}
                {trcOnFile && !treatyRate.trim() && (
                  <SupplierTreatyRate country={countryOfResidence} nature={natureOfIncome} chosen={treatyCondition} onChoose={setTreatyCondition} />
                )}
                {trcOnFile && !treatyRate.trim() && (
                  <p className="text-xs text-state-attention">
                    §90(2) gives this vendor whichever of the Act and the DTAA is more beneficial,
                    but no treaty rate is supplied with the software. Read the relevant article and enter the
                    rate here, or record it for the country under Settings, Treaty rates. With neither, a bill
                    on which the treaty could change the tax is refused rather than deducted at the
                    higher Act rate.
                  </p>
                )}
                <p className="text-xs text-state-attention">
                  Complete Form 15CA/15CB under Rule 37BB (Form No. 145/146 under rule 220 from tax year 2026-27) before remitting, then record the
                  acknowledgement on the BILL — 15CA is per remittance, so a vendor paid four
                  times in a year needs four of them, and the field is in the bill editor rather
                  than here. Rates here are the
                  Act side only: Part II of the Finance Act for FY 2025-26 and FY 2026-27, read
                  line by line; a bill in any other year is flagged on the TDS register as resting
                  on rates not read for that year. Where a treaty rate is
                  recorded it is applied as a CEILING on the whole tax: no surcharge and no cess
                  are added to it.
                </p>
              </div>
            )}
          </div>

          {/* TDS section */}
          <div className="bg-brand-surface border border-brand-light rounded-lg p-3 space-y-2">
            <div className="flex items-center gap-2">
              <input type="checkbox" id="tds-toggle" checked={tdsApplicable} onChange={(e) => setTdsApplicable(e.target.checked)} className="rounded" />
              <label htmlFor="tds-toggle" className="text-xs font-medium text-ps-body">TDS Applicable (IT Act Chapter XVII-B; Chapter XIX-B of the 2025 Act)</label>
            </div>
            {tdsApplicable && (
              <div className="grid grid-cols-2 gap-3 pt-1 max-sm:grid-cols-1">
                <div>
                  <label className="block text-xs font-medium text-ps-label mb-1">TDS Section</label>
                  <Combobox
                    options={tdsSectionOptions}
                    value={tdsSectionOptions.find((s) => s.value === tdsSection) ?? null}
                    onChange={(v) => {
                      const s = v && !Array.isArray(v) ? v : null;
                      if (s) {
                        // A limit class belongs to the section it was chosen
                        // under; carrying it to another would be refused by
                        // the server and by a control that is no longer shown.
                        // The institution is the payee's and is kept (POST-A-737).
                        if (s.value !== tdsSection) { setInterestThresholdClass(""); setTdsPaymentKind(""); }
                        setTdsSection(s.value);
                      }
                    }}
                    getOptionId={(s) => s.value}
                    getLabel={(s) => s.label}
                    getSearchFields={(s) => [s.value, s.label]}
                    placeholder="Select section…"
                    searchPlaceholder="Search TDS section…"
                    ariaLabel="TDS section"
                  />
                  {tdsSectionsFailed && (
                    <p className="mt-1 text-xs text-state-problem">Couldn&apos;t load the TDS sections; reopen the form to try again.</p>
                  )}
                </div>
                {/* TDS-30 — rendered by the server's own list of limit classes,
                    so this tab knows neither which section carries them nor
                    what any of them is worth. Nothing shows for 194C. */}
                <InterestThresholdClassSelect
                  section={tdsSection}
                  value={interestThresholdClass}
                  onChange={setInterestThresholdClass}
                  disabled={saving}
                />
                <PaymentKindSelect id="vendor-payment-kind" section={tdsSection} offers="supplier_payment_kinds" value={tdsPaymentKind}
                  onChange={setTdsPaymentKind} disabled={saving}
                  hint="True of every payment to this supplier. It gives the payment code on a statement from 1 April 2026; left as not stated, the statement says the row has none."
                  labelClass="block text-xs font-medium text-ps-label mb-1"
                  selectClass="w-full text-xs border border-ps-border rounded-lg px-3 py-2 bg-white disabled:opacity-40" />
                {/* POST-A-737: the institutions interest paid to bears no TDS, the server's list for the section. */}
                <InterestPayeeInstitutionSelect
                  section={tdsSection}
                  value={interestPayeeInstitution}
                  onChange={setInterestPayeeInstitution}
                  disabled={saving}
                />
                {/* NO TDS RATE INPUT (PUR-06).
                    The field was collected here, shown in the vendor list, and
                    read by nothing: routers/purchase_bills.py resolves the rate
                    from the SECTION through the FY registry and never looks at
                    vendors.tds_rate_bps. A CA with a §197 lower-deduction
                    certificate could type 1%, see "1.0%" in the list, and have
                    every bill deduct 2% or 10%.

                    Honouring it instead would be worse than removing it. The
                    stored value was seeded from a table that had §194D and
                    §194H at 5% (both are 2% since the Finance (No. 2) Act 2024)
                    and §194C at the company rate — so the five §194C vendors in
                    this database carry 2%, and §194C is 1% for an individual or
                    HUF. Applying the stored rate would double every individual
                    contractor's withholding.

                    A §197 certificate is not a rate anyway: it carries a
                    number, a validity period and a ceiling amount, and a bare
                    percentage cannot express any of that. That is PUR-07/TDS-13
                    and is scheduled for Phase 4. */}
              </div>
            )}
            {tdsApplicable && (
              // The calculator that was on the firm's Supplier Master (POST-A-678): what a bill of a given amount would carry for this
              // supplier, from the server's TDS engine. Nothing is saved from it.
              <div className="rounded-lg border border-ps-border bg-white p-3 space-y-2">
                <p className="text-xs font-semibold text-ps-body">Calculate TDS on a bill</p>
                <div className="max-w-xs">
                  <label className="block text-xs font-medium text-ps-label mb-1">Bill amount (₹)</label>
                  <input aria-label="Bill amount (₹)" inputMode="decimal" value={billRs} onChange={(e) => setBillRs(e.target.value)} placeholder="0" className="w-full px-3 py-1.5 text-sm border border-ps-border rounded-lg focus:outline-none focus:ring-2 focus:ring-brand" />
                </div>
                {billUnreadable && (
                  <p className="text-xs text-state-problem">Bill amount must be an amount in rupees, such as 50000 or 50,000.</p>
                )}
                {billPaise !== null && billPaise > 0 && tdsCalcError && (
                  <p className="text-xs text-state-problem">{tdsCalcError}</p>
                )}
                {billPaise !== null && billPaise > 0 && tdsCalc && !tdsCalc.tds_applicable && (
                  <p className="text-xs text-ps-label">
                    Below the {formatPaise(tdsCalc.threshold_paise)} threshold for Section {tdsCalc.section}: no TDS on this bill.
                  </p>
                )}
                {billPaise !== null && billPaise > 0 && tdsCalc && tdsCalc.tds_applicable && (
                  <div className="space-y-1">
                    <div className="flex justify-between gap-3 text-xs text-ps-label">
                      <span>Bill amount</span>
                      <span className="font-medium">{formatPaise(billPaise)}</span>
                    </div>
                    <div className="flex justify-between gap-3 text-xs text-ps-label">
                      <span>TDS @ {tdsCalc.applicable_rate_pct}% (Section {tdsCalc.section}, FY {tdsCalc.fy})</span>
                      <span className="font-medium text-ps-body">- {formatPaise(tdsCalc.tds_paise)}</span>
                    </div>
                    <div className="flex justify-between gap-3 text-xs font-semibold text-ps-ink border-t border-ps-border pt-1">
                      <span>Net payment to supplier</span>
                      <span>{formatPaise(billPaise - tdsCalc.tds_paise)}</span>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>

          {/* The answer to the last press of Save, beside it. What the last press said wins over the sentence about a box: it is the newer. */}
          {(formError || noPeRefusal.shown) && <p role="alert" className="text-xs text-state-problem text-right">{formError || noPeRefusal.shown}</p>}
          <div className="flex gap-3 justify-end">
            <button onClick={() => { setShowForm(false); setEditingVendor(null); }} disabled={saving} className="text-xs px-4 py-2 border border-ps-border rounded-lg hover:bg-ps-bg disabled:opacity-50">Cancel</button>
            <Button variant="plain" size="none" {...mainAction()} onClick={handleSave} disabled={actionInFlight} className="text-xs px-4 py-2 bg-gold text-brand-dark rounded-lg hover:bg-gold-hover disabled:opacity-40">
              {saving ? "Saving…" : editingVendor ? "Save Changes" : "Add Vendor"}
            </Button>
          </div>
        </div>
      )}

      {/* A list painted ahead of the real read says when it was read, and says so again if the real read failed (POST-A-124). */}
      {paintedFrom !== null && (
        <p role="status" className="text-xs text-ps-hint">
          {loadFailed
            ? `Showing the list as it was read at ${readAtText(paintedFrom)}. It could not be refreshed, so it may not be current.`
            : `Showing the list as it was read at ${readAtText(paintedFrom)} while the current one loads…`}
        </p>
      )}
      {/* Vendors table — shared DataTable (search, sort, filters, pagination, export, prefs) */}
      <DataTable
        data={vendors}
        columns={vendorColumns}
        filters={vendorFilters}
        getRowId={(v) => v.id}
        loading={loading}
        error={loadFailed ? "Couldn't load vendors — the request failed or timed out." : null}
        onRefresh={load}
        searchPlaceholder="Search by name, GSTIN, email, or phone…"
        initialSort={{ key: "name", dir: "asc" }}
        initialFilters={{ is_active: "active" }}
        exportFilename="vendors"
        persistKey="purchases.vendors"
        emptyTitle="No vendors"
        emptyDescription="Add the suppliers this client buys from, or bring the list in from a CSV file or a Tally export. Bills, TDS and input credit are all worked out per vendor."
        emptyAction={
          <EmptyStateActions>
            <EmptyStateAction requires={["accounting", "write"]} icon={<Plus size={14} />} label="Add Vendor"
              onClick={() => { setEditingVendor(null); setShowForm(true); }} />
            <EmptyStateAction requires={["accounting", "write"]} variant="secondary" icon={<Upload size={14} />} label="Import from CSV"
              onClick={() => setShowImport(true)} />
            <EmptyStateAction requires={["accounting", "approve"]} variant="secondary" label="Migrate from Tally" href="/migration" />
          </EmptyStateActions>
        }
        bulkActions={vendorBulkActions}
        rowActions={(v) => (
          <button
            onClick={(e) => openMenuFor(e, v)}
            aria-haspopup="true" aria-expanded={menu?.id === v.id}
            aria-label={`Actions for ${v.name}`}
            className="p-1 rounded hover:bg-ps-muted text-ps-label"
          >
            <MoreHorizontal size={14} />
          </button>
        )}
        toolbarExtra={
          mayEditParty && <>
            <button onClick={() => setShowImport(true)} className="flex items-center gap-1.5 text-xs border border-ps-border text-ps-label px-3 py-1.5 rounded-lg hover:bg-ps-bg"><Upload size={12} /> Import</button>
            <button
              onClick={() => setShowForm((s) => {
                // A stale edit target must not survive into a fresh Add — the
                // next Save would PATCH the vendor this button was clicked
                // from instead of creating a new one.
                if (!s) setEditingVendor(null);
                return !s;
              })}
              disabled={saving}
              className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover disabled:opacity-50"
            >
              <Plus size={12} /> Add Vendor
            </button>
          </>
        }
      />
    </div>
  );
}
