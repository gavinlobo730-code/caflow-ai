"""Which accounts are on the platform list, and which of them belong to a firm: the facts the platform's gate and its permanent deletes both rest on."""
from __future__ import annotations


# The tables whose rows make a sign-in account somebody inside a firm: a member of staff, a client's portal contact,
# an employee with portal access. A platform account is none of them.
PRINCIPAL_TABLES = ("users", "client_portal_users", "payroll_employees")

#: The `platform_audit` row that says the firm-less rule has turned on. Once written it is never undone by this code, so
#: the rule cannot switch itself off if the dedicated account later gains a firm row (by running the new-practice wizard
#: or accepting an invitation, found by the independent review of 27-11-2026): that account is then refused too, which
#: is loud, instead of the old firm-member accounts quietly being let back in.
FIRMLESS_RULE_ON = "platform_firmless_rule_on"


def _tables_holding(auth_user_id: str) -> tuple[str, ...]:
    """Which PRINCIPAL_TABLES hold a row for this account. Each table is named outright, not looped over, so the
    firm-scope guard reads each query (a table named by a variable is one of its blind spots). The privileged client is
    taken here, at the queries, because the payroll-table guard (POST-A-339) never counts a parameter as privileged."""
    from core.supabase_client import get_service_supabase
    db = get_service_supabase()
    staff = db.table("users").select("auth_user_id").eq("auth_user_id", auth_user_id).limit(1).execute().data
    portal = (db.table("client_portal_users").select("auth_user_id")
              .eq("auth_user_id", auth_user_id).limit(1).execute().data)
    employee = (db.table("payroll_employees").select("auth_user_id")
                .eq("auth_user_id", auth_user_id).limit(1).execute().data)
    found = {"users": staff, "client_portal_users": portal, "payroll_employees": employee}
    return tuple(t for t in PRINCIPAL_TABLES if found[t])


def _firmless_rule_is_on(db) -> bool:
    return bool(db.table("platform_audit").select("id").eq("action", FIRMLESS_RULE_ON).limit(1).execute().data)


def _listed(db) -> list[str]:
    return [str(r["auth_user_id"]) for r in (db.table("platform_admins").select("auth_user_id").execute().data or [])
            if r.get("auth_user_id")]


def administrators_who_can_act(db) -> int:
    """How many accounts on the platform list the gate below would let in. Once a firm-less account has been listed, one that belongs to a
    firm is refused, so counting it would ask for a second administrator who does not exist. Raises on a failed read."""
    listed = _listed(db)
    if not _firmless_rule_is_on(db):
        return len(listed)
    return sum(1 for uid in listed if not _tables_holding(uid))
