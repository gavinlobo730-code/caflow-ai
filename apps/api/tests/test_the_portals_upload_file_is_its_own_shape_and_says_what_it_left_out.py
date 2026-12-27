"""The e-invoice portal's upload file is written in the portal's own shape, and a document that cannot be written truly is left out by name (POST-B-115).

WHAT THE FILE IS HELD TO, all of it the portal's own and stored in `docs/compliance/sources/e-invoice/`:
    the JSON schema it publishes for the bulk upload, read here out of the stored text and applied to every file these tests make;
    the code by which its Excel tools write a file, whose keys, section by section, are the file's keys;
    the messages with which those tools refuse a row, each of which is met by a rule here.
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from pathlib import Path

import pytest

import routers.einvoice as router
from domain.gst import irp_master_codes as codes, irp_upload_file as rule, uqc
from services import irp_upload_service as service
from tests.e2e_harness import FakeDB

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "e-invoice"
TODAY = "2027-01-20"
SELLER, BUYER = "27AAPFU0939F1ZV", "29AAGCB7383J1Z4"


# ── the portal's own schema ─────────────────────────────────────────────────────────────────────────────────────────────────

def _schema() -> dict:
    """The stored schema as JSON: the portal prints it with its keys, and most of its words, unquoted."""
    text = (SOURCES / "irp-bulk-schema-and-rules-1.01.txt").read_text(encoding="utf-8")
    body = text[text.index("=== Schema"):text.index("=== Validations")]
    body = re.sub(r'(?m)^\s*([$A-Za-z_][\w$]*)\s*:', r'"\1":', body[body.index("{"):])

    def quoted(m: re.Match) -> str:
        word = m.group(1)
        return m.group(0) if re.fullmatch(r"-?[\d.]+|true|false|null", word) else json.dumps(word) + m.group(2)
    return json.loads(re.sub(r'(?m)^\s*([^\s"{}\[\]][^":{}\[\]]*?)(,?)\s*$', quoted, body))


SCHEMA = _schema()


def _against_schema(value, schema, at: str) -> list[str]:
    if isinstance(schema, list):
        return [e for n, one in enumerate(value) for e in _against_schema(one, schema[0], f"{at}[{n}]")]
    if "properties" in schema:
        out = [f"{at}.{k} is missing" for k in schema.get("required", []) if value.get(k.strip()) is None]
        for key, one in value.items():
            if key not in schema["properties"]:
                out.append(f"{at}.{key} is not in the schema")
            elif one is not None:
                out += _against_schema(one, schema["properties"][key], f"{at}.{key}")
        return out
    kind, out = str(schema.get("type", "")).strip().lower(), []
    if kind == "string":
        if not isinstance(value, str):
            return [f"{at} is not text"]
        if not int(schema.get("minLength", 0)) <= len(value) <= int(schema.get("maxLength", 10 ** 6)):
            out.append(f"{at} has {len(value)} characters")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            out.append(f"{at} {value!r} does not match {schema['pattern']}")
        if "enum" in schema and value not in schema["enum"]:
            out.append(f"{at} {value!r} is not one of {schema['enum']}")
    elif kind == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return [f"{at} is not a number"]
        if not float(schema.get("minimum", -1e18)) <= value <= float(schema.get("maximum", 1e18)):
            out.append(f"{at} {value} is outside {schema.get('minimum')} to {schema.get('maximum')}")
    return out


def _wrong(entry: dict, *, self_invoice: bool = False) -> list[str]:
    """What the portal's published schema says against one document. It is Format A's: a self-invoice's two supply types, the unregistered seller and
    the origin country are Format E's, whose own field list has them, so those three are looked at apart."""
    out = [f"{k} is missing" for k in SCHEMA["required"] if k not in entry]
    for section, value in entry.items():
        if section == "RefDtls":
            out += _against_schema(value["PrecDocDtls"], SCHEMA["RefDtls"]["properties"]["PrecDocDtls"]["PrecDocument"], section)
        else:
            out += _against_schema(value, SCHEMA[section], section)
    if self_invoice:
        out = [e for e in out if not (e.startswith("TranDtls.SupTyp") or e.startswith("SellerDtls.Gstin"))]
    return out


def test_the_schema_is_read_and_refuses_what_it_should():
    assert set(SCHEMA["TranDtls"]["properties"]["SupTyp"]["enum"]) == set(rule.SUPPLY_TYPE.values())
    sale = rule.entry(_sale(), TODAY)
    assert _wrong(sale) == []
    sale["DocDtls"]["No"] = "inv/1"
    sale["BuyerDtls"].pop("Loc")
    assert len(_wrong(sale)) == 2


# ── one document ────────────────────────────────────────────────────────────────────────────────────────────────────────────

def _party(**over) -> rule.Party:
    return replace(rule.Party(name="Sample Works Private Limited", gstin=SELLER, address="12 Market Road", place="Pune", pincode="411001", state_code="27"), **over)


CUSTOMER = _party(name="Sample Buyer", gstin=BUYER, address="4 Residency Road", place="Bengaluru", pincode="560025", state_code="29")


def _line(**over) -> rule.Item:
    return replace(rule.Item(description="Steel bracket", code="73089090", quantity="10.000", unit="NOS", unit_price_mils=100_000, taxable_paise=1_000_00,
                             rate_bps=1800, igst_paise=180_00), **over)


def _sale(**over) -> rule.Document:
    doc = rule.Document(kind=rule.INVOICE, number="INV/26-27/001", date="2027-01-10", supply_type="B2B", client=_party(), party=CUSTOMER,
                        place_of_supply="29", items=[_line()], total_paise=1_180_00)
    return replace(doc, **over)


def _refused(doc: rule.Document) -> str:
    said = rule.problems(doc, TODAY)
    assert said, "it was let through"
    with pytest.raises(ValueError):
        rule.entry(doc, TODAY)
    return " ".join(said)


def test_an_ordinary_sale():
    entry = rule.entry(_sale(), TODAY)
    assert _wrong(entry) == []
    assert entry["DocDtls"] == {"Typ": "INV", "No": "INV/26-27/001", "Dt": "10/01/2027"}
    assert entry["TranDtls"] == {"TaxSch": "GST", "SupTyp": "B2B", "IgstOnIntra": "N", "RegRev": "N", "EcmGstin": None}
    assert entry["BuyerDtls"]["Pos"] == "29" and entry["SellerDtls"]["Pin"] == 411001
    item = entry["ItemList"][0]
    assert (item["Qty"], item["UnitPrice"], item["TotAmt"], item["Discount"], item["AssAmt"]) == (10.0, 100.0, 1000.0, 0.0, 1000.0)
    assert (item["GstRt"], item["IgstAmt"], item["TotItemVal"]) == (18.0, 180.0, 1180.0)
    assert entry["ValDtls"]["AssVal"] == 1000.0 and entry["ValDtls"]["TotInvVal"] == 1180.0


def test_a_discount_is_what_the_price_and_the_taxable_value_differ_by():
    item = rule.entry(_sale(items=[_line(taxable_paise=900_00, igst_paise=162_00)], total_paise=1_062_00), TODAY)["ItemList"][0]
    assert (item["TotAmt"], item["Discount"], item["AssAmt"]) == (1000.0, 100.0, 900.0)


def test_a_cess_goes_in_its_own_two_parts_and_they_add_up():
    line = _line(cess_rate_bps=1200, cess_specific_paise_per_unit=50, cess_paise=125_00)
    entry = rule.entry(_sale(items=[line], total_paise=1_305_00), TODAY)
    item = entry["ItemList"][0]
    assert (item["CesRt"], item["CesAmt"], item["CesNonAdvlAmt"]) == (12.0, 120.0, 5.0)
    assert entry["ValDtls"]["CesVal"] == 125.0 and _wrong(entry) == []


def test_an_export_is_written_with_the_portals_codes_for_abroad():
    abroad = _party(name="Overseas Inc", gstin=None, address="1 Main Street", place="Austin", pincode="73301", state_code="96")
    entry = rule.entry(_sale(supply_type="EXPWP", party=abroad, place_of_supply="96", shipping_bill_no="1234567", shipping_bill_date="2027-01-11",
                             port_code="innsa1", currency="USD", destination_country="US"), TODAY)
    assert _wrong(entry) == []
    assert (entry["BuyerDtls"]["Gstin"], entry["BuyerDtls"]["Pin"], entry["BuyerDtls"]["Stcd"], entry["BuyerDtls"]["Pos"]) == ("URP", 999999, "96", "96")
    assert entry["ExpDtls"]["Port"] == "INNSA1" and entry["ExpDtls"]["ShipBDt"] == "11/01/2027" and entry["ExpDtls"]["ForCur"] == "USD"
    assert entry["ExpDtls"]["CntCode"] == "US"   # the country of destination (POST-A-920); null where none is recorded
    assert rule.entry(_sale(supply_type="EXPWP", party=abroad, place_of_supply="96", currency="USD"), TODAY)["ExpDtls"]["CntCode"] is None


def test_a_note_names_the_invoice_it_is_against():
    entry = rule.entry(_sale(kind=rule.CREDIT_NOTE, number="CN/1", against=("INV/26-27/001", "2027-01-02")), TODAY)
    assert entry["DocDtls"]["Typ"] == "CRN" and _wrong(entry) == []
    assert entry["RefDtls"]["PrecDocDtls"] == [{"InvNo": "INV/26-27/001", "InvDt": "02/01/2027", "OthRefNo": None}]


def _self(kind="RCMDOM", **over) -> rule.Document:
    supplier = _party(name="Unregistered Haulier", gstin=None, address="Plot 9", place="Nagpur", pincode="440001", state_code="27")
    line = _line(code="996511", unit=None, igst_paise=0, cgst_paise=90_00, sgst_paise=90_00)
    doc = rule.Document(kind=rule.SELF_INVOICE, number="SI/1", date="2027-01-05", supply_type=kind, client=_party(), party=supplier, place_of_supply="27",
                        items=[line], total_paise=1_180_00, reverse_charge=True)
    return replace(doc, **over)


def test_in_a_self_invoice_the_client_is_the_buyer():
    entry = rule.entry(_self(), TODAY)
    assert _wrong(entry, self_invoice=True) == []
    assert entry["SellerDtls"]["Gstin"] == "URP" and entry["SellerDtls"]["Stcd"] == "27" and entry["BuyerDtls"]["Gstin"] == SELLER
    assert entry["TranDtls"]["RegRev"] == "Y" and entry["ItemList"][0]["OrgCntry"] is None


def test_an_imported_service_is_from_a_supplier_abroad():
    overseas = _party(name="Cloud Host Inc", gstin=None, address="1 Main Street", place="Seattle", pincode="98101", state_code=None)
    doc = _self("RCMIMP", party=overseas, origin_country="US", items=[_line(code="998315", unit=None)])
    entry = rule.entry(doc, TODAY)
    assert entry["SellerDtls"]["Stcd"] == "96" and entry["SellerDtls"]["Pin"] == 999999 and entry["ItemList"][0]["OrgCntry"] == "US"
    assert "country is not recorded" in _refused(replace(doc, origin_country=None))
    assert "country is not recorded" in _refused(replace(doc, origin_country="IN"))
    assert "is goods" in _refused(replace(doc, items=[_line()]))
    assert "carries no integrated tax" in _refused(replace(doc, items=[_line(code="998315", unit=None, igst_paise=0, rate_bps=0)], total_paise=1_000_00))


# ── what is left out, and why ───────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("over, says", [
    ({"number": "0012"}, "0012"),
    ({"number": "inv/1"}, "small letter"),
    ({"number": None}, "No document number"),
    ({"date": "2025-03-31"}, "01 Apr 2025 or later"),
    ({"date": "2027-02-01"}, "dated after today"),
    ({"party": replace(CUSTOMER, gstin=None)}, "The customer's GSTIN is not recorded"),
    ({"party": replace(CUSTOMER, gstin="29AAGCB7383J1Z5")}, "check digit"),
    ({"party": replace(CUSTOMER, gstin=SELLER, state_code="27")}, "is the client's own"),
    ({"party": replace(CUSTOMER, pincode=None)}, "The customer's pincode is not recorded"),
    ({"party": replace(CUSTOMER, pincode="5600")}, "is not six digits"),
    ({"party": replace(CUSTOMER, address=None)}, "The customer's address is not recorded"),
    ({"party": replace(CUSTOMER, place="")}, "The customer's city or town is not recorded"),
    ({"party": replace(CUSTOMER, state_code="27")}, "GSTIN is of State 29 and the State recorded is 27"),
    ({"party": replace(CUSTOMER, name='The "Best" Shop')}, "double quote"),
    ({"client": _party(pincode=None)}, "The client's pincode is not recorded"),
    ({"client": _party(place="P" * 51)}, "takes 3 to 50"),
    ({"place_of_supply": None}, "The place of supply is not recorded"),
    ({"place_of_supply": "27"}, "although the place of supply is the seller's own State"),
    ({"items": [_line(igst_paise=0, cgst_paise=90_00, sgst_paise=90_00)]}, "charges central and State tax although the seller is in State 27"),
    ({"items": []}, "It has no lines"),
    ({"items": [_line(code=None)]}, "Line 1 needs an HSN or SAC code"),
    ({"items": [_line(code="73089")]}, "4, 6 or 8 for goods"),
    ({"items": [_line(code="998311", is_service=False)]}, "recorded as goods and its code, 998311, is of a service"),
    ({"items": [_line(unit=None)]}, "is goods and needs a unit"),
    ({"items": [_line(unit="DOZENS")]}, "it has DOZENS"),
    ({"items": [_line(igst_paise=-1)]}, "negative"),
    ({"items": [_line(igst_paise=0)], "total_paise": 1_000_00}, "has a GST rate and no tax"),
    ({"total_paise": 1_181_00}, "Its lines come to ₹1,180.00 and its total is ₹1,181.00"),
    ({"reverse_charge": True}, "enter it on the portal yourself"),
    ({"client_is_sez": True}, "Special Economic Zone registration"),
    ({"supply_type": "SEZWOP"}, "without payment of tax and charges integrated tax"),
    ({"supply_type": "SEZWP", "items": [_line(igst_paise=0, rate_bps=0)], "total_paise": 1_000_00}, "on payment of tax and charges none"),
    ({"supply_type": "EXPWP", "port_code": "NHAVA"}, "is not on the portal's list"),
])
def test_what_the_portal_would_refuse_is_said_first(over, says):
    assert says in _refused(_sale(**over))


def test_a_self_invoice_before_the_day_the_portal_takes_one():
    assert "a self-invoice dated 15 Dec 2026 or later" in _refused(_self(date="2026-12-14"))


def test_an_address_longer_than_a_line_is_broken_between_words_and_nothing_is_dropped():
    long = " ".join(["Industrial Estate"] * 9)
    entry = rule.entry(_sale(party=replace(CUSTOMER, address=long)), TODAY)
    first, second = entry["BuyerDtls"]["Addr1"], entry["BuyerDtls"]["Addr2"]
    assert f"{first} {second}" == long and len(first) <= 100 and _wrong(entry) == []


def test_a_description_the_portal_would_refuse_for_its_inch_mark_is_still_the_description():
    item = rule.entry(_sale(items=[_line(description='2" pipe')]), TODAY)["ItemList"][0]
    assert item["PrdDesc"] == "2'' pipe"


# ── the tools' own keys and codes ───────────────────────────────────────────────────────────────────────────────────────────

def _tool_keys(name: str) -> dict[str, set[str]]:
    """{section: keys} the tool's code writes."""
    text = (SOURCES / name).read_text(encoding="utf-8")
    out: dict[str, set[str]] = {}
    section = "top"
    for key, rest in re.findall(r'Chr\(34\) & "([A-Za-z0-9]+)" & Chr\(34\) & ":(.*)', text[text.index("== HOW THE TOOL WRITES THE FILE"):]):
        if rest.startswith("{"):
            section = key
        else:
            out.setdefault(section, set()).add(key)
            if key == "ItemList":
                section = "ItemList"
    return out


def test_every_key_is_one_the_portals_own_tool_writes_and_none_is_left_out():
    tool = _tool_keys("irp-tool-format-a.txt")
    export = rule.entry(_sale(supply_type="EXPWP", place_of_supply="96"), TODAY)
    for section in ("TranDtls", "DocDtls", "SellerDtls", "BuyerDtls", "ValDtls", "ExpDtls"):
        assert set(export[section]) == tool[section], section
    assert set(export["ItemList"][0]) == tool["ItemList"] - {"BchDtls"}
    self_tool = _tool_keys("irp-tool-format-e-rcm-self-invoice.txt")
    assert set(rule.entry(_self(), TODAY)["ItemList"][0]) == self_tool["ItemList"] - {"BchDtls"}


def test_the_code_lists_are_the_tools_own():
    text = (SOURCES / "irp-tool-master-codes-2026-02-01.txt").read_text(encoding="utf-8")

    def listed(name: str) -> set[str]:
        body = text[text.index("== " + name):].split("\n== ")[0]
        return {ln.split(" | ")[0].strip() for ln in body.split("\n")[1:] if " | " in ln}
    assert listed("PORT CODES") == codes.PORT_CODES and len(codes.PORT_CODES) == 1005
    assert listed("COUNTRIES") == codes.COUNTRY_CODES
    assert listed("CURRENCIES") == codes.CURRENCY_CODES
    assert {s.zfill(2) for s in listed("STATES")} == codes.STATE_CODES
    assert listed("UNITS") == set(uqc.VALID_UQC_CODES)


def test_a_file_stays_inside_the_portals_two_megabytes(monkeypatch):
    docs = [_sale(number=f"INV/{n}") for n in range(1, 8)]
    one = len(json.dumps(rule.entry(docs[0], TODAY), separators=(",", ":")))
    monkeypatch.setattr(rule, "MAX_BYTES", one * 3 + 10)
    made = rule.files(docs, TODAY)
    assert [len(held) for _text, held in made] == [3, 3, 1]
    assert all(len(text) <= rule.MAX_BYTES for text, _held in made)
    assert [e["DocDtls"]["No"] for text, _held in made for e in json.loads(text)] == [d.number for d in docs]


# ── read from the books ─────────────────────────────────────────────────────────────────────────────────────────────────────

FIRM, CLIENT = "FIRM-U", "CLI-U"
CALLER = {"id": "u1", "auth_user_id": "a1", "firm_id": FIRM, "role": "Partner", "email": "ca@example.test"}


def _books() -> FakeDB:
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "legal_name": "Sample Works Private Limited", "gstin": SELLER, "state_code": "27",
                        "address_line1": "12 Market Road", "address_line2": "Camp", "city": "Pune", "pincode": "411001"})
    db.seed("client_gst_registrations", {"id": "R2", "firm_id": FIRM, "client_id": CLIENT, "gstin": "24AAPFU0939F1Z1", "state_code": "24",
                                         "address_line1": "8 Ring Road", "city": "Surat", "pincode": "395002", "registration_type": "regular"})
    db.seed("customers", {"id": "C1", "firm_id": FIRM, "client_id": CLIENT, "name": "Sample Buyer", "gstin": BUYER, "address": "4 Residency Road",
                          "city": "Bengaluru", "pincode": "560025", "state_code": "29"})
    db.seed("customers", {"id": "C2", "firm_id": FIRM, "client_id": CLIENT, "name": "No Pin Traders", "gstin": BUYER, "address": "5 Residency Road",
                          "city": "Bengaluru", "state_code": "29"})
    db.seed("customers", {"id": "C3", "firm_id": FIRM, "client_id": CLIENT, "name": "Overseas Inc", "address": "1 Main Street", "city": "Austin", "state_code": "96"})
    return db


def _invoice(db, one: str, *, lines=None, **over) -> None:
    row = {"id": one, "firm_id": FIRM, "client_id": CLIENT, "customer_id": "C1", "invoice_no": f"INV/{one}", "invoice_date": "2027-01-05", "status": "issued",
           "is_opening": False, "supply_type": "taxable", "invoice_type": "Regular", "supply_state_code": "29", "is_reverse_charge": False,
           "txn_currency": "INR", "taxable_amount_paise": 1_000_00, "igst_paise": 180_00, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0,
           "round_off_paise": 0, "total_paise": 1_180_00, **over}
    db.seed("client_sales_invoices", row)
    for n, ln in enumerate(lines or [{}]):
        db.seed("client_sales_invoice_lines", {"id": f"{one}-{n}", "sales_invoice_id": one, "sort_order": n, "description": "Steel bracket", "hsn_sac": "73089090",
                                               "quantity": "10.000", "unit": "NOS", "rate_paise": 100_00, "discount_paise": 0, "gst_rate_bps": 1800,
                                               "taxable_amount_paise": 1_000_00, "igst_paise": 180_00, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0, **ln})


def _made(db, *asked) -> dict:
    return service.make(db, FIRM, CLIENT, list(asked), today=TODAY)


def _said(made: dict) -> dict[str, list[str]]:
    return {d["id"]: d["problems"] for d in made["documents"]}


def test_the_file_is_made_from_the_books_one_for_each_gstin():
    db = _books()
    _invoice(db, "1")
    _invoice(db, "2", registration_gstin="24AAPFU0939F1Z1")
    made = _made(db, ("invoice", "1"), ("invoice", "2"))
    assert (made["ready"], made["left_out"]) == (2, 0), made["documents"]
    assert {f["gstin"]: f["documents"] for f in made["files"]} == {SELLER: 1, "24AAPFU0939F1Z1": 1}
    entries = {f["gstin"]: json.loads(f["content"])[0] for f in made["files"]}
    assert all(_wrong(e) == [] for e in entries.values())
    assert entries[SELLER]["SellerDtls"]["Addr1"] == "12 Market Road, Camp"
    assert entries["24AAPFU0939F1Z1"]["SellerDtls"]["Loc"] == "Surat", "each registration prints its own address"
    assert made["not_proven"] == rule.NOT_PROVEN


def test_a_document_whose_irn_was_cancelled_is_left_out_and_told_it_needs_a_new_number():
    """POST-A-932: the portal refuses the number for ever. A record cancelled before it carried an IRN leaves the document in."""
    db = _books()
    _invoice(db, "1")
    _invoice(db, "2")
    db.seed("einvoice_records", {"id": "E1", "firm_id": FIRM, "client_id": CLIENT, "sales_invoice_id": "1", "status": "cancelled", "irn": "a" * 64})
    db.seed("einvoice_records", {"id": "E2", "firm_id": FIRM, "client_id": CLIENT, "sales_invoice_id": "2", "status": "cancelled", "irn": None})
    said = _said(_made(db, ("invoice", "1"), ("invoice", "2")))
    assert "raise a new one with a new number" in said["1"][0] and said["2"] == []


def test_a_document_that_cannot_go_in_is_named_and_the_others_still_do():
    db = _books()
    _invoice(db, "1")
    _invoice(db, "2", customer_id="C2")
    _invoice(db, "3", status="draft")
    _invoice(db, "4", is_opening=True)
    _invoice(db, "5")
    db.seed("einvoice_records", {"id": "E5", "firm_id": FIRM, "client_id": CLIENT, "sales_invoice_id": "5", "status": "generated", "irn": "a" * 64})
    said = _said(_made(db, *(("invoice", str(n)) for n in range(1, 6)), ("invoice", "99")))
    assert said["1"] == []
    assert said["2"] == ["The customer's pincode is not recorded."]
    assert said["3"] == [service.NOT_ISSUED] and said["4"] == [service.CARRIED_OVER] and said["5"] == [service.HAS_AN_IRN] and said["99"] == [service.NOT_FOUND]


def test_another_clients_invoice_is_not_found():
    db = _books()
    _invoice(db, "1", client_id="SOMEBODY-ELSE")
    assert _said(_made(db, ("invoice", "1"))) == {"1": [service.NOT_FOUND]}


def test_an_export_billed_in_dollars_is_in_rupees_and_names_the_currency():
    db = _books()
    _invoice(db, "1", customer_id="C3", supply_type="zero_rated", supply_state_code="96", txn_currency="USD", exchange_rate="83.5", txn_taxable=1_000_00,
             taxable_amount_paise=83_500_00, igst_paise=15_030_00, total_paise=98_530_00, port_code="INNSA1",
             lines=[{"quantity": "3.000", "rate_paise": 333_33, "taxable_amount_paise": 999_99, "igst_paise": 180_00},
                    {"quantity": "1.000", "rate_paise": 1, "taxable_amount_paise": 1, "igst_paise": 0, "gst_rate_bps": 0}])
    made = _made(db, ("invoice", "1"))
    entry, = json.loads(made["files"][0]["content"])
    assert _wrong(entry) == [] and entry["ExpDtls"]["ForCur"] == "USD" and entry["ValDtls"]["AssVal"] == 83500.0
    assert sum(i["AssAmt"] for i in entry["ItemList"]) == pytest.approx(83500.0)
    first = entry["ItemList"][0]
    assert first["UnitPrice"] * first["Qty"] >= first["AssAmt"] and first["TotAmt"] - first["AssAmt"] == pytest.approx(first["Discount"])


def test_a_note_is_the_kind_of_supply_its_invoice_was():
    db = _books()
    _invoice(db, "1", invoice_type="SEZ_with_payment")
    db.seed("credit_notes", {"id": "N1", "firm_id": FIRM, "client_id": CLIENT, "customer_id": "C1", "sales_invoice_id": "1", "credit_note_no": "CN/1",
                             "credit_note_date": "2027-01-08", "status": "issued", "taxable_amount_paise": 100_00, "igst_paise": 18_00, "total_paise": 118_00})
    db.seed("credit_note_lines", {"id": "NL1", "credit_note_id": "N1", "description": "Steel bracket", "hsn_sac": "73089090", "quantity": "1", "unit": "NOS",
                                  "rate_paise": 100_00, "gst_rate_bps": 1800, "taxable_amount_paise": 100_00, "igst_paise": 18_00})
    made = _made(db, ("credit_note", "N1"))
    entry, = json.loads(made["files"][0]["content"])
    assert entry["TranDtls"]["SupTyp"] == "SEZWP" and entry["RefDtls"]["PrecDocDtls"][0]["InvNo"] == "INV/1" and _wrong(entry) == []


def test_a_self_invoice_takes_its_lines_from_its_bill():
    db = _books()
    db.seed("vendors", {"id": "V1", "firm_id": FIRM, "client_id": CLIENT, "name": "Unregistered Haulier", "address": "Plot 9", "city": "Nagpur", "pincode": "440001",
                        "state_code": "27", "residential_status": "resident"})
    db.seed("purchase_bills", {"id": "B1", "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "V1", "status": "received", "txn_currency": "INR",
                               "taxable_amount_paise": 1_000_00, "cgst_paise": 25_00, "sgst_paise": 25_00})
    db.seed("purchase_bill_lines", {"id": "BL1", "bill_id": "B1", "description": "Carriage", "hsn_sac": "996511", "quantity": "1", "rate_paise": 1_000_00,
                                    "gst_rate_bps": 500, "taxable_amount_paise": 1_000_00, "cgst_paise": 25_00, "sgst_paise": 25_00})
    db.seed("rcm_documents", {"id": "S1", "firm_id": FIRM, "client_id": CLIENT, "kind": "self_invoice", "vendor_id": "V1", "purchase_bill_id": "B1",
                              "document_no": "SI/1", "document_date": "2027-01-05", "taxable_paise": 1_000_00, "cgst_paise": 25_00, "sgst_paise": 25_00})
    made = _made(db, ("self_invoice", "S1"))
    entry, = json.loads(made["files"][0]["content"])
    assert entry["TranDtls"]["SupTyp"] == "RCMDOM" and entry["BuyerDtls"]["Gstin"] == SELLER and entry["ValDtls"]["TotInvVal"] == 1050.0
    db.table("purchase_bill_lines").update({"cgst_paise": 20_00}).eq("id", "BL1").execute()
    assert "Its lines come to" in _said(_made(db, ("self_invoice", "S1")))["S1"][0]


# ── the route ───────────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_route_answers_the_file_keeps_an_audit_row_and_records_no_irn(monkeypatch):
    import services.audit_service as audit
    db, kept = _books(), []
    _invoice(db, "1")
    _invoice(db, "2", customer_id="C2")
    monkeypatch.setattr(router, "_import_db", lambda: db)
    monkeypatch.setattr(router, "assert_client_access", lambda *_a, **_k: None)
    monkeypatch.setattr(router, "ist_today", lambda: __import__("datetime").date(2027, 1, 20))
    monkeypatch.setattr(audit, "log_event", lambda *a, **k: kept.append((a, k)))
    asked = router.PortalFileRequest(client_id=CLIENT, documents=[{"kind": "invoice", "id": "1"}, {"kind": "invoice", "id": "2"}])
    data = router.make_the_portals_upload_file(asked, CALLER)["data"]
    assert (data["ready"], data["left_out"], len(data["files"])) == (1, 1, 1)
    (args, kwargs), = kept
    assert args == (FIRM, "einvoice_upload_file", CLIENT, "made") and kwargs["new_data"]["documents"] == ["invoice INV/1"]
    assert db.table("einvoice_records").select("*").execute().data == []


def test_the_route_asks_whose_client_it_is(monkeypatch):
    from fastapi import HTTPException

    def refuse(*_a, **_k):
        raise HTTPException(404, detail="Client not found")
    monkeypatch.setattr(router, "assert_client_access", refuse)
    with pytest.raises(HTTPException) as e:
        router.make_the_portals_upload_file(router.PortalFileRequest(client_id=CLIENT, documents=[{"kind": "invoice", "id": "1"}]), CALLER)
    assert e.value.status_code == 404
