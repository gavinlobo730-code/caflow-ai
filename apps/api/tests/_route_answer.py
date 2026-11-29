"""What a route answered, read the same way whether it succeeded or refused (POST-A-033).

A refusal is an error status carrying its sentence (`tests/test_a_refusal_is_an_error_status.py`). A test that calls a route function
directly gets an `HTTPException` for a refusal, and one that calls it through a `TestClient` gets the status and `{"detail": ...}`. Both
are read here into the envelope a success already has, with the status beside it, so a test asserts the refusal's sentence AND its
status in one place, and the tests written for the 200 refusal keep their wording checks rather than being loosened.

A `detail` that is `{"message": ..., ...}` (the TDS statement held back as incomplete, with the marker that the CA may record it anyway)
is read the way the browser reads it: `message` is the error and the rest is `data` (`lib/api/refusal.ts` and `errorMessage`).
"""
from __future__ import annotations

from fastapi import HTTPException


def _refused(status: int, detail) -> dict:
    if isinstance(detail, dict) and "message" in detail:
        rest = {k: v for k, v in detail.items() if k != "message"}
        return {"success": False, "data": rest or None, "error": detail["message"], "status_code": status}
    return {"success": False, "data": None, "error": detail, "status_code": status}


def answer(fn, *args, **kwargs) -> dict:
    """Call a route function; its envelope on success, or {success False, data, error, status_code} when it refused."""
    try:
        out = fn(*args, **kwargs)
    except HTTPException as exc:
        return _refused(exc.status_code, exc.detail)
    return out


def from_response(response) -> dict:
    """The same, for a `TestClient` response."""
    body = response.json()
    if response.status_code >= 400:
        return _refused(response.status_code, body.get("detail"))
    return body
