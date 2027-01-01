"""What the statement of payments to non-residents asks of each payee, beyond the residents' one: Form 27Q, and Form 144 from FY 2026-27 (POST-B-132).

READ FROM Protean's published formats, stored in `docs/compliance/sources/protean/`: "Form Number 144 (27Q), Q1 to Q4 (Version 1.1) for Tax Year 2026-27
and onwards" of 22-07-2026 and "File Format 27Q Regular Q1 to Q4 Version 7.5" of 27-05-2025. A test holds every code below to those two texts.

WHAT IS TAKEN FROM THE BOOKS: the nature of the income the payment was charged under, whether the rate is the Act's or an agreement's (`tds_basis`), the
country, and the payee's own address, email, number and foreign tax number. WHAT IS ASKED, because nothing records it: what kind of person the payee is
where the PAN and the class do not say, whether they opted out of the new tax regime, and whether the amount paid was grossed up. Each is a fact about
the supplier, kept on their record, and none is assumed.

A PAYMENT NO TAX WAS DEDUCTED ON IS LEFT OUT, AND NAMED, unless the format has a letter for the reason. A payment that is not chargeable here (section
195 reaches only a sum "chargeable under the provisions of this Act") has none: the 1961 layout's checker refuses such a row, the 2026 format says a
challan of nil carries only rows with a letter, and rule 219 puts on this form the sections "under which tax deducted". It is Form 145 (Form 15CA) that
reports it, under rule 220(2).

# CA REVIEW REQUIRED — DO NOT AUTO-SUBMIT. This builds a file; it transmits nothing.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional

from domain.pan import is_pan
from domain.tds import property_from_non_resident, section_195_rates as r195
from domain.tds.statement_file import formats, shape

FORMS = ("27Q", "144")

#: Annexure 8 of Form 144 and Annexure 11 of 27Q: the same ten.
STATUSES: dict[int, str] = {
    1: "Company", 2: "Individual", 3: "Hindu undivided family", 4: "Association of persons (AOP)", 5: "Association of persons (AOP) of companies only",
    6: "Co-operative society", 7: "Firm", 8: "Body of individuals", 9: "Artificial juridical person", 10: "Others",
}
#: What a PAN's fourth letter allows (Annexure 11's own "Validation" column). The first is the one it means where nothing else is recorded; an AOP has two.
_PAN_ALLOWS: dict[str, tuple[int, ...]] = {
    "C": (1, 6), "P": (2,), "H": (3, 6), "A": (4, 5, 6), "F": (7, 6), "B": (8, 6), "J": (9, 6), "G": (10,), "T": (10,), "L": (10,),
}
#: What the class recorded for the surcharge says by itself. "Individual or HUF" and "AOP / BOI" are each two of the ten, so they do not.
_CLASS_MEANS = {r195.PAYEE_FOREIGN_COMPANY: 1, r195.PAYEE_FIRM_LLP: 7, r195.PAYEE_CO_OPERATIVE: 6, r195.PAYEE_AOP_OF_COMPANIES: 5}
#: Section 202(1) (s.115BAC(1A) before) reaches an individual, a HUF, an AOP other than a co-operative society, a BOI and an artificial juridical person.
#: Nobody else can opt out of it, so the answer for them is N.
_THE_REGIME_REACHES = (2, 3, 4, 5, 8, 9)
_ON_THE_NEW_REGIME = (r195.PAYEE_INDIVIDUAL_HUF_S202, r195.PAYEE_AOP_BOI_S202)
#: The first year the older layout asks the regime (its field 49) and takes the ten codes. Before it the checker takes 1 for a company and 2 for anybody
#: else, and refuses an answer about the regime (its errors T-FV-4056 and T_FV_6344, seen on running it).
_REGIME_ASKED_FROM = 2023

#: Annexure 2 of the 1961 layout, by the key the books store. Section 194LC is not here: it has three codes, by when and how the money was borrowed.
SECTION_CODES_1961: dict[str, str] = {
    "195": "195", "194E": "94E", "196A": "96A", "196B": "96B", "196C": "96C", "196D": "96D", "194LB": "4LB", "194LD": "4LD", "192A": "2AA",
    "194LBB": "LBB", "194LBC": "LBC", "194T": "94T",
}
#: The nature of the remittance: (1961 layout's Annexure 8, Form 144's Annexure 9). A fee or a royalty is the one under an agreement made after 31-03-1976;
#: an older agreement has codes of its own there. A dividend is section 207(1)'s first row, taxed at 20%: the second is a unit in an IFSC. Gains charged under
#: section 112 have two codes in the older list, 67 for unlisted shares of a closely held company and 68 for the rest, and which is not recorded.
NATURE_CODES: dict[str, tuple[Optional[str], str]] = {
    r195.NATURE_ROYALTY: ("49", "49"), r195.NATURE_FTS: ("21", "21"), r195.NATURE_INTEREST: ("27", "27"), r195.NATURE_INTEREST_194LC: ("27", "27"),
    r195.NATURE_DIVIDEND: ("16", "73"), r195.NATURE_LTCG_112: (None, "67"), r195.NATURE_LTCG_112A: ("69", "69"), r195.NATURE_STCG_111A: ("70", "70"),
    r195.NATURE_OTHER_SUMS: ("99", "99"),
}
#: The payment codes Form 144 wants no nature for: its Annexure 9 has no row for them.
_NO_NATURE_WANTED = ("1004", "1039", "1058", "1059", "1060", "1061", "1062", "1063", "1064", "1065", "1066", "1067")
#: With no PAN and a rate under 20%, the format wants the four particulars rule 217 (rule 37BC before) lifts the 20% floor on, and it takes such a rate only
#: for the natures that rule names, which are `section_195_rates.RULE_37BC_NATURES`. On ANY OTHER row its checker refuses them (its errors T-FV-4335 to
#: T-FV-4338, seen on running it, both layouts), so they are left empty there.
_FLOOR = 20.0
_PARTICULARS = (("address", "address abroad"), ("email", "email address"), ("phone", "contact number"), ("tin", "tax number in their own country"))
_MOST = {"address": 150, "phone": 15, "tin": 25}

#: Annexure 10, by the two-letter country code a supplier's record holds. Eight places have no entry of their own in the list and are not here: Aland,
#: Bonaire, Curacao, Palestine, Sint Maarten, South Sudan, Svalbard with Jan Mayen, and the outlying islands of the United States.
COUNTRY_CODES: dict[str, str] = {
    "AD": "06", "AE": "264", "AF": "01", "AG": "10", "AI": "08", "AL": "03", "AM": "12", "AO": "07", "AQ": "09", "AR": "11", "AS": "05", "AT": "16",
    "AU": "15", "AW": "13", "AZ": "17", "BA": "31", "BB": "23", "BD": "22", "BE": "25", "BF": "38", "BG": "37", "BH": "18", "BI": "39", "BJ": "27",
    "BL": "206", "BM": "28", "BN": "36", "BO": "30", "BR": "34", "BS": "251", "BT": "29", "BV": "33", "BW": "32", "BY": "24", "BZ": "26",
    "CA": "42", "CC": "51", "CD": "56", "CF": "45", "CG": "57", "CH": "237", "CI": "62", "CK": "58", "CL": "47", "CM": "41", "CN": "48", "CO": "52",
    "CR": "61", "CU": "64", "CV": "43", "CX": "49", "CY": "65", "CZ": "66", "DE": "91", "DJ": "70", "DK": "67", "DM": "71", "DO": "72", "DZ": "04",
    "EC": "74", "EE": "79", "EG": "75", "EH": "278", "ER": "78", "ES": "229", "ET": "80", "FI": "84", "FJ": "83", "FK": "81", "FM": "161",
    "FO": "82", "FR": "85", "GA": "89", "GB": "265", "GD": "97", "GE": "90", "GF": "86", "GG": "102", "GH": "93", "GI": "94", "GL": "96",
    "GM": "252", "GN": "103", "GP": "98", "GQ": "77", "GR": "95", "GS": "227", "GT": "101", "GU": "100", "GW": "104", "GY": "105", "HK": "109",
    "HM": "107", "HN": "108", "HR": "63", "HT": "106", "HU": "111", "ID": "114", "IE": "117", "IL": "119", "IM": "118", "IN": "113", "IO": "35",
    "IQ": "116", "IR": "115", "IS": "112", "IT": "120", "JE": "125", "JM": "121", "JO": "127", "JP": "123", "KE": "129", "KG": "136", "KH": "40",
    "KI": "131", "KM": "55", "KN": "208", "KP": "132", "KR": "133", "KW": "135", "KY": "44", "KZ": "128", "LA": "137", "LB": "139", "LC": "209",
    "LI": "143", "LK": "230", "LR": "141", "LS": "140", "LT": "144", "LU": "145", "LV": "138", "LY": "142", "MA": "168", "MC": "164", "MD": "163",
    "ME": "166", "MF": "210", "MG": "148", "MH": "155", "MK": "147", "ML": "153", "MM": "170", "MN": "165", "MO": "146", "MP": "184", "MQ": "156",
    "MR": "157", "MS": "167", "MT": "154", "MU": "158", "MV": "152", "MW": "149", "MX": "160", "MY": "150", "MZ": "169", "NA": "171", "NC": "177",
    "NE": "180", "NF": "183", "NG": "181", "NI": "179", "NL": "175", "NO": "185", "NP": "174", "NR": "172", "NU": "182", "NZ": "178", "OM": "186",
    "PA": "190", "PE": "194", "PF": "87", "PG": "191", "PH": "195", "PK": "187", "PL": "198", "PM": "211", "PN": "196", "PR": "200", "PT": "199",
    "PW": "188", "PY": "193", "QA": "201", "RE": "202", "RO": "203", "RS": "218", "RU": "204", "RW": "205", "SA": "216", "SB": "224", "SC": "219",
    "SD": "232", "SE": "236", "SG": "221", "SH": "207", "SI": "223", "SK": "222", "SL": "220", "SM": "214", "SN": "217", "SO": "225", "SR": "233",
    "ST": "215", "SV": "76", "SY": "238", "SZ": "235", "TC": "260", "TD": "46", "TF": "88", "TG": "253", "TH": "250", "TJ": "240", "TK": "254",
    "TL": "73", "TM": "259", "TN": "257", "TO": "255", "TR": "258", "TT": "256", "TV": "261", "TW": "239", "TZ": "241", "UA": "263", "UG": "262",
    "US": "267", "UY": "268", "UZ": "269", "VA": "271", "VC": "212", "VE": "272", "VG": "274", "VI": "275", "VN": "273", "VU": "270", "WF": "277",
    "WS": "213", "YE": "279", "YT": "159", "ZA": "226", "ZM": "280", "ZW": "281",
}


def is_one(form: Any) -> bool:
    return str(form) in FORMS


def _about(d: Mapping[str, Any]) -> Mapping[str, Any]:
    return d.get("about") or {}


def status_of(pan: str, payee_class: Optional[str], recorded: Optional[int]) -> Optional[int]:
    """Which of the ten the payee is, or None where the PAN, the class and the record leave it open. What was recorded wins where the PAN allows it."""
    allowed = _PAN_ALLOWS.get(pan[3], ()) if is_pan(pan) else tuple(STATUSES)
    if recorded in allowed:
        return recorded
    from_class = _CLASS_MEANS.get(str(payee_class or ""))
    if from_class in allowed:
        return from_class
    if not is_pan(pan) or not allowed:
        return None
    # An AOP's PAN does not say whether its members are all companies; the class, which has an entry of its own for that, does.
    return allowed[0] if allowed[0] != 4 or payee_class in (r195.PAYEE_AOP_BOI, r195.PAYEE_AOP_BOI_S202) else None


def statuses_for(pan: str) -> list[dict[str, Any]]:
    """The kinds of person this PAN can belong to, for a screen to offer."""
    allowed = _PAN_ALLOWS.get(pan[3], tuple(STATUSES)) if is_pan(pan) else tuple(STATUSES)
    return [{"code": c, "label": STATUSES[c]} for c in sorted(allowed)]


def opts_out(status: Optional[int], payee_class: Optional[str], recorded: Optional[bool]) -> Optional[bool]:
    """Whether the payee opted out of the new regime. None where it reaches them and nobody has said."""
    if status is not None and status not in _THE_REGIME_REACHES:
        return False
    return False if payee_class in _ON_THE_NEW_REGIME else recorded


def _status(d: Mapping[str, Any]) -> Optional[int]:
    a = _about(d)
    return status_of(str(d.get("deductee_pan") or ""), a.get("payee_class"), a.get("status"))


def _regime(d: Mapping[str, Any]) -> Optional[bool]:
    a = _about(d)
    return opts_out(_status(d), a.get("payee_class"), a.get("opts_out"))


def _nature(layout: formats.Layout, d: Mapping[str, Any]) -> Optional[str]:
    """The nature of the remittance's code, "" where the format wants none, or None where it wants one and none can be given."""
    if layout.act_2025 and str(d.get("payment_code") or "") in _NO_NATURE_WANTED:
        return ""
    codes = NATURE_CODES.get(str(d.get("income_nature") or "").strip().lower())
    return codes[1 if layout.act_2025 else 0] if codes else None


def section_code(layout: formats.Layout, d: Mapping[str, Any]) -> Optional[str]:
    if layout.act_2025:
        return str(d["payment_code"]) if d.get("payment_code") else None
    return SECTION_CODES_1961.get(str(d.get("section_1961") or "").strip().upper())


def _asks_the_regime(layout: formats.Layout, financial_year: str) -> bool:
    return layout.act_2025 or int(financial_year[:4]) >= _REGIME_ASKED_FROM


def in_the_file(deductees: list[dict]) -> tuple[list[dict], list[dict]]:
    """The rows the file carries, and the ones it leaves out because no tax was deducted and the format has no letter for the reason."""
    kept = [d for d in deductees if int(d.get("tds_deducted_paise") or 0) > 0 or d.get("remark_flag") or d.get("is_lower_deduction")]
    return kept, [d for d in deductees if d not in kept]


def questions(layout: formats.Layout, financial_year: str, deductees: list[dict]) -> list[dict[str, Any]]:
    """Each supplier whose record leaves something the statement asks for, with what is asked, so the screen can ask it there."""
    out: dict[str, dict[str, Any]] = {}
    for d in in_the_file(deductees)[0]:
        vendor, a = str(d.get("vendor_id") or ""), _about(d)
        ask = {"status": _status(d) is None, "opts_out": _regime(d) is None and _asks_the_regime(layout, financial_year), "grossed_up": a.get("grossed_up") is None}
        if vendor and any(ask.values()) and vendor not in out:
            out[vendor] = {"vendor_id": vendor, "name": str(d.get("deductee_name") or ""), "asks": [k for k, v in ask.items() if v],
                           "statuses": statuses_for(str(d.get("deductee_pan") or ""))}
    return list(out.values())


def _on_the_rules_particulars(d: Mapping[str, Any]) -> bool:
    """No PAN, and tax under the 20% the Act then asks: the row rests on the particulars, and shows them."""
    return not is_pan(str(d.get("deductee_pan") or "")) and int(d.get("tds_deducted_paise") or 0) > 0 and float(d.get("tds_rate_pct") or 0) < _FLOOR


def _particulars_missing(d: Mapping[str, Any]) -> list[str]:
    a = _about(d)
    held = {"address": shape.ascii_text(a.get("address")), "email": str(a.get("email") or "").strip(), "phone": shape.digits(a.get("phone")), "tin": shape.ascii_text(a.get("tin"))}
    return [label for key, label in _PARTICULARS if not held[key] or (key == "email" and not shape.email_ok(held[key]))]


def stops(layout: formats.Layout, financial_year: str, deductees: list[dict]) -> list[str]:
    """What stops the file in these payees' rows, one sentence a cause, naming them."""
    asked = questions(layout, financial_year, deductees)
    causes: dict[str, list[str]] = {}
    add = lambda why, d: causes.setdefault(why, []).append(str(d.get("deductee_name") or ""))  # noqa: E731
    out = [f"The statement asks a few things about {shape.several([q['name'] for q in asked])} that are not recorded. Answer them below."] if asked else []
    for d in deductees:
        a = _about(d)
        if not d.get("vendor_id"):
            add("the deduction names no supplier, and the statement asks who they are and where they live. Choose the supplier on the deduction.", d)
            continue
        if not d.get("tds_basis"):
            add("the deduction was typed by hand, and nothing says whether its rate is the Act's or an agreement's, which the statement asks. Record the payment as a "
                "bill or an advance.", d)
        if _nature(layout, d) is None:
            add("the statement asks what the payment was. A gain under section 112 has two codes in this older format, so key that row yourself."
                if d.get("income_nature") == r195.NATURE_LTCG_112 else "the nature of the income is not recorded. Record it on the supplier.", d)
        if not a.get("country"):
            add("the country they live in is not recorded. Record it on the supplier.", d)
        elif a["country"] not in COUNTRY_CODES:
            add(f"the Department's list of countries has no entry for {a['country']}.", d)
        if _on_the_rules_particulars(d):
            missing = _particulars_missing(d)
            if d.get("income_nature") not in r195.RULE_37BC_NATURES:
                add("there is no PAN and tax was deducted at less than 20%, which the Department does not take for this kind of income. Record the PAN on the "
                    "supplier, or correct the deduction.", d)
            elif missing:
                add(f"there is no PAN and tax was deducted at less than 20%, so the statement needs their {shape.and_list(missing)}. Record it on the supplier.", d)
        for key, label in (("address", "address"), ("phone", "contact number"), ("tin", "foreign tax number")) if _on_the_rules_particulars(d) else ():
            if len(shape.digits(a.get(key)) if key == "phone" else shape.ascii_text(a.get(key))) > _MOST[key]:
                add(f"the {label} is longer than the {_MOST[key]} characters the statement takes.", d)
    return out + [f"{shape.several(names)}: {why}" for why, names in causes.items()]


def fields(layout: formats.Layout, financial_year: str, d: Mapping[str, Any]) -> dict[int, str]:
    """The fields of a payee's record that only this statement has, by their number in the layout."""
    a, yn = _about(d), {True: "Y", False: "N", None: ""}
    address = email = phone = tin = ""
    if _on_the_rules_particulars(d):
        address, email, phone, tin = (shape.ascii_text(a.get("address")), str(a.get("email") or "").strip(), shape.digits(a.get("phone")),
                                      shape.ascii_text(a.get("tin")))
    status, country, nature = _status(d) or 0, COUNTRY_CODES.get(str(a.get("country") or ""), ""), _nature(layout, d) or ""
    whose_rate = "B" if d.get("tds_basis") == "treaty" else "A"
    informed = shape.ascii_text(d.get("form_15ca_ack_no")).replace(" ", "")
    regime = yn[_regime(d)] if _asks_the_regime(layout, financial_year) else ""
    if layout.act_2025:
        return {12: str(status), 14: regime, 15: section_code(layout, d) or "", 16: nature, 17: country, 21: yn[a.get("grossed_up")], 30: whose_rate,
                31: informed if informed.isalnum() and len(informed) <= 26 else "", 37: address, 38: email, 39: phone, 41: tin}
    kind = f"{status:02d}" if _asks_the_regime(layout, financial_year) else "1" if status == 1 else "2"
    return {8: kind, 27: yn[a.get("grossed_up")], 33: section_code(layout, d) or "", 35: whose_rate, 36: nature,
            37: informed if informed.isalnum() and 12 <= len(informed) <= 15 else "", 38: country, 39: email, 40: phone, 41: address, 42: tin, 49: regime}


def notes(layout: formats.Layout, kept: list[dict], left_out: list[dict], entity_type: Optional[str] = None) -> list[str]:
    out = []
    if property_from_non_resident.is_payer(entity_type):
        may_be = [str(d.get("deductee_name")) for d in kept
                  if property_from_non_resident.may_be_one(d.get("income_nature"), d.get("payment_date"), int(d.get("tds_deducted_paise") or 0))]
        if may_be:
            out.append(property_from_non_resident.on_the_statement(shape.several(may_be)))
    if left_out:
        out.append(f"No tax was deducted, and the format has no letter for the reason, so not in this file: {shape.several([str(d.get('deductee_name')) for d in left_out])}. "
                   f"A payment to a non-resident that is not chargeable to tax is reported in Form {'145' if layout.act_2025 else '15CA'}, not here.")
    if layout.act_2025 and any(int(d.get("surcharge_paise") or 0) + int(d.get("cess_paise") or 0) > 0 for d in kept):
        out.append("The format has one figure for the tax, so it includes surcharge and cess; the rate beside it is the rate before them.")
    if any(d.get("income_nature") in (r195.NATURE_ROYALTY, r195.NATURE_FTS) for d in kept) and layout.act_2025:
        out.append("Royalty and fees for technical services are coded as under an agreement made after 31 March 1976. An older agreement has another code.")
    return out
