/**
 * The section 80D claims that are not a premium, as the computation screen holds them (POST-A-862): the preventive health check-up of
 * each side, and medical expenditure on a senior citizen who has no health insurance.
 *
 * NO RULE IS HERE. The Rs 5,000 for both check-ups together, the limit each side shares and who counts as uninsured are the server's
 * (`domain/income_tax`). The medical boxes are offered only for a side marked senior, and a figure typed before that mark was taken off is
 * not sent, because the server counts that spend for a senior citizen alone.
 */
import { cited } from "../incomeTax/actWords.ts";

export interface Section80dClaims { selfCheckup: string; parentsCheckup: string; selfMedical: string; parentsMedical: string }
export interface Seniors { self: boolean; parents: boolean }

export const NO_80D_CLAIMS: Section80dClaims = { selfCheckup: "", parentsCheckup: "", selfMedical: "", parentsMedical: "" };

/** Each amount that will be sent, with the name a refusal calls it by. */
export function section80dAmounts(c: Section80dClaims, senior: Seniors): [string, string][] {
  return [
    [cited("Section 80D — self and family check-up"), c.selfCheckup],
    [cited("Section 80D — parents check-up"), c.parentsCheckup],
    ...(senior.self ? [[cited("Section 80D — self and family medical expenditure"), c.selfMedical] as [string, string]] : []),
    ...(senior.parents ? [[cited("Section 80D — parents medical expenditure"), c.parentsMedical] as [string, string]] : []),
  ];
}

export function section80dBody(c: Section80dClaims, senior: Seniors, paise: (typed: string) => number) {
  return {
    self_family_preventive_paise: paise(c.selfCheckup),
    parents_preventive_paise: paise(c.parentsCheckup),
    self_family_medical_paise: senior.self ? paise(c.selfMedical) : 0,
    parents_medical_paise: senior.parents ? paise(c.parentsMedical) : 0,
  };
}

/** The boxes, in the shape the screen's deductions list draws. */
export function section80dFields(c: Section80dClaims, set: (next: Section80dClaims) => void, senior: Seniors, say: (label: string) => string) {
  const box = (label: string, key: keyof Section80dClaims, hint?: string) =>
    ({ label: say(label), value: c[key], set: (v: string) => set({ ...c, [key]: v }), relief: "s80d" as const, ...(hint ? { hint } : {}) });
  const shares = "Shares the ₹50,000 with any premium above";
  return [
    box(cited("§80D — check-up, self and family (₹)"), "selfCheckup",
      say("Preventive health check-up: ₹5,000 in all with the parents' check-up, inside the §80D limit")),
    box(cited("§80D — check-up, parents (₹)"), "parentsCheckup"),
    ...(senior.self ? [box(cited("§80D — medical expenditure, self and family (₹)"), "selfMedical",
      `On a senior citizen who has no health insurance. ${shares}`)] : []),
    ...(senior.parents ? [box(cited("§80D — medical expenditure, parents (₹)"), "parentsMedical",
      `On a senior citizen parent who has no health insurance. ${shares}`)] : []),
  ];
}
