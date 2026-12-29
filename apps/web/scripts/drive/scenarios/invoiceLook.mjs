/**
 * A CLIENT'S OWN INVOICES WEAR THE CLIENT'S OWN LOOK (POST-B-207), driven against a stand-in server.
 *
 *   1. what is kept is shown, the bank account is picked from the client's own, and two quick presses of Save write the whole form once;
 *   2. what the server refuses is said and the form keeps what was typed;
 *   3. a logo is sent as a file as soon as it is picked, said to be saved, and can be taken away;
 *   4. an account switched off on Banking is said, and on the practice's own books the screen points to Settings and shows no form.
 */
import assert from "node:assert/strict";
import { expectWrites, sameTickDouble, until } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";

export const group = "invoice-look";

const AT = /api\/invoice-look\?client_id=/;
const LOGO = /api\/invoice-look\/logo\?client_id=/;
const LOOK = { tagline: "Bolts since 1994", accent_colour: "#1F4E79", bank_account_id: null, upi_id: null, footer_text: null, mail_opening: null };
const ANSWER = (more = {}) => ({ look: LOOK, has_logo: false, accounts: [{ id: "acc-1", label: "HDFC Bank, account ending 5678", has_ifsc: true }], account_switched_off: false,
  fields: [{ name: "customer_name", label: "Customer's name" }], practice: null, ...more });

async function openTheLook(env, state) {
  const { page, stub } = env;
  stub.route({ method: "GET", re: AT, reply: () => ok(state.answer) });
  await page.goto(env.at("/sales/?tab=invoice-look"), { waitUntil: "networkidle" });
}

export const scenarios = [
  {
    id: "the-look-is-kept-in-one-write",
    title: "The bank account is picked from the client's own and the whole form is written once",
    async run(env) {
      const { page, stub } = env;
      const state = { answer: ANSWER() };
      stub.route({ method: "PUT", re: AT, reply: (req, body) => { state.answer = ANSWER({ look: JSON.parse(body) }); return ok(state.answer); } });
      await openTheLook(env, state);
      await until(async () => (await page.getByLabel("Line under the title").inputValue()) === "Bolts since 1994", "what is kept in its box");
      await page.getByLabel("Bank account customers pay into").selectOption("acc-1");
      await page.getByLabel("UPI ID").fill("acmetraders@okhdfcbank");
      await page.getByLabel("Colour of the title").fill("");
      await sameTickDouble(page.getByRole("button", { name: "Save", exact: true }));
      await expectWrites(stub, AT, 1, "the look", "PUT");
      assert.deepEqual(JSON.parse(stub.writesTo(AT, "PUT")[0].body), { ...LOOK, bank_account_id: "acc-1", upi_id: "acmetraders@okhdfcbank", accent_colour: null });
      await page.getByText("Saved. Used from now on").waitFor();
    },
  },
  {
    id: "a-refusal-keeps-what-was-typed",
    title: "What the server refuses is said and the box keeps what was typed",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "PUT", re: AT, ...refuse("A UPI ID is a name, an @ and the bank's handle, like acmetraders@okhdfcbank.", 422) });
      await openTheLook(env, { answer: ANSWER() });
      await page.getByLabel("UPI ID").fill("not one");
      await page.getByRole("button", { name: "Save", exact: true }).click();
      await page.getByText("A UPI ID is a name, an @ and the bank's handle").waitFor();
      assert.equal(await page.getByLabel("UPI ID").inputValue(), "not one");
    },
  },
  {
    id: "a-logo-is-sent-as-a-file-and-taken-away",
    title: "Picking a picture sends it, and Remove it takes it away",
    async run(env) {
      const { page, stub } = env;
      const state = { answer: ANSWER() };
      stub.route({ method: "POST", re: LOGO, reply: () => { state.answer = ANSWER({ has_logo: true }); return ok(state.answer); } });
      stub.route({ method: "DELETE", re: LOGO, reply: () => { state.answer = ANSWER(); return ok(state.answer); } });
      await openTheLook(env, state);
      await page.getByLabel("Logo").setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: Buffer.from("89504e470d0a1a0a", "hex") });
      await page.getByText("The logo is saved.").waitFor();
      await expectWrites(stub, LOGO, 1, "the logo", "POST");
      assert.match(stub.writesTo(LOGO, "POST")[0].body, /filename="logo\.png"/);
      await page.getByRole("button", { name: "Remove it" }).click();
      await page.getByText("The logo is removed.").waitFor();
      assert.equal(await page.getByText("A logo is saved.").count(), 0);
    },
  },
  {
    id: "an-account-switched-off-and-the-practices-own-books",
    title: "An account switched off is said, and the practice's own books point to Settings",
    async run(env) {
      const { page } = env;
      const state = { answer: ANSWER({ account_switched_off: true, accounts: [] }) };
      await openTheLook(env, state);
      await page.getByText("switched off on Banking").waitFor();
      state.answer = ANSWER({ practice: "The practice's own invoices take their look from Settings." });
      await page.reload({ waitUntil: "networkidle" });
      await page.getByText("take their look from Settings").waitFor();
      assert.equal(await page.getByRole("button", { name: "Save", exact: true }).count(), 0);
    },
  },
];
