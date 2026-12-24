"""A production run: the rules, pure (POST-B-217, migration 813).

WHAT A RUN IS
    On a date, components come out of stock and a finished good goes in. The finished good is carried at what it cost to make
    (AS 2, as the Companies (Accounting Standards) Rules 2021 print it):
      * paragraph 6: the cost of inventories comprises costs of purchase, costs of conversion and other costs incurred in bringing
        them to their present location and condition;
      * paragraph 16: the components are priced on the client's own cost formula (FIFO or weighted average), the one every
        other issue in the books is priced on, by the stock engine and not here;
      * paragraphs 8 and 9: the costs of conversion a run absorbs (direct labour, and production overheads, the fixed ones
        allocated on normal capacity). How much is the CA's judgement, recorded line by line against the expense account each
        was booked to; this module computes no allocation;
      * paragraph 13: abnormal waste is excluded from cost. It is not a line here: it is written off through the stock
        adjustment, so it never reaches the finished good.
    The finished good's value is therefore the components' value plus the conversion recorded, and nothing else.

WHAT IS REFUSED HERE, IN A PERSON'S WORDS
    The run's own shape (a date, an item, a positive quantity the stock ledger keeps, at least one component, no component that
    is the finished item, no item on two lines, a conversion line with a description, an account and a positive amount in
    paise), and a component the run would take more of than is in stock at the run's date or today: taking more would record
    the excess at nil cost and understate the finished good. `shortfalls` says which, by name.

SCALING A RECIPE
    `scaled_components` turns a recipe's quantities into a run's: each component times (quantity made / quantity the recipe
    makes), kept to the three decimals the stock ledger keeps, half up. A rounded line is said to be rounded, so a CA who wants
    an exact figure changes it before saving; the run keeps whatever quantity is saved, not the recipe's.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Mapping, Optional, Sequence

from domain.day_text import day_text
from domain.inventory.bill_of_materials import QUANTITY_LIMIT, quantity_problem

MAX_COMPONENTS = 500
MAX_COSTS = 50
DESCRIPTION_LIMIT = 200
NOTES_LIMIT = 2000
#: The largest amount a BIGINT of paise can hold, and so the largest a conversion line may be.
AMOUNT_LIMIT_PAISE = 9_223_372_036_854_775_807

_THOUSANDTH = Decimal("0.001")


def _text(value) -> str:
    return str(value).strip() if value is not None else ""


def problems(*, production_date, finished_item_id, quantity_produced, notes,
             components: Sequence[Mapping], costs: Sequence[Mapping], outputs: Sequence[Mapping] = ()) -> list[str]:
    """Every reason this run cannot be saved, as sentences naming the line, in the order a person reads the form."""
    return (_header_problems(production_date, finished_item_id, quantity_produced, notes)
            + _component_problems(finished_item_id, list(components or []))
            + _cost_problems(list(costs or []))
            + _output_problems(finished_item_id, list(components or []), list(outputs or [])))


def _header_problems(production_date, finished_item_id, quantity_produced, notes) -> list[str]:
    out: list[str] = []
    if not _text(production_date):
        out.append("Give the date the goods were made.")
    if not _text(finished_item_id):
        out.append("Choose the item this run makes.")
    q = quantity_problem(quantity_produced, "The quantity made")
    if q:
        out.append(q)
    if notes is not None and len(str(notes)) > NOTES_LIMIT:
        out.append(f"The run's notes are longer than {NOTES_LIMIT} characters.")
    return out


def _component_problems(finished_item_id, lines: list) -> list[str]:
    if not lines:
        return ["A run needs at least one component."]
    if len(lines) > MAX_COMPONENTS:
        return [f"A run holds at most {MAX_COMPONENTS} components; this one has {len(lines)}."]
    out: list[str] = []
    finished = _text(finished_item_id).lower()
    seen: dict[str, int] = {}
    for n, line in enumerate(lines, 1):
        item = _text(line.get("component_item_id")).lower()
        if not item:
            out.append(f"Component line {n} names no item.")
        elif finished and item == finished:
            out.append(f"Component line {n} is the item the run makes. A run cannot use what it makes.")
        elif item in seen:
            out.append(f"Component lines {seen[item]} and {n} name the same item. Write it once, with the total quantity.")
        else:
            seen[item] = n
        q = quantity_problem(line.get("quantity"), f"Component line {n}'s quantity")
        if q:
            out.append(q)
    return out


def _cost_problems(cost_lines: list) -> list[str]:
    if len(cost_lines) > MAX_COSTS:
        return [f"A run holds at most {MAX_COSTS} conversion costs; this one has {len(cost_lines)}."]
    out: list[str] = []
    for n, cost in enumerate(cost_lines, 1):
        description = _text(cost.get("description"))
        if not description:
            out.append(f"Conversion cost {n} needs a description, for example Direct labour.")
        elif len(description) > DESCRIPTION_LIMIT:
            out.append(f"Conversion cost {n}'s description is longer than {DESCRIPTION_LIMIT} characters.")
        if not _text(cost.get("account_id")):
            out.append(f"Conversion cost {n} names no account. Choose the expense account the cost was booked to.")
        problem = _amount_problem(cost.get("amount_paise"))
        if problem:
            out.append(f"Conversion cost {n}'s amount {problem}")
    return out


#: What another output of a run may be (AS-2 paragraph 10).
OUTPUT_KINDS = {"by_product": "by-product", "scrap": "scrap", "joint_product": "joint product"}
MAX_OUTPUTS = 50
BASIS_LIMIT = 300


def _output_problems(finished_item_id, components: list, outputs: list) -> list[str]:
    """The other outputs: each the client's goods (asked by the service), never the finished item or one of the components, once
    each, a known kind, a positive quantity the ledger keeps, a value in whole paise, and how the value was arrived at."""
    if len(outputs) > MAX_OUTPUTS:
        return [f"A run holds at most {MAX_OUTPUTS} other outputs; this one has {len(outputs)}."]
    out: list[str] = []
    finished = _text(finished_item_id).lower()
    used = {_text(c.get("component_item_id")).lower() for c in components}
    seen: dict[str, int] = {}
    for n, o in enumerate(outputs, 1):
        item = _text(o.get("output_item_id")).lower()
        if not item:
            out.append(f"Other output {n} names no item.")
        elif item == finished:
            out.append(f"Other output {n} is the item the run makes. Record the quantity made above instead.")
        elif item in used:
            out.append(f"Other output {n} is also a component of this run. An item is used or made by a run, not both.")
        elif item in seen:
            out.append(f"Other outputs {seen[item]} and {n} name the same item. Write it once, with the total quantity.")
        else:
            seen[item] = n
        if o.get("kind") not in OUTPUT_KINDS:
            out.append(f"Other output {n} must be a by-product, scrap or a joint product.")
        q = quantity_problem(o.get("quantity"), f"Other output {n}'s quantity")
        if q:
            out.append(q)
        value = o.get("value_paise")
        if isinstance(value, bool) or not isinstance(value, int):
            out.append(f"Other output {n}'s value must be a whole number of paise.")
        elif value < 0:
            out.append(f"Other output {n}'s value cannot be below nil.")
        elif value > AMOUNT_LIMIT_PAISE:
            out.append(f"Other output {n}'s value is too large to keep.")
        basis = _text(o.get("basis"))
        if not basis:
            out.append(f"Other output {n} needs the basis of its value, for example net realisable value at the price it sells "
                       "for less the cost to sell it.")
        elif len(basis) > BASIS_LIMIT:
            out.append(f"Other output {n}'s basis is longer than {BASIS_LIMIT} characters.")
    return out


def outputs_exceed_cost(outputs_value_paise: int, components_value_paise: int, conversion_paise: int) -> Optional[str]:
    """Refuses other outputs valued above the whole run's cost: the finished item takes what is left (AS-2 paragraph 10), and
    nothing can be left below nil. Said in rupees, with the parts of the cost."""
    from domain.money_sentence import rupee_text
    total = int(components_value_paise) + int(conversion_paise)
    if int(outputs_value_paise) <= total:
        return None
    return (f"The other outputs are valued at {rupee_text(outputs_value_paise)}, more than the run's whole cost of "
            f"{rupee_text(total)} (components {rupee_text(components_value_paise)} at their cost now, conversion "
            f"{rupee_text(conversion_paise)}). The finished item takes what is left, so lower their values.")


def _amount_problem(amount) -> Optional[str]:
    if isinstance(amount, bool) or not isinstance(amount, int):
        return "must be a whole number of paise."
    if amount <= 0:
        return "must be more than zero."
    if amount > AMOUNT_LIMIT_PAISE:
        return "is too large to keep."
    return None


def scaled_components(recipe_output: str | Decimal, recipe_components: Sequence[Mapping],
                      quantity_produced: str | Decimal) -> list[dict]:
    """A recipe's components for a run that makes `quantity_produced`: each recipe quantity times quantity made over the
    quantity the recipe makes, kept to three decimals half up, with `rounded` true where that changed the figure. A line that
    rounds to nothing is kept at nil and says so (`rounded` and `quantity` "0"), so the CA sees it rather than losing it."""
    output = Decimal(str(recipe_output))
    made = Decimal(str(quantity_produced))
    if output <= 0 or made <= 0:
        raise ValueError("a recipe's quantity and the quantity made are both more than zero")
    out = []
    for c in recipe_components:
        exact = Decimal(str(c["quantity"])) * made / output
        kept = exact.quantize(_THOUSANDTH, rounding=ROUND_HALF_UP)
        out.append({"component_item_id": c["component_item_id"], "quantity": format(kept.normalize(), "f") if kept else "0",
                    "rounded": kept != exact, "within_limit": kept <= QUANTITY_LIMIT})
    return out


def shortfalls(components: Sequence[Mapping], on_hand_at_date: Mapping[str, Decimal], on_hand_today: Mapping[str, Decimal],
               names: Mapping[str, str], production_date: str, today: str) -> list[str]:
    """Each component the run would take more of than is in stock, at the run's date or today, named, with both figures.

    Taking more than is held would record the excess at nil cost (the stock engine's oversold rule) and understate what the
    finished good cost, so the run is refused until the stock is there: a purchase or an opening balance recorded first."""
    out: list[str] = []
    for n, line in enumerate(components, 1):
        item = str(line["component_item_id"])
        need = Decimal(str(line["quantity"]))
        name = names.get(item) or names.get(item.lower()) or f"component line {n}"
        at_date = on_hand_at_date.get(item, Decimal("0"))
        now = on_hand_today.get(item, Decimal("0"))
        if need > at_date:
            out.append(f"{name}: the run takes {_q(need)} and {_q(at_date)} was in stock on {day_text(production_date)}.")
        elif today != production_date and need > now:
            out.append(f"{name}: the run takes {_q(need)} and {_q(now)} is in stock today ({day_text(today)}); taking it would leave "
                       "later movements without the stock they used.")
    return out


def reversal_shortfall(name: str, quantity_produced, at_date: Decimal, today: Decimal, production_date: str,
                       today_label: str) -> Optional[str]:
    """Why a run cannot be reversed for want of its finished goods, or None. A reversal takes the goods the run made back out of
    stock at exactly the value they came in at, so they must still be held, at the run's date and today: goods already sold or
    used are not there to take back, and the sale is corrected first (a credit note) or the run is left as it is."""
    need = Decimal(str(quantity_produced))
    if need > at_date:
        return (f"{name}: reversing takes back the {_q(need)} the run made, and {_q(at_date)} was in stock on {day_text(production_date)}.")
    if today_label != production_date and need > today:
        return (f"{name}: reversing takes back the {_q(need)} the run made, and {_q(today)} is in stock today ({day_text(today_label)}). "
                "Goods sold or used since are not there to take back.")
    return None


def _q(value: Decimal) -> str:
    text = format(Decimal(value).normalize(), "f")
    return "0" if text in ("-0", "") else text


def output_value(components_value_paise: int, conversion_paise: int) -> int:
    """What the finished goods are carried at: the components' value plus the conversion absorbed (AS-2 paragraph 6)."""
    return int(components_value_paise) + int(conversion_paise)


def unit_cost_paise(output_value_paise: int, quantity_produced) -> Optional[int]:
    """The finished good's cost per unit, to the nearest paisa (half up), for display. None for a quantity of nil."""
    qty = Decimal(str(quantity_produced))
    if qty <= 0:
        return None
    return int((Decimal(int(output_value_paise)) / qty).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
