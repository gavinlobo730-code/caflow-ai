"use client";

import { Select } from "@/components/ui/field";
import { halfSalaryCities } from "@/lib/incomeTax/actWords";

/** A person's age in the year, which decides the amount the old regime leaves untaxed and the savings-interest deduction. Not on any record, so it starts on no answer. */
export type AgeInTheYear = "" | "under_60" | "60_to_80" | "80_or_more";

export const AGE_NOT_SAID = "Say the person's age in the year: under the old regime it decides how much of the income is not taxed.";
export const RESIDENCE_NOT_SAID = "Say whether this client was resident in India in the year: the rebate, and how much of the income is not taxed, turn on it.";
export const cityNotSaid = (fy: string) =>
  `Say where the rented house is: the exemption counts half of the salary in ${halfSalaryCities(fy, "and")}, and 40% of it elsewhere.`;

/** The two answers the server takes, for an age that has been said. */
export const ageAsSent = (age: AgeInTheYear) => ({ is_senior_citizen: age === "60_to_80", is_very_senior_citizen: age === "80_or_more" });

export function AgeQuestion({ value, onChange }: { value: AgeInTheYear; onChange: (age: AgeInTheYear) => void }) {
  return (
    <label className="text-2xs text-ps-label block">Age in the year
      <Select size="sm" className="mt-1" value={value} onChange={(e) => onChange(e.target.value as AgeInTheYear)}>
        <option value="">Not stated</option>
        <option value="under_60">Under 60 throughout</option>
        <option value="60_to_80">60 or more, and under 80</option>
        <option value="80_or_more">80 or more</option>
      </Select>
    </label>
  );
}
