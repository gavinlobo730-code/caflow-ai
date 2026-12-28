"""A guard function an old migration made, and the tables later migrations put it on.

A rollback runs newest first, so an old file's rollback finds none of the later tables guarded. A test that runs one old rollback on a database
built from EVERY migration has to take the later guards off by itself, or the function cannot be dropped: 944 put the journal-entry guard
(573) on the old books' vouchers.
"""
from __future__ import annotations

import subprocess
from pathlib import Path


def take_off_the_guards_put_on_since(dsn: str, function: str, rollback: Path) -> None:
    """Drop every trigger that runs `function` on a table the rollback does not name."""
    def run(sql: str) -> subprocess.CompletedProcess:
        done = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-tA", "-c", sql], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done
    named = rollback.read_text(encoding="utf-8")
    rows = run(f"SELECT c.relname || ' ' || t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_proc p ON p.oid = t.tgfoid WHERE p.proname = '{function}'")
    for table, trigger in (row.split(" ") for row in rows.stdout.split("\n") if row):
        if table not in named:
            run(f'DROP TRIGGER "{trigger}" ON public.{table}')
