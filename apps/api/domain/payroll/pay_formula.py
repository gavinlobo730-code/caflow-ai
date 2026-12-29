"""An own pay head worked out by a formula and not typed for each person (POST-B-153; decided 30-11-2026).

WHAT WAS MISSING
    A client's own allowance or deduction was one typed amount a person. "5% of basic", "half of basic, at most Rs 5,000" and "Rs 50 for each day worked" had to be worked out by hand for
    everybody, and again at every increment.

WHAT A FORMULA MAY SAY, AND WHY SO LITTLE
    The four operations, brackets, a percentage ("12% of basic" is "12% * basic"), min, max, round and if. It reads the fixed parts of the person's pay for a full month and the month's days,
    and nothing else. It does not read another pay head, so no order of working has to be guessed and no two can go round in a circle. It divides only by a number or by the working days,
    so nothing is ever divided by a nil pay. It never multiplies one amount of money by another. A text that is not one of these is refused where it is typed, in words.

    A formula gives the FULL month's amount, and the head's own answer decides whether unpaid days cut it. One that counts the days paid has cut it already, so the two may not be together.
    An answer below nil is nil. It is worked in exact fractions and rounded once, to the paisa, a half upwards.

It starts from a salary month and runs until another begins, so changing one restates no earlier month. A released payslip keeps what it paid (`pay_heads`).

# Every amount is integer paise. Nothing here uses floating point.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Iterable, Mapping, Optional

from domain.money_sentence import rupee_text
from domain.payroll.salary_structure import percent_of

#: Every name a formula may use, and what the screen says it is.
NAMES: dict[str, str] = {
    "basic": "Basic pay",
    "da": "Dearness allowance",
    "hra": "House rent allowance",
    "lta": "Leave travel allowance",
    "medical": "Medical allowance",
    "special": "Special allowance",
    "other": "Other allowances",
    "gross": "All of the fixed pay above together",
    "days_paid": "Days of the month the person is paid for",
    "working_days": "Working days of the month",
}
DAYS = frozenset({"days_paid", "working_days"})
FUNCTIONS = ("min", "max", "round", "if")
MOST_CHARACTERS = 200
_MOST_PARTS = 80
#: A number longer than this in a formula for one person's month is a slip of the hand; past it the text is refused.
_MOST_A_NUMBER = 1_00_00_000

EXAMPLES = ("5% of basic", "min(50% of basic, 5000)", "50 * days_paid", "if(gross > 50000, 1000, 500)")
HOW = ("Use + - * / and brackets, a percentage such as 5% of basic, and min(a, b), max(a, b), round(a) or if(a > b, c, d). Amounts are in rupees for a full month, and an answer below nil "
       "is nil. Write numbers without commas: a comma parts the figures inside min, max and if.")
CUT_TWICE = ("This formula counts the days paid, so unpaid days have cut it already. Change the pay head so that it is not also cut by unpaid days, or leave the days out of the formula.")


class FormulaError(ValueError):
    """The text is not a formula. Its words are for the person who typed it."""


@dataclass(frozen=True)
class Days:
    """The month's days as the payslip takes them. A month nobody has entered is a full one, on the payslip's own twenty-six."""
    paid: int = 26
    working: int = 26

    @staticmethod
    def of(slip: Optional[Mapping[str, Any]]) -> "Days":
        working = max(1, int((slip or {}).get("working_days") or 26))
        return Days(working - min(max(0, int((slip or {}).get("lop_days") or 0)), working), working)


#: The payslip's own month where nobody has entered attendance.
FULL_MONTH = Days()


def pay_of(emp: Mapping[str, Any], days: Days = FULL_MONTH) -> dict[str, Fraction]:
    """What each name stands for, for one person: rupees of a full month's fixed pay, and the days."""
    basic = int(emp.get("basic_paise") or 0)
    parts = {"basic": basic, "da": percent_of(basic, emp.get("da_percent")), "hra": percent_of(basic, emp.get("hra_percent")), "lta": int(emp.get("lta_paise") or 0),
             "medical": int(emp.get("medical_paise") or 0), "special": int(emp.get("special_allowance_paise") or 0), "other": int(emp.get("other_allowances_paise") or 0)}
    rupees = {k: Fraction(v, 100) for k, v in parts.items()}
    return {**rupees, "gross": sum(rupees.values(), Fraction(0)), "days_paid": Fraction(days.paid), "working_days": Fraction(days.working)}


# ── Reading the text ─────────────────────────────────────────────────────────

_PART = re.compile(r"\s*(?:(?P<number>\d+(?:\.\d+)?)|(?P<word>[A-Za-z_]+)|(?P<sign><=|>=|[-+*/%(),<>=]))")


def _parts(text: str) -> list[tuple[str, str]]:
    out, at, end = [], 0, len(text.rstrip())
    while at < end:
        found = _PART.match(text, at)
        if not found:
            raise FormulaError(f"\"{text[at:].strip()[:1]}\" cannot be in a formula. {HOW}")
        out.append((str(found.lastgroup), found.group(str(found.lastgroup)).lower()))
        at = found.end()
    if len(out) > _MOST_PARTS:
        raise FormulaError("This formula is too long. Make it shorter, or use two pay heads.")
    return out


class _Reader:
    """One pass over the parts, each rule a method. What it makes is a tree of tuples: ("number", x), ("name", n), (sign, a, b), ("min", [..]), ("if", sign, a, b, c, d)."""

    def __init__(self, parts: list[tuple[str, str]]):
        self.parts, self.at = parts, 0

    def next(self) -> tuple[str, str]:
        return self.parts[self.at] if self.at < len(self.parts) else ("end", "")

    def take(self, *wanted: str) -> Optional[str]:
        kind, text = self.next()
        if kind != "number" and text in wanted and text:
            self.at += 1
            return text
        return None

    def need(self, sign: str, where: str) -> None:
        if not self.take(sign):
            raise FormulaError(f"A \"{sign}\" is missing {where}.")

    def whole(self) -> tuple:
        tree = self.sum()
        kind, text = self.next()
        if kind != "end":
            raise FormulaError("A percentage is written before what it is of, such as 5% of basic." if text == "%" else f"\"{text}\" is not expected there. {HOW}")
        return tree

    def sum(self) -> tuple:
        left = self.product()
        while sign := self.take("+", "-"):
            left = (sign, left, self.product())
        return left

    def product(self) -> tuple:
        left = self.one_part()
        while sign := self.take("*", "/", "of"):
            right = self.one_part()
            if sign == "/":
                if not (right == ("name", "working_days") or (right[0] == "number" and right[1] > 0)):
                    raise FormulaError("Divide only by a number above nil or by working_days.")
            elif _is_money(left) and _is_money(right):
                raise FormulaError("One amount of pay cannot be multiplied by another. Use a number or a percentage.")
            left = ("/" if sign == "/" else "*", left, right)
        return left

    def one_part(self) -> tuple:
        if self.take("-"):
            return ("-", ("number", Fraction(0)), self.one_part())
        if self.take("("):
            inside = self.sum()
            self.need(")", "after what is in brackets")
            return inside
        kind, text = self.next()
        self.at += 1
        if kind == "number":
            return self.number(text)
        if kind != "word":
            raise FormulaError("The formula stops before it is finished." if kind == "end" else f"\"{text}\" is not expected there. {HOW}")
        if text in FUNCTIONS:
            return self.function(text)
        if text not in NAMES:
            raise FormulaError(f"\"{text}\" is not one of the names a formula can use: {', '.join(NAMES)}.")
        return ("name", text)

    def number(self, text: str) -> tuple:
        value = Fraction(text)
        if value > _MOST_A_NUMBER:
            raise FormulaError(f"{text} is more than one crore. Check the number.")
        return ("number", value / 100 if self.take("%") else value)

    def function(self, name: str) -> tuple:
        self.need("(", f"after {name}")
        if name == "if":
            left, sign = self.sum(), self.take("<=", ">=", "<", ">", "=")
            if not sign:
                raise FormulaError("Write if(a > b, c, d): the amount is c where a is more than b, and d where it is not.")
            right = self.sum()
            self.need(",", "in if(a > b, c, d)")
            yes = self.sum()
            self.need(",", "in if(a > b, c, d)")
            tree: tuple = ("if", sign, left, right, yes, self.sum())
        else:
            given = [self.sum()]
            while self.take(","):
                given.append(self.sum())
            if (len(given) != 1) if name == "round" else (len(given) < 2):
                raise FormulaError("round takes one figure, such as round(5% of basic)." if name == "round" else f"{name} takes two figures or more, such as {name}(5% of basic, 5000).")
            tree = (name, given)
        self.need(")", f"at the end of {name}")
        return tree


def _inside(tree: tuple) -> Iterable[tuple]:
    yield tree
    for part in tree[1:]:
        for one in (part if isinstance(part, list) else [part]):
            if isinstance(one, tuple):
                yield from _inside(one)


def _names(tree: tuple) -> set[str]:
    return {t[1] for t in _inside(tree) if t[0] == "name"}


def _is_money(tree: tuple) -> bool:
    return bool(_names(tree) - DAYS)


def read(text: Optional[str]) -> tuple:
    """The formula as a tree, or `FormulaError` in words."""
    clean = (text or "").strip()
    if not clean:
        raise FormulaError("Write the formula.")
    if len(clean) > MOST_CHARACTERS:
        raise FormulaError(f"A formula is {MOST_CHARACTERS} characters at most.")
    tree = _Reader(_parts(clean)).whole()
    if not _names(tree):
        raise FormulaError("This formula reads nothing of the person's pay or days, so it is one amount for everybody. Give the pay head as an amount.")
    return tree


def counts_days(text: str) -> bool:
    return "days_paid" in _names(read(text))


# ── Working it out ───────────────────────────────────────────────────────────

_COMPARE = {"<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b, "=": lambda a, b: a == b}


def _half_up(x: Fraction) -> int:
    return (2 * x.numerator + x.denominator) // (2 * x.denominator)


def _value(tree: tuple, pay: Mapping[str, Fraction]) -> Fraction:
    kind = tree[0]
    if kind == "number":
        return tree[1]
    if kind == "name":
        return pay[tree[1]]
    if kind == "if":
        _, sign, left, right, yes, no = tree
        return _value(yes if _COMPARE[sign](_value(left, pay), _value(right, pay)) else no, pay)
    if kind in ("min", "max", "round"):
        given = [_value(t, pay) for t in tree[1]]
        return Fraction(_half_up(given[0])) if kind == "round" else (min if kind == "min" else max)(given)
    a, b = _value(tree[1], pay), _value(tree[2], pay)
    return {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b, "/": lambda: a / b}[kind]()


def work_out(text: str, pay: Mapping[str, Fraction], *, most_paise: int) -> tuple[int, str]:
    """(the full month's paise, what is wrong with it or ""). Past `most_paise` nothing is paid and the sentence says so: a slip in a formula reaches everybody who has the head."""
    try:
        paise = max(0, _half_up(_value(read(text), pay) * 100))
    except FormulaError as e:
        return 0, str(e)
    if paise > most_paise:
        return 0, f"The formula works out to {rupee_text(paise)} a month, which is more than one crore, so nothing was taken from it. Check the formula."
    return paise, ""


def for_the_screen() -> dict:
    return {"how": HOW, "examples": list(EXAMPLES), "names": [{"name": k, "what": v} for k, v in NAMES.items()]}
