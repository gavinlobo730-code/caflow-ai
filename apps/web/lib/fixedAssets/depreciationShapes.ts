/** The shapes of the depreciation tab's server answers (remaining life, a reversal left part-way), moved out of the asset screen file. */

/** One financial year of an asset's remaining life (POST-A-115), as `GET /api/fixed-assets/{id}/remaining-life` serves it: what
 *  the monthly postings will charge, computed with the rule a posting charges by. Shown as served; nothing here adds it up. */
export interface RemainingLifeYear {
  financial_year: string;
  year_figure_paise: number;
  first_month: string;
  last_month: string;
  months: number;
  opening_wdv_paise: number;
  charge_paise: number;
  closing_wdv_paise: number;
}

export interface RemainingLife {
  starts_at: string;
  start_note: string | null;
  years: RemainingLifeYear[];
  total_paise: number;
  ends: "fully_depreciated" | "nil_charge" | "limit" | "not_depreciable" | "no_basis" | null;
  end_note: string | null;
}

/** An opened row's projection: asked for when the row is opened, one asset at a time. */
export type LifeState = { state: "loading" } | { state: "ok"; life: RemainingLife } | { state: "failed"; message: string };

export interface UnfinishedReversal {
  month: string;
  started_at: string | null;
  free_at: string | null;
  can_finish_now: boolean;
  sentence: string;
}
