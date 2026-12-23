/**
 * The amounts typed on a foreign-currency document's lines, in the currency's own minor unit (POST-A-776).
 *
 * The arithmetic of a line is in hundredths and is pinned to the server's. `asHundredths` moves the decimal point of what was typed so that the
 * same arithmetic gives the unit the document is kept in, and `asTyped` moves it back for a document read from the server. A rupee document, and
 * one in a currency with two decimals, pass through untouched.
 */
import { asHundredths, currencyInputFromMinor, NOT_READ } from "../money/currencyAmount.ts";
import { paiseFromRupeeInput } from "../money/rupeeInput.ts";

interface TypedAmounts { rate: string; cessPerUnit?: string }

/** `minorUnit` is null while the currency master has not said how the currency is counted: nothing can be read then, and nothing is. */
export function linesAsHundredths<L extends TypedAmounts>(lines: readonly L[], minorUnit: number | null): L[] {
  if (minorUnit === 2) return [...lines];
  const read = (text: string) => (minorUnit === null ? (text.trim() === "" ? text : NOT_READ) : asHundredths(text, minorUnit));
  return lines.map((l) => ({ ...l, rate: read(l.rate), ...(l.cessPerUnit === undefined ? {} : { cessPerUnit: read(l.cessPerUnit) }) }));
}

/** Lines loaded from the server as hundredths, put back into the currency's own decimals: "10.00" is 1000 yen. */
export function linesAsTyped<L extends TypedAmounts>(lines: readonly L[], minorUnit: number): L[] {
  if (minorUnit === 2) return [...lines];
  const back = (text: string) => {
    const minor = text.trim() === "" ? null : paiseFromRupeeInput(text);
    return minor === null ? text : currencyInputFromMinor(minor, minorUnit);
  };
  return lines.map((l) => ({ ...l, rate: back(l.rate), ...(l.cessPerUnit === undefined ? {} : { cessPerUnit: back(l.cessPerUnit) }) }));
}

/** One amount box beside the lines (a discount in money), put back the same way. */
export function amountAsTyped(text: string, minorUnit: number): string {
  return linesAsTyped([{ rate: text }], minorUnit)[0].rate;
}

/** The lines of a copy whose currency this form cannot use: a dollar amount left standing would be read as rupees. */
export function withoutAmounts<L extends TypedAmounts>(lines: readonly L[]): L[] {
  return lines.map((l) => ({ ...l, rate: "", ...(l.cessPerUnit === undefined ? {} : { cessPerUnit: "" }) }));
}
