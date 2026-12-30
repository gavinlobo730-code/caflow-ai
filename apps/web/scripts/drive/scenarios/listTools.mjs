/**
 * A LIST THAT DRAWS ITS OWN ROWS IS SEARCHED AND PUT IN ORDER (POST-A-157), in a real browser: a word finds its row, a heading orders the list and says how, a list whose search
 * matches nothing says so with the way back, and a tick for every row takes only the rows on the screen. And as any list does (POST-A-153): its headings stay in view, it is
 * taken away as a file, and its search is there when the person comes back.
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { ok } from "../stub.mjs";
import { billRow, CLIENT_ID, CLIENT_ROW, CUSTOMER } from "../fixtures.mjs";
import { expectWrites, pick, until } from "../kit.mjs";
import { RECURRING_INVOICE } from "./dates.mjs";

export const group = "list-tools";

const asset = (n, name, cost, day, over = {}) => ({
  id: `asset-${n}`, asset_code: `FA-${String(n).padStart(3, "0")}`, asset_name: name, asset_category: "Computers and data processing", location: null, custodian: null,
  purchase_date: day, purchase_cost_paise: cost, salvage_value_paise: 0, depreciation_method: "WDV", wdv_rate_percent: 63, useful_life_years: 3,
  accumulated_depreciation_paise: 0, depreciation_posted_through: null, is_disposed: false, component_of: null, ...over,
});
const ASSETS = [
  asset(1, "Reception laptop", 5500000, "2026-04-10"), asset(2, "Server", 42000000, "2026-05-02", { location: "Pune office" }), asset(3, "Printer", 1200000, "2026-06-15"),
  ...Array.from({ length: 9 }, (_, i) => asset(i + 4, `Desk ${i + 1}`, 900000 + i * 1000, "2026-07-01")),
];

/** Scrolls what the table scrolls in until its first rows have gone, and answers where its headings stand from the top of that, and where the bar over them ends. */
const scrolledTo = (table, barOver) => table.evaluate(async (t, over) => {
  let box = t.parentElement;
  while (box && !(box.scrollHeight > box.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(box).overflowY))) box = box.parentElement;
  const scrolls = box ?? document.scrollingElement, top = () => (box ? box.getBoundingClientRect().top : 0);
  scrolls.scrollTop += t.getBoundingClientRect().top - top() + 300;
  await new Promise((drawn) => { requestAnimationFrame(() => requestAnimationFrame(drawn)); });
  const head = t.tHead.getBoundingClientRect(), bar = document.querySelector(over).getBoundingClientRect();
  return { headings: Math.round(head.top - top()), bar: Math.round(bar.bottom - top()), gone: Math.round(top() - t.getBoundingClientRect().top),
    seen: t.tHead.contains(document.elementFromPoint(head.left + head.width / 2, head.top + head.height / 2)) };
}, barOver);
const invoice = (n) => ({ id: `inv-${n}`, invoice_no: `INV-${n}`, invoice_date: "2026-08-01", due_date: "2026-08-31", total_paise: 118000, outstanding_paise: 118000, status: "issued",
  is_overdue: false, days_overdue: 0, can_pay_online: false });
const late = (n) => ({ invoice_id: `late-${n}`, customer_id: "c-1", invoice_no: `INV-${n}`, invoice_date: "2026-08-01", due_date: "2026-08-31", outstanding_paise: 100000, days_late: 38,
  days_charged: 38, interest_paise: 1874, status: "overdue" });
const sale = (client, n, name) => ({ id: `${client}-${n}`, client_id: client, asset_description: name, asset_type: "property", purchase_date: "2019-04-01", sale_date: "2026-05-10",
  purchase_cost_paise: 500000000, improvement_cost_paise: 0, sale_value_paise: 900000000, indexed_cost_paise: null, gain_type: "LTCG", tax_rate_percent: 12.5,
  transferred_asset_nature: null, is_listed_security: null, fmv_31_01_2018_paise: null, created_at: "2026-10-01T00:00:00Z" });

const LONG = Array.from({ length: 60 }, (_, i) => asset(i + 1, `Desk ${i + 1}`, 900000 + i * 1000, "2026-07-01"));

export const scenarios = [
  {
    id: "the-asset-register-is-searched-and-put-in-order",
    title: "Fixed Assets > Register: a word finds an asset by its name or its place, a heading orders by cost and says so, and a search that matches nothing can be cleared",
    async run(env) {
      const { page, stub } = env;
      stub.setTable("fixed_assets", ASSETS);
      await page.goto(env.at("/fixed-assets/"), { waitUntil: "networkidle" });
      const table = page.locator("table", { has: page.getByRole("columnheader", { name: "Asset Name" }) });
      const names = () => table.locator("tbody tr td:nth-child(3)").allInnerTexts();
      const box = page.getByLabel("Search the asset register");
      await until(async () => (await names()).length === 12, "the twelve assets");
      await box.fill("pune");
      await until(async () => (await names()).join() === "Server", "the one asset in Pune");
      await page.getByText("1 of 12").waitFor();
      await box.fill("zzz");
      await page.getByText("Nothing here matches “zzz”.").waitFor();
      await page.getByRole("button", { name: "Clear the search" }).click();
      await until(async () => (await names()).length === 12, "every asset again");
      const cost = table.getByRole("columnheader", { name: "Cost" });
      assert.equal(await cost.getAttribute("aria-sort"), "none");
      await cost.getByRole("button").focus();
      await page.keyboard.press("Enter");
      await until(async () => (await cost.getAttribute("aria-sort")) === "ascending", "the heading to say how the list is ordered");
      assert.equal((await names())[0], "Desk 1");
      await cost.getByRole("button").click();
      await until(async () => (await names())[0] === "Server", "the dearest asset first");
      assert.equal(await cost.getAttribute("aria-sort"), "descending");
    },
  },
  {
    id: "a-tick-for-every-row-takes-the-rows-shown",
    title: "Sales > Recurring: with a search typed the tick at the top takes only the templates it shows, a template the search hides leaves the selection, and Pause reaches no other",
    async run(env) {
      const { page, stub } = env;
      const LIST = /api\/recurring-invoices\?/;
      const PAUSE = /api\/recurring-invoices\/[\w-]+\/pause$/;
      const templates = Array.from({ length: 11 }, (_, i) => ({ ...RECURRING_INVOICE, id: `ri-${i + 1}`, title: i < 2 ? `Rent of shop ${i + 1}` : `Bookkeeping ${i + 1}` }));
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { accounting: ["read", "write", "approve"], sales: ["read", "write"], invoice: ["read", "write", "approve"] } }) });
      stub.route({ method: "GET", re: LIST, reply: () => ok(templates) });
      stub.route({ method: "POST", re: PAUSE, reply: () => ok({}) });
      await page.goto(env.at("/sales/?tab=recurring"), { waitUntil: "networkidle" });
      const box = page.getByLabel("Search the recurring invoices");
      const everyRow = page.locator("thead input[type=checkbox]").first();
      await box.waitFor();
      await everyRow.check();
      await page.getByText("11 selected").waitFor();
      await box.fill("rent");
      await page.getByText("2 of 11").waitFor();
      await page.getByText("2 selected").waitFor();
      await page.getByRole("button", { name: /^Pause/ }).first().click();
      await expectWrites(stub, PAUSE, 2, "a pause for each template shown", "POST");
      assert.deepEqual(stub.writesTo(PAUSE, "POST").map((w) => String(w.path).match(/ri-\d+/)[0]).sort(), ["ri-1", "ri-2"]);
    },
  },
  {
    id: "the-headings-of-a-long-list-stay-in-view",
    title: "Fixed Assets > Register and Sales > Customers, sixty rows: scrolled down, the headings stand at the top of the page over the rows passing under them; in a window too narrow for the table it slides sideways as before",
    async run(env) {
      const { page, stub } = env;
      stub.setTable("fixed_assets", LONG);
      stub.setTable("customers", Array.from({ length: 60 }, (_, i) => ({ ...CUSTOMER, id: `cust-${i}`, name: `Customer ${i + 1}` })));
      const inView = async (table, what) => {
        await until(async () => (await table.locator("tbody tr").count()) >= 25, `the rows of ${what}`);
        await until(() => table.evaluate((t) => t.hasAttribute("data-headings-stay")), `${what} to fit its box`);
        const seen = await table.evaluate(async (t) => {
          // What the list really scrolls in: the page, or the panel some screens keep under their own bar.
          let page = t.parentElement;
          while (!(page.scrollHeight > page.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(page).overflowY))) page = page.parentElement;
          page.scrollTop = t.getBoundingClientRect().top - page.getBoundingClientRect().top + 400;
          await new Promise((drawn) => { requestAnimationFrame(() => requestAnimationFrame(drawn)); });
          const top = page.getBoundingClientRect().top, head = t.tHead.getBoundingClientRect();
          const over = document.elementFromPoint(head.left + head.width / 2, head.top + head.height / 2);
          return { below: Math.round(head.top - top), scrolled: Math.round(t.getBoundingClientRect().top - top), over: t.tHead.contains(over) };
        });
        assert.deepEqual({ below: seen.below, over: seen.over }, { below: 0, over: true }, `${what}: ${JSON.stringify(seen)}`);
        assert.ok(seen.scrolled < -300, `${what} did not scroll: ${JSON.stringify(seen)}`);
      };
      await page.goto(env.at("/fixed-assets/"), { waitUntil: "networkidle" });
      const register = page.locator("table", { has: page.getByRole("columnheader", { name: "Asset Name" }) });
      await inView(register, "the asset register");
      await page.setViewportSize({ width: 700, height: 800 });
      await until(() => register.evaluate((t) => !t.hasAttribute("data-headings-stay") && !t.parentElement.hasAttribute("data-headings-box")), "a table wider than its box to be left alone");
      const slid = await register.evaluate((t) => { const box = t.closest(".overflow-x-auto, .overflow-hidden, .ps-table-scroll"); box.scrollLeft = 200; return box.scrollLeft; });
      assert.ok(slid > 100, "the table cannot be slid sideways any more");
      await page.setViewportSize({ width: 1440, height: 900 });
      await until(() => register.evaluate((t) => t.hasAttribute("data-headings-stay")), "the headings to be kept again once the table fits");
      await page.goto(env.at("/sales/?tab=customers"), { waitUntil: "networkidle" });
      await inView(page.locator("table", { hasText: "Customer 1" }).first(), "the customers");
    },
  },
  {
    id: "the-headings-stop-under-a-bar-that-is-already-there",
    title: "A long bill in its drawer and a client's own invoices on the portal: scrolled down, the headings stand under the drawer's title and the portal's bar, and Close can still be pressed",
    async run(env) {
      const { page, stub } = env;
      const bill = { ...billRow("draft", "b9"), lines: Array.from({ length: 60 }, (_, i) => ({ ...billRow().lines[0], id: `bl${i}`, description: `Paper, size ${i + 1}` })) };
      stub.setTable("purchase_bills", [bill]);
      stub.route({ method: "GET", re: /purchase-bills\/b9$/, reply: () => ok(bill) });
      await page.goto(env.at("/purchases/?tab=bills"), { waitUntil: "networkidle" });
      await page.getByLabel(/Actions for bill/).first().click();
      await page.getByRole("button", { name: "View details" }).click();
      const lines = page.getByRole("dialog").locator("table", { hasText: "Paper, size 60" });
      await until(() => lines.evaluate((t) => t.hasAttribute("data-headings-stay")), "the bill's lines to fit the drawer");
      const inDrawer = await scrolledTo(lines, '[role="dialog"] > .sticky');
      assert.ok(inDrawer.gone > 200 && inDrawer.bar > 30, `the drawer did not scroll: ${JSON.stringify(inDrawer)}`);
      assert.deepEqual({ headings: inDrawer.headings, seen: inDrawer.seen }, { headings: inDrawer.bar, seen: true }, JSON.stringify(inDrawer));
      await page.getByRole("dialog").getByRole("button", { name: "Close", exact: true }).first().click();
      await page.getByRole("dialog").waitFor({ state: "detached" });

      stub.route({ method: "GET", re: /api\/portal\/memberships$/, reply: () => ok({ memberships: [{ client_id: CLIENT_ID, name: "Acme Traders" }] }) });
      stub.route({ method: "GET", re: /api\/portal\/dashboard$/, reply: () => ok({ client_id: CLIENT_ID, contact: { email: null, name: "Meena" },
        sections: [{ key: "invoices", label: "Invoices", available: true }], online_payment: null }) });
      stub.route({ method: "GET", re: /api\/portal\/self\/dues$/, reply: () => ok({ dues: [], total_outstanding_paise: 0, overdue_paise: 0, overdue_count: 0, available: true }) });
      stub.route({ method: "GET", re: /api\/portal\/self\/invoices$/, reply: () => ok({ invoices: Array.from({ length: 60 }, (_, i) => invoice(i + 1)), available: true, reason: null }) });
      await page.goto(`${env.base}/portal/dashboard/`, { waitUntil: "networkidle" });
      const own = page.locator("table", { hasText: "INV-60" });
      await until(() => own.evaluate((t) => t.hasAttribute("data-headings-stay")), "the portal's list to fit its box");
      const onPortal = await scrolledTo(own, "header");
      assert.ok(onPortal.gone > 200, `the portal did not scroll: ${JSON.stringify(onPortal)}`);
      assert.deepEqual({ headings: onPortal.headings, bar: onPortal.bar, seen: onPortal.seen }, { headings: 48, bar: 48, seen: true }, JSON.stringify(onPortal));
    },
  },
  {
    id: "a-customers-invoices-opened-in-the-list",
    title: "Sales > Overdue interest: a customer's sixty invoices opened in their row have headings that stop under the list's own, and Download gives the customers and not what was opened under one",
    async run(env) {
      const { page, stub } = env;
      const party = (n) => ({ customer_id: `c-${n}`, customer_name: `Customer ${n}`, terms_set: true, terms: { rate_bps: 1800, grace_days: 0, basis: "simple" }, overdue_outstanding_paise: 5000000,
        interest_paise: 120000, documents: n === 1 ? Array.from({ length: 60 }, (_, i) => late(i + 1)) : [] });
      stub.route({ method: "GET", re: /identity\/permissions$/, reply: () => ok({ role: "Partner", permissions: { sales: ["read", "write"], accounting: ["read", "write"] } }) });
      stub.route({ method: "GET", re: /api\/late-interest\/preview\?/, reply: () => ok({ as_of: "2026-10-08", convention: { statement: "stub", day_count: "stub", as_of: "2026-10-08" },
        statutory_reading: { section: "stub", grade: "S", text: "stub" }, caveats: [], gaps: [],
        totals: { interest_paise: 1440000, parties_with_interest: 12, parties_without_terms: 0, overdue_outstanding_paise: 60000000 }, parties: Array.from({ length: 12 }, (_, i) => party(i + 1)) }) });
      stub.route({ method: "GET", re: /api\/late-interest\/terms\?/, reply: () => ok({ customers: [] }) });
      await page.goto(env.at("/sales/?tab=interest"), { waitUntil: "networkidle" });
      await page.getByRole("button", { name: "Show the overdue invoices of Customer 1", exact: true }).click();
      const list = page.locator("table", { has: page.getByRole("columnheader", { name: "Overdue balance" }) }).first();
      const opened = list.locator("table");
      await opened.getByText("INV-60", { exact: true }).waitFor();
      await until(() => opened.evaluate((t) => t.hasAttribute("data-headings-stay") && t.parentElement.closest("table").hasAttribute("data-headings-stay")), "both tables to fit");
      const at = await scrolledTo(opened, "table[data-headings-stay] > thead");
      assert.ok(at.gone > 200, `the page did not scroll: ${JSON.stringify(at)}`);
      assert.deepEqual({ headings: at.headings, seen: at.seen }, { headings: at.bar, seen: true }, JSON.stringify(at));
      const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download", exact: true }).click()]);
      assert.equal(file.suggestedFilename(), "customers-with-overdue-invoices-2026-10-08.csv");
      const lines = readFileSync(await file.path(), "utf8").replace(/^\uFEFF/, "").split("\n");
      assert.equal(lines.length, 13, `the headings and twelve customers: ${lines.join(" / ").slice(0, 600)}`);
      assert.ok(!lines.join().includes("INV-"), "an opened customer's invoices are in the file");
    },
  },
  {
    id: "a-list-is-taken-away-as-it-stands",
    title: "Fixed Assets > Register: Download gives the rows the search left, in the order asked for, with sums a spreadsheet can add and no column of buttons",
    async run(env) {
      const { page, stub } = env;
      stub.setTable("fixed_assets", ASSETS);
      await page.goto(env.at("/fixed-assets/"), { waitUntil: "networkidle" });
      const table = page.locator("table", { has: page.getByRole("columnheader", { name: "Asset Name" }) });
      await until(async () => (await table.locator("tbody tr").count()) === 12, "the twelve assets");
      await page.getByLabel("Search the asset register").fill("desk");
      await page.getByText("9 of 12").waitFor();
      const cost = table.getByRole("columnheader", { name: "Cost" }).getByRole("button");
      await cost.click();
      await cost.click();
      await until(async () => (await table.locator("tbody tr").first().innerText()).includes("Desk 9"), "the dearest desk first");
      const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Download", exact: true }).click()]);
      assert.equal(file.suggestedFilename(), "asset-register-2026-10-08.csv");
      const lines = readFileSync(await file.path(), "utf8").replace(/^\uFEFF/, "").split("\n");
      const [head, first] = [lines[0].split(","), lines[1].split(",")];
      assert.equal(lines.length, 10, `the nine desks and the headings: ${lines.join(" / ")}`);
      assert.ok(!head.includes("") && !head.includes("Actions"), `a column without a name is in the file: ${head}`);
      assert.equal(first[head.indexOf("Asset Name")], "Desk 9");
      assert.equal(first[head.indexOf("Cost")], "9080.00", `the cost is not a number: ${lines[1]}`);
    },
  },
  {
    id: "a-search-is-there-when-a-person-comes-back-to-the-list",
    title: "Fixed Assets > Register: a search and an order are there after another screen of the client has been opened, and not on a reload",
    async run(env) {
      const { page, stub } = env;
      stub.setTable("fixed_assets", ASSETS);
      await page.goto(env.at("/fixed-assets/"), { waitUntil: "networkidle" });
      const box = page.getByLabel("Search the asset register");
      await box.fill("desk");
      await page.getByRole("columnheader", { name: "Cost" }).getByRole("button").click();
      await page.getByText("9 of 12").waitFor();
      await page.locator('a[href$="/documents/"]').first().click();
      await page.waitForURL(/\/documents\//);
      await page.goBack();
      await page.getByText("9 of 12").waitFor();
      assert.equal(await box.inputValue(), "desk");
      assert.equal(await page.getByRole("columnheader", { name: "Cost" }).getAttribute("aria-sort"), "ascending");
      await page.reload({ waitUntil: "networkidle" });
      await box.waitFor();
      assert.equal(await box.inputValue(), "");
    },
  },
  {
    id: "another-clients-list-opens-whole",
    title: "Income tax > Capital gains, the practice's own screen: what was searched for in one client's register is not typed over the next client's, and is there again for the first",
    async run(env) {
      const { page, stub } = env;
      const OTHER = { ...CLIENT_ROW, id: "client-other", client_name: "Bright Mills", legal_name: "Bright Mills" };
      stub.route({ method: "GET", re: /api\/clients$/, reply: () => ok({ clients: [CLIENT_ROW, OTHER], total: 2 }) });
      stub.route({ method: "GET", re: /api\/income-tax\/capital-gains\?/, reply: (req) => {
        const client = req.url.includes(OTHER.id) ? OTHER.id : CLIENT_ID;
        return ok(Array.from({ length: 12 }, (_, i) => sale(client, i, i < 2 ? `Flat ${i + 1}` : `Plot ${i + 1}`)));
      } });
      const box = page.getByLabel("Search the sales of this register");
      const choose = (name) => pick(page, page.locator('button[aria-label="Client"]'), name);
      const open = async () => {
        await page.goto(`${env.base}/income-tax/capital-gains/`, { waitUntil: "networkidle" });
        await page.getByRole("button", { name: "Register", exact: true }).click();
      };
      await open();
      await choose("Acme Traders");
      await box.fill("flat");
      await page.getByText("2 of 12").waitFor();
      await choose("Bright Mills");
      await until(async () => (await page.locator("table tbody tr").count()) === 12, "every sale of the second client");
      assert.equal(await box.inputValue(), "", "the second client's register opened on the first one's search");
      await choose("Acme Traders");
      await page.getByText("2 of 12").waitFor();
      assert.equal(await box.inputValue(), "flat");
    },
  },
];
