"""A save sent again with the same key makes no second document (POST-B-279, migration 798).

WHAT WAS WRONG
    A create that reached the server and lost its answer on the way back left the screen not knowing whether it went through, and a
    second press made a second receipt, supplier payment, manual journal or invoice: nothing could tell that the second request was
    the first one again. The owner decided on 1-12-2026 that the money-document creates accept a key the screen makes.

WHAT THIS DOES
    `run_once` wraps a create. Without a key it simply runs it, as before. With one (the `Idempotency-Key` header, which the screen
    makes when an editor opens and keeps for every press of Save on that document) it CLAIMS the key for this firm and member before
    anything is created, and then:

      * a key already done for the same request: the first answer is returned and nothing is created again;
      * a key already used for a different request: refused, so a key cannot pass one document's answer off as another's. In
        practice this is a person who changed a box after a save that got no answer and pressed Save again, so the sentence tells
        them to look at the list first: the earlier save may have gone through;
      * a key still in progress: refused in words. The first save is still running, or it stopped part way and whether it went
        through is not known, so it is never run a second time blind; the person looks at the list;
      * a save the server refused in a 4xx (nothing was written) gives its key back, so the corrected request can use it; any
        other failure keeps the claim, because whether it wrote something is not known.

    A replayed answer SAYS it is one (POST-A-620): where its `data` is an object it carries `replayed: true`, which the first answer
    never does, so a caller sending many saves (the receipt import, a key per row) can tell a row made now from one an earlier run
    made, and report it rather than count it twice.

    "The same request" is a fingerprint of the operation and the body sent. The rows are the API's alone (migration 798) and are kept
    48 hours; a member's older rows are cleared as they claim a new one. Mock mode keeps them in memory, so the rule is the same.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional
from uuid import uuid4

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

#: The header a screen sends the key in.
HEADER = "Idempotency-Key"
#: What a key may be: the shape migration 798 checks, so a bad key is refused in words and never by a constraint.
KEY_SHAPE = re.compile(r"^[A-Za-z0-9_-]{8,100}$")
#: How long a row is kept. A screen retries within minutes; two days covers a laptop closed overnight.
KEPT_FOR = timedelta(hours=48)

BAD_KEY = ("This save carries a key the server does not accept (8 to 100 letters, digits, hyphens or underscores). Reload the page "
           "and save again.")
ANOTHER_REQUEST = ("This form already sent a save with different details, and whether that save went through is not known, so this "
                   "one was not run. Reload the page and look at the list before you save again.")
NOT_KNOWN = ("This save was already sent, and its answer was not recorded: it may still be running, or it may have stopped part way. "
             "Whether it went through is not known, so it was not run again. Reload the page and look at the list before you save "
             "again.")

#: Mock mode's rows, keyed by (firm, member, key).
_MOCK: dict[tuple[str, str, str], dict] = {}


class Refused(Exception):
    def __init__(self, status_code: int, sentence: str):
        super().__init__(sentence)
        self.status_code = status_code
        self.sentence = sentence


@dataclass
class Claim:
    """What claiming a key gave: a row to complete or give back, or the first answer to return again."""
    row_id: Optional[str] = None
    replay: Optional[Any] = None


def fingerprint(operation: str, body: Any) -> str:
    """The same operation with the same body, whatever the order of its keys."""
    canonical = json.dumps({"operation": operation, "body": jsonable_encoder(body)}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _answer_for(row: dict, fp: str, operation: str) -> Claim:
    if row.get("fingerprint") != fp or row.get("operation") != operation:
        raise Refused(422, ANOTHER_REQUEST)
    if row.get("state") == "done":
        return Claim(row_id=str(row["id"]), replay=row.get("response"))
    raise Refused(409, NOT_KNOWN)


def _find(db, firm_id: str, user_id: str, key: str) -> Optional[dict]:
    if db is None:
        return _MOCK.get((firm_id, user_id, key))
    rows = (db.table("idempotent_requests").select("id, operation, fingerprint, state, status_code, response")
            .eq("firm_id", firm_id).eq("user_id", user_id).eq("key", key).limit(1).execute().data) or []
    return rows[0] if rows else None


def claim(db, *, firm_id: str, user_id: str, key: str, operation: str, body: Any, now: Optional[datetime] = None) -> Claim:
    """Claim `key` for this firm and member before anything is created, or answer for the claim already there."""
    if not KEY_SHAPE.match(key or ""):
        raise Refused(422, BAD_KEY)
    fp = fingerprint(operation, body)
    moment = now or _now()
    if db is None:
        for k in [k for k, r in _MOCK.items() if r["created_at"] < moment - KEPT_FOR]:
            del _MOCK[k]
        existing = _MOCK.get((firm_id, user_id, key))
        if existing:
            return _answer_for(existing, fp, operation)
        row: dict[str, Any] = {"id": str(uuid4()), "operation": operation, "fingerprint": fp, "state": "in_progress", "status_code": None,
               "response": None, "created_at": moment}
        _MOCK[(firm_id, user_id, key)] = row
        return Claim(row_id=row["id"])

    db.table("idempotent_requests").delete().eq("firm_id", firm_id).eq("user_id", user_id) \
        .lt("created_at", (moment - KEPT_FOR).isoformat()).execute()
    existing = _find(db, firm_id, user_id, key)
    if existing:
        return _answer_for(existing, fp, operation)
    try:
        made = (db.table("idempotent_requests").insert({
            "id": str(uuid4()), "firm_id": firm_id, "user_id": user_id, "key": key, "operation": operation,
            "fingerprint": fp, "state": "in_progress", "created_at": moment.isoformat(),
        }).execute().data) or []
    except Exception as exc:                                    # noqa: BLE001 - the same key claimed a moment ago by the other press
        if "23505" not in str(exc) and "duplicate key" not in str(exc):
            raise
        existing = _find(db, firm_id, user_id, key)
        if existing is None:
            raise
        return _answer_for(existing, fp, operation)
    return Claim(row_id=str(made[0]["id"]) if made else None)


def complete(db, firm_id: str, user_id: str, key: str, *, status_code: int, response: Any) -> None:
    stored = jsonable_encoder(response)
    if db is None:
        row = _MOCK.get((firm_id, user_id, key))
        if row:
            row.update(state="done", status_code=status_code, response=stored)
        return
    db.table("idempotent_requests").update({
        "state": "done", "status_code": status_code, "response": stored, "completed_at": _now().isoformat(),
    }).eq("firm_id", firm_id).eq("user_id", user_id).eq("key", key).execute()


def give_back(db, firm_id: str, user_id: str, key: str) -> None:
    """A save refused before anything was written gives its key back, so the corrected request can use it."""
    if db is None:
        _MOCK.pop((firm_id, user_id, key), None)
        return
    db.table("idempotent_requests").delete().eq("firm_id", firm_id).eq("user_id", user_id).eq("key", key) \
        .eq("state", "in_progress").execute()


def run_once(db, *, key: Optional[str], current_user: dict, operation: str, body: Any, make: Callable[[], Any]) -> Any:
    """Run `make` (the route's own create) once for this key. `db` is the API's privileged client, or None in mock mode."""
    if not key:
        return make()
    firm_id, user_id = str(current_user.get("firm_id") or ""), str(current_user.get("id") or "")
    try:
        got = claim(db, firm_id=firm_id, user_id=user_id, key=key, operation=operation, body=body)
    except Refused as r:
        raise HTTPException(status_code=r.status_code, detail=r.sentence) from None
    if got.replay is not None:
        return replayed(got.replay)
    try:
        out = make()
    except HTTPException as e:
        if 400 <= e.status_code < 500:
            give_back(db, firm_id, user_id, key)
        raise
    complete(db, firm_id, user_id, key, status_code=200, response=out)
    return out


def replayed(answer: Any) -> Any:
    """The stored first answer, marked as a replay where its `data` is an object (the module docstring says why)."""
    if isinstance(answer, dict) and isinstance(answer.get("data"), dict):
        return {**answer, "data": {**answer["data"], "replayed": True}}
    return answer


def store():
    """The API's privileged client, or None in mock mode (the rows are then kept in memory)."""
    from core import db_provider
    return db_provider.service_db_or_none()
