/**
 * A NOTICE BESIDE THE BOX FOR AN ESI NUMBER THE MONTHLY RETURN WOULD LEAVE OUT (POST-A-937).
 *
 * The server's own test and words (`domain/payroll/esic.IP_NUMBER_RE` and `NOT_TEN_DIGITS`), held to it from the Python side by
 * `tests/test_an_esi_number_the_return_leaves_out_is_said_where_it_is_typed.py`. It stops nothing: no text read says how long the number is, so a
 * number that is not ten digits is saved as typed and named again on the pre-run list and on the return.
 */
export const NOT_TEN_DIGITS =
  "This ESIC number is not ten digits, and the monthly ESIC return leaves out a member whose number is not. Check it against the employee's card.";

export function esiNumberNotice(typed: string | null | undefined): string | null {
  const number = (typed ?? "").trim();
  return number && !/^\d{10}$/.test(number) ? NOT_TEN_DIGITS : null;
}
