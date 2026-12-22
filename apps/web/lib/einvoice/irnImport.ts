/** The words of the IRN import (POST-B-117). What each IRN is for and whether it is recorded are the server's; these name its states. */
import type { ImportedIrnRow, IrnImportPreview } from "../api/index.ts";

export const STATE_WORD: Record<string, string> = {
  ready: "Ready to record",
  recorded: "Recorded",
  already: "Already recorded",
  no_document: "No document found",
  not_issued: "Not recorded",
  cancelled: "Not recorded",
  other_irn: "Different IRN on it",
  incomplete: "Not complete",
  repeated: "Repeated",
  just_recorded: "Not recorded",
};

export function stateTone(state: string): "ready" | "attention" | "neutral" {
  if (state === "ready" || state === "recorded") return "ready";
  return state === "already" || state === "repeated" ? "neutral" : "attention";
}

/** The columns the server could not name, with what to call each. A JSON file has none. */
export function columnsToAsk(p: IrnImportPreview | null): { key: "ack_number" | "ack_date"; label: string; what: string }[] {
  if (!p?.columns) return [];
  const out: { key: "ack_number" | "ack_date"; label: string; what: string }[] = [];
  if (p.columns.ack_number === null) out.push({ key: "ack_number", label: "Acknowledgement number", what: "the acknowledgement number" });
  if (p.columns.ack_date === null) out.push({ key: "ack_date", label: "Acknowledgement date", what: "the acknowledgement date" });
  return out;
}

export function importSummary(rows: Pick<ImportedIrnRow, "state">[]): string {
  const n = (want: (s: string) => boolean) => rows.filter((r) => want(r.state)).length;
  const parts = [`${rows.length} ${rows.length === 1 ? "IRN" : "IRNs"} in the file`];
  const ready = n((s) => s === "ready"), recorded = n((s) => s === "recorded"), already = n((s) => s === "already");
  if (ready) parts.push(`${ready} ready to record`);
  if (recorded) parts.push(`${recorded} recorded now`);
  if (already) parts.push(`${already} already recorded`);
  const look = rows.length - ready - recorded - already;
  if (look) parts.push(`${look} to look at`);
  return `${parts.join(" · ")}.`;
}
