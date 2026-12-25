#!/usr/bin/env node
/**
 * THE BROWSER ROBOT (POST-A-672): one night's share of the made-up company's work, done the way a person does it, by looking at the screens and clicking.
 *
 * WHY. The API robot (apps/api/scripts/robot_ca, POST-A-648) proves every night that the server does a chartered accountant's work. It never opens a screen, so a
 * button that does nothing, a form that sends the wrong thing, a figure drawn wrongly from a right answer or a page that will not load all pass it. The nightly walk opens
 * every screen but on a stand-in server, and presses nothing. This does the pressing, on the live product.
 *
 * WHAT IT DOES. The API robot leaves a share of its last day and writes it down (`--leave-for-the-screens`, apps/api/scripts/robot_ca/share.py). With that file this:
 *   1. signs in on the sign-in page, password and authenticator code both typed, choosing the authenticator app where the account has more than one;
 *   2. raises and issues the day's last invoice, and checks its total against its own arithmetic (scripts/robot/rules.mjs);
 *   3. on a Monday, passes the customer's receipt on the bank screen against the invoice the bank's narration names;
 *   4. on a month's last working day, computes the payroll and releases it;
 *   5. on the day a GST return is due, walks the approved return through the portal's sequence on the screen, and stops before the step that records it;
 *   6. opens the trial balance, the profit and loss, the balance sheet, the cash flow statement and the Schedule III statements, and checks that each foots, that the bank
 *      balance is one figure on both statements that state it, and that the totals drawn are the totals the server answered.
 *
 * WHAT IT CALLS A FINDING. A button that sends nothing or is refused, a request the server refuses, an error in the browser's console, a page that throws, and a figure that
 * is not the one worked out. Each is printed with the step it happened in, a picture is kept of every screen, and the run ends red. A step that fails does not stop the next.
 *
 * WHAT IT NEVER DOES. It touches one company, the made-up one, and refuses a share that names any other. It sends no mail, asks no AI, deletes nothing, files nothing and
 * records no filing. The sign-in it uses is the smoke check's own account, from the environment; none is written here, and none is printed.
 *
 * NOTHING IS DONE TWICE. Each step looks first, and what this robot did not do the API robot does the next night: it looks before every write, by the document's own reference.
 *
 *   node scripts/browser-robot.mjs --share share.json --site https://caflow-ai.pages.dev --pictures .smoke/robot
 *   node scripts/browser-robot.mjs --share share.json --stack stack.json          the full local copy instead (apps/api/scripts/local_stack.py, `pnpm smoke:build` first)
 *
 * SMOKE_EMAIL, SMOKE_PASSWORD and SMOKE_TOTP_SECRET are read from the environment; with `--stack` they come from its ready file.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { loadBrowserType, until } from "./drive/kit.mjs";
import { serveWithStack } from "./walkStack.mjs";
import {
  COMPANY, amount, invoiceComesTo, isExpectedRefusal, isFindingInConsole, isTheCodesAnswer, oneTimeCode, onlyTheMadeUpCompany, shown, statementsThatDoNotFoot, typed, yearOf,
} from "./robot/rules.mjs";

/** The State the company is registered in: Maharashtra. Whether an invoice bears integrated tax turns on it. */
const COMPANY_STATE = "27";
/** How long the live server may take to answer a click. Longer is a finding: a person has pressed it again by then. */
const ANSWER_MS = 60_000;

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const flag = (name) => { const i = process.argv.indexOf(`--${name}`); return i < 0 ? undefined : process.argv[i + 1]; };

class Night {
  constructor(page, base, pictures) {
    Object.assign(this, { page, base, pictures, step: "start", findings: [], taken: 0 });
    page.on("pageerror", (e) => this.found(`the page threw: ${e.message}`));
    page.on("console", (m) => { if (isFindingInConsole(m.type(), m.text())) this.found(`the browser's console says: ${m.text().slice(0, 300)}`); });
    page.on("response", (r) => {
      const at = new URL(r.url()).pathname;
      if (r.status() >= 400 && !isExpectedRefusal(this.step, r.status(), at)) this.found(`${r.request().method()} ${at} answered ${r.status()}`);
    });
  }

  found(what) {
    this.findings.push({ step: this.step, what });
    console.log(`browser robot: FOUND in "${this.step}": ${what}`);
  }

  say(what) { console.log(`browser robot: ${what}`); }

  async picture(name) {
    this.taken += 1;
    const file = path.join(this.pictures, `${String(this.taken).padStart(2, "0")}-${name}.png`);
    await this.page.screenshot({ path: file, fullPage: true }).catch((e) => this.say(`no picture of ${name}: ${e.message.split("\n")[0]}`));
  }

  /** One part of the night. A failure is a finding with a picture, and the next part still runs. */
  async part(name, work) {
    this.step = name;
    try {
      await work();
    } catch (e) {
      this.found(e.message.split("\n").slice(0, 3).join(" "));
      await this.picture(`${name.replace(/\W+/g, "-")}-failed`);
      return false;
    }
    return true;
  }

  /** Press a button that asks the server for something, and return what the server answered. Silence is the finding this exists for. */
  async press(button, method, at, what) {
    const answered = this.page.waitForResponse((r) => r.request().method() === method && at.test(new URL(r.url()).pathname), { timeout: ANSWER_MS }).catch(() => null);
    await button.click({ timeout: 15_000 });
    const answer = await answered;
    if (!answer) throw new Error(`${what}: the button was pressed and nothing was sent`);
    const body = await answer.json().catch(() => null);
    if (answer.status() >= 400 || body?.success === false) throw new Error(`${what}: refused (${answer.status()}): ${JSON.stringify(body?.detail ?? body?.error ?? "").slice(0, 300)}`);
    return body?.data;
  }

  main() { return this.page.locator("main"); }

  async open(address, sign) {
    await this.page.goto(`${this.base}${address}`, { waitUntil: "load", timeout: ANSWER_MS });
    await sign.first().waitFor({ timeout: ANSWER_MS });
  }
}

/**
 * The account may hold several authenticator apps (its owner's phones beside the robot's own key), and then the sign-in page asks which app the code is from. The key does
 * not say which one it belongs to, so each app offered is chosen in turn until one takes the code, as the API robot does (apps/api/scripts/smoke_api.py, `step_up`). Left
 * on the page's own choice, a right code was checked against somebody's phone and the first night stopped here (25 December 2026).
 */
async function signIn(night, account) {
  const { page, base } = night;
  await page.goto(`${base}/login/`, { waitUntil: "load", timeout: ANSWER_MS });
  await page.getByLabel("Email address").fill(account.email);
  await page.getByLabel("Password", { exact: true }).fill(account.password);
  await page.locator('form button[type="submit"]').click();
  const code = page.getByLabel("Authentication code");
  await code.waitFor({ timeout: ANSWER_MS });
  // The button says Verify once the page has read which apps the account has; until then there is nothing to choose from.
  const verify = page.getByRole("button", { name: "Verify", exact: true });
  await verify.waitFor({ timeout: ANSWER_MS });
  const picker = page.getByLabel("Authenticator app", { exact: true });
  const apps = await picker.count() ? await picker.locator("option").evaluateAll((options) => options.map((o) => o.value)) : [null];
  let taken = false;
  for (const app of apps) {
    if (app !== null) await picker.selectOption(app);
    // A code used in its last second is refused at the server, so one about to lapse is waited out.
    const left = 30_000 - (Date.now() % 30_000);
    if (left < 5_000) await page.waitForTimeout(left + 500);
    await code.fill(oneTimeCode(account.secret, Date.now()));
    const answered = page.waitForResponse((r) => isTheCodesAnswer(r.request().method(), new URL(r.url()).pathname), { timeout: ANSWER_MS });
    await verify.click();
    taken = (await answered).ok();
    if (taken) break;
    await verify.waitFor({ timeout: ANSWER_MS });
  }
  if (!taken) throw new Error(`no authenticator app on the account took the code (${apps.length} tried)`);
  await page.locator("aside[data-side-menu]").waitFor({ timeout: ANSWER_MS });
}

/** Open a list, type the name and take the one it finds, as a person does: a list opens on what was used lately, and offers the rest only to somebody who types. */
async function choose(page, trigger, name) {
  await trigger.click();
  await page.keyboard.type(name);
  await page.locator("[role=listbox] [role=option]", { hasText: name }).first().click();
}

/** Through the client list, by name, as a person does; and refuse to go on unless the record opened is the one the share is for. */
async function openTheCompany(night, share) {
  const { page } = night;
  await page.locator('header nav[aria-label="Firm areas"] [data-area="clients"]').click();
  await page.getByPlaceholder(/Search by name/).fill(share.company);
  await night.main().getByRole("link", { name: new RegExp(COMPANY) }).first().click({ timeout: ANSWER_MS });
  await page.waitForURL(/\/clients\/[0-9a-f-]{36}/, { timeout: ANSWER_MS });
  const id = page.url().match(/\/clients\/([0-9a-f-]{36})/)[1];
  if (id !== share.company_id) throw new Error("the company that opened is not the record the share is for, so nothing was touched");
  await page.locator("aside[data-side-menu]").getByRole("link", { name: "Sales", exact: true }).waitFor({ timeout: ANSWER_MS });
  await night.picture("the-company");
}

async function raiseTheInvoice(night, share) {
  const { page } = night;
  const { invoice } = share;
  const comesTo = invoiceComesTo(invoice.lines, COMPANY_STATE, invoice.place_of_supply);
  await page.locator("aside[data-side-menu]").getByRole("link", { name: "Sales", exact: true }).click();
  const search = night.main().getByPlaceholder(/Search/).first();
  await search.waitFor({ timeout: ANSWER_MS });
  await search.fill(invoice.invoice_no);
  await page.waitForTimeout(1_500);
  if (await night.main().getByText(invoice.invoice_no, { exact: true }).count()) {
    night.say(`${invoice.invoice_no} is already in the list, so it was not raised again`);
    return;
  }
  await night.main().getByRole("link", { name: /New invoice/i }).or(night.main().getByRole("button", { name: /New invoice/i })).first().click();
  await choose(page, page.locator('button[aria-label="Customer"]'), invoice.customer);
  await page.getByLabel(/^Invoice number/i).fill(invoice.invoice_no);
  await page.locator("#inv-date").fill(typed(invoice.invoice_date));
  await page.keyboard.press("Tab");
  await page.getByLabel("Reference", { exact: true }).fill(invoice.reference_no);
  for (const [i, line] of invoice.lines.entries()) {
    const product = page.locator(`button[aria-label="Line ${i + 1} product or service"]`);
    if (!(await product.count())) await page.getByRole("button", { name: /^Add (line|item|row)/i }).first().click();
    await choose(page, product, line.description);
    // A product with no description of its own leaves the box empty, and an invoice may not be issued with a line that says nothing (Rule 46(h)).
    await page.getByLabel(`Line ${i + 1} description`, { exact: true }).fill(line.description);
    await page.getByLabel(`Line ${i + 1} quantity`).fill(String(line.quantity));
    await page.getByLabel(`Line ${i + 1} rate`).fill((line.rate_paise / 100).toFixed(2));
  }
  const total = amount(comesTo.total);
  await night.main().getByText(total).first().waitFor({ timeout: 15_000 })
    .catch(() => { throw new Error(`the invoice should come to ${total} and the form does not show it before it is saved`); });
  await night.picture("invoice-filled");
  const issued = await night.press(page.getByRole("button", { name: "Save & Issue", exact: true }), "POST", /\/api\/sales-invoices\/[0-9a-f-]+\/issue$/, "Save & Issue");
  if ((issued?.total_paise ?? comesTo.total) !== comesTo.total) throw new Error(`the invoice was issued for ${amount(issued.total_paise)} and should come to ${total}`);
  await page.waitForTimeout(1_500);
  await night.picture("invoice-issued");
  night.say(`raised and issued ${invoice.invoice_no} for ${total}`);
}

async function passTheReceipt(night, share) {
  const { page } = night;
  const { receipt } = share;
  await page.locator("aside[data-side-menu]").getByRole("link", { name: "Bank", exact: true }).click();
  const search = night.main().getByPlaceholder(/^Search narration/);
  await search.waitFor({ timeout: ANSWER_MS });
  // By the amount and the day: the list shows who paid, and not the whole of what the bank printed.
  const row = () => night.main().getByRole("row").filter({ hasText: amount(receipt.amount_paise) }).filter({ hasText: shown(receipt.date) });
  await search.fill(receipt.invoice_no);
  await until(async () => (await row().count()) > 0 || (await night.main().getByText(/^No /).count()) > 0, "the bank list to answer the search", ANSWER_MS);
  if (!(await row().count())) {
    await night.main().getByRole("button", { name: /^Passed/ }).or(night.main().getByRole("tab", { name: /^Passed/ })).first().click();
    await row().first().waitFor({ timeout: ANSWER_MS });
    night.say(`the receipt for ${receipt.invoice_no} is already passed`);
    return;
  }
  const line = row().first();
  // The screen proposes for new lines as it opens, so a person sees the proposal arrive: the line is judged once it has one, or has had time to.
  await until(async () => /Ready|Proposed/.test(await line.innerText()), "the line's proposal", 30_000).catch(() => {});
  await night.picture("bank-line");
  // Passed from the row only where the product proposes THE invoice the bank printed. Anything else is opened and answered, as a CA would.
  if ((await line.innerText()).includes(receipt.invoice_no) && await line.getByRole("button", { name: "Pass", exact: true }).count()) {
    await night.press(line.getByRole("button", { name: "Pass", exact: true }), "POST", /\/pass$/, "Pass");
  } else {
    night.found(`the bank printed ${receipt.invoice_no} and the line was not proposed against it: ${(await line.innerText()).replace(/\s+/g, " ").slice(0, 200)}`);
    await line.click();
    const dialog = page.getByRole("dialog");
    await dialog.waitFor({ timeout: ANSWER_MS });
    await night.picture("bank-line-opened");
    await dialog.locator("li, tr, div").filter({ hasText: receipt.invoice_no }).getByRole("button", { name: /^(Link|Tie)$/ }).first().click({ timeout: ANSWER_MS });
    await night.press(dialog.getByRole("button", { name: /^Pass/ }), "POST", /\/pass$/, "Pass");
  }
  await page.waitForTimeout(1_500);
  await night.picture("bank-line-passed");
  night.say(`passed ${amount(receipt.amount_paise)} from ${receipt.customer} against ${receipt.invoice_no}`);
}

async function runThePayroll(night, share) {
  const { page } = night;
  const { month } = share.payroll;
  await page.locator("aside[data-side-menu]").getByRole("link", { name: "Payroll", exact: true }).click();
  await night.main().getByRole("tab", { name: "Register" }).or(night.main().getByRole("button", { name: "Register", exact: true })).or(night.main().getByRole("link", { name: "Register", exact: true })).first().click({ timeout: ANSWER_MS });
  const named = new Date(`${month}-01T00:00:00Z`).toLocaleString("en-IN", { month: "short", year: "numeric", timeZone: "UTC" });
  const run = night.main().locator("div.rounded-xl", { hasText: new RegExp(`${named.split(" ")[0]}\\w* ${month.slice(0, 4)}`) }).filter({ has: page.getByRole("button", { name: "View Slips" }) }).last();
  if (!(await run.count())) {
    await page.getByLabel("Month", { exact: true }).fill(month);
    await night.press(page.getByRole("button", { name: "Compute & Draft" }), "POST", /\/api\/payroll\/runs$/, "Compute & Draft");
    await run.waitFor({ timeout: ANSWER_MS });
  }
  await night.picture("payroll-draft");
  const finalise = run.getByRole("button", { name: "Finalise", exact: true });
  if (!(await finalise.count())) {
    night.say(`${month}'s payroll is already released`);
    return;
  }
  const at = /\/api\/payroll\/runs\/[0-9a-f-]+\/finalize$/;
  const answered = page.waitForResponse((r) => r.request().method() === "POST" && at.test(new URL(r.url()).pathname), { timeout: ANSWER_MS }).catch(() => null);
  await finalise.click();
  const answer = await answered;
  if (!answer) throw new Error("Finalise: the button was pressed and nothing was sent");
  const reason = page.getByLabel(/Releasing anyway\? Say why/);
  if (await reason.waitFor({ timeout: 5_000 }).then(() => true, () => false)) {
    // The product will not release a run with something it could not establish until a person says why, and this is the reason the API robot records.
    await reason.fill("The made-up company's own records are complete; the figures named here are ones the product says it cannot establish.");
    await night.press(page.getByRole("button", { name: "Finalise anyway" }), "POST", at, "Finalise anyway");
  } else if (answer.status() >= 400) {
    throw new Error(`Finalise: refused (${answer.status()})`);
  }
  await run.getByText("Finalised").first().waitFor({ timeout: ANSWER_MS });
  await night.picture("payroll-released");
  night.say(`computed and released ${month}'s payroll`);
}

async function walkTheReturnThrough(night, share) {
  const { page } = night;
  const { kind, period } = share.gst_return;
  await night.open(`/clients/${share.company_id}/compliance/gst/`, night.main());
  await night.main().getByText(kind === "gstr1" ? "GSTR-1" : "GSTR-3B", { exact: true }).first().click({ timeout: ANSWER_MS });
  const row = night.main().getByRole("row").filter({ has: page.getByRole("button", { name: "Walk through the portal (demo)" }) }).first();
  await row.waitFor({ timeout: ANSWER_MS });
  await night.press(row.getByRole("button", { name: "Walk through the portal (demo)" }), "POST", new RegExp(`/api/filing-demo/${kind}/preview$`), "Walk through the portal");
  const dialog = page.getByRole("dialog");
  await dialog.waitFor({ timeout: ANSWER_MS });
  for (let screen = 1; screen <= 25; screen += 1) {
    await night.picture(`walk-through-${screen}`);
    const record = dialog.getByRole("button", { name: /^Record/ });
    if (await record.count()) {
      // The last step records the return as filed. That is the API robot's, the next night: this one stops here and closes the dialog.
      await dialog.getByRole("button", { name: "Close", exact: true }).last().click();
      night.say(`walked ${kind.toUpperCase()} for ${period} through ${screen} screens and stopped before recording it`);
      return;
    }
    await nextScreen(night, dialog);
  }
  throw new Error("the walk-through did not reach its last screen in twenty-five");
}

/** Whatever this screen of the walk-through asks before it goes on: a declaration to tick, who signs, how; then its own forward button. */
async function nextScreen(night, dialog) {
  const { page } = night;
  const before = await dialog.innerText();
  for (const box of await dialog.getByRole("checkbox").all()) if (!(await box.isChecked())) await box.check();
  const signatory = dialog.locator("select");
  if (await signatory.count() && !(await signatory.first().inputValue())) await signatory.first().selectOption({ index: 1 });
  // Everything the screen offers but leaving it. A screen that offers nothing else is playing its steps on a timer, and goes on by itself.
  const forward = dialog.getByRole("button", { name: /^(?!Close|Back)/, disabled: false });
  if (await forward.count()) await forward.last().click();
  for (let i = 0; i < 40; i += 1) {
    if ((await dialog.innerText()) !== before) return;
    await page.waitForTimeout(500);
  }
  throw new Error("a screen of the walk-through did not go on");
}

const REPORTS = [
  { id: "pl", name: "profit-and-loss", at: /\/api\/accounting\/profit-loss$/, key: "profit", totals: ["net_profit_paise"] },
  { id: "tb", name: "trial-balance", at: /\/api\/accounting\/trial-balance$/, key: "trial", totals: ["total_debit_paise"] },
  { id: "bs", name: "balance-sheet", at: /\/api\/accounting\/balance-sheet$/, key: "sheet", totals: ["total_assets_paise"] },
  { id: "cf", name: "cash-flow", at: /\/api\/accounting\/cash-flow$/, key: "cash", totals: ["opening_cash_paise", "closing_cash_paise"] },
  { id: "schedule-iii", name: "schedule-iii", at: /\/api\/accounting\/schedule-iii$/, key: "schedule", totals: [] },
];

async function readTheStatements(night, share) {
  const { page } = night;
  const year = yearOf(share.day);
  const answers = {};
  for (const report of REPORTS) {
    let last = null;
    const hear = async (r) => { if (report.at.test(new URL(r.url()).pathname) && r.status() < 400) last = { url: new URL(r.url()), data: (await r.json().catch(() => null))?.data }; };
    page.on("response", hear);
    // The list of years: the one box on the page that offers this one, whatever the statement calls it ("Period", "As at", "Financial Year").
    const period = night.main().locator("select").filter({ has: page.locator("option", { hasText: year }) }).first();
    await night.open(`/clients/${share.company_id}/reports/?report=${report.id}`, period);
    await period.selectOption({ label: await optionFor(period, year) });
    const ends = `${Number(year.slice(0, 4)) + 1}-03-31`;
    for (let i = 0; i < 120 && !(last?.data && [...last.url.searchParams.values()].includes(ends)); i += 1) await page.waitForTimeout(500);
    page.off("response", hear);
    if (!last?.data) throw new Error(`${report.name}: the server's answer for ${year} did not come`);
    answers[report.key] = last.data;
    for (const field of report.totals) {
      const figure = amount(last.data[field]);
      await night.main().getByText(figure).first().waitFor({ timeout: 15_000 })
        .catch(() => night.found(`${report.name}: the server says ${field.replace(/_paise$/, "").replace(/_/g, " ")} is ${figure} and the screen does not show it`));
    }
    await night.picture(report.name);
  }
  for (const wrong of statementsThatDoNotFoot(answers)) night.found(wrong);
  if (!(await night.main().getByText(/Balance Sheet balances/).count())) night.found("the Schedule III statements do not say that the balance sheet balances");
  night.say(`the statements for ${year}: total assets ${amount(answers.sheet.total_assets_paise)}, closing cash ${amount(answers.cash.closing_cash_paise)}`);
}

/** The option a list has for this year, however it words it ("FY 2025-26", "2025-26"). */
async function optionFor(select, year) {
  const labels = await select.locator("option").allInnerTexts();
  const found = labels.find((l) => l.includes(year));
  if (!found) throw new Error(`the period list has no ${year}`);
  return found;
}

export async function theNight({ share, account, base, pictures, browserType }) {
  onlyTheMadeUpCompany(share);
  fs.mkdirSync(pictures, { recursive: true });
  const browser = await browserType.launch();
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: "en-IN", timezoneId: "Asia/Kolkata" });
  const night = new Night(await context.newPage(), base, pictures);
  try {
    if (await night.part("sign in", () => signIn(night, account)) && await night.part("open the company", () => openTheCompany(night, share))) {
      if (share.invoice) await night.part("raise the invoice", () => raiseTheInvoice(night, share));
      if (share.receipt) await night.part("pass the receipt", () => passTheReceipt(night, share));
      if (share.payroll) await night.part("run the payroll", () => runThePayroll(night, share));
      if (share.gst_return) await night.part("walk a return through", () => walkTheReturnThrough(night, share));
      await night.part("read the statements", () => readTheStatements(night, share));
    }
  } finally {
    await browser.close();
  }
  return night;
}

/** What the night came to, on the run's page as well as in its log. */
function report(night, share) {
  const lines = night.findings.map((f) => `- **${f.step}**: ${f.what}`);
  const said = night.findings.length
    ? `The browser robot found ${night.findings.length} thing${night.findings.length === 1 ? "" : "s"} on ${share.day}.\n\n${lines.join("\n")}`
    : `The browser robot found nothing wrong on ${share.day}: ${night.taken} screens looked at.`;
  if (process.env.GITHUB_STEP_SUMMARY) fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, `${said}\n`);
  console.log(said);
}

async function main() {
  const shareFile = flag("share");
  if (!shareFile) throw new Error("--share <file> is needed: what the API robot left (python -m scripts.robot_ca --leave-for-the-screens FILE)");
  const share = onlyTheMadeUpCompany(JSON.parse(fs.readFileSync(shareFile, "utf8")));
  const pictures = path.resolve(flag("pictures") ?? path.join(WEB, ".smoke", "robot"));
  const browserType = await loadBrowserType("chromium");
  let base = flag("site");
  let account = { email: process.env.SMOKE_EMAIL, password: process.env.SMOKE_PASSWORD, secret: process.env.SMOKE_TOTP_SECRET };
  let server;
  if (flag("stack")) {
    const stack = JSON.parse(fs.readFileSync(flag("stack"), "utf8"));
    server = await serveWithStack(path.join(WEB, "out"), stack, 4319);
    base = "http://127.0.0.1:4319";
    account = { email: stack.email, password: stack.password, secret: stack.totp_secret };
  }
  if (!base) throw new Error("--site <address> or --stack <file> is needed");
  if (!account.email || !account.password || !account.secret) throw new Error("SMOKE_EMAIL, SMOKE_PASSWORD and SMOKE_TOTP_SECRET are needed");
  const night = await theNight({ share, account, base: base.replace(/\/$/, ""), pictures, browserType });
  server?.close();
  report(night, share);
  return night.findings.length ? 1 : 0;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().then((code) => process.exit(code), (e) => { console.error(`browser robot: ${e.message}`); process.exit(2); });
}
