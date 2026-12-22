import test from "node:test";
import assert from "node:assert/strict";
import { columnsToAsk, importSummary, STATE_WORD, stateTone } from "./irnImport.ts";
import { ewayRecordLine } from "./challanEway.ts";
import { movementBody } from "./ewayMovement.ts";

const preview = (columns: { ack_number: number | null; ack_date: number | null } | null) => ({ rows: [], ready: 0, headings: [], columns });

test("only a column the server could not name is asked for, and a JSON file has none", () => {
  assert.deepEqual(columnsToAsk(preview({ ack_number: 0, ack_date: 1 })), []);
  assert.deepEqual(columnsToAsk(preview({ ack_number: null, ack_date: 1 })).map((c) => c.key), ["ack_number"]);
  assert.deepEqual(columnsToAsk(preview({ ack_number: null, ack_date: null })).map((c) => c.key), ["ack_number", "ack_date"]);
  assert.deepEqual(columnsToAsk(preview(null)), []);
});

test("the summary counts every row once, and a row it has no word for is one to look at", () => {
  const rows = ["ready", "ready", "already", "no_document", "recorded", "something new"].map((state) => ({ state }));
  assert.equal(importSummary(rows), "6 IRNs in the file · 2 ready to record · 1 recorded now · 1 already recorded · 2 to look at.");
  assert.equal(importSummary([{ state: "ready" }]), "1 IRN in the file · 1 ready to record.");
});

test("a state that was not recorded never looks like one that was", () => {
  for (const s of Object.keys(STATE_WORD)) assert.equal(stateTone(s) === "ready", s === "ready" || s === "recorded", s);
});

const line = (over: object) => ewayRecordLine({ status: "generated", ewb_number: "281", ewb_date: "2026-10-06", ewb_valid_upto: "2026-10-08",
  vehicle_number: null, distance_km: null, cancellation_reason: null, ...over }, (d) => d);

test("an e-way bill record says what stands and what to do next", () => {
  assert.equal(line({}), "281 · 2026-10-06 · valid until 2026-10-08");
  assert.equal(line({ status: "draft", distance_km: 320 }), "Prepared for 320 km. Generate it on the NIC portal, then record the number.");
  assert.equal(line({ status: "cancelled", cancellation_reason: "Wrong lorry" }), "281 · cancelled: Wrong lorry");
  assert.equal(line({ status: "cancelled", ewb_number: null }), "A prepared record · cancelled");
});

test("a distance left blank is sent as nothing and never as zero", () => {
  const f = { dispatch_from: " 27 ", ship_to: "24", goods_description: " ", hsn_code: "", distance_km: "", vehicle_type: "regular", transport_mode: "road" };
  assert.deepEqual(movementBody(f, "Goods per challan"), { dispatch_from: "27", ship_to: "24", goods_description: "Goods per challan",
    hsn_code: undefined, distance_km: undefined, vehicle_type: "regular", transport_mode: "road" });
  assert.equal(movementBody({ ...f, distance_km: "320" }, "x").distance_km, 320);
});
