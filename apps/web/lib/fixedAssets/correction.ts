/**
 * What a correction to a fixed asset actually CHANGED (FA-10).
 *
 * The register was final the moment it was saved, and the correction path that
 * fixes that has three tiers on the server — a rename touches nothing, a
 * revised rate applies prospectively, and a corrected COST reverses the
 * acquisition journal and re-posts it. Which tier a request falls into is
 * decided by the fields it carries.
 *
 * So the browser's job is exactly one thing: send what the CA touched and
 * nothing else. Posting the whole form back would put `purchase_cost_paise` in
 * every request, and every rename would reverse and re-post an acquisition
 * journal for no reason — a real entry on a real ledger, produced by typing in
 * a name field.
 *
 * It lives here rather than inside the drawer because that is the one piece of
 * the screen that can do damage, and a component is not testable.
 */
import { paiseFromRupeeInput } from "../money/rupeeInput.ts";

export interface CorrectableAsset {
  asset_name: string;
  // `null` and `undefined` both mean "not recorded" — the register's own row
  // type uses one and PostgREST returns the other.
  location?: string | null;
  /** Who keeps the asset (migration 591). Correcting a mistyped keeper is an edit; a move is a movement, with its date. */
  custodian?: string | null;
  notes?: string | null;
  purchase_cost_paise: number;
  salvage_value_paise: number;
  wdv_rate_percent?: number | null;
  useful_life_years?: number | null;
  // IT Act §32. Neither touches the Companies Act charge — §32 is a different
  // system, per BLOCK rather than per asset, and reads them itself. Both are
  // Tier A on the server: a classification and a fact, with no GL consequence.
  it_block_key?: string | null;
  put_to_use_date?: string | null;
  /** The asset this one is a significant part of (Schedule II para 4(a), POST-B-214); null for a whole asset. */
  component_of?: string | null;
  /** The date an asset brought over was stated as at; null for one bought here. Its input credit below can be recorded only where it has one:
   *  an asset bought here carried its tax through its acquisition entry (POST-B-226). */
  opening_position_date?: string | null;
  igst_paise?: number | null;
  cgst_paise?: number | null;
  sgst_paise?: number | null;
  itc_eligible?: boolean | null;
}

export interface CorrectionForm {
  asset_name: string;
  location: string;
  custodian: string;
  notes: string;
  purchase_cost_rs: string;
  salvage_value_rs: string;
  wdv_rate_percent: string;
  useful_life_years: string;
  it_block_key: string;
  put_to_use_date: string;
  component_of: string;
  igst_rs: string;
  cgst_rs: string;
  sgst_rs: string;
  credit_taken: "" | "yes" | "no";
  reason: string;
}

const typedTax = (paise: number | null | undefined): string => (paise ? (paise / 100).toString() : "");

/** The form as it should be initialised from an asset — the same shape
 *  `changedFields` compares against, so "unchanged" means literally unchanged. */
export function formFor(asset: CorrectableAsset): CorrectionForm {
  return {
    asset_name:        asset.asset_name,
    location:          asset.location ?? "",
    custodian:         asset.custodian ?? "",
    notes:             asset.notes ?? "",
    purchase_cost_rs:  (asset.purchase_cost_paise / 100).toString(),
    salvage_value_rs:  (asset.salvage_value_paise / 100).toString(),
    wdv_rate_percent:  asset.wdv_rate_percent != null ? String(asset.wdv_rate_percent) : "",
    useful_life_years: asset.useful_life_years != null ? String(asset.useful_life_years) : "",
    it_block_key:      asset.it_block_key ?? "",
    put_to_use_date:   asset.put_to_use_date ?? "",
    component_of:      asset.component_of ?? "",
    igst_rs:           typedTax(asset.igst_paise),
    cgst_rs:           typedTax(asset.cgst_paise),
    sgst_rs:           typedTax(asset.sgst_paise),
    credit_taken:      asset.itc_eligible == null ? "" : asset.itc_eligible ? "yes" : "no",
    reason:            "",
  };
}

export type CorrectionResult =
  | { ok: true; body: Record<string, unknown> }
  | { ok: false; error: string };

/** The PATCH body for a correction, or the reason it cannot be built.
 *
 *  Amounts go through the one money parser: `parseFloat("1,25,000")` is 1, and
 *  a cost field is exactly where an Indian amount is typed with Indian
 *  grouping. A field the parser refuses is a refusal here, never a NaN sent as
 *  null. */
export function changedFields(asset: CorrectableAsset, form: CorrectionForm): CorrectionResult {
  const base = formFor(asset);
  const body: Record<string, unknown> = {};

  if (form.asset_name !== base.asset_name) body.asset_name = form.asset_name;
  if (form.location !== base.location) body.location = form.location || null;
  if (form.custodian !== base.custodian) body.custodian = form.custodian.trim() || null;
  if (form.notes !== base.notes) body.notes = form.notes || null;

  if (form.purchase_cost_rs !== base.purchase_cost_rs) {
    const paise = paiseFromRupeeInput(form.purchase_cost_rs);
    if (paise === null) return { ok: false, error: "Enter the corrected cost as an amount." };
    body.purchase_cost_paise = paise;
  }
  if (form.salvage_value_rs !== base.salvage_value_rs) {
    const paise = paiseFromRupeeInput(form.salvage_value_rs);
    if (paise === null) return { ok: false, error: "Enter the salvage value as an amount." };
    body.salvage_value_paise = paise;
  }
  if (form.wdv_rate_percent !== base.wdv_rate_percent) {
    body.wdv_rate_percent = form.wdv_rate_percent === "" ? null : Number(form.wdv_rate_percent);
  }
  if (form.useful_life_years !== base.useful_life_years) {
    body.useful_life_years = form.useful_life_years === "" ? null : Number(form.useful_life_years);
  }

  if (form.it_block_key !== base.it_block_key) {
    body.it_block_key = form.it_block_key.trim() || null;
  }
  if (form.put_to_use_date !== base.put_to_use_date) {
    // NEVER defaulted to the purchase date. The second proviso to §32(1) turns
    // on put-to-use, and an asset bought in February and put to use in June
    // belongs to the next previous year entirely — substituting one for the
    // other would allow a full year's depreciation on it.
    body.put_to_use_date = form.put_to_use_date.trim() || null;
  }

  // Recorded as a part of another asset, or a whole asset again (null): a classification that posts nothing.
  if (form.component_of !== base.component_of) {
    body.component_of = form.component_of || null;
  }

  // The input credit of an asset brought over. The server judges whether the tax and the answer go together.
  if (asset.opening_position_date) {
    for (const [typed, column, name] of [["igst_rs", "igst_paise", "IGST"], ["cgst_rs", "cgst_paise", "CGST"], ["sgst_rs", "sgst_paise", "SGST"]] as const) {
      if (form[typed] === base[typed]) continue;
      const paise = form[typed].trim() ? paiseFromRupeeInput(form[typed]) : 0;
      if (paise === null) return { ok: false, error: `Enter the ${name} on the purchase as an amount.` };
      body[column] = paise;
    }
    if (form.credit_taken !== base.credit_taken) body.itc_eligible = form.credit_taken === "" ? null : form.credit_taken === "yes";
  }

  if (Object.keys(body).length === 0) return { ok: false, error: "Nothing has been changed." };
  if (form.reason.trim()) body.reason = form.reason.trim();
  return { ok: true, body };
}

/** The fields whose presence makes a correction a TIER B one on the server —
 *  the acquisition journal is reversed and re-posted. Exported so a test can
 *  assert a rename never carries one, rather than restating the list. */
export const REPOSTS_THE_ACQUISITION = [
  "purchase_cost_paise", "asset_category", "purchase_date",
  "acquisition_mode", "vendor_id", "purchase_bill_id", "bank_account_id",
  "payment_mode", "igst_paise", "cgst_paise", "sgst_paise",
  "itc_eligible", "itc_blocked_reason",
] as const;
