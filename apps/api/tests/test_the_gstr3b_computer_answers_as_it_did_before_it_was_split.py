"""The GSTR-3B computer gives the same answer, to the paisa and to the payload, as it did before it was split (POST-A-031).

WHY THIS EXISTS
    `domain/gst/gstr3b_computer.compute_gstr3b` was one function of 467 lines, the fifth longest in the server. It is split into
    one named step per table of the return. A split that moves one line across a table boundary, or reads a running figure one
    step too early, still type-checks and still passes most hand-written cases, because those exercise one table at a time. So
    the answer was PINNED FIRST, over generated cases that touch every table at once, and the split had to leave every pin as it
    was.

WHAT IS PINNED
    `CASES` inputs are generated from fixed seeds (a sale of every supply type, credit notes, the three recipient kinds and
    their places of supply, reverse-charge and imported-service purchases, blocked credit, bills of entry, 2A records, a
    reconciled 2B per document or none, both kinds of reversal and a reclaim, a GSTR-1 Table 11 advance, an opening credit
    ledger). For each, every public figure of the result, the Rule 36(4) assessment and the GSTN payload (filed on time and
    filed late) are written as canonical JSON and hashed; the fixture holds the hashes, taken from the function before it was
    split. A different answer on any case names the seed.

WHAT IS NOT
    The hashes say THAT an answer changed, not whether the old one was right: correctness is the business of the GSTR-3B tests
    beside this one. A deliberate change to the computer's answer regenerates the fixture with `python3 -m
    tests.test_the_gstr3b_computer_answers_as_it_did_before_it_was_split` and says why in its commit.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import random
from datetime import date
from pathlib import Path

from domain.gst import gstr3b_computer as G
from domain.gst.credit_ledger import CreditBalance
from domain.gst.rule_36_4 import TwoBDocument

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "gstr3b_golden.json"
CASES = 300
GSTIN = "27ABCDE1234F1Z5"
PERIOD = "082026"
STATES = ("27", "29", "07", "33", "24")
SUPPLY_TYPES = ("taxable", "taxable", "taxable", "zero_rated", "nil_rated", "exempt", "non_gst")


def _amount(rng: random.Random, top: int = 5_000_000) -> int:
    return rng.choice((0, rng.randint(1, 999), rng.randint(1_000, top)))


def _heads(rng: random.Random, interstate: bool) -> dict:
    tax = _amount(rng, 900_000)
    if interstate:
        return {"igst_paise": tax, "cgst_paise": 0, "sgst_paise": 0}
    half = tax // 2
    return {"igst_paise": 0, "cgst_paise": half, "sgst_paise": tax - half}


def build_case(seed: int) -> dict:
    """The inputs for one case. Deterministic in the seed and in nothing else."""
    rng = random.Random(seed)
    sales = []
    for _ in range(rng.randint(0, 12)):
        interstate = rng.random() < 0.5
        sales.append(G.SalesTransaction(
            transaction_type=rng.choice(("invoice", "invoice", "invoice", "credit_note", "debit_note")),
            taxable_amount_paise=_amount(rng), cess_paise=rng.choice((0, 0, _amount(rng, 50_000))),
            supply_type=rng.choice(SUPPLY_TYPES), is_reverse_charge=rng.random() < 0.15,
            is_interstate=interstate, place_of_supply=rng.choice(STATES + ("",)),
            recipient_type=rng.choice(("registered", "registered", "unregistered", "composition", "uin")),
            **_heads(rng, interstate)))
    purchases = []
    for i in range(rng.randint(0, 12)):
        interstate = rng.random() < 0.5
        heads = _heads(rng, interstate)
        rcm = rng.random() < 0.25
        blocked = rng.random() < 0.2
        purchases.append(G.PurchaseTransaction(
            taxable_amount_paise=_amount(rng), cess_paise=rng.choice((0, 0, _amount(rng, 50_000))),
            is_reverse_charge=rcm, is_import_of_services=rcm and interstate and rng.random() < 0.5,
            ineligible_igst_paise=heads["igst_paise"] // 3 if blocked else 0,
            ineligible_cgst_paise=heads["cgst_paise"] // 3 if blocked else 0,
            ineligible_sgst_paise=heads["sgst_paise"] // 3 if blocked else 0,
            document_id=rng.choice((f"bill-{i}", f"bill-{i}", None)),
            document_label=f"PB/{seed}/{i}", supplier_name=rng.choice(("Acme", "", "Bharat Traders")),
            was_examined=rng.random() < 0.9, **heads))
    imports_of_goods = [G.ImportOfGoods(igst_paise=_amount(rng), cess_paise=rng.choice((0, _amount(rng, 40_000))),
                                        ineligible_igst_paise=rng.choice((0, 0, 1_000)))
                        for _ in range(rng.randint(0, 2))]
    gstr2a = [G.GSTR2ARecord(**_heads(rng, rng.random() < 0.5)) for _ in range(rng.randint(0, 8))]
    two_b = None
    if rng.random() < 0.6:
        two_b = {}
        for p in purchases:
            if p.document_id and rng.random() < 0.8:
                two_b[p.document_id] = TwoBDocument(
                    matched=rng.random() < 0.8, itc_available=rng.choice(("Y", "Y", "N", "")),
                    reason_code=rng.choice(("", "", "P", "C")),
                    igst_paise=p.igst_paise - rng.choice((0, 0, 100)), cgst_paise=p.cgst_paise,
                    sgst_paise=p.sgst_paise, cess_paise=p.cess_paise)
    reversals = [G.ITCReversal(reclaimable=rng.random() < 0.5, reason=rng.choice(("rule_37", "rule_42", "s17_5")),
                               cess_paise=rng.choice((0, 500)), **_heads(rng, rng.random() < 0.5))
                 for _ in range(rng.randint(0, 3))]
    reclaims = [G.ITCReversal(reclaimable=True, reason="rule_37", **_heads(rng, rng.random() < 0.5))
                for _ in range(rng.randint(0, 2))]
    advances = None
    if rng.random() < 0.3:
        def bucket():
            return {"taxable_paise": _amount(rng), "igst_paise": _amount(rng, 90_000),
                    "cgst_paise": _amount(rng, 45_000), "sgst_paise": _amount(rng, 45_000)}
        advances = G.AdvanceTaxOnReceipts(received=bucket(), adjusted=rng.choice(({}, bucket())))
    opening = CreditBalance()     # an empty ledger, as an answer: with no answer no set-off is worked out (POST-A-998)
    if rng.random() < 0.4:
        opening = CreditBalance(igst_paise=_amount(rng, 400_000), cgst_paise=_amount(rng, 200_000),
                                sgst_paise=_amount(rng, 200_000), cess_paise=rng.choice((0, 3_000)))
    return dict(sales=sales, purchases=purchases, gstr2a_records=gstr2a, reversals=reversals, reclaims=reclaims,
                have_2b=rng.choice((None, None, True, False)), advances=advances,
                imports_of_goods=imports_of_goods, two_b_by_document=two_b, opening_credit=opening)


def _plain(value):
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _plain(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted(_plain(v) for v in value)
    if isinstance(value, date):
        return value.isoformat()
    return value


#: Figures the result carries that it did not when the pins were taken. Left out of the fingerprint, so the pins still say that everything
#: which existed then answers as it did; each has a test of its own that ties it to figures that ARE pinned.
#: `credit_applied` (POST-A-630): tests/test_the_year_adds_up_how_each_months_tax_was_paid.py.
#: `inward_untaxed`, `itc_barred_*` (POST-A-059, 064): tests/test_a_purchase_that_bears_no_gst_says_why_and_reaches_table_5.py.
#: `rcm_by_supplier` (POST-B-103): tests/test_the_annual_return_splits_reverse_charge_by_supplier.py.
#: `impg_ineligible_*` (POST-A-732): tests/test_a_bill_of_entry_is_where_import_igst_enters_the_books.py. That change also moved the
#: blocked part of an import's tax from row 4(A)(5) to row 4(A)(1) (Circular 170/02/2022-GST, 4.3(A)), so the pins of the cases that
#: carry a bill of entry with blocked tax were taken again on 24-12-2026; the pins of every other case are as they were.
#: `rcm_taxable_value` (POST-A-803): tests/test_gstr3b_payload_matches_gstn_utility.py. That change also moved the file to the shape of GSTN's
#: own utility: the value on 3.1(d), the nil heads on 3.1(c) and (e), `ltfee_details` for the late fee, and no Table 3.2 from November 2025. All the
#: pins were taken again on 26-12-2026, after checking that every case, with those four put back as they were, gave its earlier pin.
#: `operator_*`, `through_operator_value` (POST-B-094): tests/test_a_supply_through_an_ecommerce_operator_is_on_its_own_rows.py. That change also
#: writes Table 3.1.1(ii) as GSTN's utility does, its value and no tax key, where four nil heads stood; the pins were taken again on 27-12-2026,
#: after checking that all 300 cases, with that block put back, gave their earlier pin.
#: `isd_*` (POST-B-102): tests/test_credit_a_distributor_sends_is_in_the_return_of_the_registration_that_receives_it.py. No case here has a distributor, so each is nil and every pin stands.
#: `set_off_is_known`, `net_tax_paise` (POST-A-998): tests/test_a_gstr3b_has_no_cash_figure_until_the_credit_ledger_is_recorded.py. Every pin stands.
ADDED_SINCE = ("set_off_is_known", "net_tax_paise", "credit_applied", "rcm_taxable_value", "rcm_by_supplier", "inward_untaxed", "itc_barred_igst", "itc_barred_cgst", "itc_barred_sgst", "itc_barred_cess",
               "impg_ineligible_igst", "impg_ineligible_cess",
               "operator_value", "operator_igst", "operator_cgst", "operator_sgst", "operator_cess", "through_operator_value",
               "operator_cash_igst", "operator_cash_cgst", "operator_cash_sgst", "operator_cash_cess", "operator_cash_paise",
               "isd_igst", "isd_cgst", "isd_sgst", "isd_cess", "isd_owed_igst", "isd_owed_cgst", "isd_owed_sgst", "isd_owed_cess")


def _interest(result) -> dict:
    """What the caller hands the file for a return filed on 7-10-2026: the computer worked it itself when these answers were pinned (POST-A-998)."""
    from domain.compliance import dates_in_force
    from domain.gst.late_filing import interest_on_late_return
    due = dates_in_force.gstr3b(int(PERIOD[2:]), int(PERIOD[:2]))
    return {h: interest_on_late_return(due_date=due, filed_on=date(2026, 10, 7), cash_payable_paise=getattr(result, f"cash_payable_{h}") or 0).interest_paise
            for h in ("igst", "cgst", "sgst", "cess")}


def answer(case: dict) -> dict:
    """Everything a caller can read off one computation."""
    result = G.compute_gstr3b(**case)
    figures = {}
    for name in sorted(dir(result)):
        if name.startswith("_") or name == "as_gstn_payload" or name in ADDED_SINCE:
            continue
        value = getattr(result, name)
        if not callable(value):
            figures[name] = _plain(value)
    return {
        "figures": figures,
        "payload_on_time": _plain(result.as_gstn_payload(GSTIN, PERIOD)),
        "payload_late": _plain(result.as_gstn_payload(GSTIN, PERIOD, interest_by_head=_interest(result))),
    }


def fingerprint(case: dict) -> str:
    text = json.dumps(answer(case), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:20]


def test_every_case_answers_as_the_computer_did_before_the_split():
    pinned = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert pinned["cases"] == CASES and len(pinned["hashes"]) == CASES
    changed = [seed for seed in range(CASES) if fingerprint(build_case(seed)) != pinned["hashes"][seed]]
    assert not changed, f"the computer answers differently on seeds {changed[:20]} ({len(changed)} of {CASES})"


def test_the_cases_reach_every_table_so_the_pins_cannot_go_blind():
    """A generator that stopped producing, say, reverse-charge purchases would leave the pins green over a table nobody
    exercised. Each table must be non-zero in a good share of the cases."""
    reached = {k: 0 for k in ("outward", "zero", "nil", "non_gst", "inter_sup", "advance", "rcm", "imps", "impg",
                              "blocked", "rule_36_4", "rev_perm", "rev_temp", "reclaim", "opening", "net", "closing")}
    for seed in range(CASES):
        r = G.compute_gstr3b(**build_case(seed))
        reached["outward"] += bool(r.outward_taxable_value)
        reached["zero"] += bool(r.outward_zero_rated)
        reached["nil"] += bool(r.outward_nil_exempt)
        reached["non_gst"] += bool(r.outward_non_gst)
        reached["inter_sup"] += bool(r.inter_sup_unreg or r.inter_sup_comp or r.inter_sup_uin)
        reached["advance"] += bool(r.advance_taxable_value)
        reached["rcm"] += bool(r.rcm_igst or r.rcm_cgst)
        reached["imps"] += bool(r.imps_igst)
        reached["impg"] += bool(r.impg_igst)
        reached["blocked"] += bool(r.itc_ineligible_igst or r.itc_ineligible_cgst)
        reached["rule_36_4"] += bool(r.rule_36_4.applied)
        reached["rev_perm"] += bool(r.itc_rev_perm_igst or r.itc_rev_perm_cgst)
        reached["rev_temp"] += bool(r.itc_rev_temp_igst or r.itc_rev_temp_cgst)
        reached["reclaim"] += bool(r.itc_reclaimed_igst or r.itc_reclaimed_cgst)
        reached["opening"] += bool(r.opening_credit_paise)
        reached["net"] += bool(r.net_igst or r.net_cgst or r.net_sgst)
        reached["closing"] += bool(r.closing_igst or r.closing_cgst or r.closing_sgst)
    thin = {k: n for k, n in reached.items() if n < 15}
    assert not thin, f"these tables are reached in fewer than 15 of {CASES} cases: {thin}"


def test_the_fingerprint_sees_a_one_paisa_change():
    """The pin is only as fine as what it hashes: one paisa more on one sale must change the case's fingerprint."""
    case = build_case(7)
    assert case["sales"], "seed 7 must carry a sale for this control"
    before = fingerprint(case)
    first = case["sales"][0]
    case["sales"][0] = dataclasses.replace(first, taxable_amount_paise=first.taxable_amount_paise + 1)
    assert fingerprint(case) != before


if __name__ == "__main__":
    FIXTURE.write_text(json.dumps({"cases": CASES, "hashes": [fingerprint(build_case(s)) for s in range(CASES)]},
                                  indent=0) + "\n", encoding="utf-8")
    print(f"wrote {CASES} fingerprints to {FIXTURE}")
