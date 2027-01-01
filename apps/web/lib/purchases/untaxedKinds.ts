/**
 * Why a purchase line at 0% bears no GST (POST-A-059): the four answers FORM GSTR-3B Table 5 needs, in the order they are offered.
 * The server owns the list (`domain/gst/inward_untaxed.LABELS`) and its own test reads this file, so the two cannot drift.
 */
export const UNTAXED_KINDS: ReadonlyArray<{ code: string; label: string }> = [
  { code: "exempt", label: "Exempt" },
  { code: "nil_rated", label: "Nil-rated" },
  { code: "composition", label: "Supplier under the composition scheme" },
  { code: "non_gst", label: "Outside GST" },
];

/** Whether a line is asked: it charges no GST, the document said so (an unread rate is not a 0%), and it has something on it. */
export function asksWhyUntaxed(line: { gst_rate: number | null; description: string; unread?: readonly string[] }): boolean {
  return line.gst_rate === 0 && !(line.unread ?? []).includes("gst_rate") && !!line.description.trim();
}

/** A received bill's change: line id to its new answer, null where it was taken away. Undefined when nothing changed. */
export function changedUntaxedKinds(
  lines: ReadonlyArray<{ lineId?: string; untaxed_kind?: string }>,
  onFile: ReadonlyArray<{ id?: string; untaxed_kind?: string | null }>,
): Record<string, string | null> | undefined {
  const was = new Map(onFile.flatMap((l) => (l.id ? [[l.id, l.untaxed_kind ?? ""] as const] : [])));
  const out: Record<string, string | null> = {};
  for (const l of lines) {
    if (l.lineId && was.has(l.lineId) && (l.untaxed_kind ?? "") !== was.get(l.lineId)) out[l.lineId] = l.untaxed_kind || null;
  }
  return Object.keys(out).length ? out : undefined;
}
