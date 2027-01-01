"""GSTN's two offline tools were run on the product's files on 26-12-2026 (IST), and what they wrote back is what the product writes (POST-C-032).

`fixtures/gstn_tools/` holds three files THE TOOLS WROTE, for made-up companies; how each was run is in that folder's README.md. The Returns
Offline Tool opened our GSTR-1 and generated its own; the GSTR-3B Excel utility was given the figures, validated them and created its own.

What it proves: the layout, the names and every amount. What it does not: that the portal takes a return. The GSTR-1 tool opened a file with a
GSTIN that cannot exist and said nothing.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from domain.gst.gstr3b_computer import ITCReversal, PurchaseTransaction, SalesTransaction, Table5
from tests._an_empty_credit_ledger import compute_gstr3b
from tests import test_the_gstr1_file_is_one_the_offline_tool_would_write as gstr1

WROTE = Path(__file__).parent / "fixtures" / "gstn_tools"


def _flat(node, path=""):
    """Every value with the way to it. Rows are told apart by what they hold, since the two programs need not list them in one order."""
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _flat(v, f"{path}/{k}")
    elif isinstance(node, list):
        for i, v in enumerate(sorted(node, key=lambda x: json.dumps(_plain(x), sort_keys=True))):
            yield from _flat(v, f"{path}[{i}]")
    else:
        yield path, _plain(node)


def _plain(x):
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items() if v not in ("", None)}
    if isinstance(x, list):
        return [_plain(v) for v in x]
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else x


def _differences(ours: dict, tool: dict, *, nil_may_be_absent: bool) -> list[str]:
    a, b = dict(_flat(_plain(ours))), dict(_flat(_plain(tool)))
    return [f"{k}: ours {a.get(k, 'absent')}, the tool's {b.get(k, 'absent')}" for k in sorted(set(a) | set(b))
            if a.get(k) != b.get(k) and not (nil_may_be_absent and k not in b and a[k] == 0)]


@pytest.mark.parametrize("name, build", [("gstr1-every-table", gstr1._payload), ("gstr1-every-amendment", gstr1._amendments)])
def test_the_returns_offline_tool_wrote_back_the_gstr1_it_was_given(name, build):
    """The one thing it adds is its own version; an empty shipping-bill field it leaves out, which says the same."""
    tool = json.loads((WROTE / f"{name}.json").read_text(encoding="utf-8"))
    assert tool.pop("version") == "GST3.2.4"
    assert _differences(build(), tool, nil_may_be_absent=False) == []


def _sale(taxable, igst=0, half=0, supply="taxable", **kw):
    return SalesTransaction(
        transaction_type="invoice", taxable_amount_paise=taxable * 100, cgst_paise=half * 100, sgst_paise=half * 100, igst_paise=igst * 100, cess_paise=0,
        supply_type=supply, is_reverse_charge=False, is_interstate=bool(igst), **kw)


def _bill(taxable, igst=0, half=0, rcm=False):
    return PurchaseTransaction(
        taxable_amount_paise=taxable * 100, cgst_paise=half * 100, sgst_paise=half * 100, igst_paise=igst * 100, cess_paise=0, is_reverse_charge=rcm)


def _gstr3b(first_sale: int = 5400) -> dict:
    """The figures typed in the utility, reached from documents by the product's own computation."""
    result = compute_gstr3b(
        [_sale(30_000, igst=first_sale, recipient_type="unregistered", place_of_supply="29"), _sale(70_000, half=6_300, place_of_supply="27"),
         _sale(20_000, igst=3_600, supply="zero_rated"), _sale(5_000, supply="nil_rated"), _sale(2_000, supply="non_gst")],
        [_bill(10_000, half=900, rcm=True), _bill(22_222, igst=4_000), _bill(33_333, half=3_000)], [],
        reversals=[ITCReversal(cgst_paise=200_00, sgst_paise=200_00), ITCReversal(cgst_paise=100_00, sgst_paise=100_00, reclaimable=True)],
        inward_untaxed=Table5(gst_inter_paise=1_000_00, gst_intra_paise=1_500_00, non_gst_intra_paise=500_00))
    return result.as_gstn_payload("27AAECR5583N1ZO", "092025", interest_by_head={"igst": 10_00})


def test_the_gstr3b_utility_wrote_the_gstr3b_the_product_works_out():
    """A nil the utility leaves out (the late fee; the tax on supplies made through an operator) is a nil in ours."""
    tool = json.loads((WROTE / "gstr3b.json").read_text(encoding="utf-8"))
    assert _differences(_gstr3b(), tool, nil_may_be_absent=True) == []


def test_the_comparison_sees_one_rupee():
    tool = json.loads((WROTE / "gstr3b.json").read_text(encoding="utf-8"))
    said = _differences(_gstr3b(5_401), tool, nil_may_be_absent=True)
    assert [x.split(":")[0].split("/")[-1] for x in said] == ["iamt", "iamt"], said
