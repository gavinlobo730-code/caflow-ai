// A money-document editor sends one key with every press of Save on its document, and makes a new one only after the server has
// answered with a saved document (POST-B-279). Run with:
//   node --experimental-strip-types --test scripts/a-money-document-save-sends-its-editors-key.test.ts
//
// The server is the control (`apps/api/services/idempotency.run_once`, migration 798): the same key returns the first answer and
// makes nothing again. This holds the screens' half: the key is the editor's, not the press's, and it is renewed only after a save
// the server confirmed, so a press after an answer that never arrived carries the first key.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { withoutTypes } from "./withoutTypes.ts";

const WEB = join(import.meta.dirname, "..");
const read = (rel: string) => withoutTypes(readFileSync(join(WEB, rel), "utf8"));

const SITES: Array<{ file: string; call: RegExp; success: RegExp }> = [
  { file: "components/invoices/InvoiceEditor.tsx", call: /apiCall\("\/api\/sales-invoices\/", "POST"/,
    success: /if \(!created\.success\) throw/ },
  { file: "components/invoices/InvoiceViewDrawer.tsx", call: /apiCall\("\/api\/receipts\/", "POST"/,
    success: /if \(!r\.success\) throw/ },
  { file: "components/purchases/PurchaseBillViewDrawer.tsx", call: /apiCall\("\/api\/purchase-payments", "POST"/,
    success: /if \(!r\.success\) throw/ },
  { file: "app/clients/[id]/accounting/journal/[entryId]/edit/_page.tsx", call: /api\.accounting\.createJournalEntry\(/,
    success: /as ApiResp<\{ id: string \}>;/ },
  { file: "components/sales/SalesReceipts.tsx", call: /"\/api\/receipts\/",\s*"POST",\s*\{\s*client_id: clientId,\s*customer_id/,
    success: /if \(!result\.success\) throw new Error\(result\.error \?\? "Failed to record receipt"\);/ },
  { file: "components/purchases/PurchasePayments.tsx", call: /"\/api\/purchase-payments",\s*"POST"/,
    success: /if \(!result\.success\) throw new Error\(result\.error \?\? "Failed to record payment"\);/ },
  // POST-A-620: the purchase bill and the four section 34 notes.
  { file: "components/purchases/PurchaseBillEditor.tsx", call: /"\/api\/purchase-bills\/",\s*"POST"/,
    success: /if \(!result\.success\) throw new Error\(result\.error \?\? "Failed to create bill"\);/ },
  { file: "components/invoices/InvoiceViewDrawer.tsx", call: /apiCall\("\/api\/credit-notes\/", "POST"/,
    success: /if \(!r\.success\) throw new Error\(r\.error \?\? "Failed to create credit note"\);/ },
  { file: "components/invoices/InvoiceViewDrawer.tsx", call: /apiCall\("\/api\/sales-debit-notes\/", "POST"/,
    success: /if \(!r\.success\) throw new Error\(r\.error \?\? "Failed to create debit note"\);/ },
  { file: "components/purchases/PurchaseBillViewDrawer.tsx", call: /apiCall\("\/api\/debit-notes\/", "POST"/,
    success: /if \(!r\.success\) throw new Error\(r\.error \?\? "Failed to create debit note"\);/ },
  { file: "components/purchases/PurchaseBillViewDrawer.tsx", call: /apiCall\("\/api\/purchase-credit-notes\/", "POST"/,
    success: /if \(!r\.success\) throw new Error\(r\.error \?\? "Failed to create credit note"\);/ },
];

for (const site of SITES) {
  test(`${site.file} sends its editor's key and renews it only after a confirmed save`, () => {
    const src = read(site.file);
    assert.match(src, /const saveKey = useSaveKey\(\);/, "the key is the editor's, made once when it opens");
    const at = src.search(site.call);
    assert.ok(at > 0, "the create call is gone");
    const after = src.slice(at, at + 4000);
    assert.match(after, /saveKey\.current\(\)/, "the create does not send the key");
    const ok = after.search(site.success), renew = after.indexOf("saveKey.renew()");
    assert.ok(ok >= 0 && renew > ok, "the key is renewed only after the server's answer was read as a saved document");
  });
}

test("a payment form that stays on the page makes a fresh key each time it opens, so the next payment is a save of its own", () => {
  const src = read("components/purchases/PurchasePayments.tsx");
  assert.match(src, /function openPaymentForm\(\) \{[^}]*saveKey\.renew\(\);[^}]*setShowForm\(true\);/);
  // the Sales page's receipt form is mounted only while it is shown, so it makes its key when it opens
  assert.match(read("components/sales/SalesReceipts.tsx"), /\{showForm && \(\s*<ReceiptForm/);
});

test("the key is sent in the header the server reads, and a fresh one is inside the server's shape", () => {
  const key = read("lib/api/saveKey.ts");
  assert.match(key, /export const SAVE_KEY_HEADER = "Idempotency-Key";/);
  assert.match(key, /randomUUID\(\)/);
  const shared = read("lib/invoices/shared.ts");
  assert.match(shared, /\.\.\.\(options\.saveKey \? \{ \[SAVE_KEY_HEADER\]: options\.saveKey \} : \{\}\)/);
  assert.match(read("lib/api/index.ts"), /createJournalEntry: \(data: Body<"POST \/api\/accounting\/journal">, saveKey\?: string\)/);
  // a UUID is 36 characters of hex and hyphens: inside [A-Za-z0-9_-]{8,100}
  assert.match("3f2b8a52-1c4e-4d1a-9b7e-0c2f6a1d9e47", /^[A-Za-z0-9_-]{8,100}$/);
});

test("the receipt import sends a key per row made from the row, and reports a row an earlier run made instead of counting it", () => {
  // POST-A-620: an import is run again on the same file after an answer that never arrived; a random key per press would make
  // every receipt a second time.
  const src = read("components/sales/SalesReceipts.tsx");
  assert.match(src, /const keys = await importRowKeys\("receipt", clientId, records\);/);
  assert.match(src, /apiCall\("\/api\/receipts\/", "POST", rec, token, \{ saveKey: keys\[i\] \}\)/);
  assert.match(src, /else if \(wasReplayed\(result\.data\)\) already\.push\(/, "a replay is reported, not counted as made now");
  assert.match(src, /skipped: already\.length, skippedDetail: already/);
  assert.doesNotMatch(read("lib/api/index.ts"), /receipts: \{\s*create:/, "a receipt create with no key is not offered");
});
