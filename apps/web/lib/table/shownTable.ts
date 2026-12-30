/**
 * A list as a file, read off the screen (POST-A-153).
 *
 * A table that draws its own rows had no way out but a photograph. What a CA wants in the file is what they are looking at: the columns as they are named, the rows
 * the search left, in the order asked for. So the table is read as it stands and no list has to describe its columns a second time. A sum loses its rupee sign and
 * its commas, because a cell of a file exists to be added up, and a dash that says "nothing here" is an empty cell. A column with no name (a tick, a button) and one
 * called Actions are left out, and so is a row that is a message or a detail opened under another: all it says stands in one cell drawn across the columns.
 */
import { downloadCsv, toCsvRows } from "../export/csv.ts";

const MONEY = /^[-+]?₹\s?-?\d[\d,]*(\.\d+)?$/;
const GROUPED = /^[-+]?\d{1,3}(,\d{2,3})+(\.\d+)?$/;
const BELOW_NIL = /^-\d+(\.\d+)?$/;
const NOTHING = /^[—–-]$/;

/** What a cell says, as a file wants it. */
export function fileValue(shown: string): string {
  const text = shown.replace(/\s+/g, " ").trim();
  if (NOTHING.test(text)) return "";
  // Some screens draw a minus as "−", which a spreadsheet reads as a word: a credit note would be left out of its column's sum.
  const figure = text.replace("−", "-");
  if (MONEY.test(figure)) return (figure.includes("-") ? "-" : "") + figure.replace(/[₹,\s+-]/g, "");
  if (GROUPED.test(figure)) return figure.replace(/[,+]/g, "");
  return BELOW_NIL.test(figure) ? figure : text;
}

/** "Search the asset register" on 5 October is `asset-register-2026-10-05`. */
export const fileNameFor = (searchLabel: string, day: string): string =>
  `${searchLabel.replace(/^Search\s+(the\s+|for\s+)?/i, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "list"}-${day}`;

/** Whether a column goes in the file. */
export const isNamed = (heading: string): boolean => heading !== "" && !/^actions?$/i.test(heading);

const UNSAID = ".sr-only, [aria-hidden='true'], script, style";

/** The words of a cell as a person reads them: what is hidden is left out, what is in a box is what was typed in it, and two things side by side keep a space between them. */
function words(node: Node): string {
  if (node.nodeType === Node.TEXT_NODE) return node.textContent ?? "";
  if (!(node instanceof Element) || node.matches(UNSAID) || node.getClientRects().length === 0) return "";
  if (node instanceof HTMLSelectElement) return node.selectedOptions[0]?.text ?? "";
  if (node instanceof HTMLTextAreaElement) return node.value;
  if (node instanceof HTMLInputElement) return node.type === "checkbox" || node.type === "radio" ? (node.checked ? "Yes" : "No") : node.value;
  return [...node.childNodes].map((child) => (child instanceof Element ? ` ${words(child)} ` : words(child))).join("");
}

/** A row's cells laid under the columns: one that spans three stands in the first of them. */
const laidOut = (row: HTMLTableRowElement): string[] => [...row.cells].flatMap((cell) => [fileValue(words(cell)), ...Array<string>(Math.max(cell.colSpan - 1, 0)).fill("")]);

/** Whether a row is one of the list's own: what is left out says all it has to say in one cell drawn across several columns. */
export const isOneOfTheList = (cells: readonly { says: boolean; across: number }[]): boolean => {
  const said = cells.filter((cell) => cell.says);
  return said.length !== 1 || said[0].across === 1;
};

/** The headings and the rows of a table as it stands. */
export function shownTable(table: HTMLTableElement): string[][] {
  const head = table.tHead?.rows[table.tHead.rows.length - 1];
  const headings = head ? laidOut(head) : [];
  const kept = headings.map((heading, i) => (isNamed(heading) ? i : -1)).filter((i) => i >= 0);
  const rows = [...table.tBodies].flatMap((body) => [...body.rows])
    .filter((row) => isOneOfTheList([...row.cells].map((cell) => ({ says: fileValue(words(cell)) !== "", across: cell.colSpan }))));
  return [headings, ...rows.map(laidOut)].map((cells) => kept.map((i) => cells[i] ?? ""));
}

export function downloadShown(table: HTMLTableElement, searchLabel: string, day: string): void {
  downloadCsv(fileNameFor(searchLabel, day), toCsvRows(shownTable(table)));
}
