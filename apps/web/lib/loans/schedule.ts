/**
 * A loan's repayment schedule as the screen sends and reads it (POST-B-240). The SERVER works out a schedule, checks a lender's and says what a year end owes
 * (`domain/loans/schedule.py`); here a spreadsheet's cells are read with the one amount reader and the one date reader, and nothing is added up.
 */
import { parseTypedDate } from "../dates/typedDate.ts";
import { paiseFromRupeeInput } from "../money/rupeeInput.ts";

export interface InstalmentOut { instalment_no: number | null; due_on: string; instalment_paise: number; principal_paise: number; interest_paise: number; balance_paise: number }

export interface LedgerChoice { id: string; account_code: string | null; account_name: string }

export interface LoanScheduleRead {
  schedule: {
    source: "lenders_own" | "worked_out"; source_words: string; note: string | null; principal_account_id: string; principal_account_name: string | null;
    interest_account_id: string; interest_account_name: string | null; lender_is_a_bank: boolean | null; annual_rate_bps: number | null; file_name: string | null; made_on: string | null;
  } | null;
  instalments: { id: string; instalment_no: number; due_on: string; instalment_paise: number; principal_paise: number; interest_paise: number; balance_paise: number; paid_on: string | null }[];
  said: string[];
  ledgers?: { loan: LedgerChoice[]; interest: LedgerChoice[] };
}

export interface LoansAtYearEndRead {
  financial_year: string; as_at: string;
  loans: { loan_id: string; lender_name: string; source_words: string; balance_paise: number; due_within_twelve_months_paise: number; due_later_paise: number;
    interest_in_the_year_paise: number; interest_not_yet_due_paise: number; interest_not_yet_due_days: number }[];
  ledgers: { account_id: string; account_name: string; lenders: string[]; schedules_paise: number; books_paise: number; difference_paise: number }[];
  without_a_schedule: string[]; notes: string[];
}

export const SCHEDULE_COLUMNS = [
  { key: "instalment_no", label: "Instalment no.", required: false, hint: "The lender's own number. Leave out to number them in order" },
  { key: "due_date", label: "Due date", required: true, hint: "dd/mm/yyyy" },
  { key: "instalment", label: "Instalment (₹)", required: true, hint: "The whole EMI" },
  { key: "principal", label: "Principal (₹)", required: true, hint: "What of it repays the loan" },
  { key: "interest", label: "Interest (₹)", required: true, hint: "What of it is interest" },
  { key: "balance", label: "Balance after (₹)", required: true, hint: "What is owed after this instalment" },
];

const cell = (v: string | undefined) => (v ?? "").replace(/[\s₹]/g, "");
/** A blank box is no amount here: the one reader answers nil for it, which is right for a form and wrong for a lender's file. */
const readAmount = (v: string | undefined): number | null => (cell(v) === "" ? null : paiseFromRupeeInput(cell(v)));
const AMOUNTS = ["instalment", "principal", "interest", "balance"] as const;

/** What is wrong with one row of the lender's file, in words for the row. A blank cell is the dialog's own to say: every amount and the date are required columns. */
export function scheduleRowProblems(row: Record<string, string>): string[] {
  const out: string[] = [];
  const due = parseTypedDate(row.due_date);
  if (due.kind === "error") out.push(due.message);
  for (const key of AMOUNTS) {
    if (readAmount(row[key]) === null && cell(row[key]) !== "") out.push(`${SCHEDULE_COLUMNS.find((c) => c.key === key)?.label} is not an amount`);
  }
  const no = cell(row.instalment_no);
  if (no !== "" && !/^[1-9]\d{0,3}$/.test(no)) out.push("Instalment no. is not a whole number");
  return out;
}

/** The rows as the server takes them. A row that cannot be read is an error and never left out quietly: a schedule with a month missing splits every later line wrong. */
export function scheduleRows(rows: Record<string, string>[]): InstalmentOut[] {
  return rows.map((row, i) => {
    const due = parseTypedDate(row.due_date);
    const [instalment, principal, interest, balance] = AMOUNTS.map((key) => readAmount(row[key]));
    if (due.kind !== "date" || instalment === null || principal === null || interest === null || balance === null) throw new Error(`Row ${i + 1} cannot be read.`);
    const no = cell(row.instalment_no);
    return { instalment_no: no === "" ? null : Number(no), due_on: due.iso, instalment_paise: instalment, principal_paise: principal, interest_paise: interest, balance_paise: balance };
  });
}
