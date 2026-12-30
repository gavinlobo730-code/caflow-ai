"""
Module 9.0 / M2 — Central Authorization Engine.

Single source of truth for "can this user act on this resource (optionally scoped
to a client)?". Composes, in order:

    tenant (firm) → RBAC role (core.permissions) → client assignment scope

Design notes
------------
* Deny by default — unknown role / unknown resource-action / unassigned client
  all resolve to "no".
* Role-aware: delegates the role↔action matrix to core.permissions.can().
* Assignment-aware: a Partner is firm-wide; Manager/Executive/Reviewer/Client are
  restricted to clients in user_client_assignments. Returns 404 (not 403) on an
  unauthorized client so existence is not disclosed.
* Visibility-layer compatible: can_access_client / effective_client_ids are the
  seam a future data-classification tier plugs into.

ENFORCEMENT NOTE. The backend uses the Supabase SERVICE_ROLE key (bypasses RLS),
so these application-layer checks are the effective control. In mock/dev mode
(no SUPABASE_URL) there is no assignments table, so assignment checks are
permissive — real enforcement runs against the live DB; the enforcement *logic*
is unit-tested with explicit assignment fixtures (see tests/test_authz_engine.py).
"""
import os
from typing import Callable, Optional

from fastapi import HTTPException

from core.permissions import Role, _to_role
from core import db_provider
from core.ist_clock import ist_today
from domain.identity.assignment_term import live_rows

_USE_MOCK = not os.environ.get("SUPABASE_URL")

# Firm-wide roles see every client in their firm; everyone else is assignment-scoped.
# M3 decision — Manager scope = assigned-book (Option B): only the Partner/Owner is
# firm-wide. Managers (like Executives/Reviewers) see only the clients explicitly
# assigned to them, so one manager cannot see another manager's book — the core
# internal-confidentiality goal of Module 9. Flip this set to re-include MANAGER if
# a firm-wide manager model is ever desired.
_FIRMWIDE_ROLES = {Role.PARTNER}


_db = db_provider.service_db


def _role(user: dict) -> Optional[Role]:
    try:
        return _to_role(str(user.get("role", "")))
    except ValueError:
        # An unknown role is no role: None is in no set of firm-wide roles, so the caller is assignment-scoped (the narrower answer).
        return None


def is_firmwide(user: dict) -> bool:
    """True for roles that may see every client in the firm."""
    return _role(user) in _FIRMWIDE_ROLES


def firmwide_roles_label() -> str:
    """The firm-wide roles, named, for a refusal message a human has to read.

    Derived from `_FIRMWIDE_ROLES` rather than written out, because it had
    already drifted: two routers told a refused caller the endpoint was open to
    "Partners and Managers" when the M3 decision above left only the Partner
    firm-wide. A Manager was reading a 403 saying they should have got in.
    """
    names = sorted(role.value + "s" for role in _FIRMWIDE_ROLES)
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]


def assert_firmwide_job(user: dict, what: str) -> None:
    """Refuse a firm-WIDE job to a caller who is not firm-wide.

    403, not the 404 used for a row: nothing is being hidden, and there is no id to hide. These run across every client in the
    firm (escalations, recurring generation, the whole daily batch, the bank's trusted-rule sweep, the recurring journals) and
    there is no honest partial version, so running a subset and calling it "the firm's daily jobs" would be worse than refusing.
    A role grid that gives a non-Partner the permission to trigger one does not make them firm-wide: the jobs run privileged."""
    if not is_firmwide(user):
        raise HTTPException(
            status_code=403,
            detail=f"{what} runs across every client in the firm and is limited to {firmwide_roles_label()}.")


def assigned_client_ids(user: dict) -> set[str]:
    """The set of client ids explicitly assigned to this user.

    Empty when the user has no internal id resolved or in mock mode (callers
    should use effective_client_ids/can_access_client which apply the dev
    permissive rule)."""
    uid = user.get("id")
    firm_id = user.get("firm_id")
    if _USE_MOCK or not uid or not firm_id:
        # A member who cannot be placed in a firm has no assignment to vouch for. Every signed-in member carries a firm; an
        # unfiltered read here would count a row another firm wrote, so the absence of the firm is an empty set and never
        # "no filter" (migration 530).
        return set()
    # Only a row WRITTEN IN THE MEMBER'S OWN FIRM counts (migration 530): `users.id` is a global key and this read bypasses
    # row security, so a row a Partner of another firm planted for this member must not grant a client of this one.
    # G1 (POST-A-433): the firm's own practice is the Partner's alone, and an assignment row does not change that. A signed-in
    # session cannot assign the practice to anybody (migration 537) and the assignments route refuses it, so a row naming it can
    # only have been written by the service role; this is where a non-Partner (the only caller that reaches this set) is
    # refused it anyway. Every check that asks the assignment (`can_access_client`, `effective_client_ids`, and through them
    # the routes that resolve a row by its own id and are outside the router guard) inherits it, in the guard's own 404.
    # The client's own `is_internal` is read IN THE SAME STATEMENT (the assignment's foreign key to `clients`), so the rule
    # costs no extra round trip: this set is asked once per row by the bulk imports and the knowledge search.
    # An assignment past its last day grants nothing (POST-B-043, migration 1000), by the rule the database's own functions ask.
    res = (
        _db().table("user_client_assignments")
        .select("client_id, ends_on, clients(is_internal)")
        .eq("user_id", uid)
        .eq("firm_id", firm_id)
        .execute()
    )
    return {str(r["client_id"]) for r in live_rows(res.data or [], ist_today()) if r.get("client_id") and not _names_the_practice(r)}


def _names_the_practice(row: dict) -> bool:
    """Whether an assignment row's embedded client is the firm's own practice (`clients.is_internal`, migration 073). A row
    read without the embed (a stand-in that predates it) is an ordinary client: the embed is what says otherwise."""
    client = row.get("clients")
    return isinstance(client, dict) and client.get("is_internal") is True


def is_client_assigned(user_id: Optional[str], client_id: Optional[str], firm_id: Optional[str]) -> bool:
    """Low-level check: is this (internal) user id assigned to this client?
    Canonical assignment primitive — other modules (e.g. knowledge_service)
    delegate here rather than re-implementing the query. Mock/dev permissive.

    `firm_id` is the member's firm and has no default: a row written in another firm does not count (migration 530), and a
    caller that cannot name the firm is told no, never answered from every firm."""
    if not user_id or not client_id or not firm_id:
        return False
    if _USE_MOCK:
        return True
    res = (
        _db().table("user_client_assignments")
        .select("id, ends_on, clients(is_internal)")
        .eq("user_id", user_id)
        .eq("client_id", client_id)
        .eq("firm_id", firm_id)
        .limit(1)
        .execute()
    )
    # G1, as in `assigned_client_ids` and read in the same statement: an assignment to the practice assigns nothing (POST-A-433).
    return any(not _names_the_practice(r) for r in live_rows(res.data or [], ist_today()))


def member_reaches_client(member: dict, client_id: Optional[str], firm_id: Optional[str]) -> bool:
    """Whether a member of the firm whom somebody else NAMES (an assignee, a preparer, a reviewer, a recipient) can open the
    client, by the same rule the member's own requests are judged by: a firm-wide role sees every client, anyone else the
    clients assigned to them (POST-A-451). `member` is a `users` row with at least its `id` and `role`.

    Asked where work or a notice about a client is handed to a person: a member who cannot open the client cannot do the
    work, and a notice naming the client tells them about a client their own assignments keep from them. The client is
    the caller's to vouch for (it belongs to the firm, and the caller reached it); this asks only about the person named.
    Mock/dev permissive through `is_client_assigned`."""
    if not client_id:
        return True
    if is_firmwide(member):
        return True
    return is_client_assigned(member.get("id"), str(client_id), firm_id)


def effective_client_ids(user: dict) -> Optional[set[str]]:
    """Client ids the user may access.

    Returns None to mean "ALL clients in the firm" (firm-wide roles, or mock/dev
    where enforcement is permissive). Otherwise a concrete set of assigned ids.
    Callers filter firm-scoped result sets against this (None ⇒ no extra filter).
    """
    if is_firmwide(user):
        return None
    if _USE_MOCK:
        return None  # dev/test permissive — real scoping requires the DB
    return assigned_client_ids(user)


def _client_belongs_to_firm(client_id: str, firm_id: Optional[str]) -> bool:
    """Real-DB check (F1 fix): does this client exist and belong to this firm?
    Only reached on the enforced (non-mock) path — see can_access_client."""
    from repositories.client_repository import client_repo
    return client_repo.find_by_id(client_id, firm_id=firm_id) is not None


def can_reach_client(user: dict, client_id: Optional[str]) -> bool:
    """Whether the client is one of the caller's at all: it belongs to their firm, and they are firm-wide or assigned to it.

    REACHING only, and a member a Partner has made read-only on the client reaches it. A route asks `can_access_client`, which also
    refuses them a change; this one is for code that answers a client it may not change in its own words (a bulk import or upload
    says it on the row, `change_refusal`)."""
    if not client_id:
        return True  # firm-level resource, no client scope to check
    if _USE_MOCK:
        return True
    # F1 fix: is_firmwide() says a role sees every client IN ITS OWN FIRM — it
    # says nothing about which firm client_id actually belongs to. Without this
    # check, a Partner in Firm B who supplies (or guesses) Firm A's client_id
    # passed this gate unconditionally, because the old ordering returned True
    # for any firm-wide role before ever looking at the client at all.
    if not _client_belongs_to_firm(client_id, user.get("firm_id")):
        return False
    if is_firmwide(user):
        return True
    return str(client_id) in assigned_client_ids(user)


def can_access_client(user: dict, client_id: Optional[str]) -> bool:
    """Whether the caller may do what they are doing to this client: False where the client is not theirs to reach, and a 403 in words
    where they reach it and are CHANGING it while a Partner has made it read-only for them.

    It RAISES for the second and does not return False, because every caller turns False into "not found", and a member told that the
    invoice on their screen does not exist would go looking for a fault. A handler that looks a row up by its id asks only this
    question, so the refusal has to live here: it stood in `assert_client_access` and the router guard alone, and 116 changing handlers
    in 36 routers reach their client through this function and neither of those (POST-A-880)."""
    if not can_reach_client(user, client_id):
        return False
    assert_may_change_client(user, client_id)
    return True


def assert_client_access(user: dict, client_id: Optional[str], *, detail: str = "Not found") -> None:
    """Raise 404 (existence not disclosed) if the user may not access the client.

    `detail` is what the 404 says. A handler that looks a ROW up by id and answers "Invoice X not found" for a missing one MUST
    pass the same words here: with the default "Not found" a caller who knows an id can tell a row that exists in somebody
    else's client from one that does not by the wording alone, the same status code notwithstanding (POST-A-017)."""
    if not can_access_client(user, client_id):
        raise HTTPException(status_code=404, detail=detail)


#: What a member is told when they try to change a client a Partner has made read-only for them (POST-B-345).
READ_ONLY_REFUSAL = ("You can view this client but not change anything in it: your access to it has been made read-only. Someone "
                     "who may change client assignments can change that on the Team screen, under Client Assignments.")


def read_only_client_ids(user: dict) -> set[str]:
    """The clients a Partner has made read-only for this member (`user_client_assignments.access`, migration 797). A Partner is never
    read-only (they are firm-wide and the rule is about an assignment), and mock mode reads nothing."""
    uid, firm_id = user.get("id"), user.get("firm_id")
    if _USE_MOCK or not uid or not firm_id or is_firmwide(user):
        return set()
    res = (
        _db().table("user_client_assignments")
        .select("client_id, ends_on")
        .eq("user_id", uid)
        .eq("firm_id", firm_id)
        .eq("access", "read_only")
        .execute()
    )
    return {str(r["client_id"]) for r in live_rows(res.data or [], ist_today()) if r.get("client_id")}


def change_refusal(user: dict, client_id: Optional[str]) -> Optional[str]:
    """Why this member may not CHANGE a client they reach, in words, or None. A change is what `rbac()` marks on the person
    (`core.permissions.ACTING_TO_CHANGE`): any action but reading, exporting, the time report and asking the assistant, on any request
    but a GET. A look is never refused here, and neither is a firm-level row (no client).

    For a request that carries many clients and answers each on its own row; one that is about one client asks `can_access_client`."""
    from core.permissions import ACTING_TO_CHANGE
    if not client_id or not user.get(ACTING_TO_CHANGE):
        return None
    return READ_ONLY_REFUSAL if str(client_id) in read_only_client_ids(user) else None


def row_refusals(user: dict, *, not_reached: str) -> Callable[[Optional[str]], Optional[str]]:
    """For a request that carries many rows and answers each on its own (a bulk import): the question to ask of each row's client. It
    answers the sentence to put on the row, or None where the row may go ahead: `not_reached` for a client that is not the caller's, in
    the words the door gives a missing one, and `READ_ONLY_REFUSAL` for one they may only read. A client is asked about once however many
    rows name it."""
    asked: dict[Optional[str], Optional[str]] = {}

    def refusal(client_id: Optional[str]) -> Optional[str]:
        if client_id not in asked:
            asked[client_id] = change_refusal(user, client_id) if can_reach_client(user, client_id) else not_reached
        return asked[client_id]
    return refusal


def assert_may_change_client(user: dict, client_id: Optional[str]) -> None:
    """`change_refusal`, raised: a 403 in words."""
    refusal = change_refusal(user, client_id)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)


def within_client_scope(rows: list[dict], allowed_client_ids: Optional[set[str]], key: str = "client_id") -> list[dict]:
    """The rows of a firm-scoped result that fall inside a client set already resolved by `effective_client_ids`.

    `None` is "no restriction" (a Partner) and an EMPTY set is "no clients", never "no filter": the difference is the
    whole bug in this shape, and getting it backwards hands an Executive the entire practice. A row with no client id
    is firm-level and is kept. This is the one narrowing a domain function that takes `allowed_client_ids` applies, so
    a count served to a scoped caller is a count of the caller's own book."""
    if allowed_client_ids is None:
        return rows
    return [r for r in rows if not r.get(key) or str(r.get(key)) in allowed_client_ids]


#: A client id that no client has. `scope_query_to_clients` names it for a caller who has NO clients, so the statement answers no rows.
_NO_CLIENT = "00000000-0000-0000-0000-000000000000"


def of_client(query, client_id: Optional[str]):
    """A change to one row, naming the client it belongs to, or that it has none: a row that changed hands since the caller was asked
    about it is not written. The tables that take a lead's rows beside a client's hold both kinds, and `.eq` on a NULL matches nothing."""
    return query.eq("client_id", client_id) if client_id else query.is_("client_id", "null")


def scope_query_to_clients(query, allowed_client_ids: Optional[set[str]], column: str = "client_id"):
    """Narrow a PostgREST query to the clients a caller may see, IN the statement.

    The API reads the practice's tables with its privileged client (no row security), so a scoped caller's list used to be cut
    to their clients by the database and is now cut by the application. Cutting AFTER the read (`filter_by_client`) is correct
    and still done as the second line, but it lets the window or cap the statement carries (PostgREST's thousand rows, a
    `limit`) apply to the whole firm first: a scoped caller's own rows can be crowded out by rows they may not see. Narrowing in
    the statement gives them their own book, windowed as it used to be.

    `None` is "no restriction" (a Partner, or mock mode) and returns the query unchanged. An EMPTY set is "no clients" and must
    never mean "no filter": it names a client id nobody has. A caller who has already named ONE client (`.eq("client_id", ...)`
    after `assert_client_access`) does not call this."""
    if allowed_client_ids is None:
        return query
    return query.in_(column, sorted(allowed_client_ids) or [_NO_CLIENT])


def filter_by_client(user: dict, rows: list[dict], key: str = "client_id") -> list[dict]:
    """Drop rows whose client is outside the user's effective client set.
    Rows with no client id (firm-level) are kept."""
    return within_client_scope(rows, effective_client_ids(user), key)


# ── Leads ────────────────────────────────────────────────────────────────────
# A lead is not a client yet, so no assignment row can name it. The owner's decision of 01-12-2026 (POST-B-035): a member who is not a
# Partner sees the leads ASSIGNED TO them and the leads THEY added; a Partner sees every lead of the firm. `leads.assigned_to` holds an auth id
# (migration 059 keys it to auth.users) and `leads.created_by` the internal one, so each is compared with its own. Migration 877's policy is the
# same rule in the database; a lead nobody is recorded as adding and nobody is assigned to is a Partner's.

def can_see_lead(user: dict, lead: Optional[dict]) -> bool:
    """Whether the member may see this lead (a row carrying `assigned_to` and `created_by`)."""
    if not lead:
        return False
    if is_firmwide(user) or _USE_MOCK:
        return True
    auth_id, own_id = user.get("auth_user_id"), user.get("id")
    return bool((auth_id and str(lead.get("assigned_to") or "") == str(auth_id))
                or (own_id and str(lead.get("created_by") or "") == str(own_id)))


def scope_query_to_leads(query, user: dict):
    """Narrow a read of `leads` to the ones the member may see. A Partner's query is unchanged."""
    if is_firmwide(user) or _USE_MOCK:
        return query
    nobody = "00000000-0000-0000-0000-000000000000"
    return query.or_(f"assigned_to.eq.{user.get('auth_user_id') or nobody},created_by.eq.{user.get('id') or nobody}")


def visible_lead_ids(user: dict, lead_ids, db) -> Optional[set[str]]:
    """Of these leads, the ones the member may see; None when there is no restriction."""
    if is_firmwide(user) or _USE_MOCK:
        return None
    ids = sorted({str(i) for i in lead_ids if i})
    if not ids:
        return set()
    from core.db_paging import fetch_all_in
    rows = fetch_all_in(
        lambda: db.table("leads").select("id, assigned_to, created_by").eq("firm_id", user.get("firm_id")), "id", ids)
    return {str(r["id"]) for r in rows if can_see_lead(user, r)}


def filter_by_client_or_lead(user: dict, rows: list[dict], db) -> list[dict]:
    """`filter_by_client`, and a row that names a LEAD and no client is kept only where the lead is the member's to see."""
    kept = filter_by_client(user, rows)
    visible = visible_lead_ids(user, [r.get("lead_id") for r in kept if not r.get("client_id")], db)
    if visible is None:
        return kept
    return [r for r in kept if r.get("client_id") or not r.get("lead_id") or str(r["lead_id"]) in visible]


def assert_lead_access(user: dict, lead_id: Optional[str], db, *, detail: str = "Lead not found") -> None:
    """404, in the words a missing lead gets, unless the member may see the lead. Nothing is asked when no lead is named."""
    if not lead_id:
        return
    visible = visible_lead_ids(user, [lead_id], db)
    if visible is not None and str(lead_id) not in visible:
        raise HTTPException(status_code=404, detail=detail)
