// The save key of each row an import sends (POST-A-620). Run with:
//   node --experimental-strip-types --test lib/api/importRowKeys.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { importRowKeys, wasReplayed } from "./importRowKeys.ts";

const A = { customer_id: "c-1", receipt_date: "2026-11-30", amount_paise: 100_00, payment_mode: "bank" };
const B = { customer_id: "c-2", receipt_date: "2026-11-30", amount_paise: 250_00, payment_mode: "upi" };

test("the same rows give the same keys on every run, inside the server's shape", async () => {
  const first = await importRowKeys("receipt", "client-1", [A, B]);
  assert.deepEqual(await importRowKeys("receipt", "client-1", [A, B]), first);
  for (const k of first) assert.match(k, /^[A-Za-z0-9_-]{8,100}$/);
  assert.notEqual(first[0], first[1]);
});

test("the order of a row's fields does not change its key", async () => {
  const [k] = await importRowKeys("receipt", "client-1", [A]);
  const [again] = await importRowKeys("receipt", "client-1", [{ payment_mode: "bank", amount_paise: 100_00, receipt_date: "2026-11-30", customer_id: "c-1" }]);
  assert.equal(again, k);
});

test("two identical rows are two saves, and a row added elsewhere keeps every other row's key", async () => {
  const [a1, a2] = await importRowKeys("receipt", "client-1", [A, A]);
  assert.notEqual(a1, a2);
  const [b, x1, , x2] = await importRowKeys("receipt", "client-1", [B, A, { ...B, amount_paise: 1 }, A]);
  assert.equal(x1, a1);
  assert.equal(x2, a2);
  assert.equal(b, (await importRowKeys("receipt", "client-1", [B]))[0]);
});

test("another client or another kind of document is another save", async () => {
  const [k] = await importRowKeys("receipt", "client-1", [A]);
  assert.notEqual((await importRowKeys("receipt", "client-2", [A]))[0], k);
  assert.notEqual((await importRowKeys("payment", "client-1", [A]))[0], k);
});

test("a replay is read off the server's own mark and nothing else", () => {
  assert.equal(wasReplayed({ id: "r-1", replayed: true }), true);
  assert.equal(wasReplayed({ id: "r-1" }), false);
  assert.equal(wasReplayed({ replayed: "true" }), false);
  assert.equal(wasReplayed(null), false);
  assert.equal(wasReplayed([{ replayed: true }]), false);
});
