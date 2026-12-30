"""Domain exceptions for CAflow AI."""
import re
from typing import NoReturn


class CAflowError(Exception):
    """Base exception."""


class NotFoundError(CAflowError):
    def __init__(self, entity: str, id: str):
        super().__init__(f"{entity} not found: {id}")
        self.entity = entity
        self.id = id


class PermissionDeniedError(CAflowError):
    def __init__(self, action: str, resource: str):
        super().__init__(f"Permission denied: cannot {action} {resource}")
        self.action = action
        self.resource = resource


class ValidationError(CAflowError):
    def __init__(self, field: str, message: str):
        super().__init__(f"Validation error on {field}: {message}")
        self.field = field
        #: The sentence alone, for a route that shows it to a person as written.
        self.message = message


def postgres_message(exc: Exception) -> str:
    """The human sentence out of a supabase-py APIError, without the wrapper.

    WHAT WAS WRONG
        Both the journal edit path and the discard path surfaced an RPC failure
        with str(exc), which for an APIError renders the WHOLE payload:

            API error 422: {"detail":{'code': 'P0001', 'details': None,
             'hint': None, 'message': 'This entry IS a reversal. Discarding it
             would leave the entry it reversed marked as reversed with nothing
             to show for it.'}}

        The sentence is in there, written for a CA, and it is the only part
        that matters — buried in a dict repr, behind a SQLSTATE, with Python's
        None literals showing through. A message a CA has to excavate is a
        message that did not get read.

    RAISE EXCEPTION in a plpgsql function always lands as P0001, so the code
    carries no information the message does not. Anything without a message
    falls back to str(exc), because a wrapper is better than an empty string.
    """
    # Every read is guarded. This runs while reporting a failure, so it must
    # never become a second one — the same rule core/observability._capture
    # follows, and the same way it was got wrong first: an attribute that
    # raises, on an object built by code that was already failing.
    try:
        message = getattr(exc, "message", None)
        if isinstance(message, str) and message.strip():
            return message.strip()
    except Exception:
        pass

    # supabase-py has changed where it puts this between versions; the args
    # tuple is the other place it has lived.
    try:
        for arg in getattr(exc, "args", ()):
            if isinstance(arg, dict):
                nested = arg.get("message")
                if isinstance(nested, str) and nested.strip():
                    return nested.strip()
    except Exception:
        pass

    try:
        text = str(exc).strip()
    except Exception:
        text = ""
    return text or exc.__class__.__name__


# ── Why a document could not be written ──────────────────────────────────────

def _sqlstate(exc: Exception) -> str:
    """The five-character SQLSTATE, if the driver kept one. Every read guarded:
    this runs while reporting a failure and must never become a second one."""
    for source in (lambda: getattr(exc, "code", None),
                   lambda: (getattr(exc, "args", ()) or [{}])[0]):
        try:
            got = source()
            if isinstance(got, dict):
                got = got.get("code")
            if isinstance(got, str) and len(got.strip()) == 5:
                return got.strip()
        except Exception:
            pass
    return ""


def is_absent_single_row(exc: Exception) -> bool:
    """True when `exc` is PostgREST's answer to `.single()` finding NO row (406, code PGRST116, details "The result
    contains 0 rows"), the same reading `core.supabase_client._maybe_single_execute` makes. Every read guarded."""
    code = details = None
    try:
        code = getattr(exc, "code", None)
        details = getattr(exc, "details", None)
        if code is None or details is None:
            first = (getattr(exc, "args", ()) or [None])[0]
            if isinstance(first, dict):
                code = code if code is not None else first.get("code")
                details = details if details is not None else first.get("details")
    except Exception:                                           # noqa: BLE001
        return False
    return code == "PGRST116" and isinstance(details, str) and "contains 0 rows" in details


# SQLSTATEs a retry cannot fix. Saying "please try again" to any of these is
# advice that has never once worked — the walkthrough's 24th purchase bill
# failed exactly like its first, on 42501.
_NOT_TRANSIENT = {
    "42501": ("The server is not permitted to write this table. That is a "
              "configuration fault on our side, not something retrying will "
              "fix — please report it."),
    "42P01": ("A table this operation needs does not exist. A migration has "
              "not reached this database; please report it."),
    "42703": ("A column this operation needs does not exist. A migration has "
              "not reached this database; please report it."),
}


#: THE DATABASE'S TENANT GUARDS, SAID ONCE FOR EVERY DOOR (POST-A-353).
#:
#: Migrations 360, 418, 565, 566, 570, 573 and 1005 make the database refuse a row that names a ledger account, a cost centre, a ledger entry,
#: a client, a customer, a supplier or a member that belongs to another client or firm. Each raises a sentence written for a log: it
#: names the table, the column and the OTHER client's id ("a row of recurring_invoices names customer 3f2a... that belongs to another
#: client"), and four of the six (360, 418, 565 and 566) raise it as a permission fault (42501), which a caller is told is a server
#: configuration problem; 570, 573 and 1005 raise P0001. All of that reached a person, because the failure surfaces wherever a row is written and
#: the 26-odd doors that store such a link had no question of their own. Asking at each door is the extra courtesy of POST-A-350; the
#: database is the control. This says it ONCE: the same 404 sentence a per-door check gives a stranger ("That ledger account was not
#: found."), and it repeats neither the table, the column nor the id. IT DOES NOT HIDE WHETHER A ROW EXISTS ELSEWHERE AT A DOOR THAT HAS NO
#: QUESTION OF ITS OWN: an id that exists nowhere reaches the foreign key first and is refused in the foreign key's words (23503, 400), and
#: only an id that exists under another client reaches the guard. That tell needs a guessable uuid; a door that must not give it asks
#: first (`services/named_row_ownership`). A guard is recognised by its WORDS, and the SQLSTATE (42501 or P0001) only keeps this from
#: speaking about an error that is not a database refusal. A guard added later that says it belongs to another client or firm
#: and is not listed here is found by `tests/test_the_database_tenant_guards_are_worded_for_a_person.py`, which reads every migration.
_TENANT_GUARD_STATES = frozenset({"P0001", "42501"})
_TENANT_GUARDS = (
    # (what the message says, what the person is told was not found)
    (re.compile(r"^That ledger account belongs to another client or firm\b"), "ledger account"),
    (re.compile(r"^That ledger entry belongs to another client or firm\b"), "ledger entry"),
    (re.compile(r"^That engagement letter belongs to another client or firm\b"), "engagement letter"),
    (re.compile(r"^journal line account\(s\) .* do not belong to this entry's firm and client"), "ledger account"),
    (re.compile(r"^journal line cost centre\(s\) .* do not belong to this entry's firm and client"), "cost centre"),
    (re.compile(r"^That cost centre belongs to another client\b"), "cost centre"),
    (re.compile(r"^a row of \S+ names client(?:\(s\))? .* belongs? to another firm$"), "client"),
    (re.compile(r"^a row of \S+ names customer(?:\(s\))? .* belongs? to another client$"), "customer"),
    (re.compile(r"^a row of \S+ names vendor(?:\(s\))? .* belongs? to another client$"), "vendor"),
    (re.compile(r"^a row of \S+ names member(?:\(s\))? .* belongs? to another firm$"), "team member"),
)


def tenant_guard_sentence(exc: Exception) -> "str | None":
    """"That <row> was not found." when the exception is one of the database's tenant guards, else None.

    Reads the SQLSTATE AND the message: 42501 on its own is a configuration fault and P0001 on its own is any business rule, so the
    words are what say it is a guard. Every read is guarded because this runs while reporting a failure."""
    try:
        if _sqlstate(exc) not in _TENANT_GUARD_STATES:
            return None
        message = postgres_message(exc)
    except Exception:                                           # noqa: BLE001
        return None
    for pattern, what in _TENANT_GUARDS:
        if pattern.search(message):
            return f"That {what} was not found."
    return None


#: What a bulk import says of a row the database did not answer for (POST-A-573). A batch insert answers with the rows it stored; an answer
#: shorter than what was sent says nothing either way about the rest, so they are not reported as recorded and are NOT sent again (that
#: could record them twice). The person is told to look before importing them again.
ROW_NOT_CONFIRMED = ("The database did not confirm that this row was recorded. Check whether it is in the books before importing it again.")


def confirmed_pairs(sent: list, answered) -> tuple[list, list]:
    """Pair what a batch insert sent with the rows it answered for: (pairs of (sent item, stored row), the sent items with no answer).
    The answer is paired by position, as the database returns the rows in the order they were sent, and never beyond its own length."""
    rows = list(answered or [])[:len(sent)]
    return list(zip(sent[:len(rows)], rows, strict=True)), list(sent[len(rows):])


def document_failure_detail(exc: Exception, *, action: str) -> str:
    """A sentence a CA can act on, for a document that would not save.

    WHAT THIS REPLACES
        "Unable to create purchase bill. Please try again." — returned for
        every failure, transient or not, with the real cause logged and then
        discarded. Driving a client through a full year hit it 24 times in a
        row on SQLSTATE 42501, and there was no way to tell it apart from a
        network blip and nothing to hand support.

    THE THREE CASES, because they need different words
      * A business rule the database enforces (RAISE EXCEPTION lands as P0001,
        and check/foreign-key violations) — the message is already written for
        a human, so it is surfaced. This is what routers/accounting.py already
        does for the journal paths.
      * An infrastructure fault (permission, missing table or column) — the CA
        can do nothing, so it says so plainly and asks them to report it
        rather than inviting a retry that cannot succeed.
      * Anything else — the underlying message, and a retry suggestion, which
        is only honest here because this branch really might be transient.
    """
    state = _sqlstate(exc)
    guard = tenant_guard_sentence(exc)
    if guard:
        return f"Could not {action}: {guard}"
    if state in _NOT_TRANSIENT:
        return f"Could not {action}. {_NOT_TRANSIENT[state]}"

    document = duplicate_document(exc)
    if document:
        # Naming the action here would produce "Could not save the invoice: An
        # invoice with this number already exists" — true, and two sentences
        # where one does the work.
        return document

    message = postgres_message(exc)
    # postgres_message falls back to the exception's CLASS NAME when there is no
    # message, which is right for a log line and useless to a CA — "Could not
    # save. APIError" reads as a glitch. Treat it as nothing to say.
    if message == exc.__class__.__name__:
        message = ""
    if state == "23514":                       # check constraint
        return (f"Could not {action}: one of the values sent is not allowed by "
                f"the database. {message}")
    if state in ("23503", "23505", "P0001", "23502"):
        return f"Could not {action}: {message}"
    return f"Could not {action}. {message}" if message else \
           f"Could not {action}. Please try again."


def unexpected_failure(sentence: str, exc: Exception, *, logger, where: str, status: int = 500):
    """The error status a door answers for a failure nobody anticipated (POST-A-033; 500 unless the door knows better, such as
    `document_failure_status`), after logging it with its cause through the door's own logger as `"<where>: <exc>"`. One call where
    a handler had a log line and a return, so converting a refusal to an error status does not lengthen a route that is already
    long (ruff counts a `raise` as two statements and a `return` as one). The caller raises what this returns, `from` the cause."""
    from fastapi import HTTPException
    logger.error("%s: %s", where, exc, exc_info=exc)
    return HTTPException(status_code=status, detail=sentence)


def refusal_sentence(refusal: Exception) -> str:
    """The words of a refusal another door raised, for a screen, a run's history or a list of what was left (POST-A-033). Its `detail` is a sentence, or an object that
    holds one under `message` with what a screen acts on beside it (a code, a button, the problems); turned into text whole, that object is what a person would read.
    Up to ten of its problems follow the sentence, as the browser's `errorMessage` shows them."""
    detail = getattr(refusal, "detail", None)
    if not isinstance(detail, dict):
        return str(refusal if detail is None else detail)
    problems = [str(p) for p in detail.get("problems") or [] if isinstance(p, str)][:10]
    return " ".join([str(detail.get("message") or "This was refused."), *problems])


def failure_sentence(exc: Exception, *, action: str) -> str:
    """Why something another door was asked to do was not done: the refusal's own words, or `document_failure_detail`'s for a failure nobody anticipated."""
    from fastapi import HTTPException
    return refusal_sentence(exc) if isinstance(exc, HTTPException) else document_failure_detail(exc, action=action)


def refuse_after_rollback(exc: Exception, sentence: str) -> "NoReturn":
    """Raise the answer for a write whose follow-on step failed and was rolled back (POST-A-033): a deliberate refusal raised by that
    step (an error status, such as a closed year) keeps its own status and sentence; anything else is a 500 with `sentence`. Call it
    after the rollback, as the handler's last statement."""
    from fastapi import HTTPException
    if isinstance(exc, HTTPException):
        raise exc
    raise HTTPException(status_code=500, detail=sentence) from exc


def document_failure_status(exc: Exception) -> int:
    """The status that goes with `document_failure_detail`'s sentence (POST-A-033): the one `unhandled_failure` gives the same
    exception where the database refused what was asked (a duplicate 409, a rule or a constraint 400, a row of another firm 404),
    else 500. A refusal is an error status; the sentence is still the document door's own."""
    spoken = unhandled_failure(exc)
    return spoken[0] if spoken else 500


def log_door_failure(logger, exc: Exception, message: str, *args) -> None:
    """Log a document door's failure at the level it deserves (POST-A-671), as `"<message>: <exc>"`.

    WARNING where the database refused what the person asked (`document_failure_status` below 500: a duplicate, a rule, a
    constraint, a row of another firm), because the screen answers that in words and nothing is wrong with the product; ERROR for
    everything else, with its stack, because that is a fault. The difference matters past the log: Sentry raises an issue and emails
    the owner for an ERROR and keeps a WARNING only as a breadcrumb, and the doors used to log every failure at ERROR, so a CA typing
    an account code already in use paged the owner (Sentry PRACTICESYNC-38, 7 December 2026, which was the nightly robot doing it).
    """
    import logging
    refused = document_failure_status(exc) < 500
    logger.log(logging.WARNING if refused else logging.ERROR, message + ": %s", *args, exc, exc_info=None if refused else exc)


# ── Why a request failed when no router said ─────────────────────────────────

# What each SQLSTATE means for the CALLER, and therefore what status it is.
# A database business rule or constraint violation is not a server fault: the
# request asked for something the database refuses, which is a 4xx.
_CALLER_FAULT = {
    "P0001": (400, "rule"),      # RAISE EXCEPTION — written for a human already
    "23514": (400, "check"),     # check constraint
    "23503": (400, "fk"),        # foreign key
    "23502": (400, "notnull"),   # not null
    "23505": (409, "unique"),    # unique violation — a duplicate, not a fault
}

_SHAPE = {
    "rule":    "{message}",
    "check":   "One of the values sent is not allowed by the database. {message}",
    "fk":      "This refers to a record that does not exist. {message}",
    "notnull": "A required value was missing. {message}",
    "unique":  "This record already exists. {message}",
}


#: A duplicate DOCUMENT NUMBER, said the way a CA would say it.
#:
#: THESE INDEXES ALREADY EXISTED. Two tabs recording the same invoice twice was
#: investigated as an open hole and turned out to be closed: every document type
#: below has carried a UNIQUE index since long before this, in the migrations
#: AND in production, verified against both. What was NOT closed is what the
#: refusal SAYS. Postgres answers by naming the index, so a CA whose second tab
#: lost the race was told
#:
#:     This record already exists. duplicate key value violates unique
#:     constraint "client_sales_invoices_firm_client_invoice_no_live_key"
#:
#: which is accurate, complete, and reads as a crash. The guard worked and the
#: sentence wasted it.
#:
#: Keyed by the REAL index names. Adding a second set of indexes to say this
#: more prettily would have been redundant writes on every document a client
#: ever raises, for a message.
#: A ledger turned away by one of chart_of_accounts' uniqueness rules. Since migration 819 (POST-B-337, the owner's decision of
#: 1-12-2026) a code and a name are unique within what ONE client sees: its own accounts and the firm-level accounts every client
#: shares. So a refusal names which of those holds the value, and never another client's ledger, which no longer stands in the
#: way. The sentence says nothing about the VALUE refused, like every other entry here.
_OWN_CODE_TAKEN = (
    "This client already has an account with this code. Use a different code, or select the existing account if it is the one "
    "you want.")
_OWN_NAME_TAKEN = (
    "This client already has an account with this name. Select the existing account if it is the one you want, or use a "
    "different name.")
_SHARED_CODE_TAKEN = (
    "A firm-level account, which every client shares, already has this code. Use a different code, or select the existing "
    "account if it is the one you want.")
_SHARED_NAME_TAKEN = (
    "A firm-level account, which every client shares, already has this name. Select the existing account if it is the one you "
    "want, or use a different name.")
_CROSS_CODE_TAKEN = (
    "This code is already used by a firm-level account every client shares, or, for a firm-level account, by one client's own "
    "account. The two cannot share a code, because a client sees both. Use a different code.")
_CROSS_NAME_TAKEN = (
    "This name is already used by a firm-level account every client shares, or, for a firm-level account, by one client's own "
    "account. The two cannot share a name, because a client sees both. Use a different name.")

_DUPLICATE_DOCUMENT = {
    "chart_of_accounts_firm_id_client_id_account_code_key": _OWN_CODE_TAKEN,
    "chart_of_accounts_client_name_unique": _OWN_NAME_TAKEN,
    "chart_of_accounts_shared_code_unique": _SHARED_CODE_TAKEN,
    "chart_of_accounts_shared_name_unique": _SHARED_NAME_TAKEN,
    "chart_of_accounts_own_and_shared_code_unique": _CROSS_CODE_TAKEN,
    "chart_of_accounts_own_and_shared_name_unique": _CROSS_NAME_TAKEN,
    # A person, not a document, but the same refusal: the relationship graph
    # matches people across clients on the PAN, so one PAN is one entity.
    "entities_pan_unique":
        "An entity with this PAN is already recorded in this firm. Open it "
        "instead of adding it again.",
    "client_sales_invoices_firm_client_invoice_no_live_key":
        "An invoice with this number already exists for this client. Use a "
        "different number, or delete the existing invoice first.",
    "credit_notes_firm_client_credit_note_no_key":
        "A credit note with this number already exists for this client.",
    "sales_debit_notes_firm_id_debit_note_no_key":
        "A debit note with this number already exists.",
    "receipts_firm_client_receipt_no_key":
        "A receipt with this number already exists for this client.",
    "purchase_payments_firm_payment_no_key":
        "A payment with this number already exists.",
    # The only one keyed per VENDOR, and correctly: a supplier's number is not
    # ours, so two vendors may both send "INV-1" and both are honest.
    "uq_purchase_bills_vendor_invoice":
        "This bill number has already been entered for this vendor. Check "
        "whether the bill is already recorded before entering it again.",
    "debit_notes_firm_client_debit_note_no_key":
        "A debit note with this number already exists for this client.",
    # Not a typed-in number, but the same shape of refusal: the recurring
    # template already produced this occurrence.
    "uq_client_sales_invoices_recurring":
        "This recurring invoice has already been raised for that period.",
    "uq_client_sales_invoices_billing_run":
        "This billing run has already produced an invoice for that period.",
    "bank_accounts_client_id_account_no_key":
        "A bank account with this account number is already recorded for "
        "this client.",
}


def duplicate_document(exc: Exception) -> "str | None":
    """The sentence for a repeated document number, or None.

    Reads the INDEX NAME out of the refusal rather than the values, so it says
    nothing about what was being written — the same reason audit snapshots are
    redacted (migration 336).
    """
    if _sqlstate(exc) != "23505":
        return None
    # postgres_message never raises — it falls back to the class name — so no
    # try/except here. A bare one would also be a silent swallow, which this
    # repository counts (tests/test_soft_failure_visibility.py) and is right to.
    args = getattr(exc, "args", None)
    text = f"{args[0] if args else exc} {postgres_message(exc)}"
    for index, sentence in _DUPLICATE_DOCUMENT.items():
        if index in text:
            return sentence
    return None


def _sayable_message(exc: Exception) -> str:
    """postgres_message, minus the two fallbacks that are not sentences.

    postgres_message falls back to the exception's class name and then to
    str(exc), which is right for a log line and wrong here. An APIError whose
    message is empty renders as

        {'code': '23514', 'message': ''}

    and putting that after "One of the values sent is not allowed" hands a CA
    a dict repr with Python's quoting showing through — the very thing
    postgres_message's docstring was written about. Where there is nothing to
    say, say nothing; the category sentence stands on its own.
    """
    message = postgres_message(exc)
    try:
        if message == exc.__class__.__name__:
            return ""
        args: tuple = getattr(exc, "args", ())
        if len(args) == 1 and isinstance(args[0], dict) and message == str(exc):
            return ""                      # the repr of a structured payload
    except Exception:                                           # noqa: BLE001
        return ""
    return message


def _malformed_value_sentence(exc: Exception) -> str:
    """The sentence for text Postgres could not read as its column's type (SQLSTATE 22P02), without quoting that text."""
    message = postgres_message(exc)
    if "type uuid" in message:
        return "That is not a valid id."
    return "A value sent is not in the form that field takes."


def unhandled_failure(exc: Exception) -> "tuple[int, str] | None":
    """A status and a sentence for a database failure NO ROUTER CAUGHT.

    WHAT WAS WRONG
        document_failure_detail is used by five routers. Everywhere else a
        database refusal fell through to main.py's two catch-alls, which
        return 500 "Internal server error" for everything and log the cause.

        Walking a client with foreign suppliers through a year hit this on
        routers/engagements: a CHECK constraint refused the row, the CA was
        told "Internal server error", and the sentence naming which value was
        wrong went to a log they cannot read. Nothing about that failure was
        internal, and 500 told the browser to expect it might work next time.

    WHY THIS IS NARROWER THAN document_failure_detail
        That function is called at a site that KNOWS what it was doing, so it
        can name the action and can afford a fallback sentence for an unknown
        error. This one runs over every unhandled exception in the process —
        a KeyError, a timeout, a bug — so it speaks ONLY where the exception
        carries a SQLSTATE it recognises (or is PostgREST's "no row" answer to
        `.single()`, which has no SQLSTATE), and returns None otherwise. Silence
        keeps "Internal server error", which for an actual internal error is
        the honest answer.

    Returns None when there is nothing it can honestly say.
    """
    if is_absent_single_row(exc):
        # A `.single()` that found NO row. PostgREST answers it 406 / PGRST116, which is an eight-character code and
        # so never reached the SQLSTATE branch below: a wrong or foreign id came back as "Internal server error"
        # with a traceback in the log (POST-A-198). Nothing was wrong on our side, so this is a 404. Only the
        # ZERO-rows reading: two rows where one was promised is a genuine inconsistency and stays a 500.
        return 404, "That record was not found."

    state = _sqlstate(exc)
    if not state:
        return None

    # A tenant guard of the database (migrations 360, 418, 565, 566, 570, 573) says it once for every door that stores a link: the same 404
    # sentence a per-door check gives, with no table, column or id in it (POST-A-353). Before the SQLSTATE branches because the
    # journal-line guard raises 42501, which is otherwise a server configuration fault.
    guard = tenant_guard_sentence(exc)
    if guard:
        return 404, guard

    if state in _NOT_TRANSIENT:
        # Still a 500 — the server really is misconfigured — but say which
        # kind, and do not invite a retry that cannot succeed.
        return 500, _NOT_TRANSIENT[state]

    if state == "22P02":
        # invalid_text_representation: Postgres was handed text its column's type cannot read, which on this API is a value
        # the CALLER sent in a path or a query (`GET /api/clients/not-a-uuid`, `?client_id=not-a-uuid`) and nothing on the
        # server's side. It answered 500 "Internal server error (reference ...)" for a mistyped link or a stale bookmark
        # (POST-A-296), on every route that filters on an id it was given as text. It is said here, once, and not per
        # route: a parameter type applied route by route leaves the next route that goes in bare answering 500.
        # The sentence does NOT repeat the value: it is the caller's text, and the database's message quotes it.
        return 422, _malformed_value_sentence(exc)

    if state not in _CALLER_FAULT:
        return None

    status, shape = _CALLER_FAULT[state]
    # A repeated document number is the one unique violation a CA can act on
    # without reading an index name.
    document = duplicate_document(exc)
    if document:
        return status, document
    message = _sayable_message(exc)
    text = _SHAPE[shape].format(message=message).strip()
    return status, text or "The database refused this request."


def validation_sentence(exc: Exception, default: str) -> str:
    """The first refusal a Pydantic model gave, as a sentence a person can be shown: the message the validator wrote, without Pydantic's own "Value error, " label (a
    bulk import's row error is read by the CA, who is not told which library said it). `default` when the error carries no message."""
    try:
        first = exc.errors()[0]                                           # type: ignore[attr-defined]
        message = str(first.get("msg") or "").strip()
    except Exception:                                                     # noqa: BLE001 - not a validation error, or an empty one
        message = ""
    if message.startswith("Value error, "):
        message = message[len("Value error, "):]
    return message or default
