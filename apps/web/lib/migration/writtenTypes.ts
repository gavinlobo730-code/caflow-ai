/**
 * What the Tally importer actually WRITES, in words the screen can print.
 *
 * The importer reads and validates more kinds of Tally item than it writes
 * (`WRITTEN_ITEM_TYPES` in apps/api/domain/tally/migration_service.py: the
 * customers and vendors, and since POST-C-153, 155 and 157 what each owed or was owed
 * when the books began, the unpaid bills behind it, the other ledgers with their
 * opening balances, and the stock items). The Migration Center's heading
 * still promised "Masters, Ledgers, Journals, Balances", so the sentence a CA
 * read BEFORE starting an import promised four things and delivered one
 * (ACCOUNTING-06); the honest sentence existed, but only after the run.
 *
 * The vocabulary is the SERVER's. This file is a keystroke mirror of it, pinned
 * from the Python side by
 * apps/api/tests/test_the_migration_screen_says_what_the_importer_writes.py —
 * a guard written in apps/web would assert the page against a copy of itself
 * and pass whenever both drifted together. There is deliberately no endpoint:
 * it is a constant that changes when somebody writes another importer, and
 * that change is a code change here too.
 *
 * Pure (no React, no browser), so it runs under `node --test`.
 */

/** The item kinds the importer writes. Singular, as the items carry them. */
export const WRITTEN_ITEM_TYPES = ["customer", "vendor", "party_balance", "unpaid_bill", "ledger", "opening_balance", "stock_item"] as const;

/** The job's own import types are PLURAL and the items' singular; these are the
 *  plural spellings of the ones above (`_CLIENT_SCOPED_IMPORT_TYPES`). */
export const WRITTEN_IMPORT_TYPES = ["customers", "vendors", "party_balances", "unpaid_bills", "ledgers", "opening_balances", "stock_items"] as const;

/** Every import type the wizard offers, written or not. The job accepts all of
 *  them and validates them; only the ones above reach the books. */
export const ALL_IMPORT_TYPES = [
  "customers", "vendors", "party_balances", "unpaid_bills", "ledgers", "opening_balances", "stock_items", "journals",
] as const;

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

export function isWrittenImportType(importType: string): boolean {
  return (WRITTEN_IMPORT_TYPES as readonly string[]).includes(importType);
}

/** "customers, vendors, …, unpaid bills and stock items with their opening stock" —
 *  built from the constant, never typed, so the copy cannot say a thing the code
 *  does not do. */
export function writtenInWords(): string {
  const kinds = WRITTEN_IMPORT_TYPES.map(kindInWords);
  return `${kinds.slice(0, -1).join(", ")} and ${kinds[kinds.length - 1]}`;
}

/** The heading under "Migration Center". States what is written first and what
 *  is not straight after, because the second half is the one a CA will plan
 *  around. */
export function migrationSubtitle(): string {
  return `Import ${writtenInWords()} from Tally. Vouchers are read and checked but not written into the books — `
    + `record those as journals or through the voucher import.`;
}

/** The "no client" choice in the target-client picker. The old label read
 *  "firm-level ledgers and journals", which described an import that writes
 *  nothing: everything written is one client's own. */
export function noClientOptionLabel(): string {
  return `No client — a firm-level job writes nothing, because everything that is written belongs to a client`;
}

/** A note beside an import-type chip the importer will not write; empty for one
 *  it will. */
export function importTypeNote(importType: string): string {
  return isWrittenImportType(importType) ? "" : "read and checked, not written";
}
