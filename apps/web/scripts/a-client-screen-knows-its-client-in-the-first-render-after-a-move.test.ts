// A CLIENT SCREEN KNOWS ITS CLIENT IN THE FIRST RENDER AFTER A MOVE, AND THE CLIENT'S AI ASKS NOTHING ABOUT AN UNKNOWN ONE.
//
// WHAT WAS WRONG (12-12-2026, IST). Three alerts at 13:36: the client's AI asked the server for its chats, the profit and
// the balance sheet of client "" (SQLSTATE 22P02), the moment the owner pressed the general AI's "Ask inside" button. The
// provider learned the client id from the browser's address in an effect, one render after the screen it serves, so on a
// move inside the app from a page outside any client (the general AI, the client list, the home page) the first render of
// the client screen saw "" with the verdict "off-route", which the gate renders. About seventy parts of client screens send
// the id without checking it themselves; a move from client A to client B drew one render with A's id and A's row.
//
// THE FIX. The router's pathname is the address being drawn on such a move, so it answers first whenever it names a real
// client (`clientIdFromRouter`); on the first paint of a page the rewrite serves it can hold the build placeholder, and then
// the browser's address read is kept, exactly as before. The row and the verdict are shown only for the id they were
// looked up for; a render that sees a new id first shows that id's starting state (`startingResolution`). And the client's
// AI checks the id itself, as most client screens do, so it never relies on the provider alone.
//
// Behaviour of the two pure functions is asserted; the provider and the chat are asserted by their source, because the
// rule is about the order of a render, which no unit test of the module can see. The reproduction is in the PR: the
// photo harness went from the general AI through the button and recorded every request carrying an empty client id.
//
// Run with: node --experimental-strip-types --test scripts/a-client-screen-knows-its-client-in-the-first-render-after-a-move.test.ts
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { stripComments } from "./stripComments.ts";
import { FIRM_PAGES_UNDER_CLIENTS, PLACEHOLDER_CLIENT_ID, clientIdFromRouter, startingResolution } from "../lib/workspace/clientGate.ts";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel: string) => stripComments(fs.readFileSync(path.join(WEB, rel), "utf8"));
const ID = "00000000-0000-4000-8000-0000000000c1";

test("the router's address names the client being drawn, and a placeholder or an unknown address defers to the browser's", () => {
  assert.equal(clientIdFromRouter(`/clients/${ID}/ai-insights/`), ID);
  assert.equal(clientIdFromRouter(`/clients/${ID}`), ID);
  assert.equal(clientIdFromRouter(`/clients/${PLACEHOLDER_CLIENT_ID}/ai-insights/`), null, "the build placeholder is not a client");
  assert.equal(clientIdFromRouter(null), null);
  assert.equal(clientIdFromRouter(undefined), null);
  assert.equal(clientIdFromRouter("/clients/%E0%A4%A/x"), null, "an address that cannot be decoded is not guessed at");
  assert.equal(clientIdFromRouter("/copilot/"), "", "a page outside any client names none");
  assert.equal(clientIdFromRouter("/clients"), "");
  assert.equal(clientIdFromRouter("/clients/"), "");
});

test("the firm's own pages under /clients name no client, and the list is the folders", () => {
  const folders = fs.readdirSync(path.join(WEB, "app/clients"), { withFileTypes: true }).filter((e) => e.isDirectory() && e.name !== "[id]").map((e) => e.name).sort();
  assert.deepEqual([...FIRM_PAGES_UNDER_CLIENTS].sort(), folders);
  for (const name of folders) assert.equal(clientIdFromRouter(`/clients/${name}/`), "", `${name} was looked up as a client, and the refusal logged, on every visit`);
});

test("an id starts as the provider's effect starts it: none is off-route, the placeholder unnamed, a real one resolving", () => {
  assert.equal(startingResolution(""), "off-route");
  assert.equal(startingResolution(PLACEHOLDER_CLIENT_ID), "unnamed");
  assert.equal(startingResolution(ID), "resolving");
});

test("the provider takes the router's answer first and shows a row and a verdict only for the id they belong to", () => {
  const src = read("lib/workspace/ClientNavContext.tsx");
  assert.match(src, /const clientId = clientIdFromRouter\(pathname\) \?\? \w+;/,
    "the id the provider serves must be the router's when it names a client, the browser's address read otherwise");
  assert.doesNotMatch(src, /const \[clientId, setClientId\] = useState/,
    "the id must not be state set in an effect: that is the render-late answer this replaced");
  assert.match(src, /setResolvedFor\(clientId\)/, "the lookup must record which id its row and verdict are for");
  assert.match(src, /resolution: shownResolution/, "the value served must carry the verdict for the id being drawn");
  assert.match(src, /client: shownClient/, "the value served must not carry another client's row");
  assert.match(src, /startingResolution\(clientId\)/);
});

test("the client's AI asks the server nothing until it knows its client", () => {
  const src = read("components/ai/ClientAiChat.tsx");
  assert.match(src, /const known = !!clientId && clientId !== PLACEHOLDER_CLIENT_ID;/);
  const loadList = src.slice(src.indexOf("const loadList"), src.indexOf("const loadList") + 400);
  assert.match(loadList, /if \(!known\) return;/, "the chat list must not be asked for an unknown client");
  const figures = src.slice(src.indexOf("api.accounting.profitLoss") - 300, src.indexOf("api.accounting.profitLoss"));
  // Nor before the person's access is known, nor for somebody it does not give the books (POST-A-447).
  assert.match(figures, /if \(!known \|\| !resolved \|\| booksWithheld\) return;/, "the figures beside the chat must not be asked for an unknown client");
  const send = src.slice(src.indexOf("const send = async"), src.indexOf("const send = async") + 200);
  assert.match(send, /!known\) return;/, "a question must not be sent for an unknown client");
  assert.match(src, /forClient\.current !== asked/, "a list answered for a client the page has left must be dropped");
});
