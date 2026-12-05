"""Give the signed-in role back the privileges migration 806 revokes on the five tables the API alone uses, in a throwaway database.

Migration 806 (POST-A-605) is the FIRST lock on `scheduled_reports`, `tax_audits`, `loans`, `fixed_deposits` and
`tax_planning_records`: a signed-in session holds no privilege on them. Their row policies and triggers (the tax audit's approver
rule of migration 496 and its date rule of 584, the client-clearing guard of 540, the read-only member of 797, the role rules of
261 and 346) stay as the SECOND lock, and several test modules measure that second lock by acting as a signed-in role. With the
first lock in place every such statement is refused by the privilege before a policy or a trigger is asked, so those modules call
`give_the_five_tables_access_back` once their rows are seeded; the privilege itself is measured by `test_806_*_pg.py`, and the
access matrix measures the policies with the same rollback applied.

The rollback file is the source, so this cannot drift from what the migration took away.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

_ROLLBACK_806 = (Path(__file__).resolve().parents[1] / "migrations" /
                 "806_a_signed_in_session_reads_and_writes_none_of_the_five_tables_the_api_alone_uses_rollback.sql")


def give_the_five_tables_access_back(dsn: str) -> None:
    done = subprocess.run(["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q", "-f", "-"],
                          input=_ROLLBACK_806.read_text(encoding="utf-8"), capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
