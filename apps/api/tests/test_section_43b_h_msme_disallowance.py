"""IT Act §43B(h) — a sum payable to a micro or small enterprise, paid late.

PUR-15. `/accounting/msme-tracker` asked the CA to type every bill in again
into `msme_payments` and then computed the whole statutory rule in TypeScript.
The figure was a re-keying of data the books already hold, it drifted the
moment a bill was corrected, `rbac()` never ran on the write, and the rule
lived in the browser.

These pin the RULE. The fetch is tested in
tests/test_the_43b_h_working_reads_the_purchase_ledger.py.

WHAT MATTERS MOST HERE, in order:

  * the limit is FIFTEEN days, not forty-five. Forty-five is the number every
    article quotes and it is the exception (the proviso to MSMED §15 caps a
    WRITTEN agreement); applying it by default gives a month's grace the Act
    does not and understates the disallowance;
  * the first proviso to §43B does not reach clause (h);
  * only MICRO and SMALL — a medium enterprise is registered under the MSMED
    Act and is still outside §15 (§2(n));
  * an unclassified vendor is NAMED, not assumed either way.
"""
from __future__ import annotations

from datetime import date

import pytest

from domain.income_tax import section_43b_h as rule
from domain.income_tax.section_43b_h import (
    APPOINTED_DAY_DAYS, Bill, MAX_AGREED_DAYS, Payment, compute, fy_of,
    limit_days,
)

FY = "2025-26"
MAY1 = date(2025, 5, 1)


def _bill(**kw):
    base = dict(bill_id="b1", bill_no="INV-1", vendor_id="v1",
                vendor_name="Acme Tools", msme_status="micro", bill_date=MAY1,
                total_paise=1_18_000, deductible_paise=1_00_000)
    base.update(kw)
    return Bill(**base)


# ── the time limit ───────────────────────────────────────────────────────────

def test_the_limit_is_fifteen_days_with_no_written_agreement():
    """MSMED §2(b): the appointed day is the day immediately following the
    expiry of FIFTEEN days from acceptance. Not forty-five."""
    days, why = limit_days(None)
    assert days == APPOINTED_DAY_DAYS == 15
    assert "§2(b)" in why and "no written agreement" in why


def test_a_written_agreement_sets_the_period():
    days, why = limit_days(30)
    assert days == 30
    assert "Written agreement" in why


def test_a_written_agreement_longer_than_forty_five_is_capped_AND_says_so():
    """The proviso to §15: 'in no case shall the period agreed upon ... exceed
    forty-five days'. A sixty-day contract is not void — it is ineffective
    past forty-five — so what is stored is what the contract says and the
    capping is stated rather than silently applied."""
    days, why = limit_days(60)
    assert days == MAX_AGREED_DAYS == 45
    assert "60 days" in why and "capped at 45" in why


def test_a_nonsense_period_falls_back_to_the_statutory_default():
    days, why = limit_days(0)
    assert days == 15
    assert "not a period" in why


def test_payment_on_the_last_day_of_the_limit_is_in_time():
    """§15 requires payment 'before the appointed day', and the appointed day
    is the day AFTER the fifteen expire — so day fifteen itself is in time."""
    r = compute([_bill(payments=(Payment(date(2025, 5, 16), 1_18_000),))],
                financial_year=FY)
    assert r.bills[0].due_by == "2025-05-16"
    assert r.disallowed_paise == 0


def test_payment_the_next_day_is_late():
    r = compute([_bill(payments=(Payment(date(2025, 5, 17), 1_18_000),))],
                financial_year=FY)
    assert (r.bills[0].paid_in_time_paise, r.bills[0].paid_late_paise) == (0, 1_18_000)


# ── who it reaches ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("status", ["micro", "small"])
def test_micro_and_small_are_reached(status):
    r = compute([_bill(msme_status=status, payments=())], financial_year=FY)
    assert r.disallowed_paise == 1_00_000
    assert r.bills[0].included is True


@pytest.mark.parametrize("status", ["medium", "not_registered"])
def test_medium_and_unregistered_are_not(status):
    """MSMED §2(n) makes a 'supplier' a micro or small enterprise. A MEDIUM
    enterprise is registered under the Act and is still outside §15 — the same
    line Schedule III's payables ageing draws for row (i)."""
    r = compute([_bill(msme_status=status, payments=())], financial_year=FY)
    assert r.disallowed_paise == 0
    assert r.bills[0].included is False
    assert "§2(n)" in r.bills[0].reason


def test_an_unclassified_vendor_is_named_and_left_out():
    """Whether a supplier is micro or small is a fact about their Udyam
    registration that no ledger holds. Guessing 'not MSME' would silently drop
    a disallowance; guessing 'micro' would add one that is not due."""
    r = compute([_bill(msme_status=None, payments=())], financial_year=FY)
    assert r.disallowed_paise == 0
    assert r.bills[0].reason == rule.GAP_MSME_STATUS_NOT_CLASSIFIED
    assert len(r.gaps) == 1
    assert "Udyam" in r.gaps[0]


def test_an_unclassified_vendors_many_bills_are_one_gap_not_one_per_bill():
    """Form 3CD clause 26 rendered ~755 near-identical lines from 29 vendors
    with 25-36 bills each — one copy of the SAME sentence per bill of an
    unclassified vendor, because the fact ('this vendor's MSME status is not
    recorded') is about the VENDOR and was being reported per BILL. Every one
    of a busy vendor's bills still shows the gap in `bills[i].reason`
    individually; the SUMMARY names the vendor once and says how many."""
    bills = [
        _bill(bill_id=f"b{i}", bill_no=f"INV-{i}", vendor_id="v1",
              vendor_name="Sharma Traders", msme_status=None, payments=())
        for i in range(30)
    ]
    r = compute(bills, financial_year=FY)
    assert len(r.bills) == 30, "every bill still gets its own row in the register"
    assert all(b.reason == rule.GAP_MSME_STATUS_NOT_CLASSIFIED for b in r.bills)
    matches = [g for g in r.gaps if "Sharma Traders" in g]
    assert len(matches) == 1, (
        f"expected ONE gap line for the vendor's 30 bills, got {len(matches)}: "
        f"{matches}")
    assert "30 bills" in matches[0]
    assert "Udyam" in matches[0]


def test_two_unclassified_vendors_each_get_their_own_one_line_gap():
    """Grouping is PER VENDOR, not a single blanket sentence for the whole
    return — two different suppliers are two different Udyam facts."""
    bills = [
        _bill(bill_id="b1", vendor_id="v1", vendor_name="Acme Tools",
              msme_status=None, payments=()),
        _bill(bill_id="b2", vendor_id="v2", vendor_name="Beta Traders",
              msme_status=None, payments=()),
        _bill(bill_id="b3", vendor_id="v2", vendor_name="Beta Traders",
              msme_status=None, payments=()),
    ]
    r = compute(bills, financial_year=FY)
    unclassified_gaps = [g for g in r.gaps if "Udyam" in g]
    assert len(unclassified_gaps) == 2
    acme = next(g for g in unclassified_gaps if "Acme Tools" in g)
    beta = next(g for g in unclassified_gaps if "Beta Traders" in g)
    assert "1 bill" in acme
    assert "2 bills" in beta


def test_a_vendors_many_undated_bills_are_also_one_gap_not_one_per_bill():
    """Same defect, same fix, on the sibling gap: a bill with no date is a
    fact about that DOCUMENT, but a vendor whose bills are routinely entered
    without one still owes ONE sentence, not one per undated bill."""
    bills = [
        _bill(bill_id=f"b{i}", vendor_id="v3", vendor_name="Gupta & Sons",
              bill_date=None, payments=())
        for i in range(5)
    ]
    r = compute(bills, financial_year=FY)
    matches = [g for g in r.gaps if "Gupta & Sons" in g]
    assert len(matches) == 1, f"expected one line, got {len(matches)}: {matches}"
    assert "5 bills" in matches[0]
    assert "no date" in matches[0]


# ── the amount ───────────────────────────────────────────────────────────────

def test_the_disallowance_is_the_DEDUCTION_not_the_gross_invoice():
    """§15 obliges payment of the whole invoice; §43B disallows a DEDUCTION.
    Creditable GST is input tax credit, not an expense, so it is not at risk."""
    r = compute([_bill(total_paise=1_18_000, deductible_paise=1_00_000,
                       payments=())], financial_year=FY)
    assert r.disallowed_paise == 1_00_000


def test_a_part_payment_in_time_saves_its_own_share():
    """§43B(h) reaches 'any sum payable ... beyond the time limit' — the part
    still owing at the limit, not the whole invoice."""
    r = compute([_bill(payments=(Payment(date(2025, 5, 10), 59_000),))],
                financial_year=FY)
    # Half the gross was in time, so half the deduction stands.
    assert r.disallowed_paise == 50_000
    assert r.bills[0].paid_in_time_paise == 59_000
    assert r.bills[0].unpaid_paise == 59_000


def test_tds_withheld_counts_as_paid_to_the_supplier():
    """The same interpretation domain/gst/itc_reversal.py applies to Rule 37:
    tax deducted is remitted to the government on the supplier's behalf and
    credited to them under §199, so the supply is settled even though less
    cash moved. Treating it as unpaid would disallow a sum in substance paid."""
    r = compute([_bill(tds_paise=18_000,
                       payments=(Payment(date(2025, 5, 10), 1_00_000),))],
                financial_year=FY)
    assert r.disallowed_paise == 0
    assert r.bills[0].unpaid_paise == 0


def test_without_the_tds_allowance_the_same_bill_would_be_disallowed():
    """Pins the size of the interpretation."""
    r = compute([_bill(tds_paise=0,
                       payments=(Payment(date(2025, 5, 10), 1_00_000),))],
                financial_year=FY)
    assert r.disallowed_paise > 0


def test_a_capitalised_bill_is_reported_and_disallows_nothing():
    """Nothing was deducted — the cost sits on the balance sheet and only the
    depreciation is claimed. The MSMED §15 obligation to pay is unaffected,
    which is why it is reported rather than dropped."""
    r = compute([_bill(capitalised=True, payments=())], financial_year=FY)
    assert r.disallowed_paise == 0
    assert "Capitalised" in r.bills[0].reason
    assert "§15 obligation to pay still stands" in r.bills[0].reason


# ── which year ───────────────────────────────────────────────────────────────

def test_a_bill_of_an_earlier_year_does_not_add_back_this_year():
    r = compute([_bill(bill_date=date(2024, 5, 1), payments=())],
                financial_year=FY)
    assert r.disallowed_paise == 0


def test_an_earlier_years_bill_paid_late_this_year_comes_BACK_this_year():
    """§43B allows the sum 'in computing the income of that previous year in
    which such sum is actually paid'."""
    r = compute([_bill(bill_date=date(2024, 5, 1),
                       payments=(Payment(date(2025, 9, 1), 1_18_000),))],
                financial_year=FY)
    assert r.disallowed_paise == 0
    assert r.allowed_on_payment_paise == 1_00_000


def test_paying_it_in_a_different_year_releases_nothing_here():
    r = compute([_bill(bill_date=date(2024, 5, 1),
                       payments=(Payment(date(2027, 9, 1), 1_18_000),))],
                financial_year=FY)
    assert r.allowed_on_payment_paise == 0


def test_a_bill_paid_late_but_inside_its_own_year_adds_nothing_back():
    """§43B allows the deduction "in computing the income ... of that previous year in which such sum is actually paid" (POST-A-896). Paid in the
    year it accrued in, that is the same return: this used to add the whole of it back and give it back in no year at all."""
    bill = _bill(bill_date=date(2025, 5, 1), payments=(Payment(date(2025, 9, 1), 1_18_000),))
    r = compute([bill], financial_year=FY)
    assert (r.disallowed_paise, r.allowed_on_payment_paise) == (0, 0)
    assert r.bills[0].paid_late_in_fys == ("2025-26",)
    assert "allowed in FY 2025-26" in r.bills[0].reason and "still owed" in r.bills[0].reason
    after = compute([bill], financial_year="2026-27")
    assert (after.disallowed_paise, after.allowed_on_payment_paise) == (0, 0)


@pytest.mark.parametrize("paid_on,this_year,next_year", [
    (date(2026, 3, 31), 0, 0),                 # the last day of the year is in it
    (date(2026, 4, 1), 1_00_000, 1_00_000),    # a day later it is not, and it comes back in the year it was paid
])
def test_the_year_end_is_what_decides_the_add_back(paid_on, this_year, next_year):
    bill = _bill(payments=(Payment(paid_on, 1_18_000),))
    assert compute([bill], financial_year=FY).disallowed_paise == this_year
    assert compute([bill], financial_year="2026-27").allowed_on_payment_paise == next_year


def test_every_rupee_disallowed_comes_back_once():
    """In time, late inside the year, late in the next year and never: only the last two are disallowed, and only what is paid is released."""
    bill = _bill(total_paise=4_00_000, deductible_paise=4_00_000, payments=(
        Payment(date(2025, 5, 10), 1_00_000), Payment(date(2025, 12, 1), 1_00_000), Payment(date(2026, 7, 1), 1_00_000)))
    r, n = compute([bill], financial_year=FY), compute([bill], financial_year="2026-27")
    assert r.disallowed_paise == 2_00_000 and n.allowed_on_payment_paise == 1_00_000
    assert n.bills[0].still_disallowed_paise == 1_00_000 and r.bills[0].still_disallowed_paise == 0


def test_a_limit_that_has_not_run_out_disallows_nothing_yet():
    bill = _bill(bill_date=date(2026, 3, 28))
    assert compute([bill], financial_year=FY, today=date(2026, 4, 12)).disallowed_paise == 0        # the fifteenth day itself
    assert compute([bill], financial_year=FY, today=date(2026, 4, 13)).disallowed_paise == 1_00_000
    assert compute([bill], financial_year=FY).disallowed_paise == 1_00_000


def test_a_year_still_running_says_that_paying_by_its_end_saves_the_deduction():
    said = compute([_bill()], financial_year=FY, today=date(2025, 12, 1)).caveats
    assert any("has not ended" in c and "31 Mar 2026" in c for c in said)
    assert not any("has not ended" in c for c in compute([_bill()], financial_year=FY, today=date(2026, 6, 1)).caveats)


# ── Form 3CD clause 22(ii) and (iii) ─────────────────────────────────────────

def test_clause_22_counts_the_years_bills_of_micro_and_small_suppliers():
    late_then_paid = Payment(date(2025, 12, 1), 1_18_000)
    r = compute([
        _bill(bill_id="in-time", payments=(Payment(date(2025, 5, 10), 1_18_000),)),
        _bill(bill_id="late-in-year", payments=(late_then_paid,)),
        _bill(bill_id="unpaid"),
        _bill(bill_id="capital", capitalised=True, payments=(Payment(date(2025, 5, 10), 1_18_000),)),
        _bill(bill_id="medium", msme_status="medium"), _bill(bill_id="not-said", msme_status=None),
        _bill(bill_id="last-year", bill_date=date(2025, 3, 25)),
    ], financial_year=FY)
    limbs = rule.clause_22_limbs(r)
    assert limbs["total_required_to_be_paid_paise"] == 4 * 1_18_000
    assert limbs["paid_within_time_paise"] == 2 * 1_18_000
    assert limbs["not_paid_in_time_and_inadmissible_paise"] == r.disallowed_paise == 1_00_000
    # What is in neither: the late-in-year bill whole, and the unpaid one's GST, which is credit.
    assert limbs["neither_paise"] == 1_18_000 + 18_000


def test_the_forms_words_for_the_three_limbs_are_in_the_stored_form():
    import re
    from pathlib import Path
    form = re.sub(r"\s+", " ", (Path(__file__).resolve().parents[3] / "docs/compliance/sources/income-tax/form-3cd.txt").read_text(encoding="utf-8"))
    assert "(ii) Total amount required to be paid to to a micro or small enterprise, as referred to in section 15 of the MSMED Act, during the previous year" in form
    assert "(a) paid up to time given under section 15 of the MSMED Act" in form
    assert "(b) not paid up to time given under section 15 of the MSMED Act and inadmissible for the previous year.]" in form
    act = re.sub(r"\s+", " ", "".join(p.read_text(encoding="utf-8") for p in sorted((Path(__file__).resolve().parents[3] / "docs/compliance/sources/income-tax").glob("ita-1961-pages-0101-0200.txt"))))
    assert "only in computing the income referred to in Section 28 of that previous year in which such sum is actually paid by him" in act


@pytest.mark.parametrize("d,fy", [
    (date(2025, 4, 1), "2025-26"), (date(2026, 3, 31), "2025-26"),
    (date(2025, 3, 31), "2024-25"), (date(2026, 4, 1), "2026-27"),
])
def test_the_financial_year_runs_april_to_march(d, fy):
    assert fy_of(d) == fy


def test_the_clause_does_not_reach_a_year_before_2023_24():
    """Inserted by the Finance Act 2023 with effect from AY 2024-25."""
    r = compute([_bill(payments=())], financial_year="2022-23")
    assert r.applicable is False
    assert r.disallowed_paise == 0
    assert any("Finance Act 2023" in c for c in r.caveats)


# ── what every answer says ───────────────────────────────────────────────────

def test_every_answer_says_the_first_proviso_does_not_apply():
    """The single commonest mistake with this clause: every other §43B item is
    saved by paying before the §139(1) return date, and (h) is not."""
    r = compute([], financial_year=FY)
    assert rule.FIRST_PROVISO_DOES_NOT_APPLY in r.caveats
    assert "does NOT reach clause (h)" in rule.FIRST_PROVISO_DOES_NOT_APPLY


def test_the_proxy_caveat_appears_only_on_a_bill_THAT_USED_THE_PROXY():
    """§15 runs from the day of acceptance or deemed acceptance, and until
    PUR-25 the books held only the bill date — so this caveat was on EVERY
    answer, including an empty one.

    Migration 393's goods receipt supplies the real date, so the caveat is now
    emitted only for the bills that actually fell back. A caveat that appears
    whether or not it applies is one a reader learns to skip, and this one has
    to be read: the proxy gives the EARLIEST due date and therefore the
    LARGEST disallowance.
    """
    assert "ACCEPTANCE" in rule.ACCEPTANCE_DATE_NOT_HELD
    # Nothing to speak for.
    assert rule.ACCEPTANCE_DATE_NOT_HELD not in compute(
        [], financial_year=FY).caveats
    # A bill with no goods receipt behind it.
    proxied = compute([_bill(payments=())], financial_year=FY)
    assert rule.ACCEPTANCE_DATE_NOT_HELD in proxied.caveats
    # And one with a real acceptance date does not raise it.
    accepted = compute(
        [_bill(payments=(), acceptance_date=date(2025, 5, 20))],
        financial_year=FY)
    assert rule.ACCEPTANCE_DATE_NOT_HELD not in accepted.caveats


def test_the_clock_runs_from_the_ACCEPTANCE_date_where_one_is_held():
    """MSMED §2(b), Explanation: the day of acceptance is the day of ACTUAL
    DELIVERY. Goods arrive after the invoice as often as before, so the real
    date is usually LATER than the bill date — which lengthens the period and
    can only REMOVE a disallowance the proxy manufactured, never create one."""
    bill_date = date(2025, 5, 1)
    delivered = date(2025, 5, 20)
    paid = date(2025, 6, 2)          # 32 days after the bill, 13 after delivery
    # The WHOLE gross, so nothing is left unpaid to disallow proportionally —
    # the only thing under test here is which date the fifteen days run from.
    settled = (rule.Payment(paid, 1_18_000),)
    # On the proxy that is late; §15's fifteen days ran out on 16 May.
    on_proxy = compute([_bill(bill_date=bill_date, payments=settled)],
                       financial_year=FY)
    assert on_proxy.bills[0].paid_late_paise == 1_18_000
    # On the real acceptance date it is in time — 4 June was the limit.
    on_acceptance = compute([_bill(bill_date=bill_date,
                                   acceptance_date=delivered,
                                   payments=settled)],
                            financial_year=FY)
    outcome = on_acceptance.bills[0]
    assert outcome.paid_late_paise == 0
    assert outcome.due_by == "2025-06-04"
    assert "day of acceptance" in outcome.limit_source


def test_the_YEAR_of_the_add_back_is_still_the_BILL_s():
    """§43B(h) disallows a deduction claimed in the previous year the expense
    ACCRUED in, and the expense accrues with the bill. Only the fifteen-day
    CLOCK moves to the acceptance date — a March bill received in April must
    not silently move its disallowance into the next year's computation."""
    march = date(2026, 3, 20)
    april = date(2026, 4, 5)
    r = compute([_bill(bill_date=march, acceptance_date=april, payments=())],
                financial_year=FY)
    assert r.disallowed_paise == 1_00_000, (
        "the add-back left FY 2025-26 because the goods arrived in April")


def test_a_bill_with_no_date_is_a_gap_not_a_disallowance():
    r = compute([_bill(bill_date=None, payments=())], financial_year=FY)
    assert r.disallowed_paise == 0
    assert any("no date" in g for g in r.gaps)


def test_to_dict_carries_both_directions():
    d = compute([_bill(payments=())], financial_year=FY).to_dict()
    assert d["disallowed_paise"] == 1_00_000
    assert d["allowed_on_payment_paise"] == 0
    assert d["financial_year"] == FY
    assert d["bills"][0]["limit_days"] == 15
    assert d["bills"][0]["due_by"] == "2025-05-16"


def test_the_two_msmed_sentences_say_what_the_stored_act_says():
    """POST-A-732: section 15 puts payment "before the appointed day" where nothing is agreed in writing, and the appointed day is
    the day after the fifteen days, so the sentence says payment is due within them; and section 23 is quoted in its own words."""
    from pathlib import Path
    from domain.income_tax import msmed_interest
    act = " ".join((Path(__file__).resolve().parents[3] / "docs/compliance/sources/msmed-act/msmed-act-2006.txt")
                   .read_text(encoding="utf-8").split())
    assert "where there is no agreement in this behalf, before the appointed day" in act
    assert ("“appointed day” means the day following immediately after the expiry of the period of fifteen days from the day of "
            "acceptance or the day of deemed acceptance") in act
    days, why = rule.limit_days(None)
    assert days == 15 and "payment is due within 15 days of acceptance, before the appointed day" in why
    assert "the appointed day is 15 days" not in why
    quoted = msmed_interest.SECTION_23_DISALLOWS_IT.split('"')[1]
    assert quoted in act and quoted.endswith("be allowed as deduction")
