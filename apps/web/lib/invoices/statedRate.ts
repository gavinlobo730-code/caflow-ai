/**
 * The exchange rate two stated amounts of one tax imply, to four decimals, or null when either is nothing (POST-B-339).
 *
 * A customer who withholds Indian tax from a foreign-currency invoice deposits rupees at a rate of its own. The CA types both figures
 * off the certificate, and a digit missed in one of them is invisible until the rate they imply is read. It is shown beside the boxes and
 * nothing is computed from it: the server books the rupees as typed.
 */
export function statedRate(rupeePaise: number, foreignMinor: number, minorUnit: number): string | null {
  if (!(rupeePaise > 0) || !(foreignMinor > 0)) return null;
  return ((rupeePaise / 100) / (foreignMinor / 10 ** minorUnit)).toFixed(4);
}
