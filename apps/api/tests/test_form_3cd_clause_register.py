"""Form 3CD (IT-11): the clause vocabulary, the register builder, and that
every derived clause in the service reuses an existing module rather than
re-deriving it.
"""
import ast
import uuid

import pytest

from domain.income_tax import form_3cd as f3cd
from tests.e2e_harness import FakeDB
from tests import stores


# ── The clause vocabulary itself ─────────────────────────────────────────────

def test_every_clause_has_a_unique_code():
    codes = [c.code for c in f3cd.CLAUSES]
    assert len(codes) == len(set(codes)), codes


def test_the_clause_order_matches_the_forms_own_numbering():
    """A CA reading this register against a printed 3CD must see the same
    order — a reshuffled vocabulary is worse than a missing one."""
    codes = [c.code for c in f3cd.CLAUSES]
    assert codes[:10] == ["1", "2", "3", "4", "5", "6", "7", "8", "8A", "9"]
    assert codes[-6:] == ["39", "40", "41", "42", "43", "44"]
    # 28 and 29 are omitted from the form but kept as placeholders so the
    # numbering is not silently missing a clause. 29A and 29B are clauses of
    # their own and stand: this test used to assert that 30 followed 29, which
    # pinned their absence (POST-A-732).
    assert "28" in codes and "29" in codes
    i28, i29 = codes.index("28"), codes.index("29")
    assert codes[i28 - 1] == "27" and codes[i29 + 1:i29 + 4] == ["29A", "29B", "30"]


def test_every_lettered_clause_the_stored_form_prints_is_on_the_register_and_no_other():
    """The stored form is the authority for which lettered clauses exist: the numbered ones run 1 to 44."""
    import re
    from pathlib import Path
    form = " ".join((Path(__file__).resolve().parents[3] / "docs/compliance/sources/income-tax/form-3cd.txt")
                    .read_text(encoding="utf-8").split())
    printed = re.findall(r"\[?\b(\d{1,2}[A-C])\.", form)
    assert printed == ["8A", "29A", "29B", "30A", "30B", "30C", "36A", "36B"]
    codes = [c.code for c in f3cd.CLAUSES]
    assert [c for c in codes if not c.isdigit()] == printed
    assert [c for c in codes if c.isdigit()] == [str(n) for n in range(1, 45)]
    # the three numbers the form prints as omitted, and by which rules
    assert "28. & 29." in form and "Omitted by the IT (Eighth Amdt.) Rules, 2025, w.e.f. 1-4-2025" in form
    assert "36. [***]" in form and "Omitted by the IT (Eighth Amdt.) Rules, 2021, w.e.f. 1-4-2021" in form
    by = {c.code: c for c in f3cd.CLAUSES}
    assert "2025" in by["28"].heading and "2025" in by["29"].heading and "2021" in by["36"].heading


def test_a_heading_says_what_the_stored_form_says_and_no_more():
    """The headings that said something the form does not, each held to the form's own words (POST-A-732)."""
    from pathlib import Path
    form = " ".join((Path(__file__).resolve().parents[3] / "docs/compliance/sources/income-tax/form-3cd.txt")
                    .read_text(encoding="utf-8").split())
    by = {c.code: c for c in f3cd.CLAUSES}
    # 8A names section 115BAE and asks nothing about an earlier year
    assert "115BAD/ 115BAE" in form and by["8A"].heading.endswith("115BAD/115BAE") and "earlier" not in by["8A"].heading
    # 19: four sections left the form on 1-4-2025, and 35AD is on it
    for gone in ("32AC", "32AD", "35AC", "35CCB"):
        assert f'"{gone}" omitted by the IT (Eighth Amdt.) Rules, 2025' in form and gone not in by["19"].heading
    assert "35AD" in by["19"].heading and "any other relevant section" in by["19"].heading
    # 21 has no limb for sections 269SS and 269T (clause 31 does); it has contingent liabilities, section 14A and 36(1)(iii)
    assert "269" not in by["21"].heading and "§14A" in by["21"].heading
    assert "particulars of any liability of a contingent nature" in form and "inadmissible under the proviso to section 36(1)(iii)" in form
    # 22 is section 23 of the MSMED Act (section 16 charges the interest; section 23 disallows it) and section 15's amounts
    assert "missible under section 23 of the Micro," in form and "as referred to in section 15 of the MSMED Act" in form
    assert "§23 of the MSMED Act" in by["22"].heading and "§16" not in by["22"].heading and "§15" in by["22"].heading
    # 26: the return's due date is not the test for section 43B(h)
    assert "(for clauses other than clause (h) of section 43B)" in form and "§43B(h)" in by["26"].heading
    # 29A and 29B
    assert "referred to in clause (ix) of sub-section (2) of section 56" in form and "§56(2)(ix)" in by["29A"].heading
    assert "referred to in clause (x) of sub-section (2) of section 56" in form and "§56(2)(x)" in by["29B"].heading
    # 31: the limits are each section's own (section 269ST's is two lakh rupees), so no single figure is named
    assert "20,000" not in by["31"].heading and "exceeding the limit specified in section 269ST" in form
    # 41 names the Wealth-tax Act, 1957 as the form does, without calling it repealed
    assert "Income-tax Act, 1961 and Wealth-tax Act, 1957" in form and "repealed" not in by["41"].heading


def test_a_derivable_clause_names_no_manual_reason():
    for c in f3cd.CLAUSES:
        if c.derivable:
            assert c.manual_reason is None, c.code
        else:
            assert c.manual_reason, f"clause {c.code} has no reason recorded"


def test_derivable_codes_matches_the_clauses_flag():
    assert f3cd.DERIVABLE_CODES == tuple(
        c.code for c in f3cd.CLAUSES if c.derivable)


def test_the_eleven_clauses_this_product_answers():
    """Pinned so a change to which clauses are derivable is a deliberate
    edit, not a silent drift as modules are added or removed."""
    assert set(f3cd.DERIVABLE_CODES) == {
        "8", "14", "18", "22", "26", "32", "33", "34", "35", "40", "44",
    }


# ── build_register ───────────────────────────────────────────────────────────

def test_build_register_covers_every_clause_exactly_once():
    reg = f3cd.build_register(client_id="c1", financial_year="2025-26", derived={})
    assert len(reg.clauses) == len(f3cd.CLAUSES)
    assert reg.manual_count == len(f3cd.CLAUSES)
    assert reg.derived_count == 0


def test_a_resolved_derived_clause_counts_as_derived():
    reg = f3cd.build_register(
        client_id="c1", financial_year="2025-26",
        derived={"22": ({"interest_paise": 500}, "test source")})
    by_code = {c.code: c for c in reg.clauses}
    assert by_code["22"].derived is True
    assert by_code["22"].value == {"interest_paise": 500}
    assert reg.derived_count == 1


def test_a_derivable_clause_with_no_value_is_not_counted_as_derived():
    """A derivable clause this call could not resolve reads as manual, not as
    a silently-zero derived answer."""
    reg = f3cd.build_register(
        client_id="c1", financial_year="2025-26",
        derived={"18": (None, "could not compute")})
    by_code = {c.code: c for c in reg.clauses}
    assert by_code["18"].derived is False
    assert by_code["18"].value is None
    assert reg.derived_count == 0


def test_a_non_derivable_clause_carries_its_own_reason_by_default():
    reg = f3cd.build_register(client_id="c1", financial_year="2025-26", derived={})
    by_code = {c.code: c for c in reg.clauses}
    definition = {c.code: c for c in f3cd.CLAUSES}
    assert by_code["31"].note == definition["31"].manual_reason


def test_a_manual_entry_from_the_ca_is_carried_through_but_never_marked_derived():
    """`manual` is a SEPARATE channel from `derived` precisely so a CA's own
    note can never come back looking like a computed figure — the exact bug
    that would make a saved textarea entry render read-only next time the
    register opens."""
    reg = f3cd.build_register(
        client_id="c1", financial_year="2025-26", derived={},
        manual={"31": "Recorded: no such loans this year."})
    by_code = {c.code: c for c in reg.clauses}
    assert by_code["31"].value == "Recorded: no such loans this year."
    assert by_code["31"].derived is False
    assert reg.derived_count == 0
    assert reg.manual_count == len(f3cd.CLAUSES)


def test_a_manual_entry_cannot_masquerade_as_derived_for_a_derivable_clause():
    """Even where the code IS one this product can derive, a value supplied
    only through `manual` (never `derived`) must not count as computed."""
    reg = f3cd.build_register(
        client_id="c1", financial_year="2025-26", derived={},
        manual={"14": "fifo, per the CA"})
    by_code = {c.code: c for c in reg.clauses}
    assert by_code["14"].derived is False
    assert by_code["14"].value == "fifo, per the CA"


# ── Reuse discipline: the service must not re-derive a rule it can call ─────

def _service_source() -> str:
    with open("services/form_3cd_service.py") as f:
        return f.read()


@pytest.mark.parametrize("must_import", [
    "from services.msme_43bh_service import for_financial_year",
    "from services.section_32_service import section_32_service",
    "from domain.income_tax.computation_workspace import list_bf_losses",
    "from domain.accounting.opening_documents import without_carried_over",
])
def test_the_service_reuses_the_existing_module_rather_than_reimplementing(must_import):
    assert must_import in _service_source()


def test_the_service_never_recomputes_msmed_interest_or_43bh_disallowance():
    """These two rules are elaborate (compound interest with monthly rests;
    fifteen/forty-five day agreements; goods-receipt acceptance dates) and
    this codebase has exactly one implementation of each. A second one here
    would be the defect CLAUDE.md's `domain/recurrence.py` bullet warns about."""
    tree = ast.parse(_service_source())
    names = {n.id for node in ast.walk(tree) for n in ast.walk(node)
             if isinstance(n, ast.Name)}
    # Neither module's own internal helpers should be reachable by name here —
    # only the public entry point each already exposes.
    assert "late_amounts" not in names
    assert "compound_interest_paise" not in names


# ── The service, against the shared in-memory double ────────────────────────

FIRM = str(uuid.uuid4())
CLIENT = str(uuid.uuid4())


def _seed_basics(db: FakeDB):
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM,
                        "inventory_costing_method": "fifo"})


def test_clause_14_reads_the_clients_own_costing_policy():
    from services.form_3cd_service import _clause_14
    db = FakeDB()
    _seed_basics(db)
    value, note = _clause_14(db, FIRM, CLIENT)
    assert value == "fifo"
    assert "inventory_costing_method" in note


def test_clause_14_defaults_to_weighted_average_when_unrecorded():
    from services.form_3cd_service import _clause_14
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM})
    value, note = _clause_14(db, FIRM, CLIENT)
    assert value == "weighted_average"
    assert "No policy is recorded" in note


def test_clause_8_names_the_gap_when_no_tax_audit_row_exists():
    from services.form_3cd_service import _clause_8
    db = FakeDB()
    value, note = _clause_8(db, FIRM, CLIENT, "2025-26", nature="business")
    assert value is None
    assert "No Tax Audit tracker entry" in note


def test_clause_8_names_the_gap_when_nature_is_not_supplied():
    from services.form_3cd_service import _clause_8
    db = FakeDB()
    db.seed("tax_audits", {"firm_id": FIRM, "client_id": CLIENT,
                           "financial_year": "2025-26",
                           "turnover_paise": 5_00_00_000_00,
                           "form_type": "3CB-3CD"})
    value, note = _clause_8(db, FIRM, CLIENT, "2025-26", nature=None)
    assert value is None
    assert "never inferred from the amount" in note


def test_clause_8_resolves_when_both_facts_are_present():
    from services.form_3cd_service import _clause_8
    db = FakeDB()
    db.seed("tax_audits", {"firm_id": FIRM, "client_id": CLIENT,
                           "financial_year": "2025-26",
                           "turnover_paise": 5_00_00_000_00,
                           "form_type": "3CB-3CD"})
    value, note = _clause_8(db, FIRM, CLIENT, "2025-26", nature="business")
    assert value is not None
    assert value["clause"] == "44AB(a)"


def test_clause_32_names_the_gap_and_the_untested_limbs_even_with_no_rows():
    from services.form_3cd_service import _clause_32
    db = FakeDB()
    value, note = _clause_32(db, FIRM, CLIENT, "2025-26")
    assert value == []
    assert "§79" in note and "§73" in note


def test_clause_32_reads_brought_forward_losses():
    """`domain.income_tax.computation_workspace.list_bf_losses` resolves its
    OWN store (the mock-mode dict in-process, or its own Supabase client
    against `brought_forward_losses` in production) rather than taking a
    `db` argument — so this seeds through the module's own writer,
    `create_bf_loss`, the way IT-10's own tests do, rather than through the
    unrelated FakeDB `_clause_32` is otherwise given."""
    from services.form_3cd_service import _clause_32
    from domain.income_tax.computation_workspace import create_bf_loss
    create_bf_loss(FIRM, CLIENT, "2024-25", "business", 10_00_000_00,
                   "2032-33", created_by="tester")
    db = FakeDB()
    value, note = _clause_32(db, FIRM, CLIENT, "2025-26")
    assert len(value) == 1
    assert value[0]["nature_of_loss"] == "Business loss"
    assert value[0]["amount_as_returned_paise"] == 10_00_000_00
    assert value[0]["carried_into_the_year_paise"] == 10_00_000_00
    assert value[0]["remaining_after_the_latest_return_paise"] == 10_00_000_00
    assert value[0]["amount_as_assessed"].startswith("No assessment is recorded")
    assert "columns (5) and (6)" in note.lower()


def test_clause_32_names_a_loss_in_words_and_says_when_it_has_no_limit_of_time():
    """§32(2) sets no period, so the row says so; an unrecorded last year of another kind stays blank and is never read as "no limit"."""
    from services.form_3cd_service import _clause_32_row
    base = {"assessment_year": "2024-25", "original_amount_paise": 5_00_000_00, "remaining_amount_paise": 5_00_000_00}
    dep = _clause_32_row({**base, "loss_type": "unabsorbed_depreciation", "expiry_assessment_year": None}, "2025-26")
    assert (dep["nature_of_loss"], dep["expiry_assessment_year"]) == ("Unabsorbed depreciation", "No limit of time")
    spec = _clause_32_row({**base, "loss_type": "speculation", "expiry_assessment_year": "2028-29"}, "2025-26")
    assert (spec["nature_of_loss"], spec["expiry_assessment_year"]) == ("Speculation loss", "2028-29")
    assert _clause_32_row({**base, "loss_type": "other", "expiry_assessment_year": None}, "2025-26")["expiry_assessment_year"] is None


def test_clause_32_is_the_position_at_the_start_of_the_reported_year_and_states_the_assessment():
    """POST-A-367 item (1): Form 3CD clause 32(a) columns (4) and (7), read with the ICAI Guidance Note on Tax Audit (Revised 2023),
    para 62.1. The figure carried into the year counts only the uses of EARLIER years, so a later year's return does not change this
    year's report (it used to print the position after the latest return), and an assessment is stated with its order."""
    from services.form_3cd_service import _clause_32
    from domain.income_tax.computation_workspace import create_bf_loss
    stores.BROUGHT_FORWARD_LOSSES.clear()          # the in-process store outlives a test, and the test above left a loss in it
    row = create_bf_loss(FIRM, CLIENT, "2023-24", "business", 10_00_000_00, "2031-32", created_by="tester")
    stored = stores.BROUGHT_FORWARD_LOSSES[row["id"]]
    stored.update({
        "utilisations": {"F-24": {"financial_year": "2024-25", "amount_paise": 3_00_000_00, "return_type": "original"},
                         "F-26": {"financial_year": "2026-27", "amount_paise": 2_00_000_00, "return_type": "original"}},
        "utilized_amount_paise": 5_00_000_00, "remaining_amount_paise": 5_00_000_00,
        "assessed_amount_paise": 8_00_000_00, "assessment_order_reference": "s.143(3) order dated 12-03-2025",
    })
    value, _note = _clause_32(FakeDB(), FIRM, CLIENT, "2025-26")
    [r] = value
    assert r["carried_into_the_year_paise"] == 7_00_000_00, "FY 2026-27's use came after the year reported and must not count"
    assert r["earlier_years_counted"] == "FY 2024-25"
    assert r["remaining_after_the_latest_return_paise"] == 5_00_000_00
    assert r["amount_as_assessed_paise"] == 8_00_000_00 and r["assessment_order"] == "s.143(3) order dated 12-03-2025"
    assert "amount_as_assessed" not in r
    stores.BROUGHT_FORWARD_LOSSES.clear()


def test_clause_44_splits_by_vendor_gst_registration_status():
    from services.form_3cd_service import _clause_44
    db = FakeDB()
    v_reg = db.seed("vendors", {"firm_id": FIRM, "gst_registration_status": "registered"})
    v_unreg = db.seed("vendors", {"firm_id": FIRM, "gst_registration_status": "unregistered"})
    v_unknown = db.seed("vendors", {"firm_id": FIRM})
    db.seed("purchase_bills", {
        "firm_id": FIRM, "client_id": CLIENT, "vendor_id": v_reg["id"],
        "total_paise": 1_00_000_00, "status": "received",
        "bill_date": "2025-06-15", "is_opening": False,
    })
    db.seed("purchase_bills", {
        "firm_id": FIRM, "client_id": CLIENT, "vendor_id": v_unreg["id"],
        "total_paise": 50_000_00, "status": "received",
        "bill_date": "2025-07-20", "is_opening": False,
    })
    db.seed("purchase_bills", {
        "firm_id": FIRM, "client_id": CLIENT, "vendor_id": v_unknown["id"],
        "total_paise": 20_000_00, "status": "received",
        "bill_date": "2025-08-01", "is_opening": False,
    })
    # Outside the financial year — must not be counted.
    db.seed("purchase_bills", {
        "firm_id": FIRM, "client_id": CLIENT, "vendor_id": v_reg["id"],
        "total_paise": 9_999_00, "status": "received",
        "bill_date": "2024-01-01", "is_opening": False,
    })
    # Cancelled — must not be counted.
    db.seed("purchase_bills", {
        "firm_id": FIRM, "client_id": CLIENT, "vendor_id": v_reg["id"],
        "total_paise": 9_999_00, "status": "cancelled",
        "bill_date": "2025-09-01", "is_opening": False,
    })
    # An opening/carried-over bill — must not be counted (ACC-14's rule).
    db.seed("purchase_bills", {
        "firm_id": FIRM, "client_id": CLIENT, "vendor_id": v_reg["id"],
        "total_paise": 9_999_00, "status": "received",
        "bill_date": "2025-09-02", "is_opening": True,
    })
    value, note = _clause_44(db, FIRM, CLIENT, "2025-26")
    assert value["registered_paise"] == 1_00_000_00
    assert value["unregistered_paise"] == 50_000_00
    assert value["unrecorded_paise"] == 20_000_00
    assert value["total_expenditure_paise"] == 1_70_000_00
    assert "opening" in note.lower() or "carried-over" in note.lower()


def test_clause_34_groups_tds_deductions_by_section():
    """Deposited is what the CHALLAN REGISTER covers (the deductions below carry no `status` and no `challan_no`, as a deduction
    a purchase bill wrote never does): a challan of Rs 2,000 for 194C in the quarter pays the first 194C deduction in full and
    leaves the second."""
    from services.form_3cd_service import _clause_34
    db = FakeDB()
    db.seed("client_statutory_identity", {"firm_id": FIRM, "client_id": CLIENT,
                                          "tan": "MUMB12345A"})
    db.seed("tds_deductions", {
        "firm_id": FIRM, "client_id": CLIENT, "section": "194C",
        "payment_amount_paise": 1_00_000_00, "tds_paise": 2_000_00,
        "transaction_date": "2025-05-10",
    })
    db.seed("tds_deductions", {
        "firm_id": FIRM, "client_id": CLIENT, "section": "194C",
        "payment_amount_paise": 50_000_00, "tds_paise": 1_000_00,
        "transaction_date": "2025-06-10",
    })
    db.seed("tds_deductions", {
        "firm_id": FIRM, "client_id": CLIENT, "section": "194J",
        "payment_amount_paise": 20_000_00, "tds_paise": 2_000_00,
        "transaction_date": "2025-07-10",
    })
    db.seed("tds_challans", {"firm_id": FIRM, "client_id": CLIENT, "section": "194C", "challan_no": "C1",
                             "financial_year": "2025-26", "quarter": "Q1", "tds_paise": 2_000_00,
                             "surcharge_paise": 0, "payment_date": "2025-06-07"})
    db.seed("tds_challans", {"firm_id": FIRM, "client_id": CLIENT, "section": "194J", "challan_no": "C2",
                             "financial_year": "2025-26", "quarter": "Q2", "tds_paise": 2_000_00,
                             "surcharge_paise": 0, "payment_date": "2025-08-07"})
    value, note = _clause_34(db, FIRM, CLIENT, "2025-26")
    assert value["tan"] == "MUMB12345A"
    by_section = {r["section"]: r for r in value["by_section"]}
    assert by_section["194C"]["total_amount_paise"] == 1_50_000_00
    assert by_section["194C"]["total_tds_deducted_paise"] == 3_000_00
    assert by_section["194C"]["total_tds_deposited_paise"] == 2_000_00
    assert by_section["194C"]["tax_deducted_not_deposited_paise"] == 1_000_00
    assert by_section["194J"]["total_tds_deposited_paise"] == 2_000_00
    assert by_section["194J"]["tax_deducted_not_deposited_paise"] == 0
    assert value["challans_read"] == 2
    assert "SIMPLIFIED" in note and "CHALLAN REGISTER" in note


# ── The build() entry point and the manual-clause store ─────────────────────

def test_build_returns_every_clause_and_reads_a_saved_manual_entry():
    from services.form_3cd_service import build, save_manual_clauses
    db = FakeDB()
    _seed_basics(db)
    save_manual_clauses(db, FIRM, CLIENT, "2025-26",
                        {"31": "No such loans this year."}, status="review")
    out = build(db, FIRM, CLIENT, "2025-26")
    assert len(out["clauses"]) == len(f3cd.CLAUSES)
    assert out["checklist_status"] == "review"
    by_code = {c["code"]: c for c in out["clauses"]}
    assert by_code["31"]["value"] == "No such loans this year."


def test_a_manual_entry_never_shadows_a_derived_clause():
    """A note saved against a clause the service CAN derive must not hide the
    live figure the next time the register is built."""
    from services.form_3cd_service import build, save_manual_clauses
    db = FakeDB()
    _seed_basics(db)
    save_manual_clauses(db, FIRM, CLIENT, "2025-26",
                        {"14": "the CA's own stale note"}, status="draft")
    out = build(db, FIRM, CLIENT, "2025-26")
    by_code = {c["code"]: c for c in out["clauses"]}
    # clause 14 is derivable and resolved (inventory_costing_method='fifo'
    # from _seed_basics), so it must show the LIVE figure, not the stale note.
    assert by_code["14"]["value"] == "fifo"


def test_save_manual_clauses_upserts_rather_than_duplicating():
    from services.form_3cd_service import save_manual_clauses
    db = FakeDB()
    save_manual_clauses(db, FIRM, CLIENT, "2025-26", {"31": "first"})
    save_manual_clauses(db, FIRM, CLIENT, "2025-26", {"31": "second"})
    rows = [r for r in db.rows("tax_audit_checklists")
            if r["firm_id"] == FIRM and r["client_id"] == CLIENT]
    assert len(rows) == 1
    assert rows[0]["clauses_json"]["31"] == "second"
