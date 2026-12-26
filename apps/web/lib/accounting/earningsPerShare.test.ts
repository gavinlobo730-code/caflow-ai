import { test } from "node:test";
import assert from "node:assert/strict";
import { factsFrom, formOf, sharesFromInput, type EquitySharesForm } from "./earningsPerShare.ts";

const typed: EquitySharesForm = {
  shares: "1,00,000", nominal: "10", preference: "0", potential: "", potentialShares: "", potentialEarnings: "", priorShares: "",
  priorPotential: "", note: "",
};

test("a number of shares is whole, grouped the usual way or not at all", () => {
  assert.equal(sharesFromInput("1,00,000"), 100000);
  assert.equal(sharesFromInput("250"), 250);
  for (const bad of ["", "1,2,5", "10.5", "-4", "ten"]) assert.equal(sharesFromInput(bad), null, bad);
});

test("what is not said about potential shares is sent as not said, never as none", () => {
  const unsaid = factsFrom(typed);
  assert.ok(unsaid.ok && unsaid.facts.has_potential_shares === null && unsaid.facts.potential_shares === null);
  const none = factsFrom({ ...typed, potential: "no", potentialShares: "500", potentialEarnings: "9" });
  assert.ok(none.ok && none.facts.has_potential_shares === false && none.facts.potential_shares === null
    && none.facts.potential_shares_earnings_paise === null, "boxes that are no longer shown are not sent");
});

test("a blank preference dividend is asked for and not read as nil", () => {
  const out = factsFrom({ ...typed, preference: "" });
  assert.ok(!out.ok && out.error.includes("or 0"));
});

test("every box that cannot be read is named in words", () => {
  for (const [change, word] of [
    [{ shares: "1.5" }, "weighted average"], [{ nominal: "" }, "nominal value"], [{ nominal: "1,2" }, "nominal value"],
    [{ preference: "x" }, "preference dividend"], [{ potential: "yes" as const }, "would add"],
    [{ potential: "yes" as const, potentialShares: "5" }, "profit after tax"], [{ priorShares: "a" }, "last year's number"],
    [{ priorPotential: "-1" }, "last year's potential"],
  ] as const) {
    const out = factsFrom({ ...typed, ...change });
    assert.ok(!out.ok && out.error.includes(word), JSON.stringify(change));
  }
});

test("what was recorded opens as it was typed and goes back unchanged", () => {
  const facts = {
    weighted_average_shares: 300000, nominal_value_paise: 1000, preference_dividend_paise: 0, has_potential_shares: true, potential_shares: 5000,
    potential_shares_earnings_paise: -12550, prior_weighted_average_shares: 300000, prior_potential_shares: 0, note: "Bonus 2:1",
  };
  const out = factsFrom(formOf(facts));
  assert.ok(out.ok);
  assert.deepEqual(out.facts, facts);
});
