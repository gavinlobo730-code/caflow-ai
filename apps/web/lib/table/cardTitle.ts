/**
 * Which column titles a row's card on a phone (`table.ps-cards` in globals.css,
 * POST-B-280). The column marked `cardTitle`, if it is shown; otherwise the first
 * column shown. A list whose first column is often blank (the purchase bills' own
 * reference) marks another, so a card is not titled with a dash.
 */
export function cardTitleKey(visible: readonly { key: string; cardTitle?: boolean }[]): string | undefined {
  return (visible.find((c) => c.cardTitle) ?? visible[0])?.key;
}

/** What each shown column is on a phone's card (POST-B-280, the owner's phone check of 11-12-2026 IST: a record drawn as a
 *  tall card of every column under its heading made a stock register one long column). A card is two short lines:
 *   - "title": the record's name, first on the first line (cardTitleKey);
 *   - "lead": its main figure, at the right of the first line: the column marked `card: "lead"`, else the last column
 *     shown aligned right (an amount, a value, a quantity), never the title;
 *   - "line": the next three columns shown, in order, on the second line, each a short "heading value"; a column keyed "status"
 *     always has one of the three places, because whether a return is overdue or a bill is paid is what a list is opened for;
 *   - "more": the rest, behind the card's Details button;
 *   - "tools": a column with no heading (a row's buttons), always shown, at the end of the card.
 *  A column may say which it is with `card`; a laptop draws the table as it always has. */
export type CardRole = "title" | "lead" | "line" | "more" | "tools";

export const CARD_LINE_SIZE = 3;

export function cardRoles(visible: readonly { key: string; header?: string; cardTitle?: boolean; align?: string; card?: "lead" | "line" | "more" }[]): Map<string, CardRole> {
  const roles = new Map<string, CardRole>();
  const title = cardTitleKey(visible);
  if (title !== undefined) roles.set(title, "title");
  // A column with no heading is a row's buttons, not a detail: it is never the main figure and never hidden.
  for (const c of visible) if (c.key !== title && c.header !== undefined && c.header.trim() === "" && c.card === undefined) roles.set(c.key, "tools");
  const rest = visible.filter((c) => c.key !== title && !roles.has(c.key));
  const lead = rest.find((c) => c.card === "lead") ?? [...rest].reverse().find((c) => c.align === "right" && c.card === undefined);
  if (lead) roles.set(lead.key, "lead");
  const status = rest.find((c) => c.key === "status" && c.card === undefined && !roles.has(c.key));
  let onLine = status ? 1 : 0;
  for (const c of rest) {
    if (roles.has(c.key)) continue;
    if (c === status) { roles.set(c.key, "line"); continue; }
    if (c.card === "more") { roles.set(c.key, "more"); continue; }
    if (c.card === "line" || (c.card === undefined && onLine < CARD_LINE_SIZE)) { roles.set(c.key, "line"); onLine++; continue; }
    roles.set(c.key, "more");
  }
  return roles;
}
