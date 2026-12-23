import test from "node:test";
import assert from "node:assert/strict";
import { CARD_LINE_SIZE, cardRoles, cardTitleKey } from "./cardTitle.ts";

const roles = (cols: Parameters<typeof cardRoles>[0]) => Object.fromEntries(cardRoles(cols));

test("a card's title is the marked column, else the first shown", () => {
  assert.equal(cardTitleKey([{ key: "a" }, { key: "b", cardTitle: true }]), "b");
  assert.equal(cardTitleKey([{ key: "a" }, { key: "b" }]), "a");
  assert.equal(cardTitleKey([]), undefined);
});

test("a stock register's card: the product, its value at the right, three details under it, the rest behind Details", () => {
  // The owner's phone check, 11-12-2026 (IST): every column was a block of its own, so one product took a screen.
  assert.deepEqual(roles([
    { key: "product" }, { key: "hsn" }, { key: "unit" }, { key: "on_hand", align: "right" },
    { key: "avg_cost", align: "right" }, { key: "value", align: "right" }, { key: "reorder", align: "right" },
  ]), { product: "title", reorder: "lead", hsn: "line", unit: "line", on_hand: "line", avg_cost: "more", value: "more" });
});

test("a column may say what it is: the lead, a line, or behind Details", () => {
  assert.deepEqual(roles([
    { key: "product" }, { key: "hsn", card: "more" }, { key: "unit", card: "more" }, { key: "on_hand", align: "right" },
    { key: "avg_cost", align: "right" }, { key: "value", align: "right", card: "lead" }, { key: "reorder", align: "right", card: "more" },
  ]), { product: "title", value: "lead", hsn: "more", unit: "more", on_hand: "line", avg_cost: "line", reorder: "more" });
});

test("a list with no figure has no lead, and the title is never the lead", () => {
  assert.deepEqual(roles([{ key: "name" }, { key: "email" }, { key: "role" }]), { name: "title", email: "line", role: "line" });
  assert.deepEqual(roles([{ key: "amount", align: "right" }]), { amount: "title" });
});

test("no more than three details sit on the second line unless a column asks for it", () => {
  const cols = ["t", "a", "b", "c", "d", "e"].map((key) => ({ key }));
  const r = roles(cols);
  assert.equal(Object.values(r).filter((v) => v === "line").length, CARD_LINE_SIZE);
  assert.deepEqual(roles([...cols, { key: "f", card: "line" }]).f, "line");
});

test("a status always has a place on the card, whatever stands before it", () => {
  // The GST tracker on a phone: an overdue return's status was behind Details, under the client, its GSTIN, the form and the period.
  const tracker = ["client_name", "gstin", "return_type", "period", "due_date", "filed_date", "status"].map((key) => ({ key }));
  const r = roles(tracker);
  assert.deepEqual(Object.keys(r).filter((k) => r[k] === "line"), ["gstin", "return_type", "status"]);
  assert.equal(r.due_date, "more");
  assert.equal(roles([...tracker.slice(0, 6), { key: "status", card: "more" }]).status, "more", "a list may still put it behind Details");
  assert.equal(roles([{ key: "status" }, { key: "a" }]).status, "title", "a status that titles the card stays the title");
});

test("a column with no heading is the row's buttons: always shown, never the main figure, never a detail", () => {
  assert.deepEqual(roles([
    { key: "name", header: "Product" }, { key: "qty", header: "On Hand", align: "right" },
    { key: "value", header: "Stock Value", align: "right" }, { key: "actions", header: "", align: "right" },
  ]), { name: "title", actions: "tools", value: "lead", qty: "line" });
});
