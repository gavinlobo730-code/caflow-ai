/**
 * AN IMPORT IS CHECKED WITH THE SERVER BEFORE IT RUNS (POST-B-300), driven in a browser against a stand-in server.
 *
 *   1. vouchers: when the preview opens the rows are sent with `dry_run`, each row says what the server would do with it, the button counts
 *      only what would be added, and Import sends the same rows without `dry_run`;
 *   2. a check that could not be made is said, "Check again" asks again, and the import is not held up by it;
 *   3. opening invoices: what the import would leave to look at (a customer whose documents would not add up) is shown before it is run.
 *
 * What a row is refused for is the server's and is tested there. No scenario has a date of its own.
 */
import assert from "node:assert/strict";
import { until } from "../kit.mjs";
import { ok } from "../stub.mjs";

export const group = "import-checked";

const VOUCHERS = /api\/accounting\/vouchers\/import$/;
const DOCUMENTS = /api\/opening-documents\/bulk$/;
const CSV = "voucher_no,date,voucher_type,debit_account,credit_account,amount\nJV-1,01-04-2026,Payment,Rent,Bank,5000\nJV-2,02-04-2026,Payment,Rnet,Bank,700\nJV-3,03-04-2026,Payment,Rent,Bank,900\n";
const VERDICTS = [
  { voucher_no: "JV-1", rows: [1], status: "would_create", problems: [], entry_date: "2026-04-01", entry_type: "Payment", total_paise: 500000, id: null },
  { voucher_no: "JV-2", rows: [2], status: "rejected", problems: ["There is no ledger called Rnet."], entry_date: "2026-04-02", entry_type: "Payment", total_paise: 70000, id: null },
  { voucher_no: "JV-3", rows: [3], status: "already_recorded", problems: [], entry_date: "2026-04-03", entry_type: "Payment", total_paise: 90000, id: "j3" },
];
const answer = (dry) => ok({ status: "draft", dry_run: dry, vouchers: 3, created: dry ? 0 : 1, would_create: dry ? 1 : 0, already_recorded: 1, rejected: 1,
  created_paise: dry ? 0 : 500000, would_create_paise: dry ? 500000 : 0, results: VERDICTS.map((v) => (dry || v.status !== "would_create" ? v : { ...v, status: "new", id: "j1" })) });

async function atThePreview(env) {
  const { page } = env;
  await page.goto(env.at("/accounting/?tab=journal"), { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Import vouchers" }).click();
  await page.getByText("One line per voucher").click();
  await page.getByText("Save as drafts for review").click();
  await page.getByRole("button", { name: "Choose the file…" }).click();
  await page.locator('input[aria-label="CSV or Excel file to import"]').setInputFiles({ name: "vouchers.csv", mimeType: "text/csv", buffer: Buffer.from(CSV) });
}

const sentTo = (stub, re) => stub.writesTo(re, "POST").map((w) => JSON.parse(w.body));

export const scenarios = [
  {
    id: "each-voucher-says-what-the-server-would-do-with-it",
    title: "Journal > Import vouchers: the preview is checked with the server, the button counts what would be added, and Import sends the rows for real",
    async run(env) {
      const { page, stub } = env;
      stub.route({ method: "POST", re: VOUCHERS, reply: (_r, body) => answer(JSON.parse(body).dry_run === true) });
      await atThePreview(env);
      const row = (n) => page.getByRole("row").filter({ has: page.getByRole("cell", { name: `JV-${n}`, exact: true }) });
      await row(2).getByText("There is no ledger called Rnet.").waitFor();
      await row(1).getByText("Will be added").waitFor();
      await row(3).getByText("Already on the books").waitFor();
      assert.deepEqual(sentTo(stub, VOUCHERS).map((b) => b.dry_run), [true]);
      await page.getByRole("button", { name: "Import 1 row", exact: true }).click();
      await page.getByText("1 new record imported").waitFor();
      const [, real] = sentTo(stub, VOUCHERS);
      assert.ok(!real.dry_run, "the import was sent as a check");
      assert.equal(real.legs.length, 6, "the server judges every row again, so every row is sent");
    },
  },
  {
    id: "a-check-that-could-not-be-made-is-said-and-does-not-hold-the-import",
    title: "the server could not be asked: said, Check again asks again, and Import is still offered",
    async run(env) {
      const { page, stub } = env;
      let down = true;
      stub.route({ method: "POST", re: VOUCHERS, status: (_r, raw) => (down && JSON.parse(raw).dry_run ? 503 : 200),
        reply: (_r, raw) => (down && JSON.parse(raw).dry_run ? { detail: "The books could not be read just now." } : answer(JSON.parse(raw).dry_run === true)) });
      await atThePreview(env);
      await page.getByText("These rows have not been checked with the server").waitFor();
      await page.getByText(/The books could not be read just now\./).waitFor();
      assert.equal(await page.getByRole("button", { name: "Import 3 rows", exact: true }).isEnabled(), true);
      down = false;
      await page.getByRole("button", { name: "Check again" }).click();
      await page.getByText("There is no ledger called Rnet.").waitFor();
      await until(async () => (await page.getByText("These rows have not been checked with the server").count()) === 0, "the notice to go once the check was made");
    },
  },
  {
    id: "opening-invoices-say-what-they-would-leave-to-look-at",
    title: "Opening balances > Import: a customer whose documents would not add up to its opening balance is named before anything is written",
    async run(env) {
      const { page, stub } = env;
      const short = "Beta Stores: the opening balance is ₹1,000.00 more than its documents, so that part will not age.";
      stub.route({ method: "GET", re: /api\/opening-documents(\?|$)/, reply: () => ok({ kind: "receivable", documents: [], reconciliation: [], unreconciled_parties: 0 }) });
      stub.route({ method: "POST", re: DOCUMENTS, reply: () => ok({ kind: "receivable", dry_run: true, received: 1, created: 0, would_create: 1, already_recorded: 0, rejected: 0,
        created_paise: 0, would_create_paise: 400000, unreconciled_parties: 1,
        rows: [{ row: 1, document_no: "OLD-7", status: "would_create", problems: [], party_name: "Beta Stores", outstanding_paise: 400000, id: null }],
        reconciliation: [{ party_id: "cu1", party_name: "Beta Stores", opening_balance_paise: 500000, documents_paise: 400000, document_count: 1, difference_paise: 100000, agrees: false, sentence: short }] }) });
      await page.goto(env.at("/accounting/?tab=opening-balances"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Import from CSV / Excel" }).first().click();
      await page.locator('input[aria-label="CSV or Excel file to import"]').setInputFiles({ name: "old.csv", mimeType: "text/csv",
        buffer: Buffer.from("party,document_no,document_date,outstanding\nBeta Stores,OLD-7,15-01-2026,4000\n") });
      await page.getByText("What it would leave to look at").waitFor();
      await page.getByText(short).waitFor();
      assert.deepEqual(sentTo(stub, DOCUMENTS).map((b) => b.dry_run), [true], "something was written before Import was pressed");
    },
  },
];
