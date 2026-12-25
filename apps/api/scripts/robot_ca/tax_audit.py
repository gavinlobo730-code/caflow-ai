"""The robot's tax audit working paper: the Form 3CD clauses of a year that has ended (POST-A-648, stage 5).

WHAT IT IS, AND WHAT IT DOES NOT CLAIM. The product works eleven of the form's clauses out of the books and leaves the rest to the CA.
The robot answers the rest for the company it keeps, and saves them on the product's own register, at `review` and never as finalised:
an audit is an auditor's, and nobody audits this company. WHETHER ONE IS REQUIRED is the product's answer and not the robot's
(`/api/income-tax/tax-audit/applicability`, section 44AB(a), and section 63 of the 2025 Act from FY 2026-27), on the turnover the register
itself shows and on the money that went through the bank: the company takes and pays nothing in cash. Where the answer is no, clause 8
says so and no audit is put on the tracker, because the tracker's row is an audit somebody owes. Where it is yes, the audit is opened
there as in progress, for a person to finish.

EVERY ANSWER IS A FACT THE ROBOT KNOWS, because the company is its own invention: who the company is, what it makes, that it owns no land,
holds no shares and has no group, what the director lent it and what interest it was paid (read back from the TDS register, not worked out
again). WHERE THE ROBOT DOES NOT KNOW, THE ANSWER SAYS SO: what an auditor examined, the adjustments the income computation standards may
need. The clauses were read in the stored form (docs/compliance/sources/income-tax/form-3cd.txt), rule 114E's row 6 and sub-rule (5) for
clause 42 (income-tax-rules-1962-part-6.txt), and rule 6F and section 44AA for clause 11.

LOOKS BEFORE IT WRITES. The register is read first: a year whose answers are saved is left as it is, so a person may change them.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from core.brand import PRODUCT_NAME
from domain.day_text import day_text
from domain.money_sentence import rupee_text
from domain.payroll.ledger_accounts import SALARIES_EXPENSE
from scripts.robot_ca import company as co
from scripts.robot_ca.api import rows

#: The clauses the form no longer has (omitted by the Rules, and kept on the register so that its numbering is whole).
OMITTED = ("28", "29", "36")

#: Clause 40's cost of making goods: everybody on this payroll works on the factory floor, in its store or over both.
WAGES_ACCOUNT = SALARIES_EXPENSE.name

#: Rule 114E(2), row 6 of its table: a company that issues shares reports what it received for them from a person, from this much a year.
SHARES_REPORTED_FROM_PAISE = 10_00_000_00


@dataclass(frozen=True)
class Facts:
    """What a year's answers turn on. Everything is read from the product but the company itself."""
    fy: str
    audit_basis: str                 # the product's own sentence on whether an audit is required
    tax_charged_paise: int           # the income tax the accounts charged, from the bridge to taxable income
    interest_paise: int              # the year's interest on the director's loan
    loan_most_owed_paise: int        # the most the loan stood at in the year: nothing is repaid, so its closing balance

    @property
    def start(self) -> date:
        return max(date(int(self.fy[:4]), 4, 1), co.START)

    @property
    def end(self) -> date:
        return date(int(self.fy[:4]) + 1, 3, 31)

    @property
    def first_year(self) -> bool:
        return self.start == co.START

    @property
    def lent_this_year(self) -> bool:
        return self.start <= co.DIRECTOR_LOAN_ON <= self.end


def answers(f: Facts) -> dict[str, str]:
    """The CA's own answers for the clauses the register does not work out, in the form's order."""
    director, loan = co.DIRECTOR, rupee_text(co.DIRECTOR_LOAN_PAISE)
    next_year = int(f.fy[:4]) + 1
    each = co.SHARE_CAPITAL_PAISE // len(co.DIRECTORS)
    lent = (f"{director.name} (PAN {director.pan}) lent {loan} on {day_text(co.DIRECTOR_LOAN_ON)}, received through the bank."
            if f.lent_this_year else "No loan or deposit was taken in the year.")
    return {
        "1": co.COMPANY_NAME,
        "2": f"{co.CLIENT['address_line1']}, {co.CLIENT['city']} {co.CLIENT['pincode']}, {co.CLIENT['state']}",
        "3": co.COMPANY_PAN,
        "4": f"Yes: goods and services tax. GSTIN {co.CLIENT['gstin']}. No other indirect tax.",
        "5": "Domestic company (private limited)",
        "6": f"From {day_text(f.start)} to {day_text(f.end)}"
             + (". The company began on the first of these days." if f.first_year else ""),
        "7": f"{next_year}-{(next_year + 1) % 100:02d}",
        "8": f.audit_basis,
        "8A": f"Yes: section {co.TAX_REGIME} of the Income-tax Act 1961, the lower rate for a domestic company.",
        "9": "Not applicable: a company has no partners or members who share its profit.",
        "10": "(a) Making steel roofing trusses and mounting brackets, and selling them. (b) "
              + ("This is the company's first year." if f.first_year else "No change in the year."),
        "11": "(a) Section 44AA asks a business of this size to keep books from which its income can be worked out; rule 6F lists books for "
              f"professions only. (b) Kept on computer, in {PRODUCT_NAME}: journal, general ledger, bank book, sales and purchase registers, "
              "stock ledger, production runs, fixed asset register and payroll register. The company's address is the one in clause 2. "
              "(c) What was examined is for an auditor to say; nobody has audited these books.",
        "12": "No. No profit is taken on a presumptive basis.",
        "13": "(a) Mercantile. (b) " + ("This is the company's first year, so there is no earlier method." if f.first_year else "No change.")
              + " (d) to (f) Whether the income computation and disclosure standards call for an adjustment has not been examined.",
        "15": "None.",
        "16": "(a) to (d) None. (e) " + (f"{rupee_text(co.SHARE_CAPITAL_PAISE)} was received for shares issued, and is in the share capital "
                                         "account." if f.first_year else "None."),
        "17": "None. The company owns no land or building.",
        "19": "None.",
        "20": "(a) None. (b) The employees' provident fund and ESI for each month are recorded as paid over by the fifteenth of the next month; "
              "the amounts and dates are on the payroll screens, month by month.",
        "21": "(a) No capital, personal, political advertising, club, penalty or fine expense was charged. (b) Tax was deducted from every "
              "payment that needed it (clause 34). "
              + (f"Income tax of {rupee_text(f.tax_charged_paise)} was charged in the accounts and is added back in working out taxable income. "
                 if f.tax_charged_paise > 0 else "")
              + "(d) Every payment went through the bank; none was in cash. (e) to (i) None.",
        "23": (f"Interest of {rupee_text(f.interest_paise)} to {director.name}, a director (PAN {director.pan}), at "
               f"{co.DIRECTOR_LOAN_INTEREST_BPS // 100} per cent a year on the loan in clause 31." if f.interest_paise else "None."),
        "24": "None.",
        "25": "None.",
        "27": "(a) None: the company has never held CENVAT credit. (b) None.",
        "29A": "No.",
        "29B": "No.",
        "30": "None.",
        "30A": "No. The company has no associated enterprise.",
        "30B": f"No. The year's interest was {rupee_text(f.interest_paise)}, under one crore rupees.",
        "30C": "No.",
        "31": f"(a) {lent} The most the loan stood at in the year, with interest added and tax taken off, was "
              f"{rupee_text(f.loan_most_owed_paise)}, and it was not repaid. (b) to (e) None: nothing was received, paid or repaid in cash "
              "or by a cheque that is not account payee.",
        "33": "None claimed.",
        "35": "The principal raw materials are the steel angle and sheet; the finished goods are the roofing trusses and the mounting brackets.",
        "36A": "None.",
        "36B": "No.",
        "37": "No cost audit was carried out.",
        "38": "No.",
        "39": "No.",
        "41": "None.",
        "42": (f"Yes: Form 61A, because each of the two directors paid {rupee_text(each)} for shares, and a company reports ten lakh rupees or "
               f"more from a person in a year (rule 114E). Due by {day_text(date(next_year, 5, 31))}. No date of furnishing is recorded."
               if f.first_year and each >= SHARES_REPORTED_FROM_PAISE else "No."),
        "43": "No. The company is in no international group.",
    }


class TaxAudit:
    """`prepare(fy)` answers one ended year's register, once. `year_end.py` gives it its day and its bridge."""

    def __init__(self, api, books, say=print):
        self.api, self.books, self.say = api, books, say
        self.client = ""
        self.done = {"tax_audit_registers": 0}

    def setup(self, client_id: str) -> None:
        self.client = client_id

    def _register(self, fy: str) -> dict:
        self.api.doing = f"reading the tax audit register of {fy}"
        return self.api.get("/api/income-tax/form-3cd", {"client_id": self.client, "fy": fy, "nature": "business"}) or {}

    def prepare(self, fy: str, bridge) -> None:
        """`bridge` is asked for only when there is something to prepare: a function that gives the year's bridge to taxable income."""
        register = self._register(fy)
        if any(c.get("value") is not None and not c.get("derived") for c in register.get("clauses") or []):
            return
        self._business()
        register = self._register(fy)
        turnover = self._turnover(register, fy)
        audit = self._required(fy, turnover)
        facts = self._facts(fy, str(audit.get("basis") or ""), bridge())
        self.api.doing = f"recording the tax audit answers of {fy}"
        self.api.put(f"/api/income-tax/form-3cd?client_id={self.client}&fy={fy}", {"clauses": answers(facts), "status": "review"})
        if audit.get("required"):
            self._open_the_audit(fy, turnover, audit)
        left = [str(c.get("code")) for c in self._register(fy).get("clauses") or [] if c.get("value") is None and c.get("code") not in OMITTED]
        if left:
            self.say(f"robot: the tax audit register of {fy} still has no answer for clause {', '.join(left)}")
        self.done["tax_audit_registers"] += 1

    def _business(self) -> None:
        """Clause 40 asks a maker of goods for all five ratios, and needs to know which ledger is the wages of making them."""
        self.api.doing = "recording what the company does, for clause 40"
        held = self.api.get("/api/income-tax/form-3cd/clause-40", {"client_id": self.client}) or {}
        if held.get("concern") != "manufacturing":
            self.api.put("/api/income-tax/form-3cd/clause-40", {"client_id": self.client, "concern": "manufacturing"})
        for ledger in rows(held, "ledgers"):
            if ledger.get("account_name") == WAGES_ACCOUNT and ledger.get("part") != "wages":
                self.api.put("/api/income-tax/form-3cd/clause-40/ledger", {
                    "client_id": self.client, "account_id": str(ledger["account_id"]), "part": "wages"})

    def _turnover(self, register: dict, fy: str) -> int:
        clause = next((c for c in register.get("clauses") or [] if c.get("code") == "40"), None) or {}
        turnover = ((clause.get("value") or {}).get("this_year") or {}).get("turnover_paise")
        if turnover is None:
            raise SystemExit(f"robot: the product gives no turnover for {fy} on the tax audit register, and a CA would stop here")
        return int(turnover)

    def _required(self, fy: str, turnover: int) -> dict:
        start, end = date(int(fy[:4]), 4, 1), date(int(fy[:4]) + 1, 3, 31)
        paid = -sum(amount for on, _, amount in self.books.bank_lines(end) if amount < 0 and on >= start)
        self.api.doing = f"asking whether {fy} needs a tax audit"
        return self.api.get("/api/income-tax/tax-audit/applicability", {
            "nature": "business", "turnover_paise": turnover, "financial_year": fy, "cash_receipts_paise": 0, "cash_payments_paise": 0,
            "total_payments_paise": paid, "is_company": "true", "declares_presumptive": "false"}) or {}

    def _facts(self, fy: str, basis: str, bridge: dict) -> Facts:
        self.api.doing = f"reading the director's interest for {fy}"
        first, most = int(co.DIRECTOR_LOAN_ON.year), co.DIRECTOR_LOAN_PAISE
        interest = 0
        for y in range(first if co.DIRECTOR_LOAN_ON.month >= 4 else first - 1, int(fy[:4]) + 1):
            year = f"{y}-{(y + 1) % 100:02d}"
            for d in rows(self.api.get("/api/tds-workspace/deductions", {"client_id": self.client, "financial_year": year, "limit": 2000}),
                          "deductions"):
                if str(d.get("deductee_pan")) != co.DIRECTOR.pan:
                    continue
                most += int(d.get("payment_amount_paise") or 0) - int(d.get("tds_paise") or 0)
                interest += int(d.get("payment_amount_paise") or 0) if year == fy else 0
        charged = next((ln for ln in bridge.get("lines") or [] if ln.get("label") == "Income tax charged in the accounts"), {})
        return Facts(fy=fy, audit_basis=basis, tax_charged_paise=int(charged.get("amount_paise") or 0)
                     if charged.get("direction") == "add" else 0, interest_paise=interest, loan_most_owed_paise=most)

    def _open_the_audit(self, fy: str, turnover: int, audit: dict) -> None:
        self.api.doing = f"looking for the tax audit of {fy} on the tracker"
        held = self.api.get("/api/income-tax/tax-audits/existing", {"client_id": self.client, "financial_year": fy}) or {}
        if held.get("audit"):
            return
        self.api.doing = f"opening the tax audit of {fy} on the tracker"
        self.api.post("/api/income-tax/tax-audits", {
            "client_id": self.client, "financial_year": fy, "form_type": str(audit.get("form_type") or "3CA-3CD"), "status": "in_progress",
            "turnover_paise": turnover})
