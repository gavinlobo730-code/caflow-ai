import { test } from "node:test";
import assert from "node:assert/strict";
import { askedOf, offered, rateQuestion, ratesSaid, saidOf, type RateSaid } from "./rateList.ts";

test("a line is asked by its code and its rate, typed or saved, and a service, a nil line or a line with no code is not asked", () => {
  assert.equal(askedOf({ hsn_sac: "3305 90 11", gst_rate: 18 }), "33059011:1800");
  assert.equal(askedOf({ hsn_sac: "3305", gst_rate_bps: 750 }), "3305:750");
  assert.equal(askedOf({ hsn_sac: "3305", gst_rate: 0 }), null);
  assert.equal(askedOf({ hsn_sac: "998212", gst_rate: 18 }), null);
  assert.equal(askedOf({ hsn_sac: "", gst_rate: 18 }), null);
  assert.equal(askedOf({ hsn_sac: "3305", gst_rate: 0 }, true), "3305", "an item with no rate yet is asked what its code can carry");
});

test("each pair is asked once, and nothing is asked before the day is whole", () => {
  assert.equal(rateQuestion("2026-01-01", ["3305:1800", null, "3305:1800", "8471:2800"]), "on=2026-01-01&line=3305%3A1800&line=8471%3A2800");
  assert.equal(rateQuestion("2026-01", ["3305:1800"]), null);
  assert.equal(rateQuestion("2026-01-01", [null]), null);
});

const said: RateSaid = {
  hsn: "3305", rate_bps: 1200, warning: "HSN 3305: 12% is not among the rates", note: null,
  rates: [
    { rate_bps: 500, reach: "is", more: 1, entries: [{ notification_no: "9/2025-Central Tax (Rate)", schedule: "I", serial_no: "255", description: "Hair oil, shampoo", reach: "is" }] },
    { rate_bps: 1800, reach: "rest", more: 0, entries: [] },
  ],
};

test("an answer is matched to the line it was asked for, and one of another shape says nothing", () => {
  assert.equal(saidOf({ hsn_sac: "3305", gst_rate: 12 }, [said])?.warning, said.warning);
  assert.equal(saidOf({ hsn_sac: "3305", gst_rate: 5 }, [said]), null);
  assert.equal(saidOf({ hsn_sac: "3305" }, [{ ...said, rate_bps: null }], true)?.rates.length, 2);
  assert.deepEqual(ratesSaid({ lines: [said] }), [said]);
  for (const odd of [null, {}, { lines: "no" }, []]) assert.deepEqual(ratesSaid(odd), []);
});

test("a rate is offered with the notification's words, and the residual one as the rest of the code", () => {
  assert.deepEqual(offered(said), [{ percent: 5, words: "Hair oil, shampoo and 1 more" }, { percent: 18, words: "anything else of this code" }]);
});
