/**
 * The GST rate of a line is the document's own and somebody chooses it. A new line started on 18%, so a line nobody had looked at was taxed at it, saved and
 * declared (POST-A-998, the owner's rule of 1-1-2027: nothing is assumed). A line now starts on none: the item's own rate fills it where the item has one, the
 * tax and the total are not worked out until every line that counts has one, and no document is saved without it.
 */

/** What a rate select's value means: the percentage, or null where "Choose" stands. `parseInt` made 7.5 into 7. */
export function gstRatePercentFromSelect(value: string): number | null {
  const n = value.trim() === "" ? NaN : Number(value);
  return Number.isFinite(n) ? n : null;
}

/** "Choose the GST rate on line 2." for the lines that will be saved and have none, or null. `counts` is the document's own test of a line that will be saved. */
export function rateNotChosen<L extends { gst_rate: number | null }>(lines: readonly L[], counts: (line: L) => boolean): string | null {
  const without = lines.flatMap((l, i) => (l.gst_rate === null && counts(l) ? [i + 1] : []));
  if (without.length === 0) return null;
  return `Choose the GST rate on line${without.length > 1 ? "s" : ""} ${without.length > 1 ? `${without.slice(0, -1).join(", ")} and ${without[without.length - 1]}` : without[0]}.`;
}

/** The rate to send. Every form refuses first (`rateNotChosen`), so a line that reaches here without one is a fault, and it is not sent as nil. */
export function chosenRate(line: { gst_rate: number | null }): number {
  if (line.gst_rate === null) throw new Error("Choose the GST rate on every line.");
  return line.gst_rate;
}
