import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { LINK_KINDS, linkWords } from "./links.ts";

test("one stored link reads from both ends", () => {
  const link = { relationship_type: "holding", from_entity_id: "a" };
  assert.equal(linkWords(link, "a"), "Holding company of");
  assert.equal(linkWords(link, "b"), "Subsidiary of");
  assert.equal(linkWords({ relationship_type: "Parent", from_entity_id: "a" }, "b"), "Child of");
  assert.equal(linkWords({ relationship_type: "old_word", from_entity_id: "a" }, "a"), "old word");
});

test("the kinds offered are the ones the server's two doors accept", () => {
  const server = fs.readFileSync(path.resolve(import.meta.dirname, "../../../api/routers/relationships.py"), "utf8");
  const listed = (model: string) => [...(server.split(`class ${model}(BaseModel):`)[1].match(/relationship_type: Literal\[([^\]]*)\]/)?.[1] ?? "").matchAll(/"([^"]+)"/g)].map((m) => m[1]);
  const offered = (table: string) => Object.keys(LINK_KINDS).filter((k) => LINK_KINDS[k].table === table);
  assert.ok(listed("RelationshipIn").length > 3 && listed("EntityToEntityRelIn").length > 3, "the server's lists were not found");
  assert.deepEqual(offered("people").sort(), listed("RelationshipIn").sort());
  assert.deepEqual(offered("ownership").sort(), listed("EntityToEntityRelIn").sort());
});
