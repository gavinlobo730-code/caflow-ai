import { test } from "node:test";
import assert from "node:assert/strict";
import { foldersByClient, foldersInUse } from "./folders.ts";

const DOCS = [{ client_id: "a", folder: "Bank" }, { client_id: "a", folder: "Audit 2025-26/Bank" }, { client_id: "a", folder: "Bank" }, { client_id: "b", folder: null }, { client_id: "b", folder: "Tax" }];

test("the folders in use are each named once, in order, and a document at the top level names none", () => {
  assert.deepEqual(foldersInUse(DOCS), ["Audit 2025-26/Bank", "Bank", "Tax"]);
  assert.deepEqual(foldersInUse([{ client_id: "b", folder: null }]), []);
});

test("a client is offered its own folders and not another's", () => {
  assert.deepEqual(foldersByClient(DOCS), { a: ["Audit 2025-26/Bank", "Bank"], b: ["Tax"] });
});
