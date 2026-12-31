"""What was open between a client and its parties at the end of an earlier day (POST-A-983, migration 1017).

An invoice's `outstanding_paise` is what it owes NOW. A report as at a past day that read it showed the documents still open today and called them that day's: a receivable of
31 March paid in May was in no ageing prepared in June. `public.open_on_a_day` works the day out from the dated movements since, once, in the database, and every report that
takes a day asks it here.

`then(...)` is None where the day is today or later: what the books hold now is the answer, and the caller reads it as it always did.

THERE IS NO SECOND WAY TO WORK IT OUT, so a failure to ask is an error and never today's figures under an earlier date.

The function is the server's alone (its grant names no signed-in role). A caller has asked the person's permission and client before it comes here.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, Mapping, Optional

from core.db_paging import fetch_all_in
from core.db_provider import privileged_for
from core.ist_clock import ist_today

CUSTOMER, VENDOR = "customer", "vendor"


@dataclass(frozen=True)
class OpenThen:
    """Each document still owed at the end of `day`, and each receipt, payment and note of a party's still against none: id -> (rupees in paise, its own currency's units)."""
    day: str
    documents: Mapping[str, tuple[int, int]] = field(default_factory=dict)
    credits: Mapping[str, Mapping[str, tuple[int, int]]] = field(default_factory=dict)

    def rows(self, read: Callable[[], Any], *, label: str) -> list[dict]:
        """The rows of the documents, as `read` selects them (a fresh query with its firm and client), carrying what each owed that day."""
        out = []
        for row in fetch_all_in(read, "id", list(self.documents), label=label):
            paise, minor = self.documents[str(row["id"])]
            out.append({**row, "outstanding_paise": paise, "txn_outstanding": minor})
        return out

    def held(self, kind: str) -> Mapping[str, tuple[int, int]]:
        """What was left of each credit of one kind: 'receipt', 'payment', 'credit_note' or 'debit_note'."""
        return self.credits.get(kind) or {}


def _pairs(found: Any) -> dict[str, tuple[int, int]]:
    return {str(k): (int(v[0]), int(v[1])) for k, v in (found or {}).items()}


def then(db: Any, firm_id: str, client_id: str, kind: str, day: Any) -> Optional[OpenThen]:
    """What was open at the end of `day`, or None where that is today or later."""
    at = str(day)[:10]
    if date.fromisoformat(at) >= ist_today():
        return None
    out = privileged_for(db).rpc("open_on_a_day", {"p_firm": firm_id, "p_client": client_id, "p_kind": kind, "p_day": at}).execute().data
    if not isinstance(out, dict) or "documents" not in out:
        raise RuntimeError(f"open_on_a_day returned {type(out).__name__}, not what was open on {at}")
    return OpenThen(at, _pairs(out["documents"]), {k: _pairs(v) for k, v in (out.get("credits") or {}).items()})
