"""What the stock register is told when a ledger row sends a person to one movement (POST-A-981)."""
from __future__ import annotations

from models.answers import Part


class StockMovementLink(Part):
    id: str
    service_catalogue_id: str
    movement_date: str
