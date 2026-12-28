/** What the server answers when an asset is split into the whole and a part of it (POST-B-214): each row's figures, read and checked, never worked out here. */
export interface SplitRow {
  cost_paise: number; accumulated_paise: number; stands_at_paise: number; useful_life_years: number | null; wdv_rate_percent: number | null; month_charge_paise: number;
}
export interface SplitPreview {
  first_month: string; asset_code: string; asset: SplitRow; whole: SplitRow; part: SplitRow & { life_ends_on: string; rate_worked_out: boolean };
}

const num = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

function row(v: unknown): SplitRow | null {
  if (typeof v !== "object" || v === null) return null;
  const r = v as Record<string, unknown>;
  if (!num(r.cost_paise) || !num(r.accumulated_paise) || !num(r.stands_at_paise) || !num(r.month_charge_paise)) return null;
  return { cost_paise: r.cost_paise, accumulated_paise: r.accumulated_paise, stands_at_paise: r.stands_at_paise, month_charge_paise: r.month_charge_paise,
    useful_life_years: num(r.useful_life_years) ? r.useful_life_years : null, wdv_rate_percent: num(r.wdv_rate_percent) ? r.wdv_rate_percent : null };
}

/** The answer, or null where a figure the screen would print is not there. */
export function readSplitPreview(data: unknown): SplitPreview | null {
  if (typeof data !== "object" || data === null) return null;
  const d = data as Record<string, unknown>;
  const asset = row(d.asset), whole = row(d.whole), part = row(d.part);
  const p = (d.part ?? {}) as Record<string, unknown>;
  if (!asset || !whole || !part || typeof d.first_month !== "string" || typeof d.asset_code !== "string" || typeof p.life_ends_on !== "string") return null;
  return { first_month: d.first_month, asset_code: d.asset_code, asset, whole, part: { ...part, life_ends_on: p.life_ends_on, rate_worked_out: p.rate_worked_out === true } };
}
