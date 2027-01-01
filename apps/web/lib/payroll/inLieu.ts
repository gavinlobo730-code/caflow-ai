/**
 * The lines of a settlement, or of a payment to somebody who has already left, that are not gratuity, leave or bonus (POST-B-166). What each kind is, what is
 * exempt and under which section are the server's; this reads the boxes, names the ones that cannot be read and builds what is sent.
 */
import type { InLieuPayment } from "@/lib/api";
import { paiseFromRupeeInput } from "../money/rupeeInput.ts";

export type YesNo = "" | "yes" | "no";
export interface InLieuLine { kind: string; amount: string; label: string; approvedScheme: boolean | null; section25f: string; conditionsMet: YesNo }
export const NEW_IN_LIEU_LINE: InLieuLine = { kind: "", amount: "", label: "", approvedScheme: null, section25f: "", conditionsMet: "" };

/** Which of the facts a line asks for. One it does not ask for is not sent, so a figure typed before the kind was changed cannot decide anything. */
export function asksFor(line: InLieuLine) {
  return { scheme: line.kind === "retrenchment", section25f: line.kind === "retrenchment" && !line.approvedScheme, conditions: line.kind === "voluntary_retirement" };
}

/** Every amount box with its name, for the sentence that names the ones that cannot be read. */
export function inLieuBoxes(lines: InLieuLine[]): Array<[string, string]> {
  return lines.flatMap((l, i): Array<[string, string]> => [
    [`Payment ${i + 1}`, l.amount], ...(asksFor(l).section25f ? [[`Payment ${i + 1}, the section 25F(b) sum`, l.section25f] as [string, string]] : []),
  ]);
}

/** What is sent. A line with nothing in it at all is an empty row on the screen and is left out; anything else goes, so the server can say what is missing. */
export function inLieuPayload(lines: InLieuLine[]): InLieuPayment[] {
  return lines.filter((l) => l.kind !== "" || l.amount.trim() !== "" || l.label.trim() !== "").map((l) => {
    const asks = asksFor(l);
    return {
      kind: l.kind, amount_paise: paiseFromRupeeInput(l.amount) ?? 0, label: l.label.trim(), approved_scheme: asks.scheme ? l.approvedScheme : null,
      section_25f_paise: asks.section25f ? paiseFromRupeeInput(l.section25f) ?? 0 : 0,
      vrs_conditions_met: asks.conditions && l.conditionsMet !== "" ? l.conditionsMet === "yes" : null,
    };
  });
}

/** The years a relief by averaging looks back on: "2025-26" gives the count asked for, the nearest first. */
export function yearsBefore(fy: string, count: number): string[] {
  const first = Number(/^(\d{4})-\d{2}$/.exec(fy.trim())?.[1] ?? NaN);
  if (!Number.isInteger(first)) return [];
  return Array.from({ length: count }, (_, i) => `${first - 1 - i}-${String((first - i) % 100).padStart(2, "0")}`);
}
