"""Migration 959 on a real database: the switch is on until a member of the firm turns it off, only the server writes it, and it undoes (POST-B-082)."""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_476_a_firm_can_cap_its_monthly_ai_use_pg import (  # noqa: F401 - `db` is the fixture
    EXEC_AUTH, FIRM, OTHER_PARTNER_ID, PARTNER_AUTH, PARTNER_ID, _as, _as_scalar, _budget, _psql, _rows, _scalar, db, pytestmark)

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
STEM = "959_a_firm_can_turn_off_its_ais_reading_of_client_books"
__all__ = ["pytestmark"]


def _off(member: str) -> str:
    return (f"INSERT INTO public.ai_firm_budgets (firm_id, books_off_at, books_off_by) VALUES ('{FIRM}', now(), '{member}') "
            f"ON CONFLICT (firm_id) DO UPDATE SET books_off_at = now(), books_off_by = excluded.books_off_by;")


def test_a_firm_with_an_allowance_reads_the_books_until_it_is_turned_off(db):  # noqa: F811
    assert _psql(db, _budget(FIRM, tokens="1000")).returncode == 0
    assert _rows(db, "SELECT books_off_at, books_off_by FROM public.ai_firm_budgets")[0] == {"books_off_at": None, "books_off_by": None}
    r = _psql(db, _off(PARTNER_ID))
    assert r.returncode == 0, r.stderr
    row = _rows(db, "SELECT monthly_token_limit, books_off_at, books_off_by FROM public.ai_firm_budgets")[0]
    assert row["monthly_token_limit"] == 1000 and row["books_off_at"] and row["books_off_by"] == PARTNER_ID


def test_a_member_of_another_firm_is_not_named_and_a_member_who_goes_leaves_it_off(db):  # noqa: F811
    r = _psql(db, _off(OTHER_PARTNER_ID))
    assert r.returncode != 0 and "firm" in r.stderr, r.stderr
    assert _psql(db, _off(PARTNER_ID)).returncode == 0
    assert _psql(db, f"DELETE FROM users WHERE id = '{PARTNER_ID}';").returncode == 0
    row = _rows(db, "SELECT books_off_at, books_off_by FROM public.ai_firm_budgets")[0]
    assert row["books_off_at"] and row["books_off_by"] is None


@pytest.mark.parametrize("who", [PARTNER_AUTH, EXEC_AUTH])
def test_no_signed_in_session_turns_it_back_on(db, who):  # noqa: F811
    assert _psql(db, _off(PARTNER_ID)).returncode == 0
    r = _as(db, who, "UPDATE public.ai_firm_budgets SET books_off_at = NULL;")
    assert r.returncode != 0 and "permission denied" in r.stderr
    assert _scalar(db, "SELECT count(*) FROM public.ai_firm_budgets WHERE books_off_at IS NOT NULL;") == "1"
    assert _as_scalar(db, EXEC_AUTH, "SELECT count(*) FROM public.ai_firm_budgets;") == "0"


def test_it_runs_twice_undoes_and_can_be_put_back(db):  # noqa: F811
    up, down = (MIGRATIONS / f"{STEM}.sql").read_text(), (MIGRATIONS / f"{STEM}_rollback.sql").read_text()
    columns = ("SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'ai_firm_budgets' "
               "AND column_name LIKE 'books_off%';")
    for sql, left in ((up, "2"), (down, "0"), (down, "0"), (up, "2")):
        r = _psql(db, sql)
        assert r.returncode == 0, r.stderr
        assert _scalar(db, columns) == left
    assert _psql(db, _off(PARTNER_ID)).returncode == 0
    assert _psql(db, _off(OTHER_PARTNER_ID)).returncode != 0, "the member check is back with the column"
