"""The robot's company is plainly made up, its identifiers are ones the product accepts, its GST rates are the notification's own,
and its plan never asks the factory for material it does not have (POST-A-648).

THE RATES ARE READ, NOT REMEMBERED. Every code the company deals in must sit in Schedule II (9 per cent central tax, so 18 per
cent GST) of Notification 9/2025-Central Tax (Rate), whose text is stored in docs/compliance/sources/gst-notifications/. This test
reads that text, finds where Schedule II begins and ends, and looks for each code there, as a single heading or inside a range of
headings ("7208 to 7212"). And the company's first day is on or after the day that notification took effect (22-09-2025), because
the rate before it was never read.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from domain.gst import gstin as gstin_rule
from domain.gst.uqc import is_valid as is_valid_uqc
from scripts.robot_ca import company as co
from scripts.robot_ca import world

NOTIFICATION = (Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-notifications"
                / "09-2025-central-tax-rate.txt")


def _schedule_ii() -> str:
    text = NOTIFICATION.read_text(encoding="utf-8")
    start = text.index("Schedule II – 9 %")
    end = text.index("Schedule III– 20%")
    return text[start:end]


def _in(schedule: str, code: str) -> bool:
    for m in re.finditer(r"^\s*\d+\.\s+(\d{4})(?:\s+to\s+(\d{4}))?\s", schedule, re.M):
        lo, hi = m.group(1), m.group(2) or m.group(1)
        if lo <= code[:4] <= hi:
            return True
    return False


def test_every_code_the_company_deals_in_is_in_schedule_ii_of_the_notification_that_was_read():
    schedule = _schedule_ii()
    assert co.GST_RATE_PERCENT == 18.0
    missing = [i.hsn for i in co.ITEMS if not _in(schedule, i.hsn)]
    assert not missing, f"not found in Schedule II of 9/2025-CT(Rate): {missing}"


def test_the_reading_is_not_vacuous():
    """A code from Schedule I (5%) is not found in Schedule II: the search reads the schedule, not the whole file."""
    assert not _in(_schedule_ii(), "0402")   # a Schedule I heading (milk and cream, concentrated)
    assert _in(_schedule_ii(), "7210")       # inside "7208 to 7212"


def test_the_company_starts_on_or_after_the_notification_took_effect():
    text = NOTIFICATION.read_text(encoding="utf-8")
    assert "come into force with effect from the 22nd day of September, 2025" in text
    assert co.START >= date(2025, 9, 22)


def test_every_identifier_is_one_the_product_accepts():
    assert gstin_rule.is_valid(co.CLIENT["gstin"]) and gstin_rule.pan_of(co.CLIENT["gstin"]) == co.COMPANY_PAN
    assert re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", co.COMPANY_PAN) and co.COMPANY_PAN[3] == "C"
    assert re.fullmatch(r"[A-Z]{4}[0-9]{5}[A-Z]", co.COMPANY_TAN)
    assert re.fullmatch(r"[LU][0-9]{5}[A-Z]{2}[0-9]{4}[A-Z]{3}[0-9]{6}", co.COMPANY_CIN)
    for p in (*co.CUSTOMERS, *co.SUPPLIERS):
        assert gstin_rule.is_valid(p.gstin), p.name
        assert gstin_rule.state_code(p.gstin) == p.state
    assert all(is_valid_uqc(i.unit) for i in co.ITEMS)


def test_everything_is_named_as_made_up_and_nobody_can_be_reached():
    assert "Demo" in co.COMPANY_NAME and co.MARKER in co.CLIENT["notes"]
    assert all("Demo" in p.name for p in (*co.CUSTOMERS, *co.SUPPLIERS))
    assert not {"email", "mobile", "phone"} & set(co.CLIENT)


def test_the_plan_never_asks_for_material_the_store_does_not_hold_and_the_store_does_not_fill_up():
    """Fourteen months of the world's own plan: every production day is covered by what was bought before it, and the store
    ends holding no more than a fortnight's material."""
    stock: dict[str, float] = {}
    for d in world.days(co.START, date(2026, 12, 31)):
        for bill in world.purchases(d).values():
            for m, q in bill.items():
                stock[m] = stock.get(m, 0) + q
        for m, q in world.material_need(world.production(d)).items():
            stock[m] = stock.get(m, 0) - q
            assert stock[m] >= -1e-9, f"{d}: {m} short by {-stock[m]}"
    fortnight = world.material_need({"truss": 4 * 12, "bracket": 200 * 12})
    assert all(stock[m] <= fortnight[m] for m in stock), stock


def test_the_plan_is_the_same_every_time():
    d = date(2026, 2, 17)
    assert world.purchases(d) == world.purchases(d) and world.sales(d) == world.sales(d)
    assert world.production(d) == world.production(d)
    assert world.h("x", 1) == world.h("x", 1) != world.h("x", 2)


def test_a_customer_pays_after_the_invoice_and_the_company_pays_on_a_working_day():
    for n in range(50):
        inv = f"DFW/25-26/{n:04d}"
        on = world.customer_pays_on(inv, date(2025, 10, 6), 30, 0)
        assert on > date(2025, 10, 6)
    for k in range(30):
        assert world.working(world.company_pays_on(date(2025, 10, 1) + world.timedelta(days=k), 30))
