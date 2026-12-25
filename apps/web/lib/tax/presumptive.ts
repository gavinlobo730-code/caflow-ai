/** What POST /api/income-tax/presumptive/{scheme} answers. `workings` is the
 *  point: a presumptive figure is a statutory computation on the turnover, not
 *  a number a CA types, and it has to be checkable. */
export interface PresumptiveResult {
  section: string;
  eligible: boolean;
  presumptive_income_paise: number;
  /** What will actually be taken as the business income: the deemed figure,
   *  or a higher one the assessee declared, or ZERO where the scheme is
   *  refused — `PresumptiveResult` sets it to 0 when `eligible` is false, so
   *  it must never be read without checking that flag. */
  declared_income_paise: number;
  /** That figure less a firm's partners' salary and interest (section 44AE only). Absent from an API build older than this screen. */
  business_income_paise?: number;
  turnover_limit_paise: number;
  enhanced_limit_applied: boolean;
  reasons: string[];
  workings: string[];
}
