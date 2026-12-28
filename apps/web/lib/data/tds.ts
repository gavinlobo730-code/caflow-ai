/**
 * TDS Engine data layer — 24Q/26Q return computation and filing.
 *
 * IT Act Section 192 — TDS on Salary (Form 24Q)
 * IT Act Section 194 — TDS on non-salary (Form 26Q)
 * IT Act Section 203 — TDS Certificates (Form 16 / 16A)
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to the e-filing portal or any
 * government portal. Returns are uploaded manually on incometax.gov.in;
 * TRACES is post-filing only.
 * All amounts in integer paise. Never float.
 */
import { getSupabaseClient } from "@/lib/supabase/client";
import { getFirmId } from "./getFirmId";
import { currentFinancialYearLabel } from "@/lib/dateMath";
import { todayIstISO } from "@/lib/dates/format";
import { objectOrNull, objectWithLists } from "@/lib/api/shape";
import { errorMessage, refusalData } from "@/lib/api";
import { doingOf, fetchBounded, jsonPlain, type Doing, type UntypedJson } from "@/lib/api/failureSentence";
import { obligationNote } from "@/lib/compliance/obligationNote";
import { TDS_REGISTER_WINDOW_MAX } from "@/lib/lists/window";
import { readWindow } from "@/lib/lists/readWindow";
import { explainMfaRefusal } from "@/lib/auth/mfaRefusal";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// ── Types ──────────────────────────────────────────────────────────────────

export type TDSReturnStatus = "pending" | "prepared" | "ca_approved" | "filed" | "revised";
export type TDSReturnType = "24Q" | "26Q" | "27Q" | "27EQ";
export type TDSQuarter = "Q1" | "Q2" | "Q3" | "Q4";

export interface TDSDeductee {
  deductee_name: string;
  deductee_pan: string;
  /** The section code for the PERIOD, not a routing key — the same rule as
   *  `form` above. `"194J"` up to 31-03-2026 and `"393(1)"` from FY 2026-27,
   *  because the Income-tax Act 2025 collapsed the 194-series into s. 393
   *  (a partner's 194T row, winnings and lottery commission are `"393(3)"`).
   *  The form number was already translated and this was not, so a FY 2026-27
   *  26Q came back as Form 140 with every line citing a section that Act does
   *  not contain (TDS-17). Display this; never store it, never route on it. */
  section: string;
  /** The stored 1961 code that produced the label above. §393(1) HAS NO
   *  REVERSE — the whole 194-series collapses into it — so anything reading
   *  this payload back to route, match a challan or look up a rate must use
   *  this field. Optional only because a payload saved before TDS-17 has no
   *  such key. */
  section_1961?: string;
  /** TDS-31. The s.393 payment code this row carries on a Form 138/140/144
   *  statement (Income-tax Act 2025, from FY 2026-27), where the Protean
   *  specification answers it. Null on a 1961-Act statement — which asks for
   *  none — and on a row the table does not answer, and `payment_code_gap`
   *  says which of the two. Optional only because a payload saved before the
   *  field existed has no such key, and that is NOT a row with nothing held. */
  payment_code?: string | null;
  /** WHY a 2025-Act row has no code, in the server's words. Null both where a
   *  code is held and where the period asks for none. */
  payment_code_gap?: string | null;
  /** A code held on a STATED DEFAULT (s.192's 1002 assumes a non-government
   *  deductor). Shown beside the code, not hidden behind it. */
  payment_code_assumption?: string | null;
  nature_of_payment: string;
  payment_date: string;
  payment_amount_paise: number;
  tds_rate_pct: number;
  tds_deducted_paise: number;
  tds_deposited_paise: number;
  challan_no: string;
  bsr_code: string;
  challan_date: string;
  is_lower_deduction?: boolean;
  lower_deduction_cert?: string;
  /** What recorded the deduction, as the server says (a from-books 26Q only): a purchase bill, an advance, or the TDS register (a deduction typed on the TDS
   *  screen, carried by no journal the product records; POST-A-078). A statement saved before the field existed has none. */
  recorded_by?: "purchase_bill" | "advance" | "tds_register";
  /** On a row nothing was deducted from (POST-A-940): the statement's own letter for why, the server's sentence, and the declaration's number. */
  remark_flag?: string | null;
  nothing_deducted_because?: string | null;
  declaration_number?: string | null;
}

export interface TDSChallan {
  challan_no: string;
  bsr_code: string;
  payment_date: string;
  tds_paise: number;
  surcharge_paise?: number;
  interest_paise?: number;
  total_paise: number;
  bank_name?: string;
  section?: string;
}

/** TDS-16. Every already-computed figure, grouped the way the government's
 *  own Return Preparation Utility groups them — File Header/Batch Header
 *  (the deductor), then one Challan Detail block per deposit with its own
 *  Deductee Detail rows underneath. `domain/tds/keying_sheet.py` derives
 *  NOTHING here; it only groups what the from-books builder already computed.
 *
 *  This is NOT the government's own upload file, and `gaps` always says so:
 *  the residents' statement has its file under the figures
 *  (`StatementFilePanel`), and the others have none yet. */
export interface TDSKeyingSheetChallanSection {
  record_type: string;
  challan: TDSChallan | null;
  /** Present only where `challan` is null — a deductee names a challan this
   *  statement never read, so the section is built from the reference alone. */
  challan_reference?: { bsr_code: string; challan_no: string; challan_date: string };
  /** Present on the block of the rows nothing was deducted from: the server's heading for it (POST-A-940). */
  nil_challan?: string;
  deductees: TDSDeductee[];
}

export interface TDSKeyingSheet {
  form: string;
  act?: string;
  financial_year: string;
  quarter: string;
  record_types: {
    file_header: string;
    batch_header: string;
    challan_detail: string;
    deductee_detail: string;
  };
  deductor: {
    tan: string;
    deductor_name: string;
    deductor_pan: string | null;
    deductor_address: string | null;
  };
  challan_sections: TDSKeyingSheetChallanSection[];
  unmatched_deductees: TDSDeductee[];
  deductee_count: number;
  challan_count: number;
  gaps: string[];
}

/* Compute26QRequest / Compute24QRequest AND THEIR TWO CALLERS ARE GONE.
 *
 * `/api/tds/26q/compute` and `/24q/compute` are pure functions over deductee
 * rows the CALLER supplies, and the only caller was `/tds/returns`, which
 * built those rows in the browser out of `tds_deductions` and `tds_challans`.
 * That is the assembly TDS-03 was supposed to end and TDS-29 outlived: every
 * row went out with `tds_deposited_paise = tds_deducted_paise`, so the
 * engine's shortfall check could not fire, and the deductor block had to be
 * invented because the browser had nowhere to read it from.
 *
 * `computeReturnFromBooks` below is the replacement and the endpoints stay —
 * they have their own tests and their own reason to exist. What is deleted is
 * the browser-side wrapper, because a dead wrapper for a deleted pattern is
 * an invitation to rebuild it. */

export interface TDSReturnPayload {
  /** The form number for the PERIOD, not a routing key.
   *
   *  `"26Q"` up to 31-03-2026 and `"140"` from FY 2026-27 — CBDT Notification
   *  22/2026 renumbered the statements and `domain/tds/vocabulary.py` is the
   *  one place that knows it, so the API returns whichever the quarter's own
   *  Act uses. This was typed `"24Q" | "26Q"`, which was a lie the compiler
   *  could not catch (the value crosses the wire as JSON) and which read as
   *  permission to store it: `saveTDSReturn` wrote it into
   *  `tds_returns.return_type`, whose CHECK accepts only the four routing
   *  keys, so from 1 April 2026 every save from this screen was rejected
   *  (TDS-18). Display this; never store it. */
  form: string;
  tan: string;
  deductor_name: string;
  deductor_pan?: string;
  deductor_address?: string;
  financial_year: string;
  quarter: string;
  quarter_end_date: string;
  total_salary_paise?: number;
  total_payment_paise?: number;
  total_tds_deducted_paise: number;
  total_tds_deposited_paise: number;
  deductee_count: number;
  deductees: TDSDeductee[];
  challans: TDSChallan[];
  validation_errors: string[];
  warnings: string[];
  /** The payments on the statement no tax was deducted from, and that one below its limit is not there (POST-A-940; a from-books 26Q only). */
  nothing_deducted?: { count: number; payment_paise: number; sentence: string };
  /** Present only on a from-books build (services/tds_return_service.py).
   *  Optional so the same type serves both, and so a field the service adds
   *  later cannot break the compile before anybody has decided to show it. */
  act?: string;
  source?: string;
  statutory_gaps?: string[];
  challan_gaps?: string[];
  ca_review_required?: boolean;
  reconciliation?: {
    books_paise: number;
    ledger_paise: number;
    difference_paise: number;
    matched: boolean;
    account_found: boolean;
    /** POST-A-078. The tax of the deductions typed on the TDS screen that the statement carries: nothing records which journal, if any, carries them, so the tie-out above does not
     *  compare it. Absent from a statement built before the field existed. */
    typed_paise?: number;
    /** The account the tie-out read (24Q: the payroll resolver's answer, POST-A-083). */
    account_name?: string | null;
    /** Why no account was read when the server can say (24Q: two accounts could each be the salary TDS account, named). */
    account_note?: string | null;
  };
  excluded_non_resident?: {
    bill_count: number;
    tds_paise: number;
    reason: string;
  };
  /** POST-A-078. The deductions typed on the TDS screen for the quarter that a 26Q built from the books leaves out (a register row recorded for another statement).
   *  Present on a 26Q only, and read through `readExcludedTyped` (`lib/tds/excludedTyped.ts`), which draws nothing it cannot read whole; a server that predates it sends
   *  no key. */
  excluded_typed?: unknown;
  /** POST-A-945: the tax the client's old books deducted in the quarter, which no row of the statement stands for. */
  old_books_note?: string | null;
  /** POST-A-078. The deductions typed on the TDS screen that the 26Q carries as deductee rows, in the same shape and read the same way. */
  typed_on_statement?: unknown;
  /** TDS-16. Present only on a from-books build — see TDSKeyingSheet above. */
  keying_sheet?: TDSKeyingSheet;
  period?: {
    financial_year: string;
    quarter: string;
    start: string;
    end: string;
    due_date: string;
  };
}

export interface TDSReturn {
  id: string;
  client_id: string;
  return_type: TDSReturnType;
  financial_year: string;
  quarter: TDSQuarter;
  due_date: string;
  total_deductions_paise: number;
  total_deposits_paise: number;
  deductee_count: number;
  status: TDSReturnStatus;
  prn?: string;
  ack_number?: string;
  filed_at?: string;
  fvu_json?: TDSReturnPayload;
  validation_errors: string[];
}

// ── API Calls ──────────────────────────────────────────────────────────────

// AUTHENTICATED, like every other call in this file. Both of these used to be
// a bare fetch carrying only Content-Type, while routers/tds.py guards each
// with Depends(rbac("tds","compute")) and core/auth.py raises 401 when there is
// no Bearer header (the dev fallback applies only when SUPABASE_URL is unset).
// So "Prepare a Return" could not compute anything in production — it threw
// "26Q compute failed: Unauthorized" whatever the books held (TDS-03).
/** Build a quarter's statement FROM THE POSTED BOOKS, server-side.
 *
 *  THIS REPLACES ASSEMBLING IT IN THE BROWSER, and the difference is not
 *  stylistic. `/tds/returns` used to read `tds_deductions` and `tds_challans`
 *  over PostgREST, map them into deductee rows itself, and post the result to
 *  `/compute` — a pure function over whatever the browser chose to send. Two
 *  things followed from that and neither was visible on screen:
 *
 *    * every deductee was stamped `tds_deposited_paise = tds_paise`, so the
 *      engine's own `deducted − deposited` shortfall check could not fire by
 *      construction (TDS-29). The server fills the deposited column FIFO from
 *      the challans that actually exist (domain/tds/challan_mapping.py), so a
 *      quarter deducted and not deposited now says so — §201(1A) runs at 1.5%
 *      a month from the date of deduction;
 *    * the deductor block had to come from somewhere, and the browser had
 *      nowhere to read it from, so it invented one.
 *
 *  The deductor block is deliberately NOT a parameter. The server reads the
 *  TAN from `client_statutory_identity` (migration 325), the PAN, name and
 *  address from the client, and REFUSES by name when a registration is not
 *  recorded — see `domain/tds/deductor.py`. A screen that could pass one
 *  could pass a wrong one.
 *
 *  Rule 31A(1) routes a deduction by the PAYEE's residency, so which of the
 *  three statements to build is the CA's choice of what they are filing, not
 *  something the browser infers from the books. */
export async function computeReturnFromBooks(
  returnType: TDSReturnType,
  params: { client_id: string; financial_year: string; quarter: TDSQuarter },
): Promise<TDSReturnPayload> {
  const path = {
    "24Q": "/api/tds/24q/from-books",
    "27Q": "/api/tds/27q/from-books",
    "26Q": "/api/tds/26q/from-books",
  }[returnType as "24Q" | "27Q" | "26Q"];
  if (!path) throw new Error(`No from-books builder for Form ${returnType}.`);
  const json = await authedFetch<TDSReturnPayload>(path, {
    method: "POST", body: JSON.stringify(params),
  }, "read");
  if (!json.success) {
    // A 422 from FastAPI is `{detail: "…"}`, not the `{success, data, error}`
    // envelope, and `detail` is where the deductor refusal's sentences are —
    // "This client has no TAN recorded…". Reading only `error` would replace
    // the one thing the CA needs (which registration to go and record) with a
    // generic failure, which is the shape of the defect this call replaced.
    const detail = (json as unknown as { detail?: unknown }).detail;
    throw new Error(
      json.error
      ?? (typeof detail === "string" ? explainMfaRefusal(detail) : undefined)
      ?? `Couldn't build Form ${returnType} from the books.`,
    );
  }
  return json.data;
}

/** Authenticated fetch to the TDS API — the ONE way this file talks to it.
 *
 * Every route it reaches is Depends(rbac("tds", …)), and core/auth.py answers
 * 401 to a request with no Bearer header, so a bare fetch here is not a style
 * choice: it is a call that cannot succeed. Declared below its first callers
 * because function declarations hoist; the alternative is moving it above the
 * types, which reads worse. */
export async function authedFetch<T>(path: string, init?: RequestInit, asked?: Doing): Promise<{ success: boolean; data: T; error: string | null }> {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  // What the request was: its method, unless the caller says it is an estimator that persists nothing (a POST that only asks).
  const doing = asked ?? doingOf(init?.method);
  const res = await fetchBounded(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(session?.access_token ? { Authorization: `Bearer ${session.access_token}` } : {}),
      ...(init?.headers ?? {}),
    },
  }, doing);
  // The body, or why there is none in the product's words (POST-A-406): a page that arrives with a 200 is "not the product's answer" and one under a failed
  // status is read by `errorMessage` like every other refusal. A failed status is parsed from a copy so that the original is left for `errorMessage`.
  let body: UntypedJson;
  if (res.ok) {
    body = await jsonPlain<UntypedJson>(res, doing);
  } else {
    body = await res.clone().json().catch(() => undefined);
    if (body === undefined) throw new Error(await errorMessage(res));
  }
  // A refusal raised as an HTTP error (a locked year, a missing row, a tier) comes back as `{ detail: "<sentence>" }` and carries no
  // `success` or `error` key, so every caller read it as "no error given" and showed its own generic line. The sentence is the
  // server's and is passed on as the error.
  if (body && typeof body === "object" && !("success" in body) && typeof body.detail === "string") {
    return { success: false, data: null as unknown as T, error: explainMfaRefusal(body.detail) };
  }
  // A `detail` that is a validation list (a request model's own refusal: a six-digit BSR code, a date after today) was left as the list, which no caller reads as a sentence;
  // `errorMessage` flattens it into the sentences it holds (POST-A-382). A `detail` that is `{ message, ... }` is said as its message, and what it carries beside it
  // (the marker that the CA may record a held-back statement anyway) is handed back as `data`, where `refusalOf` reads it (POST-A-033).
  if (!res.ok && body && typeof body === "object" && !("success" in body)) {
    return { success: false, data: (await refusalData(res)) as unknown as T, error: await errorMessage(res) };
  }
  return body;
}

export interface TDSSection {
  section: string;
  threshold_paise: number;
  aggregate_threshold_paise: number | null;
  rate_individual_pct: number;
  rate_company_pct: number;
  /** Whether a VENDOR may be marked with this section.
   *
   *  Decided by `domain/tds/residency.deduction_section_refusal`, the one
   *  function that decides it, and not by the screen keeping its own
   *  exclusion list — which is how the Schedule III caption list drifted in
   *  both directions at once.
   *
   *  False for §192 (salary; a bill would deduct nothing and say nothing) and
   *  for §206C (TCS; collected by a seller from a buyer and reported on 27EQ,
   *  so on a bill you are PAYING there is nothing to collect). Optional so a
   *  frontend deployed ahead of the backend keeps working — `?? true` is the
   *  behaviour that existed before the flag. */
  vendor_eligible?: boolean;
  /** Whether the TDS screen may record a deduction under it (POST-A-591): 194R, 194O and 194S are recorded there and never carried by
   *  a supplier. Absent from a server one deploy behind, which then offers what `vendor_eligible` offers. */
  register_eligible?: boolean;
  section_197_eligible?: boolean;
  /** TDS-30. The limits a CA may record on a supplier for this section, as the
   *  server serves them — empty for every section but 194A, whose ₹10,000 /
   *  ₹50,000 / ₹1,00,000 hang on who pays and who is paid. Keys, labels and
   *  amounts are all the server's: a screen that spelled "senior citizen" as
   *  its own option would be offering ₹1,00,000 to a payee whose payer is not
   *  a bank. Optional so a frontend ahead of the backend renders no picker. */
  threshold_classes?: { key: string; label: string; threshold_paise: number }[];
  /** Whether the payee is an institution interest paid to bears no deduction (POST-A-737): empty for every section but 194A, each
   *  choice the server's, with its clause in the year's Act (null for "None of these"). Optional so an older server renders none. */
  payee_institutions?: { key: string; label: string; clause: string | null }[];
  /** What the payment is, for a section whose table has more than one payment code from 01-04-2026 (POST-B-133): what a typed deduction may
   *  say, and what a supplier's record may (one section's). Keys and words are the server's; empty for every other section, absent from an
   *  older server, and nothing is then asked. */
  payment_kinds?: { key: string; label: string }[];
  supplier_payment_kinds?: { key: string; label: string }[];
  /** The section's plain-English name (or its parent's, for a clause key), from `domain/tds/section_labels.py`; absent from a
   *  server that predates it, null for a section with no name. */
  label?: string | null;
  /** The section a clause key such as "194J(A)" belongs to; the key itself on an ordinary section. */
  parent_section?: string;
}

export interface TDSAmountResult {
  section: string;
  fy: string;
  rates_verified: boolean;
  payment_amount_paise: number;
  threshold_paise: number;
  aggregate_threshold_paise: number | null;
  tds_applicable: boolean;
  applicable_rate_pct: number;
  tds_paise: number;
  /** The class that moved the limit, or null — what was APPLIED, which is not
   *  always what was asked (a class is ignored for a year before the raised
   *  limits). `threshold_paise` is the limit the payment was tested against. */
  threshold_class?: string | null;
}

/** IT Act Chapter XVII-B section list with current thresholds/rates — the
 * authoritative replacement for a hardcoded section dropdown. */
export interface TdsSectionsAnswer {
  fy: string;
  rates_verified: boolean;
  sections: TDSSection[];
  /** The sections a challan may be recorded under, in the server's order (optional: a server one deploy behind sends none). */
  challan_sections?: { section: string; label: string | null }[];
}

export async function listTdsSections(fy?: string): Promise<TdsSectionsAnswer> {
  const resp = await authedFetch<TdsSectionsAnswer>(
    `/api/tds/sections${fy ? `?fy=${encodeURIComponent(fy)}` : ""}`
  );
  if (!resp.success) throw new Error(resp.error ?? "Failed to load TDS sections");
  return resp.data;
}

/** Single-payment TDS calculation via the authoritative TDSComputer.resolve_tds().
 * Pass `pan` when known so is_company/§206AA are derived server-side the same
 * way the real purchase-bill TDS deduction already does — never re-derive
 * individual-vs-company or no-PAN rules on the frontend. */
export async function computeTdsAmount(params: {
  section: string;
  payment_amount_paise: number;
  pan?: string | null;
  fy?: string;
  /** s.194A(3)(i)'s limit class, when the supplier has one recorded — so the
   *  calculator beside the picker answers what the bill will. */
  threshold_class?: string | null;
}): Promise<TDSAmountResult> {
  const resp = await authedFetch<TDSAmountResult>("/api/tds/compute-amount", {
    method: "POST",
    body: JSON.stringify(params),
  }, "read");
  if (!resp.success) throw new Error(resp.error ?? "TDS calculation failed");
  return resp.data;
}

/** What the server answers when a deduction is recorded or re-costed.
 *
 *  `explain` is the engine's working, not decoration. A CA needs to see WHY a
 *  figure is what it is — below the threshold, floored by §206AA, or charged on
 *  a year's aggregate with §200 crediting what earlier entries withheld — and
 *  `gaps` names what the calculation could not see. */
export type DeductionExplain = {
  applies: boolean;
  reason: string | null;
  rate_pct: number;
  tds_paise: number;
  /** Which limb of the section's rate was applied and why — e.g. "Charged at
   *  the individual/HUF rate: PAN 4th character P." A freshly-typed vendor
   *  with no matching record silently gets the higher, non-individual rate
   *  (see domain/tds/tds_computer.is_company_pan), and this is the one place
   *  the CA is told which limb landed and on what basis. */
  rate_basis: string;
  /** The payee's year before this payment: what was already paid and what was already withheld. NULL when a supplier is named and the
   *  person asking may not read purchase documents (the year includes the supplier's bills), which is "not shown", never nil (POST-A-078). */
  fy_prior_taxable_paise: number | null;
  fy_prior_tds_paise: number | null;
  /** Whether the server ADDED UP the payee's earlier typed payments of the year against the section's yearly threshold before it answered (POST-A-078). True only
   *  when the register was asked, the payee has a usable PAN to be looked up by (not blank, not a placeholder such as PANNOTAVBL, not text that is not a PAN), the
   *  financial year's rates are confirmed (an unconfirmed year gets the `resident_tds_rates_not_verified` gap instead) and the section has an aggregate at all
   *  (s.194B tests one transaction; s.194I adds up a month, which `aggregate_period` says). False otherwise, and a nil is then "not tested" and never "none". A
   *  server that predates it sends no key, which is not true either: only `true` lets a screen say the year's total is below a threshold. */
  aggregate_tested?: boolean;
  /** "year", or "month" for s.194I's rent, whose limit is a month's (POST-A-723): what the prior figures were added up over and what the
   *  sentences name. Absent from a server that predates it, which is "year". */
  aggregate_period?: "year" | "month";
  /** How a section 194J year was counted for a payee typed with a PAN and no supplier (POST-A-722); a supplier's `why` says it already. */
  aggregate_note?: string | null;
  /** Where a supplier is named, the bill path's own sentence about this charge: the year it was charged on, a s.197 certificate, a
   *  s.194A class (`services/vendor_tds.resolve_resident_tds`). NULL where none is named; absent from a server that predates it. */
  why?: string | null;
  /** The tax due at this payment (the year's, or the month's for rent) that is more than the payment itself, so is not withheld here (the next payment or bill
   *  credits what was). 0 when the payment covers it; NULL where a supplier's year is not shown to the person asking (it gives the year
   *  back with the rate), which is "not shown", never nil. */
  shortfall_paise?: number | null;
  /** The supplier whose year this deduction is counted in: the one picked, or the one the server found by the PAN (exactly one active
   *  supplier of the client holds it). NULL when it is counted with the other deductions that name none. */
  supplier?: { id: string; name: string } | null;
  /** Why no supplier was found by the PAN although one or more of the client's suppliers hold it: two hold it, the only holder is
   *  non-resident (s.195 is worked on a bill), or every holder is inactive. NULL otherwise, a picked supplier included. */
  supplier_note?: string | null;
  /** The payment code a 2025-Act statement will put on this row, or why it has none yet (POST-B-133). All null before 01-04-2026. */
  payment_code?: { code: string | null; gap: string | null; assumption: string | null };
  gaps: string[];
  gap_messages: string[];
};

export type RecordedDeduction = Record<string, unknown> & {
  id?: string;
  explain?: DeductionExplain;
};

/** Record a deduction. THE RATE AND THE TAX ARE NOT SENT — they are the
 *  engine's answers (IT Act Chapter XVII-B), resolved server-side from the
 *  section, the amount, the payee's PAN and the year's running aggregate.
 *
 *  This replaces a browser-side `Math.round(gross * rate / 100)` against a
 *  hardcoded table that had §194D and §194H at 5% where the statute says 2%,
 *  §194C flat at the company rate, §194Q on the whole sum instead of the
 *  excess, and no threshold on anything. */
export async function createTdsDeduction(body: {
  client_id: string;
  /** The supplier the payment was made to (POST-A-078). Its name and PAN are taken from its record, and the payment is counted in its
   *  year of purchase bills, advances and typed deductions. Omitted, the server looks for the one active supplier holding the PAN. */
  vendor_id?: string | null;
  deductee_name: string;
  deductee_pan?: string | null;
  section: string;
  payment_amount_paise: number;
  transaction_date: string;
  /** One of the section's `payment_kinds`, or nothing said. For a section 194A payment it also decides which limit applies. */
  payment_kind?: string | null;
  nature_of_payment?: string | null;
  challan_no?: string | null;
  notes?: string | null;
}): Promise<RecordedDeduction> {
  const resp = await authedFetch<RecordedDeduction>("/api/tds-workspace/deductions", {
    method: "POST",
    body: JSON.stringify(body),
  });
  if (!resp.success) throw new Error(resp.error ?? "Could not record the deduction");
  return resp.data;
}

/** What WOULD be deducted, without recording anything.
 *
 *  Uses the SAME server function as the save, so the figure a CA approves is
 *  the figure that lands. Deliberately NOT computeTdsAmount(): that endpoint
 *  has no place for the year's running aggregate, so it always answers as
 *  though this were the payee's first payment — and on the entry that crosses
 *  a §194C/§194H/§194J aggregate threshold that is the whole difference. */
export async function previewTdsDeduction(body: {
  client_id: string;
  vendor_id?: string | null;
  deductee_name: string;
  deductee_pan?: string | null;
  section: string;
  payment_amount_paise: number;
  transaction_date: string;
  payment_kind?: string | null;
}): Promise<{
  tds_rate_pct: number;
  tds_paise: number;
  quarter: string;
  financial_year: string;
  explain: DeductionExplain;
}> {
  const resp = await authedFetch<{
    tds_rate_pct: number; tds_paise: number; quarter: string;
    financial_year: string; explain: DeductionExplain;
  }>("/api/tds-workspace/deductions/preview", {
    method: "POST",
    body: JSON.stringify(body),
  }, "read");
  if (!resp.success) throw new Error(resp.error ?? "Could not compute the deduction");
  // The screen reads `explain.applies` and `explain.fy_prior_tds_paise`: a preview without its explanation is no preview (POST-A-149).
  const shaped = objectOrNull<typeof resp.data>(resp.data);
  if (!shaped || !objectOrNull(shaped.explain)) throw new Error("The deduction preview came back in a shape this screen cannot read.");
  // `explain.gap_messages` is a list the screen maps over (POST-A-360): it is defaulted here, where the answer is read.
  return { ...shaped, explain: { ...shaped.explain, gap_messages: Array.isArray(shaped.explain.gap_messages) ? shaped.explain.gap_messages : [] } };
}

/** Correct a hand-entered deduction; the engine re-runs on whatever changed.
 *  A row that came from a purchase bill is refused server-side — it is rebuilt
 *  from the bill on every receive, so an edit here would silently revert. */
export async function updateTdsDeduction(
  id: string,
  body: Partial<{
    vendor_id: string | null;
    deductee_name: string;
    deductee_pan: string | null;
    section: string;
    payment_amount_paise: number;
    transaction_date: string;
    nature_of_payment: string | null;
    challan_no: string | null;
    notes: string | null;
  }>,
): Promise<RecordedDeduction> {
  const resp = await authedFetch<RecordedDeduction>(
    `/api/tds-workspace/deductions/${encodeURIComponent(id)}`,
    { method: "PATCH", body: JSON.stringify(body) });
  if (!resp.success) throw new Error(resp.error ?? "Could not update the deduction");
  return resp.data;
}

/** Remove a hand-entered deduction. Manager+ server-side (tds:write), the same
 *  tier migration 345 gives DELETE on the table. */
export interface CreateChallanInput {
  client_id: string;
  bsr_code: string;
  challan_date: string;      // YYYY-MM-DD
  /** The TOTAL that left the bank — the figure on the counterfoil. The three
   *  component fields below say how much of it was not tax; the server takes
   *  tax as the remainder, so omitting them is the old "all of it is TDS"
   *  behaviour rather than a different one. */
  amount_paise: number;
  challan_no: string;
  section: string;
  financial_year: string;
  quarter: string;           // 'Q1'..'Q4'
  surcharge_paise?: number;
  /** IT Act s.201(1A) interest paid on this challan. */
  interest_paise?: number;
  /** The s.234E late-filing fee, and any s.271H penalty. */
  penalty_paise?: number;
  /** Challan 281 minor head: 200 = paid over by the deductor, 400 = against a
   *  demand raised on regular assessment. Migration 037 defaulted it to '200'
   *  and nothing could send anything else. */
  minor_head?: "200" | "400";
}

/** The challan-281 worksheet for one DEDUCTION month — GET
 *  /api/tds-workspace/deposit-due. Rule 30(2) sets the due date; s.201(1A)(ii)
 *  the interest. Every figure is the server's; the browser formats and nothing
 *  else. */
export interface DepositDueSection {
  section: string;
  deductee_count: number;
  taxable_paise: number;
  tax_paise: number;
  deposited_paise: number;
  outstanding_paise: number;
  interest_paise: number;
  /** The same interest counted in 30-day periods, as the tribunals read s.201(1A) (POST-A-726 (3)). */
  interest_by_rulings_paise?: number;
  payable_paise: number;
  late_row_count: number;
  earliest_deduction_date: string | null;
  latest_deduction_date: string | null;
}

export interface DepositDueWorksheet {
  client_id: string;
  month: string;
  due_date: string;
  due_date_rule: string;
  /** The provision that charges the interest, in the month's own Act (POST-A-855). Absent from a server one deploy behind. */
  interest_rule?: string;
  as_at: string;
  sections: DepositDueSection[];
  totals: {
    deductee_count: number;
    taxable_paise: number;
    tax_paise: number;
    deposited_paise: number;
    outstanding_paise: number;
    interest_paise: number;
    interest_by_rulings_paise?: number;
    payable_paise: number;
    late_row_count: number;
  };
  covers: string;
  /** Why the 30-day figure is shown beside the calendar one, with the rulings (POST-A-726 (3)). */
  interest_by_rulings_note?: string;
  statutory_gaps: { kind: string; message: string; deductees: string[] }[];
  /** POST-A-945: the tax the client's old books deducted in the month, which is not in this worksheet. */
  old_books_note?: string | null;
  /** What is payable now in the groups that may share a challan, with their major head (POST-A-904). Absent from a server one deploy behind. */
  challan_groups?: {
    residence: string; payee_kind: string; label: string; major_head: string;
    outstanding_paise: number; interest_paise: number; payable_paise: number;
    sections: { section: string; outstanding_paise: number; interest_paise: number; payable_paise: number }[];
  }[];
  challan_note?: string | null;
  not_placed_on_a_challan?: { payable_paise: number; payees: string[]; message: string } | null;
}

export async function fetchDepositDue(
  clientId: string, month: string,
): Promise<DepositDueWorksheet> {
  const resp = await authedFetch<DepositDueWorksheet>(
    `/api/tds-workspace/deposit-due?client_id=${encodeURIComponent(clientId)}` +
    `&month=${encodeURIComponent(month)}`);
  if (!resp.success) throw new Error(resp.error ?? "Could not work out what is due");
  // The panel reads `sections.length`, `statutory_gaps.map` and the totals: an answer that is not a worksheet (a list, an error envelope
  // from a deploy that is behind this screen) used to take the whole TDS screen down with a read of undefined (POST-A-149, found by
  // driving the Challans tab in a browser, PRE-A-015).
  const shaped = objectWithLists<DepositDueWorksheet>(resp.data, "sections", "statutory_gaps");
  if (!shaped || !objectOrNull(shaped.totals)) throw new Error("The deposit worksheet came back in a shape this screen cannot read.");
  return shaped;
}

/** The upload pack for one quarterly statement (POST-A-476), as `domain/tds/statement_pack` serves it: how the statement is furnished
 *  on the department's side, its due date in force, the fee, who must go electronic, the correction route, and what no source confirms.
 *  Every sentence is the server's; this screen only lays them out. */
export interface TdsStatementPack {
  financial_year: string; quarter: string; routing_key: string; form: string; statute: string; due_date: string;
  fee: string; steps: { text: string; source: string }[]; who_must_go_electronic: string; correction: string;
  not_confirmed: string | null; file_built: boolean; ca_review_required: true;
}

export async function fetchTdsStatementPack(financialYear: string, quarter: string, routingKey: string): Promise<TdsStatementPack> {
  const resp = await authedFetch<TdsStatementPack>(
    `/api/tds-workspace/statement-pack?financial_year=${encodeURIComponent(financialYear)}` +
    `&quarter=${encodeURIComponent(quarter)}&routing_key=${encodeURIComponent(routingKey)}`);
  if (!resp.success) throw new Error(resp.error ?? "Could not read how this statement is furnished");
  const shaped = objectWithLists<TdsStatementPack>(resp.data, "steps");
  if (!shaped || typeof shaped.due_date !== "string") throw new Error("The statement pack came back in a shape this screen cannot read.");
  return shaped;
}

/** Record an ITNS 281 deposit. IT Act s.200(1).
 *
 *  Through the API, not PostgREST: the server validates the payment date
 *  against a locked period, writes the audit-log entry and logs the client
 *  timeline event. The /tds Challans tab had no writer at all — the modal
 *  pushed a row into React state and the endpoint had no caller (TDS-15). */
export async function createTdsChallan(input: CreateChallanInput): Promise<RecordedChallan> {
  const resp = await authedFetch<RecordedChallan>("/api/tds-workspace/challans", {
    method: "POST", body: JSON.stringify(input),
  });
  if (!resp.success) throw new Error(resp.error ?? "Could not record the challan");
  return resp.data;
}

/** What became of the monthly deposit obligations on the compliance calendar when a challan was recorded. The server answers it
 *  with the challan (`POST /challans`); the sentence in `message` is the server's and is shown as written. */
export interface CalendarAnswer {
  state: "closed" | "not_closed" | string;
  closed?: boolean;
  /** The month the answer is about, `YYYY-MM`; absent for an answer about the whole call. */
  month?: string | null;
  message: string;
  /** Somebody has something to do about it (a month left open): the server's judgement, so the screen draws attention from it. */
  needs_action?: boolean;
  filed_on?: string;
  reference?: string;
}

/** tds_challans as migration 037 defines it. */
export interface RecordedChallan {
  id: string;
  bsr_code: string;
  challan_no: string;
  payment_date: string;
  total_paise: number;
  /** The TAX part only — total less surcharge, interest and penalty. */
  tds_paise: number;
  surcharge_paise?: number;
  interest_paise?: number;
  penalty_paise?: number;
  minor_head?: string;
  financial_year: string;
  quarter: string;
  section: string | null;
  status: "deposited" | "matched" | "unmatched";
  /** Present on the answer to recording a challan: the monthly deposit obligations it closed or left open, and why. */
  compliance_obligations?: CalendarAnswer[];
}

/** One deduction's standing in the challan register (`GET /deposit-state`). A row is its state and only what is true of it besides: a
 *  key is absent when it says nothing. The labels and the generic sentences are the server's and come once, in `legend`. */
export type DepositStateKind = "deposited" | "part" | "not_deposited" | "not_recorded" | "nil" | "salary" | "undated";

export interface DeductionDepositState {
  state: DepositStateKind;
  /** The server's sentence about THIS row (a part's rupees; a challan dated before the tax). Absent: read the state's own sentence
   *  from `legend`. */
  detail?: string;
  /** For a not-deposited row: whether its deposit is late and by when ("Was due on 7 Jul 2025." / "Not due yet: due by 7 Jul 2026."). */
  due_note?: string;
  /** The deposit of a part or not-deposited row fell due before today (IST). Absent: it did not, or no date was judged. */
  overdue?: boolean;
  /** A challan that covers some of the row was paid after the date it fell due (the register's first-in-first-out order). */
  paid_late?: boolean;
  /** The serials of the challans that paid it. */
  challans?: string[];
  /** A challan that covers some of the row is dated before the tax was deducted (the register matches by order, not by date). */
  dated_before?: boolean;
}

/** The server's words for a state, sent once per answer. */
export interface DepositStateWords {
  label: string;
  sentence: string;
}

/** A thing the register itself shows that a reader of its figures should know (a challan recorded twice, a challan against a
 *  demand, a challan larger than its quarter's deductions). The sentence is the server's. */
export interface DepositStateWarning {
  code: string;
  message: string;
}

export interface TdsDepositState {
  client_id: string;
  /** The database's figure; null when it could not be read (the rows below are still answered). */
  position: {
    /** Tax deducted and not yet deposited, in quarters for which a challan is recorded. */
    undeposited_paise: number;
    /** Tax deducted in quarters for which NO challan is recorded: this product cannot say whether it was deposited. */
    not_recorded_paise: number;
    /** False when the figure above judges nothing (tax was deducted and no quarter of it has a challan recorded): show no figure. */
    figure_known: boolean;
    /** The server's one line on what the figure was judged against. */
    basis: string;
    /** The server's sentence about the second figure; null when there is none. */
    caveat: string | null;
  } | null;
  /** Everything deducted for the client, whatever the section, with surcharge and cess. */
  totals: { deducted_paise: number };
  /** Keyed by deduction id. */
  deductions: Record<string, DeductionDepositState>;
  legend: Record<DepositStateKind, DepositStateWords>;
  warnings: DepositStateWarning[];
  /** What was read to answer: "15 deductions and 6 challans of this client." */
  read: string;
}

/** What became of a client's tax deductions, from the challan register: the deposit position the cards show and each deduction's
 *  state. The browser computes none of it. */
export async function fetchTdsDepositState(clientId: string): Promise<TdsDepositState> {
  const resp = await authedFetch<TdsDepositState>(
    `/api/tds-workspace/deposit-state?client_id=${encodeURIComponent(clientId)}`);
  if (!resp.success) throw new Error(resp.error ?? "Could not read the deposit position");
  // The screen reads `warnings.length` and indexes `deductions` and `legend` by key (POST-A-149).
  const shaped = objectWithLists<TdsDepositState>(resp.data, "warnings");
  if (!shaped || !objectOrNull(shaped.deductions) || !objectOrNull(shaped.legend)) {
    throw new Error("The deposit position came back in a shape this screen cannot read.");
  }
  return shaped;
}

// ── A client's register, as windows the server cuts and counts ─────────────────────────────────────────────────────────

/** A window of one of a client's TDS lists and the figures the screen shows over ALL of them (`apps/api/services/
 *  tds_register_lists_service.py`). `figures` is the `totals` of the deductions and the `counts` of the returns and the
 *  certificates; a challan window has none. The browser adds nothing up. */
export interface TdsListWindow<T, F> {
  rows: T[];
  hasMore: boolean;
  limit: number;
  maxLimit: number;
  figures: F | null;
}

export interface TdsDeductionTotals { count: number; payment_amount_paise: number; tds_paise: number }
export interface TdsReturnCounts { not_filed: number; filed: number; overdue: number; total: number }
export interface TdsCertificateCounts { pending: number; total: number }

async function readTdsWindow<T, F>(path: string, rowsField: string, figuresField: string | null, what: string): Promise<TdsListWindow<T, F>> {
  const resp = await authedFetch<unknown>(`${path}${path.includes("?") ? "&" : "?"}limit=${TDS_REGISTER_WINDOW_MAX}`);
  if (!resp.success) throw new Error(resp.error ?? `Could not read the ${what}`);
  const win = readWindow<T>(resp.data, rowsField, TDS_REGISTER_WINDOW_MAX);
  if (!win) throw new Error(`The ${what} came back in a form this screen cannot read.`);
  const raw = resp.data as Record<string, unknown> | null;
  const figures = figuresField && raw && !Array.isArray(raw) ? ((raw[figuresField] as F | undefined) ?? null) : null;
  return { rows: win.rows, hasMore: win.hasMore, limit: win.limit, maxLimit: win.maxLimit, figures };
}

const clientQuery = (clientId: string) => `client_id=${encodeURIComponent(clientId)}`;

/** A recorded challan tied to no ledger entry, as the worklist shows it (`GET /api/tds-workspace/challans/unlinked`). */
export interface UnlinkedChallan {
  id: string;
  client_id: string;
  client_name: string | null;
  challan_no: string | null;
  section: string | null;
  total_paise: number;
  payment_date: string | null;
  financial_year: string | null;
  quarter: string | null;
  /** Indian days since the payment, or null when the challan carries no date the server can read. */
  days_since_payment: number | null;
  /** The server's judgement that the challan has waited longer than `longWaitDays` for an entry. */
  waiting_long: boolean;
}

/** The oldest challans with no ledger entry across the caller's clients, and the figures over ALL of them. The server decides which clients the
 *  caller sees and does the counting; the browser adds nothing up (POST-A-272). */
export interface UnlinkedChallans {
  rows: UnlinkedChallan[]; hasMore: boolean; total: number; totalPaise: number;
  /** The server's threshold in Indian days and how many of ALL the untied challans have passed it. */
  longWaitDays: number; totalWaitingLong: number;
}

export async function listUnlinkedTdsChallans(limit = 25): Promise<UnlinkedChallans> {
  const resp = await authedFetch<unknown>(`/api/tds-workspace/challans/unlinked?limit=${limit}`);
  if (!resp.success) throw new Error(resp.error ?? "Could not read the challans that are tied to no ledger entry");
  const win = readWindow<UnlinkedChallan>(resp.data, "challans", limit);
  const raw = objectOrNull<{ total_unlinked?: unknown; total_unlinked_paise?: unknown; long_wait_days?: unknown; total_waiting_long?: unknown }>(resp.data);
  const total = Number(raw?.total_unlinked);
  const totalPaise = Number(raw?.total_unlinked_paise);
  const longWaitDays = Number(raw?.long_wait_days);
  const totalWaitingLong = Number(raw?.total_waiting_long);
  if (!win || !raw || ![total, totalPaise, longWaitDays, totalWaitingLong].every(Number.isFinite)) {
    throw new Error("The list of challans with no ledger entry came back in a form this screen cannot read.");
  }
  return { rows: win.rows, hasMore: win.hasMore, total, totalPaise, longWaitDays, totalWaitingLong };
}

/** A client's deductions, latest first. `financialYear` asks for that year's rows only (and the totals over them): a client whose register
 *  passes the ceiling reaches the older years this way (POST-A-294). Null or omitted is every year. */
export const listTdsDeductions = (clientId: string, financialYear: string | null = null) =>
  readTdsWindow<Record<string, unknown>, TdsDeductionTotals>(
    `/api/tds-workspace/deductions?${clientQuery(clientId)}${financialYear ? `&financial_year=${encodeURIComponent(financialYear)}` : ""}`,
    "deductions", "totals", "deductions");
export const listTdsChallans = (clientId: string) =>
  readTdsWindow<Record<string, unknown>, never>(`/api/tds-workspace/challans?${clientQuery(clientId)}`, "challans", null, "challans");
export const listTdsReturns = (clientId: string) =>
  readTdsWindow<Record<string, unknown>, TdsReturnCounts>(`/api/tds-workspace/returns?${clientQuery(clientId)}`, "returns", "counts", "returns");
export const listTdsCertificates = (clientId: string) =>
  readTdsWindow<Record<string, unknown>, TdsCertificateCounts>(`/api/tds-workspace/certificates?${clientQuery(clientId)}`, "certificates", "counts", "certificates");

/** What the server says of a retracted challan: which one went, the obligations it reopened (the months it closed, when the caller may
 *  approve Compliance), the calendar sentence (which months were reopened, which still read filed and why), and the sentence about a
 *  TDS statement for the quarter that is already recorded as filed. */
export interface RetractedChallan {
  retracted: string;
  challan_no: string | null;
  payment_date: string | null;
  total_paise: number | null;
  calendar_note: string | null;
  /** The monthly deposit obligations this retraction reopened (the months the challan closed, for a caller who may approve Compliance). */
  reopened_obligation_ids: string[];
  /** Set when the quarter's TDS statement is recorded as filed: retracting changes the register and not that statement. */
  statement_note: string | null;
}

/** Retract a challan recorded in error (`POST /challans/{id}/retract`, Manager and above). The reason is required and is kept with the
 *  whole challan in the audit log; the server's refusal (no reason, locked year, already gone) is thrown as written. */
export async function retractTdsChallan(id: string, reason: string): Promise<RetractedChallan> {
  const resp = await authedFetch<RetractedChallan>(
    `/api/tds-workspace/challans/${encodeURIComponent(id)}/retract`, { method: "POST", body: JSON.stringify({ reason }) });
  if (!resp.success) throw new Error(resp.error ?? "Could not retract the challan");
  return resp.data;
}

/** One ledger entry that could have paid a challan, with the server's sentence for why it is offered (POST-A-272). */
export interface ChallanLedgerCandidate {
  journal_entry_id: string;
  entry_date: string;
  reference_no: string | null;
  narration: string | null;
  /** What the entry debited to the TDS Payable account the challan's section belongs to. */
  liability_debit_paise: number;
  /** What left the bank on that entry: the figure a challan is matched on. */
  entry_total_paise: number;
  days_apart: number;
  grade: "exact" | "near";
  reason: string;
}

/** `GET /challans/{id}/ledger-candidates`: the entries inside a week of the payment date that debited the right TDS Payable account, best
 *  first. `gap` is the server's sentence when it could not look (no such account, no payment date); `journal_entry_id` is set when the
 *  challan is already tied. Nothing is tied by reading this. */
/** A tied challan's entry, as the server read it: `live`, `reversed`, `deleted`, `missing` (no such entry of this client) or `unknown` (the
 *  ledger could not be read). `label` is what the Ledger column says and `note` what the CA is told to do (null for a live link). */
export interface ChallanLedgerLink {
  state: "live" | "reversed" | "deleted" | "draft" | "reversal" | "missing" | "unknown" | "not_debiting";
  label: string;
  note: string | null;
}

export interface ChallanLedgerCandidates {
  challan_id: string;
  account_name: string;
  window_days: number;
  journal_entry_id: string | null;
  /** Whether the entry the challan is tied to still records the payment, in the server's words (null when the challan is not tied). */
  ledger_link: ChallanLedgerLink | null;
  candidates: ChallanLedgerCandidate[];
  gap: string | null;
}

export async function fetchChallanLedgerCandidates(id: string): Promise<ChallanLedgerCandidates> {
  const resp = await authedFetch<unknown>(`/api/tds-workspace/challans/${encodeURIComponent(id)}/ledger-candidates`);
  if (!resp.success) throw new Error(resp.error ?? "Could not look for the ledger entry");
  const shaped = objectWithLists<ChallanLedgerCandidates>(resp.data, "candidates");
  if (!shaped) throw new Error("The server's answer about the ledger entries could not be read");
  return shaped;
}

/** Tie a recorded challan to the ledger entry that paid it (`POST /challans/{id}/link-payment`, tds:compute). A LINK, never a
 *  posting. The server's refusal (the entry is another client's, does not debit the right account, is already another challan's) is
 *  thrown as written. */
export async function linkChallanPayment(id: string, journalEntryId: string): Promise<{ challan_id: string; journal_entry_id: string }> {
  const resp = await authedFetch<{ challan_id: string; journal_entry_id: string }>(
    `/api/tds-workspace/challans/${encodeURIComponent(id)}/link-payment`,
    { method: "POST", body: JSON.stringify({ journal_entry_id: journalEntryId }) });
  if (!resp.success) throw new Error(resp.error ?? "Could not tie the challan to the ledger entry");
  return resp.data;
}

/** Take back the link (`POST /challans/{id}/unlink-payment`). The challan and the entry are untouched. */
export async function unlinkChallanPayment(id: string): Promise<void> {
  const resp = await authedFetch<{ challan_id: string }>(
    `/api/tds-workspace/challans/${encodeURIComponent(id)}/unlink-payment`, { method: "POST" });
  if (!resp.success) throw new Error(resp.error ?? "Could not take back the link");
}

export async function deleteTdsDeduction(id: string): Promise<void> {
  const resp = await authedFetch<{ deleted: string }>(
    `/api/tds-workspace/deductions/${encodeURIComponent(id)}`, { method: "DELETE" });
  if (!resp.success) throw new Error(resp.error ?? "Could not delete the deduction");
}

// ── Supabase Queries ───────────────────────────────────────────────────────

export async function getTDSReturns(clientId: string): Promise<TDSReturn[]> {
  const sb = getSupabaseClient();
  const firmId = await getFirmId();
  const { data, error } = await sb
    .from("tds_returns")
    .select("*")
    .eq("firm_id", firmId)
    .eq("client_id", clientId)
    .order("financial_year", { ascending: false });
  if (error) throw new Error(error.message);
  return (data ?? []) as unknown as TDSReturn[];
}

/* getTDSDeductions / getTDSChallans ARE GONE TOO, for the same reason.
 *
 * Both read a table straight out of the browser over PostgREST, so `rbac()`
 * never ran on either, and both existed only to feed the browser-side return
 * assembly above. The from-books payload carries the deductees AND the
 * challans the server actually matched, which is the figure the CA needs:
 * what a challan list shows is what was DEPOSITED, and pairing it with a
 * deduction is `domain/tds/challan_mapping.py`'s job, not a screen's. */

/** Status transitions go through the backend (PATCH /returns/{id}/status)
 * rather than writing tds_returns directly from the browser — the backend
 * enforces the explicit CA-confirmation gate, requires a PRN before "filed",
 * and records an audit-log entry + timeline event that a direct Supabase
 * write from here would silently skip. */
export async function approveTDSReturn(returnId: string, recordAnyway = false): Promise<void> {
  const resp = await authedFetch(`/api/tds-workspace/returns/${returnId}/status`, {
    method: "PATCH",
    body: JSON.stringify({ status: "ca_approved", ca_approved: true, ...(recordAnyway ? { acknowledge_incomplete: true } : {}) }),
  });
  if (!resp.success) throw refusalOf(resp, "Approval failed");
}

/** The server holds a statement back as incomplete (no deductees recorded, or its quarter not yet over) and says the CA may record
 *  it anyway (POST-A-402). `message` is the server's own sentence. Nothing is sent again until the CA presses "Record it anyway",
 *  which calls the same function with `recordAnyway`; the flag is never sent on a first press and never by the code itself. */
export class StatementIncompleteError extends Error {
  readonly problems: string[];
  constructor(sentence: string, problems: string[]) {
    super(sentence);
    this.name = "StatementIncompleteError";
    this.problems = problems;
  }
}

/** The error for a refused status change: the typed one where the answer carries the marker that the CA may record over it, else
 *  the server's sentence as a plain error. */
function refusalOf(resp: { error?: string | null; data?: unknown }, fallback: string): Error {
  const marker = resp.data as { can_record_anyway?: unknown; incomplete?: unknown } | null | undefined;
  if (marker?.can_record_anyway === true && typeof resp.error === "string" && resp.error) {
    return new StatementIncompleteError(resp.error, Array.isArray(marker.incomplete) ? marker.incomplete.map(String) : []);
  }
  return new Error(resp.error ?? fallback);
}

/** Record the statement as filed, on the day the CA states (YYYY-MM-DD, the date on the portal's receipt). The server
 *  requires it and never defaults it, closes the calendar's obligation for the quarter itself, and answers with what
 *  became of it; the caller shows `obligationNote` of the returned data and decides nothing. */
export async function markTDSFiled(
  returnId: string, prn: string, ackNumber: string, filingDate: string, recordAnyway = false,
): Promise<{ calendarNote: string | null }> {
  const resp = await authedFetch(`/api/tds-workspace/returns/${returnId}/status`, {
    method: "PATCH",
    body: JSON.stringify({
      status: "filed", ca_approved: true, prn, ack_number: ackNumber || null, filing_date: filingDate,
      ...(recordAnyway ? { acknowledge_incomplete: true } : {}),
    }),
  });
  if (!resp.success) throw refusalOf(resp, "Failed to mark as filed");
  return { calendarNote: obligationNote(resp.data) };
}

/** Save a computed statement — through the API, under the ROUTING KEY.
 *
 *  TWO THINGS WERE WRONG WITH THE VERSION THIS REPLACES.
 *
 *  It upserted `tds_returns` over PostgREST, so `rbac("tds","compute")` never
 *  ran and neither did the backend's own period-lock check or its deductee-PAN
 *  validation — the same shape as the GST "record as filed" write CLAUDE.md
 *  records, where a filed return did not lock its period because the browser
 *  wrote the row itself.
 *
 *  And it wrote `return_type: payload.form`. `form` is the number the
 *  PERIOD's Act uses — `"140"` for a FY 2026-27 26Q — while `return_type` is
 *  a routing column whose CHECK (migration 037) accepts only 24Q/26Q/27Q/27EQ.
 *  So from 1 April 2026 every save from this screen was rejected by the
 *  database and the CA saw "Failed to save TDS return" with no way to tell
 *  why (TDS-18). The key is passed explicitly now, and `CreateReturnRequest`
 *  constrains it to those four so a caller cannot reintroduce the confusion.
 *
 *  `status` is not sent: the endpoint creates at "pending" and the transition
 *  to prepared / approved / filed goes through `/returns/{id}/status`, which
 *  is where the PRN and acknowledgement are captured. */
export async function saveTDSReturn(
  clientId: string,
  returnType: TDSReturnType,
  payload: TDSReturnPayload,
): Promise<string> {
  const resp = await authedFetch<{ id: string }>("/api/tds-workspace/returns", {
    method: "POST",
    body: JSON.stringify({
      client_id: clientId,
      return_type: returnType,
      quarter: payload.quarter,
      financial_year: payload.financial_year,
      deductee_details: payload.deductees,
      total_deductions_paise: payload.total_tds_deducted_paise,
      total_deposits_paise: payload.total_tds_deposited_paise,
      deductee_count: payload.deductee_count,
      validation_errors: payload.validation_errors,
    }),
  });
  if (!resp.success || !resp.data?.id) {
    const detail = (resp as unknown as { detail?: unknown }).detail;
    throw new Error(
      resp.error
      ?? (typeof detail === "string" ? explainMfaRefusal(detail) : undefined)
      ?? "Failed to save TDS return",
    );
  }
  return resp.data.id;
}

export function downloadTDSJSON(payload: TDSReturnPayload): void {
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `TDS_${payload.form}_${payload.financial_year}_${payload.quarter}_${payload.tan}.json`;
  a.click();
  URL.revokeObjectURL(url);
}

// ── Helpers ────────────────────────────────────────────────────────────────

/* computeDueDate IS GONE — it was a statutory rule kept in the browser.
 *
 * Rule 31A(2)'s quarterly due dates live in
 * `services/compliance_engine.tds_return_due_date`, which is the authority
 * (CLAUDE.md), and `routers/tds_workspace.create_return` derives the stored
 * `due_date` from it. This copy existed only because `saveTDSReturn` wrote
 * the row itself; the row now comes from the server, which knows the rule. */

export function currentFinancialYear(): string {
  return currentFinancialYearLabel();
}

export function currentQuarter(): TDSQuarter {
  const mo = Number(todayIstISO().slice(5, 7));          // India's month, not the browser's (POST-A-404)
  if (mo >= 4 && mo <= 6) return "Q1";
  if (mo >= 7 && mo <= 9) return "Q2";
  if (mo >= 10 && mo <= 12) return "Q3";
  return "Q4";
}
