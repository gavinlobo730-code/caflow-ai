"""What else the goods on a bill cost to get here: the charges, the basis they are split on, and each item's measures."""

from fastapi import HTTPException
from core.authz import assert_client_access
from services.audit_service import log_event
from models.purchase_bill_requests import ItemMeasuresIn, LandedCostBasisIn, LandedCostIn
from services.purchase_bills import bill_scope


def put_item_measures(*, bill_id: str, data: ItemMeasuresIn, current_user: dict):
    """Keep each item's weight or volume. It stays on the item, so the next bill has it already."""
    assert_client_access(current_user, data.client_id)
    bill_scope._assert_body_client_is_the_bills(bill_scope._assert_bill_scope(current_user, bill_id), data.client_id, bill_id)
    from core.supabase_client import get_supabase
    from services import landed_cost_service as svc
    firm_id = current_user.get("firm_id") or ""
    result = svc.keep_measures(get_supabase(), firm_id=firm_id, client_id=data.client_id, bill_id=bill_id, name=data.name, figures=data.figures, actor_id=current_user.get("id"))
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("refusal"))
    log_event(firm_id, "item_freight_measure", bill_id, "update", actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
              new_data={"measure": data.name, "figures": data.figures, "bill_id": bill_id})
    return result


def get_landed_costs(*, bill_id: str, client_id: str, current_user: dict):
    """The charges on this bill, the basis in force, and the split they make.

    The split is a PREVIEW over the charges not yet in a receipt, run through
    the same function the receipt runs — so what a CA is shown before receiving
    is what gets posted.
    """
    # The BILL's own client, resolved rather than taken from the request — a
    # client_id the caller may reach says nothing about a bill_id they may not.
    bill_scope._assert_bill_scope(current_user, bill_id)
    assert_client_access(current_user, client_id)
    from core.supabase_client import get_supabase
    from services import landed_cost_service as svc
    return svc.read_for_bill(
        get_supabase(), firm_id=current_user.get("firm_id") or "",
        client_id=client_id, bill_id=bill_id)


def add_landed_cost(*, bill_id: str, data: LandedCostIn, current_user: dict):
    """Record a charge against a bill.

    ACCEPTED EVEN AFTER THE BILL IS RECEIVED, and that is deliberate: the
    charge is a fact, refusing the entry would send it somewhere worse, and
    `applied_at` staying NULL is what lets the register report that it is not
    in the cost rather than leaving it out of a figure that reads as complete.
    """
    bill_client = bill_scope._assert_bill_scope(current_user, bill_id)
    assert_client_access(current_user, data.client_id)
    bill_scope._assert_body_client_is_the_bills(bill_client, data.client_id, bill_id)
    from core.supabase_client import get_supabase
    from services import landed_cost_service as svc
    firm_id = current_user.get("firm_id") or ""
    row = svc.add_charge(
        get_supabase(), firm_id=firm_id, client_id=data.client_id, bill_id=bill_id,
        description=data.description, amount_paise=data.amount_paise,
        expense_account_id=data.expense_account_id, notes=data.notes,
        actor_id=current_user.get("id"), cost_centre_id=data.cost_centre_id,
    )
    log_event(firm_id, "purchase_bill_landed_cost", str(row.get("id") or bill_id),
              "create", actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"), new_data=row)
    return row


def delete_landed_cost(*, bill_id: str, charge_id: str, client_id: str, current_user: dict):
    """Remove a charge that has not reached a receipt. An applied one is refused."""
    bill_client = bill_scope._assert_bill_scope(current_user, bill_id)
    assert_client_access(current_user, client_id)
    # The charge is removed with the privileged client under the client named here (POST-A-008), so that client must be the bill's own,
    # as the door that records a charge has asked since POST-A-338.
    bill_scope._assert_body_client_is_the_bills(bill_client, client_id, bill_id)
    from core.supabase_client import get_supabase
    from services import landed_cost_service as svc
    firm_id = current_user.get("firm_id") or ""
    result = svc.remove_charge(get_supabase(), firm_id=firm_id, client_id=client_id,
                               charge_id=charge_id, bill_id=bill_id)
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("refusal"))
    log_event(firm_id, "purchase_bill_landed_cost", charge_id, "delete",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"),
              old_data={"bill_id": bill_id})
    return result


def put_landed_cost_basis(*, data: LandedCostBasisIn, current_user: dict):
    """Record the client's basis, or override it for one consignment."""
    assert_client_access(current_user, data.client_id)
    if data.bill_id:
        # A bill-level override is addressed by the bill's id: the bill must be the body's client's (POST-A-338).
        bill_scope._assert_body_client_is_the_bills(bill_scope._assert_bill_scope(current_user, data.bill_id), data.client_id, data.bill_id)
    from core.supabase_client import get_supabase
    from services import landed_cost_service as svc
    firm_id = current_user.get("firm_id") or ""
    result = svc.set_basis(
        get_supabase(), firm_id=firm_id, client_id=data.client_id,
        basis=data.basis, bill_id=data.bill_id)
    if not result.get("ok"):
        raise HTTPException(status_code=422, detail=result.get("refusal"))
    # The edit log says what the basis was as well as what it is now (POST-A-430).
    was = result.pop("was", None)
    log_event(firm_id, "purchase_bill_landed_cost",
              data.bill_id or data.client_id, "update",
              actor_id=current_user.get("auth_user_id"),
              actor_email=current_user.get("email"),
              old_data={"basis": was, "bill_id": data.bill_id},
              new_data={"basis": data.basis, "bill_id": data.bill_id})
    return result
