/**
 * Pure Purchase-Bill editor domain primitives — types, GST preview totals,
 * validation, and the CGST Act §17(5) blocked-credit heuristic. NO
 * framework/browser imports, so this is unit-testable under `node --test`.
 *
 * GST math reuses dnLineGst (debitNoteGst.ts) rather than re-deriving it —
 * that function already mirrors the backend's floor-based
 * `_compute_line_gst` (routers/purchase_bills.py) exactly. A bill's round-off
 * is the supplier's own and not a rule (POST-A-948), so nothing here works one
 * out: lib/purchases/printedFigures.ts holds what the person typed and the
 * server's preview says what it comes to.
 */
import { parseLineAmounts } from "../money/lineInput.ts";
import { bpsFromPercentInput, paiseFromRupeeInput, typedNumber } from "../money/rupeeInput.ts";
import { lineCess } from "../money/cessLine.ts";
import { dnLineGst } from "./debitNoteGst.ts";
import { blockingUnread, UNREAD_LABEL, type UnreadField } from "./extractedLine.ts";

export interface PurchaseBillLine {
  description: string;
  hsn_sac: string;
  qty: string; // string-typed input, parsed on use (avoids controlled-input NaN churn)
  rate: string; // rupees
  gst_rate: number; // percent, e.g. 18
  unit: string;
  expense_account_id: string;
  service_catalogue_id: string;
  /** The value the supplier's bill prints for the line, where its rate has more decimals than a paisa (POST-A-948): set on a line on file whose value is
   *  not its quantity times its rate, and dropped the moment either is typed over. */
  printedValuePaise?: number;
  /** CGST Act §17(5) — false means this line's GST is BLOCKED input tax credit.
   *
   *  NEVER INFERRED, and defaulted true (migration 240's own rule): the
   *  heuristic below only prompts, and a line the CA has not looked at must
   *  behave exactly as every line did before this field existed.
   *
   *  Optional in the type because a line built before this field existed —
   *  a duplicate seed, a draft rehydrated from the server — has neither key,
   *  and `undefined` has to mean eligible rather than "unknown".
   */
  itc_eligible?: boolean;
  /** Why a 0% line bears no GST, for GSTR-3B Table 5 (POST-A-059; `untaxedKinds`). Blank or absent is "not said". */
  untaxed_kind?: string;
  /** The purchase-order line this line bills (POST-B-210). Absent on a line nobody ordered. */
  purchaseOrderLineId?: string;
  /** The cost centre this line belongs to (POST-A-965). Absent is none. */
  costCentreId?: string;
  /** The §17(5) clause, when itc_eligible is false. Free text by design
   *  (migration 240): the CA-facing wording may change without a migration. */
  blocked_credit_reason?: string;
  /**
   * GST compensation cess — GST (Compensation to States) Act 2017 s.8(2),
   * which levies "on the basis of VALUE, QUANTITY or on such basis". Two
   * fields because real Schedule entries use each and cigarettes use both:
   * `cessPercent` is the ad valorem limb as typed, `cessPerUnit` the specific
   * limb in RUPEES PER UNIT of this line's own UQC (nothing here converts
   * tonnes to kilograms — only the CA knows what the line counts).
   *
   * The AMOUNT is derived by the server from these two, the same way
   * cgst/sgst/igst are derived from `gst_rate_percent`. `itc_eligible` above
   * governs the cess too: s.11(2) of the Compensation Act applies the CGST
   * Act to this levy mutatis mutandis, s.17(5) included, so a blocked line's
   * cess is a cost rather than a credit.
   */
  cessPercent?: string;
  cessPerUnit?: string;
  /** AI-01: the fields of an AI-EXTRACTED line the document did not state.
   *  Present only on a line that came out of `lineFromExtraction`, and emptied
   *  field by field as the CA types into them (`unreadAfterEdit`). The value in
   *  such a field is an EMPTY PLACEHOLDER, never a reading — which is the whole
   *  point: this screen used to render an invented `NOS` and an invented 18%
   *  exactly as it rendered a unit and a rate the document carried. */
  unread?: UnreadField[];
  /** The unit as the document printed it, when that was not one of CBIC's
   *  codes (`Kg`, `Pieces`). Shown beside the unit picker so the CA chooses the
   *  code from their own document; never converted for them. */
  unitAsPrinted?: string;
}

/** A line is "valid" (postable) when it has positive qty & rate and a linked
 * Product/Service (mandatory on every line — migration 206). Description is
 * deliberately NOT required here — it's an optional field on the line. */
export function isValidBillLine(l: PurchaseBillLine): boolean {
  // parseLineAmounts REFUSES what parseFloat coerced. The old test was
  // `(parseFloat(l.rate) || 0) > 0`, and parseFloat("1,25,000") is 1 — so a
  // rate typed the way Indian amounts are grouped passed as a valid ONE RUPEE
  // line, previewed at ₹1 and saved at ₹1 with nothing said.
  //
  // AI-01: and nothing the document left unstated is still unconfirmed. The
  // quantity and the rate are already refused when blank; the GST RATE is the
  // one that cannot be — it is a select whose placeholder is not a number — so
  // the flag is what says "nobody has chosen this".
  return parseLineAmounts(l.qty, l.rate) !== null && !!l.service_catalogue_id
    && blockingUnread(l).length === 0;
}

/** ONE LINE PAYLOAD, sent to the TDS preview AND to the save.
 *
 *  The preview exists to show the CA the figure the save will produce, so it
 *  has to send the same lines; building them twice is how the two start
 *  disagreeing on the taxable base as well as on the rate.
 *
 *  It lives HERE rather than in the editor component so it can be tested under
 *  `node --test` — which is how PUR-05 was caught: `itc_eligible` had been on
 *  the API model, the column and the GSTR-3B computation since migration 240,
 *  and the payload builder simply did not carry it, with nothing able to say so.
 */
export interface BillLinePayload {
  description: string;
  hsn_sac?: string;
  quantity: number;
  unit?: string;
  rate_paise: number;
  printed_value_paise?: number;
  gst_rate_percent: number;
  expense_account_id?: string;
  service_catalogue_id?: string;
  itc_eligible?: boolean;
  blocked_credit_reason?: string;
  untaxed_kind?: string;
  purchase_order_line_id?: string;
  cost_centre_id?: string;
  /** Compensation cess, ad valorem limb, in basis points. Omitted where the
   *  CA typed nothing, which is the truth for every line that bears no cess. */
  cess_rate_bps?: number;
  /** Compensation cess, quantity limb, in paise per unit of the line's UQC. */
  cess_specific_paise_per_unit?: number;
}

export function buildLinePayload(lines: PurchaseBillLine[]): BillLinePayload[] {
  return lines.filter(isValidBillLine).map((l) => ({
    description: l.description,
    hsn_sac: l.hsn_sac || undefined,
    quantity: parseLineAmounts(l.qty, l.rate)!.quantity,
    unit: l.unit || undefined,
    // Non-null by construction: the filter above is isValidBillLine, which is
    // parseLineAmounts itself. The old form was
    // Math.round((parseFloat(l.rate) || 0) * 100) — exact for a plain decimal
    // and silently 100 paise for "1,25,000".
    rate_paise: parseLineAmounts(l.qty, l.rate)!.ratePaise,
    ...(l.printedValuePaise === undefined ? {} : { printed_value_paise: l.printedValuePaise }),
    gst_rate_percent: l.gst_rate,
    expense_account_id: l.expense_account_id || undefined,
    service_catalogue_id: l.service_catalogue_id || undefined,
    // CGST Act §17(5). Sent EXPLICITLY rather than omitted when true, so a line
    // the CA un-blocked reaches the server as eligible instead of keeping
    // whatever the stored row said.
    itc_eligible: lineIsItcEligible(l),
    blocked_credit_reason: lineIsItcEligible(l)
      ? undefined : (l.blocked_credit_reason || undefined),
    // Only on a line that charges no GST: a rate typed after the reason was chosen leaves the reason behind.
    untaxed_kind: l.gst_rate === 0 ? (l.untaxed_kind || undefined) : undefined,
    ...(l.purchaseOrderLineId ? { purchase_order_line_id: l.purchaseOrderLineId } : {}),
    ...(l.costCentreId ? { cost_centre_id: l.costCentreId } : {}),
    // Compensation cess, through the two shared parsers. Both REFUSE a
    // non-amount rather than coercing it to 0 — a cess silently read as zero
    // is a bill whose payable understates what the vendor charged and whose
    // ITC understates what the client may claim.
    ...(cessBps(l.cessPercent) === null
      ? {} : { cess_rate_bps: cessBps(l.cessPercent) as number }),
    ...(cessPerUnitPaise(l.cessPerUnit) === null
      ? {} : { cess_specific_paise_per_unit: cessPerUnitPaise(l.cessPerUnit) as number }),
  }));
}

function cessBps(typed?: string): number | null {
  if (typed === undefined || typed === null || typed.trim() === "") return null;
  return bpsFromPercentInput(typed.trim());
}

function cessPerUnitPaise(typed?: string): number | null {
  if (typed === undefined || typed === null || typed.trim() === "") return null;
  return paiseFromRupeeInput(typed.trim());
}

export interface BillPreviewTotals {
  taxable_paise: number;
  cgst_paise: number;
  sgst_paise: number;
  igst_paise: number;
  gst_paise: number;
  /** GST compensation cess (Compensation Act s.8). Its own figure and NOT part
   *  of gst_paise — a separate levy whose credit s.11(2)'s proviso ring-fences
   *  — but part of grand_total_paise, because the vendor is owed it. */
  cess_paise: number;
  grand_total_paise: number;
}

export function previewBillTotals(lines: PurchaseBillLine[], isInterstate: boolean): BillPreviewTotals {
  let taxable = 0, cgst = 0, sgst = 0, igst = 0, cess = 0;
  for (const l of lines) {
    const parsed = parseLineAmounts(l.qty, l.rate);
    if (!parsed || !l.service_catalogue_id) continue;
    const g = dnLineGst(
      // quantity comes from the strict parse. The RATE stays a string read as a
      // number, deliberately: dnLineGst takes rupees and delegates to
      // gstLine.ratePaiseFromRupees, which shared/gst-parity-vectors.json pins
      // to the Python backend on exactly these strings. Converting to paise and
      // dividing back would put a float round-trip inside the one calculation
      // that is pinned. parseLineAmounts above reads grouping ("1,25,000"), so
      // the rate goes through typedNumber, the same grouping reader, and never
      // a bare parseFloat, which would answer 1 (POST-A-567).
      { quantity: parsed.quantity, rate: typedNumber(l.rate), gst_rate_bps: Math.round(l.gst_rate * 100) },
      isInterstate,
    );
    taxable += g.taxable_paise; cgst += g.cgst_paise; sgst += g.sgst_paise; igst += g.igst_paise;
    // Compensation cess on the same taxable base, through the same mirror the
    // sales preview uses (lib/money/cessLine.ts), which
    // shared/gst-parity-vectors.json pins to the Python authority.
    cess += lineCess(
      g.taxable_paise,
      parsed.quantity,
      cessBps(l.cessPercent) ?? 0,
      cessPerUnitPaise(l.cessPerUnit) ?? 0,
    ).cess_paise;
  }
  const gst_paise = cgst + sgst + igst;
  return { taxable_paise: taxable, cgst_paise: cgst, sgst_paise: sgst, igst_paise: igst,
           gst_paise, cess_paise: cess, grand_total_paise: taxable + gst_paise + cess };
}

// ── Which tax heads the preview is using, and on what basis ─────────────────
// sweep-client-purchases-03. The preview split was decided by
// `clientStateCode && vendor.state_code`, and the caption beneath it said "Pick
// a vendor to preview CGST/SGST vs IGST." whenever either was missing — so a
// CA who HAD picked a vendor (one with no state or GSTIN recorded) saw real
// CGST and SGST figures under a sentence saying nothing had been chosen, and
// could read the numbers as settled when the head was a default.
//
// The default is not the browser's invention: `_resolve_vendor_and_interstate`
// in routers/purchase_bills.py books the bill intra-state whenever either
// side's state is unknown (`vendor_state and client_state and …`), so the
// figures ARE what the save will write. What was wrong was the sentence. It
// now says which side is unknown and what that means.
//
// The vendor side reads `state_code` and then the GSTIN's first two characters
// — the server's own order for the VENDOR (the client side is resolved by the
// caller, GSTIN first, as `place_of_supply.supplier_state_code` does). The
// preview used to read `state_code` alone, so a vendor with a GSTIN and no
// state column previewed CGST + SGST and saved IGST.

export type SupplySplitBasis =
  | "no_vendor"             // nothing picked yet
  | "both_known"            // both states known; the split is decided
  | "client_state_unknown"  // this client has no GSTIN or state recorded
  | "vendor_state_unknown"; // the vendor has no state or GSTIN recorded

export interface SupplySplitPreview {
  isInterstate: boolean;
  basis: SupplySplitBasis;
  /** One line for under the Summary figures. */
  caption: string;
}

export function supplySplitPreview(
  clientStateCode: string,
  vendor: { state_code?: string | null; gstin?: string | null } | null,
): SupplySplitPreview {
  if (!vendor) {
    return { isInterstate: false, basis: "no_vendor",
             caption: "Pick a vendor to preview CGST/SGST vs IGST." };
  }
  const gstin = (vendor.gstin ?? "").trim();
  const vendorState = (vendor.state_code ?? "").trim() || (gstin.length >= 2 ? gstin.slice(0, 2) : "");
  const clientState = (clientStateCode ?? "").trim();
  if (!clientState) {
    return { isInterstate: false, basis: "client_state_unknown",
             caption: "This client has no GSTIN or state recorded, so the bill is treated as "
               + "intra-state and saved with CGST + SGST, as shown. Record the client's state "
               + "on the client profile if the vendor is in another state — that purchase is IGST." };
  }
  if (!vendorState) {
    return { isInterstate: false, basis: "vendor_state_unknown",
             caption: "This vendor has no state or GSTIN recorded, so the bill is treated as "
               + "intra-state and saved with CGST + SGST, as shown. If the vendor is in another "
               + "state, record their state on the vendor first — that purchase is IGST." };
  }
  const isInterstate = vendorState !== clientState;
  return { isInterstate, basis: "both_known",
           caption: `${isInterstate ? "Interstate" : "Intra-state"} — `
             + `${isInterstate ? "IGST" : "CGST + SGST"} (IGST Act §7 and §8)` };
}

// ── Editor validation ────────────────────────────────────────────────────────
// Mirrors the minimums the backend enforces so the UI can block + explain
// BEFORE calling the API. The server remains authoritative.
export interface BillEditorValidationInput {
  vendorId: string;
  billDate: string;
  lines: PurchaseBillLine[];
  isForeign: boolean;
  exchangeRate: string;
}

export interface BillEditorValidation {
  errors: {
    vendor?: string;
    billDate?: string;
    lines?: string;
    exchangeRate?: string;
    /** CGST Act §17(5) — a line marked blocked with no clause named. */
    itc?: string;
    /** AI-01: a line the AI read from a document that did not state its
     *  quantity, rate or GST rate. Its own message, because the lines error
     *  ("add at least one line with a Product/Service, quantity and rate")
     *  would send the CA looking for something already there. */
    unread?: string;
  };
  ok: boolean;
}

export function validateBillEditor(input: BillEditorValidationInput): BillEditorValidation {
  const errors: BillEditorValidation["errors"] = {};
  if (!input.vendorId) errors.vendor = "Select a vendor.";
  if (!input.billDate) errors.billDate = "Bill date is required.";
  if (input.lines.filter(isValidBillLine).length === 0) {
    errors.lines = "Add at least one line with a Product/Service, quantity and rate.";
  }
  if (input.isForeign && (!input.exchangeRate.trim() || !(parseFloat(input.exchangeRate) > 0))) {
    errors.exchangeRate = "Enter a valid exchange rate.";
  }
  // §17(5) blocks the SAVE, not just the display. A line marked blocked with no
  // clause is a reversal in GSTR-3B Table 4(B)(1) that nobody can justify in an
  // assessment — and the flag would still reduce the claim, so letting it save
  // trades one unsupported figure for another.
  const itc = blockedCreditProblems(input.lines);
  if (itc.length) {
    errors.itc = itc.map((p) => `Line ${p.lineIndex + 1}: ${p.message}`).join(" ");
  }
  // AI-01. Refused rather than dropped: `buildLinePayload` filters to the valid
  // lines, so an extracted line with an unconfirmed rate would otherwise vanish
  // from the saved bill with nothing said.
  const unread = input.lines.flatMap((l, i) => {
    const fields = blockingUnread(l);
    return fields.length
      ? [`Line ${i + 1}: the document did not state the ${fields.map((f) => UNREAD_LABEL[f]).join(", ")} — enter it.`]
      : [];
  });
  if (unread.length) errors.unread = unread.join(" ");
  return { errors, ok: Object.keys(errors).length === 0 };
}

// ── CGST Act §17(5) — the clauses a CA picks from ───────────────────────────
//
// DATA, NOT LOGIC. Nothing here decides whether a line is blocked; it is the
// list of reasons §17(5) actually gives, so a CA who has decided says WHICH
// clause. The code is stored as free text on purpose (migration 240) because
// the CA-facing wording changes more often than the schema should.
//
// WHERE THE FIGURE GOES, since it is easy to assume: blocked credit is in
// GSTR-3B Table 4(A) GROSS — 4(A) is auto-populated from 2B and netting it
// would break the tie-up — and reversed in 4(B)(1) as a reversal "absolute in
// nature and not reclaimable". It is NOT repeated in 4(D). Notification
// 14/2022 with Circular 170/02/2022-GST; domain/gst/gstr3b_computer.py is the
// authority and already does this.

export interface BlockedCreditReason {
  code: string;
  clause: string;
  label: string;
  note?: string;
}

/** The proviso that closes clause (b), which reaches the whole of the clause (Circular 172/04/2022-GST, paragraph 3). */
const EMPLOYER_PROVISO = "The credit stays where a law obliges an employer to provide it to its employees.";

export const BLOCKED_CREDIT_REASONS: BlockedCreditReason[] = [
  { code: "17_5_a_motor_vehicle", clause: "§17(5)(a)",
    label: "Motor vehicle for transporting persons (≤13 seats)",
    note: "Unless used for further supply of such vehicles, passenger transport, or driving instruction." },
  { code: "17_5_aa_vessel_aircraft", clause: "§17(5)(aa)",
    label: "Vessel or aircraft",
    note: "Same exceptions, plus transport of goods." },
  { code: "17_5_ab_service_on_those", clause: "§17(5)(ab)",
    label: "Insurance, servicing or repair of the above" },
  { code: "17_5_b_food_beverage", clause: "§17(5)(b)(i)",
    label: "Food, beverages, outdoor catering, health services",
    note: `Unless the inward supply is used to make the same taxable outward supply. ${EMPLOYER_PROVISO}` },
  { code: "17_5_b_club_membership", clause: "§17(5)(b)(ii)",
    label: "Club, health or fitness centre membership", note: EMPLOYER_PROVISO },
  { code: "17_5_b_insurance", clause: "§17(5)(b)(i)",
    label: "Life or health insurance",
    note: `Unless used to make an outward supply of the same category. ${EMPLOYER_PROVISO}` },
  { code: "17_5_b_travel_benefit", clause: "§17(5)(b)(iii)",
    label: "Travel benefit to employees on vacation (LTC)", note: EMPLOYER_PROVISO },
  { code: "17_5_c_works_contract_immovable", clause: "§17(5)(c)",
    label: "Works contract for immovable property",
    note: "Unless it is an input service for a further works contract, or is plant and machinery." },
  { code: "17_5_d_own_account_immovable", clause: "§17(5)(d)",
    label: "Construction of immovable property on own account",
    note: "Including where it is used in the course of business. Plant and machinery is excepted." },
  { code: "17_5_e_composition", clause: "§17(5)(e)",
    label: "Supplies on which the supplier paid composition tax" },
  { code: "17_5_f_non_resident", clause: "§17(5)(f)",
    label: "Received by a non-resident taxable person",
    note: "Except goods imported by them." },
  { code: "17_5_fa_csr", clause: "§17(5)(fa)",
    label: "Corporate social responsibility spending (Companies Act §135)",
    note: "On a document dated 1 October 2023 or later." },
  { code: "17_5_g_personal_consumption", clause: "§17(5)(g)",
    label: "Goods or services for personal consumption" },
  { code: "17_5_h_gifts_samples_lost", clause: "§17(5)(h)",
    label: "Lost, stolen, destroyed, written off, or given as a gift or free sample" },
  { code: "17_5_i_demand", clause: "§17(5)(i)",
    label: "Tax paid on a demand under §74, for a period up to FY 2023-24",
    note: "Until 31 October 2024 the clause also named §129 and §130." },
  { code: "other", clause: "§17(5)",
    label: "Other — recorded in the bill's notes" },
];

const REASON_CODES = new Set(BLOCKED_CREDIT_REASONS.map((r) => r.code));

/** Clause (fa) came into force on this day (Notification 28/2023-Central Tax). */
const CSR_CLAUSE_FROM = "2023-10-01";

/** The clauses to offer on a document of this date: clause (fa) only from the day it came into force. A line that already names it keeps it,
 *  or the select would show a blank for a stored answer. With no date typed yet every clause is offered. */
export function blockedCreditReasonsOn(documentDate: string | null | undefined, chosen?: string | null): BlockedCreditReason[] {
  const day = (documentDate ?? "").slice(0, 10);
  if (day === "" || day >= CSR_CLAUSE_FROM) return BLOCKED_CREDIT_REASONS;
  return BLOCKED_CREDIT_REASONS.filter((r) => r.code !== "17_5_fa_csr" || r.code === chosen);
}

/** A line is eligible unless it has been explicitly marked otherwise.
 *
 *  `undefined` is eligible, not unknown: migration 240 defaults the column to
 *  true so no bill written before the field existed changes meaning, and the
 *  editor has to agree with the column or a re-saved draft would flip. */
export function lineIsItcEligible(l: PurchaseBillLine): boolean {
  return l.itc_eligible !== false;
}

export interface BlockedCreditProblem { lineIndex: number; message: string }

/** A line marked ineligible must say under which clause.
 *
 *  Not decoration: `blocked_credit_reason` is what a CA reads back in an
 *  assessment two years later to justify the reversal, and §17(5) has fourteen
 *  clauses with different exceptions. "Blocked" with no clause is a figure
 *  nobody can defend.
 */
export function blockedCreditProblems(lines: PurchaseBillLine[]): BlockedCreditProblem[] {
  const out: BlockedCreditProblem[] = [];
  lines.forEach((l, i) => {
    if (lineIsItcEligible(l)) return;
    const reason = (l.blocked_credit_reason ?? "").trim();
    if (!reason) {
      out.push({ lineIndex: i, message: "Blocked ITC needs the §17(5) clause it is blocked under." });
    } else if (!REASON_CODES.has(reason)) {
      out.push({ lineIndex: i, message: `"${reason}" is not a §17(5) clause this form offers.` });
    }
  });
  return out;
}

/** The GST on the ineligible lines — what will be reversed in Table 4(B)(1).
 *
 *  A PREVIEW, computed the same way previewBillTotals computes the rest, so
 *  the CA sees the reversal before saving. The server recomputes it from the
 *  same lines; this never decides anything.
 */
export function ineligibleGstPaise(lines: PurchaseBillLine[], isInterstate: boolean): number {
  // previewBillTotals over the blocked lines, NOT a second GST calculation.
  // The rate string it passes to dnLineGst is pinned to the Python backend by
  // shared/gst-parity-vectors.json, and a copy here would be a second answer to
  // the one thing that is pinned.
  return previewBillTotals(lines.filter((l) => !lineIsItcEligible(l)), isInterstate).gst_paise;
}

/** The reason code a heuristic hit suggests, so the prompt and the control the
 *  CA then uses agree. Undefined where the hint has no single clause. */
export function reasonForHintLabel(label: string): string | undefined {
  return {
    "Motor vehicle": "17_5_a_motor_vehicle",
    "Food & beverages": "17_5_b_food_beverage",
    "Club / fitness membership": "17_5_b_club_membership",
    "Life / health insurance": "17_5_b_insurance",
    "Employee travel benefit": "17_5_b_travel_benefit",
  }[label];
}

// ── CGST Act §17(5) blocked-credit heuristic ────────────────────────────────
// NOT a legal determination — a keyword heuristic against text the CA/vendor
// already typed (line description, picked expense account name), surfaced as
// a review prompt so a common blocked-ITC category doesn't slip through
// unnoticed. The CA can still save; this never blocks the save itself.
const BLOCKED_CREDIT_HINTS: { pattern: RegExp; label: string; note: string }[] = [
  {
    pattern: /\b(car|motor\s*vehicle|two[- ]?wheeler|scooter|motorcycle)\b/i,
    label: "Motor vehicle",
    note: "ITC on motor vehicles for transporting persons, seating not more than thirteen including the driver, is blocked under §17(5)(a) unless used for further supply, passenger transport, or driving training.",
  },
  {
    pattern: /\b(food|beverage|catering|restaurant|canteen)\b/i,
    label: "Food & beverages",
    note: "ITC on food, beverages and outdoor catering is blocked under §17(5)(b)(i) unless it's an inward supply used to make the same taxable outward supply, or a law obliges the employer to provide it.",
  },
  {
    pattern: /\b(club|health\s*club|fitness|gym)\b/i,
    label: "Club / fitness membership",
    note: "ITC on club, health and fitness centre membership is blocked under §17(5)(b)(ii), unless a law obliges the employer to provide it.",
  },
  {
    pattern: /\b(life\s*insurance|health\s*insurance|medical\s*insurance)\b/i,
    label: "Life / health insurance",
    note: "ITC on life and health insurance is blocked under §17(5)(b)(i) unless it is used to make an outward supply of the same category. Clause (b) closes with a proviso for what a law obliges an employer to provide to its employees.",
  },
  {
    pattern: /\b(travel|vacation|leave\s*travel|\bLTC\b|home\s*travel)\b/i,
    label: "Employee travel benefit",
    note: "ITC on travel benefits extended to employees on vacation (LTC) is blocked under §17(5)(b)(iii), unless a law obliges the employer to provide them.",
  },
];

export interface BlockedCreditHit {
  lineIndex: number;
  label: string;
  note: string;
}

export function findBlockedCreditHits(
  lines: PurchaseBillLine[],
  expenseAccountNameById: Map<string, string>,
): BlockedCreditHit[] {
  const hits: BlockedCreditHit[] = [];
  lines.forEach((l, i) => {
    const haystack = `${l.description} ${expenseAccountNameById.get(l.expense_account_id) ?? ""}`;
    for (const h of BLOCKED_CREDIT_HINTS) {
      if (h.pattern.test(haystack)) { hits.push({ lineIndex: i, label: h.label, note: h.note }); break; }
    }
  });
  return hits;
}
