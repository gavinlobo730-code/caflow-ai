/** What the bill editor sends about the exchange rate a foreign bill's TDS is worked at (POST-A-859). */
import assert from "node:assert/strict";
import { test } from "node:test";
import { tdsRatePayload } from "./tdsRate.ts";

test("nothing is sent for boxes that are not drawn, or that nobody filled", () => {
  assert.deepEqual(tdsRatePayload({ drawn: false, rate: "83", day: "2025-06-10", recorded: true }), {});
  assert.deepEqual(tdsRatePayload({ drawn: true, rate: "", day: "", recorded: false }), {});
});

test("the pair goes as typed, and half a pair goes too so the server can say what is missing", () => {
  assert.deepEqual(tdsRatePayload({ drawn: true, rate: " 83.45 ", day: "2025-06-10", recorded: false }),
    { tds_exchange_rate: "83.45", tds_exchange_rate_date: "2025-06-10" });
  assert.deepEqual(tdsRatePayload({ drawn: true, rate: "83", day: "", recorded: true }), { tds_exchange_rate: "83", tds_exchange_rate_date: undefined });
});

test("emptying a recorded pair sends null for both, which takes the draft back to the bill's own rate", () => {
  assert.deepEqual(tdsRatePayload({ drawn: true, rate: "", day: "", recorded: true }), { tds_exchange_rate: null, tds_exchange_rate_date: null });
});
