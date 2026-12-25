// The one rule behind the "of which, on transfers before the day" boxes of a year with two capital-gains rates
// (POST-A-721; `gainsBeforeSplit.ts` holds the boxes). Kept apart so it can be run without a browser.
import { paiseFromRupeeInput } from "../money/rupeeInput.ts";

/** Whether every gain entered has its "before" box filled in. Each pair is [the gain as typed, its before box as typed].
 *  A blank box is "not stated", which is not nil: the split is then not sent and the server refuses the gain in words.
 *  A gain of nil, or one that cannot be read (the screen refuses that before it sends anything), asks for no box. */
export function splitIsStated(pairs: [string, string][]): boolean {
  return pairs.every(([gain, before]) => {
    const paise = paiseFromRupeeInput(gain || "0");
    return paise === null || paise <= 0 || before.trim() !== "";
  });
}
