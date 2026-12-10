/**
 * What one cell of a hand-built table says when the table is a card on a phone (`table.ps-cards` in globals.css,
 * POST-B-280). The first column titles the card, a column with a heading is shown under that heading, and a column
 * with none holds the row's buttons. A cell that spans several columns (an empty list's message) is left alone: the
 * card rules stretch it across the card.
 */
export function cellMark(
  head: readonly string[],
  index: number,
  colSpan = 1,
): { card?: "title" | "actions"; label?: string } {
  if (colSpan > 1) return {};
  if (index === 0) return { card: "title" };
  const heading = head[index]?.trim();
  return heading ? { label: heading } : { card: "actions" };
}
