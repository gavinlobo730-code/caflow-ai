"""The GSTR-9 filing demo — the annual return walk-through, held to the
framework rules (tests/test_filing_demo_framework.py scans the module for
writes automatically; this file pins what the flow itself must teach).

WHAT IS SPECIFIC TO GSTR-9 AND PINNED HERE
    - The demo is gated on the DRAFT ROW EXISTING, not on a status: GSTR-9
      drafts only ever hold status 'draft' (there is no GSTR-9 status
      endpoint), and they live in the gstr1_returns store with
      return_type='gstr9' (migration 053).
    - The annual picture is derived from at most 24 monthly return HEADER
      rows via the pure helper gst_return_service.gstr9_summary_from_returns
      — "filed" means status 'submitted', nothing weaker.
    - The Rule 80(1) precondition (all GSTR-1/GSTR-3B filed first) is SHOWN,
      never a refusal — the demo teaches what the portal would block.
    - The §37(3)/§39(9)/§16(4) early-closure warning appears in EVERY run:
      furnishing GSTR-9 shuts the correction window at the earlier of
      30 November or the filing date (compliance_engine.
      correction_window_closes is the authority the module cites).

Also here: the list_returns return_type filter. GSTR-9 rows share
gstr1_returns with the monthly statements, and without the filter they leaked
into GSTR1Tab's list as monthly returns with an 'FY2025-26' period.
"""
from __future__ import annotations

from pathlib import Path

import pytest

import routers.gst_workspace as gw
from services.filing_demo import gstr9
from services.gst_return_service import (
    gstr9_fy_periods,
    gstr9_summary_from_returns,
)
from tests.e2e_harness import FakeDB
from tests import stores

FIRM = "FIRM-A"
CLIENT = "CLI"
ITS_CLIENTS = {FIRM: [CLIENT]}
FY = "2025-26"
GSTIN = "27ABCDE1234F1Z5"

FY_PERIODS = ["042025", "052025", "062025", "072025", "082025", "092025",
              "102025", "112025", "122025", "012026", "022026", "032026"]

# Per filed month, so FY totals are an exact integer-paise multiple.
MONTH_TAXABLE = 1_00_000_00
MONTH_IGST = 9_000_00
MONTH_CGST = 4_500_00
MONTH_SGST = 4_500_00
MONTH_CESS = 100_00


def _month_g1(period: str, status: str) -> dict:
    return {"id": f"G1-{period}", "firm_id": FIRM, "client_id": CLIENT,
            "period": period, "gstin": GSTIN, "status": status,
            "return_type": "gstr1",
            "total_taxable_paise": MONTH_TAXABLE,
            "total_igst_paise": MONTH_IGST, "total_cgst_paise": MONTH_CGST,
            "total_sgst_paise": MONTH_SGST, "total_cess_paise": MONTH_CESS}


def _db(all_filed: bool = False, **draft_overrides) -> FakeDB:
    """A GSTR-9 draft plus the year's monthly headers.

    Default scenario: GSTR-1 filed Apr 2025..Jan 2026 (10 months), Feb 2026
    saved but only a draft, Mar 2026 never saved; GSTR-3B filed Apr..Feb (11
    months), Mar 2026 never saved. all_filed=True files all 24.
    """
    db = FakeDB()
    draft = {"id": "R9", "firm_id": FIRM, "client_id": CLIENT,
             "return_type": "gstr9", "period": f"FY{FY}",
             "financial_year": FY, "gstin": GSTIN, "status": "draft",
             "total_taxable_paise": 12_00_000_00, "total_igst_paise": 1_08_000_00,
             "total_cgst_paise": 54_000_00, "total_sgst_paise": 54_000_00,
             "total_tax_paise": 2_16_000_00}
    draft.update(draft_overrides)
    db.seed("gstr1_returns", draft)
    for i, p in enumerate(FY_PERIODS):
        if all_filed:
            g1_status, seed_g3b = "submitted", "submitted"
        elif i < 10:
            g1_status, seed_g3b = "submitted", "submitted"
        elif i == 10:  # Feb 2026: GSTR-1 only drafted, GSTR-3B filed
            g1_status, seed_g3b = "draft", "submitted"
        else:  # Mar 2026: neither saved
            g1_status, seed_g3b = None, None
        if g1_status:
            db.seed("gstr1_returns", _month_g1(p, g1_status))
        if seed_g3b:
            db.seed("gstr3b_returns",
                    {"id": f"G3-{p}", "firm_id": FIRM, "client_id": CLIENT,
                     "period": p, "gstin": GSTIN, "status": seed_g3b})
    return db


def _build(db=None, ref=None):
    return gstr9.build(db or _db(), FIRM, CLIENT,
                       {"return_id": "R9"} if ref is None else ref)


# ── Rule 2: the envelope is honest ──────────────────────────────────────────

def test_envelope_is_honest():
    out = _build()
    assert out["simulated"] is True
    assert out["filed"] is False
    assert out["acknowledgement"].startswith("SIM-NOT-FILED-GSTR9-")
    assert "nothing has been filed" in out["disclaimer"]
    assert out["real_channel"]["software_permitted"] is False, (
        "GSTN filing needs a GSP; claiming software may file GSTR-9 today "
        "would teach a CA something false")
    assert out["flow"] == "gstr9"
    assert f"FY {FY}" in out["subtitle"]


# ── The portal's sequence ───────────────────────────────────────────────────

def test_follows_the_portal_sequence_with_months_missing():
    """summary → the annual-return package (9 and 9C) → month table → the nil
    question (manual step 9) → precondition warning (months missing) →
    downloads, the tiles and the offline utility (parts B and C) →
    compute liabilities, late fee and preview (manual step 25, FAQs 36-37) →
    correction-window warning → declaration → signature → otp → transmit →
    result. No payment stage for further tax: the GSTR-9 FAQs (37) put it
    after filing, through DRC-03, and the walk-through says so rather than
    pretending to include it."""
    out = _build()
    kinds = [s["kind"] for s in out["stages"]]
    assert kinds == ["summary", "table", "table", "table", "warning", "table", "table", "table", "table",
                     "warning", "declaration", "signature", "otp", "transmit",
                     "result"]


def test_all_filed_drops_the_precondition_but_never_the_window_warning():
    """The early-closure warning is the one thing this demo exists to teach,
    so it survives a perfectly-filed year; only the Rule 80(1) precondition
    warning is conditional."""
    out = _build(_db(all_filed=True))
    kinds = [s["kind"] for s in out["stages"]]
    assert kinds == ["summary", "table", "table", "table", "table", "table", "table", "table", "warning",
                     "declaration", "signature", "otp", "transmit", "result"]
    warning = next(s for s in out["stages"] if s["kind"] == "warning")
    assert "whichever is EARLIER" in warning["text"]
    assert "30 November 2026" in warning["text"], (
        "FY 2025-26's statutory outer limit, quoted from "
        "compliance_engine.november_30_cutoff(2026)")
    assert "§37(3)" in warning["text"] and "§16(4)" in warning["text"]


def test_the_precondition_names_the_missing_months_and_does_not_refuse():
    """A draft GSTR-1 is prepared, not filed — Feb 2026 must be listed as
    missing alongside the never-saved Mar 2026."""
    out = _build()
    warnings = [s for s in out["stages"] if s["kind"] == "warning"]
    precondition, window = warnings[0], warnings[1]
    assert "GSTR-1 for Feb 2026, Mar 2026" in precondition["text"]
    assert "GSTR-3B for Mar 2026" in precondition["text"]
    assert "stops here" in precondition["text"]
    assert "whichever is EARLIER" in window["text"]


# ── The figures ─────────────────────────────────────────────────────────────

def test_figures_are_the_filed_months_own_paise_exact():
    """FY totals come from the ten FILED GSTR-1 headers only — the Feb 2026
    draft's figures must not leak in (draft figures can still change; the
    portal auto-populates from what was FILED)."""
    out = _build()
    by_label = {f["label"]: f for f in out["stages"][0]["figures"]}
    assert by_label["Taxable value (filed GSTR-1)"]["paise"] == 10 * MONTH_TAXABLE
    assert by_label["IGST"]["paise"] == 10 * MONTH_IGST
    assert by_label["CGST"]["paise"] == 10 * MONTH_CGST
    assert by_label["SGST"]["paise"] == 10 * MONTH_SGST
    assert by_label["Cess"]["paise"] == 10 * MONTH_CESS
    assert by_label["GSTR-1 filed"]["text"] == "10 of 12 months"
    assert by_label["GSTR-3B filed"]["text"] == "11 of 12 months"


def test_month_table_is_twelve_rows_april_first():
    out = _build()
    table = next(s for s in out["stages"]
                 if s.get("title") == "Month-wise filing status")
    assert table["columns"] == ["Month", "GSTR-1", "GSTR-3B"]
    assert len(table["rows"]) == 12
    assert table["rows"][0][0]["text"] == "Apr 2025"
    assert table["rows"][-1][0]["text"] == "Mar 2026"
    assert table["rows"][0][1]["text"] == "Filed"
    assert table["rows"][10][1]["text"] == "draft", (
        "a saved-but-unfiled month shows its real status, not 'Filed'")
    assert table["rows"][11][1]["text"] == "Not filed"
    assert table["rows"][11][2]["text"] == "Not filed"


def test_statutory_copy_names_the_due_date_and_the_optionality():
    """CGST Act §44 (due 31 December following the FY — compliance_engine.
    gstr9_due_date), §47(2) (late fee), and the proviso to §44(1)
    (₹2 crore optionality notifications)."""
    out = _build()
    note = out["stages"][0]["note"]
    assert "due 31 December 2026" in note
    assert "₹2 crore" in note
    assert "§47(2)" in note
    result = next(s for s in out["stages"] if s["kind"] == "result")
    assert any("31 December 2026" in t for t in result["truth"])


# ── The annual return is up to TWO forms ────────────────────────────────────

def test_the_package_stage_carries_gstr9c_and_the_three_bands():
    """CGST Rule 80: above ₹5 crore aggregate turnover the annual return also
    needs the self-certified reconciliation in FORM GSTR-9C, filed ALONG WITH
    GSTR-9 and by the same date. A walk-through that shows only GSTR-9 tells
    a CA with a ₹5-crore client that they are finished when they are not."""
    out = _build()
    package = next(s for s in out["stages"]
                   if s.get("title") == "The annual return is up to two forms")
    assert package["columns"] == [
        "Aggregate turnover in the FY", "GSTR-9", "GSTR-9C"]
    bands = [r[0]["text"] for r in package["rows"]]
    assert bands == ["Up to ₹2 crore", "Over ₹2 crore, up to ₹5 crore",
                     "Over ₹5 crore"]
    # Notification 15/2025-Central Tax: exempt from FY 2024-25 onwards, read 12-12-2026 (POST-A-630).
    assert package["rows"][0][1]["text"].startswith("Exempt from FY 2024-25 onwards")
    assert "15/2025" in package["rows"][0][1]["text"]
    assert package["rows"][0][2]["text"] == "Not required"
    assert package["rows"][2][2]["text"].startswith("Mandatory")
    # Circular 246/03/2025-GST: the §47(2) late fee attaches to the COMPLETE
    # annual return, so GSTR-9 on time with 9C outstanding is still late.
    assert "246/03/2025-GST" in package["note"]
    assert "self-certified" in package["note"].lower(), (
        "GSTR-9C stopped being a CA/CMA certification in 2021; calling it an "
        "audit would sell work the law no longer requires")


def test_the_package_stage_refuses_to_place_this_client_in_a_band():
    """Aggregate turnover under §2(6) is PAN-level and all-India and takes in
    exempt and non-taxable supplies. The taxable value this demo totals from
    ONE registration's GSTR-1s is a different number, so the bands are shown
    and the client is not placed in one — the same refusal the rest of the
    package makes everywhere it lacks a fact."""
    out = _build()
    package = next(s for s in out["stages"]
                   if s.get("title") == "The annual return is up to two forms")
    assert "§2(6)" in package["note"]
    assert "cannot decide it" in package["note"]
    # And nothing anywhere in the stage asserts which band applies.
    assert "this client" not in str(package["rows"])


def test_the_window_warning_also_carries_the_three_year_bar():
    """CGST §44(2) bars GSTR-9 itself three years past its due date, which is
    a different failure from the correction window closing — and the annual
    return is exactly the form left unfiled for years."""
    from services.filing_demo import common
    warnings = [s for s in _build()["stages"] if s["kind"] == "warning"]
    window = warnings[-1]
    assert "THREE YEARS" in window["text"]
    assert window["text"].endswith(common.THREE_YEAR_BAR.rstrip())


def test_the_flow_says_what_changes_when_filing_is_real():
    """And says it honestly: GSTR-9 is the flow a GSP changes least, because
    the work is the reconciliation and not the upload. A roadmap note that
    oversold this one would be the easiest place to do it."""
    note = _build()["when_this_is_real"]
    assert "GST Suvidha Provider" in note or "GSP" in note
    assert "reconciliation" in note


# ── Declaration and signature ceremony ──────────────────────────────────────

def test_declaration_is_the_forms_own_wording():
    """FORM GSTR-9's verification, verbatim — including the anti-profiteering
    rider (§171) that GSTR-1's declaration does not carry."""
    out = _build()
    decl = next(s for s in out["stages"] if s["kind"] == "declaration")
    assert "solemnly affirm and declare" in decl["text"]
    assert ("benefit thereof has been/will be passed on to the recipient "
            "of supply") in decl["text"]
    assert "taxpayer's signatory" in decl["note"], (
        "whose signature this is — the one thing every demo must teach")


def test_signature_methods_evc_takes_otp_dsc_does_not():
    out = _build()
    methods = {m["key"]: m for s in out["stages"] if s["kind"] == "signature"
               for m in s["methods"]}
    assert methods["evc"]["otp"] is True
    assert methods["dsc"]["otp"] is False
    # One otp stage for the EVC route; the wizard skips it for DSC.
    assert [s["kind"] for s in out["stages"]].count("otp") == 1


def test_result_specimen_never_travels_without_its_note():
    out = _build()
    result = next(s for s in out["stages"] if s["kind"] == "result")
    assert len(result["specimen"]) == 15
    assert result["specimen"].startswith("AA27"), (
        "GSTN ARN shape, state code from the GSTIN")
    assert "SPECIMEN" in result["specimen_note"]
    assert "not issued" in result["specimen_note"]
    assert any("Nothing was filed" in t for t in result["truth"])
    assert any("correction window" in t for t in result["truth"]), (
        "the result must say the window is untouched — the demo just spent a "
        "whole warning stage on it")


# ── Refusals: answers, not incidents ────────────────────────────────────────

def test_a_missing_ref_is_an_answer():
    with pytest.raises(ValueError, match="return_id"):
        _build(ref={})


def test_an_unknown_return_is_an_answer():
    with pytest.raises(ValueError, match="not found"):
        _build(ref={"return_id": "NOPE"})


def test_a_monthly_gstr1_row_is_refused_by_name():
    """Walking a monthly statement through an annual return ceremony would
    teach the wrong filing."""
    with pytest.raises(ValueError, match="not a GSTR-9 annual return"):
        _build(ref={"return_id": "G1-042025"})


def test_a_wrong_firm_or_client_sees_nothing():
    db = _db()
    with pytest.raises(ValueError, match="not found"):
        gstr9.build(db, "FIRM-B", CLIENT, {"return_id": "R9"})
    with pytest.raises(ValueError, match="not found"):
        gstr9.build(db, FIRM, "OTHER-CLIENT", {"return_id": "R9"})


def test_a_garbled_financial_year_is_an_answer():
    db = _db(financial_year="garbage", period="FYgarbage")
    with pytest.raises(ValueError, match="Financial year"):
        gstr9.build(db, FIRM, CLIENT, {"return_id": "R9"})


# ── The pure helper, without a database ─────────────────────────────────────

def test_fy_periods_run_april_to_march():
    assert gstr9_fy_periods(FY) == FY_PERIODS
    for bad in ("2025", "2025-27", "garbage", "", None):
        with pytest.raises(ValueError):
            gstr9_fy_periods(bad)


def test_summary_ignores_what_is_not_a_monthly_gstr1_of_this_fy():
    g1 = [
        _month_g1("042025", "submitted"),
        # The annual draft itself lives in the same store — never a month.
        {"period": f"FY{FY}", "return_type": "gstr9", "status": "draft",
         "total_taxable_paise": 99_99_999_99},
        # A month of the WRONG year.
        {**_month_g1("042024", "submitted"), "period": "042024"},
        # A row predating migration 053 carries no return_type; the DB
        # column default is 'gstr1', so it counts as a monthly statement.
        {"period": "052025", "status": "submitted",
         "total_taxable_paise": MONTH_TAXABLE, "total_igst_paise": 0,
         "total_cgst_paise": 0, "total_sgst_paise": 0, "total_cess_paise": 0},
    ]
    s = gstr9_summary_from_returns(FY, g1, [])
    assert s["gstr1_filed_months"] == 2
    assert s["totals"]["taxable_paise"] == 2 * MONTH_TAXABLE
    assert s["gstr3b_filed_months"] == 0
    assert len(s["missing_gstr3b"]) == 12
    assert "Apr 2025" not in s["missing_gstr1"]
    assert "Jun 2025" in s["missing_gstr1"]


# ── list_returns: the shared-store leak ─────────────────────────────────────

USER = {"id": "U1", "firm_id": FIRM, "role": "Partner",
        "email": "partner@example.com"}


@pytest.fixture(autouse=True)
def _clean_mock_stores():
    stores.GSTR1_RETURNS.clear()
    stores.GSTR3B_RETURNS.clear()
    yield
    stores.GSTR1_RETURNS.clear()
    stores.GSTR3B_RETURNS.clear()


def _seed_shared_store():
    # As save_gstr1 stores it: no return_type key at all (the DB column's
    # default supplies 'gstr1' in Postgres).
    stores.GSTR1_RETURNS["M1"] = {"id": "M1", "firm_id": FIRM, "client_id": CLIENT,
                            "period": "042025", "gstin": GSTIN,
                            "status": "draft", "total_taxable_paise": 0}
    # As save_gstr9 stores it: same store, return_type='gstr9'.
    stores.GSTR1_RETURNS["A1"] = {"id": "A1", "firm_id": FIRM, "client_id": CLIENT,
                            "period": f"FY{FY}", "financial_year": FY,
                            "return_type": "gstr9", "gstin": GSTIN,
                            "status": "draft", "total_taxable_paise": 0}


def test_gstr9_rows_do_not_leak_into_the_gstr1_list():
    """The bug this filter exists for: gstr1_returns holds BOTH monthly
    GSTR-1 statements and GSTR-9 annual drafts, and GSTR1Tab's list showed an
    annual draft as a monthly return with period 'FY2025-26'."""
    _seed_shared_store()
    out = gw.list_returns(client_id=CLIENT, return_type="gstr1",
                          limit=50, offset=0, current_user=USER)
    assert out["success"] is True
    assert [r["id"] for r in out["data"]["gstr1"]] == ["M1"]


def test_without_the_filter_the_list_keeps_its_historical_shape():
    """Callers that never pass return_type still get every row of the shared
    store — the fix narrows only callers that ask."""
    _seed_shared_store()
    out = gw.list_returns(client_id=CLIENT, return_type=None,
                          limit=50, offset=0, current_user=USER)
    assert {r["id"] for r in out["data"]["gstr1"]} == {"M1", "A1"}


def test_the_filter_can_also_select_the_annual_drafts():
    _seed_shared_store()
    out = gw.list_returns(client_id=CLIENT, return_type="gstr9",
                          limit=50, offset=0, current_user=USER)
    assert [r["id"] for r in out["data"]["gstr1"]] == ["A1"]


# ── POST-A-733 (15)-(18): what GSTN's GSTR-9 manual and FAQs say ────────────

_REPO = Path(__file__).resolve().parents[3]


def _stage(out: dict, title_part: str) -> dict:
    return next(s for s in out["stages"] if title_part in (s.get("title") or ""))


GSTR9_MANUAL = (_REPO / "docs/compliance/sources/gstn-faqs/gstr-9-manual.txt")
GSTR9_FAQS = (_REPO / "docs/compliance/sources/gstn-faqs/gstr-9-faqs.txt")


def _flat(path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def test_the_nil_question_lists_the_manuals_own_conditions():
    """(17) The portal asks first whether a nil return is to be filed, and the
    manual's step 9 says when one may be. The walk-through lists the
    conditions and claims none the manual does not."""
    manual = _flat(GSTR9_MANUAL)
    assert "Nil annual return can be filed by you for a particular financial year, if you have" in manual
    stage = _stage(_build(), "nil annual return")
    cells = " ".join(r[0]["text"] for r in stage["rows"])
    for words in ("outward supply", "received no goods or services",
                  "claimed no credit", "claimed no refund", "demand"):
        assert words in cells
    assert "late fee" in stage["rows"][-1][1]["text"]


def test_the_late_fee_and_the_preview_come_before_file_and_drc03_after():
    """(15) Manual step 25: FILE GSTR-9 is enabled only when no additional
    cash is needed for the late fee and the draft PDF has been previewed.
    FAQ 36: a late return cannot be filed without the fee. FAQ 37: further
    tax is paid after filing through DRC-03, from the cash ledger only."""
    manual, faqs = _flat(GSTR9_MANUAL), _flat(GSTR9_FAQS)
    assert "Preview Draft GSTR-9 PDF" in manual
    assert "DRC-03" in faqs
    stage = _stage(_build(), "Compute liabilities")
    rows = {r[0]["text"]: r[1]["text"] for r in stage["rows"]}
    assert "FAQ 36" in rows["Late fee"]
    assert "manual step 25" in rows["Preview Draft GSTR-9 (PDF)"]
    further = rows["Any further tax the return shows"]
    assert "after filing" in further and "DRC-03" in further
    assert "electronic cash ledger only" in further and "FAQ 37" in further


def test_the_result_says_what_the_manual_says_happens_and_no_more():
    """(16) A success message and the ARN are displayed and the status changes
    to Filed; an SMS and an email go to the taxpayer. The manual does not say
    the ARN arrives by SMS, so the result does not say it either."""
    manual = _flat(GSTR9_MANUAL)
    assert "An SMS and an email is sent to the taxpayer" in manual
    result = next(s for s in _build()["stages"] if s["kind"] == "result")
    text = result["filed_line"]
    assert "success message" in text and "Filed" in text
    assert "ARN would arrive by SMS" not in text


def test_the_gsp_route_is_hedged_and_the_minutes_estimate_is_gone():
    """(14)/(18) The GSP route is stated as far as it is confirmed, and the
    'saving is a few minutes' estimate, which no source supports, is gone."""
    out = _build()
    assert "as far as has been confirmed" in out["when_this_is_real"]
    assert "few minutes" not in out["when_this_is_real"]
    channel = out["real_channel"]
    assert "still being confirmed" in channel["how"]
    assert "25-07-2024" in channel["note"]


# ── The screens between the nil question and Compute Liabilities (POST-A-630) ──────────────────────────────────

_SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"


def test_the_tiles_are_the_manuals_twelve_in_its_own_order():
    manual = " ".join((_SOURCES / "gstn-faqs" / "gstr-9-manual.txt").read_text(encoding="utf-8").split())
    at = -1
    steps = (("14.1. 4.Details of advances", "4"), ("14.2. 5.Details of Outward supplies", "5"), ("14.3. 6.Details of ITC availed", "6"),
             ("14.4. 7.Details of ITC reversed", "7"), ("14.5. 8. Other ITC related", "8"), ("14.6. 9.Details of tax paid", "9"),
             ("14.7. 10,11,12&13", "10, 11, 12 and 13"), ("14.8. 14. Differential tax", "14"), ("14.9. 15. Particulars of Demands", "15"),
             ("14.10. 16. Information on supplies", "16"), ("14.11. 17. HSN wise summary of Outward", "17"),
             ("14.12. 18. HSN wise summary of Inward", "18"))
    for step, _tile in steps:
        found = manual.find(step)
        assert found > at, step
        at = found
    assert [t[0] for t in gstr9._TILES] == [tile for _step, tile in steps]
    assert "in editable form, except in table no. 6A, 8A and table no. 9 (Paid through Cash and Paid through ITC)" in manual


def test_each_tile_shows_the_saved_drafts_own_total_or_says_it_holds_none():
    row = lambda code, **k: {"code": code, "label": "", "txval_paise": 0, "igst_paise": 0, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0, **k}  # noqa: E731
    rec = {"payload_json": {"tables": {"4": [row("4N", igst_paise=100, cgst_paise=20, sgst_paise=20, cess_paise=5)],
                                       "5": [row("5N", txval_paise=900)], "9": [row("9a", txval_paise=145)]},
                            "hsn": [{}, {}]}}
    tiles = {r[0]["text"]: r[1] for r in gstr9._screens(rec)[1]["rows"]}
    assert tiles["4"] == {"paise": 145} and tiles["5"] == {"paise": 900} and tiles["9"] == {"paise": 145}
    assert tiles["6"] == {"text": "Not in this saved draft"}                 # an absent row is not a nil
    assert tiles["17"] == {"text": "2 HSN rows"} and tiles["15"] == {"text": "Left out, or not stated"}
    assert tiles["10, 11, 12 and 13"] == tiles["14"] == {"text": "Not in this saved draft"}
    rec["payload_json"]["tables"] |= {"10": [row("10", txval_paise=400_00), row("11", txval_paise=210_00)], "14": [row("14 (payable)", igst_paise=34_20)]}
    tiles = {r[0]["text"]: r[1] for r in gstr9._screens(rec)[1]["rows"]}
    assert tiles["14"] == {"paise": 34_20} and tiles["10, 11, 12 and 13"] == {"text": "₹400.00 added and ₹210.00 reduced"}
    empty = {r[0]["text"]: r[1] for r in gstr9._screens({})[1]["rows"]}
    assert empty["4"] == {"text": "Not in this saved draft"} and empty["17"] == {"text": "Not in this saved draft"}


def test_the_offline_steps_are_what_the_utilitys_own_macros_do():
    utility = _SOURCES / "gst-offline-utilities" / "gstr9"
    validate = (utility / "ValidateMod.bas.txt").read_text(encoding="utf-8")
    export = (utility / "Export_JSON.bas.txt").read_text(encoding="utf-8")
    assert "Please enter Mandatory fields in Home Page to validate the sheet." in validate
    needs_the_file = "Open downloaded GSTR-9 Json file"
    # The three sheets that will not validate until the portal's file is opened.
    for sub, needs in (("validateT4", False), ("validateT6", True), ("validateT8", True), ("validateT9", True), ("validateT10", False)):
        body = validate[validate.index(f"Public Sub {sub}()"):]
        assert (needs_the_file in body[:body.index("End Sub")]) is needs, sub
    assert "The amounts entered for CGST and SGST are different. Are you sure you want to continue?" in export
    assert "You may now proceed to upload the File in the GST Web Portal" in export
    steps = [r[0]["text"] for r in gstr9._screens({})[2]["rows"]]
    assert steps == ["Home", needs_the_file, "Each sheet", "Generate the JSON"]

