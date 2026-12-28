/**
 * TDS > PROPERTY, RENT AND LARGE PAYMENTS (POST-A-592).
 *
 *   1. what a CA types is what is sent, two landlords with their shares among it, and no figure of the browser's own;
 *   2. the server's refusal is said in its words and keeps what was typed;
 *   3. a statement that still asks something shows both ways with their figures and is not offered for recording as filed;
 *   4. two clicks in one tick record it filed once.
 */
import assert from "node:assert/strict";
import { sameTickDouble } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";
import { openOwnStatements } from "./dates.mjs";

export const group = "own-tax-statements";

export const scenarios = [
  {
    id: "a-rent-is-sent-as-typed",
    title: "TDS > Property, rent and large payments: a rent with two landlords goes with their shares and the client's answer, and no figure of the browser's",
    async run(env) {
      const sent = [];
      await openOwnStatements("form", { post: { reply: (_req, raw) => { sent.push(JSON.parse(raw).statement); return ok({ id: "os-2", kind: "rent", payees: [], boxes: [] }); } } })(env);
      const dialog = env.page.getByRole("dialog");
      await dialog.getByLabel("What was paid for", { exact: true }).selectOption("rent");
      await dialog.getByLabel(/over the limit in the year before/).selectOption("no");
      await dialog.locator("#own-event").fill("15/09/2026");
      await dialog.getByLabel(/^Rent of the year/).fill("14,40,000");
      await dialog.getByLabel(/^Rent of the dearest month/).fill("1,20,000");
      await dialog.getByLabel(/^Rent of the last month/).fill("1,20,000");
      await dialog.getByRole("button", { name: "Add another landlord", exact: true }).click();
      for (const [i, name, share] of [[0, "Asha Rao", "60"], [1, "Ravi Rao", "40"]]) {
        const one = dialog.getByRole("group", { name: `Landlord ${i + 1}`, exact: true });
        await one.getByLabel(/^Name/).fill(name);
        await one.getByLabel(/^PAN/).first().selectOption("missing");
        await one.getByLabel(/^Their share/).fill(share);
      }
      await dialog.getByRole("button", { name: "Save and work it out", exact: true }).click();
      await dialog.waitFor({ state: "detached" });
      assert.equal(sent.length, 1);
      assert.equal(sent[0].facts.over_the_limit, false);
      assert.equal(sent[0].facts.year_rent_paise, 144000000);
      assert.deepEqual(sent[0].payees.map((p) => [p.name, p.share_bps, p.pan_state]), [["Asha Rao", 6000, "missing"], ["Ravi Rao", 4000, "missing"]]);
      assert.equal(JSON.stringify(sent[0]).includes("tax_paise"), false, "a figure was worked out in the browser");
    },
  },
  {
    id: "a-refusal-keeps-what-was-typed",
    title: "TDS > Property, rent and large payments: the server's refusal is shown in its words and the form stays as it was",
    async run(env) {
      await openOwnStatements("form", { post: refuse("The shares of the people paid come to 50%. They have to come to 100%.", 422) })(env);
      const dialog = env.page.getByRole("dialog");
      await dialog.getByRole("button", { name: "Save and work it out", exact: true }).click();
      await dialog.getByText("The shares of the people paid come to 50%").waitFor();
      assert.equal(await dialog.getByLabel(/^Paid to them now/).inputValue(), "80,00,000");
    },
  },
  {
    id: "a-statement-that-asks-is-not-filed",
    title: "TDS > Property, rent and large payments: a higher stamp value shows both ways with their figures, and nothing offers to record it filed until one is chosen",
    async run(env) {
      const change = (row) => ({ ...row, prepared: { ...row.prepared, tax_paise: null, due_date: null, certificate: null, late: null, asks: ["Choose one of the two ways shown."],
        payees: [{ name: "Asha Rao", base_paise: null, rate_bps: 100, tax_paise: null, why: "1%", asks: [], ways: [
          { key: "at_the_last", words: "Tax this instalment on what is paid now", base_paise: 1, tax_paise: 2000000, chosen: false },
          { key: "in_proportion", words: "Tax each instalment on its share", base_paise: 1, tax_paise: 2500000, chosen: false }] }] } });
      await openOwnStatements("opened", { change })(env);
      const text = (await env.page.locator("main").innerText()).replace(/\s+/g, " ");
      assert.match(text, /Tax this instalment on what is paid now: ₹20,000/);
      assert.match(text, /Tax each instalment on its share: ₹25,000/);
      assert.match(text, /1 to answer/);
      assert.equal(await env.page.getByRole("button", { name: "The client has filed it", exact: true }).count(), 0);
    },
  },
  {
    id: "recorded-as-filed-once",
    title: "TDS > Property, rent and large payments: two clicks in one tick record the statement filed once, with what the portal gave",
    async run(env) {
      await openOwnStatements("filed")(env);
      const sent = [];
      env.stub.route({ method: "POST", re: /api\/tds\/challan-statements\/[^/]+\/os-1\/filed$/, reply: (_req, raw) => { sent.push(JSON.parse(raw)); return ok({ statement: { payees: [], boxes: [] }, calendar: { closed: true, message: "Closed." } }); } });
      await env.page.locator("#own-filed-on").fill("20/09/2026");
      await env.page.keyboard.press("Tab");
      await sameTickDouble(env.page.getByRole("dialog").getByRole("button", { name: "Record as filed", exact: true }));
      await env.page.getByRole("dialog").waitFor({ state: "detached" });
      assert.deepEqual(sent, [{ acknowledgement_no: "AK12345", filed_on: "2026-09-20", paid_on: "2026-09-20", bsr_code: null, challan_serial: null }]);
    },
  },
];
