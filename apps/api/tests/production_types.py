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
ADDED_AFTER_THE_SNAPSHOT: dict[tuple[str, str], str] = {
    # The schema fixture was refreshed to migration 881 on 24 December 2026 (08:46 IST), assembled over the capture before it and proved by md5
    # 87430ea0d1fd14861e2fb9b7678383f9 over 5,735 columns in 367 tables, production working out the same hash over its own rows (the fixtures'
    # README has the steps). The entries for migrations 866 to 880 that were here are in the snapshot now. An entry belongs here only for a
    # migration added after the snapshot.
    ("debit_note_lines", "sort_order"): "migration 884 (POST-A-801): where a line stands on its document",
    ("purchase_credit_note_lines", "sort_order"): "migration 884 (POST-A-801): where a line stands on its document",
    ("fixed_deposits", "interest_terms"): "migration 882 (POST-A-266): the terms a deposit's maturity amount is worked out from",
    ("fixed_deposits", "compounding_months"): "migration 882 (POST-A-266): the terms a deposit's maturity amount is worked out from",
    ("fixed_deposits", "days_left_terms"): "migration 882 (POST-A-266): the terms a deposit's maturity amount is worked out from",
    ("payroll_employees", "person_with_disability"): "migration 883 (POST-B-145): recorded by the CA, so the ESI wage limit is Rs 25,000",
    ("payroll_slips", "other_employer_salary_in_tds_estimate_paise"): "migration 901 (POST-A-084): what a slip's tax took in of salary reported from another employer",
    ("payroll_slips", "other_employer_tds_credited_paise"): "migration 901 (POST-A-084): what a slip's tax took in of salary reported from another employer",
    ("payroll_slips", "tds_with_other_employer_paise"): "migration 901 (POST-A-084): what a slip's tax took in of salary reported from another employer",
    ("payroll_slips", "tds_on_own_salary_alone_paise"): "migration 901 (POST-A-084): what a slip's tax took in of salary reported from another employer",
    ("client_pt_registrations", "return_frequency"): "migration 907 (POST-A-883): how often the employer files its professional tax return, and the year that was answered for",
    ("client_pt_registrations", "return_frequency_fy"): "migration 907 (POST-A-883): how often the employer files its professional tax return, and the year that was answered for",
    ("advance_tax_payments", "tds_tcs_paise"): "migration 909 (POST-A-869): what each instalment is measured net of",
    ("advance_tax_payments", "relief_paise"): "migration 909 (POST-A-869): what each instalment is measured net of",
    ("clients", "gst_registration_end_date"): "migration 911 (POST-A-851): the day the client's first GST registration ended",
    ("payroll_slips", "pf_voluntary_paise"): "migration 912 (POST-A-806): the voluntary part of an employee's provident fund deduction",
    ("payroll_slips", "pf_voluntary_wages_paise"): "migration 912 (POST-A-806): the voluntary part of an employee's provident fund deduction",
    ("purchase_bills", "tds_exchange_rate"): "migration 913 (POST-A-859): the rate TDS on a foreign-currency bill was worked at",
    ("purchase_bills", "tds_exchange_rate_date"): "migration 913 (POST-A-859): the rate TDS on a foreign-currency bill was worked at",
    ("delivery_challan_returns", "lot_kind"): "migration 914 (POST-C-043): which table of FORM GST ITC-04 a lot belongs in",
    ("delivery_challan_returns", "other_worker_name"): "migration 914 (POST-C-043): which table of FORM GST ITC-04 a lot belongs in",
    ("delivery_challan_returns", "other_worker_gstin"): "migration 914 (POST-C-043): which table of FORM GST ITC-04 a lot belongs in",
    ("delivery_challan_returns", "other_worker_state_code"): "migration 914 (POST-C-043): which table of FORM GST ITC-04 a lot belongs in",
    ("delivery_challan_returns", "supply_invoice_no"): "migration 914 (POST-C-043): which table of FORM GST ITC-04 a lot belongs in",
    ("delivery_challan_returns", "supply_invoice_date"): "migration 914 (POST-C-043): which table of FORM GST ITC-04 a lot belongs in",
    ("itr_filings", "verified_how"): "migration 917 (POST-A-908): how a filed income-tax return was verified, and the day that counts",
    ("itr_filings", "verified_on"): "migration 917 (POST-A-908): how a filed income-tax return was verified, and the day that counts",
    ("dtaa_treaty_rates", "rate_condition"): "migration 918 (POST-C-119): a treaty article with two rates holds both",
    ("dtaa_treaty_rates", "second_rate_bps"): "migration 918 (POST-C-119): a treaty article with two rates holds both",
    ("dtaa_treaty_rates", "second_rate_condition"): "migration 918 (POST-C-119): a treaty article with two rates holds both",
    ("vendors", "treaty_rate_condition"): "migration 918 (POST-C-119): which of a two-rate treaty article's conditions a supplier meets",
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
