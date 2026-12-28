/** How many invoices and bills of an import are still drafts, and receipts and payments wait for them, as the server counts them
 *  (`GET /api/tally-migration/jobs/{id}/drafts`). */
export interface Drafts { invoices: number; bills: number; money?: number }

const some = (n: number, one: string) => (n > 0 ? `${n} ${one}${n === 1 ? "" : "s"}` : "");

/** "5 invoices, 1 bill and 3 receipts and payments", or "" for none. */
export function draftsInWords(d: Drafts | null): string {
  if (!d) return "";
  const money = d.money ? `${d.money} receipt${d.money === 1 ? " or payment" : "s and payments"}` : "";
  const said = [some(d.invoices, "invoice"), some(d.bills, "bill"), money].filter(Boolean);
  return said.length > 1 ? `${said.slice(0, -1).join(", ")} and ${said[said.length - 1]}` : said.join("");
}

/** Whether what waits is one thing, for the verb after its words. */
export const isOne = (d: Drafts | null): boolean => !!d && d.invoices + d.bills + (d.money ?? 0) === 1;
