// Run with: node --experimental-strip-types --test lib/migration/writtenTypes.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import {
  WRITTEN_ITEM_TYPES, WRITTEN_IMPORT_TYPES, ALL_IMPORT_TYPES, isWrittenImportType,
  writtenInWords, kindInWords, migrationSubtitle, noClientOptionLabel, importTypeNote,
} from "./writtenTypes.ts";

test("the written types are the parties, what they owed, the other ledgers with theirs and the stock", () => {
  assert.deepEqual([...WRITTEN_ITEM_TYPES], ["customer", "vendor", "party_balance", "unpaid_bill", "ledger", "opening_balance", "stock_item"]);
  assert.deepEqual([...WRITTEN_IMPORT_TYPES], WRITTEN_ITEM_TYPES.map(t => `${t}s`));
});

test("a kind whose own name would mislead has words of its own, in either spelling", () => {
  assert.equal(kindInWords("party_balances"), kindInWords("party_balance"));
  assert.equal(kindInWords("opening_balance"), "other ledgers' opening balances");
  assert.equal(kindInWords("some_new_kind"), "some new kind");
});

test("every written import type is one the wizard offers", () => {
  for (const t of WRITTEN_IMPORT_TYPES) assert.ok((ALL_IMPORT_TYPES as readonly string[]).includes(t));
});

test("the words name exactly the written kinds and nothing else", () => {
  assert.equal(writtenInWords(), "customers, vendors, customer and vendor opening balances, unpaid bills, other ledgers, other ledgers' opening balances and stock items with their opening stock");
});

test("the subtitle says what is written and what is not", () => {
  const s = migrationSubtitle();
  assert.match(s, /other ledgers' opening balances and stock items/);
  assert.match(s, /Vouchers are read and checked but not written/);
  assert.doesNotMatch(s, /Masters, Ledgers, Journals, Balances/);
});

test("the no-client choice no longer describes a firm-level import of ledgers and journals", () => {
  const l = noClientOptionLabel();
  assert.doesNotMatch(l, /ledgers and journals/i);
  assert.match(l, /writes nothing/);
});

test("a chip is annotated exactly when the importer will not write it", () => {
  for (const t of ALL_IMPORT_TYPES) {
    assert.equal(importTypeNote(t) === "", isWrittenImportType(t), t);
  }
  assert.equal(importTypeNote("customers"), "");
  assert.equal(importTypeNote("ledgers"), "");
  assert.notEqual(importTypeNote("journals"), "");
});
