"""
The retention position: which law requires this data kept, whose duty it is,
and the date that duty lapses.

WHY THIS EXISTS

DPDP s. 8(7) obliges a Data Fiduciary to ERASE personal data once consent is
withdrawn or the purpose is served — "unless retention is necessary for
compliance with any law for the time being in force". Rule 8 of the DPDP Rules
2025 carries that into the detail. So every erasure request runs into a prior
question: does another statute require this record to be kept, and until when?

Nobody had written that down. Without it, "tag every row with its retention
expiry" (the Rules 8/14 work) has nothing to write into the column, and every
answer to a data principal is invented on the spot.

WHAT THE CODE DID BEFORE, AND WHY IT IS THE WRONG QUESTION

Every deletion guard in this codebase is REFERENTIAL: `delete_employee` refuses
when a payslip exists, `delete_customer` when an invoice does, `delete_client`
when any history does. Each says, in effect, "something points at this row".

That is a different question from the one DPDP asks, and it fails in a way that
gets worse with time: A REFERENTIAL REFUSAL NEVER LAPSES. A payslip from
FY 2018-19 refuses erasure in 2019 and refuses it identically in 2040, long
after every statute has released it. From 13 May 2027 that is a standing failure
to erase, and the refusal names no statute and no date, so nobody can tell
whether it is right.

A retention duty is the opposite shape: it has an END. The whole point of this
module is that the answer CHANGES on a date, and the date is computable.

THE ANCHOR IS THE PART THAT IS EASY TO GET WRONG

Every one of these periods is measured from a different event, and reading them
all as "N years from the end of the financial year" is wrong in the dangerous
direction — it lapses EARLY, and a record released early is destroyed.

For FY 2020-21, the same books are held under three duties that end on three
different days:

    Companies Act s. 128(5)   eight FYs preceding      31-03-2029
    Income-tax r. 46(9)/6F(5) 6 yrs from AY end        31-03-2028
    CGST s. 36                72 mths from GSTR-9 due  28-02-2028

The GST one is the trap: 72 months runs from the DUE DATE OF THE ANNUAL RETURN
(31 December following the FY), not from the FY end — 81 months from the FY end,
not 72. Anchoring it to the FY end would release the record nine months early.
FY 2020-21 is the one year the Rules themselves date differently: rule 80(1A)
made its annual return due on 28 February 2022, so its records run to
28-02-2028 and not 31-12-2027 (which this table showed until 24-12-2026).
The annual returns of FY 2017-18, 2018-19 and 2019-20 were extended, and the
seventy-two months run from the date each ended with (POST-A-888): to
07-02-2026, 31-12-2026 and 31-03-2027, where the unextended dates gave
31-12-2024, 31-12-2025 and 31-12-2026.

So each rule carries its anchor, and the GST anchor calls
`dates_in_force.gstr9_latest` rather than restating 31 December: that date is
`compliance_engine.gstr9_due_date`, the single source for every statutory date
in this product, with any extension of it, and a
second copy of the rule is a second thing to get wrong when a date is extended.

LONGEST DUTY WINS

A payroll record is simultaneously part of the employer's books, an income-tax
record and a provident-fund record. The category is erasable only when the LAST
of them lapses, so the decision takes the maximum. Taking the first, or the
shortest, would authorise destruction while another duty is still running.

WHAT THIS MODULE REFUSES, AND WHY THE REFUSAL POINTS THE OTHER WAY

Elsewhere in this codebase an unmodelled statutory figure means "do not compute"
— an unlisted professional-tax state deducts nothing rather than guessing. Here
the safe direction is REVERSED, because the action being authorised is
destruction and destruction is not reversible:

  * an UNKNOWN category refuses. The registry is closed; a category nobody has
    classified is not silently erasable.
  * a rule whose PERIOD is not established refuses, and names itself as a gap.
    EPF and ESI are both in that state, and since 25-12-2026 (POST-C-139,
    POST-C-140) the reason is known. Section 123(a) of the Code on Social
    Security has the employer keep the records "in the form prescribed by the
    APPROPRIATE Government", and the 2026 PF, pension and insurance schemes
    point at the same clause and set no period of their own. The Central Rules'
    period is read: rule 53(1)(e), "five calendar years from the date of last
    entry made therein". But section 2(3) makes the Central Government the
    appropriate one only for its own sphere and for "an establishment having
    departments or branches in more than one State"; for any other private
    employer it is the State, whose rules are not read. The product does not
    know which a client is, so the Central five years is named and never
    applied. A record from before those Rules (08-05-2026) is under the repealed
    Acts' schemes and regulations, which are not read either.

A category with NO rule is a different thing from a category with an unread one,
and only the first is erasable. Support correspondence and product telemetry are
there deliberately, to say that somebody looked and found no duty.

WHOSE DUTY IT IS

Almost none of this is PracticeSync's own duty. The books are the CLIENT's to
keep under s. 128; the GST records are the registered person's; the payroll
records are the employer's. The CA firm holds its own PMLA duty, and
PracticeSync holds the DPDP access-log floor. A refusal that does not say whose
duty it is tells an employee "we won't delete this" when the truthful answer is
"your employer must keep this until 2029" — so `duty_holder` is on every rule
and reaches the sentence.

A BANK STATEMENT IS A VOUCHER, AND THE THREE STATUTES REACH IT DIFFERENTLY

`bank_data` was missing from this position until task #105, which is the failure
mode this module was written to make visible: the product has held bank
statements since migration 006, and an unclassified category refuses — so the
data was neither erasable nor accounted for.

It carries the same three duties as the ledger, and they do not reach it by the
same words:

  * Companies Act s. 128(5) reaches it EXPRESSLY. The subsection is not about
    books alone — it requires "the books of account ... TOGETHER WITH THE
    VOUCHERS RELEVANT TO ANY ENTRY" to be kept for eight financial years, and
    s. 2(12) defines "books and papers" to include vouchers, writings and
    documents in electronic form. A statement is the voucher for every receipt
    and payment posted off it.
  * CGST s. 36 reaches it as the "other records" a registered person keeps under
    s. 35(1) with the "relevant documents" of Rule 56.
  * The income-tax rule is the WEAKEST of the three here. Before tax year
    2026-27 it is Rule 6F of the 1962 Rules, which reaches only the professions
    6F(1) lists, and whose 6F(2) enumerates the cash book, journal, ledger and
    original bills and receipts without naming a bank statement. From tax year
    2026-27 it is r. 46(9) of the Income-tax Rules 2026, over the books and
    documents of r. 46(1), which every person keeping books under s. 62(1)(b) of
    the 2025 Act keeps (read 15-12-2026, POST-A-730). It is listed because the
    statement is the support for entries that are enumerated, and because it
    changes no outcome: the Companies Act period is the longest of the three, so
    it is the one the decision returns.

What is NOT in this category is `bank_matching_rules` and
`bank_statement_column_mappings`. They are the firm's own configuration, not a
record of anything that happened, and `DELETE /banking/rules/{id}` deletes one
outright and rightly carries no statutory refusal. They are left unclassified
rather than declared duty-free: unclassified refuses, which is the safe
direction, and asserting "no duty" for a table nobody has audited is a positive
claim this module should not make for free.

SOURCING

Each rule names what it rests on: `PRIMARY` rules name the stored text they were
read from, and the rest rest on search results. Grades follow docs/compliance/00-how-to-read-this.md and are
carried per rule in `confidence`, so a reader can see which numbers are
corroborated and which are one source deep. Verified 2026-09-05; see
docs/compliance/06-data-protection-dpdp.md.

TODO(compliance): docs/compliance/06-data-protection-dpdp.md
    EPF and ESI hold payroll records under periods that are NOT established
    here, so every payroll erasure is refused on that ground whatever the dates
    say. Closing it needs each State's rules under section 123(a) of the Code on
    Social Security (the record-keeping rule), and for provident fund records
    from before the Code the 1952 Scheme. Until then the
    refusal names the gap — which is the point, but it is a gap. See §5b.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum

from core.ist_clock import ist_fy_label, ist_today, normalise_fy_label
from domain.compliance import dates_in_force

# Whose duty the retention is. Not decoration: it decides what the refusal
# sentence can honestly say (see the module docstring).
DUTY_CLIENT = "client"      # the accounting entity whose books these are
DUTY_FIRM = "firm"          # the CA firm, in its own right
DUTY_PLATFORM = "platform"  # PracticeSync

#: Confidence in the period, on the docs/compliance/00 scale. "primary" only
#: where the provision's own text is stored under docs/compliance/sources and
#: named in the rule's `sources`; a test holds every such path to a real file.
PRIMARY = "primary"             # read from the stored primary text named in `sources`
CORROBORATED = "corroborated"   # several independent sources agree on the number
SECONDARY = "secondary"         # one commentary source, uncontradicted
NOT_ESTABLISHED = "not-established"  # the duty is real; the period is not written here


class Anchor(str, Enum):
    """What the period is measured FROM. See the module docstring — this is the
    part that reads as interchangeable and is not."""

    FY_END = "fy_end"
    ASSESSMENT_YEAR_END = "assessment_year_end"
    GST_ANNUAL_RETURN_DUE = "gst_annual_return_due"
    EVENT = "event"


class RetentionError(ValueError):
    """A retention question that cannot be answered as asked."""


def _plus_years(d: date, years: int) -> date:
    """`d` plus whole years, clamping 29 February to 28 February.

    Only the EVENT anchor can land on a leap day — the statutory anchors are all
    31 March or 31 December — but a PMLA business relationship can end on any
    date, and date(2025, 2, 29) raises."""
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return d.replace(year=d.year + years, day=28)


def _fy_end_year(fy_label: str) -> int:
    """2021 for '2020-21' — the calendar year the financial year ends in.

    Normalised rather than prefix-parsed. `fy_bounds` is deliberately lenient
    because its callers already know the label is a label; here the label drives
    a date that AUTHORISES DELETION, and '2020-99' silently meaning 2020-21
    would compute a lapse date for a year nobody asked about."""
    return int(normalise_fy_label(fy_label, field="financial year").split("-")[0]) + 1


@dataclass(frozen=True)
class Rule:
    """One statutory retention duty."""

    key: str
    statute: str
    provision: str
    duty_holder: str
    anchor: Anchor
    years: int | None       # None => the period is not established here
    period_words: str       # how the statute itself puts it
    confidence: str
    note: str = ""
    #: The stored primary texts the period was read from, as repository paths.
    #: Required for `PRIMARY` and empty otherwise.
    sources: tuple[str, ...] = ()

    @property
    def period_established(self) -> bool:
        return self.years is not None

    def retained_until(
        self, *, fy_label: str | None = None, event_date: date | None = None
    ) -> date | None:
        """The LAST day this duty requires the record to be held.

        None when the period is not established — which is not "no duty", and
        callers must not read it as permission. See `erasure_decision`.
        """
        if self.years is None:
            return None
        if self.anchor is Anchor.EVENT:
            if event_date is None:
                raise RetentionError(
                    f"{self.statute} {self.provision} runs from an event date "
                    f"({self.period_words}); none was given.")
            return _plus_years(event_date, self.years)

        if fy_label is None:
            raise RetentionError(
                f"{self.statute} {self.provision} runs from a financial year "
                f"({self.period_words}); none was given.")
        end_year = _fy_end_year(fy_label)

        if self.anchor is Anchor.FY_END:
            # s. 128(5) requires the eight financial years IMMEDIATELY PRECEDING
            # the current one, so FY 2020-21 (ending 2021) is still within reach
            # throughout FY 2028-29 and is released on 1 April 2029.
            return date(end_year + self.years, 3, 31)
        if self.anchor is Anchor.ASSESSMENT_YEAR_END:
            # The AY follows the FY, so its end is one year further out. Six
            # years from the END OF THE AY is seven from the end of the FY.
            return date(end_year + 1 + self.years, 3, 31)
        if self.anchor is Anchor.GST_ANNUAL_RETURN_DUE:
            # compliance_engine owns every statutory date in this product, and the extensions beside it move one.
            return _plus_years(dates_in_force.gstr9_latest(end_year), self.years)
        raise RetentionError(f"unhandled anchor {self.anchor}")  # pragma: no cover


# ── The rules ────────────────────────────────────────────────────────────────

_RULES: tuple[Rule, ...] = (
    Rule(
        key="companies_act_books",
        statute="Companies Act 2013",
        provision="s. 128(5)",
        duty_holder=DUTY_CLIENT,
        anchor=Anchor.FY_END,
        years=8,
        period_words="the eight financial years immediately preceding a financial year",
        confidence=CORROBORATED,
        note=("Where an investigation has been ordered under Chapter XIV the "
              "Central Government may direct a longer period. Not modelled: it "
              "is a direction served on a particular company, not a rule."),
    ),
    Rule(
        key="income_tax_books",
        statute="Income-tax Rules 2026 and 1962",
        provision="r. 46(9) (2026 Rules); r. 6F(5) (1962 Rules) before tax year 2026-27",
        duty_holder=DUTY_CLIENT,
        anchor=Anchor.ASSESSMENT_YEAR_END,
        years=6,
        period_words=("seven tax years from the end of the relevant tax year "
                      "(r. 46(9)), and before that six years from the end of "
                      "the relevant assessment year (r. 6F(5)): the same last day"),
        confidence=PRIMARY,
        sources=(
            "docs/compliance/sources/income-tax/income-tax-rules-2026-pages-001-100.txt",
            "docs/compliance/sources/income-tax/income-tax-rules-1962-part-1.txt",
        ),
        note=("Before tax year 2026-27, Rule 6F of the 1962 Rules binds only the "
              "professions its sub-rule (1) lists (legal, medical, engineering, "
              "architecture, accountancy, technical consultancy, interior "
              "decoration, authorised representative, film artist). For any other "
              "client no income-tax rule set a period for those years, and this "
              "date holds the books at most a quarter beyond the GST date, which "
              "is the safe direction for erasure. From tax year 2026-27, r. 46(9) "
              "reaches every person keeping books under s. 62(1)(b) of the "
              "Income-tax Act 2025. Where an assessment is reopened (r. 46(10); "
              "the proviso to r. 6F(5)), the books kept at the reopening are held "
              "until it is complete. Not modelled: it depends on a notice this "
              "product does not hold."),
    ),
    Rule(
        key="gst_records",
        statute="CGST Act 2017",
        provision="s. 36",
        duty_holder=DUTY_CLIENT,
        anchor=Anchor.GST_ANNUAL_RETURN_DUE,
        years=6,
        period_words=("seventy-two months from the due date of furnishing the "
                      "annual return for the year"),
        confidence=PRIMARY,
        sources=(
            "docs/compliance/sources/gst-acts/cgst-act-2017-consolidated-to-2022-09-28.txt",
            "docs/compliance/sources/gst-notifications/cgst-rules-consolidated-to-2022-12-26-part-1.txt",
        ),
        note=("Where an appeal, revision or investigation is pending, one year "
              "after its final disposal or the seventy-two months, WHICHEVER IS "
              "LATER. Not modelled: this product does not know about a pending "
              "appeal. The due date is the 31 December Rule 80(1) sets for the "
              "annual return, or the date it was extended to; a client that Notification 15/2025-Central Tax "
              "exempts from filing it (turnover up to Rs 2 crore, from FY "
              "2024-25) still has that date counted, because s. 36 names no "
              "other and the Act does not say what replaces it."),
    ),
    Rule(
        key="pmla_kyc",
        statute="Prevention of Money-Laundering Act 2002",
        provision="s. 12",
        duty_holder=DUTY_FIRM,
        anchor=Anchor.EVENT,
        years=5,
        period_words=("five years after the business relationship has ended or the account "
                      "has been closed, whichever is later (s. 12(4), the record of identity; "
                      "s. 12(3) keeps the record of a transaction five years from its date)"),
        confidence=SECONDARY,
        note=("Reaches a CA in practice only for a financial transaction carried "
              "out for a client in one of the five activities of the Ministry of "
              "Finance notification S.O. 2036(E) of 03-05-2023: buying and selling "
              "immovable property; managing client money, securities or other "
              "assets; managing bank, savings or securities accounts; organising "
              "contributions for the creation, operation or management of "
              "companies; and the creation, operation or management of companies, "
              "LLPs or trusts, with buying and selling business entities. Keeping "
              "books and preparing returns are not on that list. A second, "
              "S.O. 2135(E) of 09-05-2023, adds acting for another person as a "
              "formation agent of companies or LLPs, as a director, secretary or "
              "partner, as a trustee or as a nominee shareholder, and giving a "
              "company, LLP or trust its registered office or address; a CA who "
              "only files the declaration under s. 7(1)(b) of the Companies Act "
              "2013 on forming a company is outside it. "
              "Whether a given client relationship is caught is a judgement for "
              "the firm, so this rule is never applied automatically."),
    ),
    Rule(
        key="epf_records",
        statute="Code on Social Security 2020 (the EPF & MP Act 1952 before it)",
        provision="s. 123(a), provident fund records",
        duty_holder=DUTY_CLIENT,
        anchor=Anchor.FY_END,
        years=None,
        period_words="not established here",
        confidence=NOT_ESTABLISHED,
        note=("Where the Central Government is the appropriate Government (its own "
              "sphere, and an establishment with branches in more than one State) "
              "the period is five calendar years from the last entry, for "
              "registers kept since 08-05-2026: Social Security (Central) Rules "
              "2026, rule 53(1)(e). For any other private employer the State's "
              "own rules set it, and none has been read. The Employees' Provident "
              "Funds Scheme 2026 sets no period of its own (para 24(1)(x) sends the "
              "employer to section 123). Records from before those Rules are under "
              "the 1952 Scheme, whose period has not been read."),
    ),
    Rule(
        key="esi_records",
        statute="Code on Social Security 2020 (the ESI Act 1948 before it)",
        provision="s. 123(a), the register of employees",
        duty_holder=DUTY_CLIENT,
        anchor=Anchor.FY_END,
        years=None,
        period_words="not established here",
        confidence=NOT_ESTABLISHED,
        note=("The same section 123(a) and the same answer: five calendar years "
              "from the last entry under rule 53(1)(e) of the Social Security "
              "(Central) Rules 2026 where the Central Government is the "
              "appropriate Government, the State's own rules (not read) for any "
              "other private employer. The ESI Regulations set five years from "
              "the last entry for their own register of employees, the accident "
              "book and the inspection book, for every employer: regulations "
              "24(2), 53 and 120(3) of 2026, and 32(2), 66 and 102-A of 1950 for "
              "one closed before 21-11-2026. Whether section 123(a) asks a "
              "State's employer to keep it longer is what is not established."),
    ),
    Rule(
        key="dpdp_access_logs",
        statute="DPDP Rules 2025",
        provision="r. 6(1)(e) and r. 8(3)",
        duty_holder=DUTY_PLATFORM,
        anchor=Anchor.EVENT,
        years=1,
        period_words="logs of personal-data access retained for a period of one year",
        confidence=PRIMARY,
        sources=("docs/compliance/sources/dpdp/dpdp-rules-2025-gsr-846e-2025-11-13.txt",),
        note=("Rule 6(1)(e) keeps the logs one year \"unless compliance with any "
              "law for the time being in force requires otherwise\", and rule "
              "8(3) makes one year the minimum and then has them ERASED unless "
              "another law requires them kept. The daily sweep erases them past "
              "the year (domain/dpdp/log_erasure, migration 862), and nothing "
              "goes before 13-05-2027, when rule 8 comes into force. The edit "
              "log is another category, kept with the books."),
    ),
)

RULES: dict[str, Rule] = {r.key: r for r in _RULES}


# ── The categories ───────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Category:
    key: str
    label: str
    holds: str
    tables: tuple[str, ...]
    rules: tuple[str, ...]

    @property
    def has_no_duty(self) -> bool:
        return not self.rules


_CATEGORIES: tuple[Category, ...] = (
    Category(
        key="books_of_account",
        label="books of account",
        holds=("a sole proprietor's or partner's name, PAN and bank details on "
               "the documents that make up the ledger"),
        tables=("journal_entries", "journal_lines", "client_sales_invoices",
                "purchase_bills", "receipts", "payments"),
        rules=("companies_act_books", "income_tax_books", "gst_records"),
    ),
    Category(
        key="gst_returns",
        label="GST returns and their working papers",
        holds="the supplier's and recipient's GSTIN, and a proprietor's PAN within it",
        tables=("gstr1_returns", "gstr3b_returns", "gst_filings"),
        rules=("gst_records", "companies_act_books"),
    ),
    Category(
        key="payroll",
        label="payroll records",
        holds=("an employee's PAN, UAN, ESIC number, date of birth, bank "
               "account, salary and Form 12BB declarations — the highest-"
               "exposure personal data in the product"),
        tables=("payroll_employees", "payroll_slips", "payroll_runs",
                "payroll_it_declarations", "payroll_perquisites"),
        rules=("income_tax_books", "companies_act_books", "epf_records", "esi_records"),
    ),
    Category(
        key="tds_records",
        label="TDS deductions, challans and statements",
        holds="the deductee's PAN and the amounts deducted against it",
        tables=("tds_deductions", "tds_returns", "tds_challans", "tds_challan_statements", "tds_challan_statement_payees"),
        rules=("income_tax_books", "companies_act_books"),
    ),
    Category(
        key="income_tax_records",
        label="income-tax computations and returns",
        holds="an individual assessee's whole return",
        tables=("itr_computations", "capital_gains_records"),
        rules=("income_tax_books",),
    ),
    Category(
        key="bank_data",
        label="bank statements and the lines imported from them",
        holds=("the client's own account number and IFSC, and — in every "
               "narration — the name, UPI handle or reference of whoever was on "
               "the other side of the payment. That counterparty is usually a "
               "stranger to the engagement: they are not the firm's client, they "
               "were never asked anything, and they are a data principal all the "
               "same"),
        tables=("bank_accounts", "bank_statements", "bank_transactions",
                "bank_transaction_splits", "bank_reconciliations",
                "bank_reconciliation_matches"),
        rules=("companies_act_books", "income_tax_books", "gst_records"),
    ),
    Category(
        key="client_onboarding",
        label="client onboarding and KYC documents",
        holds="PAN, GSTIN, identity documents and the engagement record",
        tables=("clients", "client_documents", "engagement_letters"),
        rules=("pmla_kyc",),
    ),
    Category(
        key="access_logs",
        label="access and traffic logs",
        holds=("who opened which person's record, who signed in and from which "
               "address and browser, which address a notice was sent to and who "
               "used the AI, and when — the actor's identity by construction"),
        tables=("personal_data_access_log", "login_events", "login_sessions",
                "client_portal_sessions", "practice_email_log", "ai_usage_events"),
        rules=("dpdp_access_logs",),
    ),
    Category(
        key="edit_log",
        label="the edit log of every change",
        holds=("who changed what, and when, with the row as it was before and "
               "after — so it repeats whatever personal data the row held. Rule "
               "3(1) of the Companies (Accounts) Rules 2014 has accounting "
               "software keep an edit log of each change made in the books, and "
               "one append-only table holds that log with every other change"),
        tables=("audit_log",),
        rules=("companies_act_books", "dpdp_access_logs"),
    ),
    Category(
        key="support_correspondence",
        label="support correspondence",
        holds="whatever a person put in a message to the firm",
        tables=("notifications",),
        rules=(),
    ),
    Category(
        key="client_profiles",
        label="the daily profile the product computes of each client",
        holds=("how a client behaves, worked out from records kept under their own "
               "rules: how late their returns run, how soon they pay, which issues "
               "come back. Each day's version replaces the last, and a replaced one "
               "is kept for ninety days (the owner's decision of 30 November 2026)"),
        tables=("client_profiles", "client_profile_history"),
        rules=(),
    ),
    Category(
        key="product_telemetry",
        label="product telemetry",
        holds="which screens an account opened, and when",
        tables=("activity_logs",),
        rules=(),
    ),
)

CATEGORIES: dict[str, Category] = {c.key: c for c in _CATEGORIES}


# ── The decision ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ErasureDecision:
    """Whether retention releases this category, and the sentence saying why."""

    category: str
    erasable: bool
    retained_until: date | None
    reason: str
    live_rules: tuple[str, ...] = ()
    gap_rules: tuple[str, ...] = ()

    @property
    def is_gap(self) -> bool:
        return bool(self.gap_rules)


def _fmt(d: date) -> str:
    return d.strftime("%d %B %Y").lstrip("0")


def retained_until(
    category_key: str,
    *,
    fy_label: str | None = None,
    event_date: date | None = None,
) -> date | None:
    """The latest date any established rule holds this category. None if every
    rule is unestablished or there are none — NOT a statement that it is
    erasable; ask `erasure_decision` for that."""
    category = CATEGORIES.get(category_key)
    if category is None:
        raise RetentionError(f"no retention position is written for {category_key!r}")
    dates = []
    for key in category.rules:
        rule = RULES[key]
        if not rule.period_established:
            continue
        if rule.anchor is Anchor.EVENT and event_date is None:
            continue
        if rule.anchor is not Anchor.EVENT and fy_label is None:
            continue
        got = rule.retained_until(fy_label=fy_label, event_date=event_date)
        if got is not None:
            dates.append(got)
    return max(dates) if dates else None


def erasure_decision(
    category_key: str,
    *,
    fy_label: str | None = None,
    event_date: date | None = None,
    today: date | None = None,
) -> ErasureDecision:
    """Does retention release this category, and if not, under what and until when.

    Every uncertain answer refuses. An unknown category refuses; a rule whose
    period is not established refuses and is named as a gap. The action being
    authorised is destruction, so "we are not sure" cannot mean "go ahead".
    """
    today = today or ist_today()
    category = CATEGORIES.get(category_key)
    if category is None:
        return ErasureDecision(
            category=category_key,
            erasable=False,
            retained_until=None,
            reason=(f"No retention position is written for {category_key!r}, so "
                    f"erasure is refused. An unclassified category is not an "
                    f"unregulated one — classify it in domain/dpdp/retention.py "
                    f"before erasing anything under it."),
        )

    if category.has_no_duty:
        return ErasureDecision(
            category=category_key,
            erasable=True,
            retained_until=None,
            reason=(f"No statutory retention duty was identified for "
                    f"{category.label}. DPDP s. 8(7) therefore applies "
                    f"unqualified: erase when the purpose is served or consent "
                    f"is withdrawn."),
        )

    live: list[tuple[date, Rule]] = []
    gaps: list[Rule] = []
    unanswerable: list[Rule] = []

    for key in category.rules:
        rule = RULES[key]
        if not rule.period_established:
            gaps.append(rule)
            continue
        try:
            until = rule.retained_until(fy_label=fy_label, event_date=event_date)
        except RetentionError:
            unanswerable.append(rule)
            continue
        if until is not None and until >= today:
            live.append((until, rule))

    # THREE KINDS OF REFUSAL, AND ALL OF THEM GET SAID.
    #
    # An early version returned on the first one it found, which hid the others:
    # a payslip whose month could not be read reported "tell me the period" and
    # never mentioned that EPF and ESI hold the record under periods nobody has
    # established — and those two do not depend on the period at all. A refusal
    # that names one of three reasons invites the reader to fix that one and
    # expect the record to be released.
    #
    # Order is by what the reader can act on: a date first, then a question they
    # can answer, then a duty that needs somebody to go and read a statute.
    parts: list[str] = []
    longest: date | None = None

    if live:
        longest, rule = max(live, key=lambda pair: pair[0])
        others = len(live) - 1
        also = (" 1 shorter duty also applies." if others == 1
                else f" {others} shorter duties also apply." if others > 1 else "")
        parts.append(
            f"Erasure refused: {rule.statute} ({rule.provision}) requires the "
            f"{rule.duty_holder} to keep {category.label} for "
            f"{rule.period_words} — until {_fmt(longest)}.{also}")

    if unanswerable:
        first = unanswerable[0]
        lead = "Erasure refused: " if not parts else "Separately, "
        parts.append(
            f"{lead}{first.statute} ({first.provision}) measures its period "
            f"from {first.period_words}, and the request did not say which. Ask "
            f"again naming the period the record belongs to.")

    if gaps:
        first = gaps[0]
        more = ("" if len(gaps) == 1
                else f" {len(gaps) - 1} further duty is in the same state."
                if len(gaps) == 2
                else f" {len(gaps) - 1} further duties are in the same state.")
        lead = "Erasure refused: " if not parts else "It is also the case that "
        parts.append(
            f"{lead}{first.statute} ({first.provision}) requires the "
            f"{first.duty_holder} to keep {category.label}, and that period is "
            f"NOT established in this product, so no release date can be given "
            f"for it.{more} Establishing it is a human step — read the "
            f"provision and add it to domain/dpdp/retention.py.")

    if parts:
        if live:
            parts.append("DPDP s. 8(7) does not displace a retention duty "
                         "imposed by another law.")
        return ErasureDecision(
            category=category_key,
            erasable=False,
            # Published only when every duty over this category is both
            # established and answerable. A date beside an unread or unanswered
            # duty reads as "free on this date", and it is not.
            retained_until=longest if not (gaps or unanswerable) else None,
            reason=" ".join(parts),
            live_rules=tuple(r.key for _, r in live),
            gap_rules=tuple(r.key for r in gaps),
        )

    return ErasureDecision(
        category=category_key,
        erasable=True,
        retained_until=None,
        reason=(f"Every statutory retention duty over {category.label} has "
                f"lapsed. Nothing in this position refuses erasure."),
    )


def decision_for_record_date(
    category_key: str,
    record_date: date | None,
    *,
    today: date | None = None,
) -> ErasureDecision:
    """`erasure_decision` for a category anchored to the financial year a RECORD
    belongs to.

    The LATEST record decides: retention runs from the financial year of the
    record, so the most recent one is held longest and is the only one that
    matters to whether the party may go. `None` asks without a period, which
    refuses and says what to ask again with — never silently permits.

    Shared by the customer and vendor deletes so the derivation exists once. The
    payroll delete has its own, because its input is a run month rather than a
    document date.
    """
    fy = ist_fy_label(record_date) if record_date is not None else None
    return erasure_decision(category_key, fy_label=fy, today=today)


def position() -> list[dict]:
    """The whole written position, for publication and for the DPA annexe.

    Rule 14 obliges the means of exercising rights to be published, and a
    retention position is what a notice and a data-processing agreement have to
    annexe. Emitting it from the same structure the refusals are computed from
    is the point: a published table maintained by hand drifts from the code that
    actually refuses."""
    out = []
    for category in _CATEGORIES:
        out.append({
            "category": category.key,
            "label": category.label,
            "holds": category.holds,
            "tables": list(category.tables),
            "rules": [
                {
                    "statute": RULES[k].statute,
                    "provision": RULES[k].provision,
                    "duty_holder": RULES[k].duty_holder,
                    "period": RULES[k].period_words,
                    "period_established": RULES[k].period_established,
                    "confidence": RULES[k].confidence,
                    "sources": list(RULES[k].sources),
                    "note": RULES[k].note,
                }
                for k in category.rules
            ],
        })
    return out
