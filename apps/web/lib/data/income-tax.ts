/**
 * Income Tax data layer — ITR computation via backend engine.
 * IT Act 1961 — all amounts in paise (integer arithmetic).
 *
 * # CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to Income Tax Portal
 */
import { getSupabaseClient } from "@/lib/supabase/client";
import { currentFinancialYearLabel } from "@/lib/dateMath";
import { objectOrNull, objectWithLists } from "@/lib/api/shape";
import { api, errorMessage } from "@/lib/api";
import { fetchBounded, jsonPlain, type Doing } from "@/lib/api/failureSentence";
import type { Body, Data } from "@/lib/api/contract";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// ── Types ──────────────────────────────────────────────────────────────────

export interface S80CInput {
  ppf_paise?: number;
  elss_paise?: number;
  lic_paise?: number;
  nsc_paise?: number;
  home_loan_principal_paise?: number;
  tuition_fees_paise?: number;
  fd_5yr_paise?: number;
  sukanya_samriddhi_paise?: number;
  ulip_paise?: number;
}

export interface S80DInput {
  self_family_premium_paise?: number;
  self_family_is_senior: boolean;
  parents_premium_paise?: number;
  parents_is_senior: boolean;
  /** A preventive health check-up: ₹5,000 for both sides together, inside each side's ceiling (§80D(2A)). */
  self_family_preventive_paise?: number;
  parents_preventive_paise?: number;
  /** Medical expenditure on a senior citizen with no policy, in the same ceiling as the premium. */
  self_family_medical_paise?: number;
  parents_medical_paise?: number;
}

export interface Donation80G {
  description: string;
  amount_paise: number;
  deduction_pct: 100 | 50;
  /** IT Act s.80G's four categories are the PRODUCT of two independent facts
   *  about the donee, and only the percentage was ever sent — so every
   *  donation was deducted at its percentage with no ceiling. s.80G(4) caps
   *  donations in the residual category at 10% of adjusted gross total income.
   *
   *  Omitted, the backend defaults it to true (subject to the limit), which is
   *  the residual category the section itself puts an unlisted donee in and
   *  the direction that cannot over-claim. A donee s.80G(4) does not name — the
   *  PM National Relief Fund and its neighbours — must be marked false. */
  subject_to_qualifying_limit: boolean;
  /** s.80G(5D) bars a deduction for a cash donation over Rs 2,000. Omitted OR
   *  null means "the CA did not say", which the backend allows while warning —
   *  a zero for "paid by cheque" and a zero for "nobody stated the mode" are
   *  not the same number. null is accepted as well as omission because the
   *  screen holds the tri-state as a value, and `undefined` would be dropped
   *  by JSON.stringify in a way that reads as an oversight rather than a
   *  recorded "not stated". Pydantic's Optional[bool] takes both. */
  paid_in_cash?: boolean | null;
}

export interface HRAInput {
  basic_salary_paise: number;
  hra_received_paise: number;
  rent_paid_paise: number;
  is_metro: boolean;
}

export interface ComputeITRRequest {
  /** Financial year e.g. "2025-26" — omit to default to the current FY. */
  fy?: string;
  gross_salary_paise?: number;
  other_income_paise?: number;
  /** The dividend inside other income. Left out where it is not known: nil is an answer. */
  dividend_income_paise?: number;
  house_property_income_paise?: number;
  business_income_paise?: number;
  capital_gains_stcg_paise?: number;
  capital_gains_ltcg_paise?: number;
  capital_gains_ltcg_other_paise?: number;
  exempt_income_paise?: number;
  use_new_regime: boolean;
  is_senior_citizen: boolean;
  is_very_senior_citizen: boolean;
  is_resident: boolean;
  s80c?: S80CInput;
  nps_80ccd1b_paise?: number;
  /** Section 80CCD(2) — employer NPS contribution, available under BOTH
   * regimes (unlike every other Chapter VI-A deduction here). */
  employer_nps_80ccd2_paise?: number;
  is_government_employee: boolean;
  salary_for_80ccd2_paise?: number | null;
  s80d?: S80DInput;
  donations_80g?: Donation80G[];
  savings_interest_80tta_paise?: number;
  hra?: HRAInput;
  home_loan_interest_24b_paise?: number;
  other_deductions_paise?: number;
  tds_deducted_paise?: number;
  advance_tax_paid_paise?: number;
}

export interface ITRComputeResult {
  regime: "new" | "old";
  fy: string;
  rates_verified: boolean;
  income: {
    gross_total_paise: number;
    standard_deduction_paise: number;
    total_deductions_paise: number;
    deductions_not_used_paise?: number;
    taxable_income_paise: number;
  };
  deductions: {
    s80c_paise: number;
    s80ccd_paise: number;
    s80ccd2_paise: number;
    s80d_paise: number;
    s80g_paise: number;
    s80tta_paise: number;
    hra_paise: number;
    s24b_paise: number;
  };
  tax: {
    tax_before_cess_paise: number;
    rebate_87a_paise: number;
    surcharge_paise: number;
    cess_paise: number;
    total_tax_paise: number;
  };
  payable: {
    tds_and_advance_paise: number;
    net_payable_paise: number;
    is_refund: boolean;
  };
  warnings: string[];
  validation_errors: string[];
  ca_review_required: true;
}

export interface TaxPlanningRecord {
  id?: string;
  client_id: string;
  financial_year: string;
  gross_income_paise: number;
  ppf_paise?: number;
  elss_paise?: number;
  lic_paise?: number;
  nsc_paise?: number;
  home_loan_principal_paise?: number;
  tuition_fees_paise?: number;
  other_80c_paise?: number;
  hra_paise?: number;
  nps_80ccd_paise?: number;
  health_insurance_80d_paise?: number;
  home_loan_interest_24b_paise?: number;
  other_deductions_paise?: number;
  regime: "old" | "new";
  tax_paise?: number;
}

// ── API Calls ──────────────────────────────────────────────────────────────

/** Compute ITR via backend engine. All computation server-side. */
export async function computeITR(req: ComputeITRRequest): Promise<ITRComputeResult> {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  const token = session?.access_token;
  const res = await fetchBounded(`${API_BASE}/api/income-tax/compute`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(req satisfies Body<"POST /api/income-tax/compute">),
  }, "read");
  return readAnswer<ITRComputeResult>(res, "ITR computation error");
}

// ── Supabase Queries ───────────────────────────────────────────────────────

/** Save the client's Section 80 plan for the year through the server (POST-B-014): it changes the plan already saved, or saves a
 *  new one, after asking the permission and the client. The regime and the tax are the server's computation the planner showed. */
export async function saveTaxPlanningRecord(record: Omit<TaxPlanningRecord, "id">): Promise<string> {
  const res = await api.taxPlanning.save({ ...record });
  if (!res.success || !res.data?.plan?.id) throw new Error(res.error ?? "Failed to save tax planning record");
  return res.data.plan.id;
}

// ── Capital gains (R3.1b) ──────────────────────────────────────────────────
// Section 45/48/2(42A)/111A/112A/112/115BBH/50AA — all computed server-side
// by domain/income_tax/capital_gains_engine.py. Previously this file (and,
// separately and more consequentially, apps/web/app/income-tax/capital-gains/
// page.tsx's own inline logic) read/wrote the capital_gains table directly
// from the browser, computing gain_type/tax_rate_percent/indexed_cost_paise
// client-side with no server-side validation.

export type CapitalGainsAssetType = "equity" | "debt_mf" | "property" | "unlisted" | "vda" | "gold";
export type CapitalGainsRegisterAssetType =
  "equity_shares" | "mutual_funds" | "property" | "bonds" | "other" | "debt_mf" | "unlisted" | "vda" | "gold";

/** Who the assessee is. The second proviso to IT Act s.112(1)(a) lets a RESIDENT
 *  INDIVIDUAL OR HUF pay the lower of 12.5% without indexation and 20% with
 *  it, on immovable property acquired before 23-07-2024. A company, an LLP or
 *  a non-resident never gets that option. */
export type CapitalGainsAssesseeType =
  | "unspecified"
  | "resident_individual_huf"
  | "other";

export interface ComputeCapitalGainsRequest {
  asset_type: CapitalGainsAssetType | CapitalGainsRegisterAssetType;
  purchase_date: string;   // YYYY-MM-DD
  sale_date: string;       // YYYY-MM-DD
  purchase_cost_paise: number;
  sale_value_paise: number;
  /** What was spent wholly and exclusively on the sale (s.48(i)). `null`/omitted is NOT RECORDED and is asked for; 0 is that nothing was spent. */
  transfer_expense_paise?: number | null;
  /** Each improvement with the year it was made; a year left null is asked for where the tax with indexation is part of the answer. */
  improvements?: { cost_paise: number; financial_year: string | null }[];
  /** Left unspecified it is asked for where the option would charge less. */
  assessee_type?: CapitalGainsAssesseeType;
  /** IT-28. Whether the security is LISTED in a recognised stock exchange in
   *  India — the proviso to s.2(42A) gives it a 12-month holding period
   *  against 24 for everything else, and `asset_type` cannot carry it.
   *  A TRI-STATE: `null`/omitted means NOT RECORDED, and comes back as a question where the tax turns on it. */
  is_listed_security?: boolean | null;
  /** POST-A-719. Whether a bond is a notified zero coupon bond (s.2(48)). A
   *  TRI-STATE: `null`/omitted is NOT RECORDED and comes back as a question
   *  where it would change the answer. The register stores it too (migration
   *  851, POST-A-741). */
  is_zero_coupon_bond?: boolean | null;
  /** IT-19. Fair market value on 31-01-2018 of the WHOLE holding sold — not a
   *  per-share price. s.55(2)(ac) deems the cost of a s.112A asset acquired
   *  before 01-02-2018 to be the higher of the actual cost and the lower of
   *  this and the sale value. Omitted, it is asked for where the gain turns on it. */
  fmv_31_01_2018_paise?: number | null;
}

/** The server's working of one sale. While `questions` holds anything there is no figure: every field but `holding_months` is null or empty. */
export interface CapitalGainsComputeResult {
  questions: string[];
  holding_months: number;
  is_long_term: boolean | null;
  gain_type: "STCG" | "LTCG" | null;
  gain_paise: number | null;
  /** Null where the index of a year, or the year of an improvement, is not known. */
  indexed_cost_paise: number | null;
  gain_with_indexation_paise: number | null;
  /** Null for a gain taxed at the client's own slab rate (`is_at_slab_rate`), as the tax amounts are. */
  tax_rate_percent: number | null;
  tax_with_indexation_percent: number | null;
  /** Amounts pre-computed server-side — never re-derive tax_rate_percent
   * * gain_paise client-side (the backend rounds with integer round-half-up,
   * not float Math.round, so a client-side re-derivation could disagree by
   * a paise in edge cases). */
  tax_without_indexation_paise: number | null;
  tax_with_indexation_paise: number | null;
  tax_liability_paise: number | null;
  section_ref: string | null;
  note: string | null;
  is_at_slab_rate: boolean | null;
  /** The cost s.48 was actually computed on — the actual cost of acquisition,
   *  or the s.55(2)(ac) deemed cost where the substitution ran. */
  cost_of_acquisition_paise?: number | null;
  /** What selling it cost, as it came off the price; null on a crypto asset, where none of it is allowed. */
  transfer_expense_paise?: number | null;
  grandfathered_cost_is_applied?: boolean | null;
  grandfathering_working?: string[];
  /** NOT interchangeable, and rendered differently: `gaps` are choices the
   *  seller still has, `caveats` are settled reasons a section does not reach
   *  this transfer. */
  gaps?: string[];
  caveats?: string[];
  /** The server's sentence where an index year used is in its table but has not been read off its CBDT notification
   *  (POST-A-732); empty where both years were read. Shown beside the indexed cost, as given. */
  index_source_note?: string | null;
  /** The Cost Inflation Index used for each year; an asset bought before 2001-02 takes that year's. */
  cii_purchase?: number | null;
  cii_sale?: number | null;
}

export interface CapitalGainsRecord {
  id: string;
  client_id: string;
  asset_description: string;
  asset_type: CapitalGainsRegisterAssetType;
  purchase_date: string;
  sale_date: string;
  purchase_cost_paise: number;
  improvement_cost_paise: number;
  sale_value_paise: number;
  /** What selling it cost (s.48(i)). Null is not recorded, and there is then no gain. */
  transfer_expense_paise?: number | null;
  indexed_cost_paise: number | null;
  gain_type: "STCG" | "LTCG" | null;
  tax_rate_percent: number | null;
  /** The gain section 48 gives, worked out by the server on every read; null where the row cannot be read, or where `questions` says what it waits for. */
  gain_paise?: number | null;
  questions?: string[];
  transferred_asset_nature: TransferredAssetNature | null;
  /** Migration 402. Both nullable with no default and nothing back-filled —
   *  `null` is NOT RECORDED, never a guess. */
  is_listed_security: boolean | null;
  fmv_31_01_2018_paise: number | null;
  /** Migration 851. NULL is NOT RECORDED. */
  is_zero_coupon_bond: boolean | null;
  created_at: string;
}

async function _authHeaders(): Promise<Record<string, string>> {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  const token = session?.access_token;
  return { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) };
}

/**
 * The answer of a call, or the server's own sentence as the Error: the ONE reader of this module's answers (PRE-A-015, sixteenth slice; POST-A-382 for the rest).
 *
 * A refusal of the request model (a 422) or of the route (a 4xx) is FastAPI's `{"detail": …}` and has no `error` key, so a read of `error` with the status line as its fallback
 * showed the CA "Unprocessable Entity" over the sentence the server wrote (a challan with a six-digit BSR code, a deposit dated tomorrow sent by another caller), and fourteen of
 * the module's functions still did. A status that is not a success is read by lib/api's `errorMessage`, the one reader of it; the house envelope's `{success: false, error}` under a
 * 200 keeps its own `error`. A request that gets no answer, and an answer that is not JSON, are said in the product's words by `fetchBounded` and `jsonPlain` (POST-A-406) and never in the
 * browser's. `readAnswer` and `writeAnswer` differ only in what that sentence says is known: a read has no result, a write may or may not have gone through.
 */
async function answerOf<T>(res: Response, failed: string, doing: Doing): Promise<T> {
  if (!res.ok) throw new Error(await errorMessage(res));
  const json = await jsonPlain<{ success?: boolean; error?: string | null; data?: T } | null>(res, doing);
  if (!json?.success) throw new Error(json?.error ?? failed);
  return json.data as T;
}

/** The answer of a call that changes nothing (a list, a lookup, a compute that persists nothing), or the sentence as the Error (POST-A-382). */
function readAnswer<T>(res: Response, failed: string): Promise<T> {
  return answerOf<T>(res, failed, "read");
}

/** The answer of a call that writes: the same, and a page that is not the product's answer says that it is not known whether the change went through. */
function writeAnswer<T>(res: Response, failed: string): Promise<T> {
  return answerOf<T>(res, failed, "write");
}

/** Stateless capital-gains estimator — computes only, never persists. */
export async function computeCapitalGains(req: ComputeCapitalGainsRequest): Promise<CapitalGainsComputeResult> {
  const res = await fetchBounded(`${API_BASE}/api/income-tax/capital-gains/compute`, {
    method: "POST", headers: await _authHeaders(), body: JSON.stringify(req satisfies Body<"POST /api/income-tax/capital-gains/compute">),
  }, "read");
  return readAnswer<CapitalGainsComputeResult>(res, "Capital gains compute failed.");
}

export async function listCapitalGains(clientId: string): Promise<CapitalGainsRecord[]> {
  const res = await fetchBounded(`${API_BASE}/api/income-tax/capital-gains?client_id=${encodeURIComponent(clientId)}`, {
    headers: await _authHeaders(),
  }, "read");
  return (await readAnswer<CapitalGainsRecord[] | null>(res, "Failed to load capital gains.")) ?? [];
}

export interface CreateCapitalGainRequest extends ComputeCapitalGainsRequest {
  client_id: string;
  asset_description: string;
  asset_type: CapitalGainsRegisterAssetType;
  /** IT-19 — what was SOLD, in the vocabulary the s.54 family charges on.
   *  `asset_type` cannot carry it: 'property' covers both a residential house
   *  and a plot, and s.54 reaches one while s.54F reaches the other. Omitted
   *  is a real answer (not recorded) and the exemption working then refuses
   *  rather than guessing. */
  transferred_asset_nature?: TransferredAssetNature | null;
}

/** Computes AND persists a register entry — gain_type/tax_rate_percent/
 * indexed_cost_paise are computed server-side, never sent by the caller. */
export async function createCapitalGain(req: CreateCapitalGainRequest): Promise<CapitalGainsRecord> {
  const res = await fetchBounded(`${API_BASE}/api/income-tax/capital-gains`, {
    method: "POST", headers: await _authHeaders(), body: JSON.stringify(req satisfies Body<"POST /api/income-tax/capital-gains">),
  }, "write");
  return writeAnswer<CapitalGainsRecord>(res, "Failed to save capital gain.");
}

/** What selling the asset of one entry cost, on the entry itself: deleting it to add it again would take its section 54 claims with it. Null takes the answer back. */
export async function recordSellingCost(id: string, paise: number | null): Promise<Data<"PUT /api/income-tax/capital-gains/{record_id}/selling-cost">> {
  const res = await fetchBounded(`${API_BASE}/api/income-tax/capital-gains/${encodeURIComponent(id)}/selling-cost`, {
    method: "PUT", headers: await _authHeaders(),
    body: JSON.stringify({ transfer_expense_paise: paise } satisfies Body<"PUT /api/income-tax/capital-gains/{record_id}/selling-cost">),
  }, "write");
  return writeAnswer(res, "Failed to record what selling cost.");
}

export async function deleteCapitalGain(id: string): Promise<void> {
  const res = await fetchBounded(`${API_BASE}/api/income-tax/capital-gains/${encodeURIComponent(id)}`, {
    method: "DELETE", headers: await _authHeaders(),
  }, "write");
  await writeAnswer<unknown>(res, "Failed to delete capital gain.");
}

/** Cost Inflation Index table (Section 48, 2nd proviso) — fetched from the
 * backend so the reference display can never drift from the table the
 * engine actually computes with (see capital_gains_engine.py). */
export async function getCiiTable(): Promise<{ ciiByFy: Record<string, number>; latestVerifiedFy: string }> {
  const res = await fetchBounded(`${API_BASE}/api/income-tax/capital-gains/cii-table`, { headers: await _authHeaders() }, "read");
  const table = await readAnswer<{ cii_by_fy: Record<string, number>; latest_verified_fy: string }>(res, "Failed to load CII table.");
  return { ciiByFy: table.cii_by_fy, latestVerifiedFy: table.latest_verified_fy };
}

// ── s.54 / 54B / 54EC / 54F reinvestment exemption (IT-19) ──────────────────
// Everything here is READ from the backend. The four sections differ in ways
// that decide the figure — s.54F apportions on net consideration where s.54
// takes the lower of two amounts, s.54EC's Rs 50 lakh spans two financial
// years, s.54B reaches a short-term gain — and
// domain/income_tax/reinvestment_exemption.py is the one place that knows it.

export type ReinvestmentSection = "54" | "54B" | "54EC" | "54F";
export type AcquisitionKind = "purchase" | "construction" | "bonds";
export type TransferredAssetNature =
  "residential_house" | "agricultural_land" | "land_or_building" | "other";

export interface ReinvestmentSectionInfo {
  section: ReinvestmentSection;
  heading: string;
  reaches: TransferredAssetNature[];
  requires_long_term: boolean;
  new_asset: string;
  proportionate: boolean;
  cgas_available: boolean;
  invested_cap_paise: number | null;
  lock_in_years: number;
}

export interface ReinvestmentClaim {
  id: string | null;
  section: ReinvestmentSection;
  heading: string;
  new_asset_description: string | null;
  allowed: boolean;
  exemption_paise: number;
  amount_considered_paise: number;
  deadline: string | null;
  within_time: boolean | null;
  working: string[];
  /** Facts nobody recorded. A claim with a gap is NOT allowed — and the
   *  sentence says what to go and record. */
  gaps: string[];
  caveats: string[];
}

export interface CapitalGainExemption {
  /** Null while the sale itself waits for an answer: `gaps` says which. */
  gain_paise: number | null;
  total_exemption_paise: number;
  taxable_gain_paise: number | null;
  claims: ReinvestmentClaim[];
  gaps: string[];
  caveats: string[];
}

export interface ReinvestmentInput {
  section: ReinvestmentSection;
  new_asset_description: string;
  acquisition_kind?: AcquisitionKind | null;
  acquisition_date?: string | null;
  cost_paise?: number;
  cgas_deposit_paise?: number;
  cgas_deposit_date?: string | null;
  other_residential_houses_owned?: number | null;
  agricultural_use_two_years?: boolean | null;
  new_asset_transferred_on?: string | null;
  notes?: string | null;
}

export async function getReinvestmentSections(): Promise<{
  sections: ReinvestmentSectionInfo[];
  asset_natures: TransferredAssetNature[];
  acquisition_kinds: AcquisitionKind[];
}> {
  const res = await fetchBounded(`${API_BASE}/api/income-tax/capital-gains/sections`, {
    headers: await _authHeaders(),
  }, "read");
  const answer = await readAnswer<unknown>(res, "Failed to load the s.54 sections.");
  // A payload is not its lists until something has checked it: the screen reads `.length` of both the moment its Add Transaction dialog
  // opens, so a 200 that lacked one white-screened the page (found by driving the dialog against a stub that answered `{}`). The screen's
  // own fallback labels stand in for an empty list.
  const shaped = objectWithLists<{ sections: ReinvestmentSectionInfo[]; asset_natures: TransferredAssetNature[]; acquisition_kinds: AcquisitionKind[] }>(
    answer, "sections", "asset_natures", "acquisition_kinds");
  if (!shaped) throw new Error("The s.54 sections came back in a shape this screen cannot read.");
  return shaped;
}

export async function getCapitalGainExemption(recordId: string): Promise<CapitalGainExemption> {
  const res = await fetchBounded(
    `${API_BASE}/api/income-tax/capital-gains/${encodeURIComponent(recordId)}/exemption`,
    { headers: await _authHeaders() }, "read");
  const answer = await readAnswer<unknown>(res, "Failed to load the exemption working.");
  // The screen maps `caveats` and `gaps` and counts `claims` (POST-A-149).
  const shaped = objectWithLists<CapitalGainExemption>(answer, "claims", "gaps", "caveats");
  if (!shaped) throw new Error("The exemption working came back in a shape this screen cannot read.");
  return shaped;
}

export async function addReinvestment(recordId: string, req: ReinvestmentInput): Promise<{ id: string }> {
  const res = await fetchBounded(
    `${API_BASE}/api/income-tax/capital-gains/${encodeURIComponent(recordId)}/reinvestments`,
    { method: "POST", headers: await _authHeaders(), body: JSON.stringify(req satisfies Body<"POST /api/income-tax/capital-gains/{record_id}/reinvestments">) }, "write");
  return writeAnswer<{ id: string }>(res, "Failed to record the claim.");
}

export async function deleteReinvestment(recordId: string, claimId: string): Promise<void> {
  // One template literal, deliberately: the reachability scan matches the
  // path as written, and a URL split across a concatenation reads to it as an
  // endpoint no screen calls.
  const path = `/api/income-tax/capital-gains/${encodeURIComponent(recordId)}/reinvestments/${encodeURIComponent(claimId)}`;
  const res = await fetchBounded(`${API_BASE}${path}`,
    { method: "DELETE", headers: await _authHeaders() }, "write");
  await writeAnswer<unknown>(res, "Failed to delete the claim.");
}

// ── Advance tax interest (R3.13a) ───────────────────────────────────────────
// Section 207/208/234C — all computed server-side by
// domain/income_tax/advance_tax_interest_engine.py. Previously
// apps/web/app/income-tax/advance-tax/page.tsx computed interest itself
// with an incorrect formula (actual-payment-delay months, no 12%/36%
// trigger tolerance — the Section 234B shape, not 234C's fixed 3/3/3/1
// month periods) and wrote straight to advance_tax_payments from the
// browser with no server-side validation.

export interface AdvanceTaxInstallmentInput {
  installment_number: 1 | 2 | 3 | 4;
  paid_amount_paise: number;
  paid_date?: string | null; // YYYY-MM-DD
  challan_number?: string | null;
}

/** IT-21. One income §234C(1)'s proviso may excuse. `tax_paise` is the tax the
 *  income ADDS to the year's tax due on the returned income — supplied, never
 *  derived from an amount here, because it depends on the rest of the return. */
export interface UnforeseenIncomeInput {
  kind: string;
  arose_on: string; // YYYY-MM-DD
  tax_paise: number;
  description?: string | null;
}

/** What the server did with one such income — the working a CA checks. */
export interface UnforeseenIncomeLine {
  kind: string;
  arose_on: string;
  tax_paise: number;
  description: string;
  /** False where the proviso's CONDITION is not met (the income's own tax was
   *  not paid in the instalments that remain, or by 31 March), in which case
   *  `reason` says why and the income is treated as foreseeable. */
  relief: boolean;
  settle_by: string;
  paid_toward_paise: number;
  reason: string;
}

/** A capital gains register transfer offered as a candidate. An ESTIMATE: the
 *  register's tax is the statutory rate on the gain alone, with cess. */
export interface UnforeseenIncomeCandidate {
  source: string;
  register_id: string | null;
  kind: string;
  arose_on: string;
  description: string;
  gain_paise: number;
  /** Null for a gain at the client's own slab rate: the CA types the tax it adds. */
  tax_paise: number | null;
  /** The surcharge included in `tax_paise` (POST-A-075): 0 where the year's total income was not given or the client's kind is
   *  offered none, and the server's caveats say which. Absent from an answer served before the field existed. */
  surcharge_paise?: number;
  is_estimate: boolean;
  is_at_slab_rate: boolean;
}

export interface ComputeAdvanceTaxRequest {
  fy: string;
  estimated_tax_paise: number;
  installments: AdvanceTaxInstallmentInput[];
  /** §234C(1)'s proviso (IT-21). Omitted or empty is the answer this endpoint
   *  always gave; a figure moves only for a caller that sends income here. */
  unforeseen_income?: UnforeseenIncomeInput[];
  /** §211(1)(b) — a §44AD/§44ADA assessee pays the whole advance tax by
   *  15 March, so there is ONE instalment and §234C(1)(b) is the charging limb.
   *  Sent, never inferred: whether the presumptive scheme is opted into is the
   *  CA's determination, not something a tax figure reveals (IT-06). */
  is_presumptive_44ad_44ada: boolean;
  /** What Explanation 1 to §234C takes off the estimated tax to reach "the tax
   *  due on the returned income", which every instalment is a percentage of:
   *  the tax deducted or collected at source, and the reliefs and credits. Sent
   *  whenever the screen holds them; the server says what it measured against. */
  tds_tcs_paise?: number;
  relief_paise?: number;
  /** Decides one sentence and no figure (§207(2)). */
  entity_type: string | null;
}

export interface AdvanceTaxInstallmentResult {
  installment_number: 1 | 2 | 3 | 4;
  due_date: string;
  cumulative_required_percent: number;
  trigger_percent: number;
  required_cumulative_paise: number;
  actual_cumulative_paid_paise: number;
  is_short: boolean;
  shortfall_paise: number;
  interest_months: number;
  interest_paise: number;
  /** IT-21. The tax on income that arose AFTER this instalment's date and was
   *  left out of what it is measured against, and the tax its percentages
   *  were therefore taken of. Optional for a frontend ahead of the backend. */
  unforeseen_excluded_paise?: number;
  base_paise?: number;
  /** The shortfall the 1% was applied to, rounded down to a multiple of ₹100. */
  interest_base_paise?: number;
}

export interface AdvanceTaxComputeResult {
  fy: string;
  estimated_tax_paise: number;
  total_interest_paise: number;
  /** "Section 234C(1)(a)" or "Section 234C(1)(b)" — the LIMB, because they are
   *  different sentences with different schedules. */
  section_ref: string;
  is_presumptive_44ad_44ada: boolean;
  /** The statute the answer rests on, in one sentence, for the CA to check. */
  basis: string;
  installments: AdvanceTaxInstallmentResult[];
  /** IT-21. One line per income handed to the proviso. Empty where none was. */
  unforeseen_income?: UnforeseenIncomeLine[];
  caveats?: string[];
  /** The tax due on the returned income the instalments were measured against,
   *  and whether advance tax was payable at all (§208). Optional for a frontend
   *  ahead of the backend. */
  tax_due_paise?: number;
  liable?: boolean;
  /** The server's sentences on what the instalments were measured against. */
  notes?: string[];
}

export interface AdvanceTaxRecord {
  id: string;
  client_id: string;
  financial_year: string;
  installment_number: 1 | 2 | 3 | 4;
  due_date: string;
  required_percent: number;
  estimated_tax_paise: number;
  /** The tax deducted at source and the relief the register was saved with; null = not said (migration 909). */
  tds_tcs_paise?: number | null;
  relief_paise?: number | null;
  paid_amount_paise: number;
  paid_date: string | null;
  challan_number: string | null;
}

export interface SaveAdvanceTaxRequest extends ComputeAdvanceTaxRequest {
  client_id: string;
}

/** What became of one advance-tax obligation on the compliance calendar when the register was saved. The sentence in `message` is
 *  the server's and is shown as written; `needs_action` is the server's judgement that somebody has something to do about it. */
export interface AdvanceTaxObligationAnswer {
  state: "closed" | "not_closed" | "not_allowed" | "already_filed" | string;
  closed?: boolean;
  /** The instalment (1 to 4) the answer is about; absent for an answer about the whole save. */
  instalment?: number;
  due_date?: string;
  message: string;
  needs_action?: boolean;
  filed_on?: string;
  reference?: string;
}

/** The answer to saving the register: the instalments as stored, and what became of the calendar's advance-tax obligations. */
export interface SaveAdvanceTaxResult {
  installments: AdvanceTaxRecord[];
  compliance_obligations: AdvanceTaxObligationAnswer[];
}

/** Stateless Section 234C interest estimator — computes only, never persists. */
export async function computeAdvanceTaxInterest(req: ComputeAdvanceTaxRequest): Promise<AdvanceTaxComputeResult> {
  const res = await fetchBounded(`${API_BASE}/api/income-tax/advance-tax/compute`, {
    method: "POST", headers: await _authHeaders(), body: JSON.stringify(req satisfies Body<"POST /api/income-tax/advance-tax/compute">),
  }, "read");
  return readAnswer<AdvanceTaxComputeResult>(res, "Advance tax compute failed.");
}

/** The capital gains register's transfers in the year, offered as candidates for
 *  §234C(1)'s proviso (IT-21). Reads only; a candidate nobody includes changes
 *  no figure. */
export async function listUnforeseenIncomeCandidates(
  clientId: string, fy: string,
  /** The year's total income in paise, where the CA gave it (POST-A-075); null or omitted sends none, and the server then
   *  offers no surcharge and says so. */
  totalIncomePaise: number | null = null,
): Promise<{
  kinds: { key: string; label: string }[];
  candidates: UnforeseenIncomeCandidate[];
  caveats: string[];
}> {
  const params = new URLSearchParams({ client_id: clientId, fy });
  if (totalIncomePaise !== null) params.set("total_income_paise", String(totalIncomePaise));
  const res = await fetchBounded(`${API_BASE}/api/income-tax/advance-tax/unforeseen-income?${params}`,
    { headers: await _authHeaders() }, "read");
  const answer = await readAnswer<unknown>(res, "Failed to load the register's gains.");
  const data = (answer ?? {}) as { kinds?: unknown; candidates?: unknown; caveats?: unknown };
  return {
    kinds: Array.isArray(data.kinds) ? (data.kinds as { key: string; label: string }[]) : [],
    candidates: Array.isArray(data.candidates) ? (data.candidates as UnforeseenIncomeCandidate[]) : [],
    caveats: Array.isArray(data.caveats) ? (data.caveats as string[]) : [],
  };
}

/** One section's interest, as apps/api/services/income_tax/late_interest_desk._section_interest_payload
 *  serves it. `reasons` is shown rather than summarised: each sentence names
 *  the rule applied and the figures it was applied to, which is what a CA
 *  checks. */
export interface SectionInterestResult {
  section: string;
  applies: boolean;
  base_paise: number;
  months: number;
  /** What the 1% was applied to: the base rounded down to a multiple of ₹100.
   *  Optional for a frontend ahead of the backend. */
  rounded_base_paise?: number;
  interest_paise: number;
  from_date: string | null;
  to_date: string | null;
  reasons: string[];
}

/** The §139(1) due date and its provenance. `decided: false` means the statute
 *  does not settle it on facts this app holds, the EARLIER of the two dates was
 *  taken, and the §234A interest below is therefore a FLOOR — early costs
 *  nothing and late costs exactly this interest. */
export interface ITRDueDateBasis {
  financial_year: string;
  due_date: string;
  is_audit: boolean;
  decided: boolean;
  basis: string;
  statutory_gaps: string[];
}

export interface Section234ABRequest {
  fy: string;
  tax_on_total_income_paise: number;
  assessed_tax_paise?: number | null;
  tds_tcs_paise?: number;
  advance_tax_paid_paise?: number;
  relief_paise?: number;
  /** null / omitted means NOT YET FURNISHED, which is NOT nil interest — the
   *  engine runs the period to the assessment date and says it is still
   *  running. Reporting zero for an unfiled return would tell a CA the
   *  cheapest moment to file is never. */
  return_furnished_on?: string | null;
  assessment_date?: string | null;
  entity_type: string | null;
  has_tax_audit_engagement: boolean;
  has_transfer_pricing_report: boolean;
}

export interface Section234ABResult {
  fy: string;
  section_234a: SectionInterestResult;
  section_234b: SectionInterestResult;
  total_interest_paise: number;
  /** §140A(1)'s own figure — the tax payable on the basis of the return after
   *  the TDS/TCS, advance tax and §90/90A/91 relief the section names. Served
   *  from this endpoint because it already has all four inputs; the §140A
   *  panel passes it straight through rather than subtracting them itself. */
  section_140a_tax_due_paise: number;
  itr_due_date: ITRDueDateBasis;
  assessment_date: string;
  return_furnished_on: string | null;
}

/** Stateless §234A (filing late) and §234B (advance tax short of 90%) — computes
 *  only, never persists. The §139(1) due date is NOT sent: it is derived by
 *  compliance_obligation_service.itr_due_date_for_client, the one authority for
 *  it, and comes back with its own basis. */
export async function computeSection234ABInterest(req: Section234ABRequest): Promise<Section234ABResult> {
  const res = await fetchBounded(`${API_BASE}/api/income-tax/interest/234ab`, {
    method: "POST", headers: await _authHeaders(), body: JSON.stringify(req satisfies Body<"POST /api/income-tax/interest/234ab">),
  }, "read");
  const answer = await readAnswer<unknown>(res, "234A/234B compute failed.");
  // The screen reads the two section blocks, their reasons and the due-date basis straight into its markup, so an answer without them
  // (a server behind this screen, an error envelope that arrives as a 200) would throw in render and take the whole page down. It is
  // refused here in a sentence the page already shows as a failed check, and never as a clear month.
  const data = objectOrNull<Section234ABResult>(answer);
  const a = objectWithLists<SectionInterestResult>(data?.section_234a, "reasons");
  const b = objectWithLists<SectionInterestResult>(data?.section_234b, "reasons");
  const due = objectWithLists<ITRDueDateBasis>(data?.itr_due_date, "statutory_gaps");
  if (!data || !a || !b || !due) {
    throw new Error("The answer for interest on late filing and short payment came back in a shape this screen cannot read, so no figure is shown.");
  }
  return { ...data, section_234a: a, section_234b: b, itr_due_date: due };
}

export async function listAdvanceTaxPayments(clientId: string, fy: string): Promise<AdvanceTaxRecord[]> {
  const params = new URLSearchParams({ client_id: clientId, fy });
  const res = await fetchBounded(`${API_BASE}/api/income-tax/advance-tax?${params}`, { headers: await _authHeaders() }, "read");
  return (await readAnswer<AdvanceTaxRecord[] | null>(res, "Failed to load advance tax payments.")) ?? [];
}

/** Persists the recorded payment facts — due_date/required_percent are
 * always derived server-side from the FY's Section 208 schedule, never
 * sent by the caller. Interest is never stored (it's derived, not a
 * fact) — call computeAdvanceTaxInterest() for the current breakdown.
 * The answer also says what became of the client's advance-tax obligations
 * on the compliance calendar (POST-A-267). */
export async function saveAdvanceTaxPayments(req: SaveAdvanceTaxRequest): Promise<SaveAdvanceTaxResult> {
  const res = await fetchBounded(`${API_BASE}/api/income-tax/advance-tax`, {
    method: "POST", headers: await _authHeaders(), body: JSON.stringify(req satisfies Body<"POST /api/income-tax/advance-tax">),
  }, "write");
  return writeAnswer<SaveAdvanceTaxResult>(res, "Failed to save advance tax payments.");
}

// ── §140A self-assessment tax — the Challan 280 (IT-13) ─────────────────────
// IT Act §140A(1) makes the tax, interest and fee on a return payable BEFORE
// the return is furnished, and requires the return to be "accompanied by proof
// of payment". That proof is a Challan 280. Nothing here recorded one, so
// Schedule IT was keyed off a bank receipt and the ITR keying sheet printed
// §140A as a structural nil.
//
// EVERY FIGURE IS THE SERVER'S. The appropriation order — fee, then interest,
// then tax — is `domain/income_tax/self_assessment.py`, and no part of it is
// restated here.

export interface SelfAssessmentChallan {
  id: string;
  client_id: string;
  financial_year: string;
  bsr_code: string;
  deposit_date: string;
  challan_serial_no: string;
  tax_paise: number;
  surcharge_paise: number;
  cess_paise: number;
  interest_paise: number;
  fee_paise: number;
  /** What left the bank account, and what Schedule IT's Amount column takes. */
  total_paise: number;
  major_head: string;
  minor_head: string;
  bank_name: string | null;
  notes: string | null;
}

/** How the aggregate paid lands across §140A(1)'s three heads. `null` where no
 *  tax due was supplied — appropriating against a liability nobody has
 *  computed would invent an outstanding figure. */
export interface SelfAssessmentAppropriation {
  towards_fee_paise: number;
  towards_interest_paise: number;
  towards_tax_paise: number;
  fee_outstanding_paise: number;
  interest_outstanding_paise: number;
  tax_outstanding_paise: number;
  total_applied_paise: number;
  is_fully_paid: boolean;
}

export interface SelfAssessmentPosition {
  financial_year: string;
  challans: SelfAssessmentChallan[];
  total_paid_paise: number;
  /** Tax, interest and fee together to the nearest ten rupees (section 288B): what the challan is for. `null` where no tax due is stated. */
  amount_payable_paise?: number | null;
  appropriation: SelfAssessmentAppropriation | null;
  /** Actionable — a mis-headed challan, a split that does not foot, §140A(3). */
  gaps: string[];
  /** Settled statements the CA should read once, not act on. */
  caveats: string[];
  verified: boolean;
}

export interface SelfAssessmentChallanInput {
  client_id: string;
  financial_year: string;
  bsr_code: string;
  deposit_date: string;
  challan_serial_no: string;
  tax_paise: number;
  surcharge_paise: number;
  cess_paise: number;
  interest_paise: number;
  fee_paise: number;
  total_paise: number;
  major_head: string;
  minor_head: string;
  bank_name?: string | null;
  notes?: string | null;
}

/** The year's challans and, where the dues are known, the §140A appropriation.
 *  The three dues are OPTIONAL: a CA records a challan before the computation
 *  is finished, and the server names the absence rather than defaulting it. */
export async function getSelfAssessmentPosition(
  clientId: string,
  fy: string,
  dues?: { taxDuePaise?: number; interestDuePaise?: number; feeDuePaise?: number },
): Promise<SelfAssessmentPosition> {
  const params = new URLSearchParams({ client_id: clientId, fy });
  if (dues?.taxDuePaise !== undefined) params.set("tax_due_paise", String(dues.taxDuePaise));
  if (dues?.interestDuePaise !== undefined) params.set("interest_due_paise", String(dues.interestDuePaise));
  if (dues?.feeDuePaise !== undefined) params.set("fee_due_paise", String(dues.feeDuePaise));
  const res = await fetchBounded(`${API_BASE}/api/income-tax/self-assessment?${params}`, { headers: await _authHeaders() }, "read");
  return readAnswer<SelfAssessmentPosition>(res, "Failed to load self-assessment challans.");
}

export async function createSelfAssessmentChallan(req: SelfAssessmentChallanInput): Promise<SelfAssessmentChallan> {
  const res = await fetchBounded(`${API_BASE}/api/income-tax/self-assessment`, {
    method: "POST", headers: await _authHeaders(), body: JSON.stringify(req satisfies Body<"POST /api/income-tax/self-assessment">),
  }, "write");
  return writeAnswer<SelfAssessmentChallan>(res, "Failed to record the challan.");
}

export async function deleteSelfAssessmentChallan(challanId: string): Promise<void> {
  const res = await fetchBounded(`${API_BASE}/api/income-tax/self-assessment/${challanId}`,
    { method: "DELETE", headers: await _authHeaders() }, "write");
  await writeAnswer<unknown>(res, "Failed to remove the challan.");
}

// ── The working papers that feed the computation ───────────────────────────
// House property and salary (TDS-INCOME-TAX-14, -15), tax paid abroad and
// foreign assets (POST-C-103), a trust's income and a society's section 80P (POST-C-104) and the AIS lines (TDS-INCOME-TAX-10). The rules are the server's: these functions carry the
// CA's inputs out and the worked answer back, and decide nothing.

export type WorksheetKind = "house_property" | "salary" | "foreign_tax_credit" | "foreign_assets" | "trust_income" | "section_80p";

/** One property's working, as `domain/income_tax/house_property` serves it. */
export interface HousePropertyLine {
  key: string; name: string; use: string; share_bps: number;
  gross_annual_value_paise: number; municipal_tax_paise: number;
  net_annual_value_paise: number; standard_deduction_paise: number;
  interest_claimed_paise: number; interest_allowed_paise: number;
  interest_disallowed_paise: number;
  pre_construction_instalment_paise: number;
  pre_construction_instalment_number: number | null;
  recovered_rent_paise?: number; recovered_rent_deduction_paise?: number;
  income_paise: number; workings: string[]; gaps: string[];
  /** A house let with furniture in one letting: never part of `income_paise`. */
  other_sources_income_paise?: number;
}
export interface HousePropertyResult {
  fy: string; use_new_regime: boolean;
  properties: HousePropertyLine[];
  /** The figure the computation's House Property box takes. Negative is a loss;
   *  the computation applies §71(3A) / §115BAC(2) to it, not this worksheet. */
  head_income_paise: number; is_loss: boolean;
  /** For the computation's Other Income box: a house let with furniture in one letting. */
  other_sources_income_paise?: number;
  gaps: string[]; caveats: string[]; not_modelled: string[]; verified: boolean;
}

/** One employer's block of Schedule S, as `domain/income_tax/schedule_s` serves it. */
export interface SalaryEmployerBlock {
  key: string; name: string; tan: string | null; is_previous_employer: boolean;
  salary_17_1_paise: number; perquisites_17_2_paise: number;
  esop_perquisite_paise: number; profits_in_lieu_17_3_paise: number;
  gross_salary_paise: number; exemptions_allowed_paise: number;
  professional_tax_allowed_paise: number; net_salary_paise: number | null;
  workings: string[];
}
export interface SalaryResult {
  fy: string; use_new_regime: boolean;
  employers: SalaryEmployerBlock[];
  gross_salary_paise: number; exemptions_allowed_paise: number;
  hra_exemption_paise: number; professional_tax_paise: number;
  standard_deduction_paise: number;
  /** Null while `questions` holds one. */
  income_chargeable_paise: number | null;
  /** What the exempt part of a retirement benefit waits for. */
  questions?: string[];
  /** What the computation's own boxes take: the salary box and the HRA fields. Empty while `questions` holds one. */
  engine_inputs: {
    gross_salary_paise: number;
    /** What of it is an eligible start-up's shares, whose tax is paid later. */
    startup_esop_perquisite_paise?: number;
    hra: { basic_salary_paise: number; hra_received_paise: number;
           rent_paid_paise: number; is_metro: boolean };
  };
  gaps: string[]; caveats: string[]; not_modelled: string[]; verified: boolean;
}

/** The credit for tax paid abroad, as `domain/income_tax/foreign_tax_credit` works it. */
export interface ForeignTaxCreditResult {
  credit_paise: number; tax_paid_paise: number; relief_with_treaty_paise: number; relief_without_treaty_paise: number;
  incomes: { key: string; name: string; country: string; rate_day: string; tax_paid_paise: number; tax_counted_paise: number;
    indian_tax_paise: number; credit_paise: number; workings: string[] }[];
  /** Schedule FSI, in the return's whole rupees. */
  schedule_fsi: { country_code: string; country: string; tax_id: string;
    lines: { head: string; label: string; income: number; tax_outside: number; tax_in_india: number; relief: number; article: string }[];
    total: { income: number; tax_outside: number; tax_in_india: number; relief: number } }[];
  /** Schedule TR, in the return's whole rupees. */
  schedule_tr: { country_code: string; country: string; tax_id: string; tax_outside: number; relief: number; relief_under: string }[];
  refund: { amount_paise: number; assessment_year: string; said: string } | null;
  statement: { form: string; last_day: string; accountant: boolean | null; says: string[] } | null;
  gaps: string[]; caveats: string[];
}

/** A box of Schedule FA, as `domain/income_tax/foreign_assets` serves it off the Department's schema. */
export interface ForeignAssetField {
  key: string; label: string; kind: "text" | "date" | "money" | "choice" | "country"; required: boolean; max_length: number | null;
  choices: { value: string; label: string }[];
}
export interface ForeignAssetTable { key: string; item: string; title: string; named_by: string; fields: ForeignAssetField[] }
export interface ForeignAssetsResult {
  rows: number; gaps: string[]; caveats: string[];
  tables: { key: string; item: string; title: string; rows: { key: string; name: string; boxes: { key: string; label: string; kind: string; value: string | number | null }[] }[] }[];
}

/** One box of a worksheet the server draws (POST-C-104). `asked_only`: shown when the answer asks for it, or once it is filled. */
export interface AskedBox { key: string; label: string; kind: "amount" | "yes_no" | "purpose"; note: string; asked_only: boolean }
export interface AskedBoxGroup { title: string; folded: boolean; boxes: AskedBox[] }
/** `domain/income_tax/trust_income` and `section_80p`: `figures` is null while a question is open. */
export interface AskedResult {
  titles: Record<string, string>; notes: string[]; figures: Record<string, number> | null;
  lines: { group: string; label: string; where: string; note: string; amount_paise: number; income_paise?: number }[];
  questions: { key: string; text: string }[];
  answers: { key: string; label: string; amount_paise: number }[];
}

/** The return's own lists for the worksheets that need them. */
export interface WorksheetChoices {
  countries?: { code: string; name: string }[];
  tables?: ForeignAssetTable[];
  heads?: { key: string; label: string; rate_day: string }[];
  groups?: AskedBoxGroup[];
  purposes?: { key: string; label: string }[];
}

export interface WorksheetResponse<R> {
  kind: WorksheetKind; financial_year: string; saved: boolean;
  updated_at: string | null; payload: Record<string, unknown>; result: R; choices?: WorksheetChoices;
}

async function _worksheetCall<R>(
  method: "GET" | "PUT", kind: WorksheetKind, clientId: string, fy: string,
  useNewRegime: boolean, payload?: Record<string, unknown>,
): Promise<WorksheetResponse<R>> {
  const base = `${API_BASE}/api/income-tax/worksheets/${kind}`;
  const res = method === "GET"
    ? await fetchBounded(`${base}?${new URLSearchParams({
        client_id: clientId, financial_year: fy, use_new_regime: String(useNewRegime),
      })}`, { headers: await _authHeaders() }, "read")
    : await fetchBounded(`${API_BASE}/api/income-tax/worksheets/${kind}`, {
        method: "PUT", headers: await _authHeaders(),
        body: JSON.stringify({
          client_id: clientId, financial_year: fy, use_new_regime: useNewRegime, payload: payload ?? {},
        } satisfies Body<"PUT /api/income-tax/worksheets/{kind}">),
      }, "write");
  return answerOf<WorksheetResponse<R>>(res, `The worksheet could not be ${method === "GET" ? "read" : "saved"}.`, method === "GET" ? "read" : "write");
}

/** The saved inputs (or an empty worksheet) with the result worked out for the
 *  regime and year asked. */
export function getWorksheet<R>(
  kind: WorksheetKind, clientId: string, fy: string, useNewRegime: boolean,
): Promise<WorksheetResponse<R>> {
  return _worksheetCall<R>("GET", kind, clientId, fy, useNewRegime);
}

/** Keep the inputs — only if the server accepts them — and get the working back. */
export function saveWorksheet<R>(
  kind: WorksheetKind, clientId: string, fy: string, useNewRegime: boolean,
  payload: Record<string, unknown>,
): Promise<WorksheetResponse<R>> {
  return _worksheetCall<R>("PUT", kind, clientId, fy, useNewRegime, payload);
}

/** One AIS line the computation can take. */
export interface AisComputationLine {
  line_key: string; bucket: string; target: string; target_label: string;
  amount_paise: number; tds_paise: number;
  sources: { payer: string; label: string; amount_paise: number; source: string }[];
  /** suggested | accepted | rejected | accepted_stale | rejected_stale */
  state: string; decided_at: string | null; decided_amount_paise: number | null;
}
export interface AisComputationTarget {
  target: string; label: string;
  /** What the statement says over every line not rejected; null where all were. */
  ais_paise: number | null;
  /** What an EMPTY box may be filled with: accepted lines on their current figure. */
  accept_paise: number;
  typed_paise: number | null; differs: boolean; difference_paise: number | null;
}
export interface AisComputationLines {
  financial_year: string; assessment_year: string; has_statement: boolean;
  upload: { id: string; file_name: string | null; created_at: string | null } | null;
  lines: AisComputationLine[]; targets: AisComputationTarget[];
  refused: { bucket: string; amount_paise: number; reason: string }[];
  gaps: string[];
}

/** The statement's lines for this client's year, with the figures already typed
 *  into the boxes compared against them. An absent figure is "not typed". */
export async function getAisComputationLines(
  clientId: string, fy: string,
  typed: { gross_salary_paise?: number; other_income_paise?: number; dividend_income_paise?: number } = {},
): Promise<AisComputationLines> {
  const params = new URLSearchParams({ client_id: clientId, financial_year: fy });
  if (typed.gross_salary_paise !== undefined) {
    params.set("typed_gross_salary_paise", String(typed.gross_salary_paise));
  }
  if (typed.other_income_paise !== undefined) {
    params.set("typed_other_income_paise", String(typed.other_income_paise));
  }
  if (typed.dividend_income_paise !== undefined) {
    params.set("typed_dividend_income_paise", String(typed.dividend_income_paise));
  }
  const res = await fetchBounded(`${API_BASE}/api/ais/computation-lines?${params}`,
    { headers: await _authHeaders() }, "read");
  return readAnswer<AisComputationLines>(res, "Failed to load the AIS lines.");
}

/** Accept, reject or take back one line, on the figure the CA is looking at. */
export async function decideAisComputationLine(
  clientId: string, fy: string, lineKey: string,
  decision: "accepted" | "rejected" | "undecided",
): Promise<AisComputationLine> {
  const res = await fetchBounded(
    `${API_BASE}/api/ais/computation-lines/${encodeURIComponent(lineKey)}/decision`, {
      method: "PUT", headers: await _authHeaders(),
      body: JSON.stringify({ client_id: clientId, financial_year: fy, decision } satisfies Body<"PUT /api/ais/computation-lines/{line_key}/decision">),
    }, "write");
  return writeAnswer<AisComputationLine>(res, "The decision could not be recorded.");
}

// ── Helpers ────────────────────────────────────────────────────────────────

/** Current financial year string e.g. "2025-26" */
export function currentFinancialYear(): string {
  return currentFinancialYearLabel();
}

/** Format paise as ₹ display string */
export function formatPaise(paise: number): string {
  const rupees = Math.floor(Math.abs(paise) / 100);
  const p = Math.abs(paise) % 100;
  const s = rupees.toLocaleString("en-IN");
  return (paise < 0 ? "-₹" : "₹") + s + "." + String(p).padStart(2, "0");
}
