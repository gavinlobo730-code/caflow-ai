// Whom a manual journal's line can name, and what is sent of it (POST-B-180, POST-B-186).
//
// Run with: node --experimental-strip-types --test lib/journal/lineParty.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { namesToSend, offersDocuments, partyKindOf, settlingSide, withTheLinesOwn } from "./lineParty.ts";
import { applyJournalDraft, validateJournalDraft } from "./journalDraft.ts";

const ACCOUNTS = { customer: "ar", vendor: "ap" };

test("only the two accounts the server names take anybody, and none while it has not said", () => {
  assert.equal(partyKindOf("ar", ACCOUNTS), "customer");
  assert.equal(partyKindOf("ap", ACCOUNTS), "vendor");
  assert.equal(partyKindOf("bank", ACCOUNTS), null);
  assert.equal(partyKindOf("ar", null), null);
  assert.equal(partyKindOf("", { customer: null, vendor: null }), null);
});

test("a document is offered on the side that settles it, and one already chosen can always be cleared", () => {
  assert.equal(settlingSide("customer"), "credit");
  assert.equal(settlingSide("vendor"), "debit");
  assert.equal(offersDocuments("customer", { debit: "", credit: "10", settles_id: "" }), true);
  assert.equal(offersDocuments("customer", { debit: "10", credit: "", settles_id: "" }), false);
  assert.equal(offersDocuments("customer", { debit: "10", credit: "", settles_id: "i" }), true);
  assert.equal(offersDocuments("vendor", { debit: "", credit: "10", settles_id: "" }), false);
});

test("what is sent names one party and only its own kind of document", () => {
  assert.deepEqual(namesToSend("customer", "c", "i"), { customer_id: "c", settles_invoice_id: "i" });
  assert.deepEqual(namesToSend("vendor", "v", ""), { vendor_id: "v" });
  assert.deepEqual(namesToSend("vendor", "", "b"), {});
  assert.deepEqual(namesToSend(null, "c", "i"), {});
});

test("the document an entry on the books has already settled is still in its list, with no figure", () => {
  const open = [{ id: "a", number: "INV-1", date: "2026-06-01", outstanding_paise: 5 }];
  assert.deepEqual(withTheLinesOwn(open, "b", "INV-2")[0], { id: "b", number: "INV-2", left: null });
  assert.equal(withTheLinesOwn(open, "a", "INV-1").length, 1);
});

test("a draft kept before lines had a party comes back, and an account that is gone takes its party with it", () => {
  const kept = { entryDate: "2026-06-01", entryType: "Journal", referenceNo: "", narration: "n", attachments: [],
    lines: [{ account_id: "ar", debit: "", credit: "5", narration: "" }, { account_id: "x", debit: "5", credit: "", narration: "", party_id: "c", settles_id: "i" }] };
  const draft = validateJournalDraft(kept);
  assert.ok(draft);
  assert.deepEqual([draft.lines[0].party_id, draft.lines[0].settles_id, draft.lines[0].cost_centre_id], ["", "", ""]);
  const { fields } = applyJournalDraft(draft, new Set(["ar"]), ["Journal"]);
  assert.deepEqual([fields.lines[1].account_id, fields.lines[1].party_id, fields.lines[1].settles_id], ["", "", ""]);
});
