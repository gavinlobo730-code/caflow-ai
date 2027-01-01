/**
 * What the group-accounts forms hold as text, and what is sent for it (POST-B-191; associates, joint ventures, steps and cash flows, POST-A-982).
 *
 * An amount "in its own currency" is in that currency's smallest unit, whose decimals the server serves with the currency; an amount in rupees is in paise. A box
 * that cannot be read stops the save and is named, and an empty box that means "not stated" is sent as null and never as nil: a nil brought forward and one the
 * server works out from the year before are different answers. What the figures come to, and what is missing, are the server's.
 */
import type { MemberIn, MemberYearIn } from "../../contract/routes.generated.ts";
import { currencyInputFromMinor, signedMinorFromCurrencyInput } from "../money/currencyAmount.ts";
import { bpsFromPercentInput, rupeeInputFromPaise } from "../money/rupeeInput.ts";

type Side = "equity_and_liabilities" | "assets" | "income" | "expenses";
interface Line { line: string; side: Side; at_the_day_bought: boolean }
interface CashLine { line: string; section: "operating" | "investing" | "financing" }
interface Lines { balance_sheet: readonly Line[]; profit_and_loss: readonly Line[]; cash: readonly CashLine[] }

const RUPEES = 2;
export const NO_LINES: Lines = { balance_sheet: [], profit_and_loss: [], cash: [] };

/** A stored rate as the text of its box: PostgREST hands NUMERIC(18,8) back as a number, and a small one must not show as 1.2e-7. */
export function rateText(rate: string | number | null | undefined): string {
  if (rate === null || rate === undefined) return "";
  const text = typeof rate === "number" ? rate.toFixed(8) : rate;
  return text.includes(".") ? text.replace(/0+$/, "").replace(/\.$/, "") : text;
}

const amountText = (minor: number | null | undefined, unit: number) => (minor === null || minor === undefined ? "" : currencyInputFromMinor(minor, unit));
const nilIsEmpty = (minor: number | null | undefined, unit: number) => (minor ? currencyInputFromMinor(minor, unit) : "");
const percentText = (bps: number | null | undefined) => (bps === null || bps === undefined ? "" : rupeeInputFromPaise(bps).replace(/\.00$/, ""));

/** The boxes of a form that could not be read, by the names the person sees. */
class Reader {
  readonly unread: string[] = [];
  amount(name: string, text: string, unit: number): number | null {
    if (text.trim() === "") return null;
    const minor = signedMinorFromCurrencyInput(text, unit);
    if (minor === null) this.unread.push(name);
    return minor;
  }
  percent(name: string, text: string): number | null {
    if (text.trim() === "") return null;
    const bps = bpsFromPercentInput(text);
    if (bps === null) this.unread.push(name);
    return bps;
  }
  problem(): string | null {
    return this.unread.length ? `${this.unread.join(", ")}: this is not an amount that can be read.` : null;
  }
}

export type Read<T> = { body: T; problem: null } | { body: null; problem: string };
const answer = <T>(read: Reader, body: T): Read<T> => {
  const problem = read.problem();
  return problem ? { body: null, problem } : { body, problem: null };
};

// ── a member ────────────────────────────────────────────────────────────────

export type MemberKind = MemberIn["kind"];
/** Shares bought or sold on a day other than the one control began. */
export interface StepForm { key: number; day: string; what: "bought" | "sold"; percent: string; equity: string; profit: string }
export const oneMoreStep = (steps: readonly StepForm[]): StepForm[] => [...steps, { key: Math.max(0, ...steps.map((s) => s.key + 1)), day: "", what: "bought", percent: "", equity: "", profit: "" }];
/** The server works steps out for these two, in rupee books. */
export const mayHaveSteps = (f: Pick<MemberForm, "kind" | "currency">) => (f.kind === "subsidiary" || f.kind === "associate") && f.currency === "INR";

export interface MemberForm {
  ownClientId: string; name: string; kind: MemberKind; country: string; currency: string; operation: "" | "integral" | "non_integral";
  holding: string; voting: string; controlNature: string; controlFrom: string; controlTo: string; accountId: string; investment: string;
  capital: string; reserves: string; preference: string; rate: string; minorityBearsLosses: boolean; leftOut: "" | "temporary" | "restricted"; leftOutReason: string; steps: StepForm[];
}

interface StoredMember {
  name: string; kind: MemberKind; member_client_id: string | null; country: string; currency: string; operation: "integral" | "non_integral" | null; holding_bps: number;
  voting_bps: number | null; control_nature: string | null; control_from: string; control_to: string | null; investment_account_id: string | null; investment_paise: number | null;
  capital_at_control: number; reserves_at_control: number; preference_at_control: number; rate_at_control: string | number | null; minority_bears_losses: boolean;
  left_out: "temporary" | "restricted" | null; left_out_reason: string | null;
  holding_changes: readonly { changed_on: string; bps: number; equity: number | null; profit_before: number | null }[];
}

export function memberForm(m: StoredMember | null, unit: number): MemberForm {
  return {
    ownClientId: m?.member_client_id ?? "", name: m?.name ?? "", kind: m?.kind ?? "subsidiary", country: m?.country ?? "India", currency: m?.currency ?? "INR", operation: m?.operation ?? "",
    holding: m ? percentText(m.holding_bps) : "100", voting: percentText(m?.voting_bps), controlNature: m?.control_nature ?? "", controlFrom: m?.control_from ?? "", controlTo: m?.control_to ?? "",
    accountId: m?.investment_account_id ?? "", investment: amountText(m?.investment_paise, RUPEES), capital: nilIsEmpty(m?.capital_at_control, unit), reserves: nilIsEmpty(m?.reserves_at_control, unit),
    preference: nilIsEmpty(m?.preference_at_control, unit), rate: rateText(m?.rate_at_control), minorityBearsLosses: m?.minority_bears_losses ?? false, leftOut: m?.left_out ?? "",
    leftOutReason: m?.left_out_reason ?? "",
    steps: (m?.holding_changes ?? []).map((c, key) => ({
      key, day: c.changed_on, what: c.bps < 0 ? "sold" : "bought", percent: percentText(Math.abs(c.bps)), equity: amountText(c.equity, unit), profit: amountText(c.profit_before, unit),
    })),
  };
}

export function memberBody(clientId: string, f: MemberForm, unit: number): Read<MemberIn> {
  const read = new Reader();
  const foreign = f.currency !== "INR";
  const branch = f.kind === "branch";
  const steps = mayHaveSteps(f) ? f.steps.map((s, i) => {
    const held = read.percent(`What was ${s.what} in step ${i + 1}`, s.percent) ?? 0;
    return { changed_on: s.day, bps: s.what === "sold" ? -held : held, equity: read.amount(`What the company was worth in step ${i + 1}`, s.equity, unit),
      profit_before: read.amount(`The year's profit by then in step ${i + 1}`, s.profit, unit) };
  }) : [];
  return answer(read, {
    client_id: clientId, name: f.name.trim(), kind: f.kind, member_client_id: f.ownClientId || null, country: f.country.trim() || "India", currency: f.currency,
    operation: foreign && f.operation ? f.operation : null, holding_bps: branch ? 10_000 : (read.percent("The holding", f.holding) ?? 0), voting_bps: branch ? null : read.percent("The voting power", f.voting),
    control_nature: f.controlNature.trim() || null, control_from: f.controlFrom, control_to: f.controlTo || null, investment_account_id: f.accountId || null,
    investment_paise: read.amount("What the investment stands at", f.investment, RUPEES), capital_at_control: read.amount("Share capital on that day", f.capital, unit) ?? 0,
    reserves_at_control: read.amount("Reserves on that day", f.reserves, unit) ?? 0,
    preference_at_control: f.kind === "joint_venture" ? 0 : read.amount("Preference shares held by others on that day", f.preference, unit) ?? 0,
    rate_at_control: foreign ? f.rate.trim() || null : null, minority_bears_losses: f.kind === "subsidiary" && f.minorityBearsLosses, left_out: branch ? null : f.leftOut || null,
    left_out_reason: branch || !f.leftOut ? null : f.leftOutReason.trim() || null, holding_changes: steps,
  });
}

// ── what is stated for it for a year ─────────────────────────────────────────

export interface YearForm {
  closingRate: string; averageRate: string; rateSource: string; statementTo: string; broughtForward: string; otherMovement: string; preference: string; preferenceDividend: string;
  absorbedBefore: string; policyNote: string;
  /** {line: the text of its box, in the member's own currency}. */
  own: Record<string, string>;
  /** {line: the text of its rupee box}, for what an integral operation carries at the rate of the day it was bought and what follows it. */
  rupees: Record<string, string>;
  /** {line of the cash flow statement: the text of its box, in its own currency}, and the four that are not lines of it. */
  cash: Record<string, string>; workingCapital: string; incomeTax: string; openingCash: string; closingCash: string;
  /** What was paid or got for a company bought or sold in the year, and the part of it in cash, in rupees. */
  price: string; priceInCash: string;
}

interface StoredCash { operating: number; working_capital: number; income_tax: number; investing: Record<string, number>; financing: Record<string, number>; opening: number; closing: number }
interface StoredYear {
  closing_rate: string | number | null; average_rate: string | number | null; rate_source: string | null; statement_to: string | null; brought_forward_paise: number | null;
  other_movement_paise: number | null; preference_amount: number; preference_dividend: number; absorbed_before_paise: number | null; policy_note: string | null;
  statement: { balance_sheet?: Record<string, number>; profit_and_loss?: Record<string, number> } | null; stated_figures: Record<string, number> | null;
  cash_flow: StoredCash | null; consideration_paise: number | null; consideration_cash_paise: number | null;
}

/** The line of the cash flow statement that is one figure and not a list of them. */
const operating = (lines: Lines) => lines.cash.find((l) => l.section === "operating")?.line ?? "";

const texts = (of: Record<string, number> | null | undefined, unit: number) => Object.fromEntries(Object.entries(of ?? {}).map(([line, minor]) => [line, currencyInputFromMinor(minor, unit)]));

export function yearForm(y: StoredYear | null, unit: number, lines: Lines = NO_LINES): YearForm {
  const moved = y?.cash_flow ?? null;
  return {
    closingRate: rateText(y?.closing_rate), averageRate: rateText(y?.average_rate), rateSource: y?.rate_source ?? "", statementTo: y?.statement_to ?? "",
    broughtForward: amountText(y?.brought_forward_paise, RUPEES), otherMovement: amountText(y?.other_movement_paise, RUPEES), preference: nilIsEmpty(y?.preference_amount, unit),
    preferenceDividend: nilIsEmpty(y?.preference_dividend, unit), absorbedBefore: amountText(y?.absorbed_before_paise, RUPEES), policyNote: y?.policy_note ?? "",
    own: { ...texts(y?.statement?.balance_sheet, unit), ...texts(y?.statement?.profit_and_loss, unit) }, rupees: texts(y?.stated_figures, RUPEES),
    cash: { ...(moved ? { [operating(lines)]: currencyInputFromMinor(moved.operating, unit) } : {}), ...texts(moved?.investing, unit), ...texts(moved?.financing, unit) },
    workingCapital: nilIsEmpty(moved?.working_capital, unit), incomeTax: nilIsEmpty(moved?.income_tax, unit), openingCash: amountText(moved?.opening, unit), closingCash: amountText(moved?.closing, unit),
    price: amountText(y?.consideration_paise, RUPEES), priceInCash: amountText(y?.consideration_cash_paise, RUPEES),
  };
}

/** Nothing typed in any of the cash boxes is no cash flow stated, which is not one of nil. */
function statedCash(read: Reader, f: YearForm, lines: Lines, unit: number): StoredCash | null {
  if (![...Object.values(f.cash), f.workingCapital, f.incomeTax, f.openingCash, f.closingCash].some((text) => text.trim())) return null;
  const of = (section: CashLine["section"]) => Object.fromEntries(lines.cash.filter((l) => l.section === section)
    .map((l) => [l.line, read.amount(l.line, f.cash[l.line] ?? "", unit)] as const).filter((x): x is readonly [string, number] => x[1] !== null));
  return {
    operating: of("operating")[operating(lines)] ?? 0, working_capital: read.amount("The change in working capital", f.workingCapital, unit) ?? 0,
    income_tax: read.amount("Income tax paid", f.incomeTax, unit) ?? 0, investing: of("investing"), financing: of("financing"),
    opening: read.amount("Cash at the beginning", f.openingCash, unit) ?? 0, closing: read.amount("Cash at the end", f.closingCash, unit) ?? 0,
  };
}

export function yearBody(clientId: string, financialYear: string, f: YearForm, lines: Lines, about: { unit: number; foreign: boolean; statesItsOwn: boolean; integral: boolean; statesItsCash: boolean; hasAPrice: boolean }): Read<MemberYearIn> {
  const read = new Reader();
  const stated = (from: Record<string, string>, of: readonly Line[], unit: number, says: string) =>
    Object.fromEntries(of.map((l) => [l.line, read.amount(`${l.line}${says}`, from[l.line] ?? "", unit)] as const).filter((x): x is readonly [string, number] => x[1] !== null));
  const sheet = stated(f.own, lines.balance_sheet, about.unit, "");
  const earned = stated(f.own, lines.profit_and_loss, about.unit, "");
  return answer(read, {
    client_id: clientId, financial_year: financialYear, closing_rate: about.foreign ? f.closingRate.trim() || null : null, average_rate: about.foreign ? f.averageRate.trim() || null : null,
    rate_source: about.foreign ? f.rateSource.trim() || null : null,
    statement: about.statesItsOwn && (Object.keys(sheet).length || Object.keys(earned).length) ? { balance_sheet: sheet, profit_and_loss: earned } : null,
    statement_to: about.statesItsOwn ? f.statementTo || null : null, brought_forward_paise: about.foreign ? read.amount("The profits of the earlier years", f.broughtForward, RUPEES) : null,
    other_movement_paise: about.foreign ? read.amount("What else moved its reserves or capital", f.otherMovement, RUPEES) : null,
    stated_figures: about.integral ? stated(f.rupees, [...lines.balance_sheet, ...lines.profit_and_loss], RUPEES, " in rupees") : {},
    preference_amount: read.amount("Preference shares held by others", f.preference, about.unit) ?? 0,
    preference_dividend: read.amount("The dividend on them", f.preferenceDividend, about.unit) ?? 0,
    absorbed_before_paise: read.amount("Losses taken before this year", f.absorbedBefore, RUPEES), policy_note: f.policyNote.trim() || null,
    cash_flow: about.statesItsCash ? statedCash(read, f, lines, about.unit) : null,
    consideration_paise: about.hasAPrice ? read.amount("The whole price", f.price, RUPEES) : null, consideration_cash_paise: about.hasAPrice ? read.amount("The price in cash", f.priceInCash, RUPEES) : null,
  });
}
