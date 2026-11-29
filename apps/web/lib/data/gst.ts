/**
 * GST Engine data layer — GSTR-1 and GSTR-3B payload generation.
 *
 * Architecture:
 *   1. POST to FastAPI /api/gst/{gstr1,gstr3b}/from-books, which reads the
 *      POSTED BOOKS server-side and reconciles the return to the General Ledger
 *   2. Store the result in gstr1_returns / gstr3b_returns in Supabase
 *
 * It used to work differently: the browser read a `transactions` table, sent the
 * rows to the API, and got a computed return back. Migration 139 dropped that
 * table as "an abandoned alternate transaction model ... no code reads or writes
 * it" — which was true of the backend and false of this file. Both screens have
 * been failing on a missing relation ever since, so the fetch-then-compute path
 * is gone and these functions now call the from-books endpoints, which read the
 * live tables (client_sales_invoices, purchase_bills, the credit/debit note
 * tables) and reconcile against journal_entries/journal_lines.
 *
 * That also honours CLAUDE.md's "zero business logic in the frontend": deciding
 * which rows belong in a return is the backend's job, not this file's.
 *
 * CGST Act Section 37 — GSTR-1 (outward supplies)
 * CGST Act Section 39 — GSTR-3B (summary return)
 * All amounts in integer paise. Never float.
 */
import { getSupabaseClient } from "@/lib/supabase/client";
import { api, errorMessage } from "@/lib/api";
import { fetchBounded, jsonPlain, type Doing } from "@/lib/api/failureSentence";
import { obligationNote } from "@/lib/compliance/obligationNote";
import type { CreditLedgerBlock } from "@/lib/api";
import { getFirmId } from "./getFirmId";
import { objectOrNull } from "@/lib/api/shape";

/**
 * The credit-ledger block whole, or not at all (POST-A-360). The save below read `credit_ledger?.opening.balance.igst_paise`, which
 * guards the block and nothing in it: a block without `opening` threw, and one with an opening and no closing would have stored half a
 * ledger. A block missing any part is treated as absent, which leaves whatever the row already records, never a partial or a zero.
 */
function wholeCreditLedger(block: CreditLedgerBlock | undefined): CreditLedgerBlock | undefined {
  const b = objectOrNull<CreditLedgerBlock>(block);
  if (!b || !objectOrNull(b.opening) || !objectOrNull(b.opening.balance) || !objectOrNull(b.closing)) return undefined;
  return b;
}

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// ── Types ──────────────────────────────────────────────────────────────────

export type GSTInvoiceCategory =
  | "B2B" | "B2CS" | "B2CL" | "CDNR" | "CDNA"
  | "EXP_WP" | "EXP_WOP" | "NIL_EXEMPT";

export type SupplyType = "taxable" | "zero_rated" | "nil_rated" | "exempt" | "non_gst";
export type InvoiceType = "Regular" | "SEZ_with_payment" | "SEZ_without_payment" | "Deemed_export";
export type GSTReturnStatus = "draft" | "validated" | "ca_approved" | "submitted";

export interface GSTTransaction {
  id: string;
  transaction_type: string;
  transaction_date: string;
  reference_no: string | null;
  party_name: string;
  party_gstin: string | null;
  place_of_supply: string | null;
  is_interstate: boolean;
  taxable_amount_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
  cess_paise: number;
  is_reverse_charge: boolean;
  supply_type: SupplyType;
  invoice_type: InvoiceType;
  gst_invoice_category: GSTInvoiceCategory | null;
  original_invoice_id: string | null;
  status: string;
}

export interface GSTR2ARecord {
  id: string;
  supplier_gstin: string;
  supplier_name: string | null;
  invoice_number: string;
  invoice_date: string | null;
  taxable_value_paise: number;
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
}

/** The `working` block of POST /api/gst/gstr3b/from-books.
 *
 *  This interface used to describe a DIFFERENT endpoint — /gstr3b/compute,
 *  which reports book vs GSTR-2A vs eligible ITC and a net_payable block.
 *  computeGSTR3B was moved to /from-books without the type moving with it, and
 *  because the move happens at an `apiPost<FromBooksGSTR3B>` cast, tsc had
 *  nothing to check it against. The screen rendered ITC as "Rs NaN" and threw
 *  outright on w.net_payable, which is undefined there.
 *
 *  So: these fields are the ones /from-books actually returns. Anything added
 *  to the screen must be added to the endpoint, and
 *  apps/api/tests/test_gstr3b_screen_contract.py reads this screen's bindings
 *  and checks every one against a real response. */
/** One inward document as CGST Rule 36(4) with s.16(2)(aa) leaves it.
 *
 *  `reason` is a whole sentence from apps/api and is RENDERED rather than
 *  re-derived: which of the five answers applies is a statutory judgement, and
 *  a second copy of the wording in the browser is how the two come to say
 *  different things about one invoice. */
export interface Rule364Document {
  document_id: string | null;
  label: string;
  supplier: string;
  verdict: string;
  reason: string;
  allowed_igst_paise: number;
  allowed_cgst_paise: number;
  allowed_sgst_paise: number;
  allowed_cess_paise: number;
  withheld_igst_paise: number;
  withheld_cgst_paise: number;
  withheld_sgst_paise: number;
  withheld_cess_paise: number;
  withheld_total_paise: number;
}

export interface GSTR3BWorking {
  outward: {
    taxable_value_paise: number;
    taxable_igst_paise: number;
    taxable_cgst_paise: number;
    taxable_sgst_paise: number;
    zero_rated_paise: number;
    /** The IGST on those supplies. Nil under an LUT or bond (CGST s.16(3)(a));
     *  real on an export made ON PAYMENT OF TAX (s.16(3)(b)), which is refunded
     *  later under s.54 but is a liability in this return. Table 6.1 of the
     *  portal's own form includes it, and the ledger reconciliation counts it
     *  as output tax. */
    zero_rated_igst_paise: number;
    nil_exempt_paise: number;
    /** Table 3.1(e) — non-GST outward supplies. NOT 3.1(c): nil-rated and
     *  exempt are supplies GST reaches and then charges at nil or relieves
     *  (CGST s.11); non-GST is outside the levy entirely — petroleum and
     *  alcoholic liquor for human consumption (s.9(1), s.9(2)), and Schedule
     *  III. Optional because a return saved before GST-06 has no such key;
     *  the row reads 0 rather than blank, which is the correct declaration. */
    non_gst_paise?: number;
  };
  /** OF the 3.1(a) figures above, the part that is GSTR-1 Table 11 rather
   *  than an invoice: 11A received less 11B adjusted, per head. A breakdown,
   *  never an addition — it is already inside outward.taxable_*. CGST s.13(2)
   *  makes an advance for SERVICES taxable when received, before any invoice
   *  exists; Notification 66/2017-Central Tax removed the charge for goods.
   *  Optional for the same reason as non_gst_paise: a return saved before
   *  GST-15 has no such key, and GSTR-3B paid none of it. */
  advances_11?: {
    taxable_value_paise: number;
    cgst_paise: number;
    sgst_paise: number;
    igst_paise: number;
    rule?: string;
  };
  /** Table 3.2 — OF the supplies already in 3.1(a), the inter-state ones made
   *  to unregistered persons, composition dealers and UIN holders, keyed by
   *  2-digit place-of-supply state code. A breakdown, never an addition: the
   *  portal cross-checks it against 3.1(a) and against GSTR-1's B2CL/B2CS.
   *  Optional for the same reason as non_gst_paise. */
  inter_state_3_2?: {
    unregistered: Record<string, { txval: number; iamt: number }>;
    composition: Record<string, { txval: number; iamt: number }>;
    uin: Record<string, { txval: number; iamt: number }>;
  };
  rcm_inward: {
    igst_paise: number;
    cgst_paise: number;
    sgst_paise: number;
  };
  itc: {
    /** As per the purchase register, before Section 17(5) and before Table 4(B). */
    igst_paise: number;
    cgst_paise: number;
    sgst_paise: number;
    /** Table 4(A) — gross, as the portal populates it from GSTR-2B. */
    avail_igst_paise: number;
    avail_cgst_paise: number;
    avail_sgst_paise: number;
    /** Table 4(C) — after the Table 4(B) reversals. What is actually claimed. */
    net_igst_paise: number;
    net_cgst_paise: number;
    net_sgst_paise: number;
  };
  /** Table 4(B). permanent = 4(B)(1) (Rules 38/42/43 and Section 17(5));
   *  reclaimable = 4(B)(2) (Rule 37/37A, Section 16(2)(b) and (c)). */
  itc_reversal: {
    permanent_paise: HeadAmounts;
    reclaimable_paise: HeadAmounts;
    reasons: ITCReversalReason[];
  };
  net_payable: {
    igst_paise: number;
    cgst_paise: number;
    sgst_paise: number;
    /** The set-off result: what the three heads come to after the s.49(5)
     *  cross-utilisation. NOT the challan amount — see challan_total_paise. */
    total_paise: number;
    /** Reverse-charge tax under s.9(3)/(4). It cannot be discharged out of
     *  credit: s.49(4) lets the electronic credit ledger pay only "output
     *  tax", and s.2(82) defines that as EXCLUDING "tax payable by him on
     *  reverse charge basis". So it is always cash, always on top. */
    rcm_cash_paise: number;
    /** What the CA actually pays — total_paise + rcm_cash_paise. This is the
     *  figure to carry to the payment screen; `total_paise` alone was being
     *  read as the amount due and was short by the whole of Table 3.1(d). */
    challan_total_paise: number;
  };
  /** CGST Rule 36(4) — the working behind the credit, which the return itself
   *  never shows. The rule caps eligible ITC at the credit suppliers have
   *  actually filed, and s.16(2)(aa) makes that decisive rather than
   *  advisory. Computed since the engine was written and rendered by NOTHING
   *  until 11-09-2026: a CA whose claim had been trimmed saw only the trimmed
   *  figure, with no statement that a cap fired or what it was measured
   *  against.
   *
   *  `compared` is the one that cannot be inferred from the amounts. A book
   *  figure equal to the 2A figure and a book figure with no 2A uploaded at
   *  all both show "no cap applied", and they mean opposite things. */
  rule_36_4: {
    /** How many GSTR-2A/2B rows were on file for the period. Zero is the
     *  not-compared state, not a claim that no supplier filed. */
    gstr2a_record_count: number;
    gstr2a_igst_paise: number;
    gstr2a_cgst_paise: number;
    gstr2a_sgst_paise: number;
    /** True where the cap actually bit on at least one head. */
    cap_applied: boolean;
    /** False where no 2A was on file, so nothing was compared. */
    compared: boolean;
    /** Reverse-charge tax, which is OUTSIDE the cap. Rule 36(4) reaches only
     *  invoices "required to be furnished by the supplier under sub-section
     *  (1) of section 37"; s.9(3)/(4) tax is self-assessed on the recipient's
     *  own s.31(3)(f) invoice, so no supplier furnishes it and GSTR-2B
     *  structurally cannot carry it. Without this the screen shows a book
     *  total above the 2A with no cap and no way to tell whether that is
     *  right. */
    self_assessed_igst_paise: number;
    self_assessed_cgst_paise: number;
    self_assessed_sgst_paise: number;
    /** WHICH DOCUMENTS (GST-19). s.16(2)(aa) conditions the credit on EACH
     *  invoice having been furnished and communicated, so the four figures
     *  above are a total and this is the answer a CA can act on. The whole
     *  register does not travel — only the rows that need something done. */
    per_document: {
      /** False where no GSTR-2B was reconciled for the period, so no document
       *  could be checked. The figures are then the books' own. */
      applied: boolean;
      allowed_igst_paise: number;
      allowed_cgst_paise: number;
      allowed_sgst_paise: number;
      allowed_cess_paise: number;
      withheld_igst_paise: number;
      withheld_cgst_paise: number;
      withheld_sgst_paise: number;
      withheld_cess_paise: number;
      withheld_total_paise: number;
      /** Largest first. `verdict` is one of `not_in_2b`, `blocked_by_2b`,
       *  `more_than_2b` — and the CA's action differs per verdict, which is
       *  why they are not one flag. */
      withheld: Rule364Document[];
      /** Bills recorded AFTER their period's 2B was reconciled, so it never
       *  examined them. Their credit is NOT withheld — the action is to
       *  re-reconcile, not to phone a supplier. */
      not_assessed: Rule364Document[];
      notes: string[];
    };
  };
  /** The other side of Table 6, which the form itself never states: credit
   *  available, credit spent, credit left. Net tax of zero is true both when
   *  liability and credit cancel out and when credit exceeds liability by
   *  lakhs, and only this tells the two apart. Derived in apps/api as the
   *  residual of the same set-off that produced net_payable, so the pair
   *  cannot drift. */
  itc_utilisation: {
    available_paise: number;
    consumed_paise: number;
    carried_forward_paise: number;
  };
}

export interface HeadAmounts {
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
}

export interface ITCReversalReason {
  reason: string;
  reclaimable: boolean;
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
}

export interface ValidationError {
  field: string;
  message: string;
  invoice_ref: string | null;
  severity: "error" | "warning";
}

export interface GSTR3BComputeResult {
  payload: Record<string, unknown>;
  working: GSTR3BWorking;
  validation_warnings: ValidationError[];
  period: string;
  gstin: string;
  ca_review_required: true;
  /** THE THREE PARTS OF THE RETURN'S FACE THAT ARE NOT FIGURES (GST-22).
   *  All three came back from `/from-books` and this shaper dropped them, so
   *  the firm-level GSTR-3B screen showed none of them while the per-client
   *  panel showed all three — two screens disagreeing about how much of the
   *  return they show. `components/gst/Gstr3bFindings` renders them and both
   *  screens use it. */
  late_filing?: LateFilingBlock;
  undeclarable_rows?: UndeclarableRow[];
  bank_line_caveats?: string[];
  reconciliation?: GLReconciliation;
  /** GST-05 — a sentence when the client holds several registrations and no
   *  document names which it belongs to, so this return contains all of them.
   *  Null where the client holds one. Rendered by `Gstr3bFindings`. */
  registration_caveat?: string | null;
  /** GST-07 — this build against the GSTR-1 that was filed. Absent from an
   *  older backend, which is rendered as nothing rather than as a clean tie. */
  gstr1_tie_out?: Gstr1TieOutBlock | null;
  /** WHAT THIS RETURN ACTUALLY COVERS (GST-11). A month for an ordinary
   *  registration; the whole QUARTER for a QRMP one (CGST Rule 61A), keyed on
   *  its first month. The frequency is a fact about the REGISTRATION and the
   *  browser holds no registration, so this is the server's answer and the
   *  screen only prints it. */
  period_window?: ReturnPeriodWindow;
  /** Months of this window with no GSTR-2B reconciled. A quarter has three,
   *  and Rule 36(4)'s ceiling is built from the ones on file — so a short
   *  ceiling has to say which month is missing rather than read as the
   *  supplier's fault. */
  months_without_gstr2b?: string[];
  /** gst-06 — what the electronic credit ledger opened with and what this return
   *  leaves in it, per head. Absent from an older backend, which is rendered as
   *  nothing rather than as a ledger nobody consulted. Stored on the saved row
   *  so the NEXT return's opening can be this one's closing. */
  credit_ledger?: CreditLedgerBlock;
}

/** One GSTR-1 or GSTR-3B period, as the server resolved it. */
export interface ReturnPeriodWindow {
  key: string;
  frequency: "monthly" | "quarterly";
  start: string;
  end: string;
  months: string[];
  label: string;
  requested: string;
  months_covered: number;
}

/** Books-vs-ledger agreement, returned by every from-books computation. The
 *  whole point of computing from posted books is that the answer can be proved
 *  against the General Ledger, so the proof travels with the result. */
export interface GLReconciliation {
  reconciled: boolean;
  [block: string]: unknown;
}

export interface GSTR1BuildResult {
  payload: Record<string, unknown>;
  summary: {
    period: string;
    gstin: string;
    counts: Record<string, number>;
    totals_rupees: Record<string, number>;
  };
  invoice_count: number;
  // PAISE, renamed from the previous *_rupees fields rather than converted. The
  // rename is deliberate: a silent unit change behind the same name is how a
  // GST total ends up 100x wrong, and the compiler now catches every reader.
  taxable_total_paise: number;
  tax_total_paise: number;
  reconciliation: GLReconciliation;
  /** Things that get the return REJECTED at the portal or filed wrong — a
   *  duplicate invoice number, IGST on an intra-state supply, CGST != SGST, a
   *  place of supply that is not a state. These used to be unreachable: the
   *  validator ran only on POST /gst/gstr1/build and POST /gst/validate/gstr1,
   *  and this file has always posted to /from-books. */
  validation_errors: ValidationError[];
  /** Judgement calls, not rejections — an invoice dated outside the s.37(3)
   *  window, tax that does not follow from the rate. */
  validation_warnings: ValidationError[];
  /** Documents the payload does NOT carry, and why. A different thing from a
   *  validation error: an error is a document that IS in the return and is
   *  wrong; a gap is a document that is not in the return at all. Filing short
   *  is the failure a CA hears about from the recipient. */
  payload_gaps: PayloadGap[];
  /** What Table 13 looked at and what it did not (POST-A-415) — its own field
   *  and not a gap, so it cannot turn a clean return into a draft. Absent from
   *  an older server and `null` from a build that was not asked for it:
   *  unknown, not "nothing to say". */
  table_13_coverage?: Table13Coverage | null;
  /** What the build did about the amendment tables, so the screen can show the
   *  count of what was added (gst-33). Absent from an older server — unknown,
   *  not "none". */
  amendments?: GSTR1AmendmentsBlock;
  /** The period the server actually resolved (GST-11). A QRMP registration's
   *  return covers a QUARTER however one of its months was asked for, and the
   *  two interim months' Invoice Furnishing Facility hangs off exactly this —
   *  `months[0]` and `months[1]`.
   *
   *  CARRIED, not dropped. `computeGSTR3B` dropped four keys on the way
   *  through and the firm-level screen showed none of them (GST-22); this is
   *  the same shape, and the firm-level GSTR-1 page cannot tell a quarterly
   *  filer from a monthly one without it. */
  period_window?: ReturnPeriodWindow;
  /** The REGISTRATION this was built under. A client may hold several
   *  (GST-20), and the facility must be prepared under the same one. */
  gstin?: string;
  ca_review_required: true;
}

/** One thing wrong with a computed GSTR-1. `kind` is the category (SEZ_WOP,
 *  DEEMED_EXPORT, CDNUR, hsn_is_not_a_code, ...).
 *
 *  `withheld` says WHICH OF TWO KINDS OF GAP this is, and the server decides
 *  it: true means the document is held OUT of the payload, false means the row
 *  IS filed and something about it is being reported (the HSN digits, the unit
 *  quantity code, a caveat about the return itself). The panel headed the
 *  whole list "Not declared in this return", which is false of the second kind
 *  — and their own reasons say so, "Table 12 files the code exactly as
 *  recorded". ABSENT reads as `true`, which is exactly the old rendering, so a
 *  frontend deployed ahead of the backend is unchanged rather than wrong.
 *  `domain/gst/gstr1_builder.REPORTED_NOT_WITHHELD` is the one vocabulary and
 *  is deliberately NOT mirrored here. */
export interface PayloadGap {
  kind: string;
  reference_no: string;
  reason: string;
  withheld?: boolean;
}

/** What GSTR-1's Table 13 (documents issued) looked at and what it did not
 *  (POST-A-415). Every sentence is the SERVER's and the screen shows them as
 *  served: the natures, the reasons and the wording belong to `apps/api`
 *  (`domain/gst/table_13_coverage`), and a list of them here would be a second
 *  authority on what the form has. `challans.count` is `null` where
 *  the read failed — an unknown, never a zero. */
export interface Table13Coverage {
  declared_natures: string[];
  not_read_natures: string[];
  note: string;
  challans: {
    read: boolean;
    count: number | null;
    by_reason: { reason: string; label: string; count: number }[];
    note: string;
  };
}

/** What the GSTR-1 build did about the amendment tables (gst-33).
 *
 *  CGST Act §37: a filed GSTR-1 can never be revised, so a correction to an
 *  earlier period is declared in a LATER return's amendment tables (9A
 *  invoices, 9C notes, 10 B2C-others). The main build folds the ones this
 *  period owes into `payload` BY DEFAULT — one file to upload — and says what it
 *  added here. `included: false` is the build the CA asked for without them.
 *
 *  EVERY FIELD IS OPTIONAL BESIDE `included` and the whole block may be ABSENT:
 *  a frontend redeployed ahead of the backend gets no block at all, and ABSENT
 *  is "this server did not say", never "nothing was added". Nothing here
 *  decides which table a correction goes in or whether its window is open —
 *  those are the server's. */
export interface GSTR1AmendmentsBlock {
  included: boolean;
  /** The GSTN section keys that now carry a correction (b2ba, cdnra, ...). */
  sections?: string[];
  counts?: {
    amendments?: number;
    needs_decision?: number;
    carry_forward?: number;
    already_declared?: number;
    expired_periods?: number;
    source_periods?: number;
  };
  /** Earlier filed periods the added corrections belong to. */
  source_periods?: string[];
  /** Corrections a LATER filed return already declared — NOT repeated here. */
  already_declared?: Array<{
    section: string; table: string; from_period: string;
    declared_in: string; original_ref: string;
  }>;
}

/** Raw shape of POST /api/gst/gstr1/from-books. */
interface FromBooksGSTR1 {
  period: string;
  gstin: string;
  payload: Record<string, unknown>;
  summary: GSTR1BuildResult["summary"];
  invoice_count: number;
  taxable_total_paise: number;
  tax_total_paise: number;
  reconciliation: GLReconciliation;
  validation_errors: ValidationError[];
  validation_warnings: ValidationError[];
  payload_gaps: PayloadGap[];
  /** See `Table13Coverage`. Absent from an older server. */
  table_13_coverage?: Table13Coverage | null;
  /** See `GSTR1AmendmentsBlock`. Absent from an older server. */
  amendments?: GSTR1AmendmentsBlock;
  /** The resolved window — a QUARTER for a QRMP registration, keyed on its
   *  first month. `gstr1_from_books` has sent this since GST-11 and nothing
   *  read it. */
  period_window?: ReturnPeriodWindow;
}

/** Raw shape of POST /api/gst/gstr3b/from-books. */
/** §50 interest and the §47 refusal for one period (GST-21). `available: false`
 *  where no filing date was given — a return being prepared has none, and using
 *  today would give the figure a value that changes every day it is not filed. */
export interface LateFilingBlock {
  available: boolean;
  reason?: string;
  due_date?: string;
  days_late?: number;
  interest_total_paise?: number;
  interest_by_head?: { head: string; base_paise: number; days: number; interest_paise: number }[];
  late_fee?: { refused?: boolean; reason?: string; fee_paise?: number };
  caveats?: string[];
}

/** A row this GSTR-3B files as NIL because nothing here can derive it. A nil
 *  meaning "this client had none" and a nil meaning "we cannot see it" are
 *  identical on a filed return, and these are the second kind. */
export interface UndeclarableRow {
  row: string;
  label: string;
  reason: string;
}

/** GST-07 — the GSTR-3B build tied out against the GSTR-1 that was FILED.
 *
 *  From the July 2025 tax period the portal fills Table 3.1 from the period's
 *  GSTR-1 and locks it, so a difference between this build and that return is
 *  one the CA cannot type away. `domain/gst/gstr1_3b_tie_out.py` decides every
 *  figure and sentence here; this carries shapes only. `not_filed` is NOT a
 *  zero — there is nothing to compare against yet — and so carries no rows. */
export interface Gstr1TieOutFigure {
  gstr1_filed: number;
  books_3b: number;
  /** books minus filed, signed paise. Positive: the build declares MORE. */
  difference: number;
}
export interface Gstr1TieOutRow {
  code: string;
  label: string;
  figures: Record<string, Gstr1TieOutFigure>;
  state: "matched" | "differs";
}
export interface Gstr1TieOutDocuments {
  count: number;
  truncated: boolean;
  documents: { doc_no?: string; kind?: string; declare_in?: string;
               delta?: Record<string, number>; [k: string]: unknown }[];
}
export interface Gstr1TieOutCause {
  kind: string;
  label: string;
  figures_paise?: Record<string, number>;
  consequence?: string;
  missing_from_return?: Gstr1TieOutDocuments;
  missing_from_books?: Gstr1TieOutDocuments;
  amount_changed?: Gstr1TieOutDocuments;
  reclassified?: Gstr1TieOutDocuments;
  b2cs_changed?: Gstr1TieOutDocuments;
  documents_the_gstr1_could_not_carry?: { kind?: string; reference_no?: string; reason?: string }[];
}
export interface Gstr1TieOutBlock {
  status: "ok" | "not_filed" | "payload_missing" | "unavailable";
  period: string;
  gstin: string;
  message?: string;
  draft_exists?: boolean;
  tied?: boolean;
  filed_at?: string | null;
  /** The date the CA stated the return was filed (ISO), null when no filing row states one. */
  filed_on?: string | null;
  arn?: string | null;
  portal_locks_outward_tables?: boolean;
  gstr3b_filed?: boolean | null;
  rows?: Gstr1TieOutRow[];
  causes?: Gstr1TieOutCause[];
  route?: string[];
  gaps?: string[];
  held_out?: Record<string, number>;
  verified?: boolean;
}

/** What the bank lines a CA marked as carrying GST put on this return (BANK-24). */
export interface BankLineTotals {
  itc_paise?: number;
  output_tax_paise?: number;
  inward_line_count?: number;
  outward_line_count?: number;
}

interface FromBooksGSTR3B {
  period: string;
  gstin: string;
  payload: Record<string, unknown>;
  working: GSTR3BWorking;
  reconciliation: GLReconciliation;
  validation_errors: ValidationError[];
  validation_warnings: ValidationError[];
  late_filing?: LateFilingBlock;
  undeclarable_rows?: UndeclarableRow[];
  bank_line_caveats?: string[];
  registration_caveat?: string | null;
  gstr1_tie_out?: Gstr1TieOutBlock | null;
  period_window?: ReturnPeriodWindow;
  months_without_gstr2b?: string[];
  credit_ledger?: CreditLedgerBlock;
}

export interface ClassifyResult {
  results: Record<string, GSTInvoiceCategory>;
  counts: Record<string, number>;
  total: number;
}

// ── Period helpers ─────────────────────────────────────────────────────────

/** Convert YYYY-MM to GSTN period MMYYYY. */
export function toPeriod(yearMonth: string): string {
  const [yyyy, mm] = yearMonth.split("-");
  return `${mm}${yyyy}`;
}

/** Convert GSTN period MMYYYY to YYYY-MM. */
export function fromPeriod(period: string): string {
  const mm = period.slice(0, 2);
  const yyyy = period.slice(2);
  return `${yyyy}-${mm}`;
}

/** Get the last day of a month for date range queries. */
// lastDayOfMonth() lived here — it built the date range for the deleted
// transaction fetchers. The from-books endpoints derive the period bounds
// server-side (_period_bounds in services/gst_return_service.py), so the
// browser no longer needs to know how long a month is.

// ── Data Fetchers ──────────────────────────────────────────────────────────

/** Fetch all posted sales and credit/debit note transactions for a period. */
// fetchSalesTransactions / fetchPurchaseTransactions lived here. Both read
// `transactions`, dropped by migration 139. The from-books endpoints select the
// same supplies server-side from the live invoice/bill/note tables, so there is
// nothing for a replacement to do here.

// fetchGSTR2ARecords lived here, and it is GONE rather than paged.
//
// It read `gstr2a_records` for one client and one return period with NO PAGING,
// and a month's GSTR-2B for an active client routinely holds more than
// PostgREST's ~1000-row cap — a distributor with 1,500 purchase invoices in a
// month is ordinary. Truncating the 2B side of a reconciliation is not a
// display bug: an invoice the supplier DID file reads as "missing in 2B", so
// §16(2)(aa) withholds credit the client is entitled to, and Rule 36(4) is
// applied against a population that is short by an unknown amount.
//
// It had ZERO CALLERS. The reconciliation moved into `apps/api`
// (`gst_2b_reconciliation_service`, which reads the purchase register itself)
// and this was left behind — the shape this codebase keeps naming, an exported
// function nothing reads, which the next person has to check before trusting.
// Paging it would have preserved a trap in better condition; the reconciliation
// must not be driven from the browser at all, which is what
// `scripts/the-2b-reconciliation-reads-the-books.test.ts` exists to hold.
//
// The `GSTR2ARecord` interface above is now unreferenced and is KEPT: a type
// carries no behaviour and no read, and it is an accurate description of the
// table's shape for anyone rendering those rows. The trap was the function.
// fetchTransactionLines lived here. It read `transaction_lines`, dropped by the
// same migration 139; GSTR-1 line detail now comes from the from-books payload.

/** Get client GSTIN from clients table. */
export async function getClientGSTIN(clientId: string): Promise<string> {
  const sb = getSupabaseClient();
  const { data, error } = await sb
    .from("clients")
    .select("gstin")
    .eq("id", clientId)
    .single();

  if (error || !data?.gstin) {
    throw new Error(`Client GSTIN not found for client ${clientId}`);
  }
  return data.gstin as string;
}

// ── API Calls ──────────────────────────────────────────────────────────────

async function apiPost<T>(path: string, body: unknown): Promise<T> {
  // Every /api/gst route is guarded by rbac("gst", "compute"), so an
  // unauthenticated POST is a 401 — which this helper omitted entirely. Alongside
  // the dropped `transactions` table that made this path doubly non-functional.
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  const res = await fetchBounded(`${API_BASE}${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(session?.access_token ? { Authorization: `Bearer ${session.access_token}` } : {}),
    },
    body: JSON.stringify(body),
  }, "write");
  return gstAnswer<T>(res, "write");
}

async function apiGet<T>(path: string): Promise<T> {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  const res = await fetchBounded(`${API_BASE}${path}`, {
    headers: session?.access_token
      ? { Authorization: `Bearer ${session.access_token}` }
      : {},
  }, "read");
  return gstAnswer<T>(res, "read");
}

/** The answer of a GST call, or the server's own sentence as the Error. A refusal was thrown as the JSON of its `detail` (a sentence inside quotation marks, a validation list as
 *  brackets) and a status line stood in for a body that was not JSON (POST-A-382's class); `errorMessage` is the one reader of a failed status, and a page that is not the product's
 *  answer is said by `jsonPlain` and never in the browser's words (POST-A-406). */
async function gstAnswer<T>(res: Response, doing: Doing): Promise<T> {
  if (!res.ok) throw new Error(await errorMessage(res));
  const json = await jsonPlain<{ success?: boolean; error?: string | null; data?: T } | null>(res, doing);
  if (!json?.success) throw new Error(json?.error ?? "The server did not accept the request.");
  return json.data as T;
}

/** Classify transactions and persist gst_invoice_category back to Supabase. */
// classifyAndPersistTransactions lived here. It POSTed to /api/gst/classify and
// wrote the answer back to `transactions` — a table migration 139 dropped. The
// from-books builder classifies each supply as it reads it (domain/gst/
// classifier.py), so nothing needs to be persisted client-side first.

// ── GSTR-3B ────────────────────────────────────────────────────────────────

/** One overdue bill from GET /api/gst/itc/rule37. */
export interface Rule37Bill {
  bill_id: string;
  bill_no: string | null;
  bill_date: string | null;
  vendor_id: string | null;
  status: string;
  total_paise: number;
  paid_paise: number;
  unpaid_paise: number;
  days_outstanding: number;
  payment_due_by: string;
  /** MMYYYY. Rule 37(1): the period AFTER the one the 180 days expired in. */
  reverse_in_period: string;
  reversal: { igst_paise: number; cgst_paise: number; sgst_paise: number; total_paise: number };
  /** What being late COSTS. Rule 37(1) requires the credit back "along with
   *  interest payable thereon under section 50", and the report used to stop
   *  at the tax (GST-28). TWO figures, because Notification 19/2022-CT
   *  substituted Rule 37 and its sub-rule (3) — which stated the clock — did
   *  not survive: `from_availment` is the omitted rule's reading and
   *  `from_expiry` the one the substituted rule leaves open. Same base, same
   *  §50(1) rate; only the window differs. */
  interest: { from_availment: Rule37Interest; from_expiry: Rule37Interest };
}

export interface Rule37Interest {
  section: string;
  base_paise: number;
  rate_bps: number;
  days: number;
  interest_paise: number;
  basis: string;
  caveats: string[];
}

export interface Rule37Report {
  as_of: string;
  rule: string;
  bills: Rule37Bill[];
  bill_count: number;
  totals: { igst_paise: number; cgst_paise: number; sgst_paise: number; total_paise: number };
  interest_totals: { from_availment_paise: number; from_expiry_paise: number };
  /** The sentence naming the substitution that removed the clock. */
  interest_caveats: string[];
  ca_review_required: true;
}

/** Bills 180 days unpaid as at `asOf`, and the credit Rule 37 reverses.
 *
 *  `asOf` is the period END, not today: the CA is asking "what does THIS return
 *  have to carry", and a bill that crosses 180 days next week belongs in next
 *  month's answer, not this one.
 *
 *  # CA REVIEW REQUIRED — this reports; it posts no journal and files nothing.
 */
export async function fetchRule37Report(
  clientId: string,
  asOf: string,          // YYYY-MM-DD
): Promise<Rule37Report> {
  // /api/gst-workspace, not /api/gst — routers/gst_workspace.py carries its own
  // prefix. test_gst_api_paths_exist.py checks this against the live app.
  return apiGet<Rule37Report>(
    `/api/gst-workspace/itc/rule37?client_id=${encodeURIComponent(clientId)}` +
    `&as_of=${encodeURIComponent(asOf)}`,
  );
}


/** One supplier's credit at risk under CGST Rule 37A, for one financial year. */
export interface Rule37ASupplier {
  vendor_id: string | null;
  vendor_name: string;
  vendor_gstin: string | null;
  bill_count: number;
  igst_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  cess_paise: number;
  total_paise: number;
  /** ALWAYS null. Whether the supplier furnished their GSTR-3B is the one fact
   *  this product cannot hold — GSTR-2B is generated FROM filed GSTR-1s and
   *  carries no 3B status at all. The server never guesses it and the screen
   *  must not fill it in. */
  supplier_filed_gstr3b: null;
}

export interface Rule37AReport {
  financial_year: string;
  as_of: string;
  rule: string;
  /** 30 September following the end of the availment FY — the SUPPLIER's own
   *  deadline to file the GSTR-3B. */
  supplier_deadline: string;
  /** 30 November following it — the RECIPIENT's deadline to reverse. */
  recipient_deadline: string;
  supplier_deadline_passed: boolean;
  recipient_deadline_passed: boolean;
  suppliers: Rule37ASupplier[];
  totals: {
    igst_paise: number; cgst_paise: number; sgst_paise: number;
    cess_paise: number; total_paise: number;
    supplier_count: number; bill_count: number;
  };
  gaps: string[];
  caveats: string[];
  source: string;
  ca_review_required: true;
}

/** The credit that rests on a supplier having filed their GSTR-3B.
 *
 *  CGST Rule 37A (Notification 26/2022-CT). NOT Rule 37, which is about what
 *  the RECIPIENT did — the supplier went unpaid for 180 days. They share a
 *  reason code and a box on Table 4(B)(2) and nothing else.
 *
 *  `financialYear` is the year the credit was AVAILED in, because both
 *  deadlines hang off the end of that year and not off any month.
 *
 *  # CA REVIEW REQUIRED — this reports; it posts no journal and files nothing.
 */
export async function fetchRule37AReport(
  clientId: string,
  financialYear: string,   // "2025-26"
): Promise<Rule37AReport> {
  return apiGet<Rule37AReport>(
    `/api/gst-workspace/itc/rule37a?client_id=${encodeURIComponent(clientId)}` +
    `&financial_year=${encodeURIComponent(financialYear)}`,
  );
}


/** One asset in the Rule 43 working, included or not, and why. */
export interface Rule43Asset {
  asset_id: string;
  asset_name: string;
  use: "common" | "exclusively_exempt" | "exclusively_taxable" | null;
  /** Which of the sixty instalments this period is — null where it takes none. */
  period_index: number | null;
  included: boolean;
  reason: string;
  credit_paise: { igst: number; cgst: number; sgst: number };
}

export interface Rule43Working {
  period: string;
  /** Te — added to output tax liability, per head (Rule 43(2)). */
  te_paise: { igst: number; cgst: number; sgst: number };
  te_total_paise: number;
  /** Σ A over participating commons, UNDIVIDED, so the arithmetic is checkable. */
  common_credit_paise: { igst: number; cgst: number; sgst: number };
  exempt_turnover_paise: number | null;
  total_turnover_paise: number | null;
  useful_life_months: number;
  assets: Rule43Asset[];
  /** One sentence per asset the CA has to go and classify. */
  gaps: string[];
  caveats: string[];
  refused: boolean;
  refusal: string;
  turnover_source: string;
  turnover_breakdown: {
    taxable_paise: number; zero_rated_paise: number;
    nil_exempt_paise: number; non_gst_paise: number;
  } | null;
  how_to_declare: string;
  ca_review_required: true;
}

/** The Rule 43 capital-goods apportionment for one tax period.
 *
 *  CGST Rule 43: one-sixtieth of the credit on each COMMON capital good,
 *  apportioned by exempt turnover, added back to output tax — every month for
 *  five years. E and F are read off the same posted documents that build this
 *  return's Table 3.1, so the working and the return cannot disagree.
 *
 *  # CA REVIEW REQUIRED — this reports; it posts no journal and files nothing.
 */
export async function fetchRule43Working(
  clientId: string,
  period: string,        // MMYYYY
): Promise<Rule43Working> {
  return apiGet<Rule43Working>(
    `/api/gst-workspace/itc/rule-43?client_id=${encodeURIComponent(clientId)}` +
    `&period=${encodeURIComponent(period)}`,
  );
}


/**
 * Compute GSTR-3B for a client and period.
 * Fetches data from Supabase, computes via API, stores result.
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
 */
export async function computeGSTR3B(
  clientId: string,
  yearMonth: string,  // YYYY-MM
  /** WHICH REGISTRATION (GST-17). Sent when the CA chose one; omitted for a
   *  client with one registration, which the server answers with the primary.
   *  The server refuses a GSTIN the client does not hold — it is never
   *  defaulted to the primary. */
  gstin?: string,
): Promise<GSTR3BComputeResult> {
  const period = toPeriod(yearMonth);
  const result = await apiPost<FromBooksGSTR3B>("/api/gst/gstr3b/from-books", {
    client_id: clientId,
    period,
    ...(gstin ? { gstin } : {}),
  });

  // Carried, not assumed empty. This said "the from-books endpoint reports no
  // validation_warnings", which described the endpoint rather than the rules:
  // validate_gstr3b existed and ran only from POST /gst/gstr3b/compute, the
  // path that takes invoices from the CALLER and that no screen uses. Its one
  // substantive rule — ITC more than three times the output tax — now runs on
  // the books, and a warning is a thing the CA should see before filing.
  const shaped: GSTR3BComputeResult = {
    payload: result.payload,
    working: result.working,
    validation_warnings: result.validation_warnings ?? [],
    period: result.period,
    gstin: result.gstin,
    ca_review_required: true,
    // CARRIED, not dropped (GST-22) — see the note on the interface.
    late_filing: result.late_filing,
    undeclarable_rows: result.undeclarable_rows,
    bank_line_caveats: result.bank_line_caveats,
    registration_caveat: result.registration_caveat ?? null,
    gstr1_tie_out: result.gstr1_tie_out ?? null,
    reconciliation: result.reconciliation,
    period_window: result.period_window,
    months_without_gstr2b: result.months_without_gstr2b,
    credit_ledger: result.credit_ledger,
  };

  // `result.period`, NEVER the month that was asked for (GST-11). A QRMP
  // registration's return is keyed on its QUARTER's first month, so saving
  // under the requested month would open a second row for one quarter —
  // migration 390 keys `gstr3b_returns` on (client_id, period, gstin) — and
  // the `filings` row the period lock reads would then name a period no
  // stored return matches.
  await saveGSTR3BReturn(clientId, result.period, result.gstin, shaped);
  return shaped;
}

export async function saveGSTR3BReturn(
  clientId: string,
  period: string,
  gstin: string,
  result: GSTR3BComputeResult,
): Promise<void> {
  const sb = getSupabaseClient();
  const firmId = await getFirmId();
  const w = result.working;
  const ledger = wholeCreditLedger(result.credit_ledger);
  // Same normalisation the backend's `_existing_return` applies before
  // matching (routers/gst_workspace.py) — the unique index below is a raw
  // string compare, so a case mismatch would open a second row instead of
  // revising the first.
  const gstinKey = (gstin || "").trim().toUpperCase();

  // Migration 390 (GST-20) narrowed the unique key from a plain
  // `UNIQUE (client_id, period)` to an EXPRESSION index —
  // `(client_id, period, COALESCE(gstin, ''))` — so a client with more than
  // one GST registration can hold a return per registration for one month.
  // `.upsert(..., { onConflict })` asks PostgREST to emit
  // `ON CONFLICT (col, col, ...)` over the RAW column names it is given, and
  // Postgres's conflict-target inference requires that clause to name an
  // index verbatim; no index exists on the bare columns
  // (client_id, period, gstin), only on the COALESCE expression. So
  // `onConflict: "client_id,period,gstin"` 400s with 42P10 exactly as
  // `onConflict: "client_id,period"` did — there is no column-list value that
  // resolves against an expression index. This looks the existing return up
  // itself — the same shape `routers/gst_workspace._existing_return` uses
  // server-side — and then conflicts on the PRIMARY KEY, which is a real
  // constraint on a raw column. `gstin` is always a real, non-empty
  // registration string by the time this is called — the backend's
  // from-books resolver refuses to answer otherwise — so matching on it
  // directly agrees with COALESCE(gstin, '') for every row this path can
  // produce (confirmed against production: zero `gstr3b_returns` rows
  // currently hold a NULL gstin).
  const { data: existing, error: findError } = await sb
    .from("gstr3b_returns")
    .select("id, status")
    .eq("firm_id", firmId)
    .eq("client_id", clientId)
    .eq("period", period)
    .eq("gstin", gstinKey)
    .maybeSingle();
  if (findError) throw new Error(`Failed to save GSTR-3B: ${findError.message}`);

  // A FILED RETURN IS NOT REBUILT (POST-A-224). Every Compute click lands here,
  // and the upsert below writes `status: "draft"` over whatever the row held,
  // so a return the CA had filed on the portal came back as an unfiled draft
  // with a CA Approve button — its ARN, filing date and approver still on the
  // row, the `filings` row (the period lock) still in place, and the stored
  // figures no longer the ones that were filed. The server's own save refuses it
  // (CGST §39: a filed return cannot be revised; a correction is declared in a
  // later period) and so does its recompute, in these words.
  if (existing?.status === "submitted") {
    throw new Error(
      `GSTR-3B for ${fromPeriod(period)} has already been filed and cannot be changed. ` +
      "Corrections are declared as an amendment in a later return.");
  }

  // ONE write with the payload written out inline, not a named object passed
  // to an insert-or-update pair: tests/test_frontend_columns_exist_pg.py can
  // only check the columns of a literal payload against the schema, and a
  // named one would take these ~30 columns out of that check while the
  // browser went on writing every one of them.
  const { error } = await sb.from("gstr3b_returns").upsert({
    ...(existing ? { id: existing.id } : {}),
    firm_id: firmId,
    client_id: clientId,
    period,
    // Use string (gstin) not from clients table to avoid stale data. This
    // was missing entirely — the field never reached the row, so every
    // GSTR-3B saved by this path stored `gstin` as NULL and a client with
    // more than one GST registration (GST-20, migration 390) could never
    // hold more than one month's 3B between them via this screen.
    gstin: gstinKey,
    outward_taxable_igst_paise: w.outward.taxable_igst_paise,
    outward_taxable_cgst_paise: w.outward.taxable_cgst_paise,
    outward_taxable_sgst_paise: w.outward.taxable_sgst_paise,
    outward_zero_rated_paise: w.outward.zero_rated_paise,
    outward_nil_exempt_paise: w.outward.nil_exempt_paise,
    // Table 4(C) — the credit the return actually claims, after 4(B).
    itc_igst_paise: w.itc.net_igst_paise,
    itc_cgst_paise: w.itc.net_cgst_paise,
    itc_sgst_paise: w.itc.net_sgst_paise,
    // The purchase register, before Section 17(5) and before any reversal.
    itc_book_igst_paise: w.itc.igst_paise,
    itc_book_cgst_paise: w.itc.cgst_paise,
    itc_book_sgst_paise: w.itc.sgst_paise,
    // itc_2a_* are deliberately NOT written. The from-books path does no
    // GSTR-2A comparison — that is the 2A/2B reconciliation screen's job — so
    // these three read as whatever they last held. Writing 0 would assert that
    // no supplier filed anything against this client for the period, which is
    // a different and much worse claim than "not computed here". They default
    // to 0 NOT NULL on a first insert (migration 036), which is the same
    // not-computed state the columns have always carried on this path.
    net_igst_paise: w.net_payable.igst_paise,
    net_cgst_paise: w.net_payable.cgst_paise,
    net_sgst_paise: w.net_payable.sgst_paise,
    // Migration 339. The three above are the Table 6 SET-OFF residual; these
    // two are what the CA actually pays. §49(4) allows the credit ledger to
    // pay only "output tax" and §2(82) excludes "tax payable by him on reverse
    // charge basis" from that, so Table 3.1(d) is always cash and always on
    // top. Stored beside the residual rather than instead of it: a reader has
    // to be able to tell a return carrying reverse charge from one where the
    // credit simply ran out.
    rcm_cash_paise: w.net_payable.rcm_cash_paise,
    cash_payable_paise: w.net_payable.challan_total_paise,
    // gst-06 — the electronic credit ledger this return opened with and left,
    // per head, stored so the NEXT return's opening is this one's closing
    // (`credit_closing_as_of` is the exact key it looks the chain up by).
    // Written out key by key for the reason the payload above is: a literal
    // payload is the only kind tests/test_frontend_columns_exist_pg can check.
    // `undefined` drops the key, so a backend that sent no block leaves
    // whatever the row already records — never a stored zero. Every figure is
    // the server's; nothing is computed here.
    credit_opening_igst_paise: ledger?.opening?.balance?.igst_paise,
    credit_opening_cgst_paise: ledger?.opening?.balance?.cgst_paise,
    credit_opening_sgst_paise: ledger?.opening?.balance?.sgst_paise,
    credit_opening_cess_paise: ledger?.opening?.balance?.cess_paise,
    credit_closing_igst_paise: ledger?.closing?.igst_paise,
    credit_closing_cgst_paise: ledger?.closing?.cgst_paise,
    credit_closing_sgst_paise: ledger?.closing?.sgst_paise,
    credit_closing_cess_paise: ledger?.closing?.cess_paise,
    credit_closing_as_of: ledger?.closing_as_of,
    credit_opening_source: ledger?.opening?.source,
    payload_json: result.payload,
    validation_errors: result.validation_warnings,
    status: "draft",
    // Rebuilding changes what the return says, so an approval of the earlier
    // figures no longer applies to it — the same thing the server's recompute
    // does (routers/gst_workspace.py), and not leaving an approver on a draft.
    ca_approved_by: null,
    ca_approved_at: null,
    updated_at: new Date().toISOString(),
  }, { onConflict: "id" });
  if (error) {
    // Migration 491: a return that has been APPROVED changes only in the hands of someone who may approve GST
    // returns, so an Executive's rebuild of one is refused by row security. Say so, not "violates a policy".
    if (existing?.status === "ca_approved" && /row-level security/i.test(error.message)) {
      throw new Error(
        `GSTR-3B for ${fromPeriod(period)} has been approved, so only someone who may approve GST returns can rebuild it.`);
    }
    throw new Error(`Failed to save GSTR-3B: ${error.message}`);
  }
}

/**
 * CA approves GSTR-3B.
 *
 * THROUGH THE API, NOT THE TABLE (POST-A-223). This used to be a PostgREST
 * `.update()` that set `ca_approved_by` to the id the BROWSER supplied, which meant:
 *
 *     * rbac() never ran. The route requires Manager and above to approve
 *       (`can(role, "gst", "approve")`); the table's policy asks only
 *       `gst:compute` (Executive), and a row policy cannot tell an approval
 *       from any other UPDATE of the row, so an Executive approved a return.
 *     * the approver was whatever id the page passed. The page passed the id
 *       from `auth.getUser()`, which is the Supabase AUTH id, while
 *       `ca_approved_by` is a foreign key to public.users(id), the INTERNAL
 *       id; the repository's own guard records that the two are not equal in
 *       production. The server derives the approver from the signed-in user.
 *     * the server's own refusals never ran: the explicit ca_approved
 *       confirmation, and the books-have-moved refusal that stops a CA approving
 *       figures that no longer match the ledger.
 *     * no audit event was written.
 *
 * The (client, period, registration) -> return id lookup is a READ and stays on
 * PostgREST; it is the WRITE that moved.
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: approval is the CA's own
 * confirmation click reaching the server, and it submits nothing to the portal.
 */
export async function approveGSTR3B(
  clientId: string,
  period: string,
  /** Which registration's return (GST-17). Migration 390 keyed this table on
   *  (client, period, gstin), so without it a client holding two registrations
   *  would have no way to say which return is being approved. */
  gstin?: string,
): Promise<void> {
  const existing = await getGSTR3BReturn(clientId, period, gstin);
  const returnId = (existing as { id?: string } | null)?.id;
  if (!returnId) {
    throw new Error(
      `No GSTR-3B has been computed for ${fromPeriod(period)} — compute it before approving.`);
  }
  const res = await api.gstWorkspace.setGstr3bStatus(returnId, {
    status: "ca_approved",
    ca_approved: true,
  });
  // A refusal is an error status since POST-A-033, which the shared client throws with the server's sentence; `success` is still
  // read, because an unchecked call once reported "approved" for a request the server had declined.
  if (!res.success) throw new Error(res.error ?? "Failed to approve GSTR-3B");
}

// ── GSTR-1 ─────────────────────────────────────────────────────────────────

/** One live IRN record the period's GSTR-1 does not declare, or whose number or date is not its invoice's (POST-A-066). */
export interface IrnReturnRow {
  record_id: string;
  irn: string | null;
  sales_invoice_id: string | null;
  record_number: string | null;
  record_date: string | null;
  linked?: boolean;
  reason?: "invoice_deleted" | "invoice_cancelled" | "invoice_not_issued" | "carried_over" | "other_period"
    | "declared_elsewhere" | "not_declared" | "no_invoice";
  invoice_number?: string | null;
  invoice_date?: string | null;
  sentence: string;
}

/** The period's live IRN records against the GSTR-1 the books build for it (`GET /api/gst/gstr1/irn-check`). Every sentence and
 *  every count is the server's. */
export interface IrnReturnCheck {
  period: string;
  from: string;
  to: string;
  gstin: string;
  live_irns_compared: number;
  declared_invoices: number;
  not_declared: IrnReturnRow[];
  differs: IrnReturnRow[];
  duplicates: { record_ids: string[]; invoice_number: string | null; sentence: string }[];
  converse: string;
  not_compared: string;
}

export async function checkGSTR1Irns(clientId: string, yearMonth: string, gstin?: string): Promise<IrnReturnCheck> {
  const q = new URLSearchParams({ client_id: clientId, period: toPeriod(yearMonth), ...(gstin ? { gstin } : {}) });
  return apiGet<IrnReturnCheck>(`/api/gst/gstr1/irn-check?${q.toString()}`);
}

/**
 * Build GSTR-1 for a client and period.
 * Classifies invoices, builds payload, stores result.
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
 */
export async function buildGSTR1(
  clientId: string,
  yearMonth: string,
  options: { includeAmendments?: boolean; gstin?: string } = {},
): Promise<GSTR1BuildResult> {
  const period = toPeriod(yearMonth);
  // NO `aggregate_turnover_paise` (GST-17). It used to send 0, which is a REAL
  // turnover meaning "below every threshold", so Table 12's HSN digit
  // requirement read as optional for every client and nothing was ever
  // reported. Omitting it lets the server resolve the figure the CA recorded
  // on the client's GST → Registrations tab for the PRECEDING financial year —
  // which is what Notification 78/2020-Central Tax reads on — and NAME the gap
  // where nobody has recorded one.
  //
  // THE AMENDMENTS THIS PERIOD OWES ARE IN THE BUILD BY DEFAULT (gst-33), so the
  // one file this screen produces is the one to upload — the server decides
  // that, and only the OPT-OUT is sent. Sending `true` would freeze today's
  // default into every caller; omitting it leaves the server's own.
  const result = await apiPost<FromBooksGSTR1>("/api/gst/gstr1/from-books", {
    client_id: clientId,
    period,
    ...(options.includeAmendments === false ? { include_amendments: false } : {}),
    // WHICH REGISTRATION (GST-17) — see computeGSTR3B.
    ...(options.gstin ? { gstin: options.gstin } : {}),
  });

  const shaped: GSTR1BuildResult = {
    payload: result.payload,
    summary: result.summary,
    invoice_count: result.invoice_count,
    // Paise straight through — NOT divided by 100 here. Converting to rupees in
    // the browser is exactly the float rounding CLAUDE.md forbids, and the
    // callers now format paise (see the `r()` helper in the GSTR-1 page).
    taxable_total_paise: result.taxable_total_paise,
    tax_total_paise: result.tax_total_paise,
    reconciliation: result.reconciliation,
    // Carried, not discarded. This was `validation_warnings: []` — a literal
    // empty array — because the endpoint returned nothing to carry. It does
    // now.
    validation_errors: result.validation_errors ?? [],
    validation_warnings: result.validation_warnings ?? [],
    payload_gaps: result.payload_gaps ?? [],
    // CARRIED (POST-A-415): a key dropped here is a sentence the screen cannot
    // show, and an absent block must stay absent rather than become "nothing".
    table_13_coverage: result.table_13_coverage,
    // CARRIED (gst-33): a key dropped here is a count the screen cannot show,
    // and an absent block must stay absent rather than become "0 added".
    amendments: result.amendments,
    // CARRIED, for GST-22's reason on the 3B side: a key dropped here is a
    // panel the firm-level screen cannot render, and nothing says why.
    period_window: result.period_window,
    gstin: result.gstin,
    ca_review_required: true,
  };

  // The SERVER's key — see computeGSTR3B. A quarter is stored under its first
  // month whichever of its three months was asked for.
  await saveGSTR1Return(clientId, result.period, result.gstin, shaped);
  return shaped;
}

export async function saveGSTR1Return(
  clientId: string,
  period: string,
  gstin: string,
  result: GSTR1BuildResult,
): Promise<void> {
  const sb = getSupabaseClient();
  const firmId = await getFirmId();
  // Same normalisation the backend's `_existing_return` applies before
  // matching (routers/gst_workspace.py) — the unique index below is a raw
  // string compare, so a case mismatch would open a second row instead of
  // revising the first.
  const gstinKey = (gstin || "").trim().toUpperCase();

  // ONE PREDICATE, used for both the status and its timestamp, so they cannot
  // disagree about the same return.
  //
  // "validated" is a claim that the checks RAN AND PASSED. It used to be
  // unconditional, under a comment saying a result in hand is a validated one
  // — true while the validator was unreachable from this path, false the
  // moment it was wired in. A gap counts the same as an error: a return that
  // leaves a document out is not one whose checks passed, and the CA has to
  // act on it before filing (record the recipient's GSTIN, or fold the note
  // into Table 7).
  const readyToFile =
    result.validation_errors.length === 0 && result.payload_gaps.length === 0;

  // Same 42P10 cause and fix as saveGSTR3BReturn above — migration 390's
  // unique index is the expression `(client_id, period, COALESCE(gstin, ''))`,
  // which `.upsert({ onConflict })` cannot target by column list. Look the
  // existing return up, then conflict on the primary key; the payload stays
  // inline for the same schema-guard reason given there.
  const { data: existing, error: findError } = await sb
    .from("gstr1_returns")
    .select("id, status")
    .eq("firm_id", firmId)
    .eq("client_id", clientId)
    .eq("period", period)
    .eq("gstin", gstinKey)
    .maybeSingle();
  if (findError) throw new Error(`Failed to save GSTR-1: ${findError.message}`);

  // A FILED RETURN IS NOT REBUILT (POST-A-224) — see saveGSTR3BReturn. The upsert
  // below writes `validated` or `draft` over whatever the row held, and the
  // server's save refuses a submitted GSTR-1 in these words (CGST §37).
  if (existing?.status === "submitted") {
    throw new Error(
      `GSTR-1 for ${fromPeriod(period)} has already been filed and cannot be changed. ` +
      "Corrections are declared as an amendment in a later return.");
  }

  const { error } = await sb.from("gstr1_returns").upsert({
    ...(existing ? { id: existing.id } : {}),
    firm_id: firmId,
    client_id: clientId,
    period,
    gstin: gstinKey,
    payload_json: result.payload,
    summary_json: result.summary,
    validation_errors: [...result.validation_errors, ...result.validation_warnings],
    // "validated" means the checks RAN AND PASSED, which is a different claim
    // from "the builder did not raise". It used to be unconditional, under a
    // comment saying a result in hand is a validated one — true while the
    // validator was unreachable from this path and false the moment it was
    // wired in. A return carrying an error the portal will reject is a draft.
    status: readyToFile ? "validated" : "draft",
    validated_at: readyToFile ? new Date().toISOString() : null,
    // A rebuild voids an earlier approval — see saveGSTR3BReturn.
    ca_approved_by: null,
    ca_approved_at: null,
    updated_at: new Date().toISOString(),
  }, { onConflict: "id" });
  if (error) {
    // See saveGSTR3BReturn: migration 491.
    if (existing?.status === "ca_approved" && /row-level security/i.test(error.message)) {
      throw new Error(
        `GSTR-1 for ${fromPeriod(period)} has been approved, so only someone who may approve GST returns can rebuild it.`);
    }
    throw new Error(`Failed to save GSTR-1: ${error.message}`);
  }
}

/** CA approves GSTR-1. Through the API for the reasons given on approveGSTR3B. */
export async function approveGSTR1(
  clientId: string,
  period: string,
  /** Which registration's return (GST-17) — see approveGSTR3B. */
  gstin?: string,
): Promise<void> {
  const existing = await getGSTR1Return(clientId, period, gstin);
  const returnId = (existing as { id?: string } | null)?.id;
  if (!returnId) {
    throw new Error(
      `No GSTR-1 has been built for ${fromPeriod(period)} — build it before approving.`);
  }
  // # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
  const res = await api.gstWorkspace.setGstr1Status(returnId, {
    status: "ca_approved",
    ca_approved: true,
  });
  if (!res.success) throw new Error(res.error ?? "Failed to approve GSTR-1");
}

// ── Return Fetchers ────────────────────────────────────────────────────────

export async function getGSTR3BReturn(clientId: string, period: string,
                                       /** GST-17: with two registrations there
                                        *  are two rows for one period, and
                                        *  `.maybeSingle()` on both is an ERROR,
                                        *  not "the first one". */
                                       gstin?: string) {
  const sb = getSupabaseClient();
  const firmId = await getFirmId();
  let q = sb
    .from("gstr3b_returns")
    .select("*")
    .eq("firm_id", firmId)
    .eq("client_id", clientId)
    .eq("period", period);
  if (gstin) q = q.eq("gstin", gstin.trim().toUpperCase());
  const { data, error } = await q.maybeSingle();

  if (error) throw new Error(error.message);
  return data;
}

export async function getGSTR1Return(clientId: string, period: string,
                                      /** GST-17 — see getGSTR3BReturn. */
                                      gstin?: string) {
  const sb = getSupabaseClient();
  const firmId = await getFirmId();
  let q = sb
    .from("gstr1_returns")
    .select("*")
    .eq("firm_id", firmId)
    .eq("client_id", clientId)
    .eq("period", period);
  if (gstin) q = q.eq("gstin", gstin.trim().toUpperCase());
  const { data, error } = await q.maybeSingle();

  if (error) throw new Error(error.message);
  return data;
}

/** List all GSTR-1 and GSTR-3B returns for a client. */
export async function getGSTReturns(clientId: string) {
  const sb = getSupabaseClient();
  const firmId = await getFirmId();

  const [gstr1, gstr3b] = await Promise.all([
    sb.from("gstr1_returns").select("id,period,status,ca_approved_at,arn,created_at")
      .eq("firm_id", firmId).eq("client_id", clientId).order("period", { ascending: false }),
    sb.from("gstr3b_returns").select("id,period,status,net_igst_paise,net_cgst_paise,net_sgst_paise,ca_approved_at,arn,created_at")
      .eq("firm_id", firmId).eq("client_id", clientId).order("period", { ascending: false }),
  ]);

  return {
    gstr1: gstr1.data ?? [],
    gstr3b: gstr3b.data ?? [],
  };
}

// ── Download helpers ────────────────────────────────────────────────────────

/**
 * Download GSTR-1 payload as a JSON file.
 * Only available for ca_approved returns.
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
 */
export function downloadGSTR1JSON(payload: Record<string, unknown>, period: string, gstin: string): void {
  const filename = `GSTR1_${gstin}_${period}.json`;
  const content = JSON.stringify(payload, null, 2);
  triggerDownload(content, filename, "application/json");
}

export function downloadGSTR3BJSON(payload: Record<string, unknown>, period: string, gstin: string): void {
  const filename = `GSTR3B_${gstin}_${period}.json`;
  const content = JSON.stringify(payload, null, 2);
  triggerDownload(content, filename, "application/json");
}

function triggerDownload(content: string, filename: string, mimeType: string): void {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

/**
 * Record that a return has been manually filed on the GST portal and capture the ARN.
 * Called after the CA uploads the JSON to gst.gov.in and receives the ARN.
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
 *
 * WHY THESE TWO GO THROUGH THE API AND NOT POSTGREST
 *     They used to write `status: "submitted"` straight into gstr3b_returns /
 *     gstr1_returns over PostgREST. That skipped the backend entirely, and the
 *     backend is where two things happen that nothing else does:
 *
 *       1. `record_filing` (services/gst_filing_record_service.py) writes the
 *          `public.filings` row. That table is the ONLY thing
 *          journal_period_lock_reason (migrations 266/267) reads to decide
 *          whether a filed return freezes the period behind it. With nothing
 *          writing it, the table stayed empty and the lock could never fire —
 *          a filed GSTR-3B left every journal entry in its period still
 *          editable, against CGST Act §37(3)/§39(9). Production showed exactly
 *          that: one gstr3b_returns row sitting at ca_approved, no ARN, and
 *          `filings` empty.
 *       2. `rbac()` runs. It does not run on a PostgREST call — the only check
 *          there is RLS — so any role that could open the screen could mark a
 *          return filed. The route requires Manager-or-above plus an explicit
 *          ca_approved, and it also records the approver, submitted_at and the
 *          ARN on the return row.
 *
 *     The (client, period) → return id lookup is a READ and stays on
 *     PostgREST; it is the WRITE that had to move.
 *
 * WHY `filedDate` IS A REQUIRED ARGUMENT (PRE-A-007)
 *     The date the return was filed on the PORTAL is what the period lock
 *     quotes and what the §37(3)/§39(9)/§16(4) correction window is measured
 *     from. These two used to send none, and the server stamped today, so a
 *     return filed on the 11th and recorded on the 14th was dated the 14th. The
 *     date is now a parameter with no default and no fallback in here: the
 *     caller passes what the CA typed, and a screen that cannot supply one does
 *     not compile. The server is still the authority and refuses a missing,
 *     malformed, future or pre-period date in its own words, which this
 *     surfaces through the `success` check below. Nothing here computes a date.
 */
export async function markGSTR3BFiled(
  clientId: string,
  period: string,
  arn: string,
  /** The date the CA filed it on the portal, YYYY-MM-DD, as they typed it. */
  filedDate: string,
  /** Which registration's return (GST-17). */
  gstin?: string,
  // The server's sentence when the compliance calendar was NOT closed by the same filing (POST-A-264), else null.
): Promise<string | null> {
  const existing = await getGSTR3BReturn(clientId, period, gstin);
  const returnId = (existing as { id?: string } | null)?.id;
  if (!returnId) {
    throw new Error(
      `No GSTR-3B has been computed for ${fromPeriod(period)} — compute and approve it before recording the filing.`);
  }
  // # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT: ca_approved is the CA's own
  // confirmation click reaching the server, not a formality the client sets.
  const res = await api.gstWorkspace.setGstr3bStatus(returnId, {
    status: "submitted",
    ca_approved: true,
    arn,
    filed_date: filedDate,
  });
  // A refusal is an error status since POST-A-033, which the shared client throws with the server's sentence; `success` is still
  // read, because an unchecked call once reported "filed" for a request the server had declined.
  if (!res.success) throw new Error(res.error ?? "Failed to mark GSTR-3B as filed");
  return obligationNote((res as { data?: unknown }).data);
}

/** See markGSTR3BFiled, including why `filedDate` is required (PRE-A-007). */
export async function markGSTR1Filed(
  clientId: string,
  period: string,
  arn: string,
  /** The date the CA filed it on the portal, YYYY-MM-DD, as they typed it. */
  filedDate: string,
  /** Which registration's return (GST-17). */
  gstin?: string,
): Promise<string | null> {
  const existing = await getGSTR1Return(clientId, period, gstin);
  const returnId = (existing as { id?: string } | null)?.id;
  if (!returnId) {
    throw new Error(
      `No GSTR-1 has been built for ${fromPeriod(period)} — build and approve it before recording the filing.`);
  }
  // # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
  const res = await api.gstWorkspace.setGstr1Status(returnId, {
    status: "submitted",
    ca_approved: true,
    arn,
    filed_date: filedDate,
  });
  if (!res.success) throw new Error(res.error ?? "Failed to mark GSTR-1 as filed");
  return obligationNote((res as { data?: unknown }).data);
}

// ── Update transactions.ts types (additive) ─────────────────────────────────

/** Extended transaction interface with GST Engine fields. */
export interface GSTEngineTransactionFields {
  is_reverse_charge: boolean;
  supply_type: SupplyType;
  invoice_type: InvoiceType;
  original_invoice_id: string | null;
  cess_paise: number;
  gst_invoice_category: GSTInvoiceCategory | null;
}
