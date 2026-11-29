"""What a route answered, read the same way whether it succeeded or refused (POST-A-033).

A refusal is an error status carrying its sentence (`tests/test_a_refusal_is_an_error_status.py`). A test that calls a route function
directly gets an `HTTPException` for a refusal, and one that calls it through a `TestClient` gets the status and `{"detail": ...}`. Both
are read here into the envelope a success already has, with the status beside it, so a test asserts the refusal's sentence AND its
status in one place, and the tests written for the 200 refusal keep their wording checks rather than being loosened.
"""
from __future__ import annotations

from fastapi import HTTPException


def answer(fn, *args, **kwargs) -> dict:
    """Call a route function; its envelope on success, or {success False, error, status_code} when it refused."""
    try:
        out = fn(*args, **kwargs)
    except HTTPException as exc:
        return {"success": False, "data": None, "error": exc.detail, "status_code": exc.status_code}
    return out


def from_response(response) -> dict:
    """The same, for a `TestClient` response."""
    body = response.json()
    if response.status_code >= 400:
        return {"success": False, "data": None, "error": body.get("detail"), "status_code": response.status_code}
    return body
