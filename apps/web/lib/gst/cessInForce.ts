/**
 * Which lines of a document being typed carry a compensation cess, and what the server says about charging one on its date (POST-A-764).
 *
 * The rule (every cess rate is Nil from 1 February 2026, and most of them from 22 September 2025) and its sentences are the server's,
 * `apps/api/domain/gst/cess_in_force`, asked at `GET /api/hsn/cess-in-force`. This module only builds the question and reads the answer.
 */

export interface CessTypedLine { hsn_sac?: string | null; cessPercent?: string; cessPerUnit?: string }

const hasFigure = (typed: string | undefined) => /[1-9]/.test(typed ?? "");

/** The HSN of each line that carries a cess, "" for a line with none. Empty when no line carries one, and then nothing is asked. */
export function cessBearingCodes(lines: readonly CessTypedLine[]): string[] {
  return lines.filter((l) => hasFigure(l.cessPercent) || hasFigure(l.cessPerUnit)).map((l) => (l.hsn_sac ?? "").trim());
}

/** The query string of the question, or null when there is nothing to ask (no cess-bearing line, or a date not yet whole). */
export function cessQuestion(on: string, codes: readonly string[], side: "sale" | "purchase"): string | null {
  if (codes.length === 0 || !/^\d{4}-\d{2}-\d{2}$/.test(on)) return null;
  const q = new URLSearchParams({ on, side });
  for (const c of Array.from(new Set(codes))) q.append("hsn", c);
  return q.toString();
}

/** The sentence in the server's answer, or null when it has none. An answer of another shape reads as none: this is advice. */
export function cessNoticeOf(data: unknown): string | null {
  const said = data !== null && typeof data === "object" ? (data as { notice?: unknown }).notice : null;
  return typeof said === "string" && said.trim() ? said : null;
}
