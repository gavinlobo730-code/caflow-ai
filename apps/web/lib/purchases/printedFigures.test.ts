/** What the bill editor holds and sends of the tax and the total on the supplier's own bill (POST-A-948). */
import assert from "node:assert/strict";
import { test } from "node:test";
import { NOTHING_PRINTED, printedBoxes, printedOnFile, printedPayload, printedTyped } from "./printedFigures.ts";

const LOCAL = { isInterstate: false, isReverseCharge: false, hasCess: false };

test("the boxes are the taxes the supplier charged on this bill, and its total", () => {
  assert.deepEqual(printedBoxes(NOTHING_PRINTED, LOCAL).map((b) => b.label), ["CGST", "SGST", "Total on the bill"]);
  assert.deepEqual(printedBoxes(NOTHING_PRINTED, { ...LOCAL, isInterstate: true, hasCess: true }).map((b) => b.label),
    ["IGST", "Compensation cess", "Total on the bill"]);
  assert.deepEqual(printedBoxes(NOTHING_PRINTED, { ...LOCAL, isReverseCharge: true }).map((b) => b.label), ["Total on the bill"],
    "a supplier charges no tax on a reverse-charge bill");
});

test("only a box that is drawn and filled is sent, in paise, and nothing filled is null", () => {
  assert.equal(printedPayload(printedBoxes(NOTHING_PRINTED, LOCAL)), null);
  const typed = { cgst: "25.03", sgst: "", igst: "50.05", cess: "", total: "1,051.00" };
  assert.deepEqual(printedPayload(printedBoxes(typed, LOCAL)), { cgst_paise: 2503, total_paise: 105100 },
    "the IGST typed before the bill became an intra-State one is not sent");
});

test("a bill on file shows the supplier's figures where it was recorded with them", () => {
  const bill = { tax_as_printed: true, round_off_paise: -6, cgst_paise: 2503, sgst_paise: 2503, igst_paise: 0, cess_paise: 0, total_paise: 105100 };
  assert.deepEqual(printedOnFile(bill), { cgst: "25.03", sgst: "25.03", igst: "", cess: "", total: "1051.00" });
  assert.deepEqual(printedOnFile({ ...bill, tax_as_printed: false }), { ...NOTHING_PRINTED, total: "1051.00" });
  assert.deepEqual(printedOnFile({ ...bill, tax_as_printed: false, round_off_paise: 0 }), NOTHING_PRINTED);
  assert.deepEqual(printedOnFile(null), NOTHING_PRINTED);
});

test("a box that cannot be read is named for the person", () => {
  assert.deepEqual(printedTyped(printedBoxes({ ...NOTHING_PRINTED, cgst: "12abc" }, LOCAL))[0], ["CGST on the supplier's bill", "12abc"]);
});
