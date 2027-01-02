"""The e-way bill portal's two bulk files are written in the portal's own shape, and a bill that cannot be written truly is left out by name (POST-B-116).

WHAT THE FILES ARE HELD TO, all of it the portal's own and stored in `docs/compliance/sources/e-way-bill/`: the JSON schema of each file, the code by which
its Excel tools write one, whose keys in their order are the file's, and the lists of units and States those tools offer.
"""
from __future__ import annotations

import json
import re
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from fastapi import HTTPException

import routers.eway_bill as router
from domain.gst import eway_upload_file as rule, uqc
from domain.gst.irp_upload_file import Party
from services import eway_upload_service as service
from tests.e2e_harness import FakeDB
from tests import stores

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "e-way-bill"
TODAY = "2026-12-20"
SELLER, BUYER, HOME_BUYER = "27AAPFU0939F1ZV", "29AAGCB7383J1Z4", "27AAGCB7383J1Z8"


def _text(name: str) -> str:
    return (SOURCES / name).read_text(encoding="utf-8")


# ── the portal's own schema, keys and lists ─────────────────────────────────────────────────────────────────────────────────

def _schema(name: str, after: str) -> dict:
    text = _text(name)
    body = text[text.index("=== Schema"):text.index(after)]
    return json.loads(body[body.index("{"):])


GENERATION = _schema("bulk-generation-format-1.1.1026.txt", "=== Validations")
VEHICLE = _schema("vehicle-update-format-1.1.1026.txt", "=== Validation A1")
#: What the portal's own sample and tool write and its schema, taken to the letter, refuses: a transaction type is a number there and its list is text, and
#: "URP" is three characters where a GSTIN is fifteen.
_SCHEMA_CONTRADICTS_ITS_SAMPLE = {"transType", "toGstin", "docDate"}


def _wrong(value, schema, at: str = "$") -> list[str]:
    if isinstance(value, list):
        one = schema["items"][0] if isinstance(schema["items"], list) else schema["items"]
        return [e for n, v in enumerate(value) for e in _wrong(v, one, f"{at}[{n}]")]
    if isinstance(value, dict):
        out = [f"{at}.{k} is missing" for k in schema.get("required", []) if k not in value]
        for k, v in value.items():
            if k not in schema["properties"]:
                out.append(f"{at}.{k} is not in the schema")
            elif k not in _SCHEMA_CONTRADICTS_ITS_SAMPLE:
                out += _wrong(v, schema["properties"][k], f"{at}.{k}")
        return out
    kind = schema["type"]
    good = isinstance(value, str) if kind == "string" else isinstance(value, int) if kind == "integer" else isinstance(value, (int, float))
    if not good or isinstance(value, bool):
        return [f"{at} {value!r} is not a {kind}"]
    out = []
    if kind == "string" and not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 10 ** 6):
        out.append(f"{at} has {len(value)} characters")
    if kind == "string" and "enum" in schema and value not in schema["enum"]:
        out.append(f"{at} {value!r} is not one of {schema['enum']}")
    if kind != "string" and not schema.get("minimum", -1e18) <= value <= schema.get("maximum", 1e18):
        out.append(f"{at} {value} is outside what the schema takes")
    if kind == "number" and "multipleOf" in schema and round(value / schema["multipleOf"]) * schema["multipleOf"] != pytest.approx(value):
        out.append(f"{at} {value} is finer than {schema['multipleOf']}")
    return out


def _keys_the_tool_writes(name: str) -> list[str]:
    text = _text(name)
    code = text[text.index("== HOW THE TOOL WRITES THE FILE"):]
    return list(dict.fromkeys(re.findall(r'Chr\(34\) & "(\w+)" & Chr\(34\) & ":', code)))


def _listed(section: str) -> dict[str, str]:
    text = _text("bulk-generation-tool-2026-10-05.txt")
    body = text[text.index(f"== {section}\n"):].split("\n\n")[0]
    return {code.strip(): word.strip() for word, code in (ln.split(" | ") for ln in body.splitlines()[1:])}


def test_the_keys_and_their_order_are_the_portals_tools():
    file = json.loads(rule.generation_file([_bill()], TODAY))
    bill = file["billLists"][0]
    written = [*file, *(k for k in bill if k != "itemList"), "itemList", *bill["itemList"][0]]
    assert written == _keys_the_tool_writes("bulk-generation-tool-2026-10-05.txt")
    change = json.loads(rule.vehicle_file(SELLER, ["291000000001"], _change(), TODAY))
    assert [*change, *change["vehicleUpdts"][0]] == _keys_the_tool_writes("vehicle-update-tool-2026-10-05.txt")
    for text in map(_text, ("bulk-generation-tool-2026-10-05.txt", "vehicle-update-tool-2026-10-05.txt")):
        assert f'Chr(34) & "version" & Chr(34) & ":" & Chr(34) & "{rule.VERSION}"' in text


def test_the_states_and_the_units_are_the_ones_the_tool_offers():
    states = _listed("STATES")
    assert set(rule.STATES) == {c.zfill(2) for c in states} - {"99"} and states["99"] == "OTHER COUNTRIES"
    old_names = {"21": "ORISSA", "34": "PONDICHERRY"}
    assert all(old_names.get(c, name.upper()) == states[str(int(c))] for c, name in rule.STATES.items())
    assert set(_listed("UNITS")) == uqc.VALID_UQC_CODES


def test_the_screens_reasons_for_a_challan_are_the_portals():
    screen = (Path(__file__).resolve().parents[2] / "web" / "lib" / "einvoice" / "ewayMovement.ts").read_text(encoding="utf-8")
    offered = re.search(r"CHALLAN_SUB_TYPES: \[string, string\]\[\] = \[(.*?)\n\];", screen, re.S)
    assert offered and {int(c): w for c, w in re.findall(r'\["(\d+)", "([^"]+)"\]', offered.group(1))} == rule.CHALLAN_SUB_TYPES
    change = (Path(__file__).resolve().parents[2] / "web" / "components" / "gst" / "EwayPortalFile.tsx").read_text(encoding="utf-8")
    listed = change[change.index('<Field label="Why">'):].split("</select>")[0]
    assert {int(c): w for c, w in re.findall(r'<option value="(\d)">([^<]+)</option>', listed)} == rule.CHANGE_REASONS


def test_the_schema_check_refuses_what_it_should():
    entry = rule.entry(_bill(), TODAY)
    assert _wrong(entry, GENERATION["properties"]["billLists"]["items"]) == []
    entry["fromPincode"] = "411001"
    entry.pop("docNo")
    assert len(_wrong(entry, GENERATION["properties"]["billLists"]["items"])) == 2


# ── one bill ────────────────────────────────────────────────────────────────────────────────────────────────────────────────

CLIENT_PARTY = Party(name="Sample Works & Co.", gstin=SELLER, address="12 Market Road", place="Pune", pincode="411001", state_code="27")
CUSTOMER = Party(name="Sample Buyer", gstin=BUYER, address="4 Residency Road", place="Bengaluru", pincode="560025", state_code="29")
ROAD = rule.Transport(mode="road", vehicle_type="regular", vehicle_number="mh 12-ab 1234", distance_km=840, document_date="2026-12-15")


def _line(**over) -> rule.Goods:
    return replace(rule.Goods(description="Steel bracket", hsn="73089090", quantity="10.000", unit="NOS", taxable_paise=60_000_00, rate_bps=1800,
                              igst_paise=10_800_00), **over)


def _bill(**over) -> rule.Bill:
    made = rule.Bill(document_type=rule.TAX_INVOICE, number="INV/26-27/001", date="2026-12-15", client=CLIENT_PARTY, party=CUSTOMER, dispatch=rule.Place(),
                     ship_to=rule.Place(), transport=ROAD, goods=[_line()], total_paise=70_800_00)
    return replace(made, **over)


def _challan(**over) -> rule.Bill:
    return _bill(**{"document_type": rule.DELIVERY_CHALLAN, "number": "DC/7", "goods": [_line(rate_bps=0, igst_paise=0)], "total_paise": 60_000_00,
                    "sub_type": rule.JOB_WORK, **over})


def _written(bill: rule.Bill) -> dict:
    entry = rule.entry(bill, TODAY)
    assert _wrong(entry, GENERATION["properties"]["billLists"]["items"]) == []
    return entry


def _refused(bill: rule.Bill) -> str:
    said = rule.problems(bill, TODAY)
    assert said, "it was let through"
    with pytest.raises(ValueError):
        rule.entry(bill, TODAY)
    return " ".join(said)


def test_an_ordinary_sale_by_road():
    e = _written(_bill())
    assert (e["supplyType"], e["subSupplyType"], e["docType"], e["transType"], e["docDate"]) == ("O", 1, "INV", 1, "15/12/2026")
    assert (e["fromGstin"], e["fromTrdName"], e["fromPincode"], e["fromStateCode"], e["actualFromStateCode"]) == (SELLER, "Sample Works Co.", 411001, 27, 27)
    assert (e["toGstin"], e["toPlace"], e["toPincode"], e["toStateCode"], e["actualToStateCode"]) == (BUYER, "Bengaluru", 560025, 29, 29)
    assert (e["totalValue"], e["igstValue"], e["cgstValue"], e["OthValue"], e["totInvValue"]) == (60000.0, 10800.0, 0.0, 0.0, 70800.0)
    assert (e["transMode"], e["transDistance"], e["vehicleNo"], e["vehicleType"], e["transDocDate"]) == (1, 840, "MH12AB1234", "R", "15/12/2026")
    assert e["itemList"] == [{"itemNo": 1, "productName": "Steel bracket", "productDesc": "Steel bracket", "hsnCode": "73089090", "quantity": 10.0, "qtyUnit": "NOS",
                              "taxableAmount": 60000.0, "sgstRate": 0, "cgstRate": 0, "igstRate": 18.0, "cessRate": 0, "cessNonAdvol": 0}]


def test_within_a_state_the_rate_is_halved_between_the_two_taxes():
    at_home = replace(CUSTOMER, gstin=HOME_BUYER, state_code="27", pincode="411002", place="Pune")
    e = _written(_bill(party=at_home, goods=[_line(igst_paise=0, cgst_paise=750_00, sgst_paise=750_00, rate_bps=250)], total_paise=61_500_00))
    assert (e["itemList"][0]["cgstRate"], e["itemList"][0]["sgstRate"], e["itemList"][0]["igstRate"]) == (1.25, 1.25, 0)
    assert (e["cgstValue"], e["sgstValue"]) == (750.0, 750.0)


def test_the_tax_must_be_the_kind_the_two_gstins_ask_for_unless_one_is_in_an_sez():
    at_home = replace(CUSTOMER, gstin=HOME_BUYER, state_code="27")
    assert "asks for CGST and SGST" in _refused(_bill(party=at_home))
    assert "asks for IGST" in _refused(_bill(goods=[_line(igst_paise=0, cgst_paise=5_400_00, sgst_paise=5_400_00)]))
    assert _written(_bill(party=at_home, sez=True))["igstValue"] == 10800.0


def test_a_charge_beside_the_lines_and_a_rounding_are_the_other_value():
    assert _written(_bill(total_paise=70_799_60))["OthValue"] == -0.4
    assert _written(_bill(total_paise=71_000_00))["OthValue"] == 200.0
    assert "allows a difference of Rs 2" in _refused(_bill(total_paise=70_000_00))


def test_goods_sent_somewhere_other_than_the_buyers_address():
    site = rule.Place("33", "Plot 9, SIPCOT", "Hosur", "635109")
    e = _written(_bill(ship_to=site))
    assert (e["transType"], e["toGstin"], e["toStateCode"], e["actualToStateCode"], e["toPlace"], e["toPincode"]) == (2, BUYER, 29, 33, "Hosur", 635109)
    works = rule.Place("24", "Shed 4", "Vapi", "396191")
    e = _written(_bill(dispatch=works))
    assert (e["transType"], e["fromStateCode"], e["actualFromStateCode"], e["fromPincode"]) == (3, 27, 24, 396191)
    assert _written(_bill(dispatch=works, ship_to=site))["transType"] == 4
    assert "pincode of the place the goods go to is not recorded" in _refused(_bill(ship_to=rule.Place("33")))
    assert "\"Ship to\" is not a State of India" in _refused(_bill(ship_to=rule.Place("Hosur")))


def test_the_state_typed_is_the_buyers_own_so_nothing_is_elsewhere():
    assert _written(_bill(dispatch=rule.Place("27"), ship_to=rule.Place("29")))["transType"] == 1


def test_an_export_goes_to_the_port_and_is_billed_abroad():
    abroad = Party(name="Overseas Inc", gstin=None, address="1 Main Street", place="Austin", pincode=None, state_code="96")
    port = rule.Place("27", "Nhava Sheva", "Navi Mumbai", "400707")
    e = _written(_bill(export=True, party=abroad, ship_to=port))
    assert (e["subSupplyType"], e["toGstin"], e["toStateCode"], e["actualToStateCode"], e["toPincode"], e["transType"]) == (3, "URP", 99, 27, 400707, 2)
    assert "for an export is the port's" in _refused(_bill(export=True, party=abroad))
    assert "only to a buyer without one" in _refused(_bill(export=True, ship_to=port))


def test_an_unregistered_buyer_is_urp_and_needs_a_state():
    walk_in = replace(CUSTOMER, gstin=None)
    assert (_written(_bill(party=walk_in))["toGstin"], _written(_bill(party=walk_in))["toStateCode"]) == ("URP", 29)
    assert "no State recorded" in _refused(_bill(party=replace(walk_in, state_code=None)))


def test_a_composition_dealers_document_is_a_bill_of_supply_with_no_tax():
    e = _written(_bill(document_type=rule.BILL_OF_SUPPLY, goods=[_line(igst_paise=0)], total_paise=60_000_00))
    assert (e["docType"], e["itemList"][0]["igstRate"]) == ("BIL", 0)
    assert "may not collect" in _refused(_bill(document_type=rule.BILL_OF_SUPPLY))


def test_goods_on_a_challan():
    e = _written(_challan())
    assert (e["docType"], e["subSupplyType"], e["toGstin"], e["totInvValue"]) == ("CHL", 4, BUYER, 60000.0)
    assert "10,800" in _refused(_challan(goods=[_line()], total_paise=70_800_00))
    assert "Say why the goods move" in _refused(_challan(sub_type=None))
    assert "in words" in _refused(_challan(sub_type=rule.OTHERS))
    e = _written(_challan(sub_type=rule.OTHERS, sub_type_words="Sent on approval"))
    assert (e["subSupplyType"], e["subSupplyDesc"]) == (8, "Sent on approval")
    assert "only to a party with a GSTIN" in _refused(_challan(sub_type=rule.OTHERS, sub_type_words="Sent on approval", party=replace(CUSTOMER, gstin=None)))


@pytest.mark.parametrize("sub", [rule.OWN_USE, rule.LINE_SALES, rule.RECIPIENT_NOT_KNOWN, rule.EXHIBITION])
def test_goods_nobody_has_bought_are_consigned_to_the_client_itself(sub):
    e = _written(_challan(sub_type=sub, party=replace(CUSTOMER, gstin=None)))
    assert (e["toGstin"], e["toStateCode"], e["actualToStateCode"], e["toPlace"], e["transType"]) == (SELLER, 27, 29, "Bengaluru", 2)


@pytest.mark.parametrize("over, said", [
    ({"vehicle_number": None}, "Give the vehicle's number, or the ID"),
    ({"document_date": None}, "asks for the transport date"),
    ({"vehicle_number": "PUNE 1"}, "not in a form the portal takes"),
    ({"distance_km": None}, "1 to 4000 km"),
    ({"distance_km": 4001}, "1 to 4000 km"),
    ({"mode": None}, "How the goods move is not recorded"),
    ({"mode": "rail"}, "By rail the portal asks"),
    ({"mode": "air", "document_no": "AWB1", "document_date": None}, "By air the portal asks"),
    ({"mode": "ship", "vehicle_number": None}, "By ship the portal asks"),
    ({"transporter_id": "TRANS1"}, "not 15 characters"),
    ({"document_date": "2026-12-14"}, "not between the document's own date and today"),
    ({"document_date": "2026-12-21"}, "not between the document's own date and today"),
])
def test_what_the_portal_asks_of_the_transport(over, said):
    assert said in _refused(_bill(transport=replace(ROAD, **over)))


def test_each_way_of_moving_is_written_with_the_vehicle_type_the_portal_takes():
    by_rail = _written(_bill(transport=replace(ROAD, mode="rail", document_no="RR/77")))
    assert (by_rail["transMode"], by_rail["vehicleType"], by_rail["vehicleNo"], by_rail["transDocNo"]) == (2, "R", "", "RR/77")
    assert _written(_bill(transport=replace(ROAD, mode="ship")))["vehicleType"] == "O"
    assert _written(_bill(transport=replace(ROAD, vehicle_type="over_dimensional")))["vehicleType"] == "O"
    handed_over = _written(_bill(transport=rule.Transport(mode="road", vehicle_type="regular", distance_km=840, transporter_id="27aaacg0569p1z3", transporter_name="Sample Transport")))
    assert (handed_over["transporterId"], handed_over["vehicleNo"], handed_over["transDocDate"]) == ("27AAACG0569P1Z3", "", "")
    # The format makes it "Mandatory If Trans Mode is Road", and a kind nobody had said was written as regular.
    assert "Say whether the vehicle is a regular one" in _refused(_bill(transport=replace(ROAD, vehicle_type=None)))


@pytest.mark.parametrize("number, taken", [("MH12AB1234", True), ("MH12A1234", True), ("MH121234", True), ("MHA1234", True), ("MH123A1234", True), ("MH12ABC1234", True),
                                           ("TRMH12AB1234", True), ("NP12345", True), ("22BH1234AA", False), ("1234", False)])
def test_the_forms_of_a_vehicle_number_are_the_portals(number, taken):
    assert (rule.problems(_bill(transport=replace(ROAD, vehicle_number=number)), TODAY) == []) is taken


@pytest.mark.parametrize("over, said", [
    ({"number": "INV#1"}, "is not one the portal takes"), ({"date": "2026-12-21"}, "has not come"), ({"goods": []}, "has no lines"),
    ({"goods": [_line(hsn="996511", is_service=True)]}, "Every line is a service"), ({"goods": [_line(hsn="730")]}, "not 4, 6 or 8 digits"),
    ({"goods": [_line(unit="LORRY")]}, "not one of the GST unit codes"), ({"goods": [_line(cess_specific_paise_per_unit=400_00)]}, "charges cess by the unit"),
    ({"client": replace(CLIENT_PARTY, gstin="27AAPFU0939F1ZW")}, "The client's GSTIN"), ({"client": replace(CLIENT_PARTY, pincode=None)}, "leave from is not recorded"),
])
def test_a_document_that_cannot_go_in_says_why(over, said):
    assert said in _refused(_bill(**over))


def test_a_service_beside_the_goods_stays_on_the_bill_and_the_main_code_is_the_goods():
    e = _written(_bill(goods=[_line(description="Fitting", hsn="998739", is_service=True, unit=None, quantity=None, taxable_paise=90_000_00, igst_paise=16_200_00), _line()],
                       total_paise=177_000_00))
    assert (e["mainHsnCode"], e["itemList"][0]["qtyUnit"], e["itemList"][0]["quantity"]) == ("73089090", "OTH", 0.0)


def test_a_long_address_is_broken_between_words_and_a_character_the_portal_does_not_take_is_a_space():
    e = _written(_bill(client=replace(CLIENT_PARTY, address="Gala No. 4 (rear) " + "Industrial Estate " * 9)))
    assert len(e["fromAddr1"]) <= 120 and e["fromAddr1"].startswith("Gala No. 4 rear Industrial") and e["fromAddr2"].split()[0] in ("Industrial", "Estate")


def test_one_file_is_one_registrations():
    with pytest.raises(ValueError):
        rule.generation_file([_bill(), _bill(client=replace(CLIENT_PARTY, gstin="24AAPFU0939F1Z1"))], TODAY)


# ── a change of vehicle ─────────────────────────────────────────────────────────────────────────────────────────────────────

def _change(**over) -> rule.VehicleChange:
    return replace(rule.VehicleChange(reason=rule.BREAKDOWN, from_place="Kolhapur", from_state="27", vehicle_number="MH09CD4321", vehicle_type="regular"), **over)


def test_several_bills_go_on_one_vehicle():
    file = json.loads(rule.vehicle_file(SELLER, ["291000000001", "29100000000222"], _change(), TODAY))
    assert _wrong(file, VEHICLE) == [] and file["userGstin"] == SELLER
    assert [u["ewbno"] for u in file["vehicleUpdts"]] == [291000000001, 29100000000222]
    assert file["vehicleUpdts"][0] == {"ewbno": 291000000001, "transMode": 1, "vehicleType": "R", "vehicleNo": "MH09CD4321", "docNo": "", "docDate": "",
                                       "fromPlace": "Kolhapur", "fromState": 27, "reason": 1, "remark": ""}


@pytest.mark.parametrize("over, said", [
    ({"vehicle_number": None}, "By road the portal asks"), ({"reason": 9}, "Say why"), ({"reason": rule.OTHER_REASON}, "in a few words"), ({"from_place": " "}, "Give the place"),
    ({"mode": "rail"}, "By rail the portal asks"), ({"document_date": "2026-12-21"}, "has not come"), ({"from_state": "99"}, "not a State of India"),
    ({"mode": "ship"}, "By ship the portal asks"), ({"vehicle_number": "X"}, "not in a form"),
])
def test_what_the_portal_asks_of_a_change_of_vehicle(over, said):
    assert said in " ".join(rule.change_problems(_change(**over), TODAY))
    with pytest.raises(ValueError):
        rule.vehicle_file(SELLER, ["291000000001"], _change(**over), TODAY)


# ── read from the books ─────────────────────────────────────────────────────────────────────────────────────────────────────

FIRM, CLIENT = "FIRM-W", "CLI-W"
CALLER = {"id": "u1", "auth_user_id": "a1", "firm_id": FIRM, "role": "Partner", "email": "ca@example.test"}


def _books(**client) -> FakeDB:
    db = FakeDB()
    db.seed("clients", {"id": CLIENT, "firm_id": FIRM, "legal_name": "Sample Works", "gstin": SELLER, "state_code": "27", "address_line1": "12 Market Road",
                        "city": "Pune", "pincode": "411001", **client})
    db.seed("client_gst_registrations", {"id": "R2", "firm_id": FIRM, "client_id": CLIENT, "gstin": "24AAPFU0939F1Z1", "state_code": "24", "address_line1": "8 Ring Road",
                                         "city": "Surat", "pincode": "395002", "registration_type": "regular"})
    db.seed("customers", {"id": "C1", "firm_id": FIRM, "client_id": CLIENT, "name": "Sample Buyer", "gstin": BUYER, "address": "4 Residency Road", "city": "Bengaluru",
                          "pincode": "560025", "state_code": "29"})
    db.seed("vendors", {"id": "V1", "firm_id": FIRM, "client_id": CLIENT, "name": "Sample Job Worker", "gstin": None, "address": "Plot 9, MIDC", "city": "Nashik",
                        "pincode": "422010", "state_code": "27"})
    return db


def _invoice(db, one: str, **over) -> None:
    db.seed("client_sales_invoices", {
        "id": one, "firm_id": FIRM, "client_id": CLIENT, "customer_id": "C1", "invoice_no": f"INV/{one}", "invoice_date": "2026-12-15", "status": "issued", "is_opening": False,
        "supply_type": "taxable", "invoice_type": "Regular", "txn_currency": "INR", "taxable_amount_paise": 60_000_00, "igst_paise": 10_800_00, "cgst_paise": 0, "sgst_paise": 0,
        "cess_paise": 0, "round_off_paise": 0, "total_paise": 70_800_00, **over})
    db.seed("client_sales_invoice_lines", {"id": f"{one}-1", "sales_invoice_id": one, "description": "Steel bracket", "hsn_sac": "73089090", "quantity": "10.000", "unit": "NOS",
                                           "gst_rate_bps": 1800, "taxable_amount_paise": 60_000_00, "igst_paise": over.get("igst_paise", 10_800_00), "cgst_paise": 0, "sgst_paise": 0})


def _challan_row(db, one: str, **over) -> None:
    db.seed("delivery_challans", {"id": one, "firm_id": FIRM, "client_id": CLIENT, "vendor_id": "V1", "document_no": f"DC/{one}", "document_date": "2026-12-15", "status": "issued",
                                  "reason": "job_work", "consignee_name": "Sample Job Worker", "total_paise": 40_000_00, "vehicle_no": "MH15AB1234", **over})
    db.seed("delivery_challan_lines", {"id": f"{one}-1", "firm_id": FIRM, "challan_id": one, "line_order": 1, "description": "Castings", "hsn_sac": "7325", "quantity": "4", "unit": "NOS",
                                       "gst_rate_percent": "18", "taxable_amount_paise": 40_000_00})


def _record(db, one: str, **over) -> None:
    db.seed("eway_bill_records", {"id": one, "firm_id": FIRM, "client_id": CLIENT, "status": "draft", "invoice_number": f"N/{one}", "dispatch_from": "27", "ship_to": "29",
                                  "transport_mode": "road", "vehicle_type": "regular", "vehicle_number": "MH12AB1234", "distance_km": 840, "transport_doc_date": "2026-12-16", **over})


def _made(db, *ids) -> dict:
    return service.make(db, FIRM, CLIENT, list(ids), today=TODAY)


def _said(made: dict) -> dict[str, list[str]]:
    return {d["id"]: d["problems"] for d in made["documents"]}


def test_the_file_is_made_from_the_books_one_for_each_gstin():
    db = _books()
    _invoice(db, "1")
    _invoice(db, "2", registration_gstin="24AAPFU0939F1Z1")
    _record(db, "R1", sales_invoice_id="1")
    _record(db, "R2", sales_invoice_id="2", dispatch_from="24")
    made = _made(db, "R1", "R2")
    assert (made["ready"], made["left_out"]) == (2, 0), made["documents"]
    bills = {f["gstin"]: json.loads(f["content"])["billLists"][0] for f in made["files"]}
    assert bills[SELLER]["docNo"] == "INV/1" and bills["24AAPFU0939F1Z1"]["fromPlace"] == "Surat"
    assert all(_wrong(b, GENERATION["properties"]["billLists"]["items"]) == [] for b in bills.values()) and made["not_proven"] == rule.NOT_PROVEN


def test_a_challan_takes_its_own_vehicle_its_reason_and_the_job_workers_address():
    db = _books()
    _challan_row(db, "D1")
    _record(db, "R1", delivery_challan_id="D1", ship_to="27", vehicle_number=None)
    bill, = json.loads(_made(db, "R1")["files"][0]["content"])["billLists"]
    assert (bill["docType"], bill["subSupplyType"], bill["vehicleNo"], bill["toGstin"], bill["toPincode"], bill["totInvValue"]) == ("CHL", 4, "MH15AB1234", "URP", 422010, 40000.0)


def test_a_site_typed_on_the_challan_does_not_take_the_masters_pincode():
    db = _books()
    _challan_row(db, "D1", consignee_address="Gate 3, Sinnar")
    _record(db, "R1", delivery_challan_id="D1", ship_to="27")
    assert _said(_made(db, "R1"))["R1"] == ["The pincode of the place the goods go to is not recorded."]
    db.table("eway_bill_records").update({"ship_to_address": "Gate 3, Sinnar", "ship_to_place": "Sinnar", "ship_to_pincode": "422103"}).eq("id", "R1").execute()
    bill, = json.loads(_made(db, "R1")["files"][0]["content"])["billLists"]
    assert (bill["toPincode"], bill["toPlace"], bill["transType"]) == (422103, "Sinnar", 2)


def test_a_challan_whose_reason_is_not_one_of_the_portals_asks_for_one():
    db = _books()
    _challan_row(db, "D1", reason="sale_on_approval", vendor_id=None, customer_id="C1", consignee_name="Sample Buyer")
    _record(db, "R1", delivery_challan_id="D1")
    assert "Say why the goods move" in _said(_made(db, "R1"))["R1"][0]
    db.table("eway_bill_records").update({"sub_supply_type": 8, "sub_supply_desc": "On approval"}).eq("id", "R1").execute()
    assert json.loads(_made(db, "R1")["files"][0]["content"])["billLists"][0]["subSupplyDesc"] == "On approval"


def test_a_composition_clients_invoice_is_a_bill_of_supply():
    db = _books(gst_registration_type="composition")
    _invoice(db, "1", igst_paise=0, total_paise=60_000_00)
    _record(db, "R1", sales_invoice_id="1")
    assert json.loads(_made(db, "R1")["files"][0]["content"])["billLists"][0]["docType"] == "BIL"


def test_an_exempt_sale_moves_under_a_bill_of_supply_too():
    """CGST s.31(3)(c) names it beside the composition levy, and the file called it a tax invoice (POST-A-919)."""
    db = _books()
    _invoice(db, "1", supply_type="exempt", igst_paise=0, total_paise=60_000_00)
    _record(db, "R1", sales_invoice_id="1")
    assert json.loads(_made(db, "R1")["files"][0]["content"])["billLists"][0]["docType"] == "BIL"


def test_a_record_that_cannot_go_in_is_named_and_the_others_still_do():
    db = _books()
    _invoice(db, "1")
    _invoice(db, "2", status="draft")
    _invoice(db, "3", is_opening=True)
    _challan_row(db, "D1", status="cancelled")
    _record(db, "R1", sales_invoice_id="1")
    _record(db, "R2", sales_invoice_id="2")
    _record(db, "R3", sales_invoice_id="3")
    _record(db, "R4", delivery_challan_id="D1")
    _record(db, "R5", sales_invoice_id="1", status="generated", ewb_number="291000000001")
    _record(db, "R6", sales_invoice_id="1", status="cancelled")
    _record(db, "R7")
    _record(db, "R8", sales_invoice_id="1", client_id="SOMEBODY-ELSE")
    made = _made(db, *(f"R{n}" for n in range(1, 9)))
    assert _said(made) == {"R1": [], "R2": [service.NOT_ISSUED], "R3": [service.CARRIED_OVER], "R4": [service.CHALLAN_CANCELLED], "R5": [service.HAS_A_NUMBER],
                           "R6": [service.CANCELLED], "R7": [service.NO_DOCUMENT], "R8": [service.NOT_FOUND]}
    assert (made["ready"], made["left_out"], len(made["files"])) == (1, 7, 1)


def test_the_vehicle_is_changed_only_on_a_bill_that_is_live_and_the_clients_to_change():
    db = _books()
    _invoice(db, "1", registration_gstin="24AAPFU0939F1Z1")
    live = {"status": "generated", "ewb_valid_upto": "2026-12-20T18:29:00+00:00"}
    _record(db, "R1", ewb_number="291000000001", **live)
    _record(db, "R2", ewb_number="291000000002", sales_invoice_id="1", **{**live, "status": "extended"})
    _record(db, "R3", sales_invoice_id="1")
    _record(db, "R4", ewb_number="291000000004", status="generated", ewb_valid_upto="2026-12-19")
    _record(db, "R5", ewb_number="291000000005", transporter_id="27AAACG0569P1Z3", transporter_name="Sample Transport", **live)
    _record(db, "R6", ewb_number="291000000006", transporter_id=SELLER, **live)
    _record(db, "R7", ewb_number="12", **live)
    made = service.make_vehicle_file(db, FIRM, CLIENT, [f"R{n}" for n in range(1, 9)], _change(), today=TODAY)
    said = _said(made)
    assert [said[f"R{n}"] for n in (1, 2, 6)] == [[], [], []] and said["R3"] == [service.NOT_ON_THE_ROAD] and said["R8"] == [service.NOT_FOUND]
    assert "Its validity ended on 19" in said["R4"][0] and "Sample Transport" in said["R5"][0] and "is not the 12 digits" in said["R7"][0]
    assert {f["gstin"]: [u["ewbno"] for u in json.loads(f["content"])["vehicleUpdts"]] for f in made["files"]} == {
        "24AAPFU0939F1Z1": [291000000002], SELLER: [291000000001, 291000000006]}


# ── the routes ──────────────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def routes(monkeypatch):
    db, kept = _books(), []
    monkeypatch.setattr(router, "_bulk_db", lambda: db)
    monkeypatch.setattr(router, "assert_client_access", lambda *_a, **_k: None)
    monkeypatch.setattr(router, "ist_today", lambda: date(2026, 12, 20))
    monkeypatch.setattr(router, "log_event", lambda *a, **k: kept.append((a, k)))
    return db, kept


def test_the_routes_answer_the_files_and_change_no_record(routes):
    db, kept = routes
    _invoice(db, "1")
    _record(db, "R1", sales_invoice_id="1")
    _record(db, "R2", sales_invoice_id="1", status="generated", ewb_number="291000000001", ewb_valid_upto="2026-12-22")
    before = db.table("eway_bill_records").select("*").execute().data
    data = router.make_the_portals_generation_file(router.BulkFileRequest(client_id=CLIENT, record_ids=["R1", "R2"]), CALLER)["data"]
    assert (data["ready"], data["left_out"]) == (1, 1)
    moved = router.make_the_portals_vehicle_file(
        router.VehicleFileRequest(client_id=CLIENT, record_ids=["R2"], reason=1, from_place="Kolhapur", vehicle_number="MH09CD4321", vehicle_type="regular"), CALLER)["data"]
    assert moved["ready"] == 1 and db.table("eway_bill_records").select("*").execute().data == before
    assert [(a[1], k["new_data"]["documents"]) for a, k in kept] == [("eway_generation_file", ["N/R1"]), ("eway_vehicle_file", ["291000000001"])]


def test_a_vehicle_file_that_the_portal_would_refuse_is_refused_in_words(routes):
    with pytest.raises(HTTPException) as e:
        router.make_the_portals_vehicle_file(router.VehicleFileRequest(client_id=CLIENT, record_ids=["R2"], reason=3, from_place="Kolhapur"), CALLER)
    assert e.value.status_code == 422 and "in a few words" in e.value.detail and "By road" in e.value.detail


@pytest.mark.parametrize("ask", [lambda: router.make_the_portals_generation_file(router.BulkFileRequest(client_id=CLIENT, record_ids=["R1"]), CALLER),
                                 lambda: router.make_the_portals_vehicle_file(router.VehicleFileRequest(client_id=CLIENT, record_ids=["R1"], reason=1, from_place="X"), CALLER)])
def test_the_routes_ask_whose_client_it_is(monkeypatch, ask):
    def refuse(*_a, **_k):
        raise HTTPException(404, detail="Client not found")
    monkeypatch.setattr(router, "assert_client_access", refuse)
    with pytest.raises(HTTPException) as e:
        ask()
    assert e.value.status_code == 404


def test_a_draft_is_completed_and_a_numbered_bill_is_not(monkeypatch):
    stores.EWAY_BILL_RECORDS.hold({})
    monkeypatch.setattr(router, "can_access_client", lambda *_a, **_k: True)
    monkeypatch.setattr(router, "assert_client_access", lambda *_a, **_k: None)
    made = router.create_eway_bill(router.CreateEWayBillRequest(
        client_id=CLIENT, invoice_number="INV/1", dispatch_from="27", ship_to="33", goods_description="Brackets", taxable_value_paise=100, ship_to_pincode=" 635109 ",
        ship_to_place="  ", transport_doc_date="2026-12-15"), CALLER)["data"]
    assert (made["ship_to_pincode"], made["transport_doc_date"]) == ("635109", "2026-12-15") and not made.get("ship_to_place")
    done = router.complete_a_draft(made["id"], router.CompleteEWayBillRequest(vehicle_number="MH12AB1234", transport_doc_date=None), CALLER)["data"]
    assert (done["vehicle_number"], done["transport_doc_date"], done["ship_to_pincode"]) == ("MH12AB1234", None, "635109"), "only what was sent moves"
    for sent, code in ((router.CompleteEWayBillRequest(), 422), (router.CompleteEWayBillRequest(ship_to=None), 422)):
        with pytest.raises(HTTPException) as e:
            router.complete_a_draft(made["id"], sent, CALLER)
        assert e.value.status_code == code
    stores.EWAY_BILL_RECORDS[made["id"]]["status"] = "generated"
    with pytest.raises(HTTPException) as e:
        router.complete_a_draft(made["id"], router.CompleteEWayBillRequest(vehicle_number="MH12AB9999"), CALLER)
    assert e.value.status_code == 409 and stores.EWAY_BILL_RECORDS[made["id"]]["vehicle_number"] == "MH12AB1234"


@pytest.mark.parametrize("wrong", [{"ship_to_pincode": "0635"}, {"sub_supply_type": 1}, {"transport_doc_no": "X" * 16}])
def test_what_a_record_may_not_hold(wrong):
    with pytest.raises(ValueError):
        router.CompleteEWayBillRequest(**wrong)
