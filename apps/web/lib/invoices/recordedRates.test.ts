//   node --experimental-strip-types --test lib/invoices/recordedRates.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { codesOf, rateHints } from "./recordedRates.ts";

const line = (hsn_sac: string, gst_rate: number, chargeKind?: string) => ({ hsn_sac, gst_rate, chargeKind });
const REC = [
  { hsn_code: "3401", rates: [{ gst_rate_pct: "5.00", effective_from: "2025-09-22" }] },
  { hsn_code: "6402", rates: [{ gst_rate_pct: 5, effective_from: "2025-09-22" }, { gst_rate_pct: 18, effective_from: "2025-09-22" }] },
];

test("each code is asked for once, and a charge has none of its own", () => {
  assert.deepEqual(codesOf([line("7214 ", 18), line("3401", 5), line("7214", 18), line("", 0), line("9965", 18, "freight")]), ["3401", "7214"]);
});

test("a line is named only where its rate is none of those recorded", () => {
  assert.deepEqual(rateHints([line("3401", 18), line("3401", 5), line("6402", 18), line("6402", 12), line("7214", 12), line("3401", 18, "freight")], REC), [
    { line: 0, code: "3401", typed: 18, recorded: [5], from: "2025-09-22" },
    { line: 3, code: "6402", typed: 12, recorded: [5, 18], from: "2025-09-22" },
  ]);
  assert.deepEqual(rateHints([line("3401", 18)], []), []);
});
