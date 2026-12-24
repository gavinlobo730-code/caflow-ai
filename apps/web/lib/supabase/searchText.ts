/**
 * What a person typed, made safe for the middle of a like pattern inside `.or(…)`: the browser's copy of `core/search_text.typed`, for the searches the browser makes
 * itself. A comma or a closing bracket ends a condition there, so "INV(12)/25-26, copy" was refused; each is sent as `_`, which stands for exactly one character. A typed
 * `%`, `_` or backslash is matched as itself.
 */
export function typedForLike(words: string): string {
  return words.trim().replace(/[\\%_]/g, (c) => `\\${c}`).replace(/[,()"*]/g, "_");
}
