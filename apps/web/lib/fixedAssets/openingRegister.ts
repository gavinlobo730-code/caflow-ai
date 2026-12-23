/**
 * The spreadsheet side of the fixed-asset register import (accounting-18).
 *
 * LIKE `openingDocumentImport` AND `voucherImport`, THIS CONVERTS AND DECIDES
 * NOTHING. Which category Schedule II holds, which basis an asset gets, whether
 * an accumulated depreciation is possible for its cost, whether a code is already
 * on the register and what a re-upload means are all
 * `domain/fixed_assets/opening_register`'s answers (CLAUDE.md: zero business
 * logic in the frontend). What is here is what only the browser can do: name the
 * template's columns, turn a typed amount into integer paise through the ONE
 * parser, and turn the server's per-row verdicts back into what `CsvImportModal`
 * reports.
 *
 * MONEY: a REQUIRED amount that is blank travels as null — never as a nil — so the
 * server refuses it by row number. "Blank is 0" is how every optional amount
 * column in this app reads (`paiseFromRupeeInput`), and it is exactly wrong here:
 * a column header that did not match would otherwise arrive as a hundred assets
 * that have never been depreciated, to be charged from scratch on top of the
 * balance the opening trial balance carries. The dialog also blocks a blank in a
 * required column, so this is the second line, not the only one.
 *
 * THE POSITION DATE IS CHOSEN, NEVER DEFAULTED. It decides which month the next
 * depreciation run starts at. The choices are derived from the clock — a year
 * picker is never listed (`a-financial-year-choice-comes-from-the-clock`) — and
 * the server refuses anything that is not a month end that has passed. A date
 * INSIDE a year asks for one more column, what each asset had accumulated on the
 * 1 April before it, because the rest of that year is charged from there.
 */
import { checkedRows, type ImportCheck } from "../spreadsheet/importCheck.ts";
import { paiseFromRupeeInput } from "../money/rupeeInput.ts";
import { formatDate } from "../dates/format.ts";
import { financialYearChoices, financialYearOfMonth, fyRangeFor, monthEndsPassed } from "../dates/periods.ts";
import { toLocalISO, istToday } from "../dateMath.ts";
export interface OpeningRegisterColumn {
  key: string;
  label: string;
  required: boolean;
  hint?: string;
}

/** What the server answers for one row. */
export interface OpeningRegisterRowResult {
  row: number;
  asset_code: string;
  status: "new" | "would_create" | "already_recorded" | "rejected";
  problems: string[];
  warnings: string[];
  id: string | null;
}

export interface OpeningRegisterClassTotals {
  asset_category: string;
  assets: number;
  cost_paise: number;
  accumulated_paise: number;
  net_paise: number;
}

export interface OpeningRegisterResult {
  as_at: string;
  dry_run: boolean;
  received: number;
  created: number;
  would_create: number;
  already_recorded: number;
  rejected: number;
  cost_paise: number;
  accumulated_paise: number;
  net_paise: number;
  by_category: OpeningRegisterClassTotals[];
  gaps: string[];
  next_depreciation_month: string | null;
  ledger_note: string;
  rows: OpeningRegisterRowResult[];
}

/** One row as the server takes it. Money is paise or null; the rest is as typed. */
export interface OpeningRegisterRowOut {
  row: number;
  asset_code: string;
  asset_name: string;
  asset_category: string;
  purchase_date: string;
  put_to_use_date: string | null;
  cost_paise: number | null;
  accumulated_depreciation_paise: number | null;
  salvage_value_paise: number | null;
  depreciation_method: string | null;
  useful_life_years: string | null;
  wdv_rate_percent: string | null;
  it_block_key: string | null;
  location: string | null;
  notes: string | null;
  year_opening_accumulated_paise: number | null;
  igst_paise: number | null;
  cgst_paise: number | null;
  sgst_paise: number | null;
  credit_taken: string | null;
}

/**
 * The template's columns. `categories` and `blocks` are what the SERVER holds
 * (`GET /api/fixed-assets/categories` and `/income-tax-blocks`), used only to word
 * the hints — the browser keeps no list of them, the Schedule III caption lesson.
 * `yearOpened` is the 1 April the chosen date falls after, and only then is its column asked for.
 */
export function openingRegisterColumns(categories: string[] = [], blocks: string[] = [], yearOpened: string | null = null): OpeningRegisterColumn[] {
  return [
    { key: "asset_code", label: "Asset code", required: true,
      hint: "Your own tag — what a re-upload is recognised by. Not in the form FA-0001." },
    { key: "asset_name", label: "Asset name", required: true },
    { key: "asset_category", label: "Category", required: true,
      hint: categories.length
        ? `One of: ${categories.join(", ")}`
        : "A Schedule II category, as on Add Asset" },
    { key: "purchase_date", label: "Purchase date", required: true,
      hint: "dd-mm-yyyy or yyyy-mm-dd (not a two-digit year)" },
    { key: "cost", label: "Cost (₹)", required: true,
      hint: "What the asset stands at in the books, e.g. 12,50,000.00" },
    { key: "accumulated_depreciation", label: "Accumulated depreciation (₹)", required: true,
      hint: "As at the date you choose — write 0 if none, never leave it blank" },
    ...(yearOpened ? [{ key: "accumulated_at_year_open", label: `Accumulated depreciation on ${formatDate(yearOpened)} (₹)`, required: false,
      hint: "What the rest of this year is charged from. Blank only for an asset bought since, or land" }] : []),
    { key: "depreciation_method", label: "Method", required: false,
      hint: "WDV or SL — required except for Land" },
    { key: "put_to_use_date", label: "Put to use on", required: false,
      hint: "For the Income-tax Act s.32 working; never assumed to be the purchase date" },
    { key: "salvage_value", label: "Salvage value (₹)", required: false },
    { key: "useful_life_years", label: "Useful life (years)", required: false,
      hint: "Blank takes Schedule II's life for the category" },
    { key: "wdv_rate_percent", label: "WDV rate (%)", required: false,
      hint: "Blank takes the rate derived from the category's life" },
    { key: "it_block_key", label: "Income-tax block", required: false,
      hint: blocks.length ? `One of: ${blocks.join(", ")}` : "A class and its rate, e.g. as on the return's depreciation schedule" },
    { key: "igst", label: "IGST on the purchase (₹)", required: false },
    { key: "cgst", label: "CGST on the purchase (₹)", required: false },
    { key: "sgst", label: "SGST on the purchase (₹)", required: false },
    { key: "credit_taken", label: "Input credit taken", required: false,
      hint: "Yes or No, wherever tax on the purchase is given" },
    { key: "location", label: "Location", required: false },
    { key: "notes", label: "Notes", required: false },
  ];
}

const text = (v: string | undefined): string => (v ?? "").trim();
const orNull = (v: string | undefined): string | null => text(v) || null;

/** An amount cell, with the rupee sign and spaces taken off first. Commas are left for the one reader, which reads proper grouping and refuses a
 *  comma anywhere else (POST-A-570). */
function cleaned(v: string | undefined): string {
  return text(v).replace(/[\s₹]/g, "");
}

/** A REQUIRED amount: blank is null (unknown), never 0. */
function requiredAmount(v: string | undefined): number | null {
  const c = cleaned(v);
  return c === "" ? null : paiseFromRupeeInput(c);
}

/** An OPTIONAL amount: blank is nothing, which for a salvage value is 0. */
function optionalAmount(v: string | undefined): number | null {
  const c = cleaned(v);
  return c === "" ? 0 : paiseFromRupeeInput(c);
}

/**
 * Spreadsheet rows → the rows the server judges.
 *
 * `rowNumbers` are the preview's own numbers for the rows handed over — the
 * dialog passes only the rows that cleared ITS checks, so position is not number.
 */
export function buildOpeningRegisterRows(
  rows: Record<string, string>[], rowNumbers?: number[],
): OpeningRegisterRowOut[] {
  return rows.map((r, i) => ({
    row: rowNumbers?.[i] ?? i + 1,
    asset_code: text(r.asset_code),
    asset_name: text(r.asset_name),
    asset_category: text(r.asset_category),
    purchase_date: text(r.purchase_date),
    put_to_use_date: orNull(r.put_to_use_date),
    cost_paise: requiredAmount(r.cost),
    accumulated_depreciation_paise: requiredAmount(r.accumulated_depreciation),
    salvage_value_paise: optionalAmount(r.salvage_value),
    depreciation_method: orNull(r.depreciation_method),
    useful_life_years: orNull(r.useful_life_years),
    wdv_rate_percent: orNull(r.wdv_rate_percent),
    it_block_key: orNull(r.it_block_key),
    location: orNull(r.location),
    notes: orNull(r.notes),
    // Blank stays unknown: the server knows which assets had to state it.
    year_opening_accumulated_paise: requiredAmount(r.accumulated_at_year_open),
    igst_paise: optionalAmount(r.igst),
    cgst_paise: optionalAmount(r.cgst),
    sgst_paise: optionalAmount(r.sgst),
    credit_taken: orNull(r.credit_taken),
  }));
}

export interface ImportOutcome {
  imported: number;
  errors: string[];
  skipped: number;
  skippedDetail: string[];
}

const who = (r: { row: number; asset_code: string }) =>
  `${r.asset_code ? `Asset ${r.asset_code}` : "Asset with no code"} (row ${r.row})`;

/** The server's verdicts as the dialog's counters and lists: an asset already on
 *  the register is SKIPPED (which is what a re-upload is), a refused one is an
 *  ERROR carrying its code, its row and ALL its problems. */
export function openingRegisterOutcome(result: OpeningRegisterResult): ImportOutcome {
  const rows = Array.isArray(result.rows) ? result.rows : [];
  return {
    imported: result.created,
    skipped: result.already_recorded,
    skippedDetail: rows
      .filter((r) => r.status === "already_recorded")
      .map((r) => `${who(r)}: already on the register — nothing added`),
    errors: rows
      .filter((r) => r.status === "rejected")
      .map((r) => `${who(r)}: ${(Array.isArray(r.problems) ? r.problems : []).join(" ")}`),
  };
}

/** The dry run's verdicts, a new row carrying the server's warnings about it, and what the register would be missing. */
export function openingRegisterCheckFrom(result: OpeningRegisterResult): ImportCheck {
  return {
    rows: (Array.isArray(result.rows) ? result.rows : []).flatMap((r) =>
      checkedRows([r.row], r.status, r.status === "rejected" ? r.problems : r.warnings, "Already on the register")),
    notes: Array.isArray(result.gaps) ? result.gaps : [],
  };
}

/** What the screen says once the dialog closes. */
export function openingRegisterHeadline(
  result: OpeningRegisterResult, rupees: (p: number) => string,
): string {
  const n = result.created;
  const parts = [
    `${n} asset${n === 1 ? "" : "s"} brought over as at ${formatDate(result.as_at)}`
    + (n ? ` — cost ${rupees(result.cost_paise)}, accumulated depreciation `
      + `${rupees(result.accumulated_paise)}, net block ${rupees(result.net_paise)}` : ""),
  ];
  if (result.already_recorded) parts.push(`${result.already_recorded} already on the register`);
  if (result.rejected) parts.push(`${result.rejected} refused`);
  return `${parts.join("; ")}.`;
}

/** The warnings the server attached to rows that DID land, each with its asset. */
export function openingRegisterWarnings(result: OpeningRegisterResult): string[] {
  const rows = Array.isArray(result.rows) ? result.rows : [];
  return rows
    .filter((r) => r.status === "new" && Array.isArray(r.warnings) && r.warnings.length > 0)
    .flatMap((r) => r.warnings.map((w) => `${who(r)}: ${w}`));
}

export interface PositionChoice {
  /** ISO date, which the server reads. */
  value: string;
  label: string;
  /** For a date inside a financial year, the 1 April that year opened on; null for a 31 March. */
  yearOpened: string | null;
}

/**
 * The dates a position can be stated as at, newest first, derived from the clock: the month ends of the last twelve months, and the 31 Marches
 * before those. A date that has not come is not offered: an accumulated depreciation cannot be stated as at it (the server refuses it too).
 */
export function positionChoices(years: number = 4, today: Date = istToday()): PositionChoice[] {
  // The ONE local-calendar formatter, not a copy: a copy is correct on the day it is
  // written and is what a UTC read-back (toISOString) turns into at 00:20 IST.
  const todayIso = toLocalISO(today);
  const yearEnds = financialYearChoices(years + 1, today).map((fy) => fyRangeFor(fy).end).filter((end) => end <= todayIso).slice(0, years);
  return [...new Set([...monthEndsPassed(12, today), ...yearEnds])].sort().reverse().map((value) => {
    const fy = financialYearOfMonth(value.slice(0, 7), today);
    const closes = fyRangeFor(fy).end === value;
    return {
      value,
      label: closes ? `${formatDate(value)}, the end of FY ${fy}` : `${formatDate(value)}, inside FY ${fy}`,
      yearOpened: closes ? null : fyRangeFor(fy).start,
    };
  });
}
