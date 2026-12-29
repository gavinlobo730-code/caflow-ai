// Run: node --experimental-strip-types --test lib/access/clientRequest.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { askedFor, clientNamed, readMyClientRequests } from "./clientRequest.ts";

const row = (over: Record<string, unknown>) => ({ id: "r1", client_name: "Acme", status: "pending", asked_at: "2026-12-28T05:00:00Z", ...over });

test("each request says what became of it", () => {
  const said = (over: Record<string, unknown>) => readMyClientRequests({ requests: [row(over)] })?.[0].outcome;
  assert.equal(said({}), "Asked on 28 Dec 2026. A Partner has not decided yet.");
  assert.equal(said({ status: "rejected", decided_at: "2026-12-29T05:00:00Z", reason: "Ask Asha first" }), "Declined on 29 Dec 2026. Reason given: Ask Asha first");
  assert.equal(said({ status: "rejected", decided_at: "2026-12-29T05:00:00Z", reason: null }), "Declined on 29 Dec 2026.");
  assert.equal(said({ status: "approved", given: { ends_on: "2027-01-31", access: "read_only" } }), "Given to you until 31 Jan 2027, to view only.");
  assert.equal(said({ status: "approved", given: { ends_on: null, access: "full" } }), "Given to you.");
  assert.equal(said({ status: "cancelled" }), "Withdrawn.");
});

test("an answer that is not the list is not an empty list, and a broken row is left out", () => {
  assert.equal(readMyClientRequests(null), null);
  assert.equal(readMyClientRequests({ requests: "no" }), null);
  assert.deepEqual(readMyClientRequests({ requests: [] }), []);
  assert.equal(readMyClientRequests({ requests: [null, row({ client_name: "" }), row({})] })?.length, 1);
});

test("only an exact and single name is offered to the Partner", () => {
  const clients = [{ id: "1", client_name: "Acme  Traders" }, { id: "2", client_name: "Beta" }, { id: "3", client_name: "beta " }, { id: "4", client_name: null }];
  assert.equal(clientNamed(clients, "acme traders"), "1");
  assert.equal(clientNamed(clients, "Acme"), "", "a near name is not offered");
  assert.equal(clientNamed(clients, "Beta"), "", "two of one name are not guessed between");
  assert.equal(clientNamed(clients, "  "), "");
});

test("the boxes start from what was asked", () => {
  assert.deepEqual(askedFor({ user_name: "Ravi", client_name: "Acme", access: "read_only", until: "2027-01-31", note: "stock count" }),
    { who: "Ravi", clientName: "Acme", access: "read_only", until: "2027-01-31", note: "stock count" });
  assert.deepEqual(askedFor(undefined), { who: "The person who asked", clientName: "", access: "full", until: "", note: "" });
});
