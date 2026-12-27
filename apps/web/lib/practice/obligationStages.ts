/** The stages a kind of obligation is worked in at this firm, as the server serves them (POST-A-206, migration 927). Whose words they are, what taking them
 *  away gives back, and when the task is made by itself are the server's answers; this reads them and edits a list. */
import { arrayOrEmpty, objectOrNull } from "../api/shape.ts";

export interface ObligationKind {
  obligation_type: string;
  name: string;
  stages: string[];
  own_stages: boolean;
  /** What the kind's list goes back to when the firm's own words are taken away. */
  stages_without_own: string[];
  make_task_days_before: number | null;
  /** The days are the firm's general choice: it has said nothing about this kind. */
  days_from_general: boolean;
}

export interface ObligationStages { kinds: ObligationKind[]; max_stages: number; max_stage_chars: number; max_days: number }

export function readObligationStages(data: unknown): ObligationStages | null {
  const d = objectOrNull<ObligationStages>(data);
  if (!d || !Array.isArray(d.kinds)) return null;
  return { ...d, kinds: d.kinds.map((k) => ({ ...k, stages: arrayOrEmpty<string>(k.stages), stages_without_own: arrayOrEmpty<string>(k.stages_without_own) })) };
}

/** When the kind's task is made, in words. */
export function whenMade(k: Pick<ObligationKind, "make_task_days_before" | "days_from_general">): string {
  if (k.make_task_days_before == null) return "When somebody presses Work as a task";
  const n = k.make_task_days_before;
  return `By itself, ${n} day${n === 1 ? "" : "s"} before the due date${k.days_from_general ? " (your general choice)" : ""}`;
}

/** Whether two lists say the same stages in the same order. */
export function sameStages(a: string[], b: string[]): boolean {
  return a.length === b.length && a.every((s, i) => s.trim() === b[i].trim());
}

/** What is sent for a kind: the stages only where they differ from what the kind has without the firm's own words, so saving an unchanged list keeps
 *  following the product's. */
export function toSend(kind: ObligationKind, stages: string[], days: number | null): { stages: string[] | null; make_task_days_before: number | null } {
  return { stages: sameStages(stages, kind.stages_without_own) ? null : stages, make_task_days_before: days };
}

/** The list with the stage at `i` moved by one place, or as it is where it cannot move. */
export function moved(stages: string[], i: number, by: -1 | 1): string[] {
  const to = i + by;
  if (to < 0 || to >= stages.length) return stages;
  const out = [...stages];
  [out[i], out[to]] = [out[to], out[i]];
  return out;
}
