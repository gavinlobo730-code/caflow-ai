/**
 * What is typed to revalue or impair fixed assets, read into what the server takes (POST-B-222).
 *
 * It reads boxes and says which one cannot be read. What an entry does to an asset, to profit and to the depreciation that follows is the server's answer, shown before
 * anything is recorded, and so is every refusal the Standards give.
 */
import { paiseFromRupeeInput, unreadableBoxesSentence, type TypedBox } from "../money/rupeeInput.ts";
import type { Body } from "../api/contract.ts";

type Sent = Body<"POST /api/fixed-assets/valuations">;
export type ValueChangeKind = Sent["kind"];
type RevaluationIn = Extract<Sent, { kind: "revaluation" }>;
/** What every entry says, whatever its kind. */
type Common = Pick<Sent, "client_id" | "valued_on" | "note">;

export const VALUE_CHANGES: readonly { kind: ValueChangeKind; label: string; says: string }[] = [
  { kind: "revaluation", label: "Revalue a class of assets", says: "Carry the assets of one class at their fair value from a day on. When one is revalued, every asset of its class is." },
  { kind: "impairment", label: "Write down for impairment", says: "An asset cannot bring back what it stands at, by being sold or by being used, so it comes down to what it can." },
  { kind: "impairment_reversal", label: "Reverse an impairment", says: "What caused an earlier write-down has eased. The asset goes back up, and never above where it would have stood without it." },
  { kind: "surplus_transfer", label: "Move a revaluation surplus to retained earnings", says: "A surplus is realised as its asset is used or sold. Moving it passes through no profit and loss account." },
];

/** An asset of the client's register, as far as this form needs it. */
export interface HeldAsset {
  id: string; asset_code?: string | null; asset_name: string; asset_category: string; is_disposed: boolean; current_wdv_paise?: number | null;
  impairment_paise?: number | null; revaluation_surplus_paise?: number | null; depreciation_method?: string | null;
}

export type YesNo = "" | "yes" | "no";
export interface AssetBoxes {
  chosen: boolean; fair: string; price: string; use: string; unimpaired: string; life: string; residual: string; rate: string; goodwill: YesNo; amount: string;
}
export const EMPTY_ASSET: AssetBoxes = { chosen: false, fair: "", price: "", use: "", unimpaired: "", life: "", residual: "", rate: "", goodwill: "", amount: "" };

export interface ValueChangeForm {
  kind: ValueChangeKind; on: string; note: string;
  category: string; treatment: "eliminate" | "proportionate"; valuer: string; independent: YesNo; registered: YesNo; market: YesNo; method: string; restBy: string;
  together: boolean; unit: string; price: string; use: string; priceBasis: string; estimated: boolean; rate: string; earlierRate: string; reason: string; event: string;
  assets: Record<string, AssetBoxes>;
}
export const EMPTY_FORM: ValueChangeForm = {
  kind: "revaluation", on: "", note: "", category: "", treatment: "eliminate", valuer: "", independent: "", registered: "", market: "", method: "", restBy: "",
  together: false, unit: "", price: "", use: "", priceBasis: "", estimated: false, rate: "", earlierRate: "", reason: "", event: "", assets: {},
};

export const namedAsset = (a: Pick<HeldAsset, "asset_code" | "asset_name">): string => (a.asset_code ? `${a.asset_code}, ${a.asset_name}` : a.asset_name);

/** The assets each kind can be recorded on: one held now, one that was impaired, or one that still has a surplus (which a sold one may). */
export function offeredFor(form: Pick<ValueChangeForm, "kind" | "category">, held: readonly HeldAsset[]): HeldAsset[] {
  if (form.kind === "surplus_transfer") return held.filter((a) => (a.revaluation_surplus_paise ?? 0) > 0);
  const now = held.filter((a) => !a.is_disposed);
  if (form.kind === "revaluation") return now.filter((a) => a.asset_category === form.category);
  return form.kind === "impairment_reversal" ? now.filter((a) => (a.impairment_paise ?? 0) > 0) : now;
}

/** The ones this entry is about: for a revaluation, those given a fair value; for the rest, those ticked. */
export function chosenFor(form: ValueChangeForm, held: readonly HeldAsset[]): HeldAsset[] {
  return offeredFor(form, held).filter((a) => { const b = form.assets[a.id]; return b && (form.kind === "revaluation" ? b.fair.trim() !== "" : b.chosen); });
}

/** Whether part of the class is left without a fair value, so the day the rest is revalued by is asked for. */
export const leavesSomeOut = (form: ValueChangeForm, held: readonly HeldAsset[]): boolean =>
  form.kind === "revaluation" && chosenFor(form, held).length > 0 && chosenFor(form, held).length < offeredFor(form, held).length;

const amountOf = (typed: string): number | null => (typed.trim() ? paiseFromRupeeInput(typed) : null);
const text = (typed: string): string | null => typed.trim() || null;
const WHOLE_YEARS = /^\d{1,3}$/;
/** A box the form was already asked about: one that holds no amount never goes as nought. */
function amountIn(typed: string): number {
  const paise = amountOf(typed);
  if (paise === null) throw new Error("A figure that could not be read was about to be sent. Check the boxes and try again.");
  return paise;
}

/** What its life, residual and rate were revised to, where they were. */
function revised(b: AssetBoxes): Pick<RevaluationIn["assets"][number], "useful_life_years" | "salvage_value_paise" | "wdv_rate_percent"> {
  return { ...(b.life.trim() ? { useful_life_years: Number(b.life) } : {}), ...(b.residual.trim() ? { salvage_value_paise: amountOf(b.residual) } : {}),
    ...(b.rate.trim() ? { wdv_rate_percent: b.rate.trim() } : {}) };
}

function boxesOf(form: ValueChangeForm, a: HeldAsset): TypedBox[] {
  const b = form.assets[a.id] ?? EMPTY_ASSET, of = namedAsset(a);
  if (form.kind === "surplus_transfer") return [[`Amount to move of ${of}`, b.amount]];
  const life: TypedBox[] = [[`Residual value of ${of}`, b.residual], [`Rate of ${of}`, b.rate, "percent"]];
  const without: TypedBox[] = form.kind === "impairment" ? [] : [[`${of} without the impairment`, b.unimpaired]];
  if (form.kind === "revaluation") return [[`Fair value of ${of}`, b.fair], ...without, ...life];
  return [[`Selling price of ${of}`, b.price], [`Value in use of ${of}`, b.use], ...without, ...life];
}

export type Read = { ok: true; body: Sent } | { ok: false; error: string };
const no = (error: string): { ok: false; error: string } => ({ ok: false, error });

function revaluation(all: Common, form: ValueChangeForm, chosen: HeldAsset[], someLeft: boolean): Read {
  const valuer = text(form.valuer), method = text(form.method);
  if (!valuer) return no("Say who valued the assets.");
  if (!form.independent || !form.registered || !form.market) return no("Answer the three questions about the valuation. The notes to the accounts have to say each of them.");
  if (!method) return no("Say how the fair values were found.");
  return { ok: true, body: { ...all, kind: "revaluation", asset_category: form.category, treatment: form.treatment, valuer_name: valuer, independent_valuer: form.independent === "yes",
    registered_valuer: form.registered === "yes", from_market_prices: form.market === "yes", method, rest_by: someLeft ? text(form.restBy) : null,
    assets: chosen.map((a) => { const b = form.assets[a.id]; return { asset_id: a.id, fair_value_paise: amountIn(b.fair), ...revised(b),
      ...(b.unimpaired.trim() ? { unimpaired_paise: amountOf(b.unimpaired) } : {}) }; }) } satisfies Sent };
}

function impairment(all: Common, form: ValueChangeForm, chosen: HeldAsset[]): Read {
  const reason = text(form.reason);
  if (!reason) return no(form.kind === "impairment" ? "Say what happened that the assets cannot bring back what they stand at." : "Say what has changed since the assets were written down.");
  if (form.together && chosen.length < 2) return no("A group is two assets or more. Tick the others, or record this one on its own.");
  if (form.together && !text(form.unit)) return no("Say what the group of assets is: a product line, a plant, a shop.");
  const group = { together: form.together, reason, selling_price_basis: text(form.priceBasis), value_in_use_estimated: form.estimated,
    discount_rate_percent: form.estimated ? null : text(form.rate), earlier_discount_rate_percent: form.estimated ? null : text(form.earlierRate),
    ...(form.together ? { unit_name: text(form.unit), selling_price_paise: amountOf(form.price), value_in_use_paise: amountOf(form.use) } : {}) };
  const recoverable = (a: HeldAsset) => { const b = form.assets[a.id]; return { asset_id: a.id, selling_price_paise: amountOf(b.price), value_in_use_paise: amountOf(b.use), ...revised(b),
    ...(b.goodwill ? { goodwill: b.goodwill === "yes" } : {}) }; };
  if (form.kind !== "impairment_reversal") return { ok: true, body: { ...all, kind: "impairment", ...group, assets: chosen.map(recoverable) } satisfies Sent };
  const without = (a: HeldAsset) => { const typed = form.assets[a.id].unimpaired; return typed.trim() ? { unimpaired_paise: amountOf(typed) } : {}; };
  return { ok: true, body: { ...all, kind: "impairment_reversal", ...group, exceptional_event: text(form.event), assets: chosen.map((a) => ({ ...recoverable(a), ...without(a) })) } satisfies Sent };
}

/** What to send, or the sentence that says what is still wanted. */
export function readValueChange(clientId: string, form: ValueChangeForm, held: readonly HeldAsset[]): Read {
  if (form.kind === "revaluation" && !form.category) return no("Choose the class of assets that was revalued.");
  const chosen = chosenFor(form, held);
  if (chosen.length === 0) return no(form.kind === "revaluation" ? "Give the assets of the class their fair value." : "Tick the assets this is about.");
  const group: TypedBox[] = form.together ? [["Selling price of the group", form.price], ["Value in use of the group", form.use]] : [];
  const rates: TypedBox[] = form.kind === "impairment" || form.kind === "impairment_reversal" ? [["Discount rate", form.rate, "percent"], ["Earlier discount rate", form.earlierRate, "percent"]] : [];
  const unread = unreadableBoxesSentence([...chosen.flatMap((a) => boxesOf(form, a)), ...group, ...rates]);
  if (unread) return no(unread);
  const badLife = chosen.find((a) => { const life = form.assets[a.id].life.trim(); return life !== "" && (!WHOLE_YEARS.test(life) || Number(life) < 1); });
  if (badLife) return no(`Useful life of ${namedAsset(badLife)}: whole years, counted from the day it was bought.`);
  if (!form.on) return no("Give the day this is as on.");
  const all: Common = { client_id: clientId, valued_on: form.on, note: text(form.note) };
  if (form.kind === "revaluation") return revaluation(all, form, chosen, leavesSomeOut(form, held));
  if (form.kind !== "surplus_transfer") return impairment(all, form, chosen);
  return { ok: true, body: { ...all, kind: "surplus_transfer", assets: chosen.map((a) => ({ asset_id: a.id, amount_paise: amountOf(form.assets[a.id].amount) })) } satisfies Sent };
}
