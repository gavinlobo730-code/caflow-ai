/**
 * What the SERVER says about each row of a file before anything is written (POST-B-300).
 *
 * The import dialog's own checks see one row at a time: a missing cell, a figure that is not one. Whether a party exists, whether a voucher
 * balances, whether a period is closed or the row is already on the books is the server's to say, and until now it was said only after the
 * import had run. An import whose endpoint takes `dry_run` hands the dialog an `onCheck`; the dialog asks it when the preview opens and
 * puts the answer beside each row. The real import judges every row again, so the check promises nothing it could not keep.
 */
export type RowVerdict = "new" | "there" | "refused";

export interface CheckedRow {
  /** The number the preview shows beside the row. */
  row: number;
  verdict: RowVerdict;
  /** Why it is refused, or what already holds it. */
  says?: string;
}

export interface ImportCheck {
  rows: CheckedRow[];
  /** What the import would leave to look at, such as a party whose documents would not add up to its opening balance. */
  notes?: string[];
}

const VERDICT_OF: Record<string, RowVerdict> = { new: "new", would_create: "new", already_recorded: "there", rejected: "refused" };

/** One server verdict as the dialog's, for the rows it is about. A status this file does not know is a refusal said in words, never an OK. */
export function checkedRows(rows: number[], status: string, problems: unknown, there: string): CheckedRow[] {
  const verdict = VERDICT_OF[status] ?? "refused";
  const said = Array.isArray(problems) ? problems.filter((p): p is string => typeof p === "string").join(" ") : "";
  const says = verdict === "there" ? there : verdict === "refused" ? said || "The server would not take this row." : said || undefined;
  return rows.map((row) => ({ row, verdict, says }));
}

/** Each row's verdict by its number. A row told of twice keeps the refusal. */
export function verdictsByRow(check: ImportCheck): Map<number, CheckedRow> {
  const out = new Map<number, CheckedRow>();
  for (const r of check.rows) if (out.get(r.row)?.verdict !== "refused") out.set(r.row, r);
  return out;
}

/** How many of the rows sent would be added, are there already, or would be refused. A row the server did not answer about is counted as
 *  unanswered, so the three never add up to a file they do not cover. */
export function checkCounts(sent: number[], by: ReadonlyMap<number, CheckedRow>): Record<RowVerdict | "unanswered", number> {
  const n = { new: 0, there: 0, refused: 0, unanswered: 0 };
  for (const row of sent) n[by.get(row)?.verdict ?? "unanswered"]++;
  return n;
}
