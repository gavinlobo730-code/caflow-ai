"""
Where a deduction is FILED, and what a 26Q return must stop swallowing.

Rule 31A(1) splits the quarterly statement by the payee's residence: (a) 26Q
for non-salary payments to residents, (b) 27Q for payments to non-residents.
Before migration 308 nothing recorded the difference and every deduction went
into 26Q — so a foreign remittance was not merely missing from 27Q, it was
wrongly present in 26Q, which is a return that reconciles and is still wrong.

Two halves: the register row (services/tds_register_service) and the 26Q
assembled from the books (services/tds_return_service).
"""
from __future__ import annotations

from domain.tds.residency import (
    FORM_26Q, FORM_27Q, GAP_27Q_IDENTIFIERS_MISSING, GAP_RESIDENCY_NOT_CLASSIFIED,
)
from services.tds_register_service import sync_for_bill


class _DB:
    """Minimal Supabase double — records the upserted payload."""

    def __init__(self):
        self.rows: dict[str, dict] = {}
        self._pending_delete = False
        self._filters: dict = {}

    def table(self, name):
        assert name == "tds_deductions", name
        self._pending_delete = False
        self._filters = {}
        return self

    def upsert(self, payload, on_conflict=None):
        self.rows[payload["purchase_bill_id"]] = payload
        return self

    def delete(self):
        self._pending_delete = True
        return self

    def eq(self, col, val):
        self._filters[col] = val
        return self

    def execute(self):
        if self._pending_delete:
            self.rows.pop(self._filters.get("purchase_bill_id"), None)
        return type("R", (), {"data": []})()


BILL = {
    "id": "b1", "client_id": "c1", "vendor_id": "v1", "status": "received",
    "bill_date": "2025-10-25", "taxable_amount_paise": 18_000_00,
    "tds_paise": 360_00, "tds_rate_bps": 200, "tds_section": "194C",
}

RESIDENT_VENDOR = {"id": "v1", "name": "Pinnacle Engineering", "pan": "AAGCP7788R",
                   "residential_status": "resident"}
NR_VENDOR = {"id": "v1", "name": "Helvetica Design AG", "pan": None,
             "residential_status": "non_resident",
             "country_of_residence": "CH", "tax_identification_number": "CHE-113.456.789"}


def _sync(vendor):
    db = _DB()
    out = sync_for_bill(db, "f1", "c1", dict(BILL), vendor)
    return db.rows["b1"], out


# ── The register row ─────────────────────────────────────────────────────────

def test_a_resident_vendors_deduction_is_a_26q_row():
    row, out = _sync(RESIDENT_VENDOR)
    assert row["return_type"] == FORM_26Q
    assert out["return_type"] == FORM_26Q
    assert "statutory_gaps" not in out


def test_a_non_residents_deduction_is_a_27q_row_carrying_country_and_tin():
    row, out = _sync(NR_VENDOR)
    assert row["return_type"] == FORM_27Q
    assert row["country_of_residence"] == "CH"
    assert row["deductee_tin"] == "CHE-113.456.789"
    assert "statutory_gaps" not in out


def test_a_26q_row_carries_no_country_or_tin():
    """26Q has no field for either. A value in a column the return never reads
    is worse than an empty one — it looks like somebody meant something by it."""
    row, _ = _sync({**RESIDENT_VENDOR,
                    "country_of_residence": "IN",
                    "tax_identification_number": "SHOULD-NOT-BE-COPIED"})
    assert row["country_of_residence"] is None
    assert row["deductee_tin"] is None


def test_an_unclassified_vendor_files_26q_and_says_so():
    """The default is defensible; the silence was not."""
    row, out = _sync({"id": "v1", "name": "Someone", "pan": "AAGCP7788R"})
    assert row["return_type"] == FORM_26Q
    assert out["statutory_gaps"] == [GAP_RESIDENCY_NOT_CLASSIFIED]
    assert out["vendor_name"] == "Someone", "a gap nobody can trace to a vendor is not actionable"


def test_a_non_resident_missing_its_27q_identifiers_is_reported():
    row, out = _sync({"id": "v1", "name": "Opaque Ltd", "pan": None,
                      "residential_status": "non_resident"})
    assert row["return_type"] == FORM_27Q, "the row still belongs in 27Q"
    assert out["statutory_gaps"] == [GAP_27Q_IDENTIFIERS_MISSING]


def test_an_unclassified_vendor_is_not_also_reported_as_missing_27q_fields():
    """It is a 26Q row — asking it for a TIN would be noise, and two gaps for
    one unknown fact reads as two problems."""
    _, out = _sync({"id": "v1", "name": "Someone"})
    assert out["statutory_gaps"] == [GAP_RESIDENCY_NOT_CLASSIFIED]


# ── 26Q from the books ───────────────────────────────────────────────────────

class _BooksDB:
    """Enough of Supabase for tds_26q_from_books: bills, vendors, challans,
    accounts and journal lines."""

    def __init__(self, bills, vendors):
        self._bills = bills
        self._vendors = vendors
        self._t = None
        self._filters: dict = {}

    def table(self, name):
        self._t = name
        self._filters = {}
        return self

    def select(self, *a, **k):
        return self

    def eq(self, col, val):
        self._filters[col] = val
        return self

    def in_(self, col, vals):
        self._filters[col] = list(vals)
        return self

    def or_(self, *a):
        return self

    def ilike(self, *a):
        return self

    def limit(self, *a):
        return self

    def order(self, *a, **k):
        return self

    def gt(self, *a):
        return self

    def neq(self, *a):
        return self

    def gte(self, *a):
        return self

    def lte(self, *a):
        return self

    def execute(self):
        if self._t == "purchase_bills":
            # The statement also reads the bills nothing was deducted from (`tds_paise` = 0).
            held = self._filters.get("tds_paise")
            return type("R", (), {"data": [b for b in self._bills if held is None or int(b.get("tds_paise") or 0) == held]})()
        if self._t == "vendors":
            wanted = self._filters.get("id") or []
            return type("R", (), {"data": [v for v in self._vendors if v["id"] in wanted]})()
        return type("R", (), {"data": []})()


def _books(bills, vendors):
    from services.tds_return_service import tds_26q_from_books
    return tds_26q_from_books(
        _BooksDB(bills, vendors), "f1", "c1", "2025-26", "Q3",
        "MUMP12345A", "Client Pvt Ltd", "AAACC1111C", "Mumbai")


def _bill(bid, vid, tds):
    return {"id": bid, "vendor_id": vid, "bill_no": f"BILL-{bid}",
            "bill_date": "2025-10-25", "status": "received",
            "taxable_amount_paise": 18_000_00, "tds_paise": tds,
            "tds_rate_bps": 200, "tds_section": "194C", "journal_entry_id": None}


def test_26q_leaves_a_non_residents_bill_out_and_names_it():
    out = _books(
        [_bill("b1", "v1", 360_00), _bill("b2", "v2", 500_00)],
        [{"id": "v1", "name": "Pinnacle Engineering", "pan": "AAGCP7788R",
          "residential_status": "resident"},
         {"id": "v2", "name": "Helvetica Design AG", "pan": None,
          "residential_status": "non_resident"}])
    assert out["deductee_count"] == 1
    assert out["deductees"][0]["deductee_name"] == "Pinnacle Engineering"
    excluded = out["excluded_non_resident"]
    assert excluded["bill_count"] == 1
    assert excluded["tds_paise"] == 500_00
    assert excluded["bills"][0]["vendor_name"] == "Helvetica Design AG"
    assert "27Q" in excluded["reason"]


def test_the_excluded_tds_is_out_of_the_26q_total_too():
    """Excluded before the totals, not filtered out of the deductee list after
    — otherwise the return's own total would not equal its own rows."""
    out = _books(
        [_bill("b1", "v1", 360_00), _bill("b2", "v2", 500_00)],
        [{"id": "v1", "name": "R", "pan": "AAGCP7788R", "residential_status": "resident"},
         {"id": "v2", "name": "NR", "pan": None, "residential_status": "non_resident"}])
    assert out["total_tds_deducted_paise"] == 360_00
    assert out["total_tds_deducted_paise"] == sum(
        d["tds_deducted_paise"] for d in out["deductees"])


def test_an_unclassified_vendor_stays_in_26q():
    """Excluding on 'not known to be resident' would empty every existing
    client's return the day the column was added."""
    out = _books([_bill("b1", "v1", 360_00)],
                 [{"id": "v1", "name": "Legacy Vendor", "pan": "AAGCP7788R"}])
    assert out["deductee_count"] == 1
    assert out["excluded_non_resident"]["bill_count"] == 0


def test_a_return_with_nothing_excluded_still_reports_the_key():
    """A key that appears only when there is bad news is a key nobody builds a
    screen against."""
    out = _books([_bill("b1", "v1", 360_00)],
                 [{"id": "v1", "name": "R", "pan": "AAGCP7788R",
                   "residential_status": "resident"}])
    assert out["excluded_non_resident"] == {
        "bill_count": 0, "tds_paise": 0,
        "reason": out["excluded_non_resident"]["reason"], "bills": []}


def test_the_24q_salary_return_did_not_grow_a_non_resident_key():
    """The two return dicts share their last two lines, so a blind edit puts a
    'non-resident' exclusion into the SALARY return, where it means nothing."""
    import inspect
    from services import tds_return_service as m
    src = inspect.getsource(m.tds_24q_from_books)
    assert "excluded_non_resident" not in src


# ── The bill path refuses, rather than deducting at the wrong section ────────

def _compute(vendor, section="194C"):
    """Drive the shared create/update compute path for a one-line bill.

    Every non-resident vendor below carries non_resident_payee_class unless the
    case is ABOUT its absence. Migration 348 made it a fact a CA records: Part
    II of the First Schedule gives a different surcharge ladder to each class,
    and the engine refuses rather than picking one. Defaulted here so each test
    keeps asking the question it was written to ask.
    """
    from domain.currency.document_currency import identity_currency
    from routers.purchase_bills import _compute_bill_lines_and_totals
    return _compute_bill_lines_and_totals(
        lines_data=[{"description": "Job work", "quantity": 1,
                     "rate_paise": 5_00_000_00, "gst_rate": 18}],
        is_interstate=False,
        vendor={"non_resident_payee_class": "foreign_company", **vendor,
                "tds_applicable": True, "tds_section": section,
                "state_code": "27"},
        bill_date="2025-10-25",
        firm_id="f1",
        dc=identity_currency("2025-10-25"),
        db=None,
    )


def test_a_resident_vendor_still_deducts_under_194c():
    """The negative control for every refusal below: nothing changed for the
    domestic vendor this platform is built for."""
    out = _compute({"id": "v1", "pan": "AAGCP7788R", "residential_status": "resident"})
    assert out["tds_section"] == "194C"
    assert out["tds_paise"] == 10_000_00          # 2% of Rs 5,00,000
    assert out["tds_rate_bps"] == 200


def test_an_unclassified_vendor_still_deducts_under_194c():
    out = _compute({"id": "v1", "pan": "AAGCP7788R"})
    assert out["tds_paise"] == 10_000_00


def test_a_non_resident_is_withheld_under_195_and_never_at_194c_s_rate():
    """s.194C(1) charges sums paid 'to any resident'. Before the rate table
    existed this refused the bill; it now routes to s.195, which is the point
    of the table. What must never happen either way is 2% under 194C on a
    foreign remittance — a wrong deduction AND a wrong return, and
    under-deduction disallows the whole expenditure under s.40(a)(i)."""
    out = _compute({"id": "v1", "pan": None, "residential_status": "non_resident",
                    "country_of_residence": "CH",
                    "section_195_nature_of_income": "fees_for_technical_services"})
    assert out["tds_section"] == "195", "the resident section must not survive"
    # 20% base + 4% cess on Rs 5,00,000, not 194C's 2%.
    assert out["tds_rate_bps"] == 2000
    assert out["tds_paise"] == 1_04_000_00
    assert out["tds_cess_paise"] == 4_000_00
    assert out["tds_nature_of_income"] == "fees_for_technical_services"


def test_the_bill_records_the_base_rate_and_the_total_separately():
    """tds_paise is the TOTAL withheld and tds_rate_bps the BASE rate, so on a
    s.195 bill they no longer satisfy taxable * rate / 10000 the way every
    resident-section bill does. Form 27Q asks for the rate tax was deducted at
    and reports surcharge and cess in their own columns."""
    out = _compute({"id": "v1", "pan": None, "residential_status": "non_resident",
                    "country_of_residence": "CH",
                    "section_195_nature_of_income": "royalty"})
    base = 5_00_000_00 * out["tds_rate_bps"] // 10000
    assert out["tds_paise"] > base, "surcharge and cess are on top of the base"
    assert out["tds_paise"] == base + out["tds_surcharge_paise"] + out["tds_cess_paise"]


def test_a_plain_import_from_a_supplier_with_no_pe_withholds_nothing():
    """The expensive mistake in the other direction: 20% on an ordinary import
    takes a fifth of the invoice for tax nobody owes. s.195 reaches only a sum
    chargeable under the Act — GE India Technology Centre v. CIT."""
    out = _compute({"id": "v1", "pan": None, "residential_status": "non_resident",
                    "country_of_residence": "CH",
                    "section_195_nature_of_income": "business_profits_no_pe",
                    "no_pe_declaration_on_file": True})
    assert out["tds_paise"] == 0
    assert out["tds_section"] == "195", "nil is an answer, not an absence of one"
    assert out["net_payable_paise"] == out["total_paise"]


def test_a_non_resident_with_no_nature_recorded_is_refused():
    """The refusal moved from the section to the payment: there is no rate in
    force without a nature of income."""
    from fastapi import HTTPException
    import pytest as _pytest
    with _pytest.raises(HTTPException) as e:
        _compute({"id": "v1", "pan": None, "residential_status": "non_resident",
                  "country_of_residence": "CH"})
    assert e.value.status_code == 422
    assert "NATURE" in e.value.detail


def test_a_trc_without_a_recorded_treaty_rate_stops_the_bill():
    """s.90(2) gives the assessee the more beneficial of Act and treaty. Using
    the Act rate here would over-deduct on a payment somebody has already
    established a treaty for."""
    from fastapi import HTTPException
    import pytest as _pytest
    with _pytest.raises(HTTPException) as e:
        _compute({"id": "v1", "pan": None, "residential_status": "non_resident",
                  "country_of_residence": "CH", "trc_on_file": True,
                  "section_195_nature_of_income": "royalty"})
    assert "treaty rate" in e.value.detail


def test_a_recorded_treaty_rate_is_applied_as_a_ceiling_on_the_whole_tax():
    """The bill path's half of the s.90(2) ceiling.

    This asserted Rs 52,000 — "10% + 4% cess on Rs 5,00,000" — which is the
    defect PUR-03 named, pinned as correct behaviour. A DTAA rate is a ceiling
    on the tax the agreement covers, and its own "Taxes covered" article brings
    surcharge and cess inside that, so nothing is added on top. Owner decision
    of 2026-09-09; docs/compliance/03-income-tax-and-tds.md s.5b.

    The cess is asserted at zero explicitly rather than left implied by the
    total, because that is the component this case actually moved.
    """
    out = _compute({"id": "v1", "pan": "AAGCP7788R",
                    "residential_status": "non_resident",
                    "country_of_residence": "CH", "trc_on_file": True,
                    "form_10f_on_file": True, "treaty_rate_bps": 1000,
                    "section_195_nature_of_income": "royalty"})
    assert out["tds_rate_bps"] == 1000
    assert out["tds_paise"] == 50_000_00, "10% of Rs 5,00,000, and nothing on top"
    assert out["tds_cess_paise"] == 0
    assert out["tds_surcharge_paise"] == 0


def test_no_pan_floors_a_treaty_rate_back_up_to_twenty_percent():
    """s.206AA overrides the agreement, and this is the ordering that makes it
    do so. Rule 37BC can lift the floor, but only on the payee's own
    particulars — a TRC alone is not enough, and this vendor has no country TIN
    or contact details on file."""
    out = _compute({"id": "v1", "pan": None, "residential_status": "non_resident",
                    "country_of_residence": "CH", "trc_on_file": True,
                    "form_10f_on_file": True, "treaty_rate_bps": 1000,
                    "section_195_nature_of_income": "royalty"})
    assert out["tds_rate_bps"] == 2000, "the treaty rate lost to the s.206AA floor"


def test_rule_37bc_particulars_restore_the_treaty_rate_without_a_pan():
    """s.206AA(7) with Rule 37BC: name, email, phone, address, TRC and the
    country TIN. All six, and royalty is one of the natures it covers."""
    out = _compute({"id": "v1", "pan": None, "residential_status": "non_resident",
                    "country_of_residence": "CH", "trc_on_file": True,
                    "form_10f_on_file": True, "treaty_rate_bps": 1000,
                    "tax_identification_number": "CHE-113.456.789",
                    "email": "ap@helvetica.ch", "phone": "+41 44 000 0000",
                    "address": "Bahnhofstrasse 1, Zurich",
                    "section_195_nature_of_income": "royalty"})
    assert out["tds_rate_bps"] == 1000


def test_a_non_resident_with_tds_switched_off_books_normally():
    """The refusal is aimed at an instruction the software cannot carry out,
    not at the bill. A foreign supplier's invoice is ordinary bookkeeping."""
    from domain.currency.document_currency import identity_currency
    from routers.purchase_bills import _compute_bill_lines_and_totals
    out = _compute_bill_lines_and_totals(
        lines_data=[{"description": "Design retainer", "quantity": 1,
                     "rate_paise": 5_00_000_00, "gst_rate": 0}],
        is_interstate=False,
        vendor={"id": "v1", "tds_applicable": False, "tds_section": "194J",
                "state_code": "27", "residential_status": "non_resident",
                "country_of_residence": "CH"},
        bill_date="2025-10-25", firm_id="f1",
        dc=identity_currency("2025-10-25"), db=None)
    assert out["tds_paise"] == 0
    assert out["total_paise"] == 5_00_000_00


# ── Reading one statement's rows back out ───────────────────────────────────

def test_the_register_can_be_read_as_one_statement_or_the_other(monkeypatch):
    """The register holds both, because they come from the same bills and the
    same deduction event. They are FILED apart, so a caller assembling either
    has to be able to ask for one — Rule 31A(1)(b)(ii) and (i)."""
    from repositories import tds_repository as repo

    rows = [
        {"id": "1", "firm_id": "f1", "client_id": "c1", "return_type": "26Q",
         "deductee_name": "Pinnacle", "tds_paise": 36000},
        {"id": "2", "firm_id": "f1", "client_id": "c1", "return_type": "27Q",
         "deductee_name": "Helvetica Design AG", "tds_paise": 50000,
         "country_of_residence": "CH"},
        # Written before migration 014's default landed: no return_type at all,
        # and it was a 26Q deduction.
        {"id": "3", "firm_id": "f1", "client_id": "c1",
         "deductee_name": "Legacy", "tds_paise": 1000},
    ]
    monkeypatch.setattr(repo, "MOCK_TDS_DEDUCTIONS", rows)
    monkeypatch.setattr(repo, "_USE_MOCK", True)

    def ids(return_type):
        return [r["id"] for r in repo.tds_repo.get_deductions(
            client_id="c1", firm_id="f1", return_type=return_type)]

    assert ids("27Q") == ["2"]
    assert ids("26Q") == ["1", "3"], (
        "a row predating the return_type default was a 26Q deduction and must "
        "not vanish from 26Q or appear in 27Q")
    assert ids(None) == ["1", "2", "3"], "no filter still means the whole register"


def test_a_return_type_the_column_cannot_hold_is_refused():
    """Passing '27B' would otherwise return an empty list, which reads as 'this
    client made no such deductions' rather than 'you asked for a form that does
    not exist'."""
    import inspect
    from routers import tds as m
    src = inspect.getsource(m.get_tds_deductions)
    assert '("24Q", "26Q", "27Q", "27EQ")' in src
    assert "422" in src


def test_omitting_the_filter_does_not_422_a_direct_caller():
    """FastAPI's Query default is a truthy object, not None, so a direct call
    that never asked for a filter would fail the return_type validation. Caught
    by tests/test_tds_repository.py before this shipped; pinned here because the
    next person to add a validated Query parameter meets the same trap."""
    from routers.tds import get_tds_deductions
    import inspect
    default = inspect.signature(get_tds_deductions).parameters["return_type"].default
    assert not isinstance(default, str) and bool(default), (
        "the premise of this test — the default is a truthy non-string")
    src = inspect.getsource(get_tds_deductions)
    assert "isinstance(return_type, str)" in src


# ── The payee class on the BILL path (migration 348) ─────────────────────────

def _refusal(vendor):
    """The 422 the bill path raises, or None if it computed."""
    from fastapi import HTTPException
    try:
        _compute(vendor)
        return None
    except HTTPException as e:
        return str(e.detail)


_NR = {"id": "v1", "residential_status": "non_resident",
       "country_of_residence": "CH", "section_195_nature_of_income": "royalty"}


def test_a_bill_refuses_when_the_payee_class_is_not_established():
    """The engine change and its remedy ship together, so this is what a CA
    sees until they record the class: a refusal naming what to do, not a
    withholding computed on a guessed ladder.

    The direction is why it refuses rather than defaulting. The boolean it
    replaced sent every non-company payee — and every payee with NO PAN, which
    is the ordinary non-resident case — into the foreign-company ladder at
    2%/5% instead of 10/15/25/37. That UNDER-deducts, and an under-deduction
    under s.195 disallows the whole expenditure under s.40(a)(i).
    """
    detail = _refusal({**_NR, "pan": None, "non_resident_payee_class": None})
    assert detail and "payee class has not been established" in detail
    assert "Foreign company" in detail, "name the ladders that ARE held"


def test_the_recorded_class_beats_the_one_derived_from_the_pan():
    """A PAN whose 4th character is C reads as a foreign company and computes.
    Recording something else must change the answer — here to a refusal, which
    is the unambiguous way to show the recorded value was read at all. Every
    class but "unknown" has a ladder in both years held since POST-A-722, so
    "unknown" is the recorded value that refuses."""
    assert _refusal({**_NR, "pan": "AAGCP7788R",
                     "non_resident_payee_class": None}) is None, (
        "the PAN's 4th character C is a foreign company, which has a ladder")
    detail = _refusal({**_NR, "pan": "AAGCP7788R",
                       "non_resident_payee_class": "unknown"})
    assert detail and "not been established" in detail, (
        "the recorded class must win over the derived one, the same precedence "
        "a per-vendor treaty rate has over the firm's country table")


def test_a_class_whose_ladder_is_not_held_refuses_rather_than_borrowing_one(monkeypatch):
    """A class is recordable — it is a true statement about the supplier — and
    not rateable in a year whose Part II ladder for it is not held. Refusing is
    the honest answer; borrowing the foreign-company ladder is exactly the
    defect. Both years held carry every ladder since POST-A-722, so the year is
    made to lack the firm's here."""
    from dataclasses import replace
    from domain.tds import section_195_rates as r195
    year = r195.RATES_BY_FY["2025-26"]
    monkeypatch.setitem(r195.RATES_BY_FY, "2025-26", replace(
        year, surcharge_by_class={k: v for k, v in year.surcharge_by_class.items() if k != "firm_llp"}))
    detail = _refusal({**_NR, "pan": "AAGFA7788R",
                       "non_resident_payee_class": "firm_llp"})
    assert detail and "does not hold Part II" in detail
    assert "Read the ladder" in detail, "say what would unblock it"
