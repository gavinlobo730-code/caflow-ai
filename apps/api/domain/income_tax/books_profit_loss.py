"""The trading account, the manufacturing account and the profit and loss account of the return, filled from the heads a CA has given the accounts (POST-A-343).

THE RULE OF `books_schedules` IS KEPT: a figure goes in a box only where the books settle the box, nothing is apportioned, and every rupee appears once, placed or listed.
What is new is what settles a box: the head recorded on the account (`chart_of_accounts.itr_head`, `itr_heads`). An account with no head is where it was: in the total its
Schedule III line answers, or listed by its own name as not placed.

THE STOCK. The product keeps stock as it moves, so its books hold the cost of what was sold and not the opening stock, the purchases and the closing stock the form asks for.
Those three are worked from the stock at the two ends of the year, by one identity:

    purchases = cost of goods sold + closing stock - opening stock

It is what came into stock in the year from outside, less what left it other than by a sale (stock written off is an expense of its own and is not counted twice). A client
that makes goods has the same identity with the material production runs used set apart, and the wages and other costs those runs took into the goods put back where the
form asks for them: the runs credited those ledgers, so what is left there is only the rest.

    purchases of material = material used by runs + closing material - opening material
    all purchases          = cost of goods sold + closing stock - opening stock - costs the runs took in

`tie` proves it: the boxes, with the stock among them and what is not placed, come to the profit before tax of the statements to the paisa.

NOTHING HERE READS A DATABASE. The accounts, the statements and the stock are handed in by `services/itr_books_schedules_service`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional, Sequence

from domain.income_tax import books_schedules as books
from domain.income_tax import itr_heads as heads
from domain.income_tax.act_2025 import return_year
from domain.income_tax.itr_schema import LATEST_ASSESSMENT_YEAR
from domain.money_sentence import rupee_text

_TOTAL_LABELS = {
    "SalesGrossReceiptsTotal": ("4A(iv)", "Sales and gross receipts of business"), "TradingAccount.DirectExpenses": ("9", "Direct expenses"),
    "ManufacturingAccount.OpeningInventory.DirectExpenses": ("1D", "Direct expenses of making goods"), "TotalFactoryOverheads": ("1E(vii)", "Factory overheads"),
    "TotInsurances": ("23(v)", "Insurance"), "CommissionExpdrDtls.Total": ("30(iii)", "Commission"), "RoyalityDtls.Total": ("31(iii)", "Royalty"),
    "ProfessionalConstDtls.Total": ("32(iii)", "Professional or consultancy fees, or fee for technical services"), "TotExciseCustomsVAT": ("44(x)", "Rates and taxes"),
}
#: The rows of the slots `books_schedules` has always filled, so the screen can put them in the form's order.
_DEFAULT_ROWS = {"other_income": "14(xii)", "employee_benefit_expense": "22(xi)", "finance_costs": "51(iii)", "depreciation_and_amortisation": "52", "current_tax": "54", "deferred_tax": "55"}
_NO_HEAD = " Say which head of the return each of these accounts is, in the list above."
_NO_COST_OF_GOODS = ("The books hold stock at the beginning or the end of the year and no account is marked as the cost of goods sold (or the change in stock), so the opening and the "
                     "closing stock are not placed.")
_DUTIES = ("Sales and purchases are placed net of GST, as rows 4A and 8 ask. The form also takes the tax received on sales (4C), the tax paid on purchases (10) and the GST paid to "
           "Government (44) in boxes of their own. The books hold those as balances and not as income or expense, so they are left for the CA.")


@dataclass(frozen=True)
class Stock:
    """The value of stock at the two ends of the year, by what the form calls it, or why it cannot be said."""
    opening_finished: int = 0
    closing_finished: int = 0
    opening_material: int = 0
    closing_material: int = 0
    opening_in_process: int = 0
    closing_in_process: int = 0
    #: What production runs used of the material, and what each ledger had taken into the goods. Both empty for a client that makes nothing.
    material_used: int = 0
    taken_in: Mapping[str, int] = field(default_factory=dict)
    makes_goods: bool = False
    #: What the CA should know of these figures though they are used: stock entered as an opening balance part-way through the year.
    note: Optional[str] = None
    #: Why none of the above can be used, in words. The accounts stay unplaced and this is said.
    withheld: Optional[str] = None

    @property
    def opening(self) -> int:
        return self.opening_finished + self.opening_material + self.opening_in_process

    @property
    def closing(self) -> int:
        return self.closing_finished + self.closing_material + self.closing_in_process


@dataclass
class _Box:
    """One box being filled: what it comes to, from which accounts, and the form's words for it."""
    head: heads.Head
    amount: int = 0
    lines: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _side_of(line: str) -> int:
    """+1 where the statements count the line as income, -1 where they count it as an expense."""
    return 1 if line in books.PL_INCOME_LINES else -1


def _side_of_head(head: heads.Head) -> int:
    """The side of the account the head's box is on. Every box that takes a gain or a loss is on the credit side."""
    return -1 if head.side == heads.EXPENSE else 1


def _entry(account: Mapping, line: str, amount: int, shown: int, labels: Mapping[str, str]) -> dict:
    """An account's part of a box. `amount_paise` is as the statement line counts it, `shown_paise` as the box does."""
    return {"line": line, "label": str(account.get("name") or labels.get(line) or line), "amount_paise": amount, "shown_paise": shown, "account_id": account["account_id"]}


def _why_not(stock: Optional[Stock], cost: int, boxes: Mapping[str, _Box], names: Mapping[str, str]) -> Optional[str]:
    """Why the three figures of stock cannot be worked, or None."""
    if stock is None:
        return "The stock at the two ends of the year could not be read."
    if stock.withheld:
        return stock.withheld
    placed = {ln["account_id"] for b in boxes.values() if b.head.part == heads.MANUFACTURING for ln in b.lines}
    loose = sorted(names.get(a) or "a ledger" for a, v in stock.taken_in.items() if v and a not in placed)
    if loose:
        return f"Production runs took costs into the goods from {', '.join(loose)}. Give {'it' if len(loose) == 1 else 'each'} a head of the manufacturing account first."
    material = stock.material_used + stock.closing_material - stock.opening_material
    rest = cost + stock.closing - stock.opening - sum(stock.taken_in.values()) - material
    if material < 0 or rest < 0:
        return (f"Cost of goods sold {rupee_text(cost)}, opening stock {rupee_text(stock.opening)} and closing stock {rupee_text(stock.closing)} leave purchases below nil, so "
                "stock left the books some other way than by a sale. The three figures are for the CA.")
    return None


def _place_stock(boxes: dict[str, _Box], stock: Stock, cost: int, costs: list[dict], form: str) -> list[dict]:
    """Opening stock, purchases and closing stock in their boxes, and the slots of the stock itself, which no account's balance is."""
    taken = sum(stock.taken_in.values())
    material = stock.material_used + stock.closing_material - stock.opening_material
    rest = cost + stock.closing - stock.opening - taken - material
    said = f"Cost of goods sold {rupee_text(cost)}, less opening stock {rupee_text(stock.opening)}, add closing stock {rupee_text(stock.closing)}"
    said += f", less {rupee_text(taken)} of costs that production runs took into the goods" if taken else ""
    for box in boxes.values():
        if box.head.part != heads.MANUFACTURING:
            continue
        for ln in box.lines:
            back = int(stock.taken_in.get(ln["account_id"]) or 0)
            if back:
                box.amount += back
                ln["shown_paise"] += back
                box.notes.append(f"{ln['label']}: {rupee_text(back)} that production runs took into the goods is added back.")

    def add(key: str, amount: int, note: str) -> None:
        box = boxes.setdefault(key, _Box(heads.head_for(key, form)))  # type: ignore[arg-type]
        box.amount += amount
        box.notes.append(note)
    if material or stock.makes_goods:
        add("factory_purchases", material, f"Material: {rupee_text(stock.material_used)} used by production runs, less opening stock {rupee_text(stock.opening_material)}, add closing "
                                           f"stock {rupee_text(stock.closing_material)}.")
    add("purchases", rest, f"{said}{', less the purchases of material above' if material else ''}. Stock written off or used otherwise is in its own account and is not counted here again.")
    # The cost accounts are in the purchases box: what they hold is what the three figures together come to.
    boxes["purchases"].lines += costs
    out = [("4", "opening_stock", "Opening stock of finished goods", "TradingAccount.OpngStckOfFinishedStcks", stock.opening_finished, heads.TRADING, "7"),
           ("4", "closing_stock", "Closing stock of finished goods", "TradingAccount.ClsngStckOfFinishedStcks", stock.closing_finished, heads.TRADING, "5")]
    if stock.makes_goods:
        m = heads.MANUFACTURING
        out += [("1", "opening_material", "Opening stock of raw material", "ManufacturingAccount.OpeningInventory.OpngStckRawMat", stock.opening_material, m, "1A(i)"),
                ("1", "opening_in_process", "Opening stock of work in progress", "ManufacturingAccount.OpeningInventory.OpngStckWrkinPrgrs", stock.opening_in_process, m, "1A(ii)"),
                ("2", "closing_material", "Closing stock of raw material", "ManufacturingAccount.ClosingStock.ClsngStckRawMaterial", stock.closing_material, m, "2(i)"),
                ("2", "closing_in_process", "Closing stock of work in progress", "ManufacturingAccount.ClosingStock.ClsngStckWrkInPrgrs", stock.closing_in_process, m, "2(ii)")]
    return [{**_plain(form, path, key, label, amount, part, row), "source": "stock", "side": 1 if key.startswith("closing") else -1} for _, key, label, path, amount, part, row in out]


def _plain(form: str, path: str, key: str, label: str, amount: int, part: str, row: str, assessment_year: str = LATEST_ASSESSMENT_YEAR) -> dict:
    """A slot with nothing under it, in the shape `books_schedules._slot_out` gives."""
    return {"key": key, **books._box(form, path, label, amount, assessment_year), "role": "box", "parts_under": None, "lines": [], "parts": [], "not_split_paise": 0, "question": "", "note": "",
            "deduct": False, "part": part, "row": row}


def _box_slot(form: str, box: _Box, assessment_year: str) -> dict:
    head = box.head
    out = _plain(form, heads.box_of(head, form), head.key, head.label, box.amount, head.part, head.row, assessment_year)
    out |= {"lines": box.lines, "note": " ".join([*box.notes, *([head.note] if head.note else [])]), "side": _side_of_head(head)}
    if head.named:
        out |= {"role": "named_list", "named_by": list(head.named[:2]), "list_total_path": books.root_path(form, heads.list_total_of(head, form) or "")}
    return out


def _part_out(form: str, box: _Box, assessment_year: str) -> dict:
    head = box.head
    out = {**books._box(form, heads.box_of(head, form), head.label, box.amount, assessment_year), "state": "placed", "source": "ledger", "row": head.row, "lines": box.lines,
           "note": " ".join([*box.notes, *([head.note] if head.note else [])])}
    return out | ({"named_by": list(head.named[:2]), "list_total_path": books.root_path(form, heads.list_total_of(head, form) or "")} if head.named else {})


def _total_words(path: str) -> tuple[str, str]:
    return next(v for k, v in _TOTAL_LABELS.items() if path.endswith(k))


def _no_head_yet(names: Sequence[str]) -> str:
    one = len(names) == 1
    return f"{', '.join(names)} {'has' if one else 'have'} no head of the return yet, so {'it is' if one else 'they are'} in this total only." + _NO_HEAD


def _slots(form: str, boxes: dict[str, _Box], left: dict[str, int], loose: Mapping[str, list[dict]], labels: Mapping[str, str],
           assessment_year: str) -> list[dict]:
    """Every slot: the ones the Schedule III lines have always answered, with the accounts that have a head taken out into their own parts, and one for each other box."""
    slots, done = [], set()
    under: dict[str, list[_Box]] = {}
    for box in boxes.values():
        total = heads.total_of(box.head, form)
        if total:
            under.setdefault(total, []).append(box)
    for s in books.plan_for(form)["pl_slots"]:
        out, _ = books._slot_out(form, s, left, None, labels, assessment_year)
        mine = under.pop(s.path, [])
        own = [b for b in boxes.values() if heads.box_of(b.head, form) == s.path]        # depreciation: the head and the line answer one box
        for b in mine + own:
            done.add(b.head.key)
        if mine or own:
            whole = int(out["amount_paise"]) + sum(b.amount for b in mine + own)
            out.pop("below_form_minimum", None)
            out |= books._box(form, s.path, s.label, whole, assessment_year)
            out["lines"] = [ln for ln in out["lines"] if ln["amount_paise"]] + [ln for b in mine + own for ln in b.lines]
            out["parts"] = [_part_out(form, b, assessment_year) for b in mine]
            out["not_split_paise"] = whole - sum(b.amount for b in mine + own) if s.group else 0
        names = [str(a["name"]) for line in s.lines for a in loose.get(line, [])]
        if s.group and names:
            out["question"] = _no_head_yet(names)
        slots.append({**out, "part": heads.PROFIT_LOSS, "row": _DEFAULT_ROWS[s.key], "side": 1 if s.key == "other_income" else -1})
    for total, mine in under.items():
        row, label = _total_words(total)
        summed = _plain(form, total, mine[0].head.key + "_total", label, sum(b.amount for b in mine), mine[0].head.part, row, assessment_year)
        slots.append({**summed, "role": "group_total", "parts_under": books.root_path(form, total.rsplit(".", 1)[0]), "lines": [ln for b in mine for ln in b.lines],
                      "parts": [_part_out(form, b, assessment_year) for b in mine], "side": _side_of_head(mine[0].head)})
        done |= {b.head.key for b in mine}
    return slots + [_box_slot(form, b, assessment_year) for b in boxes.values() if b.head.key not in done]


def _said_below_the_forms_least(slots: Sequence[dict]) -> list[str]:
    """The sentence of each box the schema would refuse, put on its slot and handed back for the gaps. Said once the boxes are whole."""
    out: list[str] = []
    for s in slots:
        below = [b["below_form_minimum"]["sentence"] for b in [s, *s["parts"]] if "below_form_minimum" in b]
        s.pop("negative_notes", None)
        if below:
            s["negative_notes"] = below
        out += below
    return out


def _unplaced(form: str, left: dict[str, int], loose: Mapping[str, list[dict]], placed_lines: set[str], labels: Mapping[str, str]) -> list[dict]:
    out = []
    for u in books.plan_for(form)["pl_unplaced"]:
        accounts = [a for a in loose.get(u.line, []) if a["amount_paise"]]
        if not accounts and not left.get(u.line) and u.line in placed_lines:
            continue
        out.append({"line": u.line, "label": labels[u.line], "amount_paise": int(left.get(u.line) or 0), "side": "income" if u.line in books.PL_INCOME_LINES else "expense",
                    "question": u.question + (_NO_HEAD if any(not a.get("marked") for a in accounts) else ""), "accounts": accounts})
    return out


def _gross_profit(form: str, slots: Sequence[Mapping], open_lines: bool) -> list[dict]:
    """The figures the form carries down from the two accounts above the profit and loss account, shown beside the boxes so a keyed return can be compared."""
    made = -sum(int(s["amount_paise"]) * s["side"] for s in slots if s["part"] == heads.MANUFACTURING)
    # Rows 12b and 12d are carried to the profit and loss account beside the gross profit, not in it.
    gross = sum(int(s["amount_paise"]) * s["side"] for s in slots if s["part"] == heads.TRADING and not s["row"].startswith("12")) - made
    so_far = ", from what is placed so far" if open_lines else ""
    out = [("TradingAccount.GrossProfitFrmBusProf", f"Gross profit{so_far}", gross)] if any(s["part"] != heads.PROFIT_LOSS for s in slots) else []
    if any(s["part"] == heads.MANUFACTURING for s in slots):
        out.insert(0, ("ManufacturingAccount.CostOfGoodsPrdcd", f"Cost of goods produced{so_far}", made))
    return [{**books._box(form, path, label, amount), "kind": "form_computes"} for path, label, amount in out]


def profit_loss(form: str, statements: dict, accounts: Sequence[Mapping], stock: Optional[Stock] = None,
                assessment_year: str = LATEST_ASSESSMENT_YEAR) -> dict:
    """The three accounts for one form. `accounts` are the statements' own per-account balances with each account's `name` and `itr_head`; the answer has the shape of
    `books_schedules.profit_loss`, whose figures it does not change: with no head recorded the two are the same."""
    base = books.profit_loss(form, statements, assessment_year)
    left = books.profit_loss_lines(statements)
    takes = set(books.PL_INCOME_LINES + books.PL_EXPENSE_LINES + books.PL_EXCEPTIONAL_LINES)
    boxes: dict[str, _Box] = {}
    loose: dict[str, list[dict]] = {}
    costs: list[dict] = []
    gaps: list[str] = []
    for a in accounts:
        line, amount = str(a["schedule_line"]), int(a.get("balance_paise") or 0)
        if line not in takes or not amount:
            continue
        head = heads.head_for(a.get("itr_head"), form, assessment_year)
        if head is None:
            if a.get("itr_head"):
                gaps.append(f"{a.get('name')} is marked as a head {form} does not have for {return_year(assessment_year)}, so it is not placed.")
            loose.setdefault(line, []).append({"account_id": a["account_id"], "name": a.get("name"), "amount_paise": amount})
            continue
        shown = amount * _side_of(line) * _side_of_head(head)
        entry = _entry(a, line, amount, shown, books.LINE_LABELS)
        if head.key == heads.COST_OF_GOODS.key:
            costs.append(entry)
            continue
        box = boxes.setdefault(head.key, _Box(head))
        box.amount += shown
        box.lines.append(entry)
        left[line] -= amount

    stock_slots: list[dict] = []
    cost = sum(c["shown_paise"] for c in costs)
    if costs:
        why = _why_not(stock, cost, boxes, {a["account_id"]: str(a.get("name") or "") for a in accounts})
        if why is None and stock is not None:
            stock_slots = _place_stock(boxes, stock, cost, costs, form)
            gaps += [stock.note] if stock.note else []
            for c in costs:
                left[c["line"]] -= c["amount_paise"]
        else:
            gaps.append(f"Opening stock, purchases and closing stock are not placed. {why}")
            for c in costs:
                loose.setdefault(c["line"], []).append({"account_id": c["account_id"], "name": c["label"], "amount_paise": c["amount_paise"], "marked": True})
    elif stock is not None and (stock.withheld or stock.opening or stock.closing):
        gaps.append(_NO_COST_OF_GOODS)

    slots = _slots(form, boxes, left, loose, books.LINE_LABELS, assessment_year) + stock_slots
    unplaced = _unplaced(form, left, loose, {ln["line"] for s in slots for ln in s["lines"]}, books.LINE_LABELS)
    if any(b.head.key in ("sale_of_goods", "sale_of_services", "purchases") for b in boxes.values()):
        gaps.append(_DUTIES)
    order = {p: n for n, p in enumerate((heads.MANUFACTURING, heads.TRADING, heads.PROFIT_LOSS))}
    slots.sort(key=lambda s: (order[s["part"]], _row_order(s["row"])))
    checks = _gross_profit(form, slots, bool([u for u in unplaced if u["amount_paise"]])) + base["checks"]
    tax = sum(int(s["amount_paise"]) for s in slots if s["key"] in books.PL_TAX_LINES)
    boxed = sum(int(s["amount_paise"]) * s["side"] for s in slots) + tax + sum(u["amount_paise"] * (1 if u["side"] == "income" else -1) for u in unplaced)
    return {**base, "slots": slots, "unplaced": unplaced, "checks": checks, "gaps": [*_said_below_the_forms_least(slots), *gaps], "by_head": True,
            "reconciliation": {**base["reconciliation"], "boxes_paise": boxed, "boxes_difference_paise": boxed - int(base["reconciliation"]["profit_before_tax_paise"])}}


def _row_order(row: str) -> tuple[int, str]:
    digits = "".join(c for c in row[:3] if c.isdigit())
    return int(digits or 0), row
