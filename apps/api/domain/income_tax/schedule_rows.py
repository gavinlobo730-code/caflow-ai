"""One row of a return's schedule, and the box each figure of it goes in (POST-B-128).

WHAT WAS WRONG

    The keying sheet (`keying_sheet.py`) placed the totals Part B-TI carries and left the insides of Schedule HP and Schedule CG
    alone, because they take a row for each house and each asset and the payload held none: "an aggregate written into a row
    field" is the right value in the wrong box. The house-property worksheet (migration 455) and the capital-gains register have
    held the rows since, so a CA was copying them by hand from one screen of this product into the Department's utility.

WHAT THIS IS

    The boxes and nothing else. `Schedule` knows one form of one year; `put` takes a figure in WHOLE RUPEES and the names the box
    goes by, and places it in the first of them the DEPARTMENT'S OWN SCHEMA has. The forms spell one box several ways
    (`LTCGonImmvblPrprty` on ITR-2, `CapgainonAssets` on ITR-3) and re-spell it between years, so the names are asked for and never
    assumed: a box no name finds is listed as having no box, and is not put somewhere near.

RUPEES ARE ROUNDED ONCE, AT THE FIGURES A PERSON TYPES

    The utility re-adds every total from the figures above it and refuses a sheet that does not add up (the Department's validation
    rules for ITR-3, AY 2026-27, rules 210 to 221 and 366 to 408). So the sub-totals are worked here from the ROUNDED figures, the
    way the printed form words them, and are not each rounded from a paisa figure of their own.

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT to the Income Tax Portal
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Iterable, Optional, Union

from domain.day_text import day_text
from domain.income_tax.itr_schema import SCHEMA_FILES_BY_YEAR, SchemaUnavailable, resolve
from domain.money_text import percent_text


def rupees(paise: int) -> int:
    """Whole rupees, half away from zero: the conversion `itr_json` makes for every other figure on the sheet."""
    sign = -1 if paise < 0 else 1
    return sign * ((abs(int(paise)) + 50) // 100)


def part_of(amount: int, bps: int) -> int:
    """`bps` ten-thousandths of a whole-rupee figure, to the nearest rupee, half away from zero."""
    sign = -1 if amount < 0 else 1
    return sign * ((abs(amount) * bps + 5_000) // 10_000)


def no_layout_for(form: str, assessment_year: str, title: str) -> Optional[dict]:
    """The answer for a year whose file layout is not held: a missing layout is not a form that has no such schedule."""
    if form in SCHEMA_FILES_BY_YEAR.get(assessment_year, {}):
        return None
    return {"title": title, "blocks": [], "to_key": [], "says": [
        "The Department's file layout of this form for this year is not held here, so no box can be named for these rows. Key them from the worksheet and "
        "the register."]}


@dataclass
class Block:
    """One row of a schedule: what it is of, its boxes, and what a person has to know about it."""
    title: str
    boxes: list[dict] = field(default_factory=list)
    says: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"title": self.title, "boxes": self.boxes, "says": self.says}


class Schedule:
    """One schedule of one form of one year, asked of the Department's schema as it is filled."""

    def __init__(self, form: str, assessment_year: str, title: str, roots: Iterable[str]):
        self.form, self.assessment_year, self.title = form, assessment_year, title
        self._forms_root = f"ITR.{form.replace('-', '')}"
        self.root = self._first(self._forms_root, roots)
        self.blocks: list[Block] = []
        self.to_key: list[str] = []
        self.says: list[str] = []

    # ── asking the schema ──

    def leaf(self, path: str) -> Optional[dict]:
        try:
            return resolve(self.form, path, self.assessment_year)
        except SchemaUnavailable:
            return None

    def _first(self, prefix: str, names: Iterable[str]) -> Optional[str]:
        for name in names:
            path = f"{prefix}.{name}"
            if self.leaf(path) is not None:
                return path
        return None

    def under(self, *names: str) -> Optional[str]:
        """The full path of the first of these the schedule has, or None."""
        return self._first(self.root, names) if self.root else None

    def on_the_form(self, *names: str) -> Optional[str]:
        """The same question, asked of the whole form."""
        return self._first(self._forms_root, names)

    # ── filling it ──

    def block(self, title: str) -> Block:
        made = Block(title)
        self.blocks.append(made)
        return made

    def put(self, block: Block, at: Optional[str], label: str, names: Union[str, tuple[str, ...]], amount: int) -> bool:
        """A figure in whole rupees. False, and nothing placed, where the form has no such box or the box takes no figure."""
        path = self._first(at, (names,) if isinstance(names, str) else names) if at else None
        leaf = self.leaf(path) if path else None
        if leaf is None or leaf.get("type") not in ("integer", "number"):
            return False
        block.boxes.append({"label": label, "json_path": path, "amount_rupees": amount, "text": None})
        return True

    def word(self, block: Block, at: Optional[str], label: str, names: Union[str, tuple[str, ...]], codes: dict[str, str]) -> bool:
        """A choice from the form's own list. `codes` is code -> words, and the first code the list holds is the one shown."""
        path = self._first(at, (names,) if isinstance(names, str) else names) if at else None
        offered = self._codes(self.leaf(path)) if path else []
        for code, words in codes.items():
            if code in offered:
                block.boxes.append({"label": label, "json_path": path, "amount_rupees": None, "text": f"{words} ({code})"})
                return True
        return False

    @staticmethod
    def _codes(leaf: Optional[dict]) -> list[str]:
        """The codes a box takes: its list, or, where the schema writes the list as a pattern, `"S|L|D"`."""
        leaf = leaf or {}
        return list(leaf.get("enum") or str(leaf.get("pattern") or "").split("|"))

    def day(self, block: Block, at: Optional[str], label: str, names: Union[str, tuple[str, ...]], on: Optional[date]) -> bool:
        path = self._first(at, (names,) if isinstance(names, str) else names) if at and on else None
        if not path or on is None:
            return False
        block.boxes.append({"label": label, "json_path": path, "amount_rupees": None, "text": day_text(on)})
        return True

    def share(self, block: Block, at: Optional[str], label: str, names: tuple[str, ...], bps: int) -> bool:
        path = self._first(at, names) if at else None
        if not path:
            return False
        block.boxes.append({"label": label, "json_path": path, "amount_rupees": None, "text": percent_text(bps)})
        return True

    def to_dict(self) -> dict:
        return {"title": self.title, "blocks": [b.to_dict() for b in self.blocks], "to_key": self.to_key, "says": self.says}
