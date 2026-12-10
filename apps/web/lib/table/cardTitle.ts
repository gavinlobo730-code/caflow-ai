/**
 * Which column titles a row's card on a phone (`table.ps-cards` in globals.css,
 * POST-B-280). The column marked `cardTitle`, if it is shown; otherwise the first
 * column shown. A list whose first column is often blank (the purchase bills' own
 * reference) marks another, so a card is not titled with a dash.
 */
export function cardTitleKey(visible: readonly { key: string; cardTitle?: boolean }[]): string | undefined {
  return (visible.find((c) => c.cardTitle) ?? visible[0])?.key;
}
