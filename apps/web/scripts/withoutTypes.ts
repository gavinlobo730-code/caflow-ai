/**
 * A request's body as the browser sends it: `{ reason } satisfies Body<"POST /api/…">` holds the object to its route when the screens are type-checked (POST-A-033) and is not in what runs.
 * A test that reads a request out of the source asks what is sent, so it reads the source without it.
 */
export function withoutTypes(source: string): string {
  return source.replace(/\s+satisfies\s+Body<\s*"[^"]*"\s*>/g, "");
}
