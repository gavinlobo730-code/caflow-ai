"use client";

/**
 * What the fixed-asset tabs share (POST-A-133): the shapes the server sends, the money and refusal words, and the form field.
 */
import { arrayOrEmpty } from "@/lib/api/shape";
import { formatDate } from "@/lib/dates/format";
import { formatPaise } from "@/lib/money/format";
import type { UnfinishedReversal } from "@/lib/fixedAssets/depreciationShapes";
import { explainMfaRefusal } from "@/lib/auth/mfaRefusal";

export interface Asset {
  id: string;
  asset_code?: string;
  asset_name: string;
  asset_category: string;
  location?: string;
  /** Who keeps it (migration 591); its history is the movement panel's. */
  custodian?: string | null;
  purchase_date: string;
  purchase_cost_paise: number;
  salvage_value_paise: number;
  depreciation_method: "WDV" | "SL";
  wdv_rate_percent?: number;
  useful_life_years?: number;
  accumulated_depreciation_paise: number;
  is_disposed: boolean;
  /** Set only where is_disposed. The Reports tab needs it to tell a
   *  disposal IN THE YEAR BEING REPORTED from every disposal ever
   *  recorded, which is what that panel used to show (FA-15). */
  disposal_date?: string | null;
  current_wdv_paise?: number;
  /** A revaluation or an impairment (POST-B-222): what the cost was moved by, what was written down, and the day it was last valued. */
  revaluation_paise?: number | null;
  impairment_paise?: number | null;
  revalued_on?: string | null;
  /** DERIVED IN THE BROWSER, and not a column — which is why it is not called
   *  `status`. `fixed_assets` has no status; this is computed from
   *  `is_disposed` and how far the accumulated depreciation has got.
   *
   *  The rename came from a guard: `test_frontend_status_values_match_the_check_pg`
   *  reads every status literal a screen uses and checks it against the CHECK
   *  constraints of the tables that screen reads. This page only started
   *  reading `purchase_bills` (for the FA-07 bill picker), and the moment it
   *  did, "disposed" and "fully_depreciated" began failing against that
   *  table's CHECK — correctly, because a reader cannot tell a browser label
   *  from a column value when both are spelled `status`. */
  lifecycle: "active" | "disposed" | "fully_depreciated";
  notes?: string;
  /** IT Act §32, not Schedule II — a different system, per BLOCK. Read here so
   *  the correction drawer shows what is already recorded rather than a blank
   *  that reads as "not set". */
  it_block_key?: string | null;
  put_to_use_date?: string | null;
  /** The asset this row is a significant part of (Schedule II para 4(a), POST-B-214, migration 825); null for a whole asset. */
  component_of?: string | null;
  /** An asset brought over, and the input credit on its purchase (POST-B-226): read here so the correction drawer shows what is recorded. */
  opening_position_date?: string | null;
  igst_paise?: number | null;
  cgst_paise?: number | null;
  sgst_paise?: number | null;
  itc_eligible?: boolean | null;
}

type Stands = Pick<Asset, "purchase_cost_paise" | "accumulated_depreciation_paise" | "current_wdv_paise" | "revaluation_paise">;

/** What the asset is carried at before its depreciation: what it cost, or what a revaluation left it at. */
export const grossOf = (a: Pick<Asset, "purchase_cost_paise" | "revaluation_paise">): number => a.purchase_cost_paise + (a.revaluation_paise ?? 0);

/** What it stands at, as the server says it. */
export const standsAt = (a: Stands): number => a.current_wdv_paise ?? grossOf(a) - a.accumulated_depreciation_paise;

/** That it was revalued or impaired, for the line under its name; nothing for an asset carried at cost. */
export function valueSaid(a: Pick<Asset, "revalued_on" | "impairment_paise">): string | null {
  const said = [a.revalued_on ? `Revalued on ${formatDate(a.revalued_on)}` : "", a.impairment_paise ? `${formatPaise(a.impairment_paise)} written down for impairment` : ""].filter(Boolean);
  return said.length ? said.join("; ") : null;
}

// fixed_assets has no status column (migration 025/054) — routers/
// fixed_assets.py never computes one either, only current_wdv_paise. Derive
// the display status the same way the backend's own "fully depreciated"
// check does (_compute_annual_depreciation: wdv_now <= salvage).
export function assetLifecycle(a: Pick<Asset, "is_disposed" | "salvage_value_paise"> & Stands): Asset["lifecycle"] {
  if (a.is_disposed) return "disposed";
  return standsAt(a) <= a.salvage_value_paise ? "fully_depreciated" : "active";
}

/** What one asset's range run did, as routers/fixed_assets.run_depreciation
 *  reports it. `reason` is the sentence the single-month endpoint would have
 *  raised — a locked period, an asset with no statutory rate, a fully
 *  depreciated one. A batch that says only "done" cannot be acted on. */
export interface RunAssetResult {
  asset_id: string;
  asset_code: string | null;
  asset_name: string | null;
  months_posted: number;
  depreciation_paise: number;
  stopped_at: string | null;
  reason: string | null;
}

/** One call of the chunked run. `remaining_months` is non-zero only when the
 *  server's cap was hit, and the same request resumes from where it stopped. */
export interface DepreciationRun {
  months_posted: number;
  depreciation_paise: number;
  assets_considered: number;
  assets: RunAssetResult[];
  remaining_months: number;
  chunk_limit: number;
}

/** A schedule row as routers/fixed_assets.py computes it — the charge, and the
 *  basis it was computed on. Nothing on this page recomputes any of it. */
export interface ScheduleRow {
  asset_id: string;
  asset_code?: string | null;
  asset_name: string;
  asset_category: string;
  purchase_cost_paise: number;
  accumulated_paise: number;
  current_wdv_paise: number;
  annual_depreciation_paise: number;
  monthly_depreciation_paise: number;
  depreciation_method: "WDV" | "SL";
  salvage_value_paise: number;
  wdv_rate_percent?: number | null;
  useful_life_years?: number | null;
  depreciation_posted_through?: string | null;
  /** A reversal that claimed this asset and did not finish (POST-A-349), in the server's own words. `can_finish_now` is false while
   *  that reversal may still be running; the sentence says until when, in IST. */
  unfinished_reversal?: UnfinishedReversal | null;
  /** Set where the asset has no statutory basis for a charge — shown as a
   *  reason beside the zero, because a zero with no reason reads as "nothing
   *  to depreciate". */
  statutory_gap?: string | null;
}

/** The sentence out of a refusal. FastAPI answers with {"detail": "..."} and
 *  these details are written for the CA — "Depreciation for 2026-09 has not
 *  been posted". Swallowing them is what made a skipped month invisible. */
/** Every backend response is { success, data, error } (models/common.api_response); `detail` is FastAPI's own shape for a 4xx
 *  and rides along so refusalMessage can read either, the authenticator's refusal said as the set-up sentence. */
export interface ApiEnvelope<T = unknown> { success: boolean; data?: T; error?: string; detail?: unknown }

export function refusalMessage(body: { detail?: unknown; error?: unknown }, fallback: string): string {
  const detail = body?.detail ?? body?.error;
  if (typeof detail === "string" && detail.trim()) return explainMfaRefusal(detail.trim());
  return fallback;
}

// The one formatter (lib/money/format.ts). This page wrote its own with a MINIMUM
// of 0 decimals and a maximum of 2, so a cost of ₹5,83,333.30 printed
// "₹5,83,333.3" (and ₹5,83,333.00 as "₹5,83,333"), a column no one can add up by
// eye: D5 says two decimals, always (PRE-A-001). An absent figure is a dash.
export function fmt(paise: number) {
  return formatPaise(paise);
}

// ── Helpers ─────────────────────────────────────────────────────────────────

// A label that WRAPS its control names it. This one used to draw the label BESIDE the control (no htmlFor, no id), so none of the 28 controls it
// held had a name. A group of radio buttons is labelled one by one and a label may not contain another label, so those three are named as a
// group instead (`group`).

// Companies Act 2013, Schedule II Part C — the categories and the useful LIVES
// the statute prescribes, served by GET /api/fixed-assets/categories and never
// held here.
//
// The register page used to carry its own CATEGORIES list and its own WDV_RATES table.
// The backend carried an identical pair, and both were wrong in the same way:
// they were mostly INCOME TAX ACT block rates under a "Companies Act 2013 Sch
// II" label, with the correct ten-year figure sitting against Vehicles, which
// Schedule II gives eight years. Two copies of a statutory table is how that
// survives — so there is one now, in apps/api, and this is its shape.
export interface ScheduleIIClass {
  label: string;
  /** null where Schedule II prescribes no life (intangibles, "Other", land). */
  useful_life_years: number | null;
  /** Derived from the life: R = 1 − (residual/cost)^(1/n). null where there is none. */
  wdv_rate_percent: number | null;
}

export interface AssetCategory {
  category: string;
  depreciable: boolean;
  residual_value_cap_percent: number;
  classes: ScheduleIIClass[];
}

/** What the create form and a finished project's form say under the rate (or life) field. It repeats the
 *  class the backend served back to the CA — the life, the rate derived from
 *  it, and the residual cap it came from — and says plainly where Schedule II
 *  prescribes nothing. It computes no rate of its own. */
export function scheduleIINote(cat: AssetCategory | undefined, cls: ScheduleIIClass | undefined, method: "WDV" | "SL"): string {
  if (!cat || !cls) return "Companies Act 2013, Schedule II Part C.";
  if (!cat.depreciable) {
    return `${cat.category} is not depreciated (AS 10 paragraph 60) — Schedule II lists no useful life for it.`;
  }
  if (cls.useful_life_years == null) {
    return `Schedule II prescribes no useful life for ${cat.category}, so there is no rate to pre-fill — `
      + `record the ${method === "WDV" ? "rate" : "life"} the CA has determined. `
      + `Intangibles are amortised under AS 26 / Ind AS 38.`;
  }
  return `Schedule II Part C: ${cls.label} — ${cls.useful_life_years} years, which is `
    + `${cls.wdv_rate_percent}% on the written-down value at the `
    + `${cat.residual_value_cap_percent}% residual cap. Change it where the CA has `
    + `determined a different life.`;
}

/** The Schedule's categories as the server serves them. A category without its list of classes keeps its place with none, and a payload that is not a
 *  list is no categories (POST-A-149): the class picker reads `selected.classes.length`. */
export function assetCategoriesOf(data: unknown): AssetCategory[] {
  return arrayOrEmpty<AssetCategory>(data).filter((c) => c !== null && typeof c === "object").map((c) => ({ ...c, classes: arrayOrEmpty(c.classes) }));
}
