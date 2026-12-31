"""Every month the payroll API takes is a month, or it is refused in words (POST-A-958).

`/api/payroll/one-time-earnings?month=11` and `/api/payroll/reports/month-on-month?month=11` answered 500, and fourteen more routes answered 200
with an empty month, which reads as "nobody was paid". The rule is a type (`models/calendar_month.py`) and this file is the rule over the
running app: a new payroll parameter or body field that is a month and is a bare `str` fails here by name.
"""
from __future__ import annotations

import typing

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from pydantic import BaseModel, BeforeValidator

import main
from models.calendar_month import _optional, normalise_month

ITS_CLIENTS = {"firm-1": ["c1"]}

client = TestClient(main.app)


# ── the type ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("text", ["2026-12", "2026-01", " 2026-04 "])
def test_a_month_is_a_month(text):
    assert normalise_month(text) == text.strip()


@pytest.mark.parametrize("text", ["11", "2026-13", "2026-00", "2026/12", "122026", "2026-1", "december", "0026-12", "٢٠٢٦-١٢", "", None, 202612])
def test_what_is_not_a_month_says_how_one_is_written(text):
    with pytest.raises(ValueError, match="YYYY-MM, for example 2026-12"):
        normalise_month(text)


def test_naming_no_month_is_none_and_not_an_empty_month():
    assert _optional(None) is None and _optional("  ") is None and _optional("2026-12") == "2026-12"


# ── the rule over the app ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _routes(routes):
    for r in routes:
        if isinstance(r, APIRoute):
            yield r
        elif getattr(r, "routes", None):
            yield from _routes(r.routes)


def _is_text(annotation) -> bool:
    return annotation is str or str in typing.get_args(annotation)


def _asks(metadata) -> bool:
    return any(isinstance(m, BeforeValidator) and m.func in (normalise_month, _optional) for m in metadata)


def _models(annotation):
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield annotation
        for f in annotation.model_fields.values():
            yield from _models(f.annotation)
    for a in typing.get_args(annotation):
        yield from _models(a)


def _payroll_months():
    """(where, name, whether the type is asked) of every text month the payroll routers take."""
    for r in _routes(main.app.routes):
        if not r.endpoint.__module__.startswith("routers.payroll"):
            continue
        for p in r.dependant.query_params:
            if "month" in p.name and _is_text(p.field_info.annotation):
                yield f"{sorted(r.methods)[0]} {r.path}", p.name, _asks(p.field_info.metadata)
        for b in r.dependant.body_params:
            for model in _models(b.field_info.annotation):
                for name, f in model.model_fields.items():
                    if "month" in name and _is_text(f.annotation):
                        yield model.__name__, name, _asks(f.metadata)


def test_every_payroll_month_is_the_type():
    found = set(_payroll_months())
    assert len(found) >= 20, f"only {len(found)} months found: this is not reading the routes"
    bare = sorted((where, name) for where, name, asks in found if not asks)
    assert not bare, bare


# ── through the door ──────────────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.usefixtures("dev_header_auth")
@pytest.mark.parametrize("path", ["/api/payroll/one-time-earnings", "/api/payroll/reports/month-on-month", "/api/payroll/reports/salary-register",
                                  "/api/payroll/statutory-position"])
def test_a_typed_month_that_is_not_one_is_refused_in_words(path):
    r = client.get(path, params={"client_id": "c1", "month": "11"}, headers={"X-Firm-Id": "firm-1", "X-User-Role": "Partner"})
    assert r.status_code == 422 and "The month is written YYYY-MM" in r.text, r.text[:300]
