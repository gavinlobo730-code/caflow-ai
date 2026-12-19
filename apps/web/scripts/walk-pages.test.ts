// The page walker lists every page of a route tree, the root included, names a dynamic segment ":name", and refuses a
// catch-all rather than walking it. Run with: node --experimental-strip-types --test scripts/walk-pages.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { walkPages } from "./walk-pages.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PAGE = "export default function P() { return null; }";

function tree(...pages: string[][]): string {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "walk-pages-"));
  for (const segs of pages) {
    const dir = path.join(tmp, ...segs);
    fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, "page.tsx"), PAGE);
  }
  return tmp;
}

test("every page is listed, the root's own page included, and a folder without a page is not", () => {
  const tmp = tree([], ["clients"], ["clients", "[id]", "accounting"], ["health", "critical"]);
  fs.mkdirSync(path.join(tmp, "empty", "deeper"), { recursive: true });
  try {
    const got = (walkPages(tmp) as string[][]).map((s) => "/" + s.join("/")).sort();
    assert.deepEqual(got, ["/", "/clients", "/clients/:id/accounting", "/health/critical"]);
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test("a catch-all route segment is rejected rather than silently mishandled", () => {
  for (const name of ["[...slug]", "[[...slug]]"]) {
    const tmp = tree(["clients", name]);
    try {
      assert.throws(() => walkPages(tmp), /catch-all segment/);
    } finally {
      fs.rmSync(tmp, { recursive: true, force: true });
    }
  }
});

test("the real tree walks to the client, health and relationships pages under their dynamic segments", () => {
  const routes = new Set((walkPages(path.join(HERE, "..", "app")) as string[][]).map((s) => "/" + s.join("/")));
  assert.ok(routes.size > 100, `pages found: ${routes.size}`);
  for (const page of ["/clients/:id", "/clients/:id/accounting", "/health/:client_id", "/health/critical", "/relationships/:entity_id"]) {
    assert.ok(routes.has(page), `${page} is a page of the tree`);
  }
});
