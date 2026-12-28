/**
 * The section numbers on an income-tax screen, in the Act of the year the screen is on (POST-B-119).
 *
 * The Income-tax Act 2025 governs a tax year from 1 April 2026 and gives almost every section another number: 80C is 123 there. The server says its own
 * sentences for the year asked about, and a label a screen draws is said here from `act2025Words.ts`, which `apps/api/scripts/write_act_words.py` writes
 * from the server's one table of places. This file looks a label up and works nothing out. A test on the server's side reads every label handed to `say` or
 * `cited` and holds the file to the table, so a label written here and not there fails.
 */
import { ACT_2025_FROM_YEAR, ACT_2025_WORDS } from "./act2025Words.ts";

type Say = (label: string) => string;
const inThe1961Act: Say = label => label;
const inThe2025Act: Say = label => ACT_2025_WORDS[label] ?? label;

/** For one financial year: a function that says a label in that year's Act. A year not chosen yet, or one to 2025-26, keeps the 1961 Act's numbers.
 *  It is one of two functions, the same one for every call, so a hook may name it among what it depends on. */
export function actWords(financialYear: string | null | undefined): Say {
  return financialYear && financialYear >= ACT_2025_FROM_YEAR ? inThe2025Act : inThe1961Act;
}

/** A label kept in a table outside a component, where no year is known: it is given to `say` where it is drawn. */
export function cited(label: string): string {
  return label;
}
