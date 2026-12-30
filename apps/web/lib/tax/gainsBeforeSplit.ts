// A financial year whose capital-gains rates changed on a day inside it (POST-A-721).
//
// FY 2024-25 is the one such year held: the Finance (No. 2) Act 2024 charges a transfer before 23 July 2024 at one set of
// rates and a transfer from that day at another. Which rate reaches a gain is the server's to say; this module only holds
// the three "of which, on transfers before the day" boxes the computation screen shows for such a year, and what it sends.
//
// Two rules, both the server's refusal seen from the screen:
//   * the boxes are shown only when the server names a split day for the selected year;
//   * the split is SENT only when every gain entered has its box filled in (0 counts). A blank box is "not stated", which
//     is not nil, so the split is left out and the server refuses the gain in words.
import { useState } from "react";
import { formatDate } from "@/lib/dates/format";
import { splitIsStated } from "./gainsSplitStated.ts";

/** One year of GET /api/income-tax/financial-years. The years this build can compute are the server's to state:
 *  hard-coding them on the screen is what once let the picker offer a year the engine held no rates for. */
export interface SupportedFY { fy: string; verified: boolean; capital_gains_split_on?: string | null; default_regime?: "new" | "old" }

/** One amount box of the computation screen's grid (`relief` names the relief a box is shown for, where it has one). */
export interface GainBox { label: string; value: string; set: (v: string) => void; hint?: string; relief?: string }

const HINT = "The rate of tax differs on either side of this day. Enter 0 if none.";

export function useGainsBeforeSplit(years: SupportedFY[], fy: string, gains: { stcg: string; ltcgEquity: string; ltcgOther: string }) {
  const [stcgBefore, setStcgBefore] = useState("");
  const [ltcgEquityBefore, setLtcgEquityBefore] = useState("");
  const [ltcgOtherBefore, setLtcgOtherBefore] = useState("");
  // The day inside the selected year on which its capital-gains rates changed, as the server names it (null for most years).
  const on = years.find(o => o.fy === fy)?.capital_gains_split_on ?? null;
  const stated = splitIsStated([[gains.stcg, stcgBefore], [gains.ltcgEquity, ltcgEquityBefore], [gains.ltcgOther, ltcgOtherBefore]]);
  const day = on ? formatDate(on) : "";
  return {
    on,
    /** The boxes, for the screen's amount grid; none for a year with one rate. */
    boxes: (on ? [
      { label: `Of which, on transfers before ${day} — short-term (₹)`, value: stcgBefore, set: setStcgBefore, hint: HINT },
      { label: `Of which, on transfers before ${day} — listed equity (₹)`, value: ltcgEquityBefore, set: setLtcgEquityBefore, hint: HINT },
      { label: `Of which, on transfers before ${day} — property, debt etc (₹)`, value: ltcgOtherBefore, set: setLtcgOtherBefore, hint: HINT },
    ] : []) as GainBox[],
    /** [name, typed text] of each box, for the screen's "every amount can be read" check. */
    fields: (on ? [
      ["Short-term capital gains before the day the rates changed", stcgBefore],
      ["Long-term capital gains (equity) before the day the rates changed", ltcgEquityBefore],
      ["Long-term capital gains (other) before the day the rates changed", ltcgOtherBefore],
    ] : []) as [string, string][],
    /** What the compute request carries: the split when it is asked for and stated, else nothing. `toPaise` is the
     *  screen's own reader, applied after its check has refused any box that cannot be read. */
    payload: (toPaise: (v: string) => number) => (on && stated ? {
      capital_gains_before_split: {
        stcg_paise: toPaise(stcgBefore), ltcg_paise: toPaise(ltcgEquityBefore), ltcg_other_paise: toPaise(ltcgOtherBefore),
      },
    } : {}),
  };
}
