/**
 * What the Tally importer WRITES, in words the screen can print.
 *
 * Since POST-C-154 it writes every kind it reads: the customers and vendors, what
 * each owed or was owed when the books began and the unpaid bills behind it, the
 * other ledgers with their opening balances, the stock items, and the vouchers. A
 * heading that once promised "Masters, Ledgers, Journals, Balances" delivered one
 * of the four (ACCOUNTING-06), which is why the words come from a constant.
 *
 * The vocabulary is the SERVER's (`WRITTEN_ITEM_TYPES` in
 * apps/api/domain/tally/migration_service.py). This file is a keystroke mirror of
 * it, pinned from the Python side by
 * apps/api/tests/test_the_migration_screen_says_what_the_importer_writes.py: a
 * guard written in apps/web would assert the page against a copy of itself and
 * pass whenever both drifted together. A kind the importer reads and does not
 * write must not be offered here without saying so beside it.
 *
 * Pure (no React, no browser), so it runs under `node --test`.
 */

/** The item kinds the importer writes. Singular, as the items carry them. */
export const WRITTEN_ITEM_TYPES = ["customer", "vendor", "party_balance", "unpaid_bill", "ledger", "opening_balance", "stock_item", "journal"] as const;

/** The job's own import types are PLURAL and the items' singular; these are the
 *  plural spellings of the ones above, and what the wizard offers. Each is one
 *  client's own, so a job always names the client. */
export const WRITTEN_IMPORT_TYPES = ["customers", "vendors", "party_balances", "unpaid_bills", "ledgers", "opening_balances", "stock_items", "journals"] as const;

/** What a kind is called on the screen, where its own name would not say it. */
const NAMES: Record<string, string> = {
  party_balances: "customer and vendor opening balances",
  party_balance: "customer and vendor opening balances",
  unpaid_bills: "unpaid bills",
  unpaid_bill: "unpaid bills",
  stock_items: "stock items with their opening stock",
  stock_item: "stock items with their opening stock",
  ledgers: "other ledgers",
  ledger: "other ledgers",
  opening_balances: "other ledgers' opening balances",
  opening_balance: "other ledgers' opening balances",
  journals: "vouchers",
  journal: "vouchers",
};

/** A kind of item, in words: "customers", "unpaid bills". Takes either spelling. */
export function kindInWords(kind: string): string {
  return NAMES[kind] ?? kind.replace(/_/g, " ");
}

/** "customers, vendors, …, stock items with their opening stock and vouchers" —
 *  built from the constant, never typed, so the copy cannot say a thing the code
 *  does not do. */
export function writtenInWords(): string {
  const kinds = WRITTEN_IMPORT_TYPES.map(kindInWords);
  return `${kinds.slice(0, -1).join(", ")} and ${kinds[kinds.length - 1]}`;
}

/** The heading under "Migration Center": what comes in, and the one thing about the
 *  vouchers a CA has to know before choosing them. */
export function migrationSubtitle(): string {
  return `Import ${writtenInWords()} from Tally. A voucher comes in as an entry in the books and goes on no return prepared here.`;
}
