"""The GSTR-3B payload must match the shape GSTN's own generator produces.

WHERE THE REFERENCE COMES FROM
    Every expectation in this file was read out of the VBA inside
    GSTR3B_Excel_Utility_V5.8.xlsm — the offline utility GSTN publishes at
    gst.gov.in (Downloads > Offline Tools). That macro is the authority on the
    JSON the portal accepts: it is what a taxpayer filing by hand actually
    uploads. Sheet row numbers below are the rows on its "GSTR-3B" sheet, so
    each claim can be traced back.

    It matters that this is not a reading of Circular 170/02/2022-GST. The
    circular says which figure belongs in which BOX. It says nothing about
    what the boxes are called in JSON, and getting the law right while getting
    the codes wrong produces a return that is correct and unfilable.

WHAT WAS WRONG — three faults, none of which any amount of reasoning found

    1. itc_avl was ONE object typed "ISRC" carrying the whole credit. The
       utility writes FIVE (rows 31-35), and "ISRC" is row 4(A)(3), Inward
       Supplies Reverse Charge. So every rupee of a client's input tax credit
       was declared on the reverse-charge line of a filed return. The general
       bucket, 4(A)(5) "All other ITC", is "OTH".

    2. itc_inelg was one "OTH" object. The utility writes two (rows 41-42):
       "RUL" is 4(D)(1), credit reclaimed after an earlier 4(B)(2) reversal,
       and "OTH" is 4(D)(2).

    3. inward_sup.isup_details carried {"ty": "RCM", "inter", "intra_cgst",
       "intra_sgst"} — a code and two field names that do not exist. That block
       is section 5 of the form, exempt / nil-rated / non-GST INWARD supplies,
       written as "GST" and "NONGST" with "inter" and "intra" (rows 48-49). The
       reverse-charge liability belongs in sup_details.isup_rev, and was
       already there.

    A fourth gap: eco_dtls (Table 3.1.1, CGST Act §9(5) e-commerce) was never
    emitted. The utility writes it for every period from July 2022.
"""
import pytest

from domain.gst.gstr3b_computer import (
    ITCReversal, PurchaseTransaction, SalesTransaction,
)
from tests._an_empty_credit_ledger import compute_gstr3b

GSTIN = "27AAAAA0000A1Z2"
PERIOD = "042026"


def _payload(sales=(), purchases=(), reversals=(), period=PERIOD):
    return compute_gstr3b(list(sales), list(purchases), [], list(reversals)) \
        .as_gstn_payload(GSTIN, period)


def _sale(cgst, sgst):
    return SalesTransaction("invoice", (cgst + sgst) * 100 // 18, cgst, sgst, 0, 0,
                            "taxable", False)


def _purchase(cgst, sgst, *, rcm=False, blocked_cgst=0, blocked_sgst=0):
    return PurchaseTransaction(
        (cgst + sgst) * 100 // 18, cgst, sgst, 0, 0, rcm,
        ineligible_cgst_paise=blocked_cgst, ineligible_sgst_paise=blocked_sgst)


ORDINARY = _purchase(45000, 45000)          # Rs 5,000 @ 18%
REVERSE_CHARGE = _purchase(9000, 9000, rcm=True)   # Rs 1,000 @ 18%, RCM


def _t4(p):
    return p["itc_elg"]


def _row(rows, ty):
    matches = [r for r in rows if r["ty"] == ty]
    assert len(matches) == 1, f"expected exactly one {ty!r} row, got {len(matches)}"
    return matches[0]


# ── Table 4(A): five rows, in order ──────────────────────────────────────────

def test_itc_avl_has_the_five_rows_the_form_has_in_the_utilitys_order():
    """VBA: `For i = 31 To 35`, one object per sheet row, unconditionally."""
    assert [r["ty"] for r in _t4(_payload())["itc_avl"]] == [
        "IMPG", "IMPS", "ISRC", "ISD", "OTH"]


def test_ordinary_credit_is_declared_as_all_other_itc_not_reverse_charge():
    """THE BUG. A client with no reverse-charge purchases at all had their
    entire credit filed on the reverse-charge line."""
    avl = _t4(_payload([_sale(90000, 90000)], [ORDINARY]))["itc_avl"]
    assert _row(avl, "OTH")["camt"] == 450
    assert _row(avl, "ISRC")["camt"] == 0, (
        "credit on an ordinary purchase was declared under ISRC — Inward "
        "Supplies Reverse Charge — on a return the CA signs")


def test_reverse_charge_credit_is_declared_under_isrc():
    avl = _t4(_payload([_sale(90000, 90000)], [ORDINARY, REVERSE_CHARGE]))["itc_avl"]
    assert _row(avl, "ISRC")["camt"] == 90
    assert _row(avl, "OTH")["camt"] == 450, (
        "the reverse-charge credit was counted in both rows, or in neither")


def test_the_five_rows_sum_to_table_4c_plus_4b():
    """4(C) = 4(A) - 4(B) is an identity on the FACE of the return. If the five
    4(A) rows do not add up to it, the portal's own arithmetic disagrees with
    the file, whatever the individual figures are."""
    p = _payload([_sale(90000, 90000)], [ORDINARY, REVERSE_CHARGE],
                 [ITCReversal(cgst_paise=2000, sgst_paise=2000, reclaimable=False,
                              reason="bill cancelled")])
    t4 = _t4(p)
    for head in ("iamt", "camt", "samt", "csamt"):
        avl = sum(r[head] for r in t4["itc_avl"])
        rev = sum(r[head] for r in t4["itc_rev"])
        assert avl - rev == t4["itc_net"][head], head


@pytest.mark.parametrize("interstate", [False, True])
def test_the_rule_36_4_cap_cannot_break_that_identity(interstate):
    """The cap trims the §37 credit; ISRC is still capped at what is available,
    so the five 4(A) rows sum to exactly 4(A). Otherwise the return files a
    4(A) that does not reconcile with its own 4(C).

    THE FIXTURE CHANGED WITH GST-19 AND THE CHANGE IS THE POINT. It used to be
    a purchase that was ENTIRELY reverse-charge, capped against a small 2A —
    a scenario the corrected rule makes unreachable, because Rule 36(4) reaches
    only invoices "the details of which are required to be furnished by the
    supplier under sub-section (1) of section 37" and a §31(3)(f) self-invoice
    has no supplier to have furnished it. So the cap can no longer bite on an
    all-RCM month at all.

    It now MIXES the two, which is the month this actually happens in: an
    ordinary bill the supplier has not filed, beside a reverse-charge supply.
    The b2b credit is trimmed to the 2A, the self-assessed credit is not, and
    the identity is asserted across both.
    """
    from domain.gst.gstr3b_computer import GSTR2ARecord
    # Both directions: an inter-state reverse charge lands on IGST, an
    # intra-state one splits CGST/SGST. Each head caps independently, so a cap
    # applied to only some of them would pass a single-direction test.
    if interstate:
        purchases = [PurchaseTransaction(2_50000, 0, 0, 45000, 0, False),
                     PurchaseTransaction(1_00000, 0, 0, 18000, 0, True)]
        two_a = GSTR2ARecord(cgst_paise=0, sgst_paise=0, igst_paise=2000)
    else:
        purchases = [ORDINARY, REVERSE_CHARGE]
        two_a = GSTR2ARecord(cgst_paise=1000, sgst_paise=1000, igst_paise=0)
    r = compute_gstr3b([_sale(90000, 90000)], purchases, [two_a], [])
    assert r.itc_capped_by_2a is True, "the fixture did not trigger the cap"
    # The self-assessed half survived the cap whole — the defect GST-19 names.
    if interstate:
        assert r.itc_igst == 2000 + 18000
    else:
        assert r.itc_cgst == 1000 + 9000 and r.itc_sgst == 1000 + 9000
    t4 = r.as_gstn_payload(GSTIN, PERIOD)["itc_elg"]
    for head in ("iamt", "camt", "samt", "csamt"):
        assert sum(x[head] for x in t4["itc_avl"]) - \
               sum(x[head] for x in t4["itc_rev"]) == t4["itc_net"][head], head
    assert all(x[head] >= 0 for x in t4["itc_avl"]
               for head in ("iamt", "camt", "samt", "csamt"))


# ── Table 4(B) and 4(D) ──────────────────────────────────────────────────────

def test_itc_rev_is_rul_then_oth():
    """VBA rows 37 and 38: 4(B)(1) then 4(B)(2)."""
    assert [r["ty"] for r in _t4(_payload())["itc_rev"]] == ["RUL", "OTH"]


def test_itc_inelg_has_both_rows_and_rul_is_the_reclaim_row():
    """VBA rows 41 and 42. "RUL" here is 4(D)(1) — credit reclaimed after an
    earlier 4(B)(2) reversal — NOT a rule-based reversal. Same code, different
    table, different meaning."""
    inelg = _t4(_payload())["itc_inelg"]
    assert [r["ty"] for r in inelg] == ["RUL", "OTH"]
    assert all(r[h] == 0 for r in inelg for h in ("iamt", "camt", "samt", "csamt"))


# ── section 5: inward supplies ───────────────────────────────────────────────

def test_inward_sup_is_the_exempt_and_non_gst_block_not_reverse_charge():
    rows = _payload([], [REVERSE_CHARGE])["inward_sup"]["isup_details"]
    assert [r["ty"] for r in rows] == ["GST", "NONGST"]
    for r in rows:
        assert set(r) == {"ty", "inter", "intra"}, (
            f"invented field names in inward_sup: {sorted(set(r))}")


def test_the_reverse_charge_liability_is_in_table_3_1_d_where_it_belongs():
    """Removing it from inward_sup must not lose it. Table 3.1(d) is isup_rev."""
    p = _payload([_sale(90000, 90000)], [REVERSE_CHARGE])
    assert p["sup_details"]["isup_rev"]["camt"] == 90
    assert p["sup_details"]["isup_rev"]["samt"] == 90
    assert p["inward_sup"]["isup_details"][0]["inter"] == 0


# ── Table 3.1.1, section 9(5) ────────────────────────────────────────────────

def test_eco_dtls_is_emitted_for_periods_from_july_2022():
    eco = _payload(period="072022")["eco_dtls"]
    assert set(eco) == {"eco_sup", "eco_reg_sup"}
    assert set(eco["eco_sup"]) == {"txval", "iamt", "camt", "samt", "csamt"}
    # Row (ii) is a value and nothing else: the utility writes `reg_sup.txval` and no other key (Sheet1.bas, "sup_eco_reg"). It had all five
    # until 27-12-2026 (POST-B-094).
    assert set(eco["eco_reg_sup"]) == {"txval"}


def test_eco_dtls_is_absent_before_the_row_existed():
    assert "eco_dtls" not in _payload(period="062022")
    assert "eco_dtls" not in _payload(period="122021"), (
        "a December 2021 return must not carry a block the form did not have")


def test_a_period_that_cannot_be_parsed_keeps_the_block():
    """Dropping a whole section of a live return is the worse failure."""
    assert "eco_dtls" in _payload(period="")
    assert "eco_dtls" in _payload(period="notaperiod")


# ── the top-level shape ──────────────────────────────────────────────────────

def test_the_payload_carries_the_blocks_it_is_meant_to_and_no_others():
    """Everything the utility writes for the period and nothing else. Table 3.2 is in the file up to October 2025 and not after."""
    blocks = {"gstin", "ret_period", "inward_sup", "sup_details", "eco_dtls", "itc_elg", "intr_ltfee"}
    assert set(_payload()) == blocks
    p = _payload(period=LAST_PERIOD_WITH_3_2)
    assert set(p) == blocks | {"inter_sup"}, sorted(p)
    # Lines 236 to 301 of the stored macro: every row of 3.1 is written with a value and the four heads.
    assert all(set(row) == {"txval", "iamt", "camt", "samt", "csamt"} for row in p["sup_details"].values())
    # Lines 608 to 641: 5.1's late fee is `ltfee_details`, CGST and SGST only.
    assert set(p["intr_ltfee"]) == {"intr_details", "ltfee_details"} and set(p["intr_ltfee"]["ltfee_details"]) == {"camt", "samt"}
    assert set(p["sup_details"]) == {"osup_det", "osup_zero", "osup_nil_exmp",
                                     "isup_rev", "osup_nongst"}
    assert set(p["itc_elg"]) == {"itc_avl", "itc_rev", "itc_net", "itc_inelg"}
    assert set(p["inter_sup"]) == {"unreg_details", "comp_details", "uin_details"}


# ── Table 3.2 ────────────────────────────────────────────────────────────────

LAST_PERIOD_WITH_3_2 = "102025"


def _payload_with_3_2(sales):
    return _payload(sales, period=LAST_PERIOD_WITH_3_2)


def test_table_3_2_leaves_the_file_from_the_november_2025_period_and_is_still_worked_out():
    """`removeInterSupValidation`: the utility writes no `inter_sup` from November 2025, because the portal fills it and it cannot be edited
    (GSTN advisory 640). The working keeps the figures for the CA to compare."""
    sales = [_b2c(1_00000, 18000, "29")]
    assert "inter_sup" in _payload(sales, period="102025")
    assert "inter_sup" not in _payload(sales, period="112025")
    assert compute_gstr3b(sales, [], [], []).inter_sup_unreg == {"29": {"txval": 1_00000, "iamt": 18000}}


def _b2c(taxable, igst, pos, *, recipient="unregistered", interstate=True,
         note=False):
    return SalesTransaction(
        transaction_type="credit_note" if note else "invoice",
        taxable_amount_paise=taxable, cgst_paise=0, sgst_paise=0,
        igst_paise=igst, cess_paise=0, supply_type="taxable",
        is_reverse_charge=False, is_interstate=interstate,
        place_of_supply=pos, recipient_type=recipient)


def test_inter_state_b2c_supplies_are_broken_down_by_place_of_supply():
    p = _payload_with_3_2([_b2c(1_00000, 18000, "29"), _b2c(50000, 9000, "29"),
                  _b2c(2_00000, 36000, "33")])
    assert p["inter_sup"]["unreg_details"] == [
        {"pos": "29", "txval": 1500, "iamt": 270},
        {"pos": "33", "txval": 2000, "iamt": 360},
    ]


def test_table_3_2_is_a_breakdown_of_3_1_a_not_an_addition_to_it():
    """"Of the supplies shown in 3.1(a)". If 3.2 exceeded 3.1(a) the portal
    would reject the return outright."""
    p = _payload_with_3_2([_b2c(1_00000, 18000, "29")])
    assert p["sup_details"]["osup_det"]["txval"] == 1000
    assert sum(r["txval"] for r in p["inter_sup"]["unreg_details"]) <= \
        p["sup_details"]["osup_det"]["txval"]


def test_a_credit_note_reduces_the_3_2_line_it_relates_to():
    p = _payload_with_3_2([_b2c(1_00000, 18000, "29"), _b2c(40000, 7200, "29", note=True)])
    assert p["inter_sup"]["unreg_details"] == [
        {"pos": "29", "txval": 600, "iamt": 108}]


def test_a_place_of_supply_that_nets_to_nothing_is_dropped():
    """Declaring a nil inter-state supply to a state the client did not supply
    is noise on the face of the return."""
    p = _payload_with_3_2([_b2c(1_00000, 18000, "29"), _b2c(1_00000, 18000, "29", note=True)])
    assert p["inter_sup"]["unreg_details"] == []


def test_a_registered_recipient_is_not_reported_in_3_2():
    p = _payload_with_3_2([_b2c(1_00000, 18000, "29", recipient="registered")])
    assert p["inter_sup"]["unreg_details"] == []


def test_an_intra_state_b2c_supply_is_not_reported_in_3_2():
    """3.2 is inter-state only."""
    p = _payload_with_3_2([_b2c(1_00000, 0, "27", interstate=False)])
    assert p["inter_sup"]["unreg_details"] == []


def test_composition_and_uin_are_emitted_empty_rather_than_guessed():
    """Both hold a registration number, so this platform's data cannot tell
    them from any other registered recipient. Empty is the accurate claim."""
    p = _payload_with_3_2([_b2c(1_00000, 18000, "29")])
    assert p["inter_sup"]["comp_details"] == []
    assert p["inter_sup"]["uin_details"] == []


def test_the_three_classes_stay_separate():
    """Guard: if recipient_type were ignored, everything would land in one
    bucket and the assertions above would pass for the wrong reason."""
    p = _payload_with_3_2([_b2c(1_00000, 18000, "29"),
                  _b2c(2_00000, 36000, "29", recipient="composition"),
                  _b2c(3_00000, 54000, "29", recipient="uin")])
    assert p["inter_sup"]["unreg_details"] == [{"pos": "29", "txval": 1000, "iamt": 180}]
    assert p["inter_sup"]["comp_details"] == [{"pos": "29", "txval": 2000, "iamt": 360}]
    assert p["inter_sup"]["uin_details"] == [{"pos": "29", "txval": 3000, "iamt": 540}]


def test_a_reverse_charge_purchase_declares_its_value_beside_its_tax():
    """Row 14 of the utility's sheet, 3.1(d): column C is the taxable value. It was filed as nil beside the tax, for every reverse-charge purchase."""
    p = _payload(purchases=[_purchase(9_000_00, 9_000_00, rcm=True), _purchase(1_800_00, 1_800_00)])
    assert p["sup_details"]["isup_rev"] == {"txval": 1_00_000, "iamt": 0, "camt": 9_000, "samt": 9_000, "csamt": 0}


def test_every_amount_in_the_payload_is_a_whole_rupee_integer():
    """CGST Act §170. A float here is a file the portal rejects on parse."""
    p = _payload([_sale(90067, 90049)], [ORDINARY, REVERSE_CHARGE])
    bad = []

    def walk(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, f"{path}[{i}]")
        elif isinstance(node, bool) or (not isinstance(node, (int, str))):
            bad.append((path, type(node).__name__))

    walk(p, "payload")
    assert not bad, bad
