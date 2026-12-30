// POST-B-102: the small readings an Input Service Distributor's screen makes. The shares, the reasons and every total of tax are the server's.
//
// Run with:
//   node --experimental-strip-types --test lib/gst/isdMonth.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { dayToOffer, headsInWords, headsTotal, monthsAfter, monthsToOpen, periodOfDay, usedByInWords } from "./isdMonth.ts";

const heads = (igst: number, cgst = 0, sgst = 0, cess = 0) => ({ igst_paise: igst, cgst_paise: cgst, sgst_paise: sgst, cess_paise: cess });

test("credit is named head by head, a head with nothing in it is not named, and one that comes back below nil keeps its sign", () => {
  assert.equal(headsInWords(heads(540_000)), "Integrated ₹5,400.00");
  assert.equal(headsInWords(heads(0, 4_500, 4_500)), "Central ₹45.00, State ₹45.00");
  assert.equal(headsInWords(heads(0)), "");
  assert.equal(headsTotal(heads(100, 20, 3, 4)), 127);
  assert.match(headsInWords(heads(-540_000)), /5,400\.00/);
});

test("the months offered are the one running and the ones that ended, each once, newest first", () => {
  assert.equal(periodOfDay("2026-05-31"), "052026");
  assert.deepEqual(monthsToOpen("2026-10-08", 3), ["102026", "092026", "082026", "072026"]);
  assert.deepEqual(monthsToOpen("2026-09-30", 2), ["092026", "082026"], "on its last day a month is the one running and the one that ended: it is offered once");
});

test("a correction goes in a later month, the nearest first, across a change of year", () => {
  const months = ["022027", "012027", "122026", "112026", "102026"];
  assert.deepEqual(monthsAfter("112026", months), ["122026", "012027", "022027"]);
  assert.deepEqual(monthsAfter("022027", months), []);
});

test("a month's documents are offered its last day, and today while it is still running", () => {
  assert.equal(dayToOffer("092026", "2026-10-08"), "2026-09-30");
  assert.equal(dayToOffer("102026", "2026-10-08"), "2026-10-08");
  assert.equal(dayToOffer("022028", "2028-03-01"), "2028-02-29", "a leap year's February");
});

test("who used a service: nobody has said, everyone, or the names", () => {
  const people = [{ key: "29X", name: "Karnataka" }, { key: "24", name: "Surat office, not registered" }];
  assert.equal(usedByInWords(null, people), null);
  assert.equal(usedByInWords([], people), "Everyone");
  assert.equal(usedByInWords(["24", "29X"], people), "Surat office, not registered, Karnataka");
  assert.equal(usedByInWords(["33Y"], people), "33Y", "one no longer on the list keeps its number and is not hidden");
});
