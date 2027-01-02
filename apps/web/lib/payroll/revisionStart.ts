import { rupeeInputFromPaise } from "../money/rupeeInput.ts";

/** The pay a person is on: the newest revision, or the employee's own record where there is none. */
export type PayOnFile = {
  basic_paise?: number | null; hra_percent?: number | null; da_percent?: number | null;
  lta_paise?: number | null; medical_paise?: number | null; special_allowance_paise?: number | null; other_allowances_paise?: number | null;
};
export type RevisionBoxes = { basic: string; hraPercent: string; daPercent: string; lta: string; medical: string; special: string; other: string };

export const NO_BOXES: RevisionBoxes = { basic: "", hraPercent: "", daPercent: "", lta: "", medical: "", special: "", other: "" };

/** WHAT A REVISION STARTS FROM (POST-A-998). It records the whole of somebody's pay from a day, so a box left alone is a figure too. It used to open at HRA 40% and every
 *  allowance blank whoever it was for: a CA who typed the new basic pay and saved took the allowances away. What is not on file stays blank. */
export function revisionStart(p: PayOnFile): RevisionBoxes {
  const box = (v: number | null | undefined) => (v === null || v === undefined ? "" : rupeeInputFromPaise(v));
  const percent = (v: number | null | undefined) => (v === null || v === undefined ? "" : String(v));
  return { basic: box(p.basic_paise), hraPercent: percent(p.hra_percent), daPercent: percent(p.da_percent), lta: box(p.lta_paise), medical: box(p.medical_paise),
           special: box(p.special_allowance_paise), other: box(p.other_allowances_paise) };
}

/** The first thing a revision does not say, or null. An allowance left blank is none; these three are never none by being blank. */
export function revisionQuestion(b: RevisionBoxes): string | null {
  if (!b.basic.trim()) return "Give the basic pay from this date.";
  if (!b.hraPercent.trim() || !b.daPercent.trim()) return "Give HRA and dearness allowance as a percentage of basic pay, 0 where there is none.";
  return null;
}
