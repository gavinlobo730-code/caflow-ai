/** A stored status or kind as words: `partially_paid` is "partially paid", and `na` is "not applicable". The value itself is what a request sends and a filter compares, so
 *  this is asked where it is DRAWN and nowhere else. */
export function statusWords(status: string | null | undefined): string {
  if (!status) return "";
  return status.toLowerCase() === "na" ? "not applicable" : status.replaceAll("_", " ");
}
