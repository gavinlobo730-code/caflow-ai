"""What the GST engine routes are sent, beside `models/gst_from_books.py`."""

from __future__ import annotations


from pydantic import BaseModel, Field


# ── Request / Response Models ─────────────────────────────────────────────────

class TransactionClassifyRequest(BaseModel):
    transactions: list[dict] = Field(
        description="List of transaction records from Supabase transactions table"
    )


class ClassifyResponse(BaseModel):
    results: dict[str, str]   # transaction_id → category
    counts: dict[str, int]
