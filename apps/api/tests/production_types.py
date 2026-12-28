"""Refuse, in mock mode, a write Postgres would refuse in production.

WHY THIS EXISTS
    The mock suite runs against an in-memory dict, which accepts anything. Five
    of the defects in the 7 September 2026 audit were the same shape: code that
    writes a value or a column the real database does not have, so every test
    passes and the write fails only against Postgres — usually silently, because
    the failing statement is inside a broad try/except or a background job.

    The worst of them: routers/fixed_assets.py wrote `'2026-04'` into
    `fixed_assets.depreciation_posted_through`, which is DATE. Postgres answers
    22007 and rejects the WHOLE update, so every other column in it stays as it
    was. Posting depreciation had never worked against the real database, and
    10,000 passing tests said otherwise.

    `tests/fixtures/production_schema_*.json` already records every column and
    its type — it was built for the drift tests. This reads it on the write
    path instead, which costs nothing and needs no Postgres.

WHAT IS CHECKED, AND WHAT IS NOT
    Checked: a column production does not have (PostgREST rejects the whole
    write with PGRST204), and the types that actually reject an insert — date,
    timestamp, the integer family, boolean, numeric.

    NOT checked: uuid and text. Fixtures use synthetic ids ("client-1",
    "FIRM-A") throughout, which is the tests' own business and not a claim about
    production; and every Python value has a text rendering, so a text column
    rejects nothing.

    A table the snapshot predates is skipped rather than failed. The snapshot
    goes stale by design (docs/schema-drift.md) and a test that fails because a
    NEW table is new would be noise, not a finding.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

_FIXTURES = Path(__file__).resolve().parent / "fixtures"

# The newest production_schema_*.json in the fixtures directory, so refreshing
# the snapshot (its README says how) does not need an edit here. The sibling
# *.meta.json is excluded by name: it describes the snapshot rather than being
# one, and picking it up silently gives six "tables" and checks nothing.
_SNAPSHOTS = sorted(f for f in _FIXTURES.glob("production_schema_*.json")
                    if not f.name.endswith(".meta.json"))
SCHEMA_FILE = _SNAPSHOTS[-1] if _SNAPSHOTS else None
_SCHEMA: dict[str, dict] = (
    json.loads(SCHEMA_FILE.read_text(encoding="utf-8")) if SCHEMA_FILE else {}
)

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")
_NUMERIC_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")


# ── Columns the snapshot predates ──────────────────────────────────────────
#
# The snapshot is a point-in-time copy (see its README and docs/schema-drift.md)
# and goes stale by design. A column added by a migration AFTER that date is not
# drift and must not fail here — but "not in the snapshot" and "not in
# production" look identical from inside a test, which is exactly the confusion
# this module exists to remove. So each one is named with the migration that
# added it, and the entry becomes provably removable the moment the snapshot is
# refreshed: if the column is in the new snapshot, delete the line.
#
# Keep this SHORT. A long list means the snapshot needs refreshing, not that the
# list needs another entry.
_IN_PARTS = "migration 949 (POST-B-214, POST-A-953): an asset split into parts, and a life revised part way through it"
_EXPORT_KINDS = "migration 952 (POST-A-205): which kind of export a job is, and the files of one kept in parts"
_PAID_FIRST = "migration 954 (POST-B-136): the tax on an advance paid in a foreign currency, and what a bill takes of it"
_APPLIED_LATER = "migration 955 (POST-A-957): the day part of a foreign advance was applied, what it was carried at and its exchange difference's entry"
_BOOKS_SWITCH = "migration 959 (POST-B-082): when a firm turned off its AI's reading of client books, and who did"
_DEADLINES_CHOSEN = "migration 962 (POST-B-322): which deadlines a client is reminded of, how many days before, and in what words"
_IN_LIEU = "migration 968 (POST-B-166): a profit in lieu of salary on the payslip, and a payment made after somebody has left"
_OWN_HEADS = "migration 967 (POST-A-086): a client's own pay heads on the payslip and in the run's totals"
ADDED_AFTER_THE_SNAPSHOT: dict[tuple[str, str], str] = {
    ("payroll_slips", "one_time_in_lieu_paise"): _IN_LIEU, ("payroll_settlements", "later_payment_on"): _IN_LIEU,
    **{("payroll_slips", column): _OWN_HEADS for column in ("own_heads", "own_earnings_paise", "own_taxable_paise", "own_deductions_paise", "esi_wages_paise")},
    ("payroll_runs", "total_own_deductions_paise"): _OWN_HEADS,
    **{(table, column): _APPLIED_LATER for table in ("purchase_payment_allocations", "receipt_allocations") for column in ("applied_on", "advance_paise", "fx_entry_id")},
    ("purchase_payments", "tds_exchange_rate"): _PAID_FIRST, ("purchase_payments", "tds_exchange_rate_date"): _PAID_FIRST,
    ("purchase_payments", "tds_base_txn"): _PAID_FIRST, ("purchase_bills", "tds_advance_adjusted_txn"): _PAID_FIRST,
    ("vendors", "gst_registration_ended_on"): "migration 964 (POST-B-109): the day a supplier's GST registration ended",
    ("chart_of_accounts", "itr_head"): "migration 953 (POST-A-343): which head of the income-tax return an account is",
    ("data_export_jobs", "kind"): _EXPORT_KINDS, ("data_export_jobs", "parts"): _EXPORT_KINDS,
    ("fixed_assets", "estimate_from"): _IN_PARTS, ("fixed_assets", "estimate_accumulated_paise"): _IN_PARTS, ("fixed_assets", "split_through"): _IN_PARTS,
    ("fixed_assets", "split_year_opening_paise"): _IN_PARTS, ("fixed_assets", "carved_out"): _IN_PARTS,
    ("client_reminder_settings", "deadline_kinds"): _DEADLINES_CHOSEN,
    ("client_reminder_settings", "deadline_days_before"): _DEADLINES_CHOSEN,
    ("client_reminder_settings", "deadline_message"): _DEADLINES_CHOSEN,
    ("team_appraisals", "salary_revision_id"): "migration 960 (POST-A-589): the salary revision an increment was carried in as",
    ("ai_firm_budgets", "books_off_at"): _BOOKS_SWITCH, ("ai_firm_budgets", "books_off_by"): _BOOKS_SWITCH,
    # The schema fixture was refreshed to migration 948 on 28 December 2026 (10:50 IST), assembled over the capture before it and proved by md5
    # (tests/fixtures/README.md). Below: what a migration above that mark adds.
}


def known_table(table: str) -> bool:
    """Whether the snapshot has anything to say about this table."""
    return table in _SCHEMA


def assert_write_fits_production_types(table: str, payload) -> None:
    """Fail on a value production's column type would reject.

    `payload` may be one row or a list of them, matching PostgREST's insert.
    """
    columns = _SCHEMA.get(table)
    if columns is None:
        return
    rows = payload if isinstance(payload, list) else [payload]
    for row in rows:
        if not isinstance(row, dict):
            continue
        for key, value in row.items():
            spec = columns.get(key)
            if spec is None and (table, key) in ADDED_AFTER_THE_SNAPSHOT:
                continue
            assert spec is not None, (
                f"{table}.{key} is not a column in production — PostgREST rejects "
                f"the WHOLE write with PGRST204, so every other column in it is "
                f"never written either. Either the migration adding it is missing, "
                f"or the snapshot in {SCHEMA_FILE.name if SCHEMA_FILE else '?'} is "
                f"stale (docs/schema-drift.md says how to refresh it). If a "
                f"migration after the snapshot's date added it, name it in "
                f"ADDED_AFTER_THE_SNAPSHOT above rather than widening the check."
            )
            kind = spec["type"] if isinstance(spec, dict) else str(spec)
            if value is None:
                continue
            if kind == "date":
                ok = isinstance(value, date) or (
                    isinstance(value, str) and _DATE_RE.match(value))
                assert ok, (
                    f"{table}.{key} is a DATE and this write gives it {value!r}. "
                    f"Postgres answers 22007 invalid_input_syntax_for_type_date and "
                    f"rejects the WHOLE update — every other column in it silently "
                    f"stays as it was."
                )
            elif kind.startswith("timestamp"):
                # A bare date is the interesting failure here, and it is NOT a
                # rejected write: Postgres parses '2026-09-08' as midnight in
                # the session's timezone, so the column quietly records an
                # instant nobody chose. That is harder to find than an error,
                # which is why it is refused rather than allowed.
                ok = isinstance(value, datetime) or (
                    isinstance(value, str) and _TIMESTAMP_RE.match(value))
                assert ok, (
                    f"{table}.{key} is {kind} and this write gives it {value!r}. "
                    f"Postgres will ACCEPT a bare date and store midnight in the "
                    f"session's timezone — an instant nobody chose. Pass a real "
                    f"timestamp (core.ist_clock.ist_now())."
                )
            elif kind in ("bigint", "integer", "smallint"):
                assert isinstance(value, int) and not isinstance(value, bool), (
                    f"{table}.{key} is {kind} and this write gives it {value!r}. "
                    f"Money crosses this boundary as integer paise (CLAUDE.md); a "
                    f"float here is both a type error and a rounding one."
                )
            elif kind == "boolean":
                assert isinstance(value, bool), (
                    f"{table}.{key} is boolean and this write gives it {value!r}.")
            elif kind == "numeric":
                # A STRING IS FINE HERE and is not a defect: Postgres parses a
                # numeric literal out of it on input, and the codebase sends
                # exchange rates that way on purpose — a rate is decimal and a
                # float round-trip is what the money rules forbid. What is
                # refused is a string that is not a number, and a bool.
                ok = (isinstance(value, (int, float, Decimal))
                      and not isinstance(value, bool))
                if isinstance(value, str):
                    ok = _NUMERIC_RE.match(value.strip()) is not None
                assert ok, (
                    f"{table}.{key} is numeric and this write gives it {value!r}, "
                    f"which Postgres cannot parse as a number.")
