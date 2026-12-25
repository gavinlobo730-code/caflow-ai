/**
 * What the browser robot (../browser-robot.mjs, POST-A-672) decides without a browser: the figures it expects, the company it may touch, and which of the things a page
 * says are findings. Kept apart so `scripts/the-browser-robot-works-only-the-made-up-company.test.ts` can hold them without one.
 */
import crypto from "node:crypto";

/** The one company the robot may touch. The API robot (apps/api/scripts/robot_ca/company.py) makes it, and its test holds the two names equal. */
export const COMPANY = "Demo Fabrication Works Private Limited";

/** Refuse a share that names any other company, or none: nothing is opened before this has answered. */
export function onlyTheMadeUpCompany(share) {
  if (share?.company !== COMPANY) throw new Error(`the robot works only ${COMPANY}, and the share it was given names ${share?.company ?? "no company"}`);
  if (!/^[0-9a-f-]{36}$/.test(share.company_id ?? "")) throw new Error("the share does not say which company record it is for");
  if (!/^\d{4}-\d{2}-\d{2}$/.test(share.day ?? "")) throw new Error("the share does not say which day it is for");
  return share;
}

/** The six digits an authenticator app shows for this key at this moment (RFC 6238: SHA-1, thirty seconds). */
export function oneTimeCode(secret, atMs) {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const c of secret.toUpperCase().replace(/[^A-Z2-7]/g, "")) bits += alphabet.indexOf(c).toString(2).padStart(5, "0");
  const key = Buffer.from((bits.match(/.{8}/g) ?? []).map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(atMs / 30_000)));
  const mac = crypto.createHmac("sha1", key).update(counter).digest();
  const at = mac[19] & 15;
  return String((mac.readUInt32BE(at) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

/** Whole paise as a screen writes them: 32745 rupees is 32,745.00 and 1234567 rupees is 12,34,567.00. No sign and no currency mark. */
export function amount(paise) {
  const n = Math.abs(paise);
  const rupees = String(Math.trunc(n / 100));
  const last = rupees.slice(-3);
  const rest = rupees.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${rest ? `${rest},` : ""}${last}.${String(n % 100).padStart(2, "0")}`;
}

const halfUp = (numerator, denominator) => Math.floor((2 * numerator + denominator) / (2 * denominator));

/**
 * What an invoice of these lines comes to, worked out here and not read off the screen: whole quantities at a rate in paise, the tax on each line rounded to the paisa,
 * half of it to each of central and state tax inside the State and all of it integrated tax outside (IGST Act ss. 7 and 8; CGST Act s. 9). The company never discounts.
 */
export function invoiceComesTo(lines, companyState, placeOfSupply) {
  let taxable = 0;
  let tax = 0;
  for (const line of lines) {
    const value = line.quantity * line.rate_paise;
    const rate = Math.round(line.gst_rate_percent * 100);
    taxable += value;
    tax += companyState === placeOfSupply ? 2 * halfUp(value * rate, 20_000) : halfUp(value * rate, 10_000);
  }
  return { taxable, tax, total: taxable + tax };
}

/** 2025-12-08 as a person types it: 08/12/2025. */
export const typed = (iso) => iso.split("-").reverse().join("/");

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** 2025-12-02 as every list prints it: 02 Dec 2025. */
export const shown = (iso) => { const [y, m, d] = iso.split("-"); return `${d} ${MONTHS[Number(m) - 1]} ${y}`; };

/** The financial year a day is in, as the period list names it: 2025-26. */
export function yearOf(iso) {
  const [y, m] = iso.split("-").map(Number);
  const start = m >= 4 ? y : y - 1;
  return `${start}-${String((start + 1) % 100).padStart(2, "0")}`;
}

/** Whether a request is the sign-in service's check of an authenticator code: the answer says whether the chosen app is the one the code came from. */
export const isTheCodesAnswer = (method, pathname) => method === "POST" && /\/auth\/v1\/factors\/[^/]+\/verify$/.test(pathname);

/**
 * Whether an answer of 400 or more is one the robot expects. There are three: before the authenticator code is given the server refuses to say what the person may open; a
 * code is refused by an app it did not come from, where the account has several (that NO app took it is a finding, and the sign-in says so itself); and a payroll run with
 * a figure the product could not establish is not released until a person says why.
 */
export const isExpectedRefusal = (step, status, pathname) => (step === "sign in" && status === 403 && pathname.endsWith("/api/identity/permissions"))
  || (step === "sign in" && status === 422 && isTheCodesAnswer("POST", pathname))
  || (step === "run the payroll" && status === 409 && /\/api\/payroll\/runs\/[0-9a-f-]+\/finalize$/.test(pathname));

/** Whether a line the browser wrote to its console is a finding. A failed request is reported by its own answer, with its address, so the browser's echo of it is not. */
export const isFindingInConsole = (type, text) => type === "error" && !/^Failed to load resource/.test(text);

/** What is wrong with the five statements, from the server's own answers: each must foot, and the two that both state the bank balance must state one figure. */
export function statementsThatDoNotFoot(answers) {
  const { trial, sheet, cash } = answers;
  const wrong = [];
  if (trial && (!trial.is_balanced || trial.total_debit_paise !== trial.total_credit_paise)) {
    wrong.push(`the trial balance does not foot: debits ${amount(trial.total_debit_paise)}, credits ${amount(trial.total_credit_paise)}`);
  }
  if (sheet && (!sheet.is_balanced || sheet.total_assets_paise !== sheet.total_liabilities_equity_paise)) {
    wrong.push(`the balance sheet does not balance: assets ${amount(sheet.total_assets_paise)}, the other side ${amount(sheet.total_liabilities_equity_paise)}`);
  }
  if (cash && !cash.reconciles) wrong.push("the cash flow statement says it does not reconcile");
  if (cash && cash.opening_cash_paise + cash.net_change_paise !== cash.closing_cash_paise) {
    wrong.push(`the cash flow statement's opening cash and movement do not make its closing cash (${amount(cash.closing_cash_paise)})`);
  }
  const held = sheet ? cashOnTheSheet(sheet) : null;
  if (held !== null && cash && held !== cash.closing_cash_paise) {
    wrong.push(`the balance sheet holds ${amount(held)} in bank and cash and the cash flow statement closes at ${amount(cash.closing_cash_paise)}`);
  }
  return wrong;
}

/** The bank and cash ledgers on the balance sheet, added up, or null where the answer has no section to read. */
export function cashOnTheSheet(sheet) {
  if (!Array.isArray(sheet.assets)) return null;
  let total = 0;
  for (const section of sheet.assets) {
    for (const line of section.lines ?? []) {
      if (/bank|cash/i.test(line.account_subtype ?? line.subtype ?? "")) total += line.balance_paise ?? 0;
    }
  }
  return total;
}
