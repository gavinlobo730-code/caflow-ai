/**
 * WHAT A SCREEN SENDS IS HELD TO WHAT ITS ROUTE TAKES (POST-A-033). Run with: node --experimental-strip-types --test scripts/a-request-is-held-to-its-routes-own-model.test.ts
 *
 * The server ignores a field its model does not have, so a box whose name had drifted was filled in, sent and lost, and the screen said "Saved". Importing a chart
 * of accounts was refused for everybody for eighteen days because the screen and the server spelled the account types differently. `satisfies Body<"…">` makes the
 * type checker compare the two; this says that every request has it, and that it names the route the request really goes to.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { addressBooks, everyBody, routeAt, SENDERS, sentIn, wrongWith } from "./requestBodies.ts";

const WEB = join(dirname(fileURLToPath(import.meta.url)), "..");
const ROUTES = ["POST /api/tasks", "PUT /api/tasks/{task_id}", "POST /api/tasks/{task_id}/close", "POST /api/kept/bill/{id}", "POST /api/kept/note/{id}"];
const judged = (source: string, file = "components/X.tsx") => sentIn(source, file, ROUTES).map(wrongWith);

test("every request with a body is held to the route it is sent to", () => {
  const all = everyBody(WEB);
  assert.ok(all.length > 650, `only ${all.length} requests were found: the finder has gone blind`);
  assert.deepEqual(all.map(wrongWith).filter(Boolean), []);
});

test("each function named as a sender still sends what it is handed", () => {
  const all = everyBody(WEB);
  for (const s of SENDERS) {
    assert.ok(all.some((b) => b.file === s.in && b.handedTo === s.name), `${s.in} has no "${s.name}" that sends a body handed to it: take it off SENDERS`);
  }
});

test("a body that is held to nothing, or to another route, is said", () => {
  assert.match(judged(`request("/api/tasks", { method: "POST", body: JSON.stringify({ title }) });`)[0] ?? "", /held to no route's model.*POST \/api\/tasks/);
  assert.match(judged(`request(\`/api/tasks/\${id}\`, { method: "PUT", body: JSON.stringify({ title } satisfies Body<"POST /api/tasks">) });`)[0] ?? "", /sent to PUT .*held to POST/);
  assert.match(judged(`request("/api/tasks/9/archive", { method: "POST", body: JSON.stringify({}) });`)[0] ?? "", /no route takes a body there/);
  assert.match(judged(`request(where, { method: "POST", body: JSON.stringify({ title } satisfies Body<"POST /api/tasks">) });`)[0] ?? "", /nothing here says that is where it goes/);
  assert.equal(judged(`request(\`/api/tasks/\${id}/close?why=\${why}\`, { method: "POST", body: JSON.stringify({ why } satisfies Body<"POST /api/tasks/{task_id}/close">) });`)[0], null);
});

test("a function that passes on the body it was handed is judged where it is called, once it is named", () => {
  assert.match(judged(`const go = (path: string, body: unknown) => request(path, { method: "POST", body: JSON.stringify(body) });`)[0] ?? "", /"go" sends what it is handed and is not in SENDERS/);
  const called = judged(`apiCall("/api/tasks", "POST", { title }, token); apiCall("/api/tasks", "POST", { title } satisfies Body<"POST /api/tasks">, token); apiCall("/api/tasks", "DELETE", undefined, token);`);
  assert.equal(called.length, 2);
  assert.match(called[0] ?? "", /held to no route's model/);
  assert.equal(called[1], null);
});

test("an address written out by name is read off the constant that holds it", () => {
  const books = addressBooks(WEB);
  assert.ok(books.LLP.partner[0].startsWith("/api/llp/"), "LLP.partner is no longer read");
  assert.ok(books.PAPER_ROUTES.papers.length >= 12, "PAPER_ROUTES[kind].papers is no longer read for each kind");
  const kept = { PAPER_ROUTES: { papers: ["/api/kept/bill/\u0000", "/api/kept/note/\u0000"] } };
  const send = (held: string) => sentIn(`request(PAPER_ROUTES[kind].papers(id), { method: "POST", body: JSON.stringify(paper satisfies Body<${held}>) });`, "lib/x.ts", ROUTES, kept).map(wrongWith)[0];
  assert.equal(send("`POST /api/kept/${Kind}/{id}`"), null);
  assert.match(send(`"POST /api/kept/bill/{id}"`) ?? "", /sent to POST \/api\/kept\/bill\/\{id\}, POST \/api\/kept\/note\/\{id\} and held to POST \/api\/kept\/bill\/\{id\}/);
});

test("an address finds its own route and no other", () => {
  assert.equal(routeAt(ROUTES, "PUT", "/api/tasks/\u0000"), "PUT /api/tasks/{task_id}");
  assert.equal(routeAt(ROUTES, "POST", "\u0000/api/tasks"), "POST /api/tasks");                       // `${BASE}/api/tasks`
  assert.equal(routeAt(ROUTES, "POST", "/api/tasks\u0000"), "POST /api/tasks");                       // `/api/tasks${query}`
  assert.equal(routeAt(ROUTES, "POST", "/api/tasks/\u0000/reopen"), null);
  assert.equal(routeAt(ROUTES, "DELETE", "/api/tasks/\u0000"), null);
});
