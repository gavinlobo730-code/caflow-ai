// Run with: node --experimental-strip-types --test lib/reports/statementShape.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { readStatementShape, writeStatementShape, isShaped, STATEMENT_OWN_SHAPE } from "./statementShape.ts";

const read = (q: string) => readStatementShape(new URLSearchParams(q));

test("an address with no shape is the statement's own shape", () => {
  assert.deepEqual(read("report=pl"), STATEMENT_OWN_SHAPE);
  assert.equal(isShaped(read("report=pl")), false);
});

test("a shape is read from its address, and anything that is not one of its values is the statement's own", () => {
  assert.deepEqual(read("period=last_fy&by=quarter&compare=previous"), { period: "last_fy", from: "", to: "", by: "quarter", compare: true });
  assert.deepEqual(read("period=next_decade&by=fortnight&compare=yes"), STATEMENT_OWN_SHAPE);
});

test("a custom range keeps its own dates and nothing else does; a date that is not a day is not kept", () => {
  assert.deepEqual(read("period=custom&from=2026-04-01&to=2026-06-30"), { period: "custom", from: "2026-04-01", to: "2026-06-30", by: "total", compare: false });
  assert.equal(read("period=this_fy&from=2026-04-01").from, "");
  assert.equal(read("period=custom&from=1-4-2026").from, "");
});

test("only what differs from the own shape is written, and the rest of the address is kept", () => {
  const base = new URLSearchParams("report=pl&basis=cash&period=custom&from=2026-04-01");
  const q = writeStatementShape(base, { period: "this_fy", from: "", to: "", by: "month", compare: true });
  assert.equal(q.toString(), "report=pl&basis=cash&by=month&compare=previous");
  assert.equal(writeStatementShape(q, STATEMENT_OWN_SHAPE).toString(), "report=pl&basis=cash");
});

test("a shape survives being written and read back", () => {
  const shape = { period: "custom" as const, from: "2026-04-01", to: "2026-09-30", by: "quarter" as const, compare: true };
  assert.deepEqual(readStatementShape(writeStatementShape(new URLSearchParams(), shape)), shape);
});
