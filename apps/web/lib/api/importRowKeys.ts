/**
 * The save key of each row an import sends (POST-A-620). An editor's key is random and lives as long as the editor
 * (`lib/api/saveKey.ts`); an import sends one save per row and may be run again on the same file, after an answer that never arrived
 * or a page that was closed half way. So a row's key is made from the row itself: the same row of the same file for the same client
 * gives the same key on every run, and the server (`services/idempotency.run_once`) returns the first answer instead of making the
 * document again, saying it is a replay (`data.replayed`).
 *
 * Two identical rows in one file are two documents, so each carries its occurrence: the first copy is #1, the second #2. A row's key
 * does not depend on its position, so a run of the file with a row added or removed elsewhere keeps every other row's key.
 * The server keeps a key for 48 hours, and keys are each member's own.
 */

/** A stable JSON of a value: object keys sorted at every depth, so the same row always reads the same. */
function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value && typeof value === "object") {
    const o = value as Record<string, unknown>;
    return `{${Object.keys(o).sort().filter((k) => o[k] !== undefined).map((k) => `${JSON.stringify(k)}:${canonical(o[k])}`).join(",")}}`;
  }
  return JSON.stringify(value ?? null);
}

async function sha256Hex(text: string): Promise<string> {
  const digest = await globalThis.crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

/** One key per row, in order: `import-` and 64 hex characters, inside the server's shape (8 to 100 letters, digits, - or _).
 *  `kind` names what is imported (a receipt), `scope` whose (the client), so the same row for another client is another save. */
export async function importRowKeys(kind: string, scope: string, rows: readonly unknown[]): Promise<string[]> {
  const seen = new Map<string, number>();
  const out: string[] = [];
  for (const row of rows) {
    const body = canonical(row);
    const occurrence = (seen.get(body) ?? 0) + 1;
    seen.set(body, occurrence);
    out.push(`import-${await sha256Hex(`${kind}|${scope}|${occurrence}|${body}`)}`);
  }
  return out;
}

/** Whether the server's answer to a save is the first answer of an earlier one (`services/idempotency.replayed`). */
export function wasReplayed(data: unknown): boolean {
  return !!data && typeof data === "object" && !Array.isArray(data) && (data as { replayed?: unknown }).replayed === true;
}
