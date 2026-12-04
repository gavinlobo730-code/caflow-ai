// A member a Partner has made read-only on a client is told so on that client's pages, and a Partner switches it on the
// assignments screen (POST-B-345). Run with:
//   node --experimental-strip-types --test scripts/a-member-made-read-only-on-a-client-is-told-so-on-its-pages.test.ts
//
// The server is the control: `rbac()` marks any change and `assert_client_access` refuses it on a read-only client in words
// (apps/api/tests/test_a_member_made_read_only_on_a_client_changes_nothing_in_it.py), and migration 797 refuses it at the
// database. This holds the screens' half: they say it first, read the server's answer, and never treat an unknown as "not read-only".
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const WEB = join(import.meta.dirname, "..");
const read = (rel: string) => readFileSync(join(WEB, rel), "utf8");

test("every client page is wrapped by the notice, which says nothing while it is not known", () => {
  const gate = read("components/client/ClientResolutionGate.tsx");
  assert.match(gate, /if \(verdict === "render"\) return <><ReadOnlyClientNotice clientId=\{clientId\} \/>\{children\}<\/>;/);
  assert.match(gate, /const readOnly = useReadOnlyClient\(clientId\);\n\s*if \(!readOnly\) return null;/);
  assert.match(gate, /You can view this client but not change anything in it: your access to it has been made read-only\./);
});

test("the read-only clients come from the server's own answer, and a failed read is not known, never none", () => {
  const src = read("lib/access/readOnlyClients.ts");
  assert.match(src, /api\.identity\.myPermissions\(\)/);
  assert.match(src, /res\.data\?\.read_only_clients/);
  assert.match(src, /res\?\.success \? new Set\(.*\) : null/);
  assert.match(src, /\.catch\(\(\) => \{[^}]*return null;\s*\}\)/);
  assert.match(src, /ids === null \? null : ids\.has\(clientId\)/);
});

test("the switch is the server's, offered only on an assigned client, and its answer is read before the screen changes", () => {
  const page = read("app/team/assignments/page.tsx");
  assert.match(page, /\{on && \(/, "the switch is offered only on a client the member is assigned to");
  const at = page.indexOf("async function toggleReadOnly");
  const body = page.slice(at, page.indexOf("\n  }\n", at));
  assert.match(body, /api\.assignments\.setAccess\(selectedUser, clientId, next\)/);
  assert.ok(body.indexOf("if (!res.success)") < body.indexOf("setReadOnly("), "the answer is read before the screen says it changed");
  assert.match(page, /setReadOnly\(new Set\(r\.data\?\.read_only_client_ids \?\? \[\]\)\)/);
  const api = read("lib/api/index.ts");
  assert.match(api, /"\/api\/assignments\/access",\s*\{ method: "PATCH"/);
});
