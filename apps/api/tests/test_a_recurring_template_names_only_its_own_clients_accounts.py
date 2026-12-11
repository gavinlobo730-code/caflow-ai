"""A recurring journal template names only its own client's accounts, or the firm's (POST-A-704).

WHAT WAS WRONG

Saving a template checked that every line had an account, was a debit or a credit, and that the lines balanced, but not
WHOSE account each line named. The database refuses a journal line whose account belongs to another client (migration
360's trigger on `journal_lines`), so a template naming one was accepted at save and then failed every time it fell due,
and the CA learnt of it only from the failed generation.

THE RULE

The same question the trigger asks, asked at save: a line's account must be this firm's, and either the template's own
client's or firm-level (`client_id IS NULL`). The refusal names the line.

Negative control: against the previous code `_assert_accounts_are_the_clients` does not exist and neither save path asks.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi import HTTPException

API_ROOT = Path(__file__).resolve().parents[1]


class _Query:
    def __init__(self, rows):
        self._rows = rows
        self._eq: dict = {}
        self._in: tuple | None = None

    def select(self, *_a, **_k):
        return self

    def eq(self, col, val):
        self._eq[col] = val
        return self

    def in_(self, col, vals):
        self._in = (col, {str(v) for v in vals})
        return self

    def execute(self):
        out = [r for r in self._rows if all(r.get(c) == v for c, v in self._eq.items())]
        if self._in:
            col, vals = self._in
            out = [r for r in out if str(r.get(col)) in vals]

        class _Res:
            data = out
        return _Res()


class _Db:
    def __init__(self, accounts):
        self._accounts = accounts

    def table(self, name):
        assert name == "chart_of_accounts", name
        return _Query(self._accounts)


ACCOUNTS = [
    {"id": "a-own-rent", "firm_id": "F1", "client_id": "C1"},
    {"id": "a-own-bank", "firm_id": "F1", "client_id": "C1"},
    {"id": "a-firm-level", "firm_id": "F1", "client_id": None},
    {"id": "a-other-client", "firm_id": "F1", "client_id": "C2"},
    {"id": "a-other-firm", "firm_id": "F2", "client_id": "C1"},
]


def _lines(dr, cr):
    return [{"account_id": dr, "debit_paise": 5_00_000, "credit_paise": 0},
            {"account_id": cr, "debit_paise": 0, "credit_paise": 5_00_000}]


def test_the_clients_own_accounts_and_a_firm_level_account_are_accepted():
    from services.recurring_journal_service import _assert_accounts_are_the_clients
    _assert_accounts_are_the_clients("F1", "C1", _lines("a-own-rent", "a-own-bank"), _Db(ACCOUNTS))
    _assert_accounts_are_the_clients("F1", "C1", _lines("a-firm-level", "a-own-bank"), _Db(ACCOUNTS))


@pytest.mark.parametrize("stranger, line_no", [("a-other-client", 2), ("a-other-firm", 2), ("not-an-account", 2)])
def test_an_account_of_another_client_another_firm_or_none_is_refused_naming_the_line(stranger, line_no):
    from services.recurring_journal_service import _assert_accounts_are_the_clients
    with pytest.raises(HTTPException) as e:
        _assert_accounts_are_the_clients("F1", "C1", _lines("a-own-rent", stranger), _Db(ACCOUNTS))
    assert e.value.status_code == 422
    assert f"Line {line_no} names an account that is not this client's or the firm's" in e.value.detail


def test_the_first_bad_line_is_the_one_named():
    from services.recurring_journal_service import _assert_accounts_are_the_clients
    with pytest.raises(HTTPException) as e:
        _assert_accounts_are_the_clients("F1", "C1", _lines("a-other-client", "a-own-bank"), _Db(ACCOUNTS))
    assert "Line 1 " in e.value.detail


def test_both_save_paths_ask_before_they_write():
    """A rule asked at create and not at update is one edit from being none."""
    tree = ast.parse((API_ROOT / "services" / "recurring_journal_service.py").read_text())
    asks = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in {"create_template", "update_template"}:
            calls = [c for c in ast.walk(node) if isinstance(c, ast.Call)
                     and getattr(c.func, "id", None) == "_assert_accounts_are_the_clients"]
            writes = [c for c in ast.walk(node) if isinstance(c, ast.Attribute) and c.attr in {"insert", "update"}]
            assert calls, f"{node.name} does not ask whose accounts the lines name"
            assert all(calls[0].lineno < w.lineno for w in writes), f"{node.name} writes before it asks"
            asks[node.name] = True
    assert asks == {"create_template": True, "update_template": True}
