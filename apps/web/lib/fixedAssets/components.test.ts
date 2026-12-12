import test from "node:test";
import assert from "node:assert/strict";
import { withComponentsUnderTheirAsset } from "./components.ts";

test("each whole asset is followed by its components, by code, and nothing is dropped (POST-B-214)", () => {
  const rows = [
    { id: "van", asset_code: "FA-0003", component_of: null },
    { id: "seats", asset_code: "FA-0005", component_of: "plane" },
    { id: "plane", asset_code: "FA-0001", component_of: null },
    { id: "engine", asset_code: "FA-0002", component_of: "plane" },
    { id: "orphan", asset_code: "FA-0009", component_of: "gone" },
  ];
  assert.deepEqual(withComponentsUnderTheirAsset(rows).map((r) => r.id), ["van", "plane", "engine", "seats", "orphan"]);
  assert.equal(withComponentsUnderTheirAsset(rows).length, rows.length);
});
