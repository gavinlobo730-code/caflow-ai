/**
 * An amount typed in a currency → that currency's own minor unit (POST-A-617).
 *
 * A dollar has cents, a yen has nothing smaller and a Kuwaiti dinar has thousandths, so one hundredth is not the unit of every currency: read
 * at the wrong scale, 5,000 yen is recorded as 500,000. The number of decimals is the currency master's and is passed in, never assumed. The
 * digits are joined and never multiplied, as `rupeeInput` does and for its reason, and more decimals than the currency has is null (a question
 * for the person), not a rounding.
 */
import { plainDecimalText } from "./rupeeInput.ts";

export function minorFromCurrencyInput(raw: string, minorUnit: number): number | null {
  if (!Number.isInteger(minorUnit) || minorUnit < 0 || minorUnit > 6) return null;
  const text = plainDecimalText(raw);
  const m = text === null ? null : /^(\d+)(?:\.(\d*))?$/.exec(text);
  if (!m) return null;
  const decimals = m[2] ?? "";
  if (decimals.length > minorUnit) return null;
  const minor = Number(m[1] + decimals.padEnd(minorUnit, "0"));
  return Number.isSafeInteger(minor) ? minor : null;
}

/** What to tell somebody whose text was not read: the decimals this currency takes. */
export function currencyAmountHint(currency: string, minorUnit: number): string {
  if (minorUnit === 0) return `${currency} has no decimals: type it like 5000.`;
  return `Type the ${currency} amount with at most ${minorUnit} decimals, like 1250.${"5".padEnd(minorUnit, "0")}.`;
}
