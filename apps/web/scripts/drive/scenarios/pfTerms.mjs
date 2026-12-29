/**
 * THE FURTHER TERMS OF A JOINT OPTION FOR PROVIDENT FUND (POST-B-161), driven against a stand-in server: they are read, an amount grouped the way amounts are written is sent as the paise
 * it names, one that cannot be read sends nothing, and an employee with no option is told so.
 */
import assert from "node:assert/strict";
import { expectWrites, sameTickDouble } from "../kit.mjs";
import { ok } from "../stub.mjs";
import { openEmployeeDrawer } from "./dates.mjs";

export const group = "pf-terms";

const AT = /api\/payroll\/pf-terms/;
const held = (over = {}) => ({ agreed_wage_paise: null, higher_pension_from: null, higher_pension_reference: null, has_the_option: true,
  notes: { agreed: "Leave this blank where the option is on the whole wage.", pension: "Only where EPFO has accepted it.", paper: "Keep the signed option." }, ...over });

export const scenarios = [
  {
    id: "the-agreed-wage-and-the-pension-are-sent-once-as-typed",
    title: "An amount that cannot be read sends nothing; 40,000 with the month and EPFO's reference is sent once",
    async run(env) {
      const { page, stub } = env;
      let now = held();
      stub.route({ method: "GET", re: AT, reply: () => ok(now) });
      stub.route({ method: "PUT", re: AT, reply: (req, body) => { const b = JSON.parse(body); now = held({ ...b }); return ok(now); } });
      await openEmployeeDrawer("PF on higher wages")(env);
      const box = page.getByLabel("Wage the option states, a month (₹)");
      const save = page.getByRole("button", { name: "Save", exact: true });
      assert.equal(await save.isDisabled(), true);
      await box.fill("40,00");
      await save.click();
      await page.getByText("The agreed wage is not readable").waitFor();
      await expectWrites(stub, AT, 0, "nothing for a wage that cannot be read", "PUT");
      await box.fill("40,000");
      await page.getByLabel("Pension on higher wages from").fill("2026-10");
      await page.getByLabel("EPFO's reference for it").fill("PRN/1");
      await sameTickDouble(save);
      await page.getByText("Saved. A draft payroll takes it in").waitFor();
      await expectWrites(stub, AT, 1, "one save of the terms", "PUT");
      const sent = JSON.parse(stub.writesTo(AT, "PUT")[0].body);
      assert.deepEqual([sent.agreed_wage_paise, sent.higher_pension_from, sent.higher_pension_reference], [40_000_00, "2026-10", "PRN/1"]);
    },
  },
  {
    id: "an-employee-with-no-option-is-told-where-to-record-it",
    title: "Without a joint option the section says provident fund is on the ceiling and where the option is recorded",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: AT, reply: () => ok(held({ has_the_option: false })) });
      await openEmployeeDrawer("PF on higher wages")(env);
      await page.getByText("This employee has no joint option on record").waitFor();
    },
  },
];
