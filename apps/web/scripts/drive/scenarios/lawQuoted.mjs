/**
 * THE LAW'S OWN WORDS UNDER AN AI REPLY (POST-C-025), driven against a stand-in server.
 */
import assert from "node:assert/strict";
import { ok } from "../stub.mjs";

export const group = "law-quoted";

const LONG = "Every registered person shall, subject to such conditions and restrictions as may be prescribed, be entitled to take credit of input tax charged on any supply of goods or services. ".repeat(4);
const LAW = { note: "These are copies kept in the product, each as on its own date. They are not every law in force.", quotations: [
  { title: "Central Goods and Services Tax Act, 2017", where: "Section 16", heading: "Eligibility and conditions for taking input tax credit", dated: "as amended to 28 September 2022", note: "", text: LONG, table: false },
  { title: "Income-tax Rules, 2026", where: "Appendix I, paragraph 1", heading: "", dated: "as notified on 20 March 2026", note: "Later amendments are separate notifications.", text: "5    Computers including computer software    40", table: true }] };

const answers = (env, law) => {
  env.stub.route({ method: "GET", re: /\/api\/copilot\/conversations(\?|$)/, reply: () => ok({ conversations: [] }) });
  env.stub.route({ method: "POST", re: /\/api\/assistant$/, reply: () => ok({ answer: "Credit is allowed when you hold the invoice.", conversation_id: "conv-1", facts: [], withheld: false, law }) });
};
const ask = async ({ page, at }, question) => {
  await page.goto(at("/ai-insights/"), { waitUntil: "networkidle" });
  await page.getByLabel("Your question about this client").fill(question);
  await page.getByRole("button", { name: /send/i }).click();
  await page.getByText("Credit is allowed when you hold the invoice.").waitFor({ timeout: 15000 });
};

export const scenarios = [
  {
    id: "a-reply-carries-the-provision-its-date-and-the-whole-passage-when-asked",
    title: "A law answer shows which provision, how the copy is dated and its words, folded until asked for, a table in its own lines, and that the texts are not every law",
    async run(env) {
      answers(env, LAW);
      await ask(env, "When can input tax credit be claimed?");
      const box = env.page.locator("[data-law-quoted='2']");
      await box.getByText("Section 16, Central Goods and Services Tax Act, 2017").waitFor();
      await box.getByText(/as amended to 28 September 2022/).waitFor();
      await box.getByText("They are not every law in force.", { exact: false }).waitFor();
      const passage = box.locator("blockquote");
      const folded = (await passage.boundingBox()).height;
      await box.getByRole("button", { name: /Show the whole passage of Section 16/ }).click();
      assert.ok((await passage.boundingBox()).height > folded, "the passage did not open");
      assert.equal(await box.locator("pre").innerText(), LAW.quotations[1].text);
      await box.getByText("Later amendments are separate notifications.").waitFor();
    },
  },
  {
    id: "no-law-behind-a-reply-is-said-and-a-question-about-the-books-has-no-box",
    title: "A law answer with no stored text says so, and an answer that is not about the law shows nothing about it",
    async run(env) {
      answers(env, { quotations: [], note: "No law text kept in the product was found for this question, so nothing is quoted." });
      await ask(env, "What is the limit?");
      await env.page.locator("[data-law-quoted='0']").getByText("No law text kept in the product was found").waitFor();
      assert.equal(await env.page.getByText("The law's own words").count(), 0);
      answers(env, null);
      await ask(env, "What is the profit?");
      assert.equal(await env.page.locator("[data-law-quoted]").count(), 0);
    },
  },
];
