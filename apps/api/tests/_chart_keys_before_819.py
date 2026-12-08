"""Put a throwaway database's chart of accounts back to the keys it had before migration 819 (POST-B-337).

A test that REPLAYS a migration older than 819 (482's office equipment account, 553's amortisation ledger, 397's capital work in
progress account) runs it against a database built from every migration, 819 included. Those migrations ran, once, against
migration 015's firm-wide keys: their `ON CONFLICT ... DO NOTHING` skipped an account the firm already had under any client, and
397 names `chart_of_accounts_firm_code_unique` itself. 819 dropped those keys and refuses a client's own account and a firm-level
one sharing a name with a trigger, which `ON CONFLICT` does not catch. So the replay is run against the schema it was written for,
by applying 819's own rollback to the throwaway database first. Production never replays them: each ran once, before 819.
"""
from __future__ import annotations

import pathlib
import subprocess

_ROLLBACK = next((pathlib.Path(__file__).resolve().parents[1] / "migrations").glob("819_*_rollback.sql"))


def put_the_firm_wide_chart_keys_back(dsn: str) -> None:
    r = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", str(_ROLLBACK)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
