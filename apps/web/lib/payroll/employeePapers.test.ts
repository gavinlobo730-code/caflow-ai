import test from "node:test";
import assert from "node:assert/strict";
import { readEmployeePapers } from "./employeePapers.ts";

const KINDS = [{ key: "identity_proof", words: "Proof of identity" }];

test("an employee's papers are read as the server answers them", () => {
  assert.deepEqual(readEmployeePapers({ papers: [{ id: "p-1", kind: "identity_proof", kind_words: "Proof of identity", name: "PAN card", added_at: "2026-12-27T01:00:00Z" }], kinds: KINDS }),
    { papers: [{ id: "p-1", kindWords: "Proof of identity", name: "PAN card", addedAt: "2026-12-27T01:00:00Z" }], kinds: KINDS });
});

test("an answer that is not the list is not drawn as an employee with no papers", () => {
  for (const bad of [null, {}, [], { papers: [] }, { papers: null, kinds: KINDS }, { papers: [{ id: "p-1" }], kinds: KINDS }]) assert.equal(readEmployeePapers(bad), null);
  assert.deepEqual(readEmployeePapers({ papers: [], kinds: KINDS })?.papers, []);
});
