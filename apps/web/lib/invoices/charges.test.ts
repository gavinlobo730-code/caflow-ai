import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { CHARGE_KINDS, chargesProblem, followTheirLines, linesAChargeCanGoWith, withTheLineEachGoesWith } from "./charges.ts";
import { isValidLine, previewTotals, validateInvoiceEditor } from "./gst.ts";
import { toInvoiceLinePayload, type InvoiceLineInput } from "./lineItemPayload.ts";

type Row = InvoiceLineInput & { _k: number; unit: string; goesWith?: number | null };

const line = (k: number, o: Partial<Row> = {}): Row => ({ _k: k, description: "Rods", hsn_sac: "7214", qty: "10", rate: "100", gst_rate: 18, unit: "KGS", serviceCatalogueId: "ROD", ...o });
const freight = (k: number, o: Partial<Row> = {}): Row => ({ _k: k, description: "", hsn_sac: "", qty: "1", rate: "200", gst_rate: 0, unit: "", serviceCatalogueId: null, chargeKind: "freight", ...o });
const books = line(9, { description: "Books", hsn_sac: "4901", gst_rate: 0, serviceCatalogueId: "BOOK" });

test("a charge takes the code, the rate and the cess of the only line there is, and is an amount in the totals and the save", () => {
  const read = followTheirLines([line(1, { cessPercent: "12" }), line(2, { cessPercent: "12.00", rate: "50" }), freight(3)]);
  assert.deepEqual([read[2].hsn_sac, read[2].gst_rate, read[2].cessPercent, read[2].unit], ["7214", 18, "12", ""]);
  assert.equal(isValidLine(read[2]), true);
  const t = previewTotals([line(1), freight(3, { hsn_sac: "7214", gst_rate: 18 })], false);
  assert.deepEqual([t.taxable_paise, t.gst_paise], [1_200_00, 216_00]);
  const sent = toInvoiceLinePayload(followTheirLines([line(1), freight(3)])[1]);
  assert.equal(sent.description, "Freight", "an empty description is printed as what the charge is");
  assert.deepEqual([sent.charge_kind, sent.quantity, sent.rate_paise, sent.gst_rate_percent, sent.hsn_sac, sent.service_catalogue_id], ["freight", 1, 200_00, 18, "7214", undefined]);
  assert.equal("charge_kind" in toInvoiceLinePayload(line(1)), false);
});

test("where the lines are taxed differently the person says which, and until then the invoice is not saved", () => {
  const lines = [line(1), books, freight(3)];
  assert.deepEqual(linesAChargeCanGoWith(lines).map((c) => c.key), [1, 9]);
  assert.match(chargesProblem(lines) ?? "", /Say which line freight on line 3 goes with/);
  const undecided = followTheirLines([line(1), books, freight(3, { gst_rate: 18 })])[2];
  assert.deepEqual([undecided.hsn_sac, undecided.gst_rate], ["", 0], "no rate is shown or added up before the line is chosen");
  const chosen = [line(1), books, freight(3, { goesWith: 9 })];
  assert.equal(chargesProblem(chosen), null);
  assert.deepEqual([followTheirLines(chosen)[2].hsn_sac, followTheirLines(chosen)[2].gst_rate], ["4901", 0]);
});

test("a charge follows its line when that line changes, and says so when its line is taken away", () => {
  const lines = [line(1, { gst_rate: 5 }), books, freight(3, { goesWith: 1 })];
  assert.equal(followTheirLines(lines)[2].gst_rate, 5);
  assert.match(chargesProblem([books, line(5), freight(3, { goesWith: 1 })]) ?? "", /Say which line/);
  assert.match(chargesProblem([line(1, { hsn_sac: "", rate: "", serviceCatalogueId: null }), freight(3)]) ?? "", /add the product or service line first/);
  assert.equal(chargesProblem([line(1), books, freight(3, { rate: "" })]), null, "an empty charge row is not saved, so it is not in the way");
});

test("the editor's own check refuses it in the same words", () => {
  const input = { customerId: "C", invoiceNo: "INV-1", invoiceDate: "2026-06-10", isForeign: false, exchangeRate: "", lines: [line(1), books, freight(3)] };
  assert.match(validateInvoiceEditor(input).errors.lines ?? "", /Say which line/);
  assert.equal(validateInvoiceEditor({ ...input, lines: [line(1), freight(3)] }).ok, true);
});

test("a stored charge comes back tied to the line it is taxed as", () => {
  const back = withTheLineEachGoesWith([line(0), { ...books, _k: 1 }, freight(2, { hsn_sac: "4901", gst_rate: 0 })]);
  assert.equal(back[2].goesWith, 1);
});

test("the kinds are the server's", () => {
  const py = readFileSync(new URL("../../../api/domain/gst/other_charges.py", import.meta.url), "utf8");
  const [, names] = /^FREIGHT, PACKING, INSURANCE, OTHER = (.*)$/m.exec(py) ?? [];
  assert.deepEqual(CHARGE_KINDS.map((k) => k.value), [...names.matchAll(/"(\w+)"/g)].map((m) => m[1]));
  for (const k of CHARGE_KINDS) assert.ok(py.includes(`"${k.label}"`), k.label);
});
