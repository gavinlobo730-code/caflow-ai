"""The tables of the test's database, by name, for a test that puts a row in before it acts or looks at one after.

`tests/conftest.py` gives every test a fresh in-memory database behind both of the server's clients (POST-A-043). A store here is a VIEW of
one table of THAT database, found again at each use, so a store imported once at the top of a file is always the running test's own.

    stores.TDS_RETURNS["r1"]["status"]            a row by its id
    stores.CLIENT_SALES_INVOICES.append({...})    a row put in
    stores.VENDORS.hold([...])                    the table holds exactly these
    with stores.LEADS.holding(leads): ...         the same, put back after

A row put in through a store is stored as given: nothing fills in the columns it leaves out, which is what makes a sparse row a good
question. A row the CODE writes goes through the double's own insert and gets the table's defaults (`tests/e2e_harness.py`).
"""
from __future__ import annotations

import contextlib
from collections.abc import MutableMapping, MutableSequence
from typing import Any, Callable, Iterator

#: The database `tests/conftest.database` gave the running test.
OF_THE_TEST: Any = None


def _current() -> Any:
    """The database the server is reading now: the test's own where it put one behind the client, the fixture's otherwise."""
    from core import supabase_client
    try:
        db = supabase_client.get_supabase()
    except Exception:  # noqa: BLE001 - a test of a database that cannot be reached still seeds the one it was given
        return OF_THE_TEST
    return db if hasattr(db, "rows") and hasattr(db, "_tables") else OF_THE_TEST


def __getattr__(name: str) -> Any:
    if name == "CURRENT":
        return _current()
    raise AttributeError(name)


def serve(db: Any, monkeypatch) -> Any:
    """This database, and not the fixture's, is behind both of the server's clients for the rest of the test."""
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: db)
    monkeypatch.setattr("core.supabase_client.get_service_supabase", lambda: db)
    return db


#: Who the firm's clients and members are, which nearly every door asks before anything else.
DIRECTORY = ("clients", "users", "user_client_assignments", "who_has_a_client", "personal_data_access_log")


class _Beside:
    def __init__(self, small: Any, whole: Any):
        self._small, self._whole = small, whole

    def __getattr__(self, name: str) -> Any:
        return getattr(self._small, name)

    def table(self, name: str) -> Any:
        return (self._whole if name in DIRECTORY else self._small).table(name)


def beside(small: Any) -> Any:
    """A test's own small double for the tables it is about, with the fixture's database answering who the clients and members are."""
    return _Beside(small, OF_THE_TEST)


def held(table: str, row_id: Any) -> dict:
    """The row itself, to look at or to age: what a service hands back is a copy, as it is from a database."""
    return next(r for r in _current().rows(table) if r.get("id") == row_id)


@contextlib.contextmanager
def serving(db: Any):
    """The same, for a block."""
    import pytest
    with pytest.MonkeyPatch.context() as mp:
        yield serve(db, mp)


def _as_stored(table: str, rows: Any) -> None:
    """What the database fills in when a row goes in: each column's default where the test did not give it, and the columns it works out itself."""
    from tests import e2e_harness, production_types
    if not isinstance(_current(), e2e_harness.FakeDB):
        return
    for row in rows:
        if isinstance(row, dict):
            production_types.give_plain_defaults(table, row)
    e2e_harness._apply_generated(table, [r for r in rows if isinstance(r, dict)])


class _Table:
    def __init__(self, table: str):
        self.table = table

    @property
    def _rows(self) -> list[dict]:
        return _current().rows(self.table)

    def _put(self, rows) -> None:
        _as_stored(self.table, rows)
        _current()._tables[self.table] = rows

    @contextlib.contextmanager
    def holding(self, rows):
        before = self._rows
        self.hold(rows)
        try:
            yield self
        finally:
            self._put(before)


class Rows(_Table, MutableSequence):
    """A table as the list of its rows."""

    def __len__(self): return len(self._rows)
    def __iter__(self): return iter(self._rows)
    def __getitem__(self, i): return self._rows[i]
    def __setitem__(self, i, v): self._rows[i] = v
    def __delitem__(self, i): del self._rows[i]
    def __eq__(self, other): return self._rows == list(other)
    def __repr__(self): return repr(self._rows)
    def insert(self, i, v):
        _as_stored(self.table, [v])
        self._rows.insert(i, v)

    def sort(self, **k): self._rows.sort(**k)

    def hold(self, rows) -> None:
        """The table holds exactly these; the list itself is kept, so the test's own name for it sees what the code does."""
        self._put(rows if isinstance(rows, list) else list(rows))


class Keyed(_Table, MutableMapping):
    """A table as rows by a key: a column, or a tuple of columns."""

    def __init__(self, table: str, *key: str, value: Callable[[dict], Any] | None = None):
        super().__init__(table)
        self.key = key or ("id",)
        self.value = value

    def _k(self, row: dict):
        k = tuple(row.get(c) for c in self.key)
        return k if len(k) > 1 else k[0]

    def _named(self, k, row: dict) -> dict:
        for c, v in zip(self.key, k if len(self.key) > 1 else (k,), strict=True):
            row.setdefault(c, v)
        return row

    def __len__(self): return len(self._rows)
    def __iter__(self) -> Iterator: return iter([self._k(r) for r in self._rows])
    def __repr__(self): return repr(dict(self))
    def __eq__(self, other): return dict(self) == dict(other)

    def __getitem__(self, k):
        for r in self._rows:
            if self._k(r) == k:
                return self.value(r) if self.value else r
        raise KeyError(k)

    def __setitem__(self, k, row: dict):
        row = self._named(k, row)
        _as_stored(self.table, [row])
        for i, r in enumerate(self._rows):
            if self._k(r) == k:
                self._rows[i] = row
                return
        self._rows.append(row)

    def __delitem__(self, k):
        for i, r in enumerate(self._rows):
            if self._k(r) == k:
                del self._rows[i]
                return
        raise KeyError(k)

    def hold(self, rows) -> None:
        self._put([self._named(k, r) for k, r in rows.items()] if isinstance(rows, (dict, MutableMapping)) else list(rows))


class Grouped(_Table, MutableMapping):
    """A table as the list of rows under each value of one column."""

    def __init__(self, table: str, column: str):
        super().__init__(table)
        self.column = column

    def __len__(self): return len(set(iter(self)))
    def __iter__(self): return iter(list(dict.fromkeys(r.get(self.column) for r in self._rows)))
    def __repr__(self): return repr({k: list(self[k]) for k in self})

    def __getitem__(self, k):
        rows = _Under(self, k)
        if not len(rows):
            raise KeyError(k)
        return rows

    def setdefault(self, k, default=None):
        if not len(_Under(self, k)):
            self[k] = default or []
        return _Under(self, k)

    def __setitem__(self, k, rows):
        self._put([r for r in self._rows if r.get(self.column) != k])
        for r in rows:
            r.setdefault(self.column, k)
            _as_stored(self.table, [r])
            self._rows.append(r)

    def __delitem__(self, k):
        self._put([r for r in self._rows if r.get(self.column) != k])

    def hold(self, groups) -> None:
        self._put([])
        for k, rows in groups.items():
            self[k] = rows


class Column(_Table, MutableMapping):
    """One column of a table, by the row's id: `stores.USER_RATES["u1"] = 200000` sets it on that row, made if there is none; clearing it empties the column."""

    def __init__(self, table: str, column: str, **a_new_row: Any):
        super().__init__(table)
        self.column, self.a_new_row = column, a_new_row

    def _row(self, key: Any) -> Any:
        return next((r for r in self._rows if r.get("id") == key), None)

    def __getitem__(self, key: Any) -> Any:
        row = self._row(key)
        if row is None or self.column not in row:
            raise KeyError(key)
        return row[self.column]

    def __setitem__(self, key: Any, value: Any) -> None:
        row = self._row(key)
        if row is None:
            row = _current().seed(self.table, {"id": key, **self.a_new_row})
        row[self.column] = value

    def __delitem__(self, key: Any) -> None:
        self._row(key).pop(self.column)

    def __iter__(self) -> Iterator:
        return iter([r["id"] for r in self._rows if self.column in r])

    def __len__(self) -> int:
        return len(list(iter(self)))


class _Under(MutableSequence):
    """The rows of one group, still the table's own."""

    def __init__(self, group: Grouped, key):
        self.group, self.key = group, key

    @property
    def _mine(self): return [r for r in self.group._rows if r.get(self.group.column) == self.key]
    def __len__(self): return len(self._mine)
    def __iter__(self): return iter(self._mine)
    def __getitem__(self, i): return self._mine[i]
    def __eq__(self, other): return self._mine == list(other)
    def __repr__(self): return repr(self._mine)

    def _at(self, i): return next(n for n, r in enumerate(self.group._rows) if r is self._mine[i])
    def __setitem__(self, i, v): self.group._rows[self._at(i)] = v
    def __delitem__(self, i): del self.group._rows[self._at(i)]

    def insert(self, i, v):
        v.setdefault(self.group.column, self.key)
        self.group._rows.append(v)


# ── the tables ────────────────────────────────────────────────────────────────────────────────────────────────────

ACCOUNT_BUDGETS = Keyed("account_budgets", "firm_id", "client_id", "account_id", "financial_year")
ACTIVITY_LOGS = Rows("activity_logs")
AIS_COMPUTATION_DECISIONS = Keyed("ais_computation_decisions")
AIS_RECONCILIATIONS = Keyed("ais_reconciliations", "record_id")
AIS_RECORDS = Keyed("ais_records")
AIS_UPLOADS = Keyed("ais_uploads")
AI_CONVERSATIONS = Rows("ai_conversations")
AI_FEEDBACK = Rows("ai_feedback")
AI_INSIGHTS = Keyed("ai_insights")
AI_INSIGHTS_ROWS = Rows("ai_insights")
AI_MEMORY_TRIGGERS = Rows("ai_memory_triggers")
AI_MESSAGES = Rows("ai_messages")
AI_RECOMMENDATIONS = Rows("ai_recommendations")
AI_SUMMARIES = Rows("ai_summaries")
APPROVAL_REQUESTS = Rows("approval_requests")
ATTENDANCE = Keyed("attendance", "firm_id", "client_id", "month", "employee_id")
BILLING_SCHEDULES = Rows("billing_schedules")
BILL_UPLOAD_ITEMS = Rows("bill_upload_items")
BROUGHT_FORWARD_LOSSES = Keyed("brought_forward_losses")
CHART_OF_ACCOUNTS = Keyed("chart_of_accounts")
CHART_OF_ACCOUNTS_ROWS = Rows("chart_of_accounts")
CLIENTS = Keyed("clients")
CLIENTS_ROWS = Rows("clients")
CLIENT_BUSINESS_TURNOVER = Rows("client_business_turnover")
CLIENT_DOCUMENTS = Rows("client_documents")
CLIENT_FIRM_CUSTOMER_LINKS = Rows("client_firm_customer_links")
CLIENT_PAYROLL_SETTINGS = Keyed("client_payroll_settings", "firm_id", "client_id")
CLIENT_PORTAL_USERS = Rows("client_portal_users")
CLIENT_PROFILES = Rows("client_profiles")
CLIENT_PROFILE_HISTORY = Rows("client_profile_history")
CLIENT_PT_REGISTRATIONS = Keyed("client_pt_registrations", "firm_id", "client_id", "state")
CLIENT_REMINDER_SETTINGS = Keyed("client_reminder_settings", "firm_id")
CLIENT_SALES_INVOICES = Rows("client_sales_invoices")
CLIENT_SALES_INVOICE_LINES = Rows("client_sales_invoice_lines")
CLIENT_STATUTORY_IDENTITY = Keyed("client_statutory_identity", "firm_id", "client_id")
CLIENT_TIMELINE_EVENTS = Rows("client_timeline_events")
COMPLIANCE_EFFORT_ESTIMATES = Rows("compliance_effort_estimates")
COMPLIANCE_RECORDS = Keyed("compliance_records")
COMPLIANCE_RECORDS_ROWS = Rows("compliance_records")
COMPLIANCE_TASKS = Rows("compliance_tasks")
CREDIT_NOTES = Rows("credit_notes")
CREDIT_NOTE_LINES = Rows("credit_note_lines")
CROSS_CLIENT_MATCHES = Rows("cross_client_matches")
CUSTOMERS = Rows("customers")
DEBIT_NOTES = Rows("debit_notes")
DEBIT_NOTE_LINES = Rows("debit_note_lines")
DOCUMENT_ACCEPTANCE_REQUESTS = Rows("document_acceptance_requests")
DOCUMENT_REQUESTS = Rows("document_requests")
DSC_RECORDS = Rows("dsc_records")
EINVOICE_RECORDS = Keyed("einvoice_records")
EMPLOYEE_TAX_CERTIFICATES = Rows("employee_tax_certificates")
ENGAGEMENTS = Rows("engagements")
ENGAGEMENT_EVENTS = Rows("engagement_events")
ENGAGEMENT_TEMPLATES = Rows("engagement_templates")
ENTITIES = Rows("entities")
ENTITY_RELATIONSHIPS = Rows("entity_relationships")
ENTITY_ROLES = Rows("entity_roles")
ENTITY_TO_ENTITY_RELATIONSHIPS = Rows("entity_to_entity_relationships")
EWAY_BILL_RECORDS = Keyed("eway_bill_records")
FEE_ENGAGEMENTS = Keyed("fee_engagements")
FEE_ENGAGEMENTS_ROWS = Rows("fee_engagements")
FEE_INVOICES = Keyed("fee_invoices")
FEE_INVOICES_ROWS = Rows("fee_invoices")
FINANCIAL_STATEMENT_VERSIONS = Grouped("financial_statement_versions", "engagement_id")
FIRM_HSN_LIBRARY = Rows("firm_hsn_library")
FIRM_HSN_RATE_HISTORY = Rows("firm_hsn_rate_history")
FIRM_PROFILES = Rows("firm_profiles")
FIRM_PT_SLABS = Grouped("firm_pt_slabs", "firm_id")
FORM_26AS_RECONCILIATIONS = Keyed("form_26as_reconciliations")
FORM_26AS_RECORDS = Grouped("form_26as_records", "upload_id")
FORM_26AS_UPLOADS = Keyed("form_26as_uploads")
GOVERNMENT_NOTICES = Keyed("government_notices")
GSTR1_RETURNS = Keyed("gstr1_returns")
GSTR2B_RECONCILIATIONS = Keyed("gstr2b_reconciliations")
GSTR3B_RETURNS = Keyed("gstr3b_returns")
HEALTH_ALERTS = Rows("health_alerts")
HEALTH_OVERRIDES = Rows("health_overrides")
HEALTH_SCORES = Keyed("health_scores", "client_id")
HEALTH_SCORE_HISTORY = Rows("health_score_history")
IDEMPOTENT_REQUESTS = Rows("idempotent_requests")
INCOME_TAX_WORKSHEETS = Keyed("income_tax_worksheets", "firm_id", "client_id", "financial_year", "worksheet_kind")
ITR_FILINGS = Keyed("itr_filings")
JOURNAL_ENTRIES = Keyed("journal_entries")
JOURNAL_ENTRIES_ROWS = Rows("journal_entries")
LEADS = Rows("leads")
LEAVE_BALANCES = Keyed("leave_balances", "firm_id", "employee_id", "year")
LOGIN_EVENTS = Rows("login_events")
LOGIN_SESSIONS = Rows("login_sessions")
MCA_COMPANIES = Keyed("mca_companies")
MCA_DIRECTORS = Keyed("mca_directors")
MCA_FILINGS = Keyed("mca_filings")
NOTIFICATIONS = Keyed("notifications")
NOTIFICATIONS_ROWS = Rows("notifications")
NO_DEDUCTION_DECLARATIONS = Rows("no_deduction_declarations")
ONBOARDING_TASKS = Rows("onboarding_tasks")
ONBOARDING_WORKFLOWS = Rows("onboarding_workflows")
PATTERN_ANOMALIES = Rows("pattern_anomalies")
PAYROLL_EMPLOYEES = Rows("payroll_employees")
PAYROLL_ONE_TIME_EARNINGS = Keyed("payroll_one_time_earnings")
PERSONAL_DATA_ACCESS_LOG = Rows("personal_data_access_log")
PORTAL_MESSAGES = Rows("portal_messages")
PRACTICE_EMAIL_LOG = Rows("practice_email_log")
PROPERTIES = Rows("properties")
PROPOSALS = Rows("proposals")
PURCHASE_BILLS = Rows("purchase_bills")
PURCHASE_BILL_LINES = Rows("purchase_bill_lines")
PURCHASE_CREDIT_NOTES = Rows("purchase_credit_notes")
PURCHASE_CREDIT_NOTE_LINES = Rows("purchase_credit_note_lines")
PURCHASE_PAYMENTS = Rows("purchase_payments")
RECEIPTS = Rows("receipts")
RECEIPT_ALLOCATIONS = Rows("receipt_allocations")
RECURRING_INVOICE_RUNS = Rows("recurring_invoice_runs")
RECURRING_INVOICE_TEMPLATES = Rows("recurring_invoice_templates")
RECURRING_JOURNAL_RUNS = Rows("recurring_journal_runs")
RECURRING_JOURNAL_TEMPLATES = Rows("recurring_journal_templates")
RECURRING_PURCHASE_BILL_RUNS = Rows("recurring_purchase_bill_runs")
RECURRING_PURCHASE_BILL_TEMPLATES = Rows("recurring_purchase_bill_templates")
RELATED_PARTY_LOANS = Rows("related_party_loans")
RENEWALS = Rows("renewals")
SALES_DEBIT_NOTES = Rows("sales_debit_notes")
SALES_DEBIT_NOTE_LINES = Rows("sales_debit_note_lines")
SCHEDULER_RUNS = Rows("scheduler_runs")
SERVICE_CATALOGUE = Rows("service_catalogue")
SIGNUP_LINKS = Keyed("signup_links", "email")
TALLY_MIGRATION_ITEMS = Grouped("tally_migration_items", "job_id")
TALLY_MIGRATION_JOBS = Keyed("tally_migration_jobs")
TASKS = Keyed("tasks")
TASKS_ROWS = Rows("tasks")
TAX_COMPUTATION_SNAPSHOTS = Keyed("tax_computation_snapshots")
TAX_DEDUCTION_CLAIMS = Keyed("tax_deduction_claims")
TAX_DISALLOWANCES = Keyed("tax_disallowances")
TDS_CERTIFICATES = Keyed("tds_certificates")
TDS_CHALLANS = Keyed("tds_challans")
TDS_DEDUCTIONS = Keyed("tds_deductions")
TDS_LOWER_DEDUCTION_CERTIFICATES = Keyed("tds_lower_deduction_certificates")
TDS_RETURNS = Keyed("tds_returns")
TEAM_APPRAISALS = Rows("team_appraisals")
TIME_ENTRIES = Keyed("time_entries")
TIME_ENTRIES_ROWS = Rows("time_entries")
USERS = Rows("users")
USER_CAPACITY = Rows("user_capacity")
USER_CLIENT_ASSIGNMENTS = Rows("user_client_assignments")
USER_NOTIFICATION_PREFERENCES = Keyed("user_notification_preferences", "user_id", "event_type")
VENDORS = Rows("vendors")
WORKFLOW_ACTION_LOGS = Rows("workflow_action_logs")
WORKFLOW_APPROVALS = Rows("workflow_approvals")
WORKFLOW_EXECUTIONS = Rows("workflow_executions")
WORKFLOW_FAILURES = Rows("workflow_failures")
WORKFLOW_INSTANCES = Rows("workflow_instances")
WORKFLOW_SCHEDULES = Rows("workflow_schedules")
WORKFLOW_STEPS = Rows("workflow_steps")
WORKFLOW_TEMPLATES = Rows("workflow_templates")
XBRL_PACKAGES = Keyed("xbrl_packages")
YEAR_END_ADJUSTMENTS = Grouped("year_end_adjustments", "engagement_id")
YEAR_END_CHECKLIST_ITEMS = Grouped("year_end_checklist_items", "engagement_id")
YEAR_END_ENGAGEMENTS = Keyed("year_end_engagements")
YEAR_END_EXPORTS = Grouped("year_end_exports", "engagement_id")
YEAR_END_NOTES = Grouped("year_end_notes", "engagement_id")
YEAR_END_REPORTS = Rows("year_end_reports")
USER_BILL_RATES = Column("users", "default_billable_rate_paise")
USER_COST_RATES = Column("users", "cost_rate_paise")
