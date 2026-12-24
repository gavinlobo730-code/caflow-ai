"""ONE DAY'S WORK IS DIVIDED BETWEEN TWO ROBOTS AND NEVER DONE TWICE (POST-A-672).

`scripts/robot_ca --leave-for-the-screens FILE` leaves the last day's last invoice, a Monday's first customer receipt and a month's payroll run for the browser
robot (apps/web/scripts/browser-robot.mjs), written down as the robot would have sent them. These hold the three things that make that safe on the live product:
what is left is exactly what the robot itself would have done, everything else is done as before, and the next night finishes whatever the browser robot did not.
"""
from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest

from scripts.robot_ca import world
from scripts.robot_ca.__main__ import run_the_night
from scripts.robot_ca.assets import Assets
from scripts.robot_ca.books import Books
from scripts.robot_ca.company import COMPANY_NAME
from scripts.robot_ca.gst import Gst
from scripts.robot_ca.payroll import Payroll
from scripts.robot_ca.share import Share
from scripts.robot_ca.tax import Tax
from tests.test_every_request_the_robot_ca_sends_is_one_its_door_accepts import _Product

#: A Monday with orders on it, whose statement (3 to 9 November) closes no month and holds a customer's payment.
MONDAY = date(2025, 11, 10)
#: The last working day of November 2025: a Saturday.
PAY_DAY = date(2025, 11, 29)


def _night(until: date, leave=None):
    product = _Product()
    quiet = {"say": lambda *_: None}
    books, gst, payroll = Books(product, **quiet), Gst(product, **quiet), Payroll(product, **quiet)
    run_the_night(books, gst, payroll, Assets(product, books, **quiet), until, max_days=400, works_up_to=until, tax=Tax(product, payroll, **quiet), leave=leave)
    return product, books, payroll


def _sent(product, path):
    return [body for method, p, body in product.writes if method == "POST" and p == path]


@pytest.fixture(scope="module")
def monday(tmp_path_factory):
    file = tmp_path_factory.mktemp("share") / "share.json"
    return (*_night(MONDAY, file), json.loads(file.read_text()))


def test_the_invoice_left_is_the_one_the_robot_would_have_raised(monday):
    product, _, _, left = monday
    whole, *_ = _night(MONDAY)
    ref = world.sale_reference(MONDAY, len(world.sales(MONDAY)) - 1)
    would = next(b for b in _sent(whole, "/api/sales-invoices/") if b["reference_no"] == ref)
    assert {k: left["invoice"][k] for k in would if k in left["invoice"]} == {k: v for k, v in would.items() if k not in ("client_id", "customer_id")}
    assert left["invoice"]["customer"].startswith("Demo ") or "Demo" in left["invoice"]["customer"]
    assert ref not in {b["reference_no"] for b in _sent(product, "/api/sales-invoices/")}, "the invoice was left and raised as well"
    assert len(_sent(whole, "/api/sales-invoices/")) == len(_sent(product, "/api/sales-invoices/")) + 1, "more than the one invoice was left"


def test_the_receipt_left_is_one_line_of_the_week_and_names_the_invoice_it_pays(monday):
    product, books, _, left = monday
    receipt = left["receipt"]
    assert receipt["invoice_no"] in {i["invoice_no"] for i in books.invoices}
    assert receipt["amount_paise"] > 0
    unmatched = [t for t in product.uploaded if t["id"] not in product.matched]
    assert [t["description"] for t in unmatched] == [receipt["narration"]], "more than one bank line was left, or the wrong one"


def test_the_file_says_whose_work_it_is(monday):
    _, books, _, left = monday
    assert (left["company_id"], left["day"]) == (books.ids.client, MONDAY.isoformat())
    assert "payroll" not in left, "a Monday in the middle of a month left a payroll run"


def test_the_next_night_finishes_what_the_browser_robot_did_not(monday):
    product, books, _, left = monday
    books.share = Share()
    books.day(MONDAY)
    refs = [b["reference_no"] for b in _sent(product, "/api/sales-invoices/")]
    assert refs.count(left["invoice"]["reference_no"]) == 1, "the invoice left is not raised once, and once only, by the next night"
    assert not [t for t in product.uploaded if t["id"] not in product.matched], "the receipt left is still not matched"


def test_the_next_night_does_nothing_again_when_the_browser_robot_did_it():
    product, books, _ = _night(date(2025, 10, 8))
    before = len(product.writes)
    books.share = Share()
    books.day(date(2025, 10, 8))
    made = [p for _, p, _ in product.writes[before:]]
    assert not [p for p in made if "sales-invoices" in p], "an invoice that exists under the robot's reference is raised again"


def test_a_months_payroll_is_left_with_its_attendance_recorded(tmp_path):
    product, _, payroll = _night(PAY_DAY, tmp_path / "s.json")
    left = json.loads((tmp_path / "s.json").read_text())
    assert left["payroll"]["month"] == "2025-11"
    assert [b["month"] for b in _sent(product, "/api/payroll/runs")] == ["2025-10"], "November's run was made as well as left"
    assert [b["month"] for m, p, b in product.writes if m == "PUT" and p == "/api/payroll/attendance"][-1] == "2025-11"
    payroll.share = Share()
    payroll.run_month(PAY_DAY)
    assert [b["month"] for b in _sent(product, "/api/payroll/runs")] == ["2025-10", "2025-11"]


def test_nothing_is_left_that_the_same_night_needs():
    share = Share(date(2025, 11, 3))   # the Monday whose week holds 31 October
    assert not share.takes_a_receipt(date(2025, 10, 27), date(2025, 11, 2)), "October's reconciliation is made from this week"
    assert Share(date(2026, 3, 31)).takes_the_payroll(date(2026, 3, 31)) is False, "the year end is prepared from March's payroll"
    nothing = Share()
    assert not (nothing.takes_the_sale(MONDAY, 0, 1) or nothing.takes_a_receipt(date(2025, 11, 3), date(2025, 11, 9)) or nothing.takes_the_payroll(PAY_DAY))


@pytest.mark.parametrize("due, kind", [(date(2025, 11, 11), "gstr1"), (date(2025, 11, 20), "gstr3b")])
def test_a_return_due_today_is_approved_and_left_and_the_next_night_records_it_dated_the_day_it_was_due(tmp_path, due, kind):
    file = tmp_path / "share.json"
    product, *_ = _night(due, file)
    left = json.loads(file.read_text())["gst_return"]
    assert left["kind"] == kind and left["period"] == "102025"
    approved = [b for m, p, b in product.writes if m == "PATCH" and p.startswith(f"/api/gst-workspace/{kind}/")]
    assert [b["status"] for b in approved] == ["validated", "ca_approved"]
    assert _sent(product, f"/api/filing-demo/{kind}/record") == [], "a return left for the screens was recorded as filed as well"
    whole, *_ = _night(due)
    assert [b["filed_date"] for b in _sent(whole, f"/api/filing-demo/{kind}/record")] == [due.isoformat()]


def test_the_browser_robot_is_never_left_the_recording_of_a_filing(tmp_path):
    """Its walk-through stops before the last step, so a return nobody came back for stays approved and open on the calendar."""
    file = tmp_path / "share.json"
    _night(date(2025, 11, 11), file)
    assert set(json.loads(file.read_text())["gst_return"]) == {"kind", "period", "label"}


# ── the two robots work one company, and the second starts only with a share the first left ──────────────────────────────────────────────

REPO = Path(__file__).resolve().parents[3]


def test_the_browser_robot_works_the_same_company_and_no_other():
    rules = (REPO / "apps/web/scripts/robot/rules.mjs").read_text(encoding="utf-8")
    assert re.search(r'export const COMPANY = "([^"]+)";', rules).group(1) == COMPANY_NAME


def test_the_nightly_run_hands_the_share_over_and_starts_the_browser_robot_only_when_there_is_one():
    workflow = "\n".join(line for line in (REPO / ".github/workflows/robot-ca.yml").read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#"))
    robot, screens = workflow.split("\n  robot:\n")[1].split("\n  screens:\n")
    assert '--leave-for-the-screens "${RUNNER_TEMP}/share.json"' in robot
    assert "needs: robot" in screens and "if: needs.robot.outputs.left == 'yes'" in screens, "it starts with no share, or beside the robot whose day it finishes"
    assert "node scripts/browser-robot.mjs" in screens and "--site https://caflow-ai.pages.dev" in screens
    assert re.search(r"timeout-minutes: (\d+)", screens).group(1) == "30", "a browser that hangs is not left running for the owner to pay for"
    # The pictures of a failed night are what a red run is read from.
    assert re.search(r"name: Keep the pictures\n\s+if: always\(\)", screens) and "include-hidden-files: true" in screens
    # No secret is given to the steps that install other people's code.
    before, doing = screens.split("- name: Do the share by clicking")
    assert "secrets." not in before and doing.count("secrets.") == 3


def test_every_scheduled_browser_job_uses_one_playwright():
    pinned = {p.name: re.search(r'(?<!AXE_)PLAYWRIGHT_VERSION: "([\d.]+)"', p.read_text(encoding="utf-8")) for p in (REPO / ".github/workflows").glob("*.yml")}
    versions = {name: m.group(1) for name, m in pinned.items() if m}
    assert len(versions) >= 4 and len(set(versions.values())) == 1, versions
