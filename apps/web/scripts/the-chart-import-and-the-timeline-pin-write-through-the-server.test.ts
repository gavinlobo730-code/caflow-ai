// THE CHART-OF-ACCOUNTS IMPORT AND THE TIMELINE PIN WRITE THROUGH THE SERVER (POST-A-619, third part, 12-12-2026, IST).
//
// The chart import read the firm's chart and inserted the new accounts over PostgREST, and the client feed's pin button
// wrote `client_timeline_events.is_pinned` the same way, so rbac() and the person's own grid never ran on either. The
// server's rules are held by apps/api/tests/test_the_chart_import_and_the_timeline_pin_write_through_the_server.py; this
// holds that the screens use the doors and write neither table themselves.
//
// Run with: node --experimental-strip-types --test scripts/the-chart-import-and-the-timeline-pin-write-through-the-server.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { stripComments } from "./stripComments.ts";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel: string) => stripComments(fs.readFileSync(path.join(WEB, rel), "utf8"));

function walk(dir: string, out: string[] = []): string[] {
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    if (e.name === "node_modules" || e.name.startsWith(".") || e.name === "out" || e.name === "scripts") continue;
    const p = path.join(dir, e.name);
    if (e.isDirectory()) walk(p, out);
    else if (/\.(ts|tsx)$/.test(e.name) && !/\.test\.tsx?$/.test(e.name)) out.push(p);
  }
  return out;
}

test("no screen writes the chart of accounts or a timeline event over PostgREST", () => {
  const offenders: string[] = [];
  const files = ["app", "components", "lib"].flatMap((d) => walk(path.join(WEB, d)));
  assert.ok(files.length > 300, "the scan stopped seeing the app");
  for (const file of files) {
    const src = stripComments(fs.readFileSync(file, "utf8"));
    for (const m of src.matchAll(/\.from\(\s*"(chart_of_accounts|client_timeline_events)"\s*\)/g)) {
      const at = m.index ?? 0;
      const end = src.indexOf(";", at);
      const chain = src.slice(at, end === -1 ? at + 600 : Math.min(end, at + 1500));
      if (/\.(insert|update|upsert|delete)\(/.test(chain)) offenders.push(`${path.relative(WEB, file)} writes ${m[1]}`);
    }
  }
  assert.deepEqual(offenders, [], "the chart and the feed are written through the server, never by the browser");
});

test("the chart import sends the whole file to the server's import door, and keeps the count honest", () => {
  const page = read("app/accounting/coa-import/page.tsx");
  assert.match(page, /api\.accounting\.importAccounts\(preview\.map\(/);
  assert.match(page, /\? null : 0;/, "a request that got no answer leaves the count unknown, a refusal counts nothing");
  assert.match(read("lib/api/index.ts"), /importAccounts: \(accounts: Body<"POST \/api\/accounting\/accounts\/import">\["accounts"\]\) =>[\s\S]{0,200}"\/api\/accounting\/accounts\/import"/);
});

test("the pin button calls the server's pin door and says a refusal", () => {
  const feed = read("components/ClientTimeline.tsx");
  assert.match(feed, /await api\.timeline\.pin\(event\.id, !event\.is_pinned\)/);
  assert.match(feed, /setMoreError\(failureSentence\(e,/);
  assert.match(read("lib/api/index.ts"), /pin: \(eventId: string, pinned: boolean\) =>[\s\S]{0,200}\/pin`, \{\s*method: "PATCH"/);
});
