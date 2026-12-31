"""
Full and final settlement — what an employee is owed when they leave.

WHY THIS IS A MODULE AND NOT A SCREEN

A leaver's last payment is not a payslip with a different date on it. It is a
composition of five or six separate entitlements, each with its own statute, its
own base and its own tax treatment, netted against what the employee owes back:

    salary to the last working day        §17(1), taxable in full
    leave encashment                      §10(10AA) — exempt only on retirement
    gratuity                              Code on Social Security 2020 s.53, relieved under §10(10) (1961 Act) or s.19(1) (2025 Act)
    statutory bonus                       Bonus Act §10/§11, taxable in full
    notice pay recovered                  a deduction, not negative salary
    loans and advances outstanding        a deduction

Getting the composition right matters more than any one component, because the
errors compound in one direction. Every component this module can compute is
computed by the module that owns its statute — gratuity.py, leave_encashment.py,
bonus.py — and this one only adds them up and says what it could not answer.

TWO THINGS IT DELIBERATELY REFUSES TO GUESS

  NOTICE PAY. Whether pay in lieu of notice may be recovered, and how much, is a
  matter of the employment contract and of the standing orders, not of statute.
  It is an input. What this module does assert is that recovery is a DEDUCTION
  from the settlement rather than a reduction of salary — the distinction
  decides the §17(1) figure that reaches Form 16, and netting it off salary
  understates the employee's income and the employer's TDS.

  THE TAX ON THE SETTLEMENT ITSELF. §192 withholding on a final payment needs
  the year's earlier salary and the year's earlier TDS, which is the payroll
  run's job (services/payroll/slip_engine.py, the §192(3) true-up). This module reports the
  taxable and exempt split per component so that the run can withhold on it,
  and computes no tax of its own.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from domain.money_sentence import rupee_text
from domain.tds.provisions import both, provision


# Which line of the salary head a component belongs on. 24Q Annexure II — the
# input TRACES turns into Form 16 Part B — breaks gross salary into §17(1),
# §17(2) and §17(3), and then deducts allowances exempt under §10 with a
# breakup by section. So a component has to know BOTH its gross line and, where
# it has one, the §10 clause that exempts part of it.
HEAD_17_1 = "17(1)"     # salary as defined
HEAD_17_2 = "17(2)"     # perquisites
HEAD_17_3 = "17(3)"     # profits in lieu of salary


@dataclass
class SettlementComponent:
    label: str
    gross_paise: int = 0
    exempt_paise: int = 0
    statute: str = ""
    tax_head: str = HEAD_17_1
    # The §10 clause the exempt part falls under, for the annexure's breakup.
    # Empty where the component has no exemption.
    exempt_section: str = ""

    @property
    def taxable_paise(self) -> int:
        return max(0, self.gross_paise - self.exempt_paise)


@dataclass
class Settlement:
    components: list[SettlementComponent] = field(default_factory=list)
    deductions: list[SettlementComponent] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    #: How each exemption outside gratuity and leave was worked, for the person approving it.
    workings: list[str] = field(default_factory=list)

    @property
    def gross_paise(self) -> int:
        return sum(c.gross_paise for c in self.components)

    @property
    def exempt_paise(self) -> int:
        return sum(c.exempt_paise for c in self.components)

    @property
    def taxable_paise(self) -> int:
        """What belongs in §17(1) for the year. Deductions do NOT reduce this —
        recovering notice pay or a loan does not un-earn the salary."""
        return sum(c.taxable_paise for c in self.components)

    @property
    def deductions_paise(self) -> int:
        return sum(d.gross_paise for d in self.deductions)

    def gross_by_head(self, head: str) -> int:
        """Gross on one line of the salary head — what Annexure II reports."""
        return sum(c.gross_paise for c in self.components if c.tax_head == head)

    def exempt_by_section(self) -> dict:
        """{§10 clause: amount}, for the annexure's exemption breakup."""
        out: dict = {}
        for c in self.components:
            if c.exempt_paise and c.exempt_section:
                out[c.exempt_section] = out.get(c.exempt_section, 0) + c.exempt_paise
        return out

    @property
    def net_payable_paise(self) -> int:
        """What actually leaves the bank. May be negative — an employee who owes
        more than the settlement covers is a real situation, and showing it as
        zero would hide a debt the employer still has to collect."""
        return self.gross_paise - self.deductions_paise


#: The stored exemption keys, and the name each has in `provisions`.
_EXEMPTION_NAMES = {"10(10)": "gratuity_relief", "10(10AA)": "leave_encashment", "10(10B)": "retrenchment_relief",
                    "10(10C)": "voluntary_retirement_relief"}


def paid_on(row: dict) -> str:
    """The day a recorded settlement row's money is taken as paid: the later payment's own day, or the leaving date a settlement is worked on."""
    return str(row.get("later_payment_on") or row.get("leaving_date") or "")[:10]


def exempt_words(exempt_section: str, left_on) -> str:
    """A stored exemption key in the words of the Act of the day the employee left: "10(10AA)" as "§10(10AA)", or section 19(1) of the 2025 Act."""
    name = _EXEMPTION_NAMES.get(str(exempt_section or ""))
    if name is None:
        return f"§{exempt_section}" if exempt_section else ""
    day = date.fromisoformat(str(left_on)[:10]) if left_on else None
    return both(name) if day is None else provision(name, event_date=day)


def head_words(tax_head: str, left_on) -> str:
    """The stored salary-head key the same way: "17(1)" is salary, "17(3)" profits in lieu of it."""
    name = {HEAD_17_1: "salary", HEAD_17_3: "profits_in_lieu"}.get(str(tax_head or ""))
    if name is None:
        return f"§{tax_head}" if tax_head else ""
    day = date.fromisoformat(str(left_on)[:10]) if left_on else None
    return both(name) if day is None else provision(name, event_date=day)


def build(
    *,
    salary_to_last_day_paise: int,
    gratuity=None,
    leave=None,
    bonus=None,
    notice_pay_recovered_paise: int = 0,
    loans_outstanding_paise: int = 0,
    other_recoveries_paise: int = 0,
    left_on: Optional[date] = None,
    in_lieu: Optional[list[SettlementComponent]] = None,
) -> Settlement:
    """Compose a settlement from figures the statute-owning modules produced.

    `gratuity`, `leave` and `bonus` are the results from
    domain/payroll/gratuity.py, leave_encashment.py and bonus.py. Passing None
    for any of them means it does not arise — a resignation at three years has
    no gratuity, and that is not a gap.

    `left_on` decides only which Act's section numbers the lines name. `tax_head` and `exempt_section` are stored keys in the 1961 Act's
    words and never change (domain/tds/provisions.py, "what it does not change"); `exempt_words` is what a person reads.

    `in_lieu` is the other payments for leaving, built by `in_lieu.components` (which imports this module, so it is handed the lines).
    """
    def words(name: str) -> str:
        return both(name) if left_on is None else provision(name, event_date=left_on)

    s = Settlement()

    s.components.append(SettlementComponent(
        label="Salary to last working day",
        gross_paise=max(0, salary_to_last_day_paise),
        statute=words("salary"), tax_head=HEAD_17_1))

    if gratuity is not None:
        # §17(3)(ii) makes a termination payment "profits in lieu of salary".
        # The gross line is 17(3) and the exempt part is deducted under §10(10).
        #
        # §17(3)(ii) excludes "any payment referred to in clause (10) ... of
        # section 10" from the definition, which read at its widest would keep
        # the whole gratuity out of gross rather than only the exempt part. It
        # cannot be read that way — the excess over the §10(10) limit would then
        # escape tax entirely — so it is read as excluding the exempt portion,
        # which is settled practice. Either reading gives the SAME income
        # chargeable; only the presentation differs, and showing the gross with
        # the exemption beside it is what makes the relief visible on a Form 16.
        s.components.append(SettlementComponent(
            label="Gratuity", gross_paise=gratuity.payable_paise,
            exempt_paise=gratuity.exempt_paise,
            statute=gratuity.statute or "Code on Social Security, 2020 section 53",
            tax_head=HEAD_17_3, exempt_section="10(10)"))
        # Among them, which wage it was worked on and on whose word (POST-C-132): the gratuity module says it, so no line is added here.
        s.gaps.extend(gratuity.gaps)

    if leave is not None:
        # §17(1)(va) expressly makes "any payment received by an employee in
        # respect of any period of leave not availed of by him" SALARY — so
        # unlike gratuity this sits on the 17(1) line, not 17(3), and the
        # statute settles it rather than practice.
        s.components.append(SettlementComponent(
            label="Leave encashment", gross_paise=leave.received_paise,
            exempt_paise=leave.exempt_paise, statute=words("leave_as_salary"),
            tax_head=HEAD_17_1, exempt_section="10(10AA)"))
        s.gaps.extend(leave.gaps)

    if bonus is not None:
        s.components.append(SettlementComponent(
            label="Statutory bonus", gross_paise=bonus.payable_paise,
            statute="Code on Wages s.26(1)/(3)", tax_head=HEAD_17_1))
        s.gaps.extend(bonus.gaps)

    s.components.extend(in_lieu or [])

    if notice_pay_recovered_paise:
        s.deductions.append(SettlementComponent(
            label="Notice pay recovered",
            gross_paise=max(0, notice_pay_recovered_paise),
            statute="contract / standing orders — not statute"))
        s.gaps.append(
            "Notice pay is recovered as a DEDUCTION from the settlement, not as "
            "a reduction of salary. Netting it off salary would understate the "
            f"salary figure ({words('salary')}) that reaches the salary certificate, and with it the TDS. Whether it "
            "is recoverable at all is a matter of the contract."
        )

    if loans_outstanding_paise:
        s.deductions.append(SettlementComponent(
            label="Loans and advances outstanding",
            gross_paise=max(0, loans_outstanding_paise)))
    if other_recoveries_paise:
        s.deductions.append(SettlementComponent(
            label="Other recoveries",
            gross_paise=max(0, other_recoveries_paise)))

    if s.net_payable_paise < 0:
        s.problems.append(
            f"The employee owes {rupee_text(-s.net_payable_paise)} more than the "
            f"settlement covers. Nothing is payable, and the balance is a debt to "
            f"be collected separately — it cannot be deducted from a salary that "
            f"has stopped."
        )

    return s
