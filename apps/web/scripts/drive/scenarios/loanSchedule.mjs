/**
 * A LOAN'S REPAYMENT SCHEDULE (POST-B-240), driven against a stand-in server.
 *
 *   1. worked out: the two ledgers and what is typed go as they were typed, and the parts shown are the server's;
 *   2. the lender's own: a file with one month that cannot be read is refused whole, and a good one is sent as amounts and days;
 *   3. inside a client the year end sets the ledger beside the schedule and says the difference, and a loan with no schedule is named.
 */
import assert from "node:assert/strict";
import { CLIENT_ID, CLIENT_ROW } from "../fixtures.mjs";
import { expectWrites, pick } from "../kit.mjs";
import { ok, refuse } from "../stub.mjs";

export const group = "loan-schedule";

const LOAN = { id: "loan-1", client_id: CLIENT_ID, loan_type: "term_loan", lender_name: "Sahyadri Bank", account_number: "TL-9", principal_paise: 100000000, outstanding_paise: 30000000,
  owed_by_schedule_paise: 27100000, interest_rate_percent: 12, emi_paise: 3200000, disbursement_date: "2025-04-01", maturity_date: null, status: "active", notes: null,
  created_at: "2026-04-02T00:00:00Z", clients: { name: CLIENT_ROW.client_name } };
const LEDGERS = { loan: [{ id: "l-owed", account_code: "2201", account_name: "Long Term Loan" }], interest: [{ id: "l-int", account_code: "5014", account_name: "Interest on Loans" }] };
const NONE = { id: "loan-1", client_id: CLIENT_ID, schedule: null, instalments: [], said: [], ledgers: LEDGERS };
const kept = (source, said = []) => ({ ...NONE, said, schedule: { source, source_words: source === "worked_out" ? "Worked out here" : "The lender's own schedule", note: null, principal_account_id: "l-owed",
  principal_account_name: "Long Term Loan", interest_account_id: "l-int", interest_account_name: "Interest on Loans", lender_is_a_bank: false, annual_rate_bps: 1200, file_name: null, made_on: "2026-10-08" },
  instalments: [{ id: "i1", instalment_no: 1, due_on: "2026-11-05", instalment_paise: 3200000, principal_paise: 2900000, interest_paise: 300000, balance_paise: 27100000, paid_on: null }] });
const SCHEDULE = /\/api\/accounting\/loans\/loan-1\/schedule$/;

export async function openIt(env, answer = { reply: () => ok(kept("worked_out")) }) {
  const { page, stub } = env;
  stub.setTable("clients", [CLIENT_ROW]);
  stub.route({ method: "GET", re: /\/api\/accounting\/loans$/, reply: () => ok({ loans: [LOAN] }) });
  stub.route({ method: "GET", re: /\/api\/accounting\/fixed-deposits$/, reply: () => ok({ deposits: [] }) });
  stub.route({ method: "GET", re: SCHEDULE, reply: () => ok(NONE) });
  stub.route({ method: "PUT", re: SCHEDULE, ...answer });
  await page.goto(`${env.base}/accounting/loans/`, { waitUntil: "networkidle" });
  await page.getByText("₹2,71,000.00 by its schedule").waitFor();
  await page.getByRole("button", { name: "Repayment schedule of Sahyadri Bank" }).click();
  const box = page.getByRole("dialog", { name: "Repayment schedule: Sahyadri Bank" });
  await pick(page, box.getByRole("button", { name: "Ledger the loan is on" }), "Long Term Loan");
  await pick(page, box.getByRole("button", { name: "Ledger its interest goes to" }), "Interest on Loans");
  return box;
}

const sent = (stub) => JSON.parse(stub.writesTo(SCHEDULE, "PUT").at(-1).body);
const FILE = (rows) => ({ name: "schedule.csv", mimeType: "text/csv", buffer: Buffer.from(`instalment_no,due_date,instalment,principal,interest,balance\n${rows.join("\n")}\n`) });

export const scenarios = [
  {
    id: "worked-out-from-what-is-typed",
    title: "A loan's schedule worked out: the ledgers, the lender's kind and the typed terms are sent, and the parts shown are the server's",
    async run(env) {
      const { page, stub } = env;
      const box = await openIt(env, { reply: () => ok(kept("worked_out")) });
      await box.getByLabel("Is the lender a bank?").selectOption("other");
      const work = box.getByRole("button", { name: "Work it out and keep it" });
      await work.click();
      await box.getByText("Enter the day the next instalment is due.").waitFor();
      await box.getByLabel("Next instalment due").fill("05/11/2026");
      await box.getByLabel("Next instalment due").blur();
      await work.click();
      await expectWrites(stub, SCHEDULE, 1, "the schedule", "PUT");
      assert.deepEqual(sent(stub), { principal_account_id: "l-owed", interest_account_id: "l-int", lender_is_a_bank: false, source: "worked_out", balance_paise: 30000000, annual_rate_bps: 1200,
        first_due_on: "2026-11-05", instalment_paise: 3200000, months: null });
      await box.getByRole("cell", { name: "₹29,000.00" }).waitFor();
      await page.getByRole("button", { name: "Change" }).waitFor();
    },
  },
  {
    id: "a-file-with-a-month-that-cannot-be-read-is-refused-whole",
    title: "The lender's own schedule: one unreadable row keeps nothing, a good file is sent as amounts and days, and what differs from the books is said",
    async run(env) {
      const { page, stub } = env;
      const box = await openIt(env, { reply: () => ok(kept("lenders_own", ["The instalment due 5 October 2026 is in the books as it was."])) });
      await box.getByRole("button", { name: "Upload the schedule…" }).click();
      const upload = page.getByRole("dialog", { name: "The schedule from Sahyadri Bank" });
      await upload.locator('input[type="file"]').setInputFiles(FILE(["1,05/11/2026,32000,29000,3k,271000", "2,05/12/2026,32000,29290,2710,241710"]));
      await upload.getByText(/nothing is kept until every row can be read/).waitFor();
      assert.equal(await upload.getByRole("button", { name: /^Import/ }).count(), 0, "a schedule with an unreadable month can be imported");
      await upload.getByRole("button", { name: /Upload a different file/ }).click();
      await upload.locator('input[type="file"]').setInputFiles(FILE(['1,05/11/2026,"32,000",29000,3000,"2,71,000"', "2,05/12/2026,32000,29290,2710,241710"]));
      await upload.getByRole("button", { name: "Import 2 rows" }).click();
      await expectWrites(stub, SCHEDULE, 1, "the lender's schedule", "PUT");
      const body = sent(stub);
      assert.equal(body.source, "lenders_own");
      assert.deepEqual(body.rows[0], { instalment_no: 1, due_on: "2026-11-05", instalment_paise: 3200000, principal_paise: 2900000, interest_paise: 300000, balance_paise: 27100000 });
      await upload.getByText("The instalment due 5 October 2026 is in the books as it was.").first().waitFor();
    },
  },
  {
    id: "a-refusal-keeps-what-was-typed",
    title: "A schedule the server refuses: its sentence is shown and nothing typed is lost",
    async run(env) {
      const box = await openIt(env, { ...refuse("Long Term Loan is archived, so the loan cannot go to it.", 422) });
      await box.getByLabel("Next instalment due").fill("05/11/2026");
      await box.getByLabel("Next instalment due").blur();
      await box.getByRole("button", { name: "Work it out and keep it" }).click();
      await box.getByText("Long Term Loan is archived, so the loan cannot go to it.").waitFor();
      assert.equal(await box.getByLabel("Next instalment due").inputValue(), "05/11/2026");
    },
  },
  {
    id: "the-year-end-says-where-the-books-differ",
    title: "Inside a client: the year end shows what each loan owes, what is due within twelve months, the books' difference and the loan with no schedule",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "GET", re: /\/api\/accounting\/loans$/, reply: () => ok({ loans: [LOAN] }) });
      stub.route({ method: "GET", re: /\/api\/accounting\/fixed-deposits$/, reply: () => ok({ deposits: [] }) });
      stub.route({ method: "GET", re: /\/api\/accounting\/loans\/year-end\?/, reply: () => ok({ financial_year: "2026-27", as_at: "2027-03-31",
        loans: [{ loan_id: "loan-1", lender_name: "Sahyadri Bank", source_words: "Worked out here", balance_paise: 15000000, due_within_twelve_months_paise: 12000000, due_later_paise: 3000000,
          interest_in_the_year_paise: 2500000, interest_not_yet_due_paise: 130000, interest_not_yet_due_days: 26 }],
        ledgers: [{ account_id: "l-owed", account_name: "Long Term Loan", lenders: ["Sahyadri Bank"], schedules_paise: 15000000, books_paise: 16000000, difference_paise: 1000000 }],
        without_a_schedule: ["Deccan Finance"], notes: ["Schedule III asks for it separately."] }) });
      await page.goto(env.at("/accounting?tab=loans"), { waitUntil: "networkidle" });
      const panel = page.locator("section", { hasText: "Loans at the year end" });
      await panel.getByText("₹1,20,000.00").waitFor();
      await panel.getByText(/₹1,60,000.00 in the books, ₹1,50,000.00 by the schedule of Sahyadri Bank, a difference of ₹10,000.00/).waitFor();
      await panel.getByText(/No schedule is recorded for Deccan Finance/).waitFor();
      await panel.getByText("26 days").waitFor();
    },
  },
];
