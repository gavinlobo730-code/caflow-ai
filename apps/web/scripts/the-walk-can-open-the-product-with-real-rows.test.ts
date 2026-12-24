/**
 * THE WALK CAN BE POINTED AT A REAL COPY OF THE PRODUCT, AND SERVES WHAT THE LIVE SITE SERVES (POST-A-036, POST-A-755).
 *
 * The two modules the walk's `--stack` mode and both browser scripts' servers are made of, exercised without a browser: which addresses a walk with real rows
 * opens, which it says it did not open, that a request is passed on whole, and that a page's DATA file is found as the page is.
 */
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { servedFrom } from "./servedFile.mjs";
import { isClosedTo, isThePortalsRefusal, namesOfStrangers, passTo, readStack, refusalShownBy, screensOf } from "./walkStack.mjs";

const WEB = join(import.meta.dirname, "..");
const read = (name: string) => readFileSync(join(WEB, "scripts", name), "utf8");
const inATempFolder = async (run: (dir: string) => Promise<void> | void) => {
  const dir = mkdtempSync(join(tmpdir(), "walk-"));
  try { await run(dir); } finally { rmSync(dir, { recursive: true, force: true }); }
};

const ROUTES = ["/", "/clients/:id", "/clients/:id/sales", "/clients/:id/sales/invoices/:invoiceId/edit", "/clients/:id/year-end/:engagementId", "/health/:client_id"];
const CLIENT = { id: "c-1", name: "Anand Textiles", records: { invoiceId: "inv-9" } };

test("a walk with real rows opens the client's own records and names the screens it could not open", () => {
  const all = screensOf(ROUTES, CLIENT);
  assert.deepEqual(all.routes, ["/", "/clients/c-1", "/clients/c-1/sales", "/clients/c-1/sales/invoices/inv-9/edit", "/health/c-1"]);
  assert.deepEqual(all.without, ["/clients/:id/year-end/:engagementId"], "a screen about a record that does not exist is opened, or dropped without a word");
  assert.deepEqual(screensOf(ROUTES, CLIENT, true).routes, ["/clients/c-1", "/clients/c-1/sales", "/clients/c-1/sales/invoices/inv-9/edit"]);
});

test("the client walked is the named one, or the one with the most kinds of record; a copy with no client is refused", async () => {
  await inATempFolder((dir) => {
    const file = join(dir, "stack.json");
    writeFileSync(file, JSON.stringify({ clients: [{ id: "a", name: "Priya Sharma", records: {} }, CLIENT] }));
    assert.equal(readStack(file, null).client.id, "c-1");
    assert.equal(readStack(file, "priya").client.id, "a");
    assert.throws(() => readStack(file, "Nobody"), /no client called Nobody/);
    writeFileSync(file, JSON.stringify({ clients: [] }));
    assert.throws(() => readStack(file, null), /start it with --seed/);
  });
});

test("a walk as one member of the team is of their client, with their sign-in, and knows whose names they may not be shown", async () => {
  await inATempFolder((dir) => {
    const file = join(dir, "stack.json");
    const clients = [CLIENT, { id: "a", name: "Priya Sharma", records: {} }, { id: "x", name: "Malabar Unassigned Traders", records: { invoiceId: "1", engagementId: "2" } }];
    writeFileSync(file, JSON.stringify({ session: { access_token: "partner" }, clients, team: { Reviewer: { clients: ["c-1", "a"], session: { access_token: "reviewer" } } } }));
    const theirs = readStack(file, null, "Reviewer");
    assert.equal(theirs.client.id, "c-1", "the client with the most records is not theirs, so it is not the one opened");
    assert.equal(theirs.session.access_token, "reviewer");
    assert.deepEqual(theirs.strangers, ["Malabar Unassigned Traders"]);
    assert.throws(() => readStack(file, "Malabar", "Reviewer"), /that the Reviewer is assigned to/);
    assert.equal(readStack(file, null).session.access_token, "partner");
  });
  assert.deepEqual(namesOfStrangers(["Malabar Unassigned Traders"], "Clients\nAnand Textiles\nMalabar Unassigned Traders"), ["Malabar Unassigned Traders"]);
  assert.deepEqual(namesOfStrangers(["Malabar Unassigned Traders"], "Anand Textiles"), []);
});

test("a screen that is not the person's is told from one that shows them the server's refusal", () => {
  assert.equal(isClosedTo("Purchases is not part of your access\nYour Partner decides"), true);
  assert.equal(isClosedTo("Partner access only"), true);
  assert.equal(isClosedTo("Purchase bills\n12 bills"), false);
  const refused = "Bank\nYour access does not include this. It needs: See the bank. A Partner can change what you may do, on the Team screen.";
  assert.equal(isClosedTo(refused), false, "the server's refusal inside a screen they were let into is a fault, not an answer");
  assert.match(String(refusalShownBy(refused)), /^Your access does not include this\. It needs: See the bank\./);
  assert.equal(refusalShownBy("Purchases is not part of your access"), null);
});

test("a request is passed on whole, without the prefix, and a refusal comes back as a refusal", async () => {
  const seen: { method?: string; url?: string; auth?: string; body: string }[] = [];
  const product = http.createServer((req, res) => {
    let body = "";
    req.on("data", (d) => { body += d; });
    req.on("end", () => {
      seen.push({ method: req.method, url: req.url, auth: req.headers.authorization, body });
      res.writeHead(422, { "content-type": "application/json" });
      res.end('{"success":false}');
    });
  });
  await new Promise<void>((r) => { product.listen(0, "127.0.0.1", () => r()); });
  const base = `http://127.0.0.1:${(product.address() as AddressInfo).port}`;
  const walk = http.createServer((req, res) => passTo(base, "/__api", req, res));
  await new Promise<void>((r) => { walk.listen(0, "127.0.0.1", () => r()); });
  try {
    const answer = await fetch(`http://127.0.0.1:${(walk.address() as AddressInfo).port}/__api/api/tasks?client_id=c-1`, {
      method: "POST", headers: { authorization: "Bearer t" }, body: '{"a":1}' });
    assert.equal(answer.status, 422);
    assert.deepEqual(await answer.json(), { success: false });
    assert.deepEqual(seen, [{ method: "POST", url: "/api/tasks?client_id=c-1", auth: "Bearer t", body: '{"a":1}' }]);
  } finally {
    walk.close();
    product.close();
  }
});

test("a page and its data are both found for a real id, and an address with no page is not", async () => {
  await inATempFolder(async (dir) => {
    const page = join(dir, "clients", "_placeholder", "sales", "invoices", "_placeholder", "edit");
    mkdirSync(page, { recursive: true });
    writeFileSync(join(page, "index.html"), "page");
    writeFileSync(join(page, "index.txt"), "data");
    const served = await servedFrom(dir);
    const id = "00000000-0000-4000-8000-000000000001";
    assert.equal(served(`/clients/${id}/sales/invoices/new/edit/`), join(page, "index.html"));
    assert.equal(served(`/clients/${id}/sales/invoices/new/edit/index.txt?_rsc=x`), join(page, "index.txt"), "the page's data is a 404, as it was for nineteen nights");
    assert.equal(served(`/clients/${id}/no-such-screen/`), null);
    assert.equal(served("/../secret"), null);
  });
});

test("both browser scripts serve the export by that one rule", () => {
  for (const name of ["smoke-walk.mjs", "driveMoneyEditors.mjs"]) {
    assert.match(read(name), /await servedFrom\(OUT\)/, `${name} finds its files some other way`);
    assert.doesNotMatch(read(name), /"_placeholder"\)\)?;|sectionPages\.ts"\)/, `${name} has a copy of the rule`);
  }
});

test("one refusal is met and passed over: the portal asking a member of staff who they are the client of", () => {
  const said = "Failed to load resource: the server responded with a status of 403 (Forbidden) (/__api/api/portal/memberships)";
  assert.equal(isThePortalsRefusal("/portal/dashboard", said), true);
  assert.equal(isThePortalsRefusal("/clients", said), false, "the same refusal on another screen is a fault");
  assert.equal(isThePortalsRefusal("/portal/dashboard", said.replace("403", "500")), false);
  assert.equal(isThePortalsRefusal("/portal/dashboard", said.replace("memberships", "dues")), false);
});

test("the walk with real rows runs by itself, weekly, on one company in turn, and can never be a required check", () => {
  const code = readFileSync(join(WEB, "..", "..", ".github/workflows/walk-real-rows.yml"), "utf8").split("\n").filter((l) => !l.trimStart().startsWith("#")).join("\n");
  assert.match(code, /schedule:\s*\n\s*- cron: "20 22 \* \* 6"/);
  assert.doesNotMatch(code, /pull_request|^\s*push:|paths:/m, "a check that does not run on every change is pending forever once it is required");
  assert.match(code, /python3 -m scripts\.local_stack --postgrest "[^"]+" --seed --one-company --team/);
  assert.match(code, /for role in Manager Executive Reviewer; do\s+node scripts\/smoke-walk\.mjs --stack "\$\{RUNNER_TEMP\}\/stack\.json" --as "\$role" --no-axe \|\| failed=1/);
  assert.match(code, /node scripts\/smoke-walk\.mjs --stack "\$\{RUNNER_TEMP\}\/stack\.json" --shots/);
  assert.match(code, /POSTGREST_IMAGE: "postgrest\/postgrest@sha256:[0-9a-f]{64}"/, "another program could answer to the same tag tomorrow");
  assert.doesNotMatch(code, /secrets\./, "it reaches nothing live, so it is given no key");
  assert.match(code, /timeout-minutes: \d+/);
});
