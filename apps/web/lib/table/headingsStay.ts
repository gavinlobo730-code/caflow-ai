/**
 * THE HEADINGS OF A LONG LIST STAY IN VIEW WHILE IT IS READ (POST-A-153).
 *
 * A heading that is `position: sticky` stays at the top of whatever scrolls it, and a box that scrolls SIDEWAYS is one: nearly every table here stands in such a
 * box, so that a phone can reach its last column. The box never scrolls down, so its headings never stayed anywhere (`DataTable` had asked for it since it was
 * written and nobody ever saw it), and a CA forty rows into a list of a hundred and fifty clients read figures with no name over them.
 *
 * Whether the box is needed is a fact about the screen: a table that fits its box has nothing to scroll to. So the boxes of a table that fits are marked, and
 * `globals.css` (item 8) turns a marked one into a box that only cuts its corners off (`overflow: clip`, which scrolls nothing), and the headings then stay at the
 * top of the page. A table wider than its box is left as it was, and slides sideways. Nothing is marked on a phone's cards or on paper.
 *
 * WHERE THEY STOP IS MEASURED TOO. What scrolls may have a margin of its own inside it (Fixed Assets keeps its list in a panel with one), and a heading kept at the
 * top would stop below that margin, with the rows showing over it as they pass. And a bar may already be up there: a drawer's title with its Close button, an
 * editor's toolbar, the navy bar of a portal, the headings of the table whose row this one is opened in. The headings stop under the lowest of those, or they would
 * be drawn over the way out.
 */

/** A box that scrolls sideways, or cuts its corners off, and never scrolls down. */
const HOLDS_BACK = ".overflow-x-auto, .overflow-hidden, .ps-table-scroll";
/** What a list really scrolls in: the page, or a panel or a pop-up box held to a height. */
const SCROLLS = "main, .overflow-y-auto, .overflow-auto";

const BOX = "data-headings-box";
const STAYS = "data-headings-stay";
const AT = "--ps-headings-at";

/** The boxes between a table and what scrolls it. */
export function boxesAround(table: Element): Element[] {
  const boxes: Element[] = [];
  for (let box = table.parentElement; box && !box.matches(SCROLLS); box = box.parentElement) if (box.matches(HOLDS_BACK)) boxes.push(box);
  return boxes;
}

/** Whether everything in a box is seen without scrolling it. */
export const showsItAll = (box: Pick<Element, "scrollWidth" | "clientWidth" | "scrollHeight" | "clientHeight">): boolean =>
  box.scrollWidth <= box.clientWidth + 1 && box.scrollHeight <= box.clientHeight + 1;

/** What scrolls a table down, or null where the whole window does. Asked once its boxes are marked: one that slides sideways reads as scrolling both ways until then. */
function whatScrolls(table: Element): Element | null {
  for (let box = table.parentElement; box; box = box.parentElement) if (/auto|scroll/.test(getComputedStyle(box).overflowY)) return box;
  return null;
}

/** The bars that stay at the top over a table. Each stands before something the table is in, and across the table: a menu that stays beside it is not one. */
function barsOver(table: Element, scrolls: Element | null): Element[] {
  const bars: Element[] = [];
  const { left, right } = table.getBoundingClientRect();
  for (let part: Element | null = table; part && part !== scrolls; part = part.parentElement)
    for (let before = part.previousElementSibling; before; before = before.previousElementSibling) {
      const seen = before.getBoundingClientRect();
      if (seen.left < right && seen.right > left && getComputedStyle(before).position === "sticky") bars.push(before);
    }
  return bars;
}

/** How far down the headings stop: `margin` is what scrolls keeps inside its top edge, and each bar says where it stops itself and how high it is. A bar that is not
 *  drawn at this width has no height. */
export const headingsStopAt = (margin: number, bars: readonly { top: number; height: number }[]): number =>
  bars.reduce((at, bar) => (bar.height > 0 && Number.isFinite(bar.top) ? Math.max(at, bar.top + bar.height) : at), 0 - margin);

function stopOf(table: Element): number {
  const scrolls = whatScrolls(table);
  const bars = barsOver(table, scrolls).map((bar) => ({ top: parseFloat(getComputedStyle(bar).top), height: bar.getBoundingClientRect().height }));
  return headingsStopAt(scrolls ? parseFloat(getComputedStyle(scrolls).paddingTop) : 0, bars);
}

/** Marks the tables whose headings can stay. All are measured before any is marked, because a box may hold one table inside another's row; and as they would be
 *  without the mark, because one that has begun to overflow has to scroll again. */
function judge(tables: readonly HTMLElement[]): void {
  const each = tables.map((table) => ({ table, boxes: boxesAround(table) }));
  for (const { boxes } of each) for (const box of boxes) box.removeAttribute(BOX);
  const judged = each.map((one) => ({ ...one, stays: one.boxes.every(showsItAll) }));
  for (const { table, boxes, stays } of judged) {
    if (stays) for (const box of boxes) box.setAttribute(BOX, "");
    table.toggleAttribute(STAYS, stays);
  }
  // A table in another's row is looked at once that one has its place, because it stops under those headings.
  for (const inARow of [false, true]) {
    const these = judged.filter(({ table }) => Boolean(table.parentElement?.closest("table")) === inARow);
    const stops = these.map(({ table, stays }) => (stays ? stopOf(table) : null));
    these.forEach(({ table }, n) => {
      if (stops[n] === null) table.style.removeProperty(AT);
      else table.style.setProperty(AT, `${stops[n]}px`);
    });
  }
}

/** Watches every table of the page, from now on, and marks the ones that fit. Answers what stops it. */
export function keepHeadingsInView(page: Document): () => void {
  const known = new Set<HTMLTableElement>();
  let frame = 0;
  const judgeAll = () => judge([...known]);
  // The first look at a new table is the observer's own: it answers once for each element it is given.
  const sizes = new ResizeObserver(judgeAll);
  const look = () => {
    for (const table of known) if (!table.isConnected) known.delete(table);
    for (const table of page.querySelectorAll("table")) {
      if (known.has(table) || !table.tHead) continue;
      known.add(table);
      for (const watched of [table, ...boxesAround(table), ...barsOver(table, null)]) sizes.observe(watched);
    }
  };
  const changes = new MutationObserver(() => { cancelAnimationFrame(frame); frame = requestAnimationFrame(look); });
  changes.observe(page.body, { childList: true, subtree: true });
  look();
  return () => { cancelAnimationFrame(frame); changes.disconnect(); sizes.disconnect(); };
}
