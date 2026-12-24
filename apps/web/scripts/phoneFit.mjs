/**
 * What does not fit a phone (24-12-2026): words that run out of the box they are drawn in, past the edge of the screen, or that are cut to a few letters.
 *
 * WHY IT READS THE DRAWN PAGE. The rules over the source (`the-phone-rows…`, `a-grid-…`) know a layout; what overflows is a VALUE in it. Two rupee figures ran out
 * of the payroll cards and four suppliers were cut to "De…" on the ageing schedule, and both were laid out as every rule asks: only a real figure and a real name
 * could show it. So this looks at the walk with real rows, at a phone's width.
 *
 * `outOfTheirBox` is run INSIDE the page, so it may use nothing from this file but its argument.
 */
export const PHONE = { width: 390, height: 844 };

/** Under this many pixels an ellipsis leaves nothing to know the thing by. */
export const LEAST_READABLE = 70;

export function outOfTheirBox(leastReadable) {
  const main = document.querySelector("main") ?? document.body;
  const said = new Map();
  const say = (kind, text, by) => { const key = `${kind}|${text.slice(0, 40)}`; if (!said.has(key)) said.set(key, `on a phone, ${by}: "${text.slice(0, 60)}"`); };
  const scrolls = (e) => /(auto|scroll)/.test(getComputedStyle(e).overflowX) && e.scrollWidth > e.clientWidth + 1;
  // Kept for a screen reader and drawn for nobody: the `sr-only` shape, which `table.ps-stack` gives its headings on a phone.
  const forAScreenReader = (e) => { for (let p = e; p && p !== main; p = p.parentElement) { const b = p.getBoundingClientRect(); if (b.width <= 1 && b.height <= 1 && getComputedStyle(p).overflowX === "hidden") return true; } return false; };
  const isDrawn = (e) => e.checkVisibility({ opacityProperty: true, visibilityProperty: true, contentVisibilityAuto: true }) && !forAScreenReader(e);
  const words = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
  for (let node = words.nextNode(); node; node = words.nextNode()) {
    const text = (node.textContent ?? "").trim();
    const el = node.parentElement;
    if (!text || !el || el.closest(".sr-only, details:not([open])") || /sr-only/.test(String(el.className))) continue;
    if (!isDrawn(el)) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    const at = range.getBoundingClientRect();
    if (!at.width || !at.height) continue;

    const cut = el.closest(".truncate");
    if (cut) {
      if (cut.scrollWidth > cut.clientWidth + 1 && cut.clientWidth < leastReadable) say("cut", text, `cut to ${cut.clientWidth} of its ${cut.scrollWidth} pixels`);
      continue;
    }
    // Over the value beside it: in a row or a grid, a word too long for its own column is drawn across the next one.
    for (let p = el; p && p !== main; p = p.parentElement) {
      const beside = p.nextElementSibling;
      const holds = p.parentElement && /(flex|grid)/.test(getComputedStyle(p.parentElement).display);
      if (scrolls(p)) break;
      if (!holds || !beside || !isDrawn(beside)) continue;
      const next = beside.getBoundingClientRect();
      const over = Math.round(at.right - next.left);
      if (over > 2 && next.width && next.top < at.bottom - 2 && next.bottom > at.top + 2 && at.left < next.left && getComputedStyle(beside).position !== "absolute" && (beside.textContent ?? "").trim()) say("over", text, `${over} pixels over what is beside it`);
      break;
    }
    // The nearest thing with an edge a reader can see. What is inside something that scrolls sideways may be past it.
    let boxed = false;
    for (let p = el; p && p !== main; p = p.parentElement) {
      if (scrolls(p)) { boxed = true; break; }
      const drawn = getComputedStyle(p);
      if (!(parseFloat(drawn.borderRightWidth) > 0) && /^(rgba\(0, 0, 0, 0\)|transparent)$/.test(drawn.backgroundColor)) continue;
      const box = p.getBoundingClientRect();
      const by = Math.round(Math.max(at.right - box.right, box.left - at.left));
      if (by > 1) { say("out", text, `${by} pixels out of its box`); boxed = true; }
      break;
    }
    if (boxed || at.right <= innerWidth + 1) continue;
    let inside = false;
    for (let p = el; p && p !== main; p = p.parentElement) if (scrolls(p)) { inside = true; break; }
    if (!inside) say("off", text, `${Math.round(at.right - innerWidth)} pixels past the edge of the screen`);
  }
  // A box to fill in, a list to pick from or a button is out of its card the same way, and says its own name.
  for (const el of main.querySelectorAll("input:not([type=hidden]):not([type=file]), select, textarea, button")) {
    if (el.closest("details:not([open])") || !isDrawn(el)) continue;
    const at = el.getBoundingClientRect();
    if (!at.width || !at.height) continue;
    const name = el.getAttribute("aria-label") || (el.textContent ?? "").trim() || el.getAttribute("placeholder") || el.tagName.toLowerCase();
    for (let p = el.parentElement; p; p = p.parentElement) {
      if (scrolls(p)) break;
      if (p === main) { if (at.right > innerWidth + 1) say("off", name, `${Math.round(at.right - innerWidth)} pixels past the edge of the screen`); break; }
      if (!(parseFloat(getComputedStyle(p).borderRightWidth) > 0)) continue;
      const by = Math.round(at.right - p.getBoundingClientRect().right);
      if (by > 1) { say("out", name, `${by} pixels out of its box`); break; }
    }
  }
  return [...said.values()];
}
