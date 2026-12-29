// A client's loans and fixed deposits from a file (POST-B-213). Run with: node --experimental-strip-types --test lib/imports/loansAndDeposits.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { buildDeposits, buildLoans, depositColumns, loanColumns } from "./loansAndDeposits.ts";

const CLIENTS = [{ id: "c1", name: "Sharma Traders" }, { id: "c2", name: "Mehta & Co" }, { id: "c3", name: "Twin" }, { id: "c4", name: "twin" }];
const loan = (over: Record<string, string> = {}) => ({ client: "Sharma Traders", lender: "Canara Bank", loan_type: "Term Loan", account_number: "TL-1", principal: "12,50,000", outstanding: "9,00,000", interest_rate: "10.5",
  emi: "", disbursed_on: "2025-04-01", matures_on: "", notes: "", ...over });
const deposit = (over: Record<string, string> = {}) => ({ client: "Sharma Traders", bank: "Canara Bank", fd_number: "FD-1", principal: "1,00,000", interest_rate: "7.1", start_date: "2026-01-01", maturity_date: "2027-01-01",
  maturity_amount: "", interest_paid: "", added_every: "", days_left: "", tds: "", notes: "", ...over });

test("a loan is read whole, a blank EMI and end are blank, and the grouped sum is the sum", () => {
  const { records, errors } = buildLoans([loan()], CLIENTS);
  assert.deepEqual(errors, []);
  assert.deepEqual(records[0], { row: 1, body: { client_id: "c1", loan_type: "term_loan", lender_name: "Canara Bank", account_number: "TL-1", principal_paise: 125_000_000, outstanding_paise: 90_000_000,
    interest_rate_percent: 10.5, emi_paise: null, disbursement_date: "2025-04-01", maturity_date: null, notes: null } });
});

test("a loan's type is read by the words people use", () => {
  for (const [typed, value] of [["cash credit", "cc"], ["CC", "cc"], ["OD", "overdraft"], ["Housing loan", "home_loan"], ["vehicle-loan", "vehicle_loan"], ["other", "other"]]) {
    assert.equal(buildLoans([loan({ loan_type: typed })], CLIENTS).records[0].body.loan_type, value, typed);
  }
});

test("a loan's row that cannot be read is said and not sent", () => {
  const wrong: [Record<string, string>, RegExp][] = [[{ lender: "" }, /who lent/], [{ loan_type: "gold" }, /type must be/], [{ principal: "0" }, /principal/], [{ outstanding: "" }, /outstanding/], [{ interest_rate: "0" }, /rate/],
    [{ interest_rate: "10,5" }, /rate/], [{ emi: "12x" }, /EMI/], [{ disbursed_on: "01-04-2025" }, /disbursed/], [{ matures_on: "soon" }, /ends/]];
  for (const [over, says] of wrong) {
    const { records, errors } = buildLoans([loan(over)], CLIENTS, undefined, [8]);
    assert.equal(records.length, 0, JSON.stringify(over));
    assert.match(errors[0], says);
    assert.ok(errors[0].startsWith("Row 8:"));
  }
});

test("the client is named in a firm's file, and is known inside one client whatever the file says", () => {
  assert.match(buildLoans([loan({ client: "Nobody" })], CLIENTS).errors[0], /no client is called "Nobody"/);
  assert.match(buildLoans([loan({ client: "Twin" })], CLIENTS).errors[0], /two clients are called/);
  assert.equal(buildLoans([loan({ client: "Mehta & Co" })], CLIENTS, "c1").records[0].body.client_id, "c1");
  assert.equal(loanColumns(false)[0].key, "client");
  assert.ok([...loanColumns(true), ...depositColumns(true)].every((c) => c.key !== "client"));
});

test("a deposit with no terms and no amount is sent with none, so nothing is worked out for it", () => {
  const { records, errors } = buildDeposits([deposit()], CLIENTS);
  assert.deepEqual(errors, []);
  assert.deepEqual(records[0].body, { client_id: "c1", bank_name: "Canara Bank", fd_number: "FD-1", principal_paise: 10_000_000, interest_rate_percent: 7.1, start_date: "2026-01-01", maturity_date: "2027-01-01",
    maturity_amount_paise: null, interest_terms: null, compounding_months: null, days_left_terms: null, tds_applicable: true, is_auto_renewed: false, notes: null });
});

test("a deposit's terms are read by the words on its receipt", () => {
  const { body } = buildDeposits([deposit({ interest_paid: "Cumulative", added_every: "quarterly", days_left: "actual", tds: "No" })], CLIENTS).records[0];
  assert.deepEqual([body.interest_terms, body.compounding_months, body.days_left_terms, body.tds_applicable], ["compounded", 3, "simple_actual", false]);
  assert.equal(buildDeposits([deposit({ maturity_amount: "1,07,200" })], CLIENTS).records[0].body.maturity_amount_paise, 10_720_000);
});

test("a term nobody recognises is said, never dropped", () => {
  const wrong: [Record<string, string>, RegExp][] = [[{ interest_paid: "sometimes" }, /how the interest/], [{ added_every: "week" }, /every month/], [{ days_left: "360" }, /days left/], [{ tds: "maybe" }, /yes or no/],
    [{ maturity_amount: "lots" }, /maturity amount/], [{ maturity_amount: "0" }, /maturity amount/], [{ bank: "" }, /which bank/], [{ maturity_date: "" }, /dates/]];
  for (const [over, says] of wrong) {
    const { records, errors } = buildDeposits([deposit(over)], CLIENTS);
    assert.equal(records.length, 0, JSON.stringify(over));
    assert.match(errors[0], says);
  }
});
