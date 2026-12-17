"""The date the law now sets is ONE rule, stated twice: `public.apply_due_date_extensions` (migration 803) moves the calendar's
stored obligations, and `domain/compliance/due_date_extensions.in_force` gives the same date to a reader working it out on the spot
(POST-A-624). This holds the two to the same answer for every obligation in a grid of types, periods, states and extensions:
another type, a period at each edge of a span, a state named and not named and unknown, an extension earlier than the rule, two
extensions of which the later wins, and a withdrawn one.

Runs only when HARNESS_PG is set + psql on PATH; skips in the mock-mode job.
"""
from __future__ import annotations

import itertools
import os
import shutil
import subprocess
import uuid
from datetime import date

import pytest

from domain.compliance import due_date_extensions as R

_ADMIN = os.environ.get("HARNESS_PG")
pytestmark = pytest.mark.skipif(not _ADMIN or shutil.which("psql") is None, reason="requires HARNESS_PG + psql")

FIRM = "62400000-0000-0000-0000-000000000001"
CLIENTS = {"27": "62400000-1111-0000-0000-000000000027", "29": "62400000-1111-0000-0000-000000000029",
           None: "62400000-1111-0000-0000-000000000000"}

#: (type, covers_from, covers_to, states, extended to, withdrawn, extends from)
EXTENSIONS = [
    ("GSTR3B", date(2026, 9, 1), date(2026, 10, 1), None, date(2026, 11, 30), False, None),
    ("GSTR3B", date(2026, 10, 1), date(2026, 10, 1), ("29",), date(2026, 12, 5), False, None),
    ("GSTR3B", date(2026, 11, 1), date(2026, 11, 1), None, date(2026, 12, 10), False, None),   # earlier than that period's rule date
    ("GSTR1", date(2026, 10, 1), date(2026, 12, 1), ("27", "29"), date(2027, 1, 31), False, None),
    ("TDS26Q", date(2026, 7, 1), date(2026, 7, 1), None, date(2026, 11, 15), True, None),       # withdrawn
    ("TDS26Q", date(2026, 7, 1), date(2026, 10, 1), None, date(2026, 11, 10), False, None),
    ("ITR", date(2025, 4, 1), date(2025, 4, 1), None, date(2026, 11, 21), False, date(2026, 10, 31)),  # one s.139(1) date only
    ("TAX_AUDIT", date(2025, 4, 1), date(2025, 4, 1), None, date(2026, 10, 21), False, date(2026, 9, 30)),
]

#: (type, period start, the rule's date)
OBLIGATIONS = [
    ("GSTR3B", date(2026, 8, 1), date(2026, 9, 20)),
    ("GSTR3B", date(2026, 9, 1), date(2026, 10, 20)),
    ("GSTR3B", date(2026, 10, 1), date(2026, 11, 20)),
    ("GSTR3B", date(2026, 11, 1), date(2026, 12, 20)),
    ("GSTR1", date(2026, 10, 1), date(2026, 11, 11)),
    ("GSTR1", date(2026, 12, 1), date(2027, 1, 11)),
    ("GSTR1", date(2027, 1, 1), date(2027, 2, 11)),
    ("TDS26Q", date(2026, 7, 1), date(2026, 10, 31)),
    ("TDS24Q", date(2026, 7, 1), date(2026, 10, 31)),
    ("ITR", date(2025, 4, 1), date(2026, 10, 31)),         # the date its extension extends from: moved
    ("TAX_AUDIT", date(2025, 4, 1), date(2026, 8, 31)),   # a later extension that extends another date: not moved
]


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"] + (["-tA"] if tuples else [])
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _val(dsn: str, sql: str) -> str:
    r = _psql(dsn, sql, tuples=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture()
def dsn(pg_template):
    admin = _ADMIN.strip()
    name = f"d624_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not create throwaway db")
    d = f"{admin} dbname={name}"
    try:
        assert not any("803_" in f for f in pg_template.failed), "migration 803 did not apply"
        yield d
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _text(value) -> str:
    return "NULL" if value is None else f"'{value}'"


def _sql_states(states) -> str:
    return "NULL" if states is None else "ARRAY[" + ",".join(f"'{s}'" for s in states) + "]"


def test_the_database_and_the_on_the_spot_rule_give_every_obligation_the_same_date(dsn):
    clients = ", ".join(f"('{cid}', '{FIRM}', 'Co {st or 'unknown'}', 'Private Limited', {_text(st)})" for st, cid in CLIENTS.items())
    obligations = ", ".join(
        f"('{FIRM}', '{cid}', 'GST', '{kind}', '{start}', '{start}', '{start}', '{rule}', 'Not Started')"
        for (kind, start, rule), cid in itertools.product(OBLIGATIONS, CLIENTS.values()))
    extensions = ", ".join(
        f"('{kind}', '{frm}', '{to}', {_sql_states(states)}, '{until}', 'Notification No. {i}/2026-Central Tax', '2026-11-18', "
        f"'the notification as published', {'now()' if withdrawn else 'NULL'}, {_text('withdrawn in a test' if withdrawn else None)}, "
        f"{_text(since)})"
        for i, (kind, frm, to, states, until, withdrawn, since) in enumerate(EXTENSIONS, start=1))
    _val(dsn, f"""
        INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'F', 'f@d624.in');
        INSERT INTO clients (id, firm_id, client_name, entity_type, state_code) VALUES {clients};
        INSERT INTO compliance_records (firm_id, client_id, compliance_type, obligation_type, period_label, period_start,
                                        period_end, due_date, status) VALUES {obligations};
        INSERT INTO due_date_extensions (obligation_type, covers_from, covers_to, state_codes, extended_due_date, notification,
                                         notification_date, read_from, withdrawn_at, withdrawn_reason, extends_from) VALUES {extensions};
        SELECT public.apply_due_date_extensions();
    """)
    live = tuple(R.Extension(obligation_type=k, covers_from=f, covers_to=t, extended_due_date=u, notification="n",
                             notification_date=date(2026, 11, 18), source="s", read_on=date(2026, 11, 18),
                             also_moves=frozenset(), state_codes=s, extends_from=since)
                 for k, f, t, s, u, withdrawn, since in EXTENSIONS if not withdrawn)
    state_of = {cid: st for st, cid in CLIENTS.items()}
    rows = _val(dsn, "SELECT client_id || '|' || obligation_type || '|' || period_start || '|' || due_date || '|' || "
                     "coalesce(statutory_due_date, due_date) FROM compliance_records ORDER BY 1")
    compared, moved = 0, 0
    for line in rows.splitlines():
        cid, kind, start, due, rule = line.split("|")
        expected = R.in_force(kind, date.fromisoformat(start), date.fromisoformat(rule), state_of[cid], extensions=live)
        assert due == expected.isoformat(), (kind, start, state_of[cid], due, expected)
        compared += 1
        moved += due != rule
    assert compared == len(OBLIGATIONS) * len(CLIENTS)
    assert 9 <= moved < compared, (moved, compared)
