"""Form 3CD clause 35: quantitative details of the principal items traded or manufactured (POST-B-217).

THE FORM (Income-tax Act 1961 §44AB with Rule 6G; Form 3CD as printed in the Income-tax Rules, stored at
docs/compliance/sources/income-tax/form-3cd.txt, clause 35):

    (a) a trading concern, for principal items of goods traded: (i) opening stock; (ii) purchases during the previous year;
        (iii) sales during the previous year; (iv) closing stock; (v) shortage/excess, if any.
    (b) a manufacturing concern, for the principal items of raw materials, finished products and by-products:
        A. Raw materials: (i) opening stock; (ii) purchases; (iii) consumption; (iv) sales; (v) closing stock; (vi) yield of
           finished products; (vii) percentage of yield; (viii) shortage/excess, if any.
        B. Finished products/by-products: (i) opening stock; (ii) purchases; (iii) quantity manufactured; (iv) sales;
           (v) closing stock; (vi) shortage/excess, if any.

WHERE EACH FIGURE COMES FROM. Every one is a quantity, in the item's own stock unit, read from the stock ledger: the closing stock is
the stock position at the year end (the deltas summed to that day, `stock_position_as_at`) and the year's movements are totalled
by kind (`stock_movement_totals`, migration 815). The opening stock is NOT read separately: it is the closing stock less the year's
net movement, which is the position on the day before the year began, plus any opening stock first entered here during the year
(a client whose books came over mid-year). So the row adds up by construction:

    closing = opening + purchases - sales - consumption + manufactured - shortage + excess + other movements

    purchases     a purchase, less a purchase cancelled and a purchase return
    sales         a sale, less a sale cancelled and a sale return
    consumption   what production runs used, less what a reversed run put back
    manufactured  what production runs made (main product, by-products, scrap and joint products), less what a reversal took out
    shortage      a stock adjustment that reduced stock (a physical count found less, or a manual adjustment); excess the opposite
    other         a godown transfer that did not net to nil, or a movement of a kind this rule does not know, named on the row

WHICH PART AN ITEM IS IN is what the ledger shows it did in the year, never its name: an item a posted production run used is a raw
material, an item a run made is a finished product or by-product, and an item neither used nor made is a traded good. An item a run
made and another run used (an intermediate) is listed in both parts and named. A manufacturer that also trades has rows in (a).

WHAT IS NOT DONE, AND SAYS SO
  * "Principal items" is the CA's choice. Every item with stock or a movement in the year is listed.
  * The percentage of yield (35(b)A(vii)) is not computed. The form does not say how it is taken, nor does the ICAI Guidance Note on
    Tax Audit (Revised 2023), whose paragraph 72.2 says only that "the information about 'yield', 'percentage of yield', and
    'shortages/excess' is also required to be given" (read 14 and 18-12-2026, POST-A-659); and the units of a material and of a
    product usually differ. The quantities it would be taken from are given beside it, and the CA's own figure is kept.
  * A run part-way through posting or reversal has moved some of its stock and not the rest; it is counted and named.
"""
from __future__ import annotations

from decimal import Decimal
from typing import Optional
from domain.day_text import day_text

PURCHASE_KINDS = frozenset({"purchase", "purchase_reversal", "purchase_return"})
SALE_KINDS = frozenset({"sale", "sale_reversal", "sale_return"})
OPENING_KIND = "opening"
ADJUSTMENT_KIND = "adjustment"
CONSUMPTION_KIND = "production_consumption"
OUTPUT_KIND = "production_output"
REVERSAL_KIND = "production_reversal"
#: Kinds that move value and not quantity, or that should net to nil per item: kept apart rather than read as a shortage.
OTHER_KNOWN_KINDS = frozenset({"transfer", "nrv_writedown"})

PERCENTAGE_OF_YIELD_NOT_COMPUTED = "Not computed: the form does not say how it is taken (see the notes)."

PRINCIPAL_ITEMS_NOTE = (
    "The form asks for the principal items. Every item with stock or a movement in the year is listed here; which of them are "
    "principal is the CA's choice.")
UNITS_NOTE = "Every figure is a quantity in the item's own stock unit, read from the stock ledger; no value is given."
SHORTAGE_NOTE = (
    "Shortage and excess are the stock adjustments recorded in the year (a physical count's differences and manual adjustments). "
    "An adjustment made for another reason, such as damage, is counted here too: read each before relying on the figure.")
YIELD_NOTE = (
    "The percentage of yield is not computed. Neither the form nor the ICAI Guidance Note on Tax Audit (paragraph 72.2) says how "
    "it is taken, and a material and a product are usually kept in different units; the quantity of each material the year's "
    "production runs used and the quantity of each product those runs made are given instead, for the CA's own figure.")
NO_PRODUCTION_NOTE = (
    "No production run is posted in the year, so part (b), for a manufacturing concern, has nothing from the books. If the client "
    "manufactures, its production is not recorded here and part (b) is the CA's to fill in.")
INTERMEDIATE_NOTE = "{name} was both made and used by production runs in the year, so it is listed as a raw material and as a product."


def _qty(v) -> Decimal:
    if v is None or v == "":
        return Decimal("0")
    return Decimal(str(v))


def _shown(d: Decimal) -> str:
    """A quantity as a person reads it: no trailing zeros and never an exponent ("100", "12.5", "0")."""
    if d == 0:
        return "0"
    return format(d.normalize(), "f")


def _kinds_by_item(movements: list[dict]) -> dict[str, dict[str, dict]]:
    out: dict[str, dict[str, dict]] = {}
    for m in movements:
        out.setdefault(str(m["service_catalogue_id"]), {})[str(m.get("movement_type") or "")] = m
    return out


def _sum(kinds: dict[str, dict], names, field: str = "qty") -> Decimal:
    return sum((_qty(kinds[k].get(field)) for k in names if k in kinds), Decimal("0"))


def _figures(kinds: dict[str, dict], closing: Decimal) -> dict:
    """One item's year, by the arithmetic the module docstring states, as Decimals."""
    known = PURCHASE_KINDS | SALE_KINDS | {OPENING_KIND, ADJUSTMENT_KIND, CONSUMPTION_KIND, OUTPUT_KIND, REVERSAL_KIND}
    net = _sum(kinds, kinds.keys())
    reversal = kinds.get(REVERSAL_KIND) or {}
    adjustment = kinds.get(ADJUSTMENT_KIND) or {}
    unknown = sorted(k for k in kinds if k not in known and k not in OTHER_KNOWN_KINDS)
    return {
        "opening": closing - net + _sum(kinds, [OPENING_KIND]),
        "opening_entered": _sum(kinds, [OPENING_KIND]),
        "purchases": _sum(kinds, PURCHASE_KINDS),
        "sales": -_sum(kinds, SALE_KINDS),
        "consumption": -_sum(kinds, [CONSUMPTION_KIND]) - _qty(reversal.get("increase_qty")),
        "manufactured": _sum(kinds, [OUTPUT_KIND]) - _qty(reversal.get("decrease_qty")),
        "shortage": _qty(adjustment.get("decrease_qty")),
        "excess": _qty(adjustment.get("increase_qty")),
        "other": _sum(kinds, OTHER_KNOWN_KINDS) + _sum(kinds, unknown),
        "unknown_kinds": unknown,
        "closing": closing,
        "moved": any(int(k.get("movements") or 0) for k in kinds.values()),
    }


def _row_notes(f: dict, start: str) -> list[str]:
    notes = []
    if f["opening_entered"]:
        notes.append(f"Includes {_shown(f['opening_entered'])} entered here as opening stock during the year: what moved before "
                     "that was kept in other books and is not in these figures.")
    if f["other"]:
        kinds = ", ".join(["a godown transfer that did not net to nil"] + [f"'{k}'" for k in f["unknown_kinds"]])
        notes.append(f"Other movements of {_shown(f['other'])} ({kinds}) are in the closing stock and in no column above.")
    if f["opening"] < 0:
        notes.append(f"The stock on {day_text(start)} works out below nil: more was recorded going out than coming in before the year. "
                     "Check the item's earlier movements.")
    return notes


def _yields_by_material(yields: list[dict], names: dict[str, dict]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for y in yields:
        product = names.get(str(y["finished_item_id"])) or {}
        material = names.get(str(y["component_item_id"])) or {}
        runs = int(y.get("runs") or 0)
        out.setdefault(str(y["component_item_id"]), []).append(
            f"{product.get('name') or '(item not in the stock position)'}: {_shown(_qty(y['finished_qty']))} "
            f"{product.get('unit') or ''}".rstrip()
            + f" made by {runs} run{'s' if runs != 1 else ''} that used {_shown(_qty(y['component_qty']))} "
            f"{material.get('unit') or ''}".rstrip() + " of this material")
    return out


def _row(name: str, unit: Optional[str], f: dict, part: str, yields: Optional[list[str]], start: str) -> dict:
    row: dict = {"item": name, "unit": unit or "(no unit recorded)", "opening_stock": _shown(f["opening"]),
                 "purchases_during_the_year": _shown(f["purchases"])}
    if part == "raw_material":
        row["consumption_during_the_year"] = _shown(f["consumption"])
    if part == "product":
        row["quantity_manufactured_during_the_year"] = _shown(f["manufactured"])
    row["sales_during_the_year"] = _shown(f["sales"])
    row["closing_stock"] = _shown(f["closing"])
    if part == "raw_material":
        row["yield_of_finished_products"] = yields or ["No finished product is recorded against this material."]
        row["percentage_of_yield"] = PERCENTAGE_OF_YIELD_NOT_COMPUTED
    row["shortage"] = _shown(f["shortage"])
    row["excess"] = _shown(f["excess"])
    notes = _row_notes(f, start)
    if notes:
        row["notes"] = notes
    return row


def quantitative_details(totals: dict, closing_position: dict, start: str, end: str) -> Optional[dict]:
    """Clause 35's answer for the year `start`..`end`, or None where the stock ledger holds no item for the client.

    `totals` is `stock_movement_totals` for the year; `closing_position` is `stock_position_as_at` at `end` (one row per item with a
    movement on or before that day, carrying its name, unit and quantity)."""
    items = {str(r["service_catalogue_id"]): r for r in (closing_position.get("items") or [])}
    if not items:
        return None
    kinds_by_item = _kinds_by_item(totals.get("movements") or [])
    yields = totals.get("yields") or []
    used = {str(y["component_item_id"]) for y in yields}
    made = {str(y["finished_item_id"]) for y in yields}
    material_yields = _yields_by_material(yields, items)

    trading, materials, products, notes = [], [], [], []
    for item_id, pos in sorted(items.items(), key=lambda kv: (str(kv[1].get("name") or ""), kv[0])):
        kinds = kinds_by_item.get(item_id, {})
        f = _figures(kinds, _qty(pos.get("qty_units")))
        if not f["moved"] and f["opening"] == 0 and f["closing"] == 0:
            continue                                     # nothing held and nothing moved in the year: not part of this year
        name = str(pos.get("name") or "(deleted item)")
        is_material = item_id in used or f["consumption"] != 0
        is_product = item_id in made or f["manufactured"] != 0
        if is_material:
            materials.append(_row(name, pos.get("unit"), f, "raw_material", material_yields.get(item_id), start))
        if is_product:
            products.append(_row(name, pos.get("unit"), f, "product", None, start))
        if is_material and is_product:
            notes.append(INTERMEDIATE_NOTE.format(name=name))
        if not is_material and not is_product:
            trading.append(_row(name, pos.get("unit"), f, "traded", None, start))

    manufacturing = bool(materials or products)
    gaps = [PRINCIPAL_ITEMS_NOTE, UNITS_NOTE, SHORTAGE_NOTE]
    gaps.append(YIELD_NOTE if manufacturing else NO_PRODUCTION_NOTE)
    in_flight = int(totals.get("runs_in_flight") or 0)
    if in_flight:
        gaps.append(f"{in_flight} production run{'s are' if in_flight != 1 else ' is'} dated in the year and part-way through "
                    "posting or reversal: some of its stock has moved and some has not, so these figures are not final until it "
                    "is finished.")
    gaps.extend(notes)
    return {
        "period": f"{day_text(start)} to {day_text(end)}",
        "trading_concern_goods_traded": trading,
        "manufacturing_concern_raw_materials": materials,
        "manufacturing_concern_finished_products_and_by_products": products,
        "gaps": gaps,
    }
