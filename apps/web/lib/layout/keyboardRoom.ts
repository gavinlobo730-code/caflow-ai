// A phone's keyboard covers the bottom of the screen, and the box being typed in can end up under it: the owner's phone check
// of 11-12-2026 (IST) found the authenticator code box hidden that way. The browser says how much of the screen is still
// visible above the keyboard (window.visualViewport); this module turns that into two numbers the page can use (how far the
// visible part starts from the top, and how much the keyboard takes at the bottom) and says whether a focused box has to move.
//
// components/KeyboardRoom applies it: it writes the two numbers as CSS variables (--vv-top and --kb-room) that the shared
// pop-up box and the bottom sheet sit inside, and scrolls a focused box that is out of sight into the middle of what is left.
//
// Dependency-free so it strips to plain JS for `node --experimental-strip-types`.

/** Less than this between the window and the visible part is the browser's own bars changing size, not a keyboard. */
export const KEYBOARD_MIN_PX = 120;
/** A focused box this close to the edge of what is visible is moved, so its border and a line of its label show. */
export const EDGE_MARGIN_PX = 16;

export interface VisibleArea {
  /** How far the visible part starts below the top of the page's window (visualViewport.offsetTop). */
  top: number;
  /** How tall the visible part is (visualViewport.height). */
  height: number;
}

/** The keyboard's share of the bottom of the window, in whole pixels; 0 when no keyboard is open. */
export function keyboardRoom(windowHeight: number, area: VisibleArea): number {
  const room = Math.round(windowHeight - area.height - Math.max(0, area.top));
  return Number.isFinite(room) && room >= KEYBOARD_MIN_PX ? room : 0;
}

/** Where the visible part starts, in whole pixels, never below zero. */
export function visibleTop(area: VisibleArea): number {
  const top = Math.round(area.top);
  return Number.isFinite(top) && top > 0 ? top : 0;
}

/** Whether a box whose edges are `top` and `bottom` (page-window pixels) is outside, or at the very edge of, what is visible. */
export function needsMoving(box: { top: number; bottom: number }, area: VisibleArea): boolean {
  return box.bottom > area.top + area.height - EDGE_MARGIN_PX || box.top < area.top + EDGE_MARGIN_PX;
}

const NOT_TYPED = new Set(["button", "submit", "reset", "checkbox", "radio", "range", "color", "file", "image", "hidden"]);

/** Whether an element is one a person types into, so the keyboard opens for it. */
export function isTypingTarget(tagName: string, type: string | null | undefined, editable: boolean): boolean {
  const tag = tagName.toLowerCase();
  if (editable) return true;
  if (tag === "textarea" || tag === "select") return true;
  if (tag !== "input") return false;
  return !NOT_TYPED.has((type ?? "text").toLowerCase());
}

/** The style a full-screen layer (the shared pop-up box, the bottom sheet) takes so it fills only the part of the screen above
 *  an open keyboard; with no keyboard both are 0px and the layer fills the screen as before. */
export const KEYBOARD_ROOM_STYLE = { top: "var(--vv-top, 0px)", bottom: "var(--kb-room, 0px)" } as const;
