"""Reading and recording what else the goods cost to get here (INV-05).

This module FETCHES and WRITES; `domain/inventory/landed_cost.py` DECIDES. It
picks no basis, splits nothing and words no refusal.

WHAT IT IS RESPONSIBLE FOR THAT THE DOMAIN MODULE IS NOT

  THE PREVIEW. A CA needs to see what each line will carry BEFORE receiving
  the bill, because after the receipt the journal is posted and migration 251
  makes it immutable. The preview runs the same `apportion_many` the receipt
  runs, over the same goods lines, so what is shown is what will happen.

  THE BILL OF ENTRY CARRY-OVER. Migration 389 posts basic customs duty and
  the social welfare surcharge to an expense account and its own module says
  in terms that they are not apportioned "because the basis for that ... is a
  judgement nothing here holds". Migration 396 is that judgement, so the duty
  now becomes a landed cost on the purchase bill the Bill of Entry names. Since
  migration 969 an item that names its own line of the bill has a row of its own,
  whole, for that line; what names none is one row spread over the bill. Two
  partial unique indexes stop a second of either on an edit.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from core.db_paging import fetch_all
from core.db_provider import privileged_for
from domain.currency.lines_in_rupees import in_rupees
from domain.gst import bill_of_entry as boe_domain
from domain.gst import bill_of_entry_lines as boe_lines
from domain.inventory import landed_cost as landed
from services.inventory_service import freight_measures_of, own_lines_of_charges
from services.document_centres import centre_or_refuse


def _blocked_tax(line: dict) -> int:
    """The line's §17(5)-blocked tax — INV-05a's rule, not a second copy."""
    from services.inventory_service import _blocked_tax_on_line
    return _blocked_tax_on_line(line)


def read_for_bill(db, *, firm_id: str, client_id: str, bill_id: str) -> dict:
    """The charges on this bill, the basis in force, and the split they make."""
    bill_rows = (
        db.table("purchase_bills")
        .select("id, bill_no, our_reference, status, landed_cost_basis, txn_currency, txn_taxable, "
                "taxable_amount_paise, cgst_paise, sgst_paise, igst_paise, cess_paise")
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .eq("id", bill_id).limit(1).execute().data
    ) or []
    if not bill_rows:
        return {"found": False, "charges": [], "gaps": ["That bill is not in this firm."]}
    bill = bill_rows[0]

    client_rows = (
        db.table("clients").select("id, landed_cost_basis")
        .eq("firm_id", firm_id).eq("id", client_id).limit(1).execute().data
    ) or []
    client_basis = client_rows[0].get("landed_cost_basis") if client_rows else None
    basis = landed.basis_for(client_basis, bill.get("landed_cost_basis"))

    charges = fetch_all(
        lambda: db.table("purchase_bill_landed_costs")
        .select("id, description, amount_paise, expense_account_id, source, "
                "bill_of_entry_id, bill_of_entry_line_id, applied_at, notes, cost_centre_id")
        .eq("firm_id", firm_id).eq("bill_id", bill_id),
        key="id", label="landed_cost.charges")

    lines = in_rupees(bill, fetch_all(
        lambda: db.table("purchase_bill_lines")
        .select("id, description, quantity, taxable_amount_paise, "
                "service_catalogue_id, itc_eligible, cgst_paise, sgst_paise, "
                "igst_paise, cess_paise")
        .eq("bill_id", bill_id),
        key="id", label="landed_cost.lines"))
    goods_ids = [l["service_catalogue_id"] for l in lines if l.get("service_catalogue_id")]
    goods: set = set()
    if goods_ids:
        items = fetch_all(
            lambda: db.table("service_catalogue").select("id, kind, name, unit")
            .in_("id", list({str(g) for g in goods_ids})).eq("firm_id", firm_id).eq("client_id", client_id),
            key="id", label="landed_cost.items")
        goods = {str(i["id"]) for i in items if i.get("kind") == "good"}
        names = {str(i["id"]): i.get("name") for i in items}
        measures = freight_measures_of(db, [i for i in items if str(i["id"]) in goods], firm_id=firm_id, client_id=client_id)
    else:
        names, measures = {}, {}

    goods_lines = [
        landed.Line(
            line_id=str(l["id"]),
            service_catalogue_id=str(l.get("service_catalogue_id") or ""),
            cost_paise=int(l.get("taxable_amount_paise") or 0) + _blocked_tax(l),
            quantity=Decimal(str(l.get("quantity") or 0)),
            item=str(names.get(str(l["service_catalogue_id"])) or ""),
            **measures.get(str(l["service_catalogue_id"]), {}),
        )
        for l in lines if str(l.get("service_catalogue_id") or "") in goods
    ]

    # THE PREVIEW IS OVER THE UNAPPLIED CHARGES ONLY — an applied one is
    # already in the ledger and showing it again as "will be added" would
    # invite the CA to expect it twice.
    pending = [c for c in charges if not c.get("applied_at")]
    split = landed.apportion_many(
        goods_lines,
        [(str(c["id"]), int(c.get("amount_paise") or 0)) for c in pending],
        basis=basis, own_line=own_lines_of_charges(db, pending, firm_id=firm_id, client_id=client_id),
    )
    by_line = split.by_line

    out = split.as_dict()
    measure = landed.MEASURES.get(basis)
    out.update({
        "found": True,
        "bill_id": bill_id,
        "bill_no": bill.get("bill_no") or bill.get("our_reference"),
        "bill_status": bill.get("status"),
        "client_basis": client_basis,
        "bill_basis": bill.get("landed_cost_basis"),
        "basis_is_recorded": bool(client_basis or bill.get("landed_cost_basis")),
        "bases": [{"value": b, "label": landed.BASIS_LABELS[b]} for b in landed.BASES],
        "charges": [
            {**c,
             "is_applied": bool(c.get("applied_at")),
             # A charge recorded after the receipt is the one thing a CA has to
             # act on, so it carries the sentence rather than the screen.
             "why_not_in_cost": (landed.RECORDED_AFTER_THE_RECEIPT
                                 if not c.get("applied_at")
                                 and str(bill.get("status")) == "received" else None)}
            for c in charges
        ],
        "lines": [
            {"line_id": l.line_id,
             "item_name": names.get(l.service_catalogue_id) or "",
             "own_cost_paise": l.cost_paise,
             "quantity": str(l.quantity),
             "item_id": l.service_catalogue_id,
             # What one unit weighs or takes up, on the basis in force: shown to be typed or corrected, and sent back as it was typed.
             "measure": None if measure is None or getattr(l, measure[0]) is None else _plain(getattr(l, measure[0])),
             "landed_cost_paise": by_line.get(l.line_id, 0),
             "total_cost_paise": l.cost_paise + by_line.get(l.line_id, 0)}
            for l in goods_lines
        ],
        "measure": None if measure is None else {"name": measure[0], "label": measure[1], "why": landed.WEIGHT_AND_VOLUME_NEED_A_FIGURE},
        "freight_outward_is_not_cost": landed.FREIGHT_OUTWARD_IS_NOT_COST,
    })
    if not out["basis_is_recorded"]:
        out["notes"] = list(out.get("notes") or []) + [landed.UNRECORDED_MEANS]
    return out


def _plain(figure: Decimal) -> str:
    """12.500000 as 12.5, never 1.25E+1."""
    text = f"{figure:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def why_the_receipt_waits(db, *, firm_id: str, client_id: str, bill_id: str) -> Optional[str]:
    """What must be typed before the goods are received, or None. Asked only where charges wait to be shared by weight or by volume: once the receipt is posted its cost cannot
    be opened again, so a charge that could not be shared would stay out of the stock for good."""
    waiting = (privileged_for(db).table("purchase_bill_landed_costs").select("id").eq("firm_id", firm_id).eq("client_id", client_id).eq("bill_id", bill_id)
               .is_("applied_at", "null").limit(1).execute()).data or []
    if not waiting:
        return None
    seen = read_for_bill(privileged_for(db), firm_id=firm_id, client_id=client_id, bill_id=bill_id)
    if not seen.get("measure") or not seen["unapportioned_paise"]:
        return None
    unsaid = [landed.Line(l["line_id"], l["item_id"], 0, Decimal(0), item=l["item_name"]) for l in seen["lines"] if l["measure"] is None]
    return landed.missing_measure_sentence(unsaid, seen["basis"]) if unsaid else None


def keep_measures(db, *, firm_id: str, client_id: str, bill_id: str, name: str, figures: dict, actor_id: Optional[str]) -> dict:
    """Keep what one unit of each of these items weighs or takes up. Only the goods of the bill are taken: the bill is what the person was looking at. A blank takes the figure away."""
    words = {held: said for held, said in landed.MEASURES.values()}.get(name)
    if not words:
        return {"ok": False, "refusal": "A measure is a weight or a volume."}
    of_the_bill = {l["item_id"]: l["item_name"] for l in read_for_bill(db, firm_id=firm_id, client_id=client_id, bill_id=bill_id)["lines"]} if figures else {}
    if any(item not in of_the_bill for item in figures):
        return {"ok": False, "refusal": "One of these items is not among the goods of this bill. Open the bill again."}
    for item, value in figures.items():
        problem = landed.measure_problem(value, words)
        if problem:
            return {"ok": False, "refusal": f"{of_the_bill[item]}: {problem}"}
    if figures:
        now = datetime.now(timezone.utc).isoformat()
        # One figure at a time, each written out: the other one the item holds is not touched.
        if name == "weight_kg":
            privileged_for(db).table("item_freight_measures").upsert([
                {"firm_id": firm_id, "client_id": client_id, "service_catalogue_id": item, "updated_by": actor_id, "updated_at": now, "weight_kg": value or None}
                for item, value in figures.items()], on_conflict="service_catalogue_id").execute()
        else:
            privileged_for(db).table("item_freight_measures").upsert([
                {"firm_id": firm_id, "client_id": client_id, "service_catalogue_id": item, "updated_by": actor_id, "updated_at": now, "volume_cbm": value or None}
                for item, value in figures.items()], on_conflict="service_catalogue_id").execute()
    return {"ok": True, "kept": len(figures)}


def add_charge(db, *, firm_id: str, client_id: str, bill_id: str, description: str,
               amount_paise: int, expense_account_id: Optional[str],
               notes: Optional[str], actor_id: Optional[str], cost_centre_id: Optional[str] = None) -> dict:
    """Record a manual landed cost against a bill. The ledger and the cost centre are the ones the transporter's bill put it on: the receipt takes it out of both."""
    centre = centre_or_refuse(db, firm_id, client_id, cost_centre_id)
    # Written with the privileged client (POST-A-008, the accounting working tables): the route asked the person's accounting permission, the
    # client, and that the bill is that client's. The same holds for every write to this table below.
    inserted = privileged_for(db).table("purchase_bill_landed_costs").insert({
        "firm_id": firm_id,
        "client_id": client_id,
        "bill_id": bill_id,
        "description": description,
        "amount_paise": int(amount_paise),
        "expense_account_id": expense_account_id,
        "source": "manual",
        "bill_of_entry_id": None,
        "notes": notes,
        "cost_centre_id": centre,
        "created_by": actor_id,
    }).execute()
    return (inserted.data or [{}])[0]


def remove_charge(db, *, firm_id: str, client_id: str, charge_id: str,
                  bill_id: Optional[str] = None) -> dict:
    """Delete a charge that has NOT reached a receipt.

    An APPLIED one is refused: its value is in the stock ledger and in a
    posted journal, so deleting the row would leave a cost in the books that
    nothing explains — the same reason the rollback refuses.
    """
    # `bill_id` is the bill the CALLER addressed, and the router has already
    # resolved that bill's own client. Matching on it as well means a charge
    # id guessed from another bill cannot be deleted through this door.
    q = (db.table("purchase_bill_landed_costs")
         .select("id, applied_at, source")
         .eq("firm_id", firm_id).eq("client_id", client_id).eq("id", charge_id))
    if bill_id:
        q = q.eq("bill_id", bill_id)
    rows = q.limit(1).execute().data or []
    if not rows:
        return {"ok": False, "refusal": "That charge is not in this firm."}
    if rows[0].get("applied_at"):
        return {"ok": False, "refusal": (
            "This charge is already in the cost of the stock — its value is in "
            "the stock ledger and in a posted journal, and a posted entry "
            "cannot be rewritten. Reverse the goods receipt if it has to come "
            "back out.")}
    d = privileged_for(db).table("purchase_bill_landed_costs").delete().eq(
        "firm_id", firm_id).eq("client_id", client_id).eq("id", charge_id)
    if bill_id:
        d = d.eq("bill_id", bill_id)
    d.execute()
    return {"ok": True, "removed": True}


def set_basis(db, *, firm_id: str, client_id: str, basis: Optional[str],
              bill_id: Optional[str] = None) -> dict:
    """Record the basis on the client, or override it on one bill.

    `basis` of None CLEARS a bill override (back to the client's). It does not
    clear the client's own — an accounting policy is un-recorded only once.
    """
    if basis is not None:
        refusal = landed.basis_refusal(basis)
        if refusal:
            return {"ok": False, "refusal": refusal}
        basis = basis.strip().lower()
    # What the column held BEFORE is read first and returned as `was` (POST-A-430): the route puts it in the edit log beside the new basis. The client's basis is the
    # accounting policy the cost of every receipt follows (AS 2), so the question later is what it had been. A row that is not this client's is refused in words and
    # nothing is written (the update used to match nothing and report success).
    if bill_id:
        prior = (privileged_for(db).table("purchase_bills").select("landed_cost_basis").eq(
            "firm_id", firm_id).eq("client_id", client_id).eq("id", bill_id).limit(1).execute().data)
        if not prior:
            return {"ok": False, "refusal": "That bill is not on this client's books."}
        privileged_for(db).table("purchase_bills").update({"landed_cost_basis": basis}).eq(
            "firm_id", firm_id).eq("client_id", client_id).eq("id", bill_id).execute()
        return {"ok": True, "scope": "bill", "basis": basis, "was": prior[0].get("landed_cost_basis")}
    if basis is None:
        return {"ok": False, "refusal": (
            "A client's basis is an accounting policy and is not cleared once "
            "recorded — change it to the other basis instead.")}
    prior = (db.table("clients").select("landed_cost_basis").eq("firm_id", firm_id).eq("id", client_id).limit(1).execute().data)
    if not prior:
        return {"ok": False, "refusal": "That client is not on this firm's books."}
    privileged_for(db).table("clients").update({"landed_cost_basis": basis}).eq(
        "firm_id", firm_id).eq("id", client_id).execute()
    return {"ok": True, "scope": "client", "basis": basis, "was": prior[0].get("landed_cost_basis")}


def carry_over_from_bill_of_entry(db, *, firm_id: str, row: dict, actor_id: Optional[str], lines: Optional[list] = None) -> Optional[dict]:
    """Make the Bill of Entry's non-creditable duty a landed cost on the supplier's bill it names.

    Basic customs duty and the social welfare surcharge are recoverable from nobody, so AS-2 paragraph 6 puts them in the cost of the goods.

    AN ITEM THAT NAMES ITS LINE CARRIES ITS OWN DUTY (POST-B-197): one charge an item, which the receipt puts on that line whole. What is left of the
    header's duty is one charge spread over the bill, as all of it was before items were kept.

    NOTHING HAPPENS WITHOUT A LINKED BILL. `bills_of_entry.purchase_bill_id` is nullable because the duty is owed to customs whether or not the supplier's
    invoice has been entered; with no bill there are no lines to put it on, and inventing a link would attach a duty to goods nobody said it was for.

    RESTATED WHOLE, UNTIL THE GOODS ARE RECEIVED. The charges this document put anywhere are taken off and written again, so one that now names another
    bill, or whose items changed, does not leave its old duty behind. Once any of them is in a receipt they are all left as they stand: their value is in a
    posted journal.

    Never raises: a failure here must not fail the Bill of Entry, which is a statutory document and the input-credit side of it is the urgent half.
    """
    bill_id = row.get("purchase_bill_id")
    try:
        if duty_is_in_a_receipt(db, firm_id=firm_id, be_id=row["id"]):
            return None
        withdraw_duty_charges(db, firm_id=firm_id, client_id=row.get("client_id") or "", be_id=row["id"])
        duty = boe_domain.assessment_of(row).non_creditable_duty_paise
        if not bill_id or duty <= 0:
            return None
        # THE BILL MUST BE THIS BILL OF ENTRY'S CLIENT'S (POST-A-338). The routes ask this before they write, but a row that
        # already names another client's bill (written before they did, or by an import) must not take this client's duty into
        # that bill's cost, and the charge below is written under THIS client against THAT bill.
        if not (db.table("purchase_bills").select("id").eq("id", bill_id)
                .eq("firm_id", firm_id).eq("client_id", row.get("client_id")).limit(1).execute().data):
            import logging
            logging.getLogger("caflow.inventory").warning(
                "carry_over_from_bill_of_entry: be=%s names a bill that is not this client's; no landed cost carried", row.get("id"))
            return None
        name = f"Customs duty — Bill of Entry {row.get('be_number') or ''}".strip()
        written, left = [], duty
        for line in lines or []:
            own = min(boe_lines.duty_of(line), left)
            if own > 0 and line.get("purchase_bill_line_id"):
                left -= own
                written.append(_put_duty(db, firm_id, row, own, f"{name}, {line.get('description') or 'item ' + str(line.get('position'))}"[:500], actor_id, line_id=line["id"]))
        if left > 0:
            written.append(_put_duty(db, firm_id, row, left, name, actor_id))
        return {**(written[0] if len(written) == 1 else {"id": None}), "amount_paise": duty, "charges": len(written)}
    except Exception:  # noqa: BLE001 — never fail the Bill of Entry
        import logging
        logging.getLogger("caflow.inventory").warning(
            "carry_over_from_bill_of_entry failed for be=%s", row.get("id"),
            exc_info=True)
        return None


def _put_duty(db, firm_id: str, row: dict, amount_paise: int, description: str, actor_id: Optional[str], *, line_id: Optional[str] = None) -> dict:
    inserted = privileged_for(db).table("purchase_bill_landed_costs").insert({
        "firm_id": firm_id,
        "client_id": row.get("client_id"),
        "bill_id": row.get("purchase_bill_id"),
        "description": description,
        "amount_paise": amount_paise,
        "expense_account_id": row.get("duty_expense_account_id"),
        "source": "bill_of_entry",
        "bill_of_entry_id": row["id"],
        "bill_of_entry_line_id": line_id,
        "notes": None,
        "created_by": actor_id,
    }).execute()
    return (inserted.data or [{}])[0]


def duty_is_in_a_receipt(db, *, firm_id: str, be_id: str) -> bool:
    """True once any of this document's duty was taken into the cost of goods received. Its items and its duty are settled from then."""
    rows = fetch_all(lambda: db.table("purchase_bill_landed_costs").select("id, applied_at").eq("firm_id", firm_id).eq("bill_of_entry_id", be_id),
                     key="id", label="landed_cost.of_a_bill_of_entry")
    return any(r.get("applied_at") for r in rows)


def withdraw_duty_charges(db, *, firm_id: str, client_id: str, be_id: str) -> None:
    """Take this document's duty off every bill it is waiting on. One already in a receipt is never taken off."""
    privileged_for(db).table("purchase_bill_landed_costs").delete().eq("firm_id", firm_id).eq("client_id", client_id).eq(
        "bill_of_entry_id", be_id).is_("applied_at", "null").execute()


def unapplied_across_client(db, *, firm_id: str, client_id: str) -> list:
    """Charges recorded against a bill that has already been received.

    These are the ones AS-2 paragraph 6 says belong in the cost and which are
    NOT in it, because the receipt's journal was posted before they were
    recorded. Surfaced so they are a list somebody works through rather than a
    silence.
    """
    charges = fetch_all(
        lambda: db.table("purchase_bill_landed_costs")
        .select("id, bill_id, description, amount_paise, applied_at")
        .eq("firm_id", firm_id).eq("client_id", client_id)
        .is_("applied_at", "null"),
        key="id", label="landed_cost.unapplied")
    if not charges:
        return []
    bill_ids = sorted({str(c["bill_id"]) for c in charges})
    bills = fetch_all(
        lambda: db.table("purchase_bills").select("id, bill_no, our_reference, status")
        .eq("firm_id", firm_id).in_("id", bill_ids),
        key="id", label="landed_cost.unapplied_bills")
    by_id = {str(b["id"]): b for b in bills}
    out = []
    for c in charges:
        bill = by_id.get(str(c["bill_id"])) or {}
        if str(bill.get("status")) != "received":
            continue          # still ahead of the receipt — it will be included
        out.append({
            **c,
            "bill_no": bill.get("bill_no") or bill.get("our_reference"),
            "why": landed.RECORDED_AFTER_THE_RECEIPT,
        })
    return out
