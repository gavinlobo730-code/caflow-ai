import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { sameFileNotice } from "./sameFile.ts";

const WEB = path.join(import.meta.dirname, "..", "..");
const row = (over = {}) => ({ id: "d1", file_name: "scan.pdf", description: "PAN card", created_at: "2026-08-12T05:00:00+00:00", ...over });

test("nothing is said when the server names no copy, and nothing when it says nothing at all", () => {
  assert.equal(sameFileNotice([]), null);
  assert.equal(sameFileNotice(undefined), null);
  assert.equal(sameFileNotice(null), null);
});

test("the copy is named by what the person called it, with the day it was stored, and both are said to be kept", () => {
  const n = sameFileNotice([row()]);
  assert.match(n!.description, /“PAN card”, stored on 12 Aug 2026\. Both are kept\./);
  assert.match(sameFileNotice([row({ description: null })])!.description, /“scan\.pdf”/);
});

test("more than one copy is counted", () => {
  assert.match(sameFileNotice([row(), row({ id: "d2" }), row({ id: "d3" })])!.description, /, and 2 more\. All of them are kept\./);
});

test("every screen that stores a client's document says when the client already has the file", () => {
  // THE RULE, NOT A LIST: a screen that uploads to the client's documents asks the shared sentence, so a seventh door cannot forget it.
  const silent: string[] = [];
  let seen = 0;
  const walk = (dir: string) => {
    for (const e of fs.readdirSync(path.join(WEB, dir), { withFileTypes: true })) {
      const rel = path.posix.join(dir, e.name);
      if (e.isDirectory()) walk(rel);
      else if (/\.tsx$/.test(e.name)) {
        const src = fs.readFileSync(path.join(WEB, rel), "utf8");
        if (!/\bapi\.clientDocuments\.upload\(/.test(src)) continue;
        seen++;
        if (!/sameFileNotice\([^;]*same_file_as\)/.test(src)) silent.push(rel);
      }
    }
  };
  walk("app"); walk("components");
  assert.ok(seen >= 6, `only ${seen} screens found: the scan has gone blind`);
  assert.deepEqual(silent, []);
});
