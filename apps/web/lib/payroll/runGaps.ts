import { arrayOrEmpty } from "../api/shape.ts";

/** What a payroll run's answer carries about what it could not establish. Both lists are sentences the server composes; a screen prints them and decides nothing. */
export type RunGaps = { statutory_gaps?: string[]; attendance_gaps?: string[] };

/** Every one of them in the order a person fixes them: the attendance first, then the statutory deductions. */
export function gapsNamedBy(answer: { data?: RunGaps } | null): string[] {
  return [...arrayOrEmpty<string>(answer?.data?.attendance_gaps), ...arrayOrEmpty<string>(answer?.data?.statutory_gaps)];
}
