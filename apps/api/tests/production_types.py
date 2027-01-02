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

import itertools
import json
import re
import uuid
from datetime import date, datetime, timezone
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
_A_GROUP = "migration 1019 (POST-A-982): a holding that moved in steps, and a company's cash and price in a group's year"
_COLLECTED = "migration 1018 (POST-A-590): income tax a client collects from its buyers"
# The schema fixture was refreshed to migration 1017 on 1 January 2027 (13:38 IST): a build of every migration to it, which production's own md5 equals
# (tests/fixtures/README.md). Here: what a migration after that mark adds.
ADDED_AFTER_THE_SNAPSHOT: dict[tuple[str, str], str] = {
    **{("client_sales_invoices", column): _COLLECTED for column in (
        "tcs_kind", "tcs_part_paise", "tcs_base_paise", "tcs_rate_bps", "tcs_paise", "tcs_reason", "tcs_certificate_no")},
    **{("customers", column): _COLLECTED for column in ("tcs_statement_status", "tcs_opts_out_of_new_regime")},
    ("consolidation_members", "holding_changes"): _A_GROUP,
    **{("capital_gains", column): "migration 1021 (POST-A-998)" for column in ("assessee_type", "improvements")},
    **{(table, "transfer_expense_paise"): "migration 1024 (POST-A-998)" for table in ("capital_gains", "income_tax_asset_blocks")},
    **{("consolidation_member_years", column): _A_GROUP for column in ("cash_flow", "consideration_paise", "consideration_cash_paise")},
}


#: Columns the snapshot says may not be empty and a later migration lets be, with no value of their own when none is sent. Removable the way the list above is.
_MAY_BE_EMPTY_SINCE: dict[tuple[str, str], str] = {
    ("customers", "credit_days"): "migration 1022 (POST-A-998): no payment terms agreed is not thirty days",
    ("clients", "gst_registration_type"): "migration 1023 (POST-A-998): a type nobody recorded is not a regular registration",
    ("client_gst_registrations", "filing_frequency"): "migration 1023 (POST-A-998): a registration that files neither return has no frequency",
    ("fee_engagements", "billing_cycle"): "migration 1023 (POST-A-998): a signed letter's fee carries no period",
    **{("payroll_employees", column): "migration 1023 (POST-A-998): an employee nobody said it of"
       for column in ("eps_eligible", "gratuity_act_covered", "person_with_disability")},
}
for (_table, _column), _why in _MAY_BE_EMPTY_SINCE.items():
    if _column in _SCHEMA.get(_table, {}):
        _SCHEMA[_table][_column] = {**_SCHEMA[_table][_column], "nullable": "YES", "default": None}


#: Facts a column default used to fill in for a writer who said nothing, and no longer does (migration 1023, POST-A-998). Removable the way the lists above are.
_NO_DEFAULT_SINCE_1023: dict[str, tuple[str, ...]] = {
    "client_profiles": ("compliance_score", "portal_engagement", "doc_upload_reliability", "preferred_contact"),
    "firm_profiles": ("portfolio_compliance_score", "billing_recovery_rate", "avg_revenue_per_client_paise", "portfolio_health_trend", "revenue_growth_trend", "team_utilisation_trend"),
    "tax_audit_checklists": ("financial_year",),
    "tax_planning_records": ("financial_year", "regime"),
    "clients": ("payment_terms_days",),
    "fixed_deposits": ("tds_applicable",),
    "mca_companies": ("company_category",),
    "mca_directors": ("designation",),
    "dsc_records": ("dsc_type", "purpose"),
    "self_assessment_challans": ("major_head", "minor_head"),
    "party_refunds": ("payment_mode",),
    "sales_quotation_lines": ("gst_rate_percent", "quantity"),
    "sales_order_lines": ("gst_rate_percent", "quantity"),
    "purchase_order_lines": ("gst_rate_percent", "quantity", "itc_eligible"),
    "recurring_invoice_template_lines": ("gst_rate_bps", "quantity"),
    "delivery_challan_lines": ("quantity",),
    "goods_receipt_lines": ("quantity",),
}
for _table, _columns in _NO_DEFAULT_SINCE_1023.items():
    for _column in _columns:
        if _column in _SCHEMA.get(_table, {}):
            _SCHEMA[_table][_column] = {**_SCHEMA[_table][_column], "default": None}

#: Facts whose column keeps its default, because hundreds of the real-database tests' own statements lean on it, and that every writer in the API states all the same:
#: the GST rate of a line, whether credit is allowed, how a receipt was paid. An insert that leaves one out is refused here in every test that writes, so a new writer
#: cannot have the database answer for the CA (POST-A-998).
STATED_BY_EVERY_WRITER: dict[str, tuple[str, ...]] = {
    "attendance": ("days_present", "working_days"),
    "payroll_slips": ("days_present", "working_days"),
    "bank_accounts": ("account_type",),
    "billing_schedules": ("gst_rate",),
    "bonus_declarations": ("rate_bps",),
    "client_gst_registrations": ("registration_type",),
    "client_sales_invoice_lines": ("gst_rate_bps", "quantity"),
    "credit_note_lines": ("gst_rate_bps", "quantity"),
    "sales_debit_note_lines": ("gst_rate_bps", "quantity"),
    "purchase_bill_lines": ("gst_rate_bps", "quantity", "itc_eligible"),
    "debit_note_lines": ("itc_eligible",),
    "purchase_credit_note_lines": ("itc_eligible",),
    "recurring_purchase_bill_template_lines": ("gst_rate_bps", "quantity", "itc_eligible"),
    "client_sales_invoices": ("invoice_type", "supply_type"),
    "recurring_invoice_templates": ("invoice_type", "supply_type"),
    "consolidation_members": ("country",),
    "currencies": ("minor_unit",),
    "entity_addresses": ("address_type", "country"),
    "fee_receipts": ("payment_mode",),
    "receipts": ("payment_mode",),
    "purchase_payments": ("payment_mode",),
    "firm_hsn_rate_history": ("supply_type",),
    "firm_pt_slabs": ("basis",),
    "fixed_assets": ("depreciation_method",),
    "gstr2a_records": ("document_type", "section"),
    "hsn_master": ("uqc",),
    "onboarding_checklists": ("entity_type",),
    "payroll_employees": ("pf_applicable", "esi_applicable", "basic_paise", "hra_percent", "da_percent"),
    "payroll_it_declarations": ("regime",),
    "payroll_pay_heads": ("taxable", "follows_attendance", "carries_forward"),
    "payroll_settlement_components": ("kind", "tax_head"),
    "salary_structures": ("basic_percent", "da_percent", "esi_applicable", "hra_percent", "lta_percent", "medical_paise", "pf_applicable", "special_percent"),
    "service_catalogue": ("kind",),
    "tax_audits": ("form_type",),
    "tds_challans": ("minor_head",),
    "tds_deductions": ("return_type",),
    "itr_filings": ("return_type",),
    "ais_records": ("transaction_type",),
    "client_documents": ("doc_type",),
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


# ── What an insert comes back with ─────────────────────────────────────────
#
# Postgres answers a row with EVERY column of the table: the ones the insert left out hold their default, or null. A double that hands back only what it was
# given makes `row["status"]` a KeyError that production never raises, and `row.get("status")` a None that production never answers.

_SEQUENCE = itertools.count(1)
_LITERAL_RE = re.compile(r"^'(?P<text>(?:[^']|'')*)'::(?P<kind>[\w ]+)(?P<array>\[\])?$")


def _default(spec: dict, now: datetime) -> object:
    """The value Postgres gives a column the insert left out, or None where it has no default or one that is not known here."""
    said, kind = str(spec.get("default") or ""), str(spec.get("type") or "")
    if not said:
        return None
    if said in ("true", "false"):
        return said == "true"
    if "gen_random_uuid" in said or "uuid_generate" in said:
        return str(uuid.uuid4())
    if said.startswith("nextval("):
        return next(_SEQUENCE)
    if said == "now()":
        return now.date().isoformat() if kind == "date" else now.isoformat()
    if _NUMERIC_RE.match(said):
        return int(said) if kind in ("bigint", "integer", "smallint") else float(said)
    literal = _LITERAL_RE.match(said)
    if literal is None:
        return None
    text = literal["text"].replace("''", "'")
    if literal["array"] or kind == "ARRAY":
        return [v for v in text.strip("{}").split(",") if v]
    if literal["kind"].startswith("json"):
        return json.loads(text)
    return text


def give_plain_defaults(table: str, row: dict) -> None:
    """The defaults that are a plain value (a yes or no, a number, a word), on a row a test put straight into a table: a stored row holds them. A stamp or an id
    the test left out is left out."""
    for name, spec in _SCHEMA.get(table, {}).items():
        if name not in row and spec.get("nullable") == "NO" and "(" not in str(spec.get("default") or "("):
            value = _default(spec, datetime.now(timezone.utc))
            if isinstance(value, (bool, int)) or (isinstance(value, str) and spec.get("type") in ("text", "character varying")):
                row[name] = value


def as_inserted(table: str, row: dict, *, sent: frozenset[str] = frozenset()) -> dict:
    """`row` with the columns it left out, as Postgres stores it.

    `sent` is the columns the whole statement names. One statement gives every row the same columns, so a row of several that leaves out one that another has is
    sent a NULL for it and NOT the default: PostgREST's rule, and a refusal where the column cannot be null."""
    columns = _SCHEMA.get(table)
    if columns is None:
        return dict(row)
    unsaid = [name for name in STATED_BY_EVERY_WRITER.get(table, ()) if name not in row and name not in sent]
    if unsaid:
        raise FactNotStated(f"an insert into {table} does not state {', '.join(unsaid)}: the database would answer with its own default, and nobody said it "
                            "(tests/production_types.STATED_BY_EVERY_WRITER, POST-A-998)")
    now, out = datetime.now(timezone.utc), dict(row)
    for name in IDENTITY.get(table, ()):
        out.setdefault(name, next(_SEQUENCE))
    for name, spec in columns.items():
        if name not in out:
            out[name] = None if name in sent else _default(spec, now)
        if out[name] is None and spec.get("nullable") == "NO" and (name in sent or name in row or not spec.get("default")):
            raise NotNullViolation(f'null value in column "{name}" of relation "{table}" violates not-null constraint')
    return out


#: Columns the database numbers itself (`GENERATED ... AS IDENTITY`), which the snapshot shows as required and with no default.
#: tests/test_the_test_double_answers_as_postgrest_does_pg.py holds this to the schema.
IDENTITY: dict[str, tuple[str, ...]] = {"gstr2b_bulk_drop_files": ("seq",)}


class FactNotStated(AssertionError):
    """A writer left a fact about the client's affairs to the column's default."""


class NotNullViolation(Exception):
    """Stands in for Postgres's 23502."""
    code = "23502"
