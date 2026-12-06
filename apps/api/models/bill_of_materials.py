"""Request shapes for a bill of materials (POST-B-217, migration 812).

A quantity is a Decimal and asks `domain.quantity.quantity_violation` here, at the door, as every quantity door does
(`tests/test_a_quantity_door_asks_the_column_how_many_decimals.py`); `domain/inventory/bill_of_materials.problems` asks the rest of
the recipe's rules and says each in a sentence that names the line.
"""
from __future__ import annotations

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
        raise ValueError("A quantity in a recipe must be more than zero.")
    return value


class BillOfMaterialsComponentIn(BaseModel):
    component_item_id: str
    #: In the component's own stock unit, the quantity that goes into the recipe's `output_quantity`.
    quantity: Decimal
    notes: Optional[str] = None

    @field_validator("quantity")
    @classmethod
    def quantity_is_kept(cls, v: Decimal) -> Decimal:
        return _kept_quantity(v)


class BillOfMaterialsIn(BaseModel):
    client_id: str
    finished_item_id: str
    name: str
    #: In the finished item's own stock unit: how much of it the components below make.
    output_quantity: Decimal
    notes: Optional[str] = None
    components: list[BillOfMaterialsComponentIn]

    @field_validator("output_quantity")
    @classmethod
    def output_quantity_is_kept(cls, v: Decimal) -> Decimal:
        return _kept_quantity(v)


class BillOfMaterialsArchiveIn(BaseModel):
    client_id: str
