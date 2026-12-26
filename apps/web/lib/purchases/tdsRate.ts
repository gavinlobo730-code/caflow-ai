/** What a save or a preview sends about the exchange rate a foreign bill's TDS is worked at (POST-A-859). Nothing where the boxes are not drawn or were never
 *  filled; the pair as typed; and null for both where a draft that recorded one was emptied, which takes it back to the bill's own rate. Whether the pair is
 *  complete, whose supplier it is for and which day it may be are the server's to say. */
export function tdsRatePayload(input: { drawn: boolean; rate: string; day: string; recorded: boolean }):
  { tds_exchange_rate?: string | null; tds_exchange_rate_date?: string | null } {
  if (!input.drawn) return {};
  const rate = input.rate.trim();
  if (rate || input.day) return { tds_exchange_rate: rate || undefined, tds_exchange_rate_date: input.day || undefined };
  return input.recorded ? { tds_exchange_rate: null, tds_exchange_rate_date: null } : {};
}
