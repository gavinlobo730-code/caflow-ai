"""The robot's GST work: each month's GSTR-1 and GSTR-3B on their due dates, walked through and recorded (POST-A-648, stage 2).

BY THE PRODUCT'S OWN CALENDAR. The robot does not work out a due date. At the start of a night it asks the product to generate
the company's compliance calendar for each financial year it has traded in (the same generation the daily sweep runs, which
writes only deadlines) and reads the open GST deadlines back. On each day it files every GSTR-1 and GSTR-3B whose deadline is
that day, or earlier and still open (a night that stopped is caught up), dated on its due date.

THE CA'S STEPS, the ones the GST workspace offers: build the return from the books, save it exactly as built (a GSTR-3B whose
saved figures differ from the books is refused approval), mark it validated and approved, walk it through the portal's sequence
(the filing walk-through's preview), and record it as filed at the end of the walk-through (POST-A-649), which writes through
the workspace's own status door with the SIM-NOT-FILED reference as its ARN: the month locks and the deadline closes. Nothing
is sent to the GST portal. A return the engine reports as invalid stops the night with the engine's own words: that is a finding.

LOOKS BEFORE IT WRITES. The saved returns are read once a night; a month already recorded is skipped, and one saved but not
recorded is taken up from where it stopped.

THE ANNUAL RETURN, GSTR-9, the same way on its own due date (31 December after the year, from the calendar): the CA's steps on the
GSTR-9 tab, which are to save the year's working as the draft (the server builds it from the year's own furnished returns, and
refuses while any month is not), mark it validated and approved, walk it through the portal's steps and record it as filed. A year
whose returns are not all furnished stops the night with the product's own sentence: a CA would stop there too.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from domain.practice.compliance_overdue import is_settled
from scripts.robot_ca.api import id_of, rows
from scripts.robot_ca.company import START
from scripts.robot_ca.share import Share

KINDS = {
    "GSTR1": ("gstr1", "/api/gst/gstr1/from-books", "/api/gst-workspace/gstr1"),
    "GSTR3B": ("gstr3b", "/api/gst/gstr3b/from-books", "/api/gst-workspace/gstr3b"),
}


def _day(value) -> Optional[date]:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def financial_years(until: date) -> list[str]:
    """Every financial year from the company's first to the one `until` falls in, as the product labels them."""
    first = START.year if START.month >= 4 else START.year - 1
    last = until.year if until.month >= 4 else until.year - 1
    return [f"{y}-{(y + 1) % 100:02d}" for y in range(first, last + 1)]


def period_key(period_start: date) -> str:
    """The product's GST period for a month: MMYYYY."""
    return f"{period_start.month:02d}{period_start.year}"


class Gst:
    """Stage 2. `setup(client_id, until)` once a night, then `day(d)` for each day, after the day's books."""

    def __init__(self, api, say=print):
        self.api, self.say = api, say
        self.client = ""
        self.deadlines: list[dict] = []
        self.annual: list[dict] = []
        self.saved: dict[tuple[str, str], dict] = {}
        #: What the browser robot walks through on the screen first (share.py): nothing, unless the night says so.
        self.share = Share()
        self.done = {"gstr1": 0, "gstr3b": 0, "gstr9": 0}

    def setup(self, client_id: str, until: date) -> None:
        self.client = client_id
        for fy in financial_years(until):
            self.api.doing = f"generating the GST deadlines for {fy}"
            self.api.post("/api/compliance/obligations/generate", {"client_id": client_id, "financial_year": fy})
        self.api.doing = "reading the GST deadlines"
        gst_deadlines = rows(self.api.get("/api/compliance/obligations", {"client_id": client_id, "compliance_type": "GST"}),
                             "obligations")
        self.deadlines = [o for o in gst_deadlines if o.get("obligation_type") in KINDS and not is_settled(o.get("status"))]
        self.annual = [o for o in gst_deadlines if o.get("obligation_type") == "GSTR9" and not is_settled(o.get("status"))]
        self.api.doing = "reading the saved GST returns"
        workspace = self.api.get("/api/gst-workspace/", {"client_id": client_id}) or {}
        for kind, key in (("gstr1", "gstr1_returns"), ("gstr3b", "gstr3b_returns")):
            for r in rows(workspace, key):
                if (r.get("return_type") or kind) == kind:
                    self.saved[(kind, str(r.get("period")))] = r

    def day(self, d: date) -> None:
        for o in sorted(self.deadlines, key=lambda o: (str(o.get("due_date")), str(o.get("obligation_type")))):
            due, start = _day(o.get("due_date")), _day(o.get("period_start"))
            if due is None or start is None or due > d or is_settled(o.get("status")):
                continue
            kind = KINDS[o["obligation_type"]][0]
            if self.file(kind, period_key(start), due, leave_it=self.share.takes_the_filing(d, due)):
                o["status"] = "Filed"
        for o in sorted(self.annual, key=lambda o: str(o.get("due_date"))):
            due, start = _day(o.get("due_date")), _day(o.get("period_start"))
            if due is None or start is None or due > d or is_settled(o.get("status")):
                continue
            self.file_annual(f"{start.year}-{(start.year + 1) % 100:02d}", due)
            o["status"] = "Filed"

    def file_annual(self, fy: str, filed_on: date) -> None:
        """The year's GSTR-9, by the GSTR-9 tab's steps: the draft saved from the year's working, validated, approved, walked
        through and recorded. A year already recorded is skipped; one saved and approved is taken up from where it stopped."""
        label = f"GSTR-9 for {fy}"
        self.api.doing = f"reading the saved {label}"
        draft = self.api.get("/api/gst-workspace/gstr9", {"client_id": self.client, "financial_year": fy}) or {}
        if draft.get("status") == "submitted":
            return
        if draft.get("status") != "ca_approved":
            self.api.doing = f"saving the {label} from the year's working"
            draft = self.api.post("/api/gst-workspace/gstr9/save-working", {"client_id": self.client, "financial_year": fy}) or {}
            return_id = id_of(draft)
            for status in ("validated", "ca_approved"):
                self.api.doing = f"marking the {label} {status.replace('_', ' ')}"
                self.api.patch(f"/api/gst-workspace/gstr1/{return_id}/status", {"status": status, "ca_approved": True})
        return_id = str(draft.get("id") or id_of(draft))
        ref = {"client_id": self.client, "ref": {"return_id": return_id}}
        self.api.doing = f"walking the {label} through the portal's steps"
        self.api.post("/api/filing-demo/gstr9/preview", ref)
        self.api.doing = f"recording the {label} as filed (a simulation) on {filed_on}"
        self.api.post("/api/filing-demo/gstr9/record", {**ref, "filed_date": filed_on.isoformat()})
        self.done["gstr9"] += 1

    def file(self, kind: str, key: str, filed_on: date, *, leave_it: bool = False) -> bool:
        """True when the return is recorded as filed, now or already; False when it was approved and left for the browser robot."""
        _, compute, save = KINDS[kind.upper()]
        saved = self.saved.get((kind, key))
        if saved and saved.get("status") == "submitted":
            return True
        label = f"{kind.upper()} for {key[:2]}/{key[2:]}"
        if not saved or saved.get("status") not in ("ca_approved",):
            saved = self._build_and_approve(kind, key, compute, save, filed_on, label)
        return_id = str(saved["id"])
        if leave_it:
            self.share.leave("gst_return", kind=kind, period=key, label=label)
            self.say(f"{filed_on}: the {label} is approved and left for the browser robot to walk through")
            return False
        ref = {"client_id": self.client, "ref": {"return_id": return_id}}
        self.api.doing = f"walking the {label} through the portal's steps"
        self.api.post(f"/api/filing-demo/{kind}/preview", ref)
        self.api.doing = f"recording the {label} as filed (a simulation) on {filed_on}"
        self.api.post(f"/api/filing-demo/{kind}/record", {**ref, "filed_date": filed_on.isoformat()})
        saved["status"] = "submitted"
        self.done[kind] += 1
        return True

    def _build_and_approve(self, kind: str, key: str, compute: str, save: str, filed_on: date, label: str) -> dict:
        self.api.doing = f"building the {label} from the books"
        body = {"client_id": self.client, "period": key}
        if kind == "gstr3b":
            body["filed_on"] = filed_on.isoformat()
            # A GSTR-3B has no cash figure until what the portal's credit ledger held is recorded (POST-A-998). The robot's company is made up and
            # so is its portal: a CA would read the figure there, and the robot says it was empty where no earlier return carries one forward.
            opening = self.api.get("/api/gst-workspace/credit-ledger/opening", {"client_id": self.client, "period": key}) or {}
            if not (opening.get("opening") or {}).get("known"):
                self.api.put("/api/gst-workspace/credit-ledger/opening", {
                    "client_id": self.client, "period": key, "igst_paise": 0, "cgst_paise": 0, "sgst_paise": 0, "cess_paise": 0,
                    "note": "Robot company: nothing in the ledger"})
        comp = self.api.post(compute, body) or {}
        if comp.get("validation_errors"):
            raise SystemExit(f"robot: the {label} built from the books is invalid, and a CA would stop here: "
                             f"{str(comp['validation_errors'])[:300]}")
        self.api.doing = f"saving the {label}"
        if kind == "gstr1":
            saved = self.api.post(save, {
                "client_id": self.client, "period": comp["period"], "gstin": comp["gstin"],
                "payload_json": comp["payload"], "summary_json": comp["summary"],
                "total_taxable_paise": comp["taxable_total_paise"], "total_igst_paise": comp["total_igst_paise"],
                "total_cgst_paise": comp["total_cgst_paise"], "total_sgst_paise": comp["total_sgst_paise"],
                "total_cess_paise": comp["total_cess_paise"]})
        else:
            saved = self.api.post(save, {
                "client_id": self.client, "period": comp["period"], "gstin": comp["gstin"],
                "payload_json": comp["payload"], "summary_json": comp["working"],
                "tax_liability_paise": comp["tax_liability_paise"], "itc_claimed_paise": comp["itc_claimed_paise"],
                "net_tax_paise": comp["net_tax_paise"], "rcm_cash_paise": comp["rcm_cash_paise"],
                "cash_payable_paise": comp["cash_payable_paise"], "credit_ledger": comp["credit_ledger"]})
        return_id = id_of(saved)
        for status in ("validated", "ca_approved"):
            self.api.doing = f"marking the {label} {status.replace('_', ' ')}"
            self.api.patch(f"/api/gst-workspace/{kind}/{return_id}/status", {"status": status, "ca_approved": True})
        row = {"id": return_id, "status": "ca_approved", "period": key}
        self.saved[(kind, key)] = row
        return row
