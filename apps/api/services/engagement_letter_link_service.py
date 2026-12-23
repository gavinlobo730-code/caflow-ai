"""The signed letter behind a fee, served beside the fee (POST-B-332; migration 880).

A billing engagement (`fee_engagements`) and a billing schedule (`billing_schedules`) each may name one signed engagement letter of their own client.
`with_letters` adds what a screen shows: the letter's number, and the sentence when the fee is not the signed one (`domain/practice/letter_fee`).
"""
from __future__ import annotations

from core import db_provider
from core.db_paging import fetch_all_in
from domain.practice import letter_fee


def with_letters(firm_id: str, rows: list[dict], amount_key: str, how_often_key: str) -> list[dict]:
    """Each row with `letter`: None, or {id, number, title, fee_paise, difference}. Rows are copied, never changed in place."""
    ids = sorted({str(r["engagement_letter_id"]) for r in rows if r.get("engagement_letter_id")})
    db = db_provider.service_db_or_none()
    letters: dict[str, dict] = {}
    if ids and db is not None:
        found = fetch_all_in(
            lambda: db.table("engagements").select("id, engagement_number, title, fee_amount_paise").eq("firm_id", firm_id),
            "id", ids, key="id", label="engagement_letter_link_service.letters")
        letters = {str(e["id"]): e for e in found}
    out = []
    for r in rows:
        letter = letters.get(str(r.get("engagement_letter_id") or ""))
        out.append({**r, "letter": None if letter is None else {
            "id": letter["id"], "number": letter.get("engagement_number"), "title": letter.get("title"),
            "fee_paise": letter.get("fee_amount_paise"),
            "difference": letter_fee.difference(letter, r.get(amount_key), r.get(how_often_key)),
        }})
    return out

