// Run with: node --experimental-strip-types --test lib/ai/replyText.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import { readReply, segments } from "./replyText.ts";

test("bold words are read as bold and the marks are gone", () => {
  assert.deepEqual(segments("Net profit is **₹13,67,200** for the year"), [
    { text: "Net profit is ", bold: false }, { text: "₹13,67,200", bold: true }, { text: " for the year", bold: false }]);
});

test("a mark with no partner, or an empty pair, is left as typed", () => {
  assert.deepEqual(segments("2 ** 3 is eight"), [{ text: "2 ** 3 is eight", bold: false }]);
  assert.deepEqual(segments("a **** b"), [{ text: "a **** b", bold: false }]);
});

test("headings, bullets, numbered lines and blank lines are told apart", () => {
  const blocks = readReply("## **Due dates**\n- GSTR-1: 11th\n* GSTR-3B: 20th\n2. File it\n\nDone.");
  assert.deepEqual(blocks.map((b) => b.kind), ["heading", "bullet", "bullet", "numbered", "blank", "para"]);
  assert.deepEqual(blocks[0], { kind: "heading", segments: [{ text: "Due dates", bold: false }] });
  assert.equal(blocks[3].kind === "numbered" && blocks[3].number, "2");
});

test("markup in a reply stays text", () => {
  assert.deepEqual(readReply("<b>hi</b>"), [{ kind: "para", segments: [{ text: "<b>hi</b>", bold: false }] }]);
});
