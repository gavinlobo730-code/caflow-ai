"""Which statements a client gets follows what its CA recorded, everywhere one is made (POST-B-342).

The Schedule III report, its PDF and spreadsheet, the year-end statements, their PDF and a snapshot, the notes, the ageing schedule and the
XBRL package each ask `services/ind_as_service`. A company recorded as following Ind AS gets Division II from the first year recorded; every
other client keeps the statements it had. The layout itself is tested in test_an_ind_as_company_gets_the_division_ii_statements.
"""
from __future__ import annotations

import io

import pytest
from fastapi import HTTPException

from domain.reporting import export_builders, ind_as
from services import ind_as_service as svc
from tests._schema_checked_db import SchemaCheckedDB

FIRM, CLIENT = "firm-1", "client-1"
YEAR, BEFORE = ("2026-04-01", "2027-03-31"), ("2025-04-01", "2026-03-31")
ACCOUNTS = [("a-bank", "HDFC Current Account", "cash_and_bank", 7_00_000_00), ("a-loan", "Loans & Advances", "short_term_loans_and_advances", 1_00_000_00),
            ("a-cap", "Equity Share Capital", "share_capital", 5_00_000_00), ("a-ap", "Trade Payables", "trade_payables", 1_00_000_00),
            ("a-sales", "Sales", "revenue_from_operations", 9_00_000_00), ("a-buy", "Purchases", "purchases_of_stock_in_trade", 7_00_000_00)]


def _statements(start: str, end: str, nil: bool = False) -> dict:
    from domain.reporting import year_end_lines as ye
    rows = [] if nil else ACCOUNTS

    def of(lines):
        out = dict.fromkeys(lines, 0)
        for _, _, line, paise in rows:
            if line in out:
                out[line] += paise
        return out
    funds, assets = of(ye.BS_EQUITY_LIABILITY_LINES), of(ye.BS_ASSET_LINES)
    funds["reserves_and_surplus"] = 0 if nil else 2_00_000_00
    return {"fy_start": start, "fy_end": end, "comparatives": None, "trial_balance_hash": "h",
            "balance_sheet": {"equity_and_liabilities": funds, "assets": assets, "total_equity_and_liabilities_paise": sum(funds.values()),
                              "total_assets_paise": sum(assets.values()), "is_balanced": True},
            "profit_loss": {"income": of(ye.PL_INCOME_LINES), "expenses": of(ye.PL_EXPENSE_LINES), "current_tax_paise": 0, "deferred_tax_paise": 0,
                            "profit_before_tax_paise": 2_00_000_00, "tax_expense_paise": 0, "profit_after_tax_paise": 2_00_000_00},
            "accounts": [{"account_id": a, "schedule_line": line, "balance_paise": p} for a, _, line, p in rows]}


@pytest.fixture
def books(monkeypatch):
    """One company's books on an in-memory database, and what is recorded of its standards."""
    db = SchemaCheckedDB({
        "clients": [{"id": CLIENT, "firm_id": FIRM, "entity_type": "Private Limited", "accounting_framework": None, "ind_as_from_fy": None}],
        "chart_of_accounts": [{"id": a, "firm_id": FIRM, "client_id": CLIENT, "account_code": a, "account_name": name, "account_subtype": "",
                               "ind_as_line": None} for a, name, _, _ in ACCOUNTS]})
    monkeypatch.setattr(svc.db_provider, "service_db_or_none", lambda: db)
    monkeypatch.setattr("services.year_end_financial_service.generate_financial_statements",
                        lambda _db, _client, _firm, start, end, **_k: _statements(start, end, nil=start < BEFORE[0]))
    monkeypatch.setattr("services.trade_payables_split_service.on_schedule_iii", lambda doc, *_a: doc)

    def record(framework, from_fy=None):
        db.rows["clients"][0].update({"accounting_framework": framework, "ind_as_from_fy": from_fy})
        return db
    return record


class _Reports:
    """The report engine every other client's statements come from."""

    def __init__(self):
        self.asked = []

    def schedule_iii(self, firm_id, client_id, start, end):
        self.asked.append((firm_id, client_id, start, end))
        return {"period": {"fy_start": start, "fy_end": end}, "balance_sheet": {"equity_and_liabilities": [], "assets": []}, "profit_and_loss": {"profit_after_tax_paise": 0}}


# ── what is recorded ─────────────────────────────────────────────────────────

def test_recording_ind_as_keeps_the_first_year_and_anything_else_clears_it(books):
    db = books(None)
    now, was = svc.record(db, firm_id=FIRM, client_id=CLIENT, framework="ind_as", from_fy="2025-26")
    assert (now["framework"], now["ind_as_from_fy"], now["note"]) == ("ind_as", "2025-26", None)
    assert was == {"accounting_framework": None, "ind_as_from_fy": None}
    now, was = svc.record(db, firm_id=FIRM, client_id=CLIENT, framework="as", from_fy="2025-26")
    assert (now["framework"], now["ind_as_from_fy"]) == ("as", None) and was["ind_as_from_fy"] == "2025-26"
    now, _ = svc.record(db, firm_id=FIRM, client_id=CLIENT, framework=None, from_fy=None)
    assert now["framework"] is None and now["note"] == svc.NOT_STATED


def test_ind_as_needs_a_company_and_a_first_year(books):
    db = books(None)
    with pytest.raises(HTTPException) as said:
        svc.record(db, firm_id=FIRM, client_id=CLIENT, framework="ind_as", from_fy=None)
    assert said.value.status_code == 422 and "first financial year" in said.value.detail
    db.rows["clients"][0]["entity_type"] = "Partnership"
    with pytest.raises(HTTPException) as said:
        svc.record(db, firm_id=FIRM, client_id=CLIENT, framework="ind_as", from_fy="2025-26")
    assert said.value.detail == svc.ONLY_A_COMPANY


USER = {"id": "u1", "firm_id": FIRM, "auth_user_id": "auth-1", "email": "p@f.in", "role": "Partner"}


def test_the_route_records_it_with_what_was_there_before_in_the_audit_log(books, monkeypatch):
    from routers.accounting import AccountingFrameworkIn
    from routers import accounting
    db, logged = books("as"), []
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: db)
    monkeypatch.setattr(accounting, "log_event", lambda *a, **k: logged.append((a, k)))
    monkeypatch.setattr(accounting, "assert_client_access", lambda *_a, **_k: None)
    out = accounting.put_accounting_framework(AccountingFrameworkIn(client_id=CLIENT, framework="ind_as", ind_as_from_fy="2025-2026"), USER)
    assert out["data"]["ind_as_from_fy"] == "2025-26"
    (args, more), = logged
    assert args == (FIRM, "client", CLIENT, "update") and more["actor_id"] == "auth-1"
    assert more["old_data"] == {"accounting_framework": "as", "ind_as_from_fy": None}
    assert more["new_data"] == {"accounting_framework": "ind_as", "ind_as_from_fy": "2025-26"}


def test_the_route_asks_whether_the_caller_may_see_the_client_first(books, monkeypatch):
    from routers.accounting import AccountingFrameworkIn
    from routers import accounting
    db = books(None)
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: db)

    def refuse(*_a, **_k):
        raise HTTPException(status_code=404, detail="Client not found")
    monkeypatch.setattr(accounting, "assert_client_access", refuse)
    with pytest.raises(HTTPException):
        accounting.put_accounting_framework(AccountingFrameworkIn(client_id=CLIENT, framework="as", ind_as_from_fy=None), USER)
    assert db.rows["clients"][0]["accounting_framework"] is None


@pytest.fixture
def one_account(monkeypatch):
    """The account edit's door, with one account of the type asked for."""
    from routers import accounting

    def use(account_type):
        db = SchemaCheckedDB({"chart_of_accounts": [{"id": "a1", "firm_id": FIRM, "client_id": CLIENT, "account_type": account_type,
                                                     "account_name": "Loans & Advances", "ind_as_line": "current_loans"}]})
        monkeypatch.setattr(accounting, "_prod_db", lambda: db)
        monkeypatch.setattr(accounting, "can_access_client", lambda *_a, **_k: True)
        return lambda line: accounting.update_account("a1", _edit(line), USER)["data"]["ind_as_line"]
    return use


def _edit(line):
    from models.accounting import AccountUpdateIn
    return AccountUpdateIn(ind_as_line=line)


def test_an_account_is_put_on_a_line_and_an_empty_choice_goes_back_to_the_rule(one_account):
    put = one_account("Asset")
    assert put("other_current_financial_assets") == "other_current_financial_assets"
    assert put("") is None


@pytest.mark.parametrize("account_type, line", [("Asset", "exceptional_items"), ("Expense", "current_loans"), ("Revenue", "other_equity")])
def test_an_account_stays_on_its_own_statement(one_account, account_type, line):
    with pytest.raises(HTTPException) as said:
        one_account(account_type)(line)
    assert said.value.status_code == 422 and "on the other statement" in said.value.detail


def test_a_line_division_ii_does_not_print_is_refused():
    with pytest.raises(ValueError, match="not a line of Schedule III Division II"):
        _edit("miscellaneous_expenditure")


def test_another_firms_client_is_not_found(books):
    with pytest.raises(HTTPException) as said:
        svc.read(books("ind_as", "2025-26"), firm_id="another-firm", client_id=CLIENT)
    assert said.value.status_code == 404


# ── the report ───────────────────────────────────────────────────────────────

def _report(client=CLIENT, period=YEAR):
    reports = _Reports()
    return svc.schedule_iii(reports, firm_id=FIRM, client_id=client, start=period[0], end=period[1]), reports


def test_a_company_that_follows_ind_as_gets_division_ii_with_the_year_before_beside_it(books):
    books("ind_as", "2026-27")
    doc, reports = _report()
    assert doc["division"] == "II" and reports.asked == []
    assert doc["framework"]["applies"] is True and doc["period"] == {"fy_start": YEAR[0], "fy_end": YEAR[1]}
    assert doc["comparatives"]["present"] is True and doc["balance_sheet"]["total_assets_prior_paise"] == 8_00_000_00
    assert [a["account_name"] for a in doc["placement"]["open"]] == ["Loans & Advances"]


def test_a_year_before_the_first_one_keeps_division_i_and_says_what_is_recorded(books):
    books("ind_as", "2026-27")
    doc, reports = _report(period=BEFORE)
    assert "division" not in doc and reports.asked == [(FIRM, CLIENT, *BEFORE)]
    assert (doc["framework"]["framework"], doc["framework"]["applies"]) == ("ind_as", False)


@pytest.mark.parametrize("framework", [None, "as"])
def test_every_other_company_keeps_division_i(books, framework):
    books(framework)
    doc, reports = _report()
    assert "division" not in doc and len(reports.asked) == 1
    assert (doc["framework"]["note"] == svc.NOT_STATED) is (framework is None)


def test_all_clients_together_stay_in_division_i_and_no_client_is_asked_about(books):
    books("ind_as", "2025-26")
    doc, reports = _report(client=None)
    assert "division" not in doc and "framework" not in doc and len(reports.asked) == 1


def test_a_first_year_with_nothing_before_it_has_no_comparative_column(books):
    books("ind_as", "2025-26")
    doc, _ = _report(period=BEFORE)
    assert doc["division"] == "II" and doc["comparatives"]["present"] is False


def test_the_files_print_division_ii_in_its_own_order(books):
    books("ind_as", "2026-27")
    doc, _ = _report()
    made = export_builders.schedule_iii_document(doc)
    labels = [str(r.cells[0]).strip() for t in made.tables for r in t.rows]
    at = labels.index
    assert at("Assets") < at("Equity and liabilities") < at("Income") < at("Expenses")
    assert at("Total income") < at("Profit/(loss) before exceptional items and tax") < at("Total Comprehensive Income for the period")
    assert "Profit after tax" not in labels
    words = " ".join(made.notes)
    assert "Division II, Ind AS" in words and "1 account is not placed on a line of Division II yet: Loans & Advances." in words


# ── the year end ─────────────────────────────────────────────────────────────

def test_the_year_end_carries_division_ii_beside_its_own_figures(books):
    books("ind_as", "2026-27")
    own = _statements(*YEAR)
    out = svc.on_year_end({**own, "rounding": {"unit": "thousands", "label": "₹ in thousands"}}, FIRM, CLIENT)
    assert out["balance_sheet"] == own["balance_sheet"]
    bs = out["division_ii"]["balance_sheet"]
    assert bs["total_assets_rounded"] == bs["total_equity_liabilities_rounded"] == 800
    assert out["division_ii"]["rounding"] == {"unit": "thousands", "label": "₹ in thousands"}


@pytest.mark.parametrize("recorded", [(None, None), ("as", None), ("ind_as", "2027-28")])
def test_every_other_year_end_is_unchanged(books, recorded):
    books(*recorded)
    assert "division_ii" not in svc.on_year_end(_statements(*YEAR), FIRM, CLIENT)


def test_with_no_database_the_year_end_is_left_as_it_was(monkeypatch):
    monkeypatch.setattr(svc.db_provider, "service_db_or_none", lambda: None)
    own = _statements(*YEAR)
    assert svc.on_year_end(own, FIRM, CLIENT) is own


def _printed(statements: dict) -> str:
    from pypdf import PdfReader

    from services.year_end_pdf_service import generate_financial_statements_pdf
    pdf = generate_financial_statements_pdf({"client_name": "A Company", "financial_year": "2026-27", "status": "draft"}, statements)
    return " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages).split())


def test_the_signed_pdf_prints_division_ii_and_only_that(books):
    books("ind_as", "2026-27")
    text = _printed(svc.on_year_end({**_statements(*YEAR), "rounding": None}, FIRM, CLIENT))
    for words in ("Division II (Ind AS)", "Financial Assets: Cash and cash equivalents", "Total Comprehensive Income for the period",
                  "Previous year", "Loans & Advances", "statement of changes in equity"):
        assert words in text, words
    assert "Reserves and Surplus" not in text and "Profit After Tax" not in text


def test_the_complete_pack_prints_the_same_statements(books):
    from pypdf import PdfReader

    from services.year_end_pdf_service import generate_complete_pack_pdf
    books("ind_as", "2026-27")
    statements = svc.on_year_end({**_statements(*YEAR), "rounding": {"unit": "thousands", "label": "₹ in thousands"}}, FIRM, CLIENT)
    pdf = generate_complete_pack_pdf({"client_name": "A Company", "financial_year": "2026-27", "status": "draft"}, statements, [], [])
    text = " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages).split())
    assert "Division II (Ind AS)" in text and "rounded under Division II General Instructions note 5" in text
    assert text.count("DRAFT") >= 2


# ── the notes, the ageing schedule and XBRL ──────────────────────────────────

def test_the_ageing_schedule_is_in_the_form_of_the_years_own_division(books):
    from datetime import date

    from domain.reporting import ageing
    schedule = ageing.build([], [], date(2027, 3, 31), date(2027, 3, 31))
    books("ind_as", "2026-27")
    assert len(svc.on_ageing(schedule, FIRM, CLIENT, YEAR[1])["receivables"]["rows"]) == 6
    assert svc.on_ageing(schedule, FIRM, CLIENT, BEFORE[1]) is schedule
    books("as")
    assert svc.on_ageing(schedule, FIRM, CLIENT, YEAR[1]) is schedule


def test_the_policies_note_says_its_citations_are_the_accounting_standards(books):
    from routers.year_end_notes import _AS_CITATIONS_IN_IND_AS_NOTES, _accounting_policies_text
    assert _AS_CITATIONS_IN_IND_AS_NOTES in _accounting_policies_text({"follows_ind_as": True})
    assert _AS_CITATIONS_IN_IND_AS_NOTES not in _accounting_policies_text({"follows_ind_as": False})


def test_no_xbrl_package_is_made_with_the_other_divisions_tags(books):
    from routers import xbrl_engine
    books("ind_as", "2026-27")
    with pytest.raises(HTTPException) as said:
        xbrl_engine._refuse_where_the_tags_are_not_the_companys(FIRM, CLIENT, "2026-27")
    assert said.value.status_code == 422 and said.value.detail == xbrl_engine.NO_IND_AS_TAGS
    xbrl_engine._refuse_where_the_tags_are_not_the_companys(FIRM, CLIENT, "2025-26")
    books("as")
    xbrl_engine._refuse_where_the_tags_are_not_the_companys(FIRM, CLIENT, "2026-27")


def test_the_book_profit_working_names_what_ind_as_adds_to_it():
    from domain.income_tax import minimum_tax
    said = minimum_tax.compute_mat(book_profit_paise=1_00_00_000_00, fy="2025-26")
    assert minimum_tax.IND_AS_ADJUSTMENTS in said.reasons


def test_the_list_the_ca_chooses_from_is_every_line_of_division_ii_under_its_own_statement():
    offered = [ln["code"] for group in ind_as.menu() for ln in group["lines"]]
    assert sorted(offered) == sorted(ind_as.CODES)
    assert {g["statement"] for g in ind_as.menu()} == {ind_as.BALANCE_SHEET, ind_as.PROFIT_LOSS}
