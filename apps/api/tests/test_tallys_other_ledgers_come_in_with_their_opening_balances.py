"""Tally's other ledgers come in as the client's accounts, and the books open where Tally's do (POST-C-155; 27-12-2026).

The importer read every ledger and its opening balance and wrote none of them, so a client moved over had customers, suppliers and stock, and no bank, no
capital and no loan. The file here is laid out as Tally's own export is (the owner's file of 27-12-2026, whose names are not in this repository)."""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import domain.tally.migration_service as svc
import routers.tally_migration as tm
import services.opening_document_service as ods
import services.party_dependencies as pd
import services.chart_group_service as groups
import services.tally_ledgers_service as tls
import services.tally_openings_service as tos
import services.trial_balance_import_service as tbi
from core import db_provider
from domain.tally import export_reader
from services import opening_balance_service as obs
from services.coa_seed_service import STANDARD_COA, standard_key
from services.phase2_journal_service import phase2_journal_service
from tests.e2e_harness import FakeDB, wire_e2e

FIRM, CLIENT = "11111111-1111-1111-1111-111111111111", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
PARTNER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "au1", "role": "Partner", "email": "p@example.test"}
ALL = ["customers", "vendors", "party_balances", "unpaid_bills", "ledgers", "opening_balances"]


def _group(name, parent="", reserved=None, revenue="No", debit="No"):
    return (f'<TALLYMESSAGE><GROUP NAME="{name}" RESERVEDNAME="{name if reserved is None else reserved}"><PARENT>{parent}</PARENT>'
            f"<ISREVENUE>{revenue}</ISREVENUE><ISDEEMEDPOSITIVE>{debit}</ISDEEMEDPOSITIVE></GROUP></TALLYMESSAGE>")


def _ledger(name, group, opening="", more=""):
    return f'<TALLYMESSAGE><LEDGER NAME="{name}"><PARENT>{group}</PARENT><OPENINGBALANCE>{opening}</OPENINGBALANCE>{more}</LEDGER></TALLYMESSAGE>'


def _file(*parts):
    return "<ENVELOPE><BODY><DATA>" + "".join(parts) + "</DATA></BODY></ENVELOPE>"


GROUPS = [
    _group("Capital Account"), _group("Current Assets", debit="Yes"), _group("Current Liabilities"), _group("Loans (Liability)"),
    _group("Fixed Assets", debit="Yes"), _group("Indirect Expenses", revenue="Yes", debit="Yes"), _group("Sales Accounts", revenue="Yes"),
    _group("Sundry Debtors", "Current Assets"), _group("Bank Accounts", "Current Assets"), _group("Duties & Taxes", "Current Liabilities"),
    _group("Secured Loans", "Loans (Liability)"), _group("Stock-in-Hand", "Current Assets"),
    # One the firm renamed, one it made below it, and one it made at the top and called an asset.
    _group("Our banks", "Current Assets", reserved="Bank OD A/c"), _group("Works", "Fixed Assets", reserved=""), _group("Sundries", "", reserved="", debit="Yes"),
]
LEDGERS = [
    _ledger("Partner One Capital", "Capital Account", "900000.00"), _ledger("State Bank 1234", "Bank Accounts", "-350000.50"),
    _ledger("Lathe", "Works", "-600000.00"), _ledger("Term Loan SBI", "Secured Loans", "150000.00"), _ledger("Overdraft 77", "Our banks", "25000.00"),
    _ledger("CGST", "Duties & Taxes", "1000.50"), _ledger("Input SGST", "Duties & Taxes", "-500.00"), _ledger("Office Rent", "Indirect Expenses"),
    _ledger("Deposit with landlord", "Sundries", "-20500.00"), _ledger("Profit &amp; Loss A/c", "", "-105000.00"),
    _ledger("Asha Traders", "Sundry Debtors", "0"),
]
FILE = _file(*[g.replace("&", "&amp;").replace("&amp;amp;", "&amp;") for g in GROUPS], *[x.replace("&", "&amp;").replace("&amp;amp;", "&amp;") for x in LEDGERS])


@pytest.fixture
def world(monkeypatch):
    db = FakeDB()
    wire_e2e(monkeypatch, db, [obs, tos, tbi, tls])
    monkeypatch.setattr(svc, "_USE_MOCK", False)
    monkeypatch.setattr(svc, "_supabase", lambda: db)
    for mod in (db_provider, ods, pd, tos, obs, tls, groups):
        monkeypatch.setattr(mod, "privileged_for", lambda _db: db)
    monkeypatch.setattr(tos.period_lock_service, "assert_not_closed", lambda *a, **k: None)
    monkeypatch.setattr(tm, "_assert_job_scope", lambda _u, job_id: next(j for j in db.rows("tally_migration_jobs") if j["id"] == job_id))
    monkeypatch.setattr(tls, "named_elsewhere", lambda _db, _firm, ids: _names(db, ids))
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "financial_year_start": "2025-04-01"})
    for code, name, kind, sub in STANDARD_COA:
        db.seed("chart_of_accounts", {"firm_id": FIRM, "client_id": None, "account_code": code, "account_name": name, "account_type": kind, "account_subtype": sub,
                                      "is_active": True, "system_account_key": standard_key(code, name)})
    return db


def _names(db, ids):
    """What `accounts_named_elsewhere` answers, for the two things these tests make (the function itself is held on a real database)."""
    entries = {e["id"]: e for e in db.rows("journal_entries")}
    found = {}
    for line in db.rows("journal_lines"):
        if line["account_id"] in ids:
            own = entries[line["journal_entry_id"]].get("source_type") == "TrialBalance"
            found.setdefault(line["account_id"], set()).add(tls.OWN_ENTRIES if own else "entries")
    for bank in db.rows("bank_accounts"):
        if bank["coa_account_id"] in ids:
            found.setdefault(bank["coa_account_id"], set()).add("bank_account")
    return found


def _job(db, types=ALL, year="2025-26", job="job-1", xml=FILE):
    db.seed("tally_migration_jobs", {"id": job, "firm_id": FIRM, "client_id": CLIENT, "status": "uploaded", "target_financial_year": year, "import_types": types})
    return tm.parse_xml(job, tm.ParseXMLRequest(xml_content=xml), current_user=PARTNER)["data"]


def _run(db, job="job-1"):
    svc.execute_import(FIRM, job, "u1", is_dry_run=False, openings=tm._openings_writer(PARTNER))
    return next(j for j in db.rows("tally_migration_jobs") if j["id"] == job)


def _own(db):
    return {a["account_name"]: a for a in db.rows("chart_of_accounts") if a.get("client_id") == CLIENT}


def _position(db):
    names = {a["id"]: a["account_name"] for a in db.rows("chart_of_accounts")}
    held = {}
    for line in db.rows("journal_lines"):
        held[names[line["account_id"]]] = held.get(names[line["account_id"]], 0) + line["debit_paise"] - line["credit_paise"]
    return {name: net for name, net in held.items() if net}


TALLY = {"Partner One Capital": -90_000_000, "State Bank 1234": 35_000_050, "Lathe": 60_000_000, "Term Loan SBI": -15_000_000, "Overdraft 77": -2_500_000,
         "CGST": -100_050, "Input SGST": 50_000, "Deposit with landlord": 2_050_000, "Profit & Loss A/c": 10_500_000}


def test_every_ledger_stands_where_tally_has_it(world):
    assert sum(TALLY.values()) == 0, "these books balance on the day they open"
    said = _job(world)
    job = _run(world)
    assert (job["status"], job["failed_items"]) == ("completed", 0), svc.run_message(job)
    assert _position(world) == TALLY, "each account at Tally's own figure, and nothing left on Opening Balance Equity"
    entry, = world.rows("journal_entries")
    assert (entry["entry_date"], entry["source_type"], entry["entry_type"], entry["created_by"]) == ("2025-04-01", "TrialBalance", "Opening", "u1")
    assert not any("Difference in opening balances" in n for n in said["notes"])


def test_the_kind_of_account_is_the_groups(world):
    _job(world)
    _run(world)
    own = _own(world)
    assert {n: (a["account_type"], a["account_subtype"]) for n, a in own.items()} == {
        "Partner One Capital": ("Equity", "Capital"), "State Bank 1234": ("Asset", "Bank"), "Lathe": ("Asset", "Fixed Asset"),
        "Term Loan SBI": ("Liability", "Long Term Loan - Secured"), "Overdraft 77": ("Liability", "Bank Overdraft"), "CGST": ("Liability", "Duties & Taxes"),
        "Deposit with landlord": ("Asset", None), "Profit & Loss A/c": ("Equity", "Reserves & Surplus")}
    assert (own["Lathe"]["parent_group"], own["Lathe"]["sub_group"]) == ("Fixed Assets", "Works")
    assert not any(a.get("schedule_iii_mapping") for a in own.values()), "that column is the CA's own decision"
    codes = [a["account_code"] for a in world.rows("chart_of_accounts")]
    assert len(set(codes)) == len(codes) and own["CGST"]["account_code"].startswith("2T") and own["Lathe"]["account_code"].startswith("1T")


def test_a_ledger_the_firm_already_has_is_used_and_not_copied(world):
    _job(world)
    message = svc.run_message(_run(world))
    assert "Input SGST, Office Rent were already on this client's chart of accounts and were used" in message
    assert not {"Office Rent", "Input SGST"} & set(_own(world))
    # An input tax account is an asset here and sits under Duties & Taxes in Tally: it is the same ledger.
    assert _position(world)["Input SGST"] == 50_000


def test_what_the_ca_does_next_is_said(world):
    _job(world)
    message = svc.run_message(_run(world))
    assert "choose its own ledger from Tally (Overdraft 77, State Bank 1234), with no opening balance of its own" in message
    assert "Term Loan SBI is with the long-term borrowings" in message
    assert "Deposit with landlord is under a group of your own in Tally" in message


def test_running_the_same_file_again_adds_nothing_and_undoing_that_takes_nothing(world):
    _job(world)
    _run(world)
    before = (len(world.rows("journal_entries")), len(world.rows("chart_of_accounts")))
    _job(world, types=["ledgers", "opening_balances"], job="job-2")
    job = _run(world, "job-2")
    assert job["failed_items"] == 0 and (len(world.rows("journal_entries")), len(world.rows("chart_of_accounts"))) == before
    tm.rollback_import("job-2", current_user=PARTNER)
    assert _position(world) == TALLY


def test_a_difference_in_tallys_own_books_is_said_and_stays_where_it_can_be_seen(world):
    odd = FILE.replace("900000.00", "900100.00")
    said = " ".join(_job(world, xml=odd)["notes"])
    assert "come to ₹100.00 more in credits than in debits" in said and "Difference in opening balances" in said
    _run(world)
    assert _position(world)["Opening Balance Equity"] == 10_000


def test_a_ledger_whose_group_is_not_in_the_file_is_named_and_never_guessed(world):
    out = _job(world, xml=_file(_ledger("Mystery", "Some group of ours", "-10.00"), _ledger("Fine", "Bank Accounts", "10.00")))
    assert out["can_proceed"] is False
    problems = svc.get_migration_preview(FIRM, "job-1")["problems"]
    assert [p["name"] for p in problems] == ["Mystery", "Mystery"]
    assert "Its group, Some group of ours, is not in this file" in problems[0]["reasons"][0]


def test_a_stock_ledger_is_not_counted_beside_the_stock_items(world):
    item = ('<TALLYMESSAGE><STOCKITEM NAME="Bolt"><BASEUNITS>nos</BASEUNITS><OPENINGBALANCE> 10 nos</OPENINGBALANCE>'
            "<OPENINGVALUE>-500.00</OPENINGVALUE></STOCKITEM></TALLYMESSAGE>")
    stock = _ledger("Opening stock", "Stock-in-Hand", "-500.00")
    both = export_reader.read(_file(item, stock))
    assert not both.opening_balances and both.stock_ledgers == ["Opening stock (₹500.00)"] and both.difference_paise == -50_000
    assert "would count the stock twice" in " ".join(svc.reading_notes(both, ["opening_balances"], [{}]))
    alone = export_reader.read(_file(stock))
    assert [o["amount_paise"] for o in alone.opening_balances] == [-50_000]


@pytest.mark.parametrize("name, group, words", [
    ("Trade Receivables", "Current Assets", "adds up what each customer owes"),
    ("Opening Balance Equity", "Capital Account", "where the difference in the opening balances is held"),
    ("Office Rent", "Current Assets", "as expense and Tally holds it under Current Assets, which is asset"),
])
def test_an_account_that_cannot_be_the_ledgers_is_left_and_named(world, name, group, words):
    _job(world, xml=_file(_ledger(name, group, "-10.00")))
    job = _run(world)
    assert job["failed_items"] == 2 and words in svc.run_message(job) and not _position(world)


def test_an_opening_balance_already_there_is_left(world):
    _job(world)
    _run(world)
    _job(world, types=["opening_balances"], job="job-2", xml=FILE.replace("-350000.50", "-1.00"))
    job = _run(world, "job-2")
    assert "State Bank 1234 already has an opening balance of ₹3,50,000.50 debit here and the file says ₹1.00 debit" in svc.run_message(job)
    assert _position(world) == TALLY


def test_balances_without_their_ledgers_say_what_to_choose(world):
    _job(world, types=["opening_balances"], xml=_file(_ledger("Fine", "Bank Accounts", "10.00")))
    assert "Choose the ledgers as well as their opening balances" in svc.run_message(_run(world))


def test_a_closed_year_brings_the_ledgers_and_not_their_balances(world, monkeypatch):
    def shut(*_a, **_k):
        raise HTTPException(status_code=422, detail="This client's year-end for 2025-26 is finalised.")
    monkeypatch.setattr(tos.period_lock_service, "assert_not_closed", shut)
    _job(world)
    job = _run(world)
    assert "year-end for 2025-26 is finalised" in svc.run_message(job) and not world.rows("journal_entries") and "Lathe" in _own(world)


def test_books_an_imported_trial_balance_opened_on_another_day_take_no_balance(world):
    bank = next(a["id"] for a in world.rows("chart_of_accounts") if a["account_name"] == "Bank Account")
    world.seed("journal_entries", {"id": "j0", "firm_id": FIRM, "client_id": CLIENT, "source_type": "TrialBalance", "entry_date": "2026-04-01", "deleted_at": None})
    world.seed("journal_lines", {"id": "l0", "journal_entry_id": "j0", "account_id": bank, "debit_paise": 5, "credit_paise": 0})
    _job(world, types=["ledgers", "opening_balances"])
    assert "One set of books has one opening day" in svc.run_message(_run(world))
    assert len(world.rows("journal_entries")) == 1


def test_undoing_puts_every_balance_back_and_takes_the_accounts_away(world):
    _job(world)
    _run(world)
    out = tm.rollback_import("job-1", current_user=PARTNER)["data"]
    assert out["rolled_back"] is True, out
    assert _position(world) == {} and tbi.opening_day(world, FIRM, CLIENT) is None
    assert all(a["is_active"] is False for a in _own(world).values()), "each held an opening balance, so the ledger keeps its name"
    # The same file, brought in again, finds them and switches them on.
    count = len(world.rows("chart_of_accounts"))
    _job(world, job="job-2")
    assert _run(world, "job-2")["failed_items"] == 0
    assert _position(world) == TALLY and len(world.rows("chart_of_accounts")) == count and all(a["is_active"] for a in _own(world).values())


def test_undoing_deletes_an_account_that_never_held_anything(world):
    _job(world, types=["ledgers"])
    _run(world)
    tm.rollback_import("job-1", current_user=PARTNER)
    assert not _own(world)


def test_undoing_keeps_an_account_something_names(world):
    _job(world)
    _run(world)
    own = _own(world)
    world.seed("bank_accounts", {"id": "b1", "firm_id": FIRM, "client_id": CLIENT, "coa_account_id": own["State Bank 1234"]["id"]})
    phase2_journal_service._create_journal(world, FIRM, CLIENT, "2025-05-01", "JV-1", "rent", "Journal", [
        {"account_id": own["Overdraft 77"]["id"], "debit_paise": 100, "credit_paise": 0}, {"account_id": own["CGST"]["id"], "debit_paise": 0, "credit_paise": 100}])
    out = tm.rollback_import("job-1", current_user=PARTNER)["data"]
    assert out["rolled_back"] is False
    for words in ("State Bank 1234 (a bank account)", "Overdraft 77 (entries in the ledger)", "CGST (entries in the ledger)"):
        assert words in out["message"]
    assert {n for n, a in _own(world).items() if a["is_active"]} == {"State Bank 1234", "Overdraft 77", "CGST"}
    assert _position(world) == {"Overdraft 77": 100, "CGST": -100}, "the opening balances are off, and what was recorded since is not touched"


def test_a_customer_and_a_ledger_both_opened_are_not_said_to_be_opened_twice(world):
    _job(world, xml=FILE.replace('<OPENINGBALANCE>0</OPENINGBALANCE>', "<OPENINGBALANCE>-1000.00</OPENINGBALANCE>"))
    job = _run(world)
    assert _position(world)["Trade Receivables"] == 100_000
    assert job["failed_items"] == 0 and ods.double_openings(world, FIRM, CLIENT) == []


def test_a_posting_that_finds_its_account_by_name_meets_the_firms_own_first(world):
    """A Tally ledger called Purchase fits the words a purchase is looked for by, and "Profit & Loss A/c" has the word loss in it."""
    _job(world, xml=_file(_ledger("Profit &amp; Loss A/c", "", "10.00"), _ledger("Purchase", "Purchase Accounts", "0")))
    _run(world)
    by_id = {a["id"]: a["account_name"] for a in world.rows("chart_of_accounts")}
    world._tables["chart_of_accounts"].sort(key=lambda a: a.get("client_id") is None)          # the client's own would be met first
    assert by_id[phase2_journal_service._find_account(world, FIRM, CLIENT, "%Loss on Asset Disposal%")] == "Loss on Asset Disposal"
    assert by_id[phase2_journal_service._find_account(world, FIRM, CLIENT, "%Purchase%")] == "Purchases"


def test_a_party_with_no_registration_and_its_credit_period_come_with_it(world):
    more = ("<BILLCREDITPERIOD>45 Days</BILLCREDITPERIOD><LEDGSTREGDETAILS.LIST><APPLICABLEFROM>20250401</APPLICABLEFROM>"
            "<GSTREGISTRATIONTYPE>{}</GSTREGISTRATIONTYPE></LEDGSTREGDETAILS.LIST>")
    _job(world, xml=_file(_ledger("Small Works", "Sundry Creditors", "0", more.format("Unregistered/Consumer")),
                          _ledger("Untold Works", "Sundry Creditors", "0", more.format("Regular")), _ledger("Asha", "Sundry Debtors", "0", more.format("Regular"))))
    _run(world)
    assert {v["name"]: (v["gst_registration_status"], v["credit_days"]) for v in world.rows("vendors")} == {
        "Small Works": ("unregistered", 45), "Untold Works": (None, 45)}, "Tally writes Regular for a party with no GSTIN, so it is no evidence of one"
    assert world.rows("customers")[0]["credit_days"] == 45


def test_an_opening_position_is_read_whole_whatever_its_length(world, monkeypatch):
    """The gateway hands back a thousand rows at the most. Cut there, a position read as one the ledger does not carry, and the next change posted it again."""
    from tests import e2e_harness
    whole = e2e_harness._Query.execute

    def cut(self):
        out = whole(self)
        if self._op == "select" and isinstance(out.data, list):
            out.data = out.data[:1000]
        return out
    monkeypatch.setattr(e2e_harness._Query, "execute", cut)
    for source in ("Opening", "TrialBalance"):
        world.seed("journal_entries", {"id": f"e-{source}", "firm_id": FIRM, "client_id": CLIENT, "entry_date": "2025-04-01", "entry_type": "Opening",
                                       "source_type": source, "is_posted": True, "deleted_at": None})
        for i in range(2_300):
            world.seed("journal_lines", {"id": f"{source}-{i:05}", "journal_entry_id": f"e-{source}", "account_id": "a1", "debit_paise": 100, "credit_paise": 0})
    assert len(world.table("journal_lines").select("*").execute().data) == 1000, "premise: this double cuts as the gateway does"
    assert obs._current_opening_net(world, FIRM, CLIENT) == {"a1": 230_000}
    assert ods._opening_family_net(world, FIRM, CLIENT, "TrialBalance") == {"a1": 230_000}
    assert tbi.opening_position(world, FIRM, CLIENT) == {"a1": 460_000}, "both families"


# ── the groups they were under (POST-B-189) ──

def _grouped(db):
    """{account: its groups from the top} as the client's own groups hold them."""
    held = groups.chart_groups_of(db, FIRM, CLIENT)
    names = {a["id"]: a["account_name"] for a in db.rows("chart_of_accounts")}
    path = lambda g: [held[p].name for p in reversed(groups.rule.above(g, held))] + [held[g].name]  # noqa: E731
    return {names[a]: (held[g].kind, path(g)) for a, g in groups.group_of_each_account(db, FIRM, CLIENT).items()}


def test_every_ledger_is_under_the_groups_it_had_in_tally(world):
    _job(world)
    job = _run(world)
    got = _grouped(world)
    assert got["Lathe"] == ("Asset", ["Fixed Assets", "Works"]) and got["Overdraft 77"] == ("Liability", ["Current Assets", "Our banks"])
    assert got["CGST"] == ("Liability", ["Current Liabilities", "Duties & Taxes"]) and got["Input SGST"][1] == ["Current Liabilities", "Duties & Taxes"]
    assert set(got) == set(_own(world)) - {"Profit & Loss A/c"} | {"Input SGST", "Office Rent"}, "the two the practice's own chart had already, and not the one Tally keeps under no group"
    assert "under the groups they had in Tally" in svc.run_message(job)


def test_undoing_the_import_takes_its_empty_groups_and_leaves_one_a_person_uses(world):
    _job(world)
    _run(world)
    fixed = next(g for g in groups.chart_groups_of(world, FIRM, CLIENT).values() if g.name == "Fixed Assets")
    rent = next(a for a in world.rows("chart_of_accounts") if a["account_type"] == "Asset" and a["client_id"] is None)
    groups.put_accounts_in(world, firm_id=FIRM, client_id=CLIENT, account_ids=[rent["id"]], group_id=fixed.id, user_id="u1")
    tm.rollback_import("job-1", current_user=PARTNER)
    left = {g.name for g in groups.chart_groups_of(world, FIRM, CLIENT).values()}
    assert left == {"Fixed Assets", "Current Liabilities", "Duties & Taxes", "Indirect Expenses"}, "a person's own, and those of the two ledgers the chart had before the import"


def test_a_group_that_cannot_be_made_does_not_stop_the_import(world, monkeypatch):
    monkeypatch.setattr(tls.chart_group_service, "bring_from_tally", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no")))
    _job(world)
    job = _run(world)
    assert job["status"] == "completed" and "their Tally groups did not" in svc.run_message(job)
