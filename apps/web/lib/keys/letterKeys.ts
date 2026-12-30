/** Whether the keys that are one letter are on, kept in this browser (POST-A-139). On unless the person turned them off. */
import { useSyncExternalStore } from "react";

const KEY = "practicesync.letterKeys";
const CHANGED = "practicesync:letter-keys";

export function lettersOn(): boolean {
  try { return typeof window === "undefined" || window.localStorage.getItem(KEY) !== "off"; } catch { return true; }
}

export function setLetters(on: boolean): void {
  try { if (on) window.localStorage.removeItem(KEY); else window.localStorage.setItem(KEY, "off"); } catch { /* a refused store keeps no preference, and the keys stay on */ }
  window.dispatchEvent(new Event(CHANGED));
}

function subscribe(changed: () => void): () => void {
  window.addEventListener(CHANGED, changed);
  window.addEventListener("storage", changed);
  return () => { window.removeEventListener(CHANGED, changed); window.removeEventListener("storage", changed); };
}

export const useLetterKeys = (): boolean => useSyncExternalStore(subscribe, lettersOn, () => true);
