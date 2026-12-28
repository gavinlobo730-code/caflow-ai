import assert from "node:assert/strict";
import { test } from "node:test";

import { booksDay, datesOnFile, datesToSend, invoiceDay } from "./lateBill.ts";

const LATE = { bill_date: "2026-07-25", supplier_invoice_date: "2026-06-28" };

test("the form's first date is the supplier's, and it goes back as it came", () => {
  assert.deepEqual(datesOnFile(LATE, "2026-10-08"), { billDate: "2026-06-28", bookedOn: "2026-07-25" });
  const { billDate, bookedOn } = datesOnFile(LATE, "2026-10-08");
  assert.deepEqual(datesToSend(billDate, bookedOn, true), LATE);
  assert.equal(invoiceDay(LATE), "2026-06-28");
});

test("an ordinary bill has one date, on the screen and in what is sent", () => {
  assert.deepEqual(datesOnFile({ bill_date: "2026-07-02" }, "2026-10-08"), { billDate: "2026-07-02", bookedOn: "" });
  assert.deepEqual(datesOnFile(null, "2026-10-08"), { billDate: "2026-10-08", bookedOn: "" });
  assert.deepEqual(datesToSend("2026-07-02", "", false), { bill_date: "2026-07-02" });
  assert.deepEqual(datesToSend("2026-07-02", "2026-07-02", false), { bill_date: "2026-07-02" }, "the same day twice is one date");
});

test("a second date taken off a bill on file is said, not left out", () => {
  assert.deepEqual(datesToSend("2026-06-28", "", true), { bill_date: "2026-06-28", supplier_invoice_date: null });
});

test("the day in the books is what the tax is worked on", () => {
  assert.equal(booksDay("2026-06-28", "2026-07-25"), "2026-07-25");
  assert.equal(booksDay("2026-06-28", ""), "2026-06-28");
});
