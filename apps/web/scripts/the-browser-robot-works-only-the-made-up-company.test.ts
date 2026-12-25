/**
 * THE BROWSER ROBOT TOUCHES ONE COMPANY, AND KNOWS A FAULT FROM AN ANSWER (POST-A-672).
 *
 * It signs in to the live product as a real member and writes, so what it may do is held here, without a browser: the one company it may open, what it never presses, the
 * figures it works out for itself, and which refusals are the product asking a question. That its company is the API robot's is held from the other side
 * (apps/api/tests/test_the_robot_ca_leaves_a_share_of_its_last_day_for_the_browser_robot.py).
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import * as rules from "./robot/rules.mjs";

const SOURCE = readFileSync(join(import.meta.dirname, "browser-robot.mjs"), "utf8");
const CODE = SOURCE.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
const SHARE = { company: rules.COMPANY, company_id: "685268cb-9df4-4380-a06d-1b75241e98ca", day: "2025-12-08" };

test("a share for any other company, or for none, is refused before a page is opened", () => {
  assert.equal(rules.onlyTheMadeUpCompany(SHARE), SHARE);
  for (const wrong of [undefined, {}, { ...SHARE, company: "Anand Textiles" }, { ...SHARE, company: "Demo Fabrication Works" }]) {
    assert.throws(() => rules.onlyTheMadeUpCompany(wrong), /works only Demo Fabrication Works Private Limited/);
  }
  assert.throws(() => rules.onlyTheMadeUpCompany({ ...SHARE, company_id: "1" }), /which company record/);
  assert.throws(() => rules.onlyTheMadeUpCompany({ ...SHARE, day: "8 December" }), /which day/);
  const night = CODE.slice(CODE.indexOf("export async function theNight("));
  assert.ok(night.indexOf("onlyTheMadeUpCompany(share)") > 0 && night.indexOf("onlyTheMadeUpCompany(share)") < night.indexOf("launch("), "the browser is opened before the share is read");
  assert.match(CODE, /if \(id !== share\.company_id\) throw/, "a company of the same name on another record would be worked");
});

test("it presses nothing that sends mail, asks the AI, deletes, reverses or records a filing", () => {
  const pressed = [...CODE.matchAll(/name: (?:"([^"]+)"|(\/(?:[^/\\]|\\.)+\/i?))/g)].map((m) => m[1] ?? m[2]);
  assert.ok(pressed.length > 15, "the scan has gone blind");
  for (const name of pressed) assert.doesNotMatch(name, /send|mail|share|delete|remove|reverse|undo|mark as filed|suggest|assistant/i, `the robot presses ${name}`);
  // The walk-through's last step is looked for so that it can be left alone.
  assert.match(CODE, /if \(await record\.count\(\)\) \{[\s\S]{0,300}?name: "Close"/);
  assert.doesNotMatch(CODE, /record\.click|record\.first\(\)\.click/);
});

test("no login is written down", () => {
  for (const name of ["SMOKE_EMAIL", "SMOKE_PASSWORD", "SMOKE_TOTP_SECRET"]) assert.ok(CODE.includes(`process.env.${name}`));
  assert.doesNotMatch(SOURCE, /[\w.]+@[\w-]+\.\w+/, "an address is written in the robot");
});

test("the six digits are the ones an authenticator app shows (RFC 6238, its own SHA-1 test values)", () => {
  // The RFC's secret is the ASCII text 12345678901234567890, which is this in base 32; its answers are eight digits, and an app shows the last six.
  const secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ";
  for (const [seconds, eight] of [[59, "94287082"], [1111111109, "07081804"], [1234567890, "89005924"], [20000000000, "65353130"]] as const) {
    assert.equal(rules.oneTimeCode(secret, seconds * 1000), eight.slice(2));
  }
});

test("what an invoice comes to is worked out here: half the tax to each side inside the State, all of it outside", () => {
  const lines = [{ quantity: 50, rate_paise: 9500, gst_rate_percent: 18 }, { quantity: 2, rate_paise: 1150000, gst_rate_percent: 18 }];
  assert.deepEqual(rules.invoiceComesTo(lines, "27", "24"), { taxable: 2775000, tax: 499500, total: 3274500 });
  assert.deepEqual(rules.invoiceComesTo(lines, "27", "27"), { taxable: 2775000, tax: 499500, total: 3274500 });
  // A line whose tax does not halve evenly: 1.05 rupees at 5% is 5.25 paise, 5 outside; inside, 2.625 is 3 on each side, which is 6.
  const odd = [{ quantity: 1, rate_paise: 105, gst_rate_percent: 5 }];
  assert.equal(rules.invoiceComesTo(odd, "27", "24").tax, 5);
  assert.equal(rules.invoiceComesTo(odd, "27", "27").tax, 6);
});

test("figures and days are written as the screens write them", () => {
  assert.equal(rules.amount(3274500), "32,745.00");
  assert.equal(rules.amount(1234567890), "1,23,45,678.90");
  assert.equal(rules.amount(5), "0.05");
  assert.equal(rules.typed("2025-12-08"), "08/12/2025");
  assert.equal(rules.shown("2025-12-02"), "02 Dec 2025");
  assert.equal(rules.yearOf("2026-03-31"), "2025-26");
  assert.equal(rules.yearOf("2026-04-01"), "2026-27");
});

test("where the account has several authenticator apps, each is tried until one takes the code, and none taking it stops the night", () => {
  // The night of 25 December 2026: the account held three, the page asked which, and the page's own choice was left standing, so a right code was refused.
  const signIn = CODE.slice(CODE.indexOf("async function signIn("), CODE.indexOf("async function choose("));
  assert.match(signIn, /getByLabel\("Authenticator app"/);
  assert.match(signIn, /for \(const app of apps\)[\s\S]*selectOption\(app\)[\s\S]*oneTimeCode\([\s\S]*if \(taken\) break;/);
  assert.match(signIn, /if \(!taken\) throw/);
  // The label it looks for is the one the sign-in page gives the choice.
  const page = readFileSync(join(import.meta.dirname, "..", "app", "login", "page.tsx"), "utf8");
  assert.match(page, /<label htmlFor="login-mfa-app"[^>]*>Authenticator app<\/label>/);
  assert.equal(rules.isTheCodesAnswer("POST", "/auth/v1/factors/d67f6b49-89ec-4a01-9ab1-a521cdfd4ab3/verify"), true);
  assert.equal(rules.isTheCodesAnswer("POST", "/auth/v1/factors/d67f6b49-89ec-4a01-9ab1-a521cdfd4ab3/challenge"), false);
});

test("three refusals are expected, and every other one is a finding", () => {
  const release = "/api/payroll/runs/920c76e1-5c17-4b0c-b6aa-b2158eae61a2/finalize";
  assert.equal(rules.isExpectedRefusal("sign in", 403, "/__api/api/identity/permissions"), true);
  assert.equal(rules.isExpectedRefusal("run the payroll", 409, release), true);
  assert.equal(rules.isExpectedRefusal("sign in", 422, "/auth/v1/factors/d67f6b49-89ec-4a01-9ab1-a521cdfd4ab3/verify"), true);
  assert.equal(rules.isExpectedRefusal("sign in", 429, "/auth/v1/factors/d67f6b49-89ec-4a01-9ab1-a521cdfd4ab3/verify"), false);
  assert.equal(rules.isExpectedRefusal("read the statements", 422, "/auth/v1/factors/d67f6b49-89ec-4a01-9ab1-a521cdfd4ab3/verify"), false);
  assert.equal(rules.isExpectedRefusal("read the statements", 403, "/api/identity/permissions"), false);
  assert.equal(rules.isExpectedRefusal("run the payroll", 500, release), false);
  assert.equal(rules.isExpectedRefusal("raise the invoice", 409, "/api/sales-invoices"), false);
  assert.equal(rules.isFindingInConsole("error", "Failed to load resource: the server responded with a status of 409"), false);
  assert.equal(rules.isFindingInConsole("error", "TypeError: x is undefined"), true);
  assert.equal(rules.isFindingInConsole("warning", "TypeError"), false);
});

test("the statements must foot, and must agree about the bank", () => {
  const good = {
    trial: { is_balanced: true, total_debit_paise: 900, total_credit_paise: 900 },
    sheet: { is_balanced: true, total_assets_paise: 500, total_liabilities_equity_paise: 500, assets: [{ lines: [{ account_subtype: "Bank", balance_paise: 300 }, { account_subtype: "Inventory", balance_paise: 200 }] }] },
    cash: { reconciles: true, opening_cash_paise: 100, net_change_paise: 200, closing_cash_paise: 300 },
  };
  assert.deepEqual(rules.statementsThatDoNotFoot(good), []);
  assert.match(rules.statementsThatDoNotFoot({ ...good, trial: { ...good.trial, total_credit_paise: 899 } })[0], /trial balance does not foot/);
  assert.match(rules.statementsThatDoNotFoot({ ...good, sheet: { ...good.sheet, total_assets_paise: 501 } })[0], /does not balance/);
  assert.match(rules.statementsThatDoNotFoot({ ...good, cash: { ...good.cash, reconciles: false } })[0], /does not reconcile/);
  assert.match(rules.statementsThatDoNotFoot({ ...good, cash: { ...good.cash, net_change_paise: 199 } })[0], /do not make its closing cash/);
  assert.match(rules.statementsThatDoNotFoot({ ...good, cash: { reconciles: true, opening_cash_paise: 0, net_change_paise: 1, closing_cash_paise: 1 } })[0], /holds 3\.00/);
});
