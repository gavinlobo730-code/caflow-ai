/** Which key presses the letter keys are (POST-A-139): the part every screen loads, so it is small and holds no list. The rules are in `chords.ts`. */
export interface Press { key: string; code?: string; ctrlKey: boolean; metaKey: boolean; altKey: boolean; shiftKey?: boolean; repeat?: boolean; isComposing?: boolean }
/** Where the press landed, and whether something is open over the page. */
export interface At { tag?: string; editable?: boolean; somethingOpen: boolean }

const TYPED_IN = ["INPUT", "TEXTAREA", "SELECT"];

/** The letter of the press, small. A keyboard set to Hindi or Gujarati gives another character, so its place on the keyboard is read there. */
export function letterOf(e: Pick<Press, "key" | "code">): string | null {
  if (/^[a-z]$/i.test(e.key)) return e.key.toLowerCase();
  const place = /^Key([A-Z])$/.exec(e.code ?? "");
  return place && e.key.length === 1 && e.key.charCodeAt(0) > 127 ? place[1].toLowerCase() : null;
}

/** Whether a letter pressed here is heard: never while somebody is typing, with a key held, while a key repeats, or with a dialog or a menu open. */
export function heard(e: Press, at: At): boolean {
  if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.repeat || e.isComposing || at.somethingOpen || at.editable) return false;
  return !TYPED_IN.includes((at.tag ?? "").toUpperCase());
}

/** Ctrl+Enter, or Command+Enter on a Mac: press the main button of the form. */
export const isMainKey = (e: Press): boolean => e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && !e.repeat && !e.isComposing;

/** What is open over a page: a dialog, a menu, or the list of a box one chooses from. */
export const OPEN_OVER_THE_PAGE = '[role="dialog"], [role="alertdialog"], [role="menu"], [role="listbox"]';
