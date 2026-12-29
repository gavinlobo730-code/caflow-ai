/**
 * What is on the screen in front of the person, for the keys (POST-A-139): its own "New …" buttons, and the main button of the form that is open. Read when the key is pressed, so a
 * screen has nothing to register and a button that is not drawn for somebody is not offered to them.
 */
import { OPEN_OVER_THE_PAGE } from "./listen.ts";

const MAIN = "data-main-action";
/** What the main button of an editor carries, so Ctrl+Enter finds it and the button says so. `title` keeps the words of a button that says why it is held. */
export const mainAction = (title?: string) => ({ [MAIN]: "", "aria-keyshortcuts": "Control+Enter Meta+Enter", title: title ?? "Ctrl+Enter (⌘ Enter on a Mac)" });

const STARTS = /^(?:\+\s*)?(?:New|Add|Record|Create|Invite|Start)\s+\S/;
/** Whether a button starts something new: the screen's main colour, a plus, and words that say so. */
export const startsSomething = (words: string, gold: boolean, plus: boolean): boolean => gold && (plus || words.startsWith("+")) && STARTS.test(words);

const words = (el: Element) => (el.textContent ?? "").replace(/\s+/g, " ").trim();
const drawn = (el: HTMLElement) => el.getClientRects().length > 0 && !(el as HTMLButtonElement).disabled && el.getAttribute("aria-disabled") !== "true";

export interface OnScreen { label: string; press: () => void }

/** The buttons of the page that start something new, first in reading order. Nine at most: they are chosen by a digit. */
export function newOnThisScreen(doc: Document): OnScreen[] {
  const main = doc.querySelector("main");
  if (!main) return [];
  const seen = new Set<string>();
  return [...main.querySelectorAll<HTMLElement>("button, a")]
    .filter((el) => drawn(el) && startsSomething(words(el), el.classList.contains("bg-gold"), !!el.querySelector("svg.lucide-plus")))
    .map((el) => ({ label: words(el).replace(/^\+\s*/, ""), press: () => { el.focus(); el.click(); } }))
    .filter((b) => !seen.has(b.label) && !!seen.add(b.label))
    .slice(0, 9);
}

/** Presses the main button of the form that is open: the one in the dialog on top, or on the page. Nothing happens where there is none, or more than one. */
export function pressMainAction(doc: Document): boolean {
  const open = [...doc.querySelectorAll(OPEN_OVER_THE_PAGE)].pop();
  const find = () => [...(open ?? doc.querySelector("main") ?? doc).querySelectorAll<HTMLElement>(`[${MAIN}]`)].filter((el) => el.getClientRects().length > 0);
  if (find().length !== 1) return false;
  // A box keeps what was typed until it is left (a date is read then), so the person leaves the box first and the button is judged on what the form says after.
  (doc.activeElement as HTMLElement | null)?.blur();
  setTimeout(() => { const [button, ...more] = find(); if (button && more.length === 0 && drawn(button)) button.click(); }, 0);
  return true;
}
