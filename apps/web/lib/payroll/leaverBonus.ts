/**
 * The statutory bonus inside a leaver's settlement: what is typed, what is sent and what cannot be read. What is owed, under which law and what has to be
 * asked are the server's (`services/payroll/leaver_settlement._leavers_bonus`). A box left blank is sent as null, which is "not said", and the server asks.
 */
import type { SettlementInput } from "@/lib/api";
import { bpsFromPercentInput, paiseFromRupeeInput } from "../money/rupeeInput.ts";

export type LeaverBonus = { year: string; months: string; days: string; rate: string; minimumWage: string };
export const NO_BONUS: LeaverBonus = { year: "", months: "", days: "", rate: "", minimumWage: "" };

const blank = (text: string) => text.trim() === "";
const whole = (text: string) => (/^\d+$/.test(text.trim()) ? Number(text.trim()) : null);

/** The boxes holding something that cannot be read, by name. Nothing is asked of them where no year is chosen. */
export function bonusBoxesNotRead(bonus: LeaverBonus): string[] {
  if (!bonus.year) return [];
  return ([["Months paid", bonus.months, whole(bonus.months)], ["Days worked", bonus.days, whole(bonus.days)], ["Rate of bonus", bonus.rate, bpsFromPercentInput(bonus.rate)],
    ["Minimum wage", bonus.minimumWage, paiseFromRupeeInput(bonus.minimumWage)]] as const).filter(([, text, read]) => !blank(text) && read === null).map(([name]) => name);
}

export function bonusPayload(bonus: LeaverBonus): Pick<SettlementInput, "bonus_accounting_year" | "bonus_months_worked" | "bonus_working_days" | "bonus_rate_bps" | "minimum_wage_monthly_paise"> {
  if (!bonus.year) return { bonus_accounting_year: null };
  return {
    bonus_accounting_year: bonus.year,
    bonus_months_worked: whole(bonus.months),
    bonus_working_days: whole(bonus.days),
    bonus_rate_bps: blank(bonus.rate) ? null : bpsFromPercentInput(bonus.rate),
    minimum_wage_monthly_paise: blank(bonus.minimumWage) ? null : paiseFromRupeeInput(bonus.minimumWage),
  };
}
