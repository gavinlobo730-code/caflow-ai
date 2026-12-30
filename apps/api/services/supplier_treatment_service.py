"""One supplier across a firm's clients (POST-B-183): `supplier_treatment_by_client` adds the bills up in the database and `domain/practice/supplier_treatment` says where two clients differ."""
from __future__ import annotations

from typing import Any, Optional

from core.db_provider import privileged_for
from core.ist_clock import fy_bounds
from domain.practice import supplier_treatment as rule


def suppliers_treated_differently(db: Any, *, firm_id: str, client_ids: Optional[set[str]], financial_year: str) -> dict[str, Any]:
    """`client_ids` is the clients the person may see, None for every client of the firm. An empty set is nobody, and is never asked as everybody."""
    if client_ids is not None and len(client_ids) < 2:
        return {"financial_year": financial_year, "suppliers": [], "note": rule.NOTE, "too_few_clients": True}
    start, end = fy_bounds(financial_year)
    found = privileged_for(db).rpc("supplier_treatment_by_client", {
        "p_firm": firm_id, "p_clients": sorted(client_ids) if client_ids is not None else None, "p_from": start, "p_to": end}).execute().data
    if not isinstance(found, dict):
        raise RuntimeError("supplier_treatment_by_client did not answer with a document")
    return {"financial_year": financial_year, "suppliers": rule.differences(found), "note": rule.NOTE, "too_few_clients": False}
