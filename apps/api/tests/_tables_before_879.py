"""Put back, empty, the eight retired tables migration 879 dropped (POST-B-304).

A test that REPLAYS a migration older than 879 which names one of them (529, 536, 540, 551), or its rollback, runs it against a database
built from every migration, 879 included, where the name no longer resolves. So the replay is run against the schema it was written for, by
applying 879's own rollback to the throwaway database first: rollbacks are applied newest first. Production never replays them: each ran
once, before 879.
"""
from __future__ import annotations

import pathlib
import subprocess

#: 1008 drops the two tables of the old store of party credit (POST-A-972), which 536 writes about: its rollback goes first, being the newer.
_ROLLBACK_1008 = next((pathlib.Path(__file__).resolve().parents[1] / "migrations").glob("1008_*_rollback.sql"))
#: 1013 drops nine empty tables nothing reads (POST-A-978), which 294, 538, 562, 570, 595, 1011 and 1012 write about.
_ROLLBACK_1013 = next((pathlib.Path(__file__).resolve().parents[1] / "migrations").glob("1013_*_rollback.sql"))
_ROLLBACK = next((pathlib.Path(__file__).resolve().parents[1] / "migrations").glob("879_*_rollback.sql"))

DROPPED = ("sales_invoices", "client_health_scores", "ledger_balances", "documents", "document_extractions", "document_risks",
           "demo_filings", "reminders")


def put_the_dropped_tables_back_sql() -> str:
    return _ROLLBACK.read_text(encoding="utf-8")


def put_the_dropped_tables_back(dsn: str) -> None:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(_ROLLBACK)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def put_the_party_credit_tables_back(dsn: str) -> None:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(_ROLLBACK_1008)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def put_the_nine_empty_tables_back(dsn: str) -> None:
    there = subprocess.run(["psql", dsn, "-X", "-q", "-tA", "-c", "SELECT to_regclass('public.account_group_mappings') IS NOT NULL"], capture_output=True, text=True)
    if there.stdout.strip() == "t":
        return
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(_ROLLBACK_1013)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
