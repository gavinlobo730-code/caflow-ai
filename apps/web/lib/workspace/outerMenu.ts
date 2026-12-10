/**
 * THE FIRM'S AREAS: THE FIVE ON THE BAR AT THE TOP, AND WHAT SITS UNDER "MORE" (the owner's decision of 10-12-2026).
 *
 * The new look (POST-A-679) puts the firm's areas on the navy bar across the top of every screen, and the open area's own
 * list, or the open client's sections, in the side menu below it. The bar has room for five areas and "More" without
 * crowding: the owner kept the ones a practice opens all day (Home, Clients, Deadlines, Work, Team) and the other eight sit
 * under More, each with the line that says what it is. Nothing is removed and nothing changes about who may open what; this
 * is only where the areas a person was already offered are drawn.
 *
 * TEAM IS ITS OWN AREA FOR EVERYBODY. From 21-11-2026 somebody offered My practice had no Team entry and found the People
 * screens inside My practice instead. The owner chose Team on the bar for everybody (10-12-2026), so My practice no longer
 * repeats them (`practiceWorkspace.ts` has the account): still one door to each screen.
 *
 * ONE RULE STAYS: "More" exists only when it would hold at least two areas. One area under a heading of its own is a click
 * for nothing, so a single one is drawn on the bar with the rest.
 *
 * Pure, with no imports, so the rule is tested as plain code (`outerMenu.test.ts`); ids are plain strings because
 * `workspaceConfig.ts` imports icons a test cannot load.
 */

/** The areas drawn on the bar at the top, in this order, when the person is offered them. */
export const MAIN_AREAS: readonly string[] = ["home", "clients", "deadlines", "work", "team"];

/** The areas that sit under "More", in this order, when the person is offered them. */
export const MORE_AREAS: readonly string[] = [
  "practice", "ai", "accounting", "payroll", "relationships", "health", "knowledge", "engagements",
];

export interface OuterMenu {
  /** The areas drawn on the bar, in order. */
  main: string[];
  /** The areas under "More", in order. Empty when there is no "More" entry. */
  more: string[];
}

/**
 * The areas for somebody offered `offered` (the ids of the areas the role and permission rules admit, in any order). An area
 * that is on neither list is kept, after the bar's own, so a new area cannot vanish from the menu by being left off both.
 */
export function outerMenu(offered: readonly string[]): OuterMenu {
  const has = new Set(offered);
  const listed = (id: string) => has.has(id);
  const unplaced = offered.filter((id) => !MAIN_AREAS.includes(id) && !MORE_AREAS.includes(id));
  const main = [...MAIN_AREAS.filter(listed), ...unplaced];
  const more = MORE_AREAS.filter(listed);
  return more.length < 2 ? { main: [...main, ...more], more: [] } : { main, more };
}
