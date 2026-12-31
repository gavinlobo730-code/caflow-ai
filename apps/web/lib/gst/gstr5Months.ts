/** Which months of a non-resident taxable person's registration can be opened (POST-A-966). A registration of this kind lasts for days, not years, so the list is its own months and no others. */
import { monthsToOpen } from "./isdMonth.ts";

const order = (period: string): string => period.slice(2) + period.slice(0, 2);
const monthOf = (day: string): string => day.slice(0, 4) + day.slice(5, 7);

/** Newest first: the months the registration was live for a day of, up to the one now running. */
export function monthsOfTheRegistration(today: string, from: string | null | undefined, to: string | null | undefined): string[] {
  return monthsToOpen(today).filter((p) => (!from || order(p) >= monthOf(from)) && (!to || order(p) <= monthOf(to)));
}

/** The month to open on: the one whose return is due, which has just ended, or the only one there is. */
export function monthToOpenOn(months: readonly string[], today: string): string {
  const running = `${today.slice(5, 7)}${today.slice(0, 4)}`;
  return months.find((p) => p !== running) ?? months[0] ?? running;
}
