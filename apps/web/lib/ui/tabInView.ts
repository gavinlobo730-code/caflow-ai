"use client";
import { useEffect, type RefObject } from "react";

/**
 * A screen's row of tabs is wider than a phone, so it scrolls sideways inside its own box; opened at a tab past the window's edge
 * (Trial Balance, Cash Flow, Reports), the tab that is showing was hidden off to the right and the strip gave no sign of which one was
 * open (POST-B-280). This scrolls THE STRIP, never the page, so the open tab sits in view, and only below laptop width: on a laptop
 * the strip is left exactly where it was.
 */

/** Below this width the strip is brought to its open tab. The same edge as the phone layout's media queries (max-width: 1023.98px). */
export const TAB_IN_VIEW_BELOW_PX = 1024;

/**
 * Where the strip should scroll to so the open tab is in view: unchanged when it already is, otherwise just far enough that the tab and
 * a little of its neighbour show, clamped to what the strip can scroll. All in pixels relative to the strip's content.
 */
export function tabScrollLeft(
  tab: { left: number; width: number },
  strip: { scrollLeft: number; clientWidth: number; scrollWidth: number },
  margin = 24,
): number {
  const max = Math.max(0, strip.scrollWidth - strip.clientWidth);
  const visibleFrom = strip.scrollLeft;
  const visibleTo = strip.scrollLeft + strip.clientWidth;
  let next = strip.scrollLeft;
  if (tab.left < visibleFrom + margin) next = tab.left - margin;
  else if (tab.left + tab.width > visibleTo - margin) next = tab.left + tab.width + margin - strip.clientWidth;
  return Math.min(max, Math.max(0, Math.round(next)));
}

/** Keep the strip's open tab (the descendant marked `data-active="true"`) in view whenever `activeKey` changes. */
export function useTabInView(strip: RefObject<HTMLElement | null>, activeKey: string): void {
  useEffect(() => {
    const box = strip.current;
    if (!box || window.innerWidth >= TAB_IN_VIEW_BELOW_PX) return;
    const tab = box.querySelector<HTMLElement>('[data-active="true"]');
    if (!tab) return;
    const boxRect = box.getBoundingClientRect();
    const tabRect = tab.getBoundingClientRect();
    const left = tabRect.left - boxRect.left + box.scrollLeft;
    const next = tabScrollLeft({ left, width: tabRect.width }, box);
    if (next !== box.scrollLeft) box.scrollLeft = next;
  }, [strip, activeKey]);
}
