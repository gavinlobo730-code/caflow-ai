"""POST-A-063, POST-A-061: GSTR-9 Table 8A is the year's twelve GSTR-2B totals, and the annual late fee stops at a share of State turnover."""
from __future__ import annotations

from pathlib import Path

import pytest

from domain.gst import gstr9_builder as g9
from domain.gst.gstr2b import parse_gstr2b, table_3_totals

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"
GSTIN = "27AAPFU0939F1ZV"
FY, PERIODS = "2025-26", [f"{m:02d}2025" for m in range(4, 13)] + [f"{m:02d}2026" for m in range(1, 4)]
HEADS = ("igst_paise", "cgst_paise", "sgst_paise", "cess_paise")


def _inv(number, igst, **kw):
    return {"inum": number, "dt": "10-06-2025", "val": igst * 6.5, "itcavl": "Y", "rev": "N", "items": [{"txval": igst * 5.5, "igst": igst}], **kw}


def _nt(number, igst, typ="C", **kw):
    return {"ntnum": number, "ntdt": "12-06-2025", "typ": typ, "itcavl": "Y", "rev": "N", "itms": [{"txval": igst * 5.5, "igst": igst}], **kw}


def _file(**docdata):
    return parse_gstr2b({"data": {"gstin": GSTIN, "rtnprd": "062025", "gendt": "14-07-2025", "docdata": docdata}})


# ── one month's file ─────────────────────────────────────────────────────────

def test_the_two_totals_are_table_3s_two_parts():
    t = table_3_totals(_file(b2b=[{"ctin": "29AAACB1234B1ZM", "inv": [_inv("1", 100), _inv("LATE", 900, itcavl="N", rsn="C"), _inv("RCM", 700, rev="Y")]}],
                             cdnr=[{"ctin": "29AAACB1234B1ZM", "nt": [_nt("C1", 30), _nt("D1", 5, typ="D"), _nt("C-RCM", 9, rev="Y"),
                                                                     _nt("C-LATE", 8, itcavl="N")]}],
                             impg=[{"boenum": "9", "boedt": "01-06-2025", "txval": 100, "igst": 18}]))
    assert (t["credit_igst_paise"], t["credit_note_igst_paise"], t["credit_documents_left_out"]) == (105_00, 30_00, 0)
    assert t["credit_cgst_paise"] == t["credit_note_sgst_paise"] == 0


def test_an_amended_document_and_a_section_not_read_are_counted_and_not_added():
    t = table_3_totals(_file(b2b=[{"ctin": "29AAACB1234B1ZM", "inv": [_inv("1", 100)]}],
                             b2ba=[{"ctin": "29AAACB1234B1ZM", "inv": [_inv("1A", 400, oinum="1")]}],
                             ecom=[{}, {}], isd=[{}]))
    assert (t["credit_igst_paise"], t["credit_documents_left_out"]) == (100_00, 3)


def test_the_form_nets_an_amendment_and_takes_credit_notes_apart():
    form = " ".join((SOURCES / "gst-notifications" / "12-2024-central-tax.txt").read_text().split())
    assert "Negative credit, if any may arise due to amendment in B2B - Invoices" in form
    assert "reflected in table 3(I) of FORM GSTR-2B shall be auto-populated in this table" in form
    advisory = " ".join((SOURCES / "gstn-advisories" / "advisory-557-gstr-9-table-8a-and-8c-fy-2023-24-2024-12-09.txt").read_text().split())
    assert "it is the part of next years GSTR 2B" in advisory


# ── the year ─────────────────────────────────────────────────────────────────

def _months():
    return [g9.MonthlyReturn(period=p, gstr1_status="submitted", gstr3b_status="submitted", gstr1_payload=None, gstr3b_row=None) for p in PERIODS]


def _heads(igst=0, cgst=0):
    return {"igst_paise": igst, "cgst_paise": cgst, "sgst_paise": cgst, "cess_paise": 0}


def _built(year=None, fy=FY):
    out = g9.build_gstr9(financial_year=fy, gstin=GSTIN, months=_months(), two_b=year)
    return out, {r.code: r for r in out.tables["8"]}


def test_table_8a_is_the_credit_less_its_notes_and_says_both_figures():
    out, rows = _built(g9.YearOf2B(_heads(500_00), _heads(30_00), documents_left_out=2))
    a = rows["8A"]
    assert (a.iamt, a.camt) == (470_00, 0) and rows["8D"].iamt == 470_00
    assert "₹30.00" in a.note and "₹500.00" in a.note and "table 3(I)" in a.note and "2 amended" in a.note and "8C" in a.note
    assert not any("8A" in g for g in out.gaps)


def test_with_no_credit_notes_nothing_is_said_of_them():
    _, rows = _built(g9.YearOf2B(_heads(500_00), _heads()))
    assert "Credit notes" not in rows["8A"].note and rows["8A"].iamt == 500_00


@pytest.mark.parametrize("year, said", [(None, "any month"), (g9.YearOf2B(_heads(500_00), _heads(), months_missing=("042025", "012026")), "04/2025, 01/2026")])
def test_a_month_without_its_total_leaves_the_row_empty_and_is_named(year, said):
    out, rows = _built(year)
    assert rows["8A"].iamt == 0 and "8D" not in rows and said in rows["8A"].note
    assert any("8A" in g and said in g for g in out.gaps)


def test_a_year_the_portal_filled_from_gstr_2a_is_never_filled_from_2b():
    out, rows = _built(g9.YearOf2B(_heads(500_00), _heads()), fy="2022-23")
    assert rows["8A"].iamt == 0 and "8D" not in rows and "GSTR-2A" in rows["8A"].label and any("GSTR-2A" in g for g in out.gaps)


class _Chain:
    def __init__(self, rows): self.rows = rows
    def __getattr__(self, _name): return lambda *a, **k: self
    def execute(self): return type("R", (), {"data": [dict(r) for r in self.rows]})()


class _Db:
    def __init__(self, **tables): self.tables = tables
    def table(self, name): return _Chain(self.tables.get(name, []))


def _header(period, **kw):
    base = {f"{part}_{h}": 0 for part in ("credit", "credit_note") for h in HEADS}
    return {"id": period, "return_period": period, "gstin": GSTIN, "credit_documents_left_out": 0, **base, **kw}


def _year(monkeypatch, headers, registration=None, fy=FY):
    from contextlib import contextmanager
    import services.gstr9_service as svc
    import services.gst_2b_reconciliation_service as two_b

    @contextmanager
    def scope(*_a, **_k):
        yield registration
    monkeypatch.setattr(svc.gst_registration_scope, "for_gstin", scope)
    monkeypatch.setattr(two_b, "fetch_all", lambda make, **_k: make().execute().data)
    return svc._year_of_2b(_Db(gstr2b_reconciliations=headers), "f", "c", gstin=GSTIN, financial_year=fy, periods=PERIODS)


def test_the_service_adds_twelve_headers_and_a_month_kept_before_the_total_is_missing(monkeypatch):
    got = _year(monkeypatch, [_header(p, credit_igst_paise=10, credit_note_igst_paise=1, credit_documents_left_out=1) for p in PERIODS])
    assert got.credit["igst_paise"] == 120 and got.credit_notes["igst_paise"] == 12 and got.documents_left_out == 12 and got.months_missing == ()
    old = [_header(p) for p in PERIODS]
    old[2]["credit_igst_paise"] = None
    assert _year(monkeypatch, old).months_missing == ("062025",)
    assert _year(monkeypatch, [], fy="2022-23") is None


def test_a_month_before_the_registration_began_has_no_2b_to_be_missing(monkeypatch):
    from types import SimpleNamespace
    began = SimpleNamespace(effective_from="2026-02-10", effective_to=None)
    got = _year(monkeypatch, [_header("022026"), _header("032026")], began)
    assert got.months_missing == ()
    ended = SimpleNamespace(effective_from=None, effective_to="2025-05-31")
    assert _year(monkeypatch, [_header("042025")], ended).months_missing == ("052025",)


def test_both_write_paths_keep_the_totals_of_the_file():
    import services.gst_2b_reconciliation_service as svc
    parsed = _file(b2b=[{"ctin": "29AAACB1234B1ZM", "inv": [_inv("1", 100)]}])
    header = svc._header_row(parsed, 1, 0, [])
    assert header["credit_igst_paise"] == 100_00 and header["credit_documents_left_out"] == 0
    written = []

    class Table:
        def insert(self, row): written.append(row); return self
        def execute(self): return None
    svc._record_reconciliation(type("D", (), {"table": lambda self, _n: Table()})(), firm_id="f", client_id="c", period="062025", header=header)
    assert {k: v for k, v in header.items() if k.startswith("credit")}.items() <= written[0].items()


# ── the annual fee's limit ───────────────────────────────────────────────────

def _fee(aggregate, state_turnover=None):
    from datetime import date
    from domain.gst import late_filing
    return late_filing.late_fee(return_type="gstr9", financial_year="2024-25", due_date=date(2025, 12, 31), filed_on=date(2026, 12, 31),
                                aggregate_turnover_paise=aggregate, state_turnover_paise=state_turnover)


@pytest.mark.parametrize("aggregate, per_cent, limit", [(2_00_00_000_00, "0.02", 4_000_00), (25_00_00_000_00, "0.25", 50_000_00)])
def test_the_fee_stops_at_its_share_of_the_state_turnover_and_the_share_is_the_bands(aggregate, per_cent, limit):
    capped = _fee(aggregate, 1_00_00_000_00)
    assert (capped.fee_paise, capped.capped) == (limit, True)
    bare = _fee(aggregate)
    said = " ".join(bare.caveats)
    assert bare.fee_paise > limit and f"{per_cent} per cent" in said and "Table 17 of the annual reconciliation" in said


def test_the_service_hands_the_recorded_state_turnover_to_the_fee(monkeypatch):
    from datetime import date
    import services.client_gst_turnover_service as turnover
    import services.gstr9c_service as svc
    from domain.gst import late_filing
    handed, charge = {}, late_filing.late_fee
    monkeypatch.setattr(svc, "gstr9_furnished_on", lambda *_a: date(2026, 1, 15))
    monkeypatch.setattr(turnover, "turnover_for_fy", lambda *_a: None)
    monkeypatch.setattr(late_filing, "late_fee", lambda **kw: handed.update(kw) or charge(**kw))
    svc.table17_for(object(), "F1", "C1", "27AAACA1234A1ZK", "2024-25", {"turnover_in_state_paise": 1_00_00_000_00})
    assert handed["state_turnover_paise"] == 1_00_00_000_00
    from pydantic import ValidationError
    from routers.gstr9c import ReconciliationIn
    base = {"client_id": "c", "financial_year": "2024-25"}
    assert ReconciliationIn(**base, turnover_in_state_paise=5).turnover_in_state_paise == 5
    with pytest.raises(ValidationError):
        ReconciliationIn(**base, turnover_in_state_paise=-1)
