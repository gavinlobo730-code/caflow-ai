import assert from "node:assert/strict";
import { test } from "node:test";
import { statedRate } from "./statedRate.ts";

test("the rate is rupees for one unit of the currency, whatever its decimals", () => {
  assert.equal(statedRate(8_350_00, 100_00, 2), "83.5000");
  assert.equal(statedRate(5_600_00, 10_000, 0), "0.5600"); // ten thousand yen
  assert.equal(statedRate(27_200_00, 100_000, 3), "272.0000"); // a hundred dinars
});

test("nothing is said until both figures are there", () => {
  assert.equal(statedRate(0, 100_00, 2), null);
  assert.equal(statedRate(8_350_00, 0, 2), null);
});
