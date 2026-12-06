"""Request shapes for a production run (POST-B-217, migration 813).

A quantity is a Decimal and asks `domain.quantity.quantity_violation` at the door, as every quantity door does
(`tests/test_a_quantity_door_asks_the_column_how_many_decimals.py`); an amount is whole paise. `domain/inventory/production.problems`
asks the rest of the run's rules and names each line. The date is a date type, never a string (CLAUDE.md, identifiers).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, field_validator

from domain.quantity import quantity_violation


def _kept_quantity(value: Decimal) -> Decimal:
    """Three decimals, the column's own rule (NUMERIC(10,3)), and more than zero."""
    problem = quantity_violation(value)
    if problem:
        raise ValueError(problem)
    if value <= 0:
        raise ValueError("A quantity in a production run must be more than zero.")
    return value


class ProductionComponentIn(BaseModel):
    component_item_id: str
    #: In the component's own stock unit.
    quantity: Decimal

    @field_validator("quantity")
    @classmethod
    def quantity_is_kept(cls, v: Decimal) -> Decimal:
        return _kept_quantity(v)


class ProductionCostIn(BaseModel):
    #: The expense account the cost was first booked to; the posting journal credits it.
    account_id: str
    description: str
    #: Whole paise, more than zero.
    amount_paise: int


class ProductionOutputIn(BaseModel):
    """A by-product, scrap or joint product the run makes beside its finished item (AS-2 paragraph 10)."""
    output_item_id: str
    #: by_product, scrap or joint_product.
    kind: str
    #: In the item's own stock unit.
    quantity: Decimal
    #: The value the CA states for it, in whole paise (net realisable value, or a joint product's share).
    value_paise: int
    #: How the value was arrived at.
    basis: str

    @field_validator("quantity")
    @classmethod
    def quantity_is_kept(cls, v: Decimal) -> Decimal:
        return _kept_quantity(v)


class ProductionRunIn(BaseModel):
    client_id: str
    production_date: date
    finished_item_id: str
    #: In the finished item's own stock unit.
    quantity_produced: Decimal
    bill_of_materials_id: Optional[str] = None
    notes: Optional[str] = None
    components: list[ProductionComponentIn]
    costs: list[ProductionCostIn] = []
    outputs: list[ProductionOutputIn] = []

    @field_validator("quantity_produced")
    @classmethod
    def quantity_produced_is_kept(cls, v: Decimal) -> Decimal:
        return _kept_quantity(v)


class ProductionRunActionIn(BaseModel):
    client_id: str


class ProductionRunReverseIn(BaseModel):
    client_id: str
    #: Why the run is undone; kept with it.
    reason: str
