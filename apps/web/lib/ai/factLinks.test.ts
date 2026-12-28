import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { factScreen, recordHref } from "./factLinks.ts";

test("an invoice and a bill open in their own drawer, and nothing else is guessed", () => {
  assert.equal(recordHref("c1", { kind: "invoice", id: "i1" }), "/clients/c1/sales?invoice=i1");
  assert.equal(recordHref("c1", { kind: "bill", id: "b/1" }), "/clients/c1/purchases?bill=b%2F1");
  assert.equal(recordHref("c1", { kind: "gstr3b", id: "g1" }), null, "the return is on the lookup's own screen");
  assert.equal(recordHref("c1", { kind: "invoice", id: "" }), null);
  assert.equal(recordHref("c1", null), null);
});

test("every lookup opens a screen that exists, and an unknown one opens none", () => {
  for (const key of ["gst", "receivables", "payables", "tds", "compliance"]) {
    const at = factScreen("[id]", key);
    assert.ok(at, key);
    assert.ok(existsSync(new URL(`../../app${at.href.split("?")[0]}/page.tsx`, import.meta.url)), at.href);
  }
  assert.equal(factScreen("c1", "payroll"), null);
});
