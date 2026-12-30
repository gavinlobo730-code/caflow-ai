"""A whole answer of the GSTR-1 and the GSTR-3B build, for a test that puts one in place of the build. Not a test.

The two are what the builder really wrote (`apps/web/scripts/drive/gst-answers.json`, made by `scripts/write_drive_gst_answers.py`), so a stand-in has every key
the route says it answers (`models/gstr1_answers.py`, `models/gstr3b_answers.py`) and a test names only what it is about."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_KEPT = Path(__file__).resolve().parents[2] / "web" / "scripts" / "drive" / "gst-answers.json"


def _whole(name: str, said: dict[str, Any]) -> dict[str, Any]:
    return {**json.loads(_KEPT.read_text(encoding="utf-8"))[name], **said}


def gstr1(**said: Any) -> dict[str, Any]:
    return _whole("gstr1_from_books", said)


def gstr3b(**said: Any) -> dict[str, Any]:
    return _whole("gstr3b_from_books", said)


def amendments() -> dict[str, Any]:
    """The block of a GSTR-1 that carries no correction of an earlier month."""
    return gstr1()["amendments"]


def problem(message: str, *, severity: str = "error") -> dict[str, Any]:
    """One thing the checks found (`domain/gst/validator.ValidationError.as_dict`)."""
    return {"field": "invoice_no", "message": message, "invoice_ref": None, "severity": severity}
