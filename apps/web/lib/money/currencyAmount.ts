/**
 * An amount typed in a currency → that currency's own minor unit (POST-A-617).
 *
 * A dollar has cents, a yen has nothing smaller and a Kuwaiti dinar has thousandths, so one hundredth is not the unit of every currency: read
 * at the wrong scale, 5,000 yen is recorded as 500,000. The number of decimals is the currency master's and is passed in, never assumed. The
 * digits are joined and never multiplied, as `rupeeInput` does and for its reason, and more decimals than the currency has is null (a question
 * for the person), not a rounding.
 */
import { paiseFromRupeeInput, plainDecimalText } from "./rupeeInput.ts";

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

/** The same for a figure that may be below nil, such as a reserve that is an accumulated loss: one minus sign ahead of the amount, and nothing else is different. */
export function signedMinorFromCurrencyInput(raw: string, minorUnit: number): number | null {
  const text = raw.trim();
  if (!text.startsWith("-")) return minorFromCurrencyInput(text, minorUnit);
  const minor = minorFromCurrencyInput(text.slice(1), minorUnit);
  return minor === null || text.slice(1).trimStart() !== text.slice(1) ? null : 0 - minor;
}

/** A stored amount in the currency's minor unit as the text of an amount box: 1234 dinars' thousandths is "1.234", 1000 yen is "1000". */
export function currencyInputFromMinor(minor: number, minorUnit: number): string {
  const digits = String(Math.abs(Math.trunc(minor))).padStart(minorUnit + 1, "0");
  const whole = digits.slice(0, digits.length - minorUnit);
  return `${minor < 0 ? "-" : ""}${whole}${minorUnit > 0 ? `.${digits.slice(digits.length - minorUnit)}` : ""}`;
}

/** What `asHundredths` answers for text it cannot read in the currency: no amount reader reads it, so the line is refused and never taken as nil. */
export const NOT_READ = "not an amount";

/**
 * Typed text, with its decimal point moved so that a reader of hundredths reads the currency's own minor unit (POST-A-776).
 *
 * The invoice's and the bill's line arithmetic is pinned to the server's in hundredths (`computeLineGst`, `shared/gst-parity-vectors.json`), and
 * a yen or a dinar has none. So the text is what changes and the arithmetic does not: 1000 yen is handed on as "10.00", which is 1000 of the
 * unit yen are kept in, and 1.234 dinars as "12.34", which is 1234. A currency with two decimals, and an empty box, come back as typed.
 */
export function asHundredths(raw: string, minorUnit: number): string {
  if (minorUnit === 2 || raw.trim() === "") return raw;
  const minor = minorFromCurrencyInput(raw, minorUnit);
  return minor === null ? NOT_READ : currencyInputFromMinor(minor, 2);
}

/**
 * The reader of a form's amount boxes: rupees where the document is in rupees, the currency's own minor unit where it is not, an empty box as
 * nil in both. `minorUnit` is null while the master has not said how the currency is counted, and then nothing typed is read.
 */
export function amountReader(isForeign: boolean, minorUnit: number | null): (raw: string) => number | null {
  if (!isForeign) return paiseFromRupeeInput;
  return (raw) => (raw.trim() === "" ? 0 : minorUnit === null ? null : minorFromCurrencyInput(raw, minorUnit));
}

/** What to tell somebody whose text was not read: the decimals this currency takes. */
export function currencyAmountHint(currency: string, minorUnit: number): string {
  if (minorUnit === 0) return `${currency} has no decimals: type it like 5000.`;
  return `Type the ${currency} amount with at most ${minorUnit} decimals, like 1250.${"5".padEnd(minorUnit, "0")}.`;
}
