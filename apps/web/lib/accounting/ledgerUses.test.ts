import { test } from "node:test";
import assert from "node:assert/strict";
import { offered, unsettled, whereItGoes } from "./ledgerUses.ts";
import type { LedgerUse } from "@/lib/api";

const use = (over: Partial<LedgerUse>): LedgerUse => ({ key: "purchases", what: "purchases", name: "Purchases", account_type: "Expense", account: null, marked: false, problem: null,
  goes_to: null, ...over });
const HELD = { id: "a", account_code: "5001", account_name: "Purchases" };

test("each use says the ledger, the problem, or where it goes instead", () => {
  assert.equal(whereItGoes(use({ account: HELD })), "5001 Purchases");
  assert.equal(whereItGoes(use({ problem: "More than one ledger could be it." })), "More than one ledger could be it.");
  assert.equal(whereItGoes(use({ goes_to: "expenses with no ledger of their own" })), "None of its own: it goes to the ledger for expenses with no ledger of their own.");
  assert.match(whereItGoes(use({})), /refused until there is one/);
});

test("what is unsettled is a problem or a use nothing takes", () => {
  const settled = [use({ account: HELD }), use({ goes_to: "other income" })];
  const open = [use({ problem: "two" }), use({})];
  assert.deepEqual(unsettled([...settled, ...open]), open);
});

test("only a ledger of the kind is offered, income and expense standing for each other", () => {
  const ledgers = [{ account_type: "Asset" }, { account_type: "Revenue" }, { account_type: "Expense" }, { account_type: "Liability" }];
  assert.equal(offered(use({}), ledgers).length, 2);
  assert.deepEqual(offered(use({ account_type: "Asset" }), ledgers), [{ account_type: "Asset" }]);
});
