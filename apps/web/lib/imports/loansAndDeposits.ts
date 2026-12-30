/**
 * A file of a client's loans, and one of its fixed deposits, onto the routes their forms use (POST-B-213). Pure: rows in, what to send and what is wrong out.
 * The server asks the client, the permission and every rule again; a blank maturity amount is worked out there from the deposit's own terms, never here.
 */
import { choiceIn, dayIn, amountIn, words, type Cells } from "./cells.ts";
import { bpsFromPercentInput } from "../money/rupeeInput.ts";
import type { Answer, Body } from "../api/contract.ts";

export interface NamedClient { id: string; name: string }
type Loan = "POST /api/accounting/loans";
type Deposit = "POST /api/accounting/fixed-deposits";
type Built<R extends Loan | Deposit> = { records: { row: number; body: Body<R> }[]; errors: string[] };

const CLIENT = { key: "client", label: "Client", required: true, hint: "The client's name, as on the client list" };
const LOAN_TYPES: Record<Answer<Loan, "loan_type">, readonly string[]> = {
  term_loan: ["term loan"], overdraft: ["od", "bank overdraft"], cc: ["cash credit"], home_loan: ["housing loan"], vehicle_loan: ["car loan"], personal_loan: [], other: [],
};
const PAID: Record<Answer<Deposit, "interest_terms">, readonly string[]> = { compounded: ["added to the deposit", "cumulative"], paid_out: ["paid as it falls due", "non cumulative"], at_maturity: ["simple interest at maturity"] };
const EVERY: Record<`${Answer<Deposit, "compounding_months">}`, readonly string[]> = { "1": ["month", "monthly"], "3": ["quarter", "quarterly"], "6": ["half year", "half yearly"], "12": ["year", "yearly"] };
const DAYS: Record<Answer<Deposit, "days_left_terms">, readonly string[]> = { simple_365: ["365"], simple_actual: ["actual"], none: ["no"] };
const YES_NO: Record<"yes" | "no", readonly string[]> = { yes: ["y", "true"], no: ["n", "false"] };

const LOAN = [
  { key: "lender", label: "Lender", required: true, hint: "The bank or company that lent it" },
  { key: "loan_type", label: "Type", required: true, hint: "term loan / overdraft / cash credit / home loan / vehicle loan / personal loan / other" },
  { key: "account_number", label: "Account No", required: false },
  { key: "principal", label: "Principal (₹)", required: true, hint: "The sum borrowed" },
  { key: "outstanding", label: "Outstanding (₹)", required: true, hint: "What is owed now. 0 if it is repaid" },
  { key: "interest_rate", label: "Rate (% a year)", required: true, hint: "e.g. 10.5" },
  { key: "emi", label: "EMI (₹)", required: false },
  { key: "disbursed_on", label: "Disbursed On", required: true, hint: "YYYY-MM-DD" },
  { key: "matures_on", label: "Ends On", required: false, hint: "YYYY-MM-DD" },
  { key: "notes", label: "Notes", required: false },
];
const DEPOSIT = [
  { key: "bank", label: "Bank", required: true },
  { key: "fd_number", label: "FD No", required: false },
  { key: "principal", label: "Principal (₹)", required: true },
  { key: "interest_rate", label: "Rate (% a year)", required: true, hint: "e.g. 7.1" },
  { key: "start_date", label: "Start Date", required: true, hint: "YYYY-MM-DD" },
  { key: "maturity_date", label: "Maturity Date", required: true, hint: "YYYY-MM-DD" },
  { key: "maturity_amount", label: "Maturity Amount (₹)", required: false, hint: "Only the amount printed on the receipt. Blank: worked out from the terms below, if given" },
  { key: "interest_paid", label: "Interest Is", required: false, hint: "added to the deposit / paid as it falls due / simple interest at maturity" },
  { key: "added_every", label: "Added Every", required: false, hint: "month / quarter / half year / year, where it is added to the deposit" },
  { key: "days_left", label: "Days Left Over", required: false, hint: "365 / actual / no: how the receipt counts the days after the last whole period" },
  { key: "tds", label: "TDS Applies", required: false, hint: "yes or no. Blank is yes" },
  { key: "notes", label: "Notes", required: false },
];
/** The client is a column only where the file may hold several clients'. */
export const loanColumns = (inOneClient: boolean) => (inOneClient ? LOAN : [CLIENT, ...LOAN]);
export const depositColumns = (inOneClient: boolean) => (inOneClient ? DEPOSIT : [CLIENT, ...DEPOSIT]);

/** The rate of a year as the per cent. the route takes, null where it is not one. */
function rateIn(v: string | undefined): number | null {
  const bps = bpsFromPercentInput(words(v).replace(/[\s%]/g, ""));
  return bps === null || bps <= 0 ? null : bps / 100;
}

function eachRow<R extends Loan | Deposit>(rows: Cells[], clients: NamedClient[], clientId: string | undefined, rowNumbers: number[] | undefined,
  read: (r: Cells, wrong: (what: string) => null, client_id: string) => Body<R> | null): Built<R> {
  const byName = new Map<string, string[]>();
  for (const c of clients) byName.set(c.name.trim().toLowerCase(), [...(byName.get(c.name.trim().toLowerCase()) ?? []), c.id]);
  const out: Built<R> = { records: [], errors: [] };
  rows.forEach((r, i) => {
    const row = rowNumbers?.[i] ?? i + 1;
    const wrong = (what: string) => { out.errors.push(`Row ${row}: ${what}`); return null; };
    const ids = clientId ? [clientId] : byName.get(words(r.client).toLowerCase()) ?? [];
    if (ids.length !== 1) { wrong(ids.length ? `two clients are called "${words(r.client)}". Record this one on the form.` : `no client is called "${words(r.client)}".`); return; }
    const body = read(r, wrong, ids[0]);
    if (body) out.records.push({ row, body });
  });
  return out;
}

export function buildLoans(rows: Cells[], clients: NamedClient[], clientId?: string, rowNumbers?: number[]): Built<Loan> {
  return eachRow<Loan>(rows, clients, clientId, rowNumbers, (r, wrong, client_id) => {
    const type = choiceIn(r.loan_type, LOAN_TYPES), principal = amountIn(r.principal), outstanding = amountIn(r.outstanding), rate = rateIn(r.interest_rate);
    const emi = words(r.emi) ? amountIn(r.emi) : 0, from = dayIn(r.disbursed_on), to = words(r.matures_on) ? dayIn(r.matures_on) : "";
    if (!words(r.lender)) return wrong("say who lent it.");
    if (!type) return wrong("the type must be a term loan, overdraft, cash credit, home loan, vehicle loan, personal loan or other.");
    if (principal === null || principal <= 0) return wrong("the principal must be a sum in rupees, more than nothing.");
    if (outstanding === null) return wrong("what is outstanding must be a sum in rupees. Write 0 if it is repaid.");
    if (rate === null) return wrong("the rate must be a per cent. a year, such as 10.5.");
    if (emi === null) return wrong("the EMI must be a sum in rupees, or blank.");
    if (!from) return wrong("the day it was disbursed must be written as YYYY-MM-DD.");
    if (to === null) return wrong("the day it ends must be written as YYYY-MM-DD, or left blank.");
    return { client_id, loan_type: type, lender_name: words(r.lender), account_number: words(r.account_number) || null, principal_paise: principal, outstanding_paise: outstanding,
      interest_rate_percent: rate, emi_paise: words(r.emi) ? emi : null, disbursement_date: from, maturity_date: to || null, notes: words(r.notes) || null };
  });
}

export function buildDeposits(rows: Cells[], clients: NamedClient[], clientId?: string, rowNumbers?: number[]): Built<Deposit> {
  return eachRow<Deposit>(rows, clients, clientId, rowNumbers, (r, wrong, client_id) => {
    const principal = amountIn(r.principal), rate = rateIn(r.interest_rate), from = dayIn(r.start_date), to = dayIn(r.maturity_date);
    const gives = words(r.maturity_amount) ? amountIn(r.maturity_amount) || null : 0;
    const terms = <K extends string>(cell: string | undefined, choices: Record<K, readonly string[]>): K | "" | null => (words(cell) ? choiceIn(cell, choices) : "");
    const paid = terms(r.interest_paid, PAID), every = terms(r.added_every, EVERY), days = terms(r.days_left, DAYS), tds = terms(r.tds, YES_NO);
    if (!words(r.bank)) return wrong("say which bank it is with.");
    if (principal === null || principal <= 0) return wrong("the principal must be a sum in rupees, more than nothing.");
    if (rate === null) return wrong("the rate must be a per cent. a year, such as 7.1.");
    if (!from || !to) return wrong("the start and maturity dates must be written as YYYY-MM-DD.");
    if (gives === null) return wrong("the maturity amount must be a sum in rupees, more than nothing, or blank.");
    if (paid === null) return wrong("write how the interest is paid as: added to the deposit, paid as it falls due, or simple interest at maturity. Or leave it blank.");
    if (every === null) return wrong("interest is added every month, quarter, half year or year. Or leave it blank.");
    if (days === null) return wrong("the days left over are counted on 365, on the actual days, or not at all (no). Or leave it blank.");
    if (tds === null) return wrong("write yes or no for TDS, or leave it blank for yes.");
    return { client_id, bank_name: words(r.bank), fd_number: words(r.fd_number) || null, principal_paise: principal, interest_rate_percent: rate, start_date: from, maturity_date: to,
      maturity_amount_paise: gives || null, interest_terms: paid || null, compounding_months: every ? (Number(every) as Answer<Deposit, "compounding_months">) : null, days_left_terms: days || null,
      tds_applicable: tds !== "no", is_auto_renewed: false, notes: words(r.notes) || null };
  });
}
