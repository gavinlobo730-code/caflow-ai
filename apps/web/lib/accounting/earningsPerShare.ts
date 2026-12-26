/**
 * Earnings per equity share on a company's profit and loss statement (POST-C-151): the shapes the server serves, and the form a CA records
 * a company's shares on. Every figure and every sentence is the server's (domain/reporting/earnings_per_share.py). This file only turns what
 * was typed into the body its route takes, or says which box could not be read.
 */

import { AMOUNT_MAY_LOOK_LIKE, paiseFromRupeeInput, plainDecimalText, rupeeInputFromPaise } from "../money/rupeeInput.ts";

export interface EarningsPerShareBlock {
  heading: string;
  /** Paise a share. Null is "not worked out", never nil: a note says why. */
  rows: { label: string; paise: number | null; prior_paise: number | null }[];
  notes: string[];
  /** Said instead of the rows where nothing can be worked out. */
  gap: string | null;
  financial_year: string;
}

export interface EquityShareFacts {
  weighted_average_shares: number;
  nominal_value_paise: number;
  preference_dividend_paise: number;
  has_potential_shares: boolean | null;
  potential_shares: number | null;
  potential_shares_earnings_paise: number | null;
  prior_weighted_average_shares: number | null;
  prior_potential_shares: number | null;
  note: string | null;
}

export interface EquitySharesView {
  client_id: string;
  financial_year: string;
  is_company: boolean;
  facts: EquityShareFacts | null;
  last_year: EquityShareFacts | null;
}

export type PotentialShares = "" | "no" | "yes";

export interface EquitySharesForm {
  shares: string; nominal: string; preference: string; potential: PotentialShares; potentialShares: string; potentialEarnings: string;
  priorShares: string; priorPotential: string; note: string;
}

const text = (n: number | null | undefined) => (n === null || n === undefined ? "" : String(n));
const rupees = (paise: number | null | undefined) => (paise === null || paise === undefined ? "" : rupeeInputFromPaise(paise));

export function formOf(facts: EquityShareFacts | null): EquitySharesForm {
  return {
    shares: text(facts?.weighted_average_shares), nominal: rupees(facts?.nominal_value_paise),
    preference: rupees(facts?.preference_dividend_paise),
    potential: facts?.has_potential_shares === true ? "yes" : facts?.has_potential_shares === false ? "no" : "",
    potentialShares: text(facts?.potential_shares), potentialEarnings: rupees(facts?.potential_shares_earnings_paise),
    priorShares: text(facts?.prior_weighted_average_shares), priorPotential: text(facts?.prior_potential_shares), note: facts?.note ?? "",
  };
}

/** A number of shares as typed: whole, with commas only where they are usually written. Null where it is not one. */
export function sharesFromInput(raw: string): number | null {
  const s = plainDecimalText(raw);
  if (s === null || !/^\d+$/.test(s)) return null;
  const n = Number(s);
  return Number.isSafeInteger(n) ? n : null;
}

/** The body the route takes, or the sentence that says which box to put right. The server judges the figures themselves. */
export function factsFrom(f: EquitySharesForm): { ok: true; facts: EquityShareFacts } | { ok: false; error: string } {
  const say = (error: string) => ({ ok: false as const, error });
  const shares = sharesFromInput(f.shares);
  if (shares === null) return say("Type the weighted average number of equity shares as a whole number, for example 1,00,000.");
  const nominal = f.nominal.trim() === "" ? null : paiseFromRupeeInput(f.nominal);
  if (nominal === null) return say(`The nominal value could not be read. ${AMOUNT_MAY_LOOK_LIKE}`);
  if (f.preference.trim() === "") return say("Type the preference dividend for the year, or 0 where there is none.");
  const preference = paiseFromRupeeInput(f.preference);
  if (preference === null) return say(`The preference dividend could not be read. ${AMOUNT_MAY_LOOK_LIKE}`);
  let more: number | null = null, adds: number | null = null;
  if (f.potential === "yes") {
    more = sharesFromInput(f.potentialShares);
    if (more === null) return say("Type the number of shares the potential equity shares would add, as a whole number.");
    if (f.potentialEarnings.trim() === "") return say("Type what conversion would add to the year's profit after tax, or 0 where it adds nothing.");
    adds = paiseFromRupeeInput(f.potentialEarnings);
    if (adds === null) return say(`What conversion would add to the profit could not be read. ${AMOUNT_MAY_LOOK_LIKE}`);
  }
  const prior = f.priorShares.trim() === "" ? null : sharesFromInput(f.priorShares);
  if (f.priorShares.trim() !== "" && prior === null) return say("Type last year's number of shares after the change as a whole number, or leave the box blank.");
  const priorMore = f.priorPotential.trim() === "" ? null : sharesFromInput(f.priorPotential);
  if (f.priorPotential.trim() !== "" && priorMore === null) {
    return say("Type last year's potential shares after the change as a whole number, or leave the box blank.");
  }
  return {
    ok: true,
    facts: {
      weighted_average_shares: shares, nominal_value_paise: nominal, preference_dividend_paise: preference,
      has_potential_shares: f.potential === "" ? null : f.potential === "yes", potential_shares: more, potential_shares_earnings_paise: adds,
      prior_weighted_average_shares: prior, prior_potential_shares: priorMore, note: f.note.trim() || null,
    },
  };
}
