"""A client's own pay heads: allowances and deductions its payroll has beside the fixed ones (POST-A-086).

WHAT WAS MISSING
    The employee master has basic, HRA, DA and four fixed amounts. A shift allowance, a canteen deduction or a co-operative society's instalment had nowhere to
    go: the first was typed into "other allowances" and lost its name, and the other two were left to a journal somebody remembered to pass.

AN EARNING ANSWERS WHAT IT IS, AND THE LAW'S QUESTIONS FOLLOW
    Section 2(88) of the Code on Social Security, 2020 counts "all remuneration" as wages and leaves out eleven things by name, (a) to (k). `EARNINGS` is the
    ones a monthly head can be. Its answers for provident fund and ESI are PROPOSED from the clause and kept as the CA saved them, because whether a payment
    is what its name says is a fact about the employment. A head left out of wages under (a) to (i) still counts toward the one-half in that section's first
    proviso, so it goes into the same test house rent allowance does (`wage_base`). Before 21-11-2025 provident fund was on basic pay and dearness allowance
    alone (EPF Act, section 6), so no head of this kind was ever in it, whatever its flag; ESI was on what the flag says.

    It is salary for income tax (section 17(1); section 16 of the 2025 Act) unless the CA says it is only what the person spent on the job.

A DEDUCTION MUST BE ONE THE CODE ON WAGES ALLOWS
    Section 18(2) lists the only purposes a deduction may be made for, and section 18(3) limits all of them together to half of the wages of the wage period.
    `DEDUCTIONS` is the purposes that recur every month and that payroll does not already work out by itself. So a head is taken after provident fund, ESI,
    professional tax, income tax, the welfare fund and a loan's instalment, out of what is left of that half, and never below nil. What could not be taken is
    kept on the payslip and added to the next month's where the head says so: rule 13 of the Code on Wages (Central) Rules, 2026 carries the excess to "the
    succeeding wage period". Those are the Central Government's rules; a State's own may differ, which is why it is the head's own answer.

A RELEASED MONTH IS NOT RESTATED
    What a month paid and took is kept on its payslip, name and all (`payroll_slips.own_heads`). A head's flags, a person's amount and the head itself can
    change or go; the payslip of a released month says what it said.

# Every amount is integer paise. Nothing here uses floating point.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Callable, Iterable, Mapping, Optional

from domain.money_sentence import rupee_text
from domain.payroll import pay_formula
from domain.payroll.contribution_rate import month_words
from domain.payroll.one_time_earnings import governed_by_code

EARNING, DEDUCTION = "earning", "deduction"
SIDES = (EARNING, DEDUCTION)

#: The Code on Wages, 2019 (S.O. 5322(E), stored) commenced on this day. Its limit on deductions is applied to a month that ends on or after it.
LIMIT_BPS = 5000


@dataclass(frozen=True)
class Nature:
    key: str
    label: str
    rule: str               # what the text says of it, for the screen
    pf_wages: bool = False
    esi_wages: bool = False
    taxable: bool = True


def _left_out(clause: str, words: str) -> str:
    return (f"Section 2(88)({clause}) of the Code on Social Security leaves out \"{words}\", so it is not wages for provident fund or ESI. It still counts toward "
            "the one-half in that section's first proviso.")


EARNINGS: dict[str, Nature] = {n.key: n for n in (
    Nature("regular", "A regular allowance", "Section 2(88) of the Code on Social Security counts \"all remuneration\" as wages unless one of its clauses names it, and "
           "none names a regular allowance such as a shift allowance. So it is wages for provident fund and ESI.", True, True),
    Nature("conveyance", "A conveyance or travelling allowance", _left_out("d", "any conveyance allowance or the value of any travelling concession")),
    Nature("special_expenses", "A sum for expenses the job makes a person bear", _left_out(
        "e", "any sum paid to the employed person to defray special expenses entailed on him by the nature of his employment")),
    Nature("house_rent", "A house rent allowance beside HRA", _left_out("f", "house rent allowance")),
    Nature("overtime", "An overtime allowance", _left_out("h", "any overtime allowance")),
    Nature("commission", "A commission", _left_out("i", "any commission payable to the employee")),
)}

_18_2 = "Section 18(2)({c}) of the Code on Wages allows {w}."
DEDUCTIONS: dict[str, Nature] = {n.key: n for n in (
    Nature("house", "House accommodation the employer supplies", _18_2.format(c="d", w="deductions for house-accommodation supplied by the employer")),
    Nature("amenity", "An amenity or service the employer supplies, such as a canteen or transport",
           _18_2.format(c="e", w="deductions for the amenities and services the Government has authorised, up to their value")),
    Nature("approved_loan", "A loan for house-building or another approved purpose",
           _18_2.format(c="g", w="recovery of loans granted for house-building or other purposes approved by the Government, with the interest due")),
    Nature("court_order", "A deduction a court or authority ordered", _18_2.format(c="h", w="deductions required to be made by order of a court or other authority")),
    Nature("insurance", "A health insurance or other social security scheme",
           _18_2.format(c="i", w="subscriptions to a social security fund or scheme constituted by law, health insurance included")),
    Nature("cooperative", "A payment to a co-operative society", _18_2.format(c="j", w="deductions for payment of a co-operative society")),
    Nature("trade_union", "A trade union's membership fee",
           _18_2.format(c="k", w="a registered trade union's fees and contribution, with the employee's written authorisation")),
    Nature("relief_fund", "A contribution to the Prime Minister's National Relief Fund",
           _18_2.format(c="o", w="a contribution to the Prime Minister's National Relief Fund or another notified fund, with the employee's written authorisation")),
)}

NATURES: dict[str, dict[str, Nature]] = {EARNING: EARNINGS, DEDUCTION: DEDUCTIONS}

NOT_A_MONTHLY_HEAD = ("A fine and the recovery of a loss are made case by case, after the person has been heard (sections 19 and 21 of the Code on Wages), so neither "
                      "is a monthly head. An advance is recorded as a loan.")
LIMIT_WORDS = ("Taken after provident fund, ESI, professional tax, income tax, the welfare fund and any loan. All deductions of a month together may not pass half "
               "of its wages (section 18(3) of the Code on Wages).")
CARRY_WORDS = ("What cannot be taken in a month is added to the next. Rule 13 of the Central Rules says so; a State's own rules may differ.")


def for_the_screen() -> dict:
    return {
        "earning_natures": [_shown(n) for n in EARNINGS.values()], "deduction_natures": [_shown(n) for n in DEDUCTIONS.values()],
        "deduction_note": LIMIT_WORDS, "carry_note": CARRY_WORDS, "not_a_head": NOT_A_MONTHLY_HEAD, "formula": pay_formula.for_the_screen(),
    }


def _shown(n: Nature) -> dict:
    return {"key": n.key, "label": n.label, "rule": n.rule, "pf_wages": n.pf_wages, "esi_wages": n.esi_wages, "taxable": n.taxable}


# ── A head, at the door ──────────────────────────────────────────────────────

_NAME = re.compile(r"^[^\W_][\w &/().,'-]{1,59}$")
#: The names the payslip already prints. A head called one of them would put two lines of one name on it.
FIXED_NAMES = frozenset({"basic", "hra", "house rent allowance", "dearness allowance", "da", "lta", "medical allowance", "special allowance", "other allowances",
                         "bonus / incentive / arrears", "provident fund (employee)", "esi (employee)", "professional tax", "labour welfare fund", "tds on salary",
                         "loan / advance recovery", "gross salary", "net pay", "total deductions"})


def not_said(side: str, follows_attendance: Optional[bool], carries_forward: Optional[bool]) -> Optional[str]:
    """What a head has to say of itself and does not (POST-A-998): pay is worked out on it every month, and the client's own rule is the only thing that answers it."""
    if side == EARNING and follows_attendance is None:
        return "Say whether this pay head is cut by unpaid days, or paid whole whatever the attendance."
    if side == DEDUCTION and carries_forward is None:
        return "Say whether what a month cannot take is added to the next month."
    return None


def problems(*, name: str, side: str, nature: str, pf_wages: bool, esi_wages: bool, taxable: bool, taken: Iterable[str]) -> list[str]:
    """Every problem with a head somebody typed, in sentences. `taken` is the names the client's other heads have."""
    out = []
    clean = " ".join((name or "").split())
    if not _NAME.match(clean):
        out.append("Give the pay head a name of 2 to 60 characters, starting with a letter or a number: it is printed on the payslip.")
    elif clean.lower() in FIXED_NAMES:
        out.append(f"\"{clean}\" is a line the payslip already has. Give this pay head a name of its own.")
    elif clean.lower() in {" ".join(t.split()).lower() for t in taken}:
        out.append(f"This client already has a pay head called \"{clean}\".")
    if nature not in NATURES.get(side, {}):
        out.append("Say what this pay head is, from the list for its kind.")
    elif side == DEDUCTION and (pf_wages or esi_wages):
        out.append("A deduction is not wages. Clear the provident fund and ESI answers.")
    elif side == EARNING and not taxable and nature != "special_expenses":
        out.append("Only a sum for expenses the job makes a person bear can be left out of salary for income tax.")
    return out


# ── A month ──────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Held:
    """One head as one person has it in one month: the full month's amount, and for a deduction what an earlier month could not take."""
    head_id: str
    name: str
    side: str
    nature: str
    amount_paise: int
    pf_wages: bool = False
    esi_wages: bool = False
    taxable: bool = True
    follows_attendance: bool = True
    carries_forward: bool = True
    brought_paise: int = 0
    #: Where the amount is worked out from the person's pay (`pay_formula`), and what is wrong with the outcome, if anything.
    formula: str = ""
    problem: str = ""


def held_by(emp: Mapping, days: pay_formula.Days = pay_formula.FULL_MONTH) -> tuple[Held, ...]:
    """What was put on the employee's row by `put_on`. Every computation reads the heads from there, so none has to be told of them separately.

    A head with a formula is worked out HERE, from the pay on the same row, so a revision merged over the row moves it. `days` are the month's; without them it is a full month."""
    held = tuple(emp.get(ON_THE_ROW) or ())
    if not any(h.formula for h in held):
        return held
    pay = pay_formula.pay_of(emp, days)
    return tuple(_worked_out(h, pay) if h.formula else h for h in held)


def _worked_out(h: Held, pay: Mapping) -> Held:
    paise, problem = pay_formula.work_out(h.formula, pay, most_paise=MOST_A_MONTH_PAISE)
    return replace(h, amount_paise=paise, problem=problem)


#: Where one month's heads travel: on the employee's row, beside basic pay and the fixed allowances, which are what they are read with.
ON_THE_ROW = "own_pay_heads"


def put_on(emp: Mapping, held: Optional[Iterable[Held]]) -> dict:
    return {**emp, ON_THE_ROW: tuple(held or ())}


@dataclass(frozen=True)
class Earned:
    """The month's own earnings, in the figures each statutory base takes. `lines` is what the payslip keeps."""
    total_paise: int = 0
    pf_wages_paise: int = 0
    esi_wages_paise: int = 0
    not_taxable_paise: int = 0
    lines: tuple[dict, ...] = field(default_factory=tuple)

    @property
    def pf_excluded_paise(self) -> int:
        return self.total_paise - self.pf_wages_paise

    @property
    def esi_excluded_paise(self) -> int:
        return self.total_paise - self.esi_wages_paise


NOTHING_EARNED = Earned()


def _line(h: Held, amount: int, **more) -> dict:
    return {"head_id": h.head_id, "name": h.name, "side": h.side, "nature": h.nature, "amount_paise": amount, "recorded_paise": h.amount_paise,
            "pf_wages": h.pf_wages, "esi_wages": h.esi_wages, "taxable": h.taxable, **({"formula": h.formula} if h.formula else {}),
            **({"problem": h.problem} if h.problem else {}), **more}


def earned(heads: Optional[Iterable[Held]], prorate: Callable[[int], int] = int) -> Earned:
    """The earnings among `heads`. `prorate` is the payslip's own attendance arithmetic, used where the head follows attendance."""
    lines, total, pf, esi, exempt = [], 0, 0, 0, 0
    for h in heads or ():
        if h.side != EARNING or (h.amount_paise <= 0 and not h.problem):
            continue
        amount = prorate(h.amount_paise) if h.follows_attendance else h.amount_paise
        lines.append(_line(h, amount))
        total += amount
        pf += amount if h.pf_wages else 0
        esi += amount if h.esi_wages else 0
        exempt += 0 if h.taxable else amount
    return Earned(total, pf, esi, exempt, tuple(lines)) if lines else NOTHING_EARNED


#: What the second proviso to section 2(y) does not put back: (e) and (i). A bonus or a commission paid once is left out by its own row.
_NOT_WAGES_FOR_PAYMENT = frozenset({"special_expenses", "commission"})


def payment_wages_paise(slip: Mapping) -> int:
    """The wages of the month that section 18(3)'s half is taken of.

    NOT the provident fund wage. The second proviso to section 2(y) of the Code on Wages says that "for the purpose of payment of wages, the emoluments specified in
    clauses (d), (f), (g) and (h) shall be taken for computation of wage", and section 18 is in the chapter on payment of wages: so house rent, conveyance, the
    travelling concession and overtime count here. What is left out is a bonus, a commission and a sum for the job's expenses. Overtime paid ONCE is left out
    too, because the slip does not keep it apart from a commission: the half is then lower than it could be and never higher."""
    once_left_out = int(slip.get("one_time_earnings_paise") or 0) - int(slip.get("one_time_pf_wages_paise") or 0)
    own_left_out = sum(int(x.get("amount_paise") or 0) for x in slip.get("own_heads") or []
                       if x.get("side") == EARNING and x.get("nature") in _NOT_WAGES_FOR_PAYMENT and not x.get("pf_wages"))
    return max(0, int(slip.get("gross_paise") or 0) - once_left_out - own_left_out)


def room_paise(slip: Mapping, month: str) -> int:
    """What the month's own deductions can take: what is left of the pay, and from 21-11-2025 what is left of half the wages (section 18(3))."""
    left = max(0, int(slip.get("net_paise") or 0))
    if not governed_by_code(month):
        return left
    taken = int(slip.get("gross_paise") or 0) - int(slip.get("net_paise") or 0)
    return min(left, max(0, payment_wages_paise(slip) * LIMIT_BPS // 10_000 - taken))


def with_deductions(slip: Mapping, heads: Optional[Iterable[Held]], *, month: str) -> dict:
    """The slip with the person's own deductions in it. They are taken in the order given, out of `room_paise`; `said_of` says what was not."""
    out = dict(slip)
    lines = list(slip.get("own_heads") or [])
    room, total = room_paise(slip, month), 0
    for h in heads or ():
        asked = h.amount_paise + h.brought_paise if h.side == DEDUCTION else 0
        if asked <= 0 and not (h.problem and h.side == DEDUCTION):
            continue
        given = min(asked, room)
        room, total = room - given, total + given
        lines.append(_line(h, given, asked_paise=asked, not_taken_paise=asked - given, carries_forward=h.carries_forward))
    out.update(own_heads=lines, own_deductions_paise=total, net_paise=int(slip.get("net_paise") or 0) - total)
    return out


def said_of(slip: Mapping, *, who: str, month: str) -> list[str]:
    """What a run says of a payslip's own deductions, read off the slip, so the draft and the release say the same."""
    out = []
    for x in all_lines(slip):
        if x.get("problem"):
            out.append(f"{who}, {month_words(month)}: {x.get('name')} is nil on the payslip. {x['problem']}")
        missed = int(x.get("not_taken_paise") or 0)
        if missed <= 0:
            continue
        half = " All deductions of a month together may not pass half of its wages (section 18(3) of the Code on Wages)." if governed_by_code(month) else ""
        what = "What is left is added to the next month's." if x.get("carries_forward") else ("This pay head does not carry it to the next month, so recover it "
                                                                                             "another way.")
        out.append(f"{who}, {month_words(month)}: {rupee_text(int(x.get('amount_paise') or 0))} of {rupee_text(int(x.get('asked_paise') or 0))} for {x.get('name')} was "
                   f"deducted, because the month's pay has no more room for it.{half} {what}")
    return out


def _signature(rows: Iterable[tuple]) -> list[tuple]:
    return sorted(tuple(str(v) for v in r) for r in rows)


def changed_since(slip: Mapping, held: Iterable[Held], *, who: str, month: str) -> list[str]:
    """The sentence for a slip whose heads or amounts are no longer what is recorded, or none. A name alone is not a change of what was paid."""
    kept = _signature((x.get("head_id"), x.get("recorded_paise"), bool(x.get("pf_wages")), bool(x.get("esi_wages")), bool(x.get("taxable", True)))
                      for x in all_lines(slip) if int(x.get("recorded_paise") or 0) > 0)
    now = _signature((h.head_id, h.amount_paise, h.pf_wages, h.esi_wages, h.taxable) for h in held if h.amount_paise > 0)
    if kept == now:
        return []
    return [f"{who}, {month_words(month)}: the pay heads recorded for this person, or what one of them counts for, changed after the payslip was worked out. "
            "Recompute the run before releasing it."]


def all_lines(slip: Mapping) -> list[dict]:
    """Every own line a stored payslip keeps, one that paid or took nothing included. What is not a list of lines is read as none."""
    kept = slip.get("own_heads")
    return [dict(x) for x in kept if isinstance(x, Mapping)] if isinstance(kept, (list, tuple)) else []


def lines_of(slip: Mapping, side: str) -> list[dict]:
    """The person's own lines of one side that paid or took something, as a payslip prints them."""
    return [x for x in all_lines(slip) if x.get("side") == side and int(x.get("amount_paise") or 0)]


def left_over(slips: Iterable[tuple[str, Mapping]]) -> dict[str, dict[str, int]]:
    """{employee: {head: what its last payslip could not take}} from (month, slip) pairs of released months, the last line for a head deciding."""
    last: dict[tuple[str, str], tuple[str, int]] = {}
    for month, slip in slips:
        for x in all_lines(slip):
            key = (str(slip.get("employee_id")), str(x.get("head_id")))
            if x.get("side") == DEDUCTION and (key not in last or last[key][0] < month):
                last[key] = (month, int(x.get("not_taken_paise") or 0) if x.get("carries_forward") else 0)
    out: dict[str, dict[str, int]] = {}
    for (employee, head), (_, paise) in last.items():
        if paise > 0:
            out.setdefault(employee, {})[head] = paise
    return out


# ── What a person has, and from when ─────────────────────────────────────────

_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def is_month(text: Optional[str]) -> bool:
    return bool(_MONTH.match(text or ""))


def in_force(rows: Iterable[Mapping], month: str) -> dict[str, Mapping]:
    """{head: the amount that runs in `month` ("YYYY-MM")} of one person's rows. The latest to have begun decides, and one that has ended leaves nothing, so a
    change is a new row and taking it away brings the one before it back."""
    latest: dict[str, Mapping] = {}
    for r in sorted((r for r in rows if str(r.get("from_month") or "") <= month), key=lambda r: str(r["from_month"])):
        latest[str(r.get("head_id"))] = r
    return {head: r for head, r in latest.items() if not r.get("last_month") or str(r["last_month"]) >= month}


def held_from(rows: Iterable[Mapping], heads: Mapping[str, Mapping], month: str, brought: Optional[Mapping[str, int]] = None,
              formulas: Optional[Mapping[str, str]] = None) -> list[Held]:
    """`rows` are one person's amounts and `heads` the client's heads by id. In the order the heads were made, which is the order deductions are taken. A row with no amount is worked out
    by the head's own formula for the month, from `formulas`.

    A deduction that has ended is still here while an earlier month's shortfall of it is owed: rule 13 carries that forward whether or not the head goes on."""
    running = in_force(rows, month)
    amounts = {head: int(r["amount_paise"]) for head, r in running.items() if r.get("amount_paise") is not None}
    by_formula = {head: str((formulas or {}).get(head) or "") for head, r in running.items() if r.get("amount_paise") is None}
    owed = brought or {}
    out = []
    for i in sorted(heads, key=lambda k: (str(heads[k].get("created_at") or ""), k)):
        h = heads[i]
        carries = bool(h.get("carries_forward", True)) and h.get("side") == DEDUCTION
        held = Held(head_id=str(h["id"]), name=str(h["name"]), side=str(h["side"]), nature=str(h["nature"]), amount_paise=amounts.get(str(i), 0),
                    pf_wages=bool(h.get("pf_wages")), esi_wages=bool(h.get("esi_wages")), taxable=bool(h.get("taxable", True)),
                    follows_attendance=bool(h.get("follows_attendance", True)), carries_forward=carries, brought_paise=int(owed.get(str(i), 0)) if carries else 0,
                    formula=by_formula.get(str(i), ""))
        if held.amount_paise > 0 or held.brought_paise > 0 or held.formula:
            out.append(held)
    return out


# ── An amount, at the door ───────────────────────────────────────────────────

#: An amount typed in lakhs by mistake for a month. Nothing in law sets it; past it the screen asks for the figure again.
MOST_A_MONTH_PAISE = 1_00_00_000_00


def formula_in_force(rows: Iterable[Mapping], month: str) -> dict[str, str]:
    """{head: the formula that works out `month`}: the latest to have begun."""
    return {str(r["head_id"]): str(r["formula"]) for r in sorted((r for r in rows if str(r.get("from_month") or "") <= month), key=lambda r: str(r["from_month"]))}


def amount_problems(*, amount_paise: Optional[int], from_month: str, last_month: Optional[str]) -> list[str]:
    """`amount_paise` of None is the head's own formula, which the caller has checked is there."""
    out = []
    if amount_paise is None:
        pass
    elif amount_paise <= 0:
        out.append("Give an amount a month of more than nil. To stop a pay head, end it.")
    elif amount_paise > MOST_A_MONTH_PAISE:
        out.append(f"{rupee_text(amount_paise)} a month is more than one crore. Check the amount.")
    if not is_month(from_month):
        out.append("Say the first salary month it applies to.")
    elif last_month and (not is_month(last_month) or last_month < from_month):
        out.append("The last month must be a month on or after the first.")
    return out

