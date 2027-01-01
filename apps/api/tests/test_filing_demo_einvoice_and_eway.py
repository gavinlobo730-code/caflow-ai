"""The e-invoice (IRN) and e-way bill walk-throughs (services/filing_demo/einvoice.py and eway.py, POST-A-739).

What is particular to them, held here; the framework's own rules (writes nothing, an honest envelope, a specimen never without
its note, no box that takes a credential, a 'what changes when this is real' note) apply to them through the package scans in
test_filing_demo_framework.py:
  * THERE IS NO TAXPAYER SIGNATURE: the IRP signs the e-invoice (NIC's Generate IRN API), so neither flow has a declaration, a
    signature or an OTP stage, which is what they teach that the GST returns do not;
  * every rule a stage states is NIC's, read from the pages stored in docs/compliance/sources/e-invoice/, and the test reads the
    stored page for each one it pins;
  * THE IRP'S RULES ARE APPLIED TO THE INVOICE'S OWN DATA where the books can answer (the document number, the date, the HSN
    digits, a unit on goods), and named as the IRP's where they cannot (the buyer's registration, a duplicate);
  * the e-way bill's validity is the product's Rule 138(10) arithmetic and shows no date, so a walk-through replays without a
    clock;
  * NEITHER RECORDS: what they end in is the authority's number, so the record step refuses them in words and the capabilities
    never offer it;
  * each is offered only on a draft record: one that carries an IRN or an e-way bill number, or was cancelled, is refused.
"""
from __future__ import annotations

from pathlib import Path

import pytest

import routers.filing_demo as fd_router
from services.filing_demo import einvoice, eway
from tests.e2e_harness import FakeDB

FIRM, CLIENT = "FIRM-A", "CLI"
SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "e-invoice"


def _flat(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


def _db(*, invoice=None, lines=None, einv=None, ewb=None) -> FakeDB:
    db = FakeDB()
    db.seed("customers", {"id": "cust-1", "firm_id": FIRM, "client_id": CLIENT, "gstin": "29AAPFU0939F1ZR"})
    db.seed("client_sales_invoices", {
        "id": "inv-1", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "cust-1", "invoice_no": "INV/2026/0042",
        "invoice_date": "2026-11-20", "taxable_amount_paise": 10_000_000, "igst_paise": 1_800_000, "cgst_paise": 0,
        "sgst_paise": 0, "cess_paise": 0, "total_paise": 11_800_000, "supply_state_code": "29", **(invoice or {})})
    for ln in (lines if lines is not None else [
            {"hsn_sac": "84713010", "unit": "NOS", "is_service": False},
            {"hsn_sac": "998313", "unit": None, "is_service": True}]):
        db.seed("client_sales_invoice_lines", {"sales_invoice_id": "inv-1", **ln})
    db.seed("einvoice_records", {"id": "einv-0001-abcd", "firm_id": FIRM, "client_id": CLIENT, "sales_invoice_id": "inv-1",
                                 "invoice_number": "INV/2026/0042", "status": "draft", "irn": None, **(einv or {})})
    db.seed("eway_bill_records", {"id": "ewb-0001-abcd", "firm_id": FIRM, "client_id": CLIENT, "sales_invoice_id": "inv-1",
                                  "invoice_number": "INV/2026/0042", "status": "draft", "ewb_number": None,
                                  "distance_km": 450, "vehicle_type": "regular", "transport_mode": "road", "vehicle_number": "KA01AB1234",
                                  "hsn_code": "84713010", "taxable_value_paise": 10_000_000, **(ewb or {})})
    return db


def _einv(db=None):
    return einvoice.build(db or _db(), FIRM, CLIENT, {"record_id": "einv-0001-abcd"})


def _ewb(db=None):
    return eway.build(db or _db(), FIRM, CLIENT, {"record_id": "ewb-0001-abcd"})


def _stage(out: dict, title_part: str) -> dict:
    return next(s for s in out["stages"] if title_part in (s.get("title") or ""))


# ── No taxpayer signature ───────────────────────────────────────────────────

@pytest.mark.parametrize("build", [_einv, _ewb])
def test_neither_has_a_declaration_a_signature_or_an_otp(build):
    """The IRP signs the e-invoice; nobody on the taxpayer's side signs it (NIC's Generate IRN API)."""
    assert "SignedInvoice Complete e-Invoice data digitally signed using JSON Web Token(JWT) and JSON Web Signature (JWS)" in (
        _flat("generate-irn-api-and-validations.txt"))
    kinds = [s["kind"] for s in build()["stages"]]
    assert kinds == ["summary", "table", "table", "warning", "transmit", "result"]
    assert not {"declaration", "signature", "otp"} & set(kinds)


# ── The IRP's rules, on this invoice ────────────────────────────────────────

def test_the_irps_rules_are_applied_to_the_invoices_own_data():
    rules = _flat("generate-irn-api-and-validations.txt")
    for words in ("Document number should not be starting with 0, / and -",
                  "IRN requests with Document Date from 01/04/2025 only will be accepted",
                  "Each item needs to have valid HSN code with at least 4 digits",
                  "Maximum number of items in each invoice should not exceed more than 1000 items",
                  "Duplicate IRN requests are not considered",
                  "e-invoice(IRN) cannot be re-generated for the cancelled e-invoice(IRN) also"):
        assert words in rules, words
    rows = {r[0]["text"]: r[2]["text"] for r in _stage(_einv(), "What the IRP checks")["rows"]}
    assert all(v in ("Meets it",) or v.startswith(("Checked by the IRP", "A B2C")) for v in rows.values()), rows


@pytest.mark.parametrize("invoice, lines, expect", [
    ({"invoice_no": "0042"}, None, "does not start with 0"),
    ({"invoice_no": "/42"}, None, "does not start with 0"),
    ({"invoice_date": "2025-03-31"}, None, "on or after 01-04-2025"),
    (None, [{"hsn_sac": "847", "unit": "NOS", "is_service": False}], "HSN code of at least four digits"),
    (None, [{"hsn_sac": "84713010", "unit": "", "is_service": False}], "unit quantity code"),
    (None, [], "One to 1,000 items"),
])
def test_an_invoice_the_irp_would_reject_is_said_to_be_one(invoice, lines, expect):
    rows = _stage(_einv(_db(invoice=invoice, lines=lines)), "What the IRP checks")["rows"]
    row = next(r for r in rows if expect in r[0]["text"])
    assert "would reject" in row[2]["text"], row


def test_a_b2c_invoice_is_said_to_need_no_irn_and_a_buyers_registration_is_the_irps_to_check():
    rows = _stage(_einv(), "What the IRP checks")["rows"]
    buyer = next(r for r in rows if "registered buyer" in r[0]["text"])
    assert buyer[1]["text"] == "29AAPFU0939F1ZR" and buyer[2]["text"].startswith("Checked by the IRP")
    db = _db()
    db.rows("customers")[0]["gstin"] = None
    rows = _stage(_einv(db), "What the IRP checks")["rows"]
    buyer = next(r for r in rows if "registered buyer" in r[0]["text"])
    assert buyer[2]["text"] == "A B2C invoice: no IRN is requested"


def test_the_credentials_are_nics_and_the_ips_are_indian():
    page, onboarding = _flat("nic-api-credentials-page.txt"), _flat("nic-api-onboarding-page.txt")
    assert "Client Id and Client Secret are provided to API" in page and "ERPs and ECOs(E-Commerce Operators)" in page
    assert "should not share the username and password with his service provider" in page
    assert "4 Indian Public Static IPs (maximum) for whitelisting at NIC end" in onboarding
    out = _einv()
    creds = " ".join(r[1]["text"] for r in _stage(out, "How software reaches the IRP")["rows"])
    assert "four Indian public static IPs" in creds and "does not share them with its service provider" in creds
    assert "Indian public static IPs" in out["when_this_is_real"]
    assert out["real_channel"]["software_permitted"] is True


def test_the_result_says_what_the_irp_returns_and_the_qr_holds():
    qr = (SOURCES / "sample-signed-qr-decoded.json").read_text(encoding="utf-8")
    for key in ("SellerGstin", "BuyerGstin", "DocNo", "DocTyp", "DocDt", "TotInvVal", "ItemCnt", "MainHsnCode", "Irn"):
        assert key in qr, key
    result = next(s for s in _einv()["stages"] if s["kind"] == "result")
    assert "SHA-256 hash" in result["filed_line"] and "signed by the IRP" in result["filed_line"]
    assert "SPECIMEN" in result["specimen_note"] and "not issued" in result["specimen_note"]
    assert len(result["specimen"]) == 64 and all(c in "0123456789abcdef" for c in result["specimen"])
    assert any("main HSN code" in t for t in result["truth"])


def test_the_cancellation_warning_is_nics_own():
    assert "IRN can not be cancelled unless the associated E Way Bill is cancelled" in _flat("irp-error-codes.txt")
    warning = next(s for s in _einv()["stages"] if s["kind"] == "warning")["text"]
    assert "cannot be cancelled while an e-way bill" in warning and "validations 11 and 12" in warning


# ── The e-way bill ──────────────────────────────────────────────────────────

def test_part_a_is_set_by_nics_mapping():
    mapping = _flat("eway-bill-schema-to-api-mapping.txt")
    assert "supplyType of e- waybill generated for IRN is always 'O' - Outward" in mapping
    rows = {r[0]["text"]: r[1]["text"] for r in _stage(_ewb(), "Part A and Part B")["rows"]}
    assert rows["Supply type"].startswith("O ·") and rows["Sub-type"] == "1 · Supply"
    assert rows["Transaction type"].startswith("1 · Regular")
    export = {r[0]["text"]: r[1]["text"] for r in _stage(_ewb(_db(invoice={"supply_state_code": "96"})),
                                                              "Part A and Part B")["rows"]}
    assert export["Sub-type"] == "3 · Export"
    both = {r[0]["text"]: r[1]["text"] for r in _stage(_ewb(_db(ewb={"ship_to": "Port", "dispatch_from": "Godown"})),
                                                            "Part A and Part B")["rows"]}
    assert both["Transaction type"].startswith("4 · Combination")


def test_validity_is_the_products_rule_138_10_arithmetic_and_shows_no_date():
    from domain.gst import eway_validity
    rows = {r[0]["text"]: r[1]["text"] for r in _stage(_ewb(), "How long it stays valid")["rows"]}
    assert rows["Days of validity"].startswith(f"{eway_validity.days_for(450)}:")
    # POST-A-732: the day the product serves (the day of generation plus the days granted, valid through that day), in the
    # Explanation's own words, and the portal's printed date over it. It said "midnight ending day 3, counting the day it is
    # generated as day 1", a day earlier than the product's own lapsing list.
    assert "the day that is 3 days after the day it is generated" in rows["Valid until"]
    assert "Explanation 1 to Rule 138(10)" in rows["Valid until"] and "portal prints" in rows["Valid until"]
    assert _ewb() == _ewb(), "a walk-through replays without a clock"
    no_distance = {r[0]["text"]: r[1]["text"]
                   for r in _stage(_ewb(_db(ewb={"distance_km": None})), "How long it stays valid")["rows"]}
    assert no_distance == {"Valid until": eway_validity.expiry_gap(None)}


def test_the_e_way_bills_own_api_is_stated_as_nic_states_it():
    page = _flat("eway-bill-api-prerequisites-and-onboarding.txt")
    assert "at least around 10 thousand transactions per month per GSTIN" in page
    assert "maximum upto 3 Indian Static IP address" in page and "'For GSP' option" in page
    how = _ewb()["real_channel"]["how"]
    assert "ten thousand transactions a month per GSTIN" in how and "three Indian static IPs" in how and "For GSP" in how


# ── Offered only on a draft, and never recorded ─────────────────────────────

@pytest.mark.parametrize("build, override, words", [
    (einvoice.build, {"einv": {"irn": "a" * 64, "status": "generated"}}, "no longer a draft"),
    (einvoice.build, {"einv": {"status": "cancelled"}}, "no longer a draft"),
    (eway.build, {"ewb": {"ewb_number": "191008688443", "status": "generated"}}, "no longer a draft"),
])
def test_a_record_that_is_not_a_draft_is_refused_in_words(build, override, words):
    ref = {"record_id": "einv-0001-abcd" if build is einvoice.build else "ewb-0001-abcd"}
    with pytest.raises(ValueError, match=words):
        build(_db(**override), FIRM, CLIENT, ref)


@pytest.mark.parametrize("build", [einvoice.build, eway.build])
def test_a_missing_or_other_clients_record_is_refused(build):
    with pytest.raises(ValueError, match="needs ref.record_id"):
        build(_db(), FIRM, CLIENT, {})
    with pytest.raises(ValueError, match="record not found"):
        build(_db(), FIRM, "OTHER-CLIENT", {"record_id": "einv-0001-abcd" if build is einvoice.build else "ewb-0001-abcd"})


def test_neither_is_offered_a_record_step_and_the_record_step_says_why(monkeypatch):
    from fastapi import HTTPException
    monkeypatch.setenv("ENABLE_FILING_SIMULATION", "true")
    monkeypatch.setattr(fd_router, "assert_client_access", lambda *a, **k: None)
    partner = {"id": "u1", "auth_user_id": "a1", "firm_id": FIRM, "role": "Partner"}
    caps = fd_router.capabilities(current_user=partner)["data"]
    assert {"einvoice", "eway"} <= set(caps["flows"])
    assert not {"einvoice", "eway"} & set(caps["recordable"])
    for flow in ("einvoice", "eway"):
        with pytest.raises(HTTPException) as e:
            fd_router.record(flow, fd_router.RecordRequest(client_id=CLIENT, ref={"record_id": "x"}), current_user=partner)
        assert e.value.status_code == 422 and "records nothing" in e.value.detail and "Record IRN" in e.value.detail


def test_the_specimen_e_way_bill_number_has_the_length_advisory_687_gives_for_its_date():
    """GSTN advisory 687 (04-11-2026): 12 digits, 14 from 1 January 2027 (POST-A-712). The invoice's date stands in for the
    day of generation, which a walk-through replaying without a clock does not have."""
    advisory = " ".join((Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gstn-advisories"
                         / "advisory-687-e-way-bill-number-14-digits-from-2027-01-01-2026-11-04.txt").read_text().split())
    assert "E-Way Bill Number 12 digits 14 digits" in advisory and "with effect from 1 January 2027" in advisory
    before = next(s for s in _ewb()["stages"] if s["kind"] == "result")["specimen"]
    after = next(s for s in _ewb(_db(invoice={"invoice_date": "2027-01-05"}))["stages"] if s["kind"] == "result")["specimen"]
    assert len(before) == 12 and before.isdigit()
    assert len(after) == 14 and after.isdigit()
