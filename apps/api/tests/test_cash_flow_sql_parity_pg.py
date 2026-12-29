"""
Migration 277 — the SQL cash flow statement must equal the Python one, exactly.

WHY THIS FILE IS THE POINT OF THE CHANGE
    Moving the AS-3 classification into the database is what makes the statement
    fast: 32,936 rows over the wire became one. It also creates the thing
    CLAUDE.md warns about — two implementations of a rule, which drift.

    They are safe only while something proves they agree. That is this file.
    builders.cash_flow stays as the no-database fallback for mock mode and local
    dev; public.cash_flow_report is what production runs; and every scenario
    below goes through BOTH and is compared key for key. A divergence fails CI
    rather than reaching a CA.

WHY A REAL DATABASE
    The SQL half cannot be exercised any other way. A double can prove the
    function was called; only Postgres can prove what it computes.

WHAT IS COMPARED
    The whole document, not a summary: every section, every line, every total,
    the reconciliation block, and the two reconciles flags. Account ids are
    mapped back from their seeded UUIDs so the two dicts are directly equal.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

API_ROOT = Path(__file__).resolve().parents[1]
RUNNER = API_ROOT / "scripts" / "db" / "apply_migrations.py"
_ADMIN = os.environ.get("HARNESS_PG")

pytestmark = pytest.mark.skipif(
    not _ADMIN or shutil.which("psql") is None or not RUNNER.exists(),
    reason="SQL/Python parity proof requires HARNESS_PG + psql",
)

from domain.reporting import (  # noqa: E402
    Account, JournalEntry, JournalLine, InMemoryLedgerSource, ReportingService,
)

FIRM = "f7000000-0000-0000-0000-000000000001"
CLIENT = "c7000000-0000-0000-0000-000000000001"
START, END = "2026-04-01", "2027-03-31"
PRE = "2026-03-02"          # before the window → affects opening cash only

# The same chart the Python suite uses (tests/test_cash_flow_statement.py), so
# the two files exercise one shape of client and a scenario can be lifted
# between them without re-deriving what an account means.
ACCOUNTS = [
    Account("bank",   "1000", "Bank — HDFC",             "Asset",     "Bank",            system_key="bank"),
    Account("ar",     "1100", "Trade Receivables",       "Asset",     "Receivable",      system_key="ar"),
    Account("gstout", "2200", "GST Output Payable",      "Liability", "Tax",             system_key="gst_output"),
    Account("ap",     "2150", "Trade Payables",          "Liability", "Payable",         system_key="ap"),
    Account("rev",    "4000", "Professional Fees",       "Revenue",   "Professional Fees"),
    Account("exp",    "5000", "Office Rent",             "Expense",   "Operating Expense"),
    Account("fa",     "1500", "Office Equipment",        "Asset",     "Fixed Asset"),
    Account("accdep", "1599", "Accumulated Depreciation", "Asset",    "Fixed Asset"),
    Account("accam",  "1591", "Accumulated Amortisation", "Asset",    "Intangible Fixed Asset"),
    Account("depexp", "5900", "Depreciation Expense",    "Expense",   "Depreciation"),
    Account("gain",   "4900", "Profit on Asset Disposal", "Revenue",  "Other Income"),
    Account("loss",   "5950", "Loss on Asset Disposal",  "Expense",   "Other Expense"),
    Account("loan",   "2500", "Term Loan",               "Liability", "Loan"),
    Account("appmoney", "2550", "Share Application Money", "Liability", "Share Application Money"),
    Account("cap",    "3000", "Partner Capital Account", "Equity",    "Capital"),
    Account("retd",   "3100", "Retained Earnings",       "Equity",    "Retained"),
    Account("inv",    "1200", "Inventory",               "Asset",     "Inventory"),
    Account("obe",    "3050", "Opening Balance Equity",  "Equity",    "Capital"),
    Account("intang", "1506", "Intangible Assets",       "Asset",     "Intangible Asset"),
    Account("cwip",   "1507", "Capital Work-in-Progress", "Asset",    "Capital Work-in-Progress"),
    # What the product really gives a client beside the shared, keyed "Bank Account": a bank ledger of its own, and cash in hand, neither
    # carrying a key (POST-A-784). The GST electronic cash ledger is named for cash and is a tax balance.
    Account("ownbank", "1102", "Demo Co-operative Bank — 4821", "Asset", "Bank"),
    Account("cash",    "1001", "Cash in Hand",            "Asset",     "Cash"),
    Account("gstcash", "1310", "Electronic Cash Ledger",  "Asset",     "Tax"),
    # What AS 3 sorts by what it is and not by the entry it sits in (POST-A-786, POST-A-787).
    Account("gstin",   "1300", "GST Input Credit",        "Asset",     "Tax",             system_key="gst_input"),
    Account("tdspay",  "2300", "TDS Payable",             "Liability", "Tax",             system_key="tds_payable"),
    Account("tdsrec",  "1320", "TDS Receivable",          "Asset",     "Tax",             system_key="tds_receivable"),
    Account("interest", "5600", "Interest on Unsecured Loans", "Expense", "Finance Costs"),
    Account("taxint",  "5610", "Interest on late GST",    "Expense",   "Finance Costs"),
    Account("charges", "5620", "Bank Charges",            "Expense",   "Finance Costs"),
    Account("intowed", "2560", "Interest Payable",        "Liability", "Current Liabilities"),
    Account("intinc",  "4100", "Interest Income",         "Revenue",   "Other Income"),
    Account("divinc",  "4110", "Dividend Received",       "Revenue",   "Other Income"),
    Account("intdue",  "1330", "Interest accrued on fixed deposits", "Asset", "Current Assets"),
    Account("fxgain",  "4200", "Exchange Gain",           "Revenue",   "Other Income"),
    Account("advtax",  "1340", "Advance Income Tax",      "Asset",     "Current Assets"),
    Account("purch",   "5100", "Purchases",               "Expense",   "Purchases"),
    Account("plant",   "1510", "Plant & Machinery",       "Asset",     "Fixed Asset"),
]

# Stable UUID per short id, so a failure names the same account every run.
AID = {a.id: str(uuid.uuid5(uuid.NAMESPACE_DNS, f"cfparity.{a.id}")) for a in ACCOUNTS}
BY_UUID = {v: k for k, v in AID.items()}


def je(jid, lines, date="2026-06-01", entry_type="Journal", source_type=None):
    return JournalEntry(id=jid, entry_date=date, client_id=CLIENT, firm_id=FIRM,
                        entry_type=entry_type, lines=tuple(JournalLine(*l) for l in lines), source_type=source_type)


# ── Scenarios ────────────────────────────────────────────────────────────────
# Deliberately the same ground the Python suite covers, because those are the
# behaviours already agreed to be correct. Parity on a scenario nobody has
# reasoned about proves only that two functions are wrong together.

OPENING = je("ob", [("bank", 1000000, 0), ("cap", 0, 1000000)], PRE)

SCENARIOS: list[tuple[str, list]] = [
    ("empty ledger", []),
    ("credit sale only", [je("s1", [("ar", 10000, 0), ("rev", 0, 10000)])]),
    ("cash sale", [je("s2", [("bank", 10000, 0), ("rev", 0, 10000)])]),
    ("the client's own bank ledger and cash in hand, beside the keyed one", [
        je("b0", [("ownbank", 700000, 0), ("cap", 0, 700000)], PRE),
        je("b1", [("ownbank", 118000, 0), ("rev", 0, 118000)]),
        je("b2", [("cash", 20000, 0), ("ownbank", 0, 20000)]),
        je("b3", [("exp", 5000, 0), ("cash", 0, 5000)]),
        je("b4", [("gstcash", 9000, 0), ("ownbank", 0, 9000)]),
    ]),
    ("receipt against a receivable", [
        je("s3", [("ar", 10000, 0), ("rev", 0, 10000)]),
        je("s4", [("bank", 10000, 0), ("ar", 0, 10000)], "2026-07-01"),
    ]),
    ("depreciation excluded and added back", [
        je("s5", [("bank", 50000, 0), ("rev", 0, 50000)]),
        je("d1", [("depexp", 8000, 0), ("accdep", 0, 8000)], "2027-03-31"),
    ]),
    ("amortisation credited to its own ledger — excluded and added back (POST-A-345)", [
        je("s5a", [("bank", 50000, 0), ("rev", 0, 50000)]),
        je("d1a", [("depexp", 8000, 0), ("accam", 0, 8000)], "2027-03-31"),
    ]),
    ("accumulated amortisation moved between the two ledgers — no cash, no profit (POST-A-345)", [
        je("d1b", [("depexp", 8000, 0), ("accdep", 0, 8000)], "2026-09-30"),
        je("r1b", [("accdep", 8000, 0), ("accam", 0, 8000)], "2026-10-01"),
    ]),
    ("asset purchase — investing outflow", [
        je("a1", [("fa", 60000, 0), ("bank", 0, 60000)]),
    ]),
    ("asset disposal at a gain — full proceeds to investing", [
        je("a2", [("bank", 70000, 0), ("fa", 0, 50000), ("gain", 0, 20000)]),
    ]),
    ("an intangible bought, then sold at a gain — investing (POST-A-348)", [
        je("i1", [("intang", 80000, 0), ("bank", 0, 80000)]),
        je("i2", [("bank", 70000, 0), ("accdep", 20000, 0), ("intang", 0, 80000), ("gain", 0, 10000)], "2026-12-01"),
    ]),
    ("an asset under construction paid for — investing (POST-A-348)", [
        je("w1", [("cwip", 45000, 0), ("bank", 0, 45000)]),
    ]),
    ("asset disposal at a loss", [
        je("a3", [("bank", 30000, 0), ("loss", 20000, 0), ("fa", 0, 50000)]),
    ]),
    ("loan proceeds — financing inflow", [
        je("l1", [("bank", 200000, 0), ("loan", 0, 200000)]),
        je("l1a", [("bank", 90000, 0), ("appmoney", 0, 90000)]),       # money for shares not issued yet, held as a liability
    ]),
    ("loan repayment — financing outflow", [
        je("l2", [("loan", 50000, 0), ("bank", 0, 50000)]),
    ]),
    ("capital introduced in cash", [
        je("c1", [("bank", 100000, 0), ("cap", 0, 100000)]),
    ]),
    ("drawings", [je("c2", [("cap", 25000, 0), ("bank", 0, 25000)])]),
    ("GST movements are operating", [
        je("g1", [("ar", 11800, 0), ("rev", 0, 10000), ("gstout", 0, 1800)]),
        je("g2", [("bank", 11800, 0), ("ar", 0, 11800)], "2026-08-01"),
    ]),
    ("year-end close is excluded", [
        je("y1", [("ar", 10000, 0), ("rev", 0, 10000)]),
        je("y2", [("rev", 10000, 0), ("retd", 0, 10000)], "2027-03-31"),
    ]),
    ("opening balances — migration 276's case", [
        je("ob1", [("obe", 103000, 0), ("inv", 0, 99000), ("ap", 0, 4000)], "2026-04-01"),
        je("ob2", [("inv", 99000, 0), ("obe", 0, 99000)], "2026-04-01"),
        je("ob3", [("ar", 10000, 0), ("rev", 0, 10000)]),
    ]),
    ("opening cash carried in from before the window", [
        OPENING,
        je("s6", [("bank", 5000, 0), ("rev", 0, 5000)]),
    ]),
    ("attribution tie — two legs of equal magnitude", [
        # The one behaviour that had no defined answer before 277: both non-bank
        # legs are investing and the same size, so which account the proceeds are
        # shown against came down to row order. Both sides now break on
        # account_id, and this scenario is what proves they break the same way.
        je("t1", [("bank", 100000, 0), ("fa", 0, 50000), ("accdep", 0, 50000)]),
    ]),
    ("opening entry with a cash leg and a non-cash leg — apex-accounting-reports-03", [
        # Dr Bank 1,00,000 / Dr Trade Payables 40,54,000 / Cr Opening Balance
        # Equity 41,54,000, dated exactly on the window's own start date — the
        # Apex Trading Solutions shape. Before the fix its whole cash went to
        # FINANCING (any equity leg wins the entry's activity) while the Trade
        # Payables leg fed working_capital in the indirect reconciliation, so
        # op_reconciles came back false by exactly ₹40,54,000. A plain credit
        # sale is included so the scenario is not all-zero besides the
        # opening entry.
        je("obcash", [("bank", 100000, 0), ("ap", 4054000, 0), ("obe", 0, 4154000)],
           START, entry_type="Opening"),
        je("s7", [("ar", 10000, 0), ("rev", 0, 10000)]),
    ]),
    ("combined ledger", [
        OPENING,
        je("m1", [("ar", 118000, 0), ("rev", 0, 100000), ("gstout", 0, 18000)]),
        je("m2", [("bank", 118000, 0), ("ar", 0, 118000)], "2026-07-15"),
        je("m3", [("exp", 20000, 0), ("bank", 0, 20000)], "2026-08-01"),
        je("m4", [("fa", 60000, 0), ("bank", 0, 60000)], "2026-09-01"),
        je("m5", [("bank", 200000, 0), ("loan", 0, 200000)], "2026-10-01"),
        je("m6", [("loan", 50000, 0), ("bank", 0, 50000)], "2026-11-01"),
        je("m7", [("depexp", 8000, 0), ("accdep", 0, 8000)], "2027-03-31"),
        je("m8", [("rev", 100000, 0), ("retd", 0, 100000)], "2027-03-31"),
    ]),
]


# ── Entries whose cash belongs to more than one activity ─────────────────────
SCENARIOS += [
    ("a machine paid for at once with GST, and one part owed", [
        je("g10", [("plant", 100000, 0), ("gstin", 18000, 0), ("bank", 0, 118000)]),
        je("g11", [("plant", 90000, 0), ("bank", 0, 40000), ("ap", 0, 50000)]),
    ]),
    ("a machine sold with GST, the buyer paying it", [
        je("g12", [("bank", 118000, 0), ("accdep", 40000, 0), ("fa", 0, 120000), ("gain", 0, 20000), ("gstout", 0, 18000)]),
    ]),
    ("a machine bought partly on a lender's money", [je("g13", [("plant", 100000, 0), ("loan", 0, 80000), ("bank", 0, 20000)])]),
    ("interest paid: alone, with tax withheld, with an instalment, and with a bank's charge", [
        je("n1", [("interest", 5000, 0), ("bank", 0, 5000)]),
        je("n2", [("interest", 10000, 0), ("tdspay", 0, 1000), ("bank", 0, 9000)]),
        je("n3", [("loan", 50000, 0), ("interest", 6000, 0), ("tdspay", 0, 600), ("bank", 0, 55400)]),
        je("n4", [("interest", 3000, 0), ("charges", 118, 0), ("bank", 0, 3118)]),
        je("n5", [("taxint", 700, 0), ("bank", 0, 700)]),
    ]),
    ("interest added to the loan, then the loan repaid", [
        je("n6", [("interest", 16570, 0), ("loan", 0, 14913), ("tdspay", 0, 1657)]),
        je("n7", [("loan", 14913, 0), ("bank", 0, 14913)], "2026-12-01"),
        je("n8", [("interest", 900, 0), ("intowed", 0, 900)]),
        je("n9", [("intowed", 900, 0), ("bank", 0, 900)], "2026-12-02"),
    ]),
    ("interest and dividends received, the bank withholding tax", [
        je("r1", [("bank", 9000, 0), ("tdsrec", 1000, 0), ("intinc", 0, 10000)]),
        je("r2", [("bank", 2500, 0), ("divinc", 0, 2500)]),
        je("r3", [("intdue", 4000, 0), ("intinc", 0, 4000)]),
        je("r4", [("bank", 4000, 0), ("intdue", 0, 4000)], "2026-12-01"),
        je("r5", [("bank", 11900, 0), ("ar", 0, 11800), ("intinc", 0, 100)]),
    ]),
    ("fixed assets revalued and written down, part through the reserve and part through profit", [
        je("v1", [("fa", 500000, 0), ("retd", 0, 500000)], source_type="asset_valuation"),
        je("v2", [("retd", 500000, 0), ("loss", 80000, 0), ("fa", 0, 580000)], "2026-09-30", source_type="asset_valuation"),
        je("v3", [("loss", 30000, 0), ("accdep", 0, 30000)], "2026-10-31", source_type="asset_valuation"),
        je("v4", [("rev", 9000, 0), ("retd", 0, 9000)], "2027-03-31"),
        je("v5", [("bank", 9000, 0), ("rev", 0, 9000)]),
    ]),
    ("income tax paid, and refunded", [
        je("t10", [("advtax", 45000, 0), ("bank", 0, 45000)]),
        je("t11", [("bank", 5200, 0), ("advtax", 0, 5000), ("rev", 0, 200)], "2026-11-01"),
    ]),
]


def _psql(dsn: str, sql: str, tuples: bool = False) -> subprocess.CompletedProcess:
    args = ["psql", dsn, "-v", "ON_ERROR_STOP=1", "-X", "-q"]
    if tuples:
        args += ["-tA"]
    return subprocess.run(args + ["-c", sql], capture_output=True, text=True)


def _q(v) -> str:
    return "NULL" if v is None else "'" + str(v).replace("'", "''") + "'"


def _seed_sql(entries: list) -> str:
    out = [f"""
INSERT INTO firms (id, name, email) VALUES ('{FIRM}', 'Parity', 'p@parity.in');
INSERT INTO clients (id, firm_id, client_name, entity_type)
  VALUES ('{CLIENT}', '{FIRM}', 'Parity Co', 'Proprietorship');
"""]
    for a in ACCOUNTS:
        out.append(
            "INSERT INTO chart_of_accounts "
            "(id, firm_id, client_id, account_code, account_name, account_type, "
            " account_subtype, system_account_key) VALUES ("
            f"'{AID[a.id]}', '{FIRM}', '{CLIENT}', {_q(a.code)}, {_q(a.name)}, "
            f"{_q(a.type)}, {_q(a.subtype)}, {_q(a.system_key)});"
        )
    for i, e in enumerate(entries):
        eid = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"cfparity.entry.{e.id}"))
        out.append(
            "INSERT INTO journal_entries "
            "(id, firm_id, client_id, entry_date, reference_no, narration, entry_type, "
            " is_posted, status, source_type) VALUES ("
            f"'{eid}', '{FIRM}', '{CLIENT}', '{e.entry_date}', 'REF-{i}', 'n', {_q(e.entry_type)}, "
            f"true, 'posted', {_q(e.source_type)});"
        )
        for ln in e.lines:
            out.append(
                "INSERT INTO journal_lines (journal_entry_id, account_id, debit_paise, credit_paise) "
                f"VALUES ('{eid}', '{AID[ln.account_id]}', {ln.debit_paise}, {ln.credit_paise});"
            )
    return "\n".join(out)


def _normalise(doc: dict) -> dict:
    """Map seeded UUIDs back to the short ids the Python side uses, so the two
    documents are directly comparable. Everything else is left untouched — the
    point is to compare the numbers, not to massage them into agreeing."""
    out = json.loads(json.dumps(doc))
    for sec in ("operating", "investing", "financing"):
        for line in out[sec]["lines"]:
            line["account_id"] = BY_UUID.get(line["account_id"], line["account_id"])
    return out


@pytest.fixture()
def db(pg_template):
    admin = _ADMIN.strip()
    name = f"cfpar_{uuid.uuid4().hex[:12]}"
    admin_dsn = f"{admin} dbname=postgres"
    if _psql(admin_dsn, f'CREATE DATABASE "{name}" TEMPLATE "{pg_template.name}";').returncode != 0:
        pytest.skip("could not clone the migrated template")
    dsn = f"{admin} dbname={name}"
    try:
        yield dsn
    finally:
        _psql(admin_dsn, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')


def _sql_report(dsn: str, start: str = START, end: str = END) -> dict:
    r = _psql(dsn, f"""
        SELECT public.cash_flow_report(
            '{FIRM}'::uuid, '{CLIENT}'::uuid, '{start}'::date, '{end}'::date);
    """, tuples=True)
    assert r.returncode == 0, f"cash_flow_report failed: {r.stderr}"
    return json.loads(r.stdout.strip())


def _python_report(entries: list, start: str = START, end: str = END) -> dict:
    svc = ReportingService(InMemoryLedgerSource(accounts=ACCOUNTS, entries=list(entries)))
    return svc.cash_flow_statement(FIRM, CLIENT, start, end)


# ── The parity proof ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("name,entries", SCENARIOS, ids=[s[0] for s in SCENARIOS])
def test_sql_matches_python(db, name, entries):
    seed = _psql(db, _seed_sql(entries))
    assert seed.returncode == 0, f"seed failed: {seed.stderr}"

    sql = _normalise(_sql_report(db))
    py = _python_report(entries)

    assert sql == py, (
        f"SQL and Python disagree on '{name}'.\n"
        f"  SQL:    {json.dumps(sql, indent=2, sort_keys=True)}\n"
        f"  Python: {json.dumps(py, indent=2, sort_keys=True)}"
    )


def test_the_comparison_can_actually_fail(db):
    """Vacuity guard. Every assertion above compares two documents; if either
    side silently returned the same empty shape for every scenario, they would
    agree forever and prove nothing. Two DIFFERENT scenarios must differ."""
    assert _psql(db, _seed_sql(dict(SCENARIOS)["asset purchase — investing outflow"])).returncode == 0
    a = _sql_report(db)
    b = _python_report(dict(SCENARIOS)["loan proceeds — financing inflow"])
    assert a != b, "two unrelated scenarios produced identical statements"


# ── Sub-annual windows, which is where the quarterly columns live ────────────

@pytest.mark.parametrize("start,end", [
    ("2026-04-01", "2026-06-30"),
    ("2026-07-01", "2026-09-30"),
    ("2026-10-01", "2026-12-31"),
    ("2027-01-01", "2027-03-31"),
])
def test_sql_matches_python_per_quarter(db, start, end):
    """The window boundary is where an off-by-one would hide: opening cash is
    everything strictly BEFORE the start, closing everything up to and including
    the end, and the body is the entries between them."""
    entries = dict(SCENARIOS)["combined ledger"]
    assert _psql(db, _seed_sql(entries)).returncode == 0
    assert _normalise(_sql_report(db, start, end)) == _python_report(entries, start, end)


def test_opening_cash_excludes_the_first_day_itself(db):
    """`entry_date < p_start`, not <=. An entry dated exactly on the start date
    belongs to the period, not to its opening balance — the classic off-by-one,
    and one that would still reconcile, just against the wrong opening figure."""
    entries = [je("edge", [("bank", 12345, 0), ("cap", 0, 12345)], "2026-04-01")]
    assert _psql(db, _seed_sql(entries)).returncode == 0
    doc = _sql_report(db, "2026-04-01", "2027-03-31")
    assert doc["opening_cash_paise"] == 0, "an entry ON the start date leaked into opening cash"
    assert doc["closing_cash_paise"] == 12345
    assert _normalise(doc) == _python_report(entries)


def test_a_cash_bearing_opening_entry_still_reconciles(db):
    """apex-accounting-reports-03, the confirmed production defect.

    An Opening entry (entry_type = 'Opening') carrying BOTH a bank leg and a
    non-cash leg — Dr Bank / Dr Trade Payables / Cr Opening Balance Equity,
    dated on the window's own start date, exactly Apex Trading Solutions'
    FY2026-27 shape. The old guard in `recon` only skipped a non-cash entry
    that touched equity (`e.cash = 0 AND e.has_equity`, migration 276); this
    entry's cash is never zero, so it fell through as an ordinary
    operating-period entry: `_activity_of_entry` sends its WHOLE cash to
    financing the moment any leg touches equity, while its Trade Payables leg
    is an ordinary operating liability and fed working_capital in the indirect
    reconciliation — a movement the actual cash sections never saw. The
    reconciliation was short by exactly the Trade Payables amount and
    `operating_reconciliation.ties_out` (and therefore `reconciles`) came back
    false.

    The fix treats the whole entry as a POSITION rather than a FLOW: excluded
    from every section and the reconciliation, its bank legs folded into
    opening cash instead."""
    entries = [
        je("obcash", [("bank", 100000, 0), ("ap", 4054000, 0), ("obe", 0, 4154000)],
           START, entry_type="Opening"),
        je("s7", [("ar", 10000, 0), ("rev", 0, 10000)]),
    ]
    assert _psql(db, _seed_sql(entries)).returncode == 0
    doc = _sql_report(db)

    assert doc["operating_reconciliation"]["ties_out"] is True, (
        "the operating reconciliation must tie out with a cash-bearing "
        "Opening entry present"
    )
    assert doc["reconciles"] is True
    assert doc["opening_cash_paise"] == 100000, (
        "the Opening entry's bank legs belong in opening cash, not left to "
        "reconcile (or fail to) as a period flow"
    )
    assert doc["financing"]["total_paise"] == 0, (
        "an Opening entry must not be attributed to financing merely because "
        "one of its legs touches equity"
    )
    assert doc["operating"]["total_paise"] == 0
    assert doc["investing"]["total_paise"] == 0
    assert _normalise(doc) == _python_report(entries)


# ── What the ledger's own entries cannot say (migration 881, POST-A-786) ─────

VENDOR = "d7000000-0000-0000-0000-000000000001"


def _uid(what: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"cfparity.{what}"))


def _entry_id(jid: str) -> str:
    return _uid(f"entry.{jid}")


# Three bills. b1 is wholly a machine, recorded from the bill; b2 is one third a machine, its cost charged straight to the asset ledger on
# the bill itself; b3 is a quarter's work on a building site; b4 is goods and nothing else.
CREDIT_PURCHASES = [
    je("b1", [("purch", 100000, 0), ("gstin", 18000, 0), ("ap", 0, 118000)]),
    je("b1cap", [("plant", 100000, 0), ("purch", 0, 100000)]),
    je("b2", [("plant", 30000, 0), ("purch", 60001, 0), ("gstin", 16200, 0), ("tdspay", 0, 900), ("ap", 0, 105301)]),
    je("b3", [("purch", 50000, 0), ("ap", 0, 50000)]),
    je("b3cap", [("cwip", 50000, 0), ("purch", 0, 50000)]),
    je("b4", [("purch", 7000, 0), ("ap", 0, 7000)]),
    je("p1", [("ap", 118000, 0), ("bank", 0, 118000)], "2026-07-01"),                      # b1, named on the payment
    je("p2", [("ap", 60000, 0), ("tdspay", 0, 1000), ("bank", 0, 59000)], "2026-08-01"),    # b2 in part, b4 whole, the rest on account
    je("p3", [("ap", 50000, 0), ("bank", 0, 50000)], "2026-09-01"),                        # b3, a cheque later cancelled
    je("p3x", [("bank", 50000, 0), ("ap", 0, 50000)], "2026-09-10"),
    je("p4", [("ap", 20000, 0), ("bank", 0, 20000)], "2027-04-15"),                        # after the year
    je("dep", [("depexp", 4000, 0), ("accdep", 0, 4000)], "2027-03-31"),
    je("fx1", [("ownbank", 1500, 0), ("fxgain", 0, 1500)], "2027-03-31"),                   # a dollar account restated at the year's rate
    je("fx2", [("ar", 700, 0), ("fxgain", 0, 700)], "2027-03-31"),
]
BILLS = {"b1": 118000, "b2": 106201, "b3": 50000, "b4": 7000}


def _facts():
    from domain.reporting.cash_flow import CapitalPayment, CashFlowFacts
    return CashFlowFacts(
        capital_cost={"b1": {"plant": 100000}, "b2": {"plant": 30000}, "b3": {"cwip": 50000}},
        bill_price={k: BILLS[k] for k in ("b1", "b2", "b3")},
        payments=(CapitalPayment("p1", 1, (("b1", 1),)), CapitalPayment("p2", 60000, (("b2", 40000), ("b4", 7000)))),
        revaluations=frozenset({"fx1"}))


def _documents_sql() -> str:
    def row(table: str, **values) -> str:
        return (f"INSERT INTO {table} (firm_id, client_id, {', '.join(values)}) VALUES ('{FIRM}', '{CLIENT}', "
                + ", ".join("NULL" if v is None else f"'{v}'" for v in values.values()) + ");")
    out = ["SET session_replication_role = replica;", row("vendors", id=VENDOR, name="Machine maker")]
    for bill, total in BILLS.items():
        out.append(row("purchase_bills", id=_uid(bill), vendor_id=VENDOR, bill_no=bill, bill_date="2026-06-01", total_paise=total,
                       net_payable_paise=total, status="received", journal_entry_id=_entry_id(bill)))
    for pid, bill, amount, tds, reversed_ in (("p1", "b1", 118000, 0, False), ("p2", None, 60000, 1000, False),
                                              ("p3", "b3", 50000, 0, True), ("p4", "b2", 20000, 0, False)):
        out.append(row("purchase_payments", id=_uid(pid), vendor_id=VENDOR, payment_no=pid, payment_date="2026-07-01", amount_paise=amount,
                       tds_paise=tds, tds_base_paise=tds * 10, tds_section="194J" if tds else None, tds_rate_bps=1000 if tds else 0,
                       purchase_bill_id=_uid(bill) if bill else None, journal_entry_id=_entry_id(pid), is_reversed=reversed_))
    for pid, bill, paise, voided in (("p2", "b2", 40000, False), ("p2", "b4", 7000, False), ("p2", "b1", 9000, True)):
        out.append("INSERT INTO purchase_payment_allocations (purchase_payment_id, purchase_bill_id, allocated_paise, is_voided) "
                   f"VALUES ('{_uid(pid)}', '{_uid(bill)}', {paise}, {str(voided).lower()});")
    out.append(row("fixed_assets", asset_name="Cutter", asset_category="Plant & Machinery", purchase_date="2026-06-01",
                   purchase_cost_paise=100000, acquisition_mode="from_bill", purchase_bill_id=_uid("b1"), journal_entry_id=_entry_id("b1cap")))
    out.append(row("fixed_assets", asset_name="A press deleted since", asset_category="Plant & Machinery", purchase_date="2026-06-01",
                   purchase_cost_paise=7000, acquisition_mode="from_bill", purchase_bill_id=_uid("b4"), journal_entry_id=_entry_id("b1cap"),
                   deleted_at="2026-07-01"))
    out.append(row("capital_work_in_progress", id=_uid("site"), project_name="Shed", started_on="2026-05-01"))
    out.append(row("cwip_additions", cwip_id=_uid("site"), incurred_on="2026-06-01", description="Civil work", amount_paise=50000,
                   acquisition_mode="from_bill", purchase_bill_id=_uid("b3"), journal_entry_id=_entry_id("b3cap")))
    for kind, entry in (("bank", "fx1"), ("receivable", "fx2")):
        out.append(row("fx_revaluations", period_end="2027-03-31", currency="USD", item_type=kind, closing_rate=84,
                       target_adjustment_paise=1500, delta_paise=1500, journal_entry_id=_entry_id(entry)))
    return "\n".join(out)


def _seed_credit_purchases(db) -> None:
    for sql in (_seed_sql(CREDIT_PURCHASES), _documents_sql()):
        r = _psql(db, sql)
        assert r.returncode == 0, r.stderr


def _python_with(facts, start: str = START, end: str = END) -> dict:
    svc = ReportingService(InMemoryLedgerSource(accounts=ACCOUNTS, entries=list(CREDIT_PURCHASES), facts=facts))
    return svc.cash_flow_statement(FIRM, CLIENT, start, end)


def test_paying_for_a_machine_bought_on_credit_is_investing(db):
    """AS 3 paragraph 15(a). Every figure worked by hand: b1 paid whole is its 1,00,000 of machine and not its GST; of p2's 59,000, forty
    sixtieths went to b2, and 30,000 of b2's 1,06,201 was a machine; the cancelled cheque bought nothing, either way."""
    _seed_credit_purchases(db)
    doc = _normalise(_sql_report(db))
    machine = 100000 * 118000 // 118000 + (59000 * 40000 * 30000) // (60000 * 106201)
    assert machine == 111111
    assert {ln["account_id"]: ln["amount_paise"] for ln in doc["investing"]["lines"]} == {"plant": -machine}
    assert doc["operating"]["total_paise"] == -(118000 + 59000) + machine
    assert doc["exchange_effect_paise"] == 1500
    assert doc["net_change_paise"] == -(118000 + 59000) + 1500 == doc["closing_cash_paise"]
    assert doc["reconciles"] is True, doc["operating_reconciliation"]
    assert doc == _python_with(_facts())


@pytest.mark.parametrize("start,end", [("2026-06-01", "2026-06-30"), ("2026-07-01", "2026-07-31"), ("2026-08-01", "2026-09-05"),
                                       ("2027-04-01", "2027-04-30")])
def test_the_month_a_bill_was_booked_and_the_month_it_was_paid_each_reconcile(db, start, end):
    """The asset is in June's ledger and the cash is in July's, so each month alone is where the old statement was out."""
    from dataclasses import replace

    from domain.reporting.cash_flow import CapitalPayment
    _seed_credit_purchases(db)
    doc = _normalise(_sql_report(db, start, end))
    facts = _facts()
    assert doc == _python_with(replace(facts, payments=facts.payments + (CapitalPayment("p4", 1, (("b2", 1),)),)), start, end)
    assert doc["reconciles"] is True, doc["operating_reconciliation"]


def test_the_fallback_reads_the_same_facts_the_function_reads(db):
    """`SupabaseLedgerSource.cash_flow_facts` over the same rows, so the Python statement is right when it is the one served."""
    from dataclasses import replace

    from domain.reporting import SupabaseLedgerSource
    from domain.reporting.cash_flow import CapitalPayment
    from tests._signed_in_postgrest import SignedInDb
    _seed_credit_purchases(db)
    accounts = {AID[a.id]: replace(a, id=AID[a.id]) for a in ACCOUNTS}
    got = SupabaseLedgerSource(SignedInDb(db, role="service_role")).cash_flow_facts(FIRM, CLIENT, accounts, frozenset({AID["bank"]}))
    want = _facts()
    assert got.capital_cost == {_uid(b): {AID[a]: p for a, p in cost.items()} for b, cost in want.capital_cost.items()}
    assert got.bill_price == {_uid(b): p for b, p in want.bill_price.items()}
    assert got.revaluations == {_entry_id("fx1")}
    paid = want.payments + (CapitalPayment("p4", 1, (("b2", 1),)),)
    assert {p.entry_id: (p.whole_paise, dict(p.bills)) for p in got.payments} == {
        _entry_id(p.entry_id): (p.whole_paise, {_uid(b): n for b, n in p.bills}) for p in paid}


# Ledgers as firms name them, and the section a payment into each belongs to (AS 3 paragraphs 15, 17, 30 to 32 and 34).
LEDGERS_BY_NAME = [
    ("Interest on Term Loan", "Expense", "Indirect Expenses", "financing"), ("Loan Processing Fee", "Expense", "Finance Costs", "financing"),
    ("Borrowing costs written off", "Expense", "Borrowing Cost", "financing"), ("Bank Charges", "Expense", "Finance Costs", "operating"),
    ("Interest on TDS", "Expense", "Finance Costs", "operating"), ("Interest on Income-tax", "Expense", "Finance Costs", "operating"),
    ("Interest on process machinery loan", "Expense", "Other Expenses", "financing"), ("Pinterest advertising", "Expense", "Marketing", "operating"),
    ("Interest accrued but not due", "Liability", "Other Current Liabilities", "financing"), ("Unpaid Dividends", "Liability", "Current Liabilities", "financing"),
    ("GST Interest Payable", "Liability", "Duties & Taxes", "operating"), ("Interest Receivable", "Asset", "Current Assets", "investing"),
    ("DIVIDEND INCOME", "Revenue", "Other Income", "investing"), ("Interest Received on FD", "Revenue", "Indirect Income", "investing"),
    ("Interest on Income Tax Refund", "Revenue", "Other Income", "operating"), ("Sales", "Revenue", "Sales", "operating"),
    ("Provision for Tax", "Liability", "Current Liabilities", "operating"), ("Self-assessment Tax", "Asset", "Current Assets", "operating"),
    ("Deferred Tax Liability", "Liability", "Non-current Liabilities", "financing"),
]


def test_a_ledger_is_sorted_by_its_name_the_same_way_on_both_sides(db, monkeypatch):
    accounts = [Account("bank", "1000", "Bank", "Asset", "Bank", system_key="bank")] + [
        Account(f"n{i:02}", f"9{i:03}", name, kind, subtype) for i, (name, kind, subtype, _) in enumerate(LEDGERS_BY_NAME)]
    ids = {a.id: _uid(a.id) for a in accounts}
    me = sys.modules[__name__]
    for name, value in (("ACCOUNTS", accounts), ("AID", ids), ("BY_UUID", {v: k for k, v in ids.items()})):
        monkeypatch.setattr(me, name, value)
    entries = [je(f"e{i}", [(f"n{i:02}", 100 + i, 0), ("bank", 0, 100 + i)]) for i in range(len(LEDGERS_BY_NAME))]
    assert _psql(db, _seed_sql(entries)).returncode == 0
    doc = _normalise(_sql_report(db))
    assert doc == _python_report(entries)
    shown = {ln["account_id"]: sec for sec in ("investing", "financing") for ln in doc[sec]["lines"]}
    assert {n: shown.get(f"n{i:02}", "operating") for i, (n, *_) in enumerate(LEDGERS_BY_NAME)} == {n: s for n, _, _, s in LEDGERS_BY_NAME}
    # Paragraph 34: the two payments of income tax itself, not the interest on it and not the deferred tax.
    tax = [100 + i for i, (n, *_) in enumerate(LEDGERS_BY_NAME) if n in ("Provision for Tax", "Self-assessment Tax", "Interest on Income-tax", "Interest on Income Tax Refund")]
    assert doc["income_tax_paid_paise"] == -sum(tax)


# ── Scope ────────────────────────────────────────────────────────────────────

def test_another_firms_client_returns_an_empty_statement(db):
    assert _psql(db, _seed_sql(SCENARIOS[1][1])).returncode == 0
    r = _psql(db, f"""
        SELECT public.cash_flow_report(
            'f7000000-0000-0000-0000-0000000000ff'::uuid, '{CLIENT}'::uuid,
            '{START}'::date, '{END}'::date);""", tuples=True)
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout.strip())
    assert doc["operating"]["total_paise"] == 0
    assert doc["operating_reconciliation"]["net_profit_paise"] == 0


def test_anon_cannot_execute_it(db):
    r = _psql(db, """
        SELECT has_function_privilege('anon',
            'public.cash_flow_report(uuid,uuid,date,date)', 'EXECUTE');""", tuples=True)
    assert r.stdout.strip() == "f", "anon must not be able to read the ledger"


def test_it_is_security_definer(db):
    """It was INVOKER in 277, and that is what made it fail in production.

    journal_lines' policy is `journal_entry_id IN (SELECT je.id FROM
    journal_entries WHERE firm_id = get_my_firm_id())`, and journal_entries
    carries three more policies calling get_my_firm_id(), can_access_client(),
    get_my_role() and my_internal_client_id(). Under INVOKER the planner cannot
    hoist that out of the aggregate, so a set-based query becomes a per-row
    cascade of function calls and dies on the statement timeout — the report was
    SLOWER than the Python it replaced. Migration 279 restates those checks once,
    in the body."""
    r = _psql(db, """
        SELECT p.prosecdef FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname='public' AND p.proname='cash_flow_report';""", tuples=True)
    assert r.stdout.strip() == "t", "cash_flow_report must be SECURITY DEFINER (migration 279)"


# ── As a real caller ─────────────────────────────────────────────────────────
# Everything above runs as the superuser, where RLS does not exist. That is what
# let 277 ship: the statement was proved correct and never once executed the way
# production executes it. These do.

AUTH = "a7000000-0000-0000-0000-000000000001"
USER = "b7000000-0000-0000-0000-000000000001"
OTHER_FIRM = "f7000000-0000-0000-0000-0000000000ff"


def _as_authenticated(dsn: str, sql: str, auth_uid: str = AUTH) -> subprocess.CompletedProcess:
    return _psql(dsn, f"""
        SET request.jwt.claims = '{{"sub": "{auth_uid}"}}';
        SET ROLE authenticated;
        {sql}""", tuples=True)


def _seed_caller(dsn: str) -> None:
    r = _psql(dsn, f"""
        INSERT INTO auth.users (id) VALUES ('{AUTH}') ON CONFLICT DO NOTHING;
        INSERT INTO users (id, firm_id, full_name, email, role, auth_user_id)
          VALUES ('{USER}','{FIRM}','P','p@parity.in','Partner','{AUTH}');
        INSERT INTO firms (id,name,email) VALUES ('{OTHER_FIRM}','Other','o@t.in');""")
    assert r.returncode == 0, r.stderr


def test_a_real_caller_gets_the_statement(db):
    """The regression in one line: as `authenticated`, over a ledger, it must
    RETURN rather than be cancelled."""
    assert _psql(db, _seed_sql(dict(SCENARIOS)["combined ledger"])).returncode == 0
    _seed_caller(db)
    r = _as_authenticated(db, f"""
        SELECT public.cash_flow_report('{FIRM}'::uuid, '{CLIENT}'::uuid,
                                       '{START}'::date, '{END}'::date) IS NOT NULL;""")
    assert r.returncode == 0, f"the function failed for an authenticated caller: {r.stderr}"
    assert r.stdout.strip().endswith("t")


def test_a_real_caller_gets_the_same_numbers_as_the_superuser(db):
    """SECURITY DEFINER must not change WHAT is computed — only who may ask."""
    assert _psql(db, _seed_sql(dict(SCENARIOS)["combined ledger"])).returncode == 0
    _seed_caller(db)
    r = _as_authenticated(db, f"""
        SELECT public.cash_flow_report('{FIRM}'::uuid, '{CLIENT}'::uuid,
                                       '{START}'::date, '{END}'::date)::text;""")
    assert r.returncode == 0, r.stderr
    body = r.stdout.strip().splitlines()[-1]
    assert _normalise(json.loads(body)) == _python_report(dict(SCENARIOS)["combined ledger"])


def test_another_firm_is_refused_not_served(db):
    """The isolation the policies would have enforced, now enforced once per call
    in the body. DEFINER bypasses RLS, so this check IS the tenancy boundary."""
    assert _psql(db, _seed_sql(SCENARIOS[1][1])).returncode == 0
    _seed_caller(db)
    r = _as_authenticated(db, f"""
        SELECT public.cash_flow_report('{OTHER_FIRM}'::uuid, '{CLIENT}'::uuid,
                                       '{START}'::date, '{END}'::date);""")
    assert r.returncode != 0, "a caller read a statement for a firm that is not theirs"
    assert "not the caller" in r.stderr, r.stderr


def test_a_caller_with_no_user_record_is_refused(db):
    """An auth uid with no row in users has no firm, and must not fall through
    to reading everything."""
    assert _psql(db, _seed_sql(SCENARIOS[1][1])).returncode == 0
    _seed_caller(db)
    stranger = "a7000000-0000-0000-0000-0000000000ff"
    assert _psql(db, f"INSERT INTO auth.users (id) VALUES ('{stranger}') ON CONFLICT DO NOTHING;").returncode == 0
    r = _as_authenticated(db, f"""
        SELECT public.cash_flow_report('{FIRM}'::uuid, '{CLIENT}'::uuid,
                                       '{START}'::date, '{END}'::date);""", auth_uid=stranger)
    assert r.returncode != 0
    assert "no user record" in r.stderr, r.stderr


def test_it_survives_a_real_ledger_under_rls(db):
    """The function works for a real caller over a real ledger.

    WHAT THIS DOES AND DOES NOT PROVE — stated because I checked.
    It does NOT reproduce the production timeout: with the fix reverted to
    SECURITY INVOKER this test still passes, because 12,000 lines on CI hardware
    finishes the per-row policy cascade inside any tolerance worth setting. A
    threshold tuned to fail here would be tuned to this runner's speed, and the
    repo already decided against clocks in CI for exactly that reason (see
    apps/web/scripts/report-period-pickers and the reporting-reads ratchet, which
    count rows rather than milliseconds).

    test_it_is_security_definer is the guard that actually bites. What THIS adds
    is the coverage 277 never had at all: the function executed the way
    production executes it — as `authenticated`, with RLS live, over a ledger
    rather than a handful of rows — returning a real statement. Every other
    assertion in this file runs as the superuser, where RLS does not exist, and
    that is precisely how a function that could not complete in production
    passed 27 scenarios.
    """
    # Firm, client and chart first — _seed_caller only adds the user.
    assert _psql(db, _seed_sql([])).returncode == 0
    _seed_caller(db)
    seed = _psql(db, f"""
        INSERT INTO journal_entries
          (id, firm_id, client_id, entry_date, reference_no, narration, entry_type,
           is_posted, status)
        SELECT gen_random_uuid(), '{FIRM}', '{CLIENT}',
               DATE '2026-04-01' + (g % 300), 'BULK-' || g, 'n', 'Journal', true, 'posted'
          FROM generate_series(1, 4000) g;

        INSERT INTO journal_lines (journal_entry_id, account_id, debit_paise, credit_paise)
        SELECT je.id, x.acct, x.dr, x.cr
          FROM (SELECT id FROM journal_entries
                 WHERE client_id = '{CLIENT}' AND reference_no LIKE 'BULK-%') je
         CROSS JOIN LATERAL (VALUES
             ('{AID["ar"]}'::uuid, 11800::bigint, 0::bigint),
             ('{AID["rev"]}'::uuid, 0::bigint, 10000::bigint),
             ('{AID["gstout"]}'::uuid, 0::bigint, 1800::bigint)
         ) AS x(acct, dr, cr);""")
    assert seed.returncode == 0, f"bulk seed failed: {seed.stderr}"

    count = _psql(db, f"""
        SELECT count(*) FROM journal_lines jl JOIN journal_entries je ON je.id = jl.journal_entry_id
         WHERE je.client_id = '{CLIENT}';""", tuples=True).stdout.strip()
    assert int(count) >= 12000, f"the fixture is too small to mean anything: {count} lines"

    r = _as_authenticated(db, f"""
        SET statement_timeout = '30s';
        SELECT (public.cash_flow_report('{FIRM}'::uuid, '{CLIENT}'::uuid,
                                        '{START}'::date, '{END}'::date)
                ->> 'net_change_paise') IS NOT NULL;""")
    assert r.returncode == 0, (
        f"cash_flow_report did not complete for an authenticated caller over "
        f"{count} lines — this is the production failure:\n{r.stderr}"
    )
    assert r.stdout.strip().endswith("t")


# ── Random ledgers (POST-A-758, migration 858) ───────────────────────────────

def _random_ledger(rng) -> list:
    """Entries nobody designed: ties, legs that do not balance, no legs at all, opening entries with and without cash, and dates
    on both sides of the window and on its edges. The named scenarios say what the rules ARE; these look for a case none names."""
    names = [a.id for a in ACCOUNTS] + ["bank", "bank", "fa", "loan"]      # cash, investing and financing legs are common
    dates = ["2026-03-31", "2026-04-01", "2026-06-30", "2026-10-15", "2027-03-31", "2027-04-01"]
    out = []
    for n in range(rng.randint(5, 30)):
        legs = []
        for _ in range(rng.randint(0, 6)):
            amount = rng.choice([0, 100, 100, 250, 500, 1000, 99999])
            legs.append((rng.choice(names), amount, 0) if rng.random() < 0.5 else (rng.choice(names), 0, amount))
        out.append(je(f"r{n}", legs, rng.choice(dates), "Opening" if rng.random() < 0.15 else "Journal"))
    return out


def test_sql_matches_python_on_random_ledgers(db):
    """Twenty of them, one after another in one database. Both sides are given the SEEDED ids here, because a tie between two legs of
    equal size is broken on the account id and a short id does not sort the way its UUID does."""
    import random
    from dataclasses import replace
    accounts = [replace(a, id=AID[a.id]) for a in ACCOUNTS]
    assert _psql(db, _seed_sql([])).returncode == 0
    masters = _seed_sql([])
    for seed in range(20):
        entries = _random_ledger(random.Random(seed))
        loaded = _psql(db, "SET session_replication_role = replica;\nDELETE FROM journal_lines;\nDELETE FROM journal_entries;\n"
                       + _seed_sql(entries).removeprefix(masters))
        assert loaded.returncode == 0, f"seed failed: {loaded.stderr}"
        named = [replace(e, lines=tuple(ln._replace(account_id=AID[ln.account_id]) for ln in e.lines)) for e in entries]
        svc = ReportingService(InMemoryLedgerSource(accounts=accounts, entries=named))
        assert _sql_report(db) == svc.cash_flow_statement(FIRM, CLIENT, START, END), f"SQL and Python disagree on random ledger {seed}"


def test_the_function_goes_over_the_periods_lines_twice_and_no_more(db):
    """What made it slow was reading them five times. One pass totals each entry, and one finds the leg an investing or financing
    entry's cash is shown against; a third is a figure that belongs in the first."""
    r = _psql(db, "SELECT prosrc FROM pg_proc WHERE proname = 'cash_flow_report';", tuples=True)
    assert r.returncode == 0, r.stderr
    import re
    body = re.sub(r"--[^\n]*", "", r.stdout)
    assert len(re.findall(r"\b(?:FROM|JOIN)\s+ln\b", body)) == 2
    assert len(re.findall(r"\b(?:FROM|JOIN)\s+public\.journal_entries\b", body)) == 2


# ── Which ledgers are cash (migration 881, POST-A-784) ───────────────────────

OWN_BANK = dict(SCENARIOS)["the client's own bank ledger and cash in hand, beside the keyed one"]


def test_a_clients_own_bank_ledger_is_cash_when_the_shared_one_carries_the_key(db):
    """What a firm that signs up gets: "Bank Account" keyed on the shared chart, and the client's money in a ledger of its own. Before 881 this
    statement showed nil cash and said of itself that it did not reconcile."""
    assert _psql(db, _seed_sql(OWN_BANK)).returncode == 0
    doc = _sql_report(db)
    assert (doc["opening_cash_paise"], doc["closing_cash_paise"], doc["reconciles"]) == (700000, 804000, True)
    # Money put into the GST electronic cash ledger has left the bank: a tax balance is not cash, whatever its name says.
    assert doc["net_change_paise"] == 118000 - 5000 - 9000
    # Drawing cash from the bank is no movement of cash and cash equivalents (AS 3 paragraph 7): both sides are cash.
    assert doc["non_cash_excluded_count"] == 1


def test_a_chart_nobody_has_keyed_reads_as_it_did_and_the_two_still_agree(db, monkeypatch):
    unkeyed = [Account(a.id, a.code, a.name, a.type, a.subtype) for a in ACCOUNTS]
    monkeypatch.setattr(sys.modules[__name__], "ACCOUNTS", unkeyed)
    assert _psql(db, _seed_sql(OWN_BANK)).returncode == 0
    sql = _normalise(_sql_report(db))
    assert sql == _python_report(OWN_BANK)
    # With no key anywhere a NAME decides too, so the GST electronic cash ledger is counted, as it was before 881.
    assert sql["closing_cash_paise"] == 700000 + 118000 - 5000
