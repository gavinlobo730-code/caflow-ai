/** The cost centre every line of a document names, "" where none names one, or null where the lines differ (POST-A-965). */
export function sharedCentre(lines: readonly { costCentreId?: string | null }[]): string | null {
  const named = new Set(lines.map((l) => l.costCentreId || ""));
  return named.size > 1 ? null : [...named][0] ?? "";
}

/** The lines with one centre on every one of them; null takes it off. */
export function withCentreOnEvery<T extends { costCentreId?: string | null }>(lines: readonly T[], id: string | null): T[] {
  return lines.map((l) => ({ ...l, costCentreId: id ?? undefined }));
}
