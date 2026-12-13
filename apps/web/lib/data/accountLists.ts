/**
 * A client's chart of accounts (Accounting > Accounts, and the account names a ledger opened from Reports shows) on the shared read cache
 * (POST-A-124, third slice).
 *
 * The last answer is painted at once and the real read ALWAYS follows; the Chart of Accounts says when the painted list was read, and an
 * account is not edited from a painted list (the edit waits for the current one), so a stale answer is never a write's input. Every browser
 * writer of an account forgets the family (`forgetAccountLists`), and `scripts/the-read-cache-is-opt-in-and-never-feeds-a-write.test.ts`
 * finds those writers by RULE. An account the server makes by itself (a trial-balance import, an asset category's ledger) is caught by
 * the real read that always follows.
 */
import { forgetReads, readKey, readStale } from "../cache/readCache.ts";

export const ACCOUNT_LISTS = "accounts";

/** The client's active accounts and the firm's shared ones: `onStale` paints the last answer at once, the promise is the real read. */
export function readAccountList<T>(clientId: string, fetcher: () => Promise<T[]>, onStale: (rows: T[], readAt: number) => void): Promise<T[]> {
  return readStale(readKey([ACCOUNT_LISTS, clientId]), fetcher, onStale);
}

/** Called by every write of an account: every client's cached chart is forgotten (a firm-level account is in every client's chart). */
export function forgetAccountLists(): void {
  forgetReads(ACCOUNT_LISTS);
}
