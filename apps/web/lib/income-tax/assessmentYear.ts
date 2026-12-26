/**
 * The assessment year, and why it is not the financial year.
 *
 * IT Act §2(9): the assessment year is the twelve months beginning 1 April
 * NEXT after the previous year (§3). So income earned in FY 2025-26 is
 * assessed in AY 2026-27, and every income-tax artefact a CA handles — the
 * ITR, Form 26AS, the Annual Information Statement under §285BB — is labelled
 * by the ASSESSMENT year.
 *
 * The two labels look identical ('2025-26', '2026-27'), which is exactly why
 * they get muddled: a screen that offers "financial year" and sends it to an
 * AIS endpoint reconciles the wrong statement against the wrong return, and
 * nothing about the request looks wrong. Keeping the conversion in one named
 * function, with a test, is the whole defence.
 */

import { istToday } from "../dateMath.ts";

/** 'YYYY-YY', both halves consistent. '2026-28' is not a year label. */
export function isYearLabel(value: string): boolean {
  const m = /^(\d{4})-(\d{2})$/.exec(String(value ?? "").trim());
  if (!m) return false;
  const start = Number(m[1]);
  return String((start + 1) % 100).padStart(2, "0") === m[2];
}

/** FY 2025-26 → AY 2026-27. Returns '' for anything that is not a label. */
export function assessmentYearForFy(fy: string): string {
  if (!isYearLabel(fy)) return "";
  const start = Number(fy.slice(0, 4)) + 1;
  return `${start}-${String((start + 1) % 100).padStart(2, "0")}`;
}

/** AY 2026-27 → FY 2025-26. Returns '' for anything that is not a label. */
export function financialYearForAy(ay: string): string {
  if (!isYearLabel(ay)) return "";
  const start = Number(ay.slice(0, 4)) - 1;
  return `${start}-${String((start + 1) % 100).padStart(2, "0")}`;
}

/** What a box that takes the year a return is for is called: it holds years of both Acts. */
export const RETURN_YEAR_LABEL = "Assessment or tax year";

/** The first stored label whose income is under the Income-tax Act 2025 (FY 2026-27). */
const FIRST_LABEL_OF_THE_2025_ACT = "2027-28";

/**
 * A stored `assessment_year` label in words: "AY 2026-27", and "tax year 2026-27" for the stored "2027-28".
 *
 * The Income-tax Act 2025 has a tax year and no assessment year (s. 3(1)), so income of FY 2026-27 onwards is returned for
 * the tax year. The stored label and every request keep the year after the income. The server's twin is
 * `domain/income_tax/act_2025.return_year`; `shared/return-year-vectors.json` holds the two to one answer.
 */
export function returnYearText(ay: string | null | undefined): string {
  const label = String(ay ?? "").trim();
  return isYearLabel(label) && label >= FIRST_LABEL_OF_THE_2025_ACT
    ? `tax year ${financialYearForAy(label)}` : `AY ${label}`.trim();
}

/** The same for a year the server names by the calendar year its assessment year ends in: 2042 is AY 2041-42, tax year 2040-41. */
export function returnYearEnding(endYear: number): string {
  return returnYearText(`${endYear - 1}-${String(endYear).slice(-2)}`);
}

/** The same, where it opens a line or stands alone: "Tax year 2026-27". */
export function returnYearTitle(ay: string | null | undefined): string {
  const text = returnYearText(ay);
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/**
 * The assessment years a CA is plausibly working on, newest first.
 *
 * Starts at the AY for the financial year that has ENDED, not at the AY for
 * the year in progress: on 10 September 2026 the return being prepared is
 * AY 2026-27 (FY 2025-26), and offering AY 2027-28 first points at a year
 * whose income is still being earned. The year in progress is still offered,
 * because an advance-tax review legitimately looks at it.
 */
export function assessmentYearChoices(count = 5, today: Date = istToday()): string[] {
  const year = today.getFullYear();
  // The FY that ended most recently: before 1 April, last FY started two
  // calendar years ago.
  const endedFyStart = today.getMonth() >= 3 ? year - 1 : year - 2;
  const first = endedFyStart + 1;
  return Array.from({ length: count }, (_, i) => {
    const s = first + 1 - i;   // one ahead of the settled AY, then backwards
    return `${s}-${String((s + 1) % 100).padStart(2, "0")}`;
  });
}
