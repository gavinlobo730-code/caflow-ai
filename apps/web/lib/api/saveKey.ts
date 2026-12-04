/**
 * The key a money-document editor sends with its save (POST-B-279, the server's `services/idempotency`): made when the editor opens,
 * sent with every press of Save on that document, and made afresh once the server has answered with a saved document. A press after
 * an answer that never arrived therefore sends the SAME key, and the server returns the first answer instead of making a second
 * receipt, payment, journal or invoice. A save the server refused gives its key back on the server, so the corrected save may reuse it.
 */
import { useCallback, useRef } from "react";

/** The header the server reads it from. */
export const SAVE_KEY_HEADER = "Idempotency-Key";

/** A fresh key: a random UUID, which is inside the server's shape (8 to 100 letters, digits, hyphens or underscores). */
export function newSaveKey(): string {
  const c = globalThis.crypto as Crypto | undefined;
  if (c && typeof c.randomUUID === "function") return c.randomUUID();
  const bytes = new Uint8Array(16);
  c?.getRandomValues?.(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

/** One key for the document an editor has open; `renew` after the server has answered with a saved document. */
export function useSaveKey(): { current: () => string; renew: () => void } {
  const key = useRef<string>(newSaveKey());
  const current = useCallback(() => key.current, []);
  const renew = useCallback(() => { key.current = newSaveKey(); }, []);
  return { current, renew };
}
