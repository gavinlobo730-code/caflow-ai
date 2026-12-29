import { test } from "node:test";
import assert from "node:assert/strict";
import { memberWords, readTeams, stillHaveIt, whoMayBeIn, whoMayLead, type StaffPerson } from "./staffTeams.ts";

const PEOPLE: StaffPerson[] = [
  { id: "p", full_name: "Priya", role: "Partner" }, { id: "m", full_name: "Meera", role: "Manager", is_active: true }, { id: "e", full_name: " ", email: "esha@x.in", role: "Executive" },
  { id: "r", full_name: "Ravi", role: "Reviewer" }, { id: "off", full_name: "Asha", role: "Manager", is_active: false },
];

test("an answer that is not the list it should be is not an empty list", () => {
  for (const bad of [null, undefined, [], "teams", {}, { teams: null }, { teams: { id: "t" } }]) assert.equal(readTeams(bad), null);
  assert.deepEqual(readTeams({ teams: [] }), { teams: [], mayMakeTeams: false });
});

test("a team is read whole, and what it leaves out is nothing and never a guess", () => {
  const got = readTeams({ may_make_teams: true, teams: [{ id: "t", name: "Audit" }, { name: "no id" }, { id: "u", name: "Tax", more_clients: 2, may: { give: true }, members: "?", clients: null }] });
  assert.equal(got?.mayMakeTeams, true);
  assert.deepEqual(got?.teams[0], { id: "t", name: "Audit", lead: null, members: [], clients: [], more_clients: 0, may: { change: false, give: false } });
  assert.deepEqual([got?.teams.length, got?.teams[1].more_clients, got?.teams[1].may], [2, 2, { change: false, give: true }]);
});

test("the form offers a lead and members the server takes", () => {
  assert.deepEqual(whoMayLead(PEOPLE).map((p) => p.id), ["m", "p"]);
  assert.deepEqual(whoMayBeIn(PEOPLE).map((p) => p.id), ["e", "m", "r"]);
});

test("who is in a team is said by name", () => {
  const person = (name: string) => ({ id: name, name, is_active: true });
  assert.equal(memberWords([]), "Nobody is in it yet");
  assert.equal(memberWords([person("Esha")]), "Esha");
  assert.equal(memberWords(["Esha", "Meera", "Ravi"].map(person)), "Esha, Meera and Ravi");
});

test("whoever still has a client after it was taken away is named, and nobody is where nobody does", () => {
  assert.equal(stillHaveIt({ still_have_it: [], still_through_a_team: false }, "Acme", "Meera"), null);
  assert.equal(stillHaveIt(null, "Acme", "Meera"), null);
  assert.equal(stillHaveIt({ still_have_it: ["the team Audit"] }, "Acme", "Meera"), "The team Audit still has Acme, because Meera gave it to them.");
  assert.equal(stillHaveIt({ still_have_it: ["Esha", "Ravi"], still_through_a_team: true }, "Acme", "Meera"),
    "Meera still has Acme through a team. Take it from the team too if they should not have it. Esha and Ravi still have Acme, because Meera gave it to them.");
});
