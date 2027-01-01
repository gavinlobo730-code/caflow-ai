"""The TDS sentences the services and routes answer with are the stored texts' own (POST-A-732, the TDS pass, area 2, read 24-12-2026).

WHAT WAS WRONG, each against the text that settles it
    * A purchase of goods from a payee with no PAN is deducted at 5% (second proviso to s.206AA(1); s.397(2)(b)(i)(C) of the 2025
      Act), and the engine charged 5%, but the sentence beside the figure said "Floored at 20%".
    * The same sentence said the rate was charged "on" the whole of the year's purchases. s.194Q(1) charges "such sum exceeding fifty
      lakh rupees", so the sentence's own rate and base did not multiply out to its tax.
    * A landlord whose PAN the CA had recorded as inoperative was told there was "no PAN on file".
    * The year's credit for tax already withheld was cited to s.200, which is the duty to pay the tax over; and "credit or payment,
      whichever is earlier" to s.194, which is dividends and says "before making any payment".
    * The residents' statement named Form 27Q and rule 31A for a year whose form is 144 under rule 219.
    * Several treaties, "including the UAE and Singapore", were said to have no article on fees for technical services. No treaty text
      was stored (both are since 26-12-2026, and Singapore's has one), and the sentence is what a CA ticks a nil withholding on.
    * "16D" was refused as "not a TDS certificate". Rule 31(3C) of the 1962 Rules prescribes Form No. 16D.
    * Form 26AS was said to be read from "the TAB- or PIPE-separated text file TRACES exports"; no such file has been read here.
"""
from __future__ import annotations

import inspect
import pathlib

import pytest
from fastapi import HTTPException

from services import tds_return_service, treaty_rate_service, vendor_tds
from tests.e2e_harness import FakeDB

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_SOURCES = _ROOT / "docs/compliance/sources"
FIRM, CLIENT, VENDOR = "F1", "C1", "00000000-0000-4000-8000-0000000000cc"
CRORE = 1_00_00_000_00


def _flat(folder: str, pattern: str) -> str:
    return " ".join(" ".join(p.read_text(encoding="utf-8", errors="ignore").split())
                    for p in sorted((_SOURCES / folder).glob(pattern)))


@pytest.fixture(scope="module")
def act_1961() -> str:
    return _flat("income-tax", "ita-1961-pages-*.txt")


@pytest.fixture(scope="module")
def act_2025() -> str:
    return _flat("income-tax", "income-tax-act-2025.txt")


def _why(section: str, amount: int, on: str, *, earlier: int = 0, earlier_tds: int = 0, **vendor):
    db = FakeDB()
    row = db.seed("vendors", {"id": VENDOR, "firm_id": FIRM, "client_id": CLIENT, "name": "Payee", "pan": "AAKPK1234F",
                              "tds_section": section, "tds_applicable": True, "is_active": True, "residential_status": "resident",
                              **vendor})
    if earlier:
        db.seed("purchase_bills", {"id": "b0", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": VENDOR, "tds_section": section,
                                   "bill_date": on[:8] + "01", "taxable_amount_paise": earlier, "tds_paise": earlier_tds,
                                   "tds_advance_adjusted_paise": 0, "status": "received", "deleted_at": None,
                                   "rent_month_from": None, "rent_month_count": None, "tds_by_month": None})
    return vendor_tds.resolve_resident_tds(row, section, amount, on, FIRM, db, None, client_id=CLIENT)


# ── a purchase of goods: 5% with no PAN, on the part above fifty lakh ─────────

def test_the_texts_floor_a_purchase_of_goods_at_5_and_charge_the_part_above_the_limit(act_1961, act_2025):
    assert ('section 194Q, the provisions of clause (iii) shall apply as if for the words "twenty per cent", the words "five per cent" '
            'had been substituted') in act_1961
    assert "at the rate of 5% where tax is required to be deducted under section 393(1) [Table: Sl. No. 8(ii) or 8(v)]; or 20% in any" in act_2025
    assert "deduct an amount equal to 0.1 per cent of such sum exceeding fifty lakh rupees as income-tax" in act_1961
    assert "The tax shall be deducted on the sum exceeding fifty lakh rupees." in act_2025


@pytest.mark.parametrize("on, provision", [("2025-06-10", "IT Act Section 206AA"),
                                           ("2026-06-10", "Income-tax Act 2025 s. 397(2)(b)(i)")])
def test_a_goods_purchase_with_no_pan_says_the_rate_it_was_charged_at(on, provision):
    got = _why("194Q", 60_00_000_00, on, pan=None)
    assert got.rate_bps == 500 and got.tds_paise == 50_000_00, "5% of the ₹10,00,000 above ₹50,00,000"
    assert "§194Q at 5% on ₹60,00,000, charged on the ₹10,00,000 above ₹50,00,000." in got.why
    assert f"Floored at 5% — no PAN on file ({provision})." in got.why
    assert "20%" not in got.why


def test_a_later_goods_purchase_says_the_part_of_the_years_total_it_is_charged_on():
    got = _why("194Q", 10_00_000_00, "2025-06-10", earlier=60_00_000_00, earlier_tds=1_000_00)
    assert got.tds_paise == 1_000_00, "0.1% of ₹20,00,000 is ₹2,000, less the ₹1,000 withheld"
    assert ("§194Q at 0.1% on the year's aggregate of ₹70,00,000, charged on the ₹20,00,000 above ₹50,00,000, less ₹1,000 already "
            "withheld on earlier bills and advances.") in got.why


def test_a_section_charged_on_the_whole_names_no_part_and_keeps_its_20_percent():
    got = _why("194C", 2_00_000_00, "2025-06-10", pan=None)
    assert "§194C at 20% on ₹2,00,000. Floored at 20% — no PAN on file (IT Act Section 206AA)." in got.why
    assert "charged on the" not in got.why


# ── rent: a PAN recorded as inoperative is not a missing one ──────────────────

def test_rent_to_a_landlord_whose_pan_is_inoperative_says_so_and_not_that_there_is_none():
    got = _why("194I(B)", 60_000_00, "2025-06-10", pan_inoperative_from="2025-05-01")
    assert got.rate_bps == 2000 and got.tds_paise == 12_000_00
    assert "Floored at 20%: the PAN is recorded as inoperative from 2025-05-01" in got.why
    assert "no PAN on file" not in got.why
    none = _why("194I(B)", 60_000_00, "2025-06-10", pan=None)
    assert "Floored at 20% — no PAN on file" in none.why


# ── the credit for tax already withheld, and the earlier of credit and payment ─

def test_the_credit_and_the_earlier_of_the_two_events_cite_no_section_that_does_not_say_them(act_1961):
    duty = act_1961[act_1961.index("200. (1) Any person deducting any sum in accordance with the foregoing"):][:260]
    assert "shall pay within the prescribed time, the sum so deducted to the credit of the Central Government" in duty
    dividend = act_1961[act_1961.index("194. The principal officer of an Indian company"):][:900]
    assert "before making any payment by any mode in respect of any dividend" in dividend and "whichever is earlier" not in dividend
    year = _why("194C", 1_00_000_00, "2025-06-10", earlier=2_00_000_00, earlier_tds=2_000_00)
    rent = _why("194I(B)", 60_000_00, "2025-06-10", earlier=60_000_00, earlier_tds=6_000_00)
    assert "already withheld on earlier bills and advances." in year.why and "already withheld for the month:" in rent.why
    assert "§200" not in year.why + rent.why
    adjusted = vendor_tds._adjusted_sentence(5_00_000_00, "bill")
    assert "(tax is deducted at credit or payment, whichever is earlier)" in adjusted and "§194" not in adjusted


# ── the statement a non-resident's payment goes on ────────────────────────────

@pytest.mark.parametrize("fy, form, rule, residents", [
    ("2025-26", "27Q", "31A(1)", "26Q"), ("2026-27", "144", "219(1)", "140")])
def test_the_residents_statement_names_the_other_form_by_its_own_year(fy, form, rule, residents):
    said = tds_return_service._reported_on_the_non_resident_statement(fy)
    assert f"reported on Form {form} under" in said and rule in said and f"not on Form {residents}." in said
    assert "Build the 27Q statement for the same quarter" in said, "the name the screen's list offers it under"


# ── a treaty's articles are read off the treaty ───────────────────────────────

def test_no_screen_names_a_country_as_having_no_article_on_technical_fees():
    """A CA ticks this box to withhold nothing, so no screen, field or refusal names a country. Singapore, once named beside the UAE,
    has an Article 12 on "Royalties and Fees for Technical Services"; the two texts are stored since 26-12-2026 (the next test)."""
    from domain.tds import section_195_rates
    from routers import tds as tds_router
    screen = " ".join((_ROOT / "apps" / "web" / "app/settings/treaty-rates/page.tsx").read_text(encoding="utf-8").split())
    assert "read the agreement and its protocols before you tick this" in screen
    said = " ".join([screen, tds_router.TreatyRateIn.model_fields["no_article"].description, section_195_rates.__doc__ or ""])
    for country in ("UAE", "Singapore", "United Arab Emirates"):
        assert country not in said, f"{country} is named as having no such article"


def test_what_the_two_stored_treaties_say_of_technical_fees_is_what_the_code_says_of_them():
    """Singapore's Article 12 taxes royalties and technical fees at 10 per cent. at most; the UAE's Article 12 is on royalties alone and
    no other article names technical fees. Both cover "income-tax including any surcharge thereon", which the treaty ceiling rests on."""
    from domain.tds import section_195
    singapore, uae = _flat("income-tax/treaties", "singapore.txt"), _flat("income-tax/treaties", "united-arab-emirates-synthesised.txt")
    assert "ARTICLE 12 ROYALTIES AND FEES FOR TECHNICAL SERVICES 1." in singapore
    assert "the royalties or fees for technical services, the tax so charged shall not exceed 10 per cent.]" in singapore
    assert "ARTICLE 12 ROYALTIES 1. Royalties arising in a Contracting State" in uae
    assert "technical services" not in uae.lower() and "technical fee" not in uae.lower()
    for treaty in (singapore, uae):
        assert "income-tax including any surcharge thereon" in treaty
    assert "of the two stored here the UAE's has none and Singapore's has one" in " ".join((treaty_rate_service.__doc__ or "").split())
    assert "the UAE's is on royalties alone" in " ".join(inspect.getsource(section_195).replace("# ", "").split())


# ── certificates and the 26AS file ────────────────────────────────────────────

def test_a_certificate_the_register_does_not_hold_is_not_called_no_certificate():
    from pydantic import ValidationError
    from routers.tds_workspace import CreateCertificateRequest
    rules = _flat("income-tax", "income-tax-rules-1962-part-*.txt")
    assert "under section 194M shall furnish the certificate of deduction of tax at source in Form No.16D" in rules
    with pytest.raises(ValidationError) as refused:
        CreateCertificateRequest(client_id="c", deductee_pan="AAKPK1234F", deductee_name="n", financial_year="2025-26",
                                 certificate_type="16D", section="194M")
    said = str(refused.value)
    assert "'16D' is not a certificate this register holds. It holds 16 (salary), 16A (non-salary), 16B, 16C and 27D (tax collected from a buyer)." in said
    assert "not a TDS certificate" not in said and "migration" not in said


def test_an_unreadable_26as_says_what_is_read_and_that_no_traces_file_has_been_tried(monkeypatch):
    from routers import form_26as
    monkeypatch.setattr(form_26as, "_assert_upload_scope", lambda *_a, **_k: {"id": "u", "financial_year": "2025-26"})
    with pytest.raises(HTTPException) as refused:
        form_26as.parse_upload("u", form_26as.ParseRequest(raw_text="A pasted line with no columns at all"),
                               {"firm_id": FIRM, "id": "x", "role": "partner"})
    assert "has not yet been checked against a file downloaded from TRACES" in str(refused.value.detail)
    assert "text file TRACES exports" not in str(refused.value.detail)
