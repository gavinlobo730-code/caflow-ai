"""The robot's fixed assets: the machine and the laptop the company bought, and each month's depreciation (POST-A-648, stage 4).

AS A CA ENTERS THEM. Each asset is a catalogue item of kind capital good (migration 816, POST-A-662: goods for GST, never
stocked). The supplier's tax invoice is entered as a purchase bill, received, and then capitalised from that bill
(the asset door's "from_bill": the cost moves out of purchases into the asset, and the payable and the tax credit stay
where the bill put them). So the credit reaches GSTR-3B through the bill like any other, and the supplier is paid through
the bank statement like any other: the bill is one of the books' bills, and the books pay it on its credit days.

THE PRODUCT'S OWN SCHEDULE II. The robot names each asset's category and lets the product take its useful life from
Schedule II Part C and derive the charge, straight line, with a residual value of five per cent (Part A paragraph 3(i)). At
each month's last working day it asks the product to post every month not yet posted, up to that month, for every asset
(the depreciation run, which starts at each asset's earliest unposted month and so cannot leave a gap).

LOOKS BEFORE IT WRITES. The register is read once a night; an asset already capitalised is not bought again, and a bill
already entered is not entered again.

THE INCOME-TAX BLOCK is left unset here: which block of section 32 an asset is in, and that block's rate, is the income-tax
stage's, and the section 32 working names an asset with no block meanwhile rather than guessing one.
"""
from __future__ import annotations

from datetime import date

from scripts.robot_ca import company as co
from scripts.robot_ca.api import id_of, rows
from scripts.robot_ca.books import safe_key
from scripts.robot_ca.payroll import last_working_day


def bill_number(asset: co.Asset) -> str:
    """The supplier's own invoice number for the asset, as printed on its tax invoice."""
    initials = "".join(w[0] for w in co.supplier(asset.supplier).name.split()[1:3]).upper()
    return f"{initials}/CAP/{asset.bought_on:%y%m%d}"


class Assets:
    """Stage 4's assets. `setup(client_id)` once a night, after the books' setup; then `day(d)` after the books' day."""

    def __init__(self, api, books, say=print):
        self.api, self.books, self.say = api, books, say
        self.client = ""
        self.register: dict[str, dict] = {}
        self.items: dict[str, str] = {}
        self.done = {"assets": 0, "depreciation_runs": 0}

    def setup(self, client_id: str) -> None:
        self.client = client_id
        self._catalogue(client_id)
        self.api.doing = "reading the fixed asset register"
        self.register = {str(a.get("asset_name")): a for a in rows(self.api.get("/api/fixed-assets", {
            "client_id": client_id, "include_disposed": "true"}), "assets")}

    def _catalogue(self, client_id: str) -> None:
        """Each asset is a catalogue item of kind capital good (migration 816): goods for GST, never stocked."""
        self.api.doing = "setting up the company's capital goods in its catalogue"
        have = {r.get("name"): str(r["id"]) for r in rows(self.api.get("/api/service-catalogue/", {
            "client_id": client_id, "limit": 500}), "services", "items")}
        for asset in co.ASSETS:
            if asset.name not in have:
                have[asset.name] = id_of(self.api.post("/api/service-catalogue/", {
                    "client_id": client_id, "name": asset.name, "kind": "capital_good", "hsn_sac": asset.hsn, "unit": "NOS",
                    "gst_rate_bps": int(co.GST_RATE_PERCENT * 100), "purchase_price_paise": asset.cost_paise,
                    "category": "Capital goods"}))
            self.items[asset.key] = have[asset.name]

    def day(self, d: date) -> None:
        for asset in co.ASSETS:
            # On its day, or the first day of a night that starts after it (a stopped night catches up, dated on its day).
            if asset.bought_on <= d and asset.name not in self.register:
                self.buy(asset)
        if d == last_working_day(d.year, d.month) and any(a.bought_on <= d for a in co.ASSETS):
            self.depreciate(d)

    def buy(self, asset: co.Asset) -> None:
        number = bill_number(asset)
        vendor_id = self.books.ids.suppliers[asset.supplier]
        bill = next((b for b in self.books.bills if b.get("bill_no") == number and str(b.get("vendor_id")) == vendor_id), None)
        if bill is None:
            self.api.doing = f"entering the {asset.name}'s tax invoice {number}"
            bill = self.api.post("/api/purchase-bills/", {
                "client_id": self.client, "vendor_id": vendor_id, "bill_no": number, "bill_date": asset.bought_on.isoformat(),
                "lines": [{"service_catalogue_id": self.items[asset.key], "description": asset.name, "hsn_sac": asset.hsn,
                           "quantity": 1, "unit": "NOS",
                           "rate_paise": asset.cost_paise, "gst_rate_percent": co.GST_RATE_PERCENT}],
                "notes": co.MARKER,
            }, key=safe_key("asset-bill", vendor_id, number))
            self.books.bills.append(bill)
        if bill.get("status") in (None, "draft"):
            self.api.doing = f"receiving the {asset.name}"
            self.api.post(f"/api/purchase-bills/{bill['id']}/receive", {})
            bill["status"] = "received"
        half = int(bill.get("cgst_paise") or asset.cost_paise * co.GST_RATE_PERCENT // 200)
        self.api.doing = f"capitalising the {asset.name} from its bill"
        made = self.api.post("/api/fixed-assets", {
            "client_id": self.client, "asset_name": asset.name, "asset_category": asset.category,
            "purchase_date": asset.bought_on.isoformat(), "purchase_cost_paise": asset.cost_paise,
            "salvage_value_paise": asset.cost_paise * co.RESIDUAL_PERCENT // 100, "depreciation_method": "SL",
            "location": asset.location, "custodian": asset.custodian, "put_to_use_date": asset.bought_on.isoformat(),
            "acquisition_mode": "from_bill", "vendor_id": vendor_id, "purchase_bill_id": str(bill["id"]),
            "cgst_paise": half, "sgst_paise": half, "itc_eligible": True, "rule_43_use": "exclusively_taxable",
            "notes": co.MARKER,
        })
        self.register[asset.name] = made if isinstance(made, dict) else {"id": id_of(made)}
        self.done["assets"] += 1

    def depreciate(self, d: date) -> None:
        month = f"{d:%Y-%m}"
        self.api.doing = f"posting depreciation up to {month}"
        self.api.post("/api/fixed-assets/run-depreciation", {
            "client_id": self.client, "from_period": f"{co.START:%Y-%m}", "to_period": month})
        self.done["depreciation_runs"] += 1

    # The books' bank statement pays the bills, so the assets add no line of their own and settle none.
    def lines(self, until: date) -> list:
        return []

    def settle(self, line: dict, words: str) -> bool:
        return False

