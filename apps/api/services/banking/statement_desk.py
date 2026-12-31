"""A bank statement: read whatever its layout, brought in once, and taken out when it was the wrong one."""

import json
import logging
from fastapi import HTTPException, UploadFile
from typing import Optional
from services.audit_service import log_event
from services.named_row_ownership import bank_account_is_the_clients
from core.authz import assert_client_access, effective_client_ids
from core.list_window import MAX_LIST_LIMIT, split
from core.db_paging import fetch_all
from core.db_provider import privileged_for
from services.banking_service import banking_service
from services.bank_entry_service import bank_entry_service, REDRAFT_CHUNK
from domain.banking import file_hash, StatementParseError, PdfPasswordError
from domain.banking.normalizer import OFX_EXTENSIONS, parse_statement_detailed, unread_sentence
from domain.banking.tie_out import statement_check, totals_agreement
from domain.banking import account_kind, ofx
from domain.banking import vision
from services import statement_vision
from domain.ai import gateway
from middleware import rate_limit
from domain.banking.normalizer import balance_agreement, header_fingerprint, inspect_statement, validate_mapping
from services import bank_column_mapping_service as column_mappings
from core.uploads import read_limited
from core import db_provider
from services.banking import bank_account_desk, bank_scope

_logger = logging.getLogger("caflow.banking")
_db = db_provider.request_db


# Defensive upload cap (bank statements are small; protects the parser/DB).
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024


# ─── Statements ───────────────────────────────────────────────────────────────

# Image formats a photographed statement arrives as. A scan is usually a PDF;
# a phone photo is not, and the parsers have no extension to dispatch on.
_IMAGE_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".png": "image/png", ".webp": "image/webp"}


def _statement_refusal(e: StatementParseError) -> HTTPException:
    """The 422 for a file that could not be read.

    A refusal ABOUT THE PASSWORD carries its `code` beside the sentence, in the
    `{message, code}` shape the totals refusal already uses, so the import dialog
    can ask for the password (or ask again) without matching on wording. Every
    other parse failure stays the plain string it always was. The message is a
    constant — see normalizer.PdfPasswordError — so nothing the caller typed is
    ever echoed back.
    """
    if isinstance(e, PdfPasswordError):
        return HTTPException(status_code=422,
                             detail={"message": str(e), "code": e.code})
    return HTTPException(status_code=422, detail=str(e))


def _unread_as_answered(unread) -> dict:
    """The two keys every statement answer carries for the rows that could not be read (POST-A-551): each row as the bank printed it,
    and the one sentence that names them (None when there is none). One function, so the import, its refusal and the check of a column
    mapping cannot word it three ways."""
    return {"unread_rows": [u.to_dict() for u in unread], "unread_note": unread_sentence(unread)}


def _read_statement_file(filename: str, content: bytes, mapping, *,
                         allow_vision: bool, has_balances: bool,
                         rate_key: Optional[tuple] = None,
                         pdf_password: Optional[str] = None):
    """(transactions, source_format, used_vision, printed_totals, unread_rows, names_account) for an upload.

    `names_account` is an OFX file's own reading, which says whose statement it is (`_refuse_another_accounts_file`); None otherwise.

    `unread_rows` are the rows of a CSV, a workbook or a text PDF that look like transactions and could not be read (a date or
    an amount that is not one, POST-A-551); a statement read by a model has none to name, because nothing there is a cell.

    `printed_totals` is the "Grand Total" row the bank printed on the statement,
    when it printed one — the evidence, already inside the file, that every line
    was read. It comes off the SAME pass as the transactions; see
    normalizer.parse_statement_detailed for why it cannot be picked up later.
    A statement read by a vision model has none: what comes back is a model's
    reading, so its own totals would be evidence for itself.

    THE ORDER MATTERS. The deterministic parsers are tried first and always: a
    text PDF must never be sent to a model just because a model is available,
    because a parse from real characters beats a reading of pixels and costs
    nothing. Vision is only for what genuinely cannot be parsed — a scan or a
    photograph — and only when the CA has asked for it.

    WHY A SCAN IS NEVER IMPORTED UNVERIFIED
        A scan read with nothing checking it is a model's word for 300 numbers
        that nobody will read. So SOMETHING has to verify the arithmetic, and
        there are now two candidates: the totals the statement prints on itself,
        and the two balances the CA types.

        The totals are tried FIRST, from the last page alone, by a separate call
        that is shown no transactions and can only transcribe or decline
        (vision.read_printed_totals). If that finds nothing and no balances were
        given, the upload is refused THERE — one page-sized call in, rather than
        twenty — which keeps almost all of the "refuse before you spend" this
        used to get by demanding the balances up front, while no longer
        demanding them from the CA whose statement states its own totals.

        What is NOT relaxed is the outcome: `statement_check` has to come back
        verified or the import is refused. See upload_statement.
    """
    name = (filename or "").lower().strip()
    ext = name[name.rfind("."):] if "." in name else ""
    is_image = ext in _IMAGE_MIME

    if not is_image:
        try:
            parsed = parse_statement_detailed(filename or "", content, mapping,
                                              pdf_password=pdf_password)
            fmt = ext[1:] if ext in (".pdf", ".xlsx", *OFX_EXTENSIONS) else "csv"
            return parsed.transactions, fmt, False, parsed.printed_totals, parsed.unread_rows, parsed.names_account
        except StatementParseError as e:
            # Only a PDF with no readable text is a candidate for the model. A
            # malformed CSV is a malformed CSV and a picture will not help — and
            # neither will a locked PDF: it is refused for its PASSWORD, which no
            # model can supply and which must never be sent to one.
            if isinstance(e, PdfPasswordError) or not (
                    name.endswith(".pdf") and "scanned" in str(e).lower()):
                raise
            if not allow_vision:
                raise StatementParseError(
                    "This PDF is a scan — there is no text in it to read. It can "
                    "be read with AI instead: turn that on for this upload. If "
                    "the statement does not print its own totals you will also "
                    "be asked for the opening and closing balances, which is "
                    "how the figures get checked.") from e

    if not allow_vision:
        raise StatementParseError(
            "A photographed statement can be read with AI. Turn that on for "
            "this upload. If the statement does not print its own totals you "
            "will also be asked for the opening and closing balances, which is "
            "how the figures get checked.")
    if not statement_vision.available():
        raise StatementParseError(
            "Reading a scanned statement is not configured on this deployment. "
            "Upload the CSV or Excel export instead.")

    # The model is about to be used. An upload is a model call ONLY here — a CSV or
    # a text PDF never reaches this line — so the limit is asked at this point and
    # not on every upload, and it is asked BEFORE the pages are rasterised: a scan
    # can be up to twenty images a call, the dearest thing this product sends.
    if rate_key is not None:
        rate_limit.enforce("vision", *rate_key)
    images = ([content] if is_image
              else vision.page_images(content, password=pdf_password))
    mime = _IMAGE_MIME.get(ext, "image/png")

    # WHO the model calls are for (ai-04): `statement_vision.call` has the fixed
    # `ModelCall` signature, so the firm and the user travel as a scope rather
    # than as an argument every fake in the statement tests would have to learn.
    with gateway.usage_scope(
            firm_id=(rate_key[0] if rate_key else None),
            user_id=(rate_key[1] if rate_key else None),
            feature="statement_scan"):
        # The last page, on its own, before anything else is read: that is where
        # a statement prints its totals, and this call is shown no transactions
        # so it cannot produce a figure by adding them up.
        printed = vision.read_printed_totals(
            images[-1], call_model=statement_vision.call, mime=mime)
        if printed is None and not has_balances:
            # One call in, not twenty. Nothing could check this reading.
            raise StatementParseError(
                "This scan does not print its own totals, so there is nothing to "
                "check the reading against. Give the opening and closing balances "
                "printed on the statement and upload it again — they are what "
                "proves every line was read.")

        txns = vision.read_statement(images, call_model=statement_vision.call, mime=mime)
    return txns, ("image" if is_image else "pdf-scan"), True, printed, (), None


def _refuse_another_accounts_file(db, firm_id: str, client_id: str, bank_account_id: str, says) -> None:
    """An OFX file carries its account's number and currency (POST-B-242). One that belongs to another account is refused before a line
    is stored: the lines would otherwise post to the wrong bank ledger, in words that look right."""
    if says is None:
        return
    row = (privileged_for(db).table("bank_accounts").select("id, account_no, currency")
           .eq("id", bank_account_id).eq("firm_id", firm_id).eq("client_id", client_id).limit(1).execute().data or [None])[0]
    if not row:
        return                      # the import refuses an account that is not this client's, in its own words
    refusal = ofx.account_mismatch(says.account_no, row.get("account_no")) or ofx.currency_mismatch(says.currency, row.get("currency"))
    if refusal:
        raise HTTPException(status_code=422, detail=refusal)


def _stated_balance(says) -> dict:
    """The balance an OFX file states, with its day: shown beside the import to be compared, and proof of nothing by itself, because no
    opening balance comes with it. None for any other file."""
    if says is None or says.stated_balance_paise is None:
        return {"stated_balance": None}
    return {"stated_balance": {"balance_paise": says.stated_balance_paise, "on": says.stated_balance_on}}


def _layout_for(db, firm_id: str, bank_account_id: str, column_mapping: Optional[str], filename: str, content: bytes,
                pdf_password: Optional[str]) -> tuple[Optional[dict], str]:
    """(the column layout to read this file by, where it came from). A mapping the CA supplied for THIS upload wins; otherwise one saved
    earlier for this account and this exact header layout; otherwise nothing, and detect_format decides as it always has."""
    if column_mapping:
        try:
            return json.loads(column_mapping), "supplied"
        except (TypeError, ValueError) as _cause:
            raise HTTPException(
                status_code=422,
                detail="column_mapping must be a JSON object of column positions.") from _cause
    if not (bank_account_id):
        return None, "detected"
    try:
        headers = inspect_statement(filename, content, pdf_password=pdf_password)["headers"]
        saved = column_mappings.find_mapping(db, firm_id, bank_account_id, header_fingerprint(headers))
    except StatementParseError:
        saved = None            # unreadable file — the parse will say so
    if not saved:
        return None, "detected"
    # "saved_firm" when the layout was recorded against a DIFFERENT account of this firm — same header fingerprint, someone else's
    # client. Reported distinctly rather than as this account's own settled mapping, because the two are different claims.
    return saved.get("mapping"), "saved" if saved.get("match_scope") != "firm" else "saved_firm"


def upload_statement(*, file: UploadFile, client_id: str, bank_name: str, account_number: Optional[str], bank_account_id: str, column_mapping:
                     Optional[str], save_mapping: bool, opening_balance_paise: Optional[int], closing_balance_paise: Optional[int], allow_vision:
                     bool, acknowledge_totals_mismatch: Optional[str], pdf_password: Optional[str] = None, current_user: dict):
    """Upload a CSV/XLSX/PDF/OFX bank statement, or a scan of one. Parsing + normalization + dedup happen
    SERVER-SIDE (Banking B.1) — the browser sends the raw file only. Returns the
    counts of imported and duplicate-skipped transactions.

    THE STATEMENT'S OWN TOTALS, CHECKED WITHOUT BEING ASKED
        Most Indian statements end with their own "Grand Total" of withdrawals
        and deposits. Where one is found the parse is summed against it before
        anything is written, so the strongest check in the import happens on
        every upload of such a file with nothing typed in. `totals_check` in the
        response says whether it ran and what it found.

    THE TIE-OUT, AND WHY IT ALSO BLOCKS
        Give it the opening and closing balances PRINTED ON THE STATEMENT and it
        checks `opening + credits - debits == closing` too. The two are not
        substitutes: the totals row cannot say whether this file is the whole
        period, and the balances cannot be had for free. Either failing refuses
        the import — see domain/banking/tie_out.py. The balances stay optional,
        because most existing callers do not send them and a statement that
        prints its own totals no longer needs them; `verified` says whether
        anything at all confirmed the parse, so an unchecked import and a
        checked one cannot read the same.

    EXCEPT ON A SCAN, WHERE ONE OF THEM IS REQUIRED
        `allow_vision` lets a scanned or photographed statement be read by a
        vision model, and there the arithmetic is not advisory: the import is
        refused unless `verified` comes back true. Either piece of evidence will
        do — a statement that prints its own totals needs nothing typed in, and
        one that does not still needs the balances. The totals are read from the
        last page by a SEPARATE call that is shown no transactions, so they
        cannot be a sum of the reading being checked (domain/banking/vision.py).
        A deterministic parse is always tried first and a text PDF never reaches
        the model.

    AND ONE WAY PAST THE TOTALS, WHICH IS WRITTEN DOWN
        `acknowledge_totals_mismatch` is a reason — at least ten characters —
        for importing although the statement's own totals row disagreed with the
        lines read from it. It exists because that was the one refusal with no
        way past: the evidence comes out of the file, so a CA who knows the
        bank's row is not comparable (it carries a brought-forward line, or the
        export is a filtered view) could do nothing but edit the statement by
        hand, which destroys the evidence and leaves nothing checked at all.

        It is narrow on purpose. It clears ONLY the printed-totals refusal,
        never the tie-out — those balances were typed into this same request, so
        a CA who does not want that check simply does not type them. The import
        does not come back `verified`, the reason is stored on the statement row
        beside the two differences it excused (migration 354), it is written to
        the audit log and to the client's timeline, and it is refused outright
        on a scan, where nothing but the model read the file.
    """
    assert_client_access(current_user, client_id)
    # Bounded read: at most _MAX_UPLOAD_BYTES + 1 bytes ever reach memory. It
    # used to read the whole body and then compare its length (SECURITY-PRIVACY-20).
    content = read_limited(file, _MAX_UPLOAD_BYTES, message="File too large (max 10 MB).")
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    db = _db()

    mapping, mapping_source = _layout_for(db, current_user["firm_id"], bank_account_id, column_mapping, file.filename or "", content, pdf_password)

    has_balances = (opening_balance_paise is not None
                    and closing_balance_paise is not None)
    try:
        txns, fmt, used_vision, printed, unread, says = _read_statement_file(
            file.filename or "", content, mapping,
            allow_vision=allow_vision, has_balances=has_balances,
            rate_key=(current_user.get("firm_id") or "", current_user.get("id")),
            pdf_password=pdf_password)
    except StatementParseError as e:
        raise _statement_refusal(e) from e
    except gateway.ProviderFailed as e:
        # The vision model did not answer. The gateway has already retried and
        # tried any configured fallback; the CA is told the classified sentence
        # and the status that goes with it (504 for a timeout), as on every other
        # AI route — not a 422 that reads as "your file is wrong".
        raise HTTPException(status_code=e.http_status, detail=e.sentence) from e
    _refuse_another_accounts_file(db, current_user["firm_id"], client_id, bank_account_id, says)

    # ── BANK-21: a card statement states its balances the other way up ──────
    # A card statement's "total amount due" is a positive figure where the
    # ledger holds a credit balance, so every balance READ OFF IT is mirrored
    # here — once, before anything looks at one. That is the whole of the
    # difference: the DEBIT and CREDIT columns need nothing, because a purchase
    # is money out of the card account in exactly the sense posting_map means,
    # and Dr Expense / Cr Card is already what comes out.
    #
    # It has to happen BEFORE `statement_check`, which REFUSES the import when
    # `opening + credits - debits != closing`. On a card statement in its own
    # sign that is never true, so a file that adds up perfectly would be
    # refused — see domain/banking/account_kind for the worked figures.
    txns, opening_balance_paise, closing_balance_paise = account_kind.mirror_imported_statement(
        bank_account_desk._bank_account_type(db, current_user["firm_id"], bank_account_id),
        txns, opening_balance_paise, closing_balance_paise)

    # BEFORE anything is written. balance_agreement is computed after the import
    # and is advisory; this one decides whether the import happens at all, so it
    # has to run first — reporting "it does not add up" beside rows that are
    # already in the ledger would be a finding nobody can act on.
    ack_reason = (acknowledge_totals_mismatch or "").strip()
    if ack_reason and len(ack_reason) < 10:
        raise HTTPException(
            status_code=422,
            detail="Give a reason of at least 10 characters for importing a "
                   "statement whose own totals do not agree with it.")
    if ack_reason and used_vision:
        # A scan has nothing else that read the file. On the deterministic path
        # the CA can open the CSV and see the rows the parser saw; on this one
        # the only reading IS the thing whose arithmetic failed, so overriding
        # it would be accepting a model's word against the statement's own.
        raise HTTPException(
            status_code=422,
            detail="A scanned statement cannot be imported over a totals "
                   "mismatch — the only reading of the file is the one that "
                   "does not add up. Import it as a CSV or XLSX instead.")
    check = statement_check(txns, opening_paise=opening_balance_paise,
                            closing_paise=closing_balance_paise, printed=printed,
                            totals_mismatch_acknowledged=bool(ack_reason))
    if ack_reason and not check["acknowledged"]:
        # A reason typed against nothing. Storing it would put an explanation on
        # the record for a check that passed — and a box that can be ticked when
        # it does not apply is a box people tick out of habit.
        raise HTTPException(
            status_code=422,
            detail="There is nothing to acknowledge: this statement's own "
                   "totals were not checked, or they agree with the lines read "
                   "from it. Import it without a note.")
    # Rows that look like transactions and could not be read (POST-A-551). They are in none of the figures below, so a
    # refusal that says "the lines do not add up" names them: without that the CA is sent to the column mapping, or to
    # the bank, for a row this reader left out.
    named = _unread_as_answered(unread)
    if check["refusal"]:
        # A dict, so a screen can offer the way past without matching on the
        # wording of a sentence written for a human. lib/api errorMessage()
        # already flattens {message: ...} for display.
        raise HTTPException(status_code=422, detail={
            "message": check["refusal"] + (f" {named['unread_note']}" if named["unread_note"] else ""),
            "code": check["refusal_code"], "unread_rows": named["unread_rows"]})
    if used_vision and not check["verified"]:
        # Belt and braces, and deliberately kept. Between them the two refusals
        # above should already cover this path — _read_statement_file refuses a
        # scan that nothing COULD check, and `refusal` refuses one that a check
        # rejected — so what is left here is "verified is false for some third
        # reason". That is unreachable today. It stays because the invariant is
        # the point: a scan is never imported unverified, whatever route the
        # code takes to get here, and the arithmetic decides it rather than the
        # fact that a model sounded sure.
        raise HTTPException(
            status_code=422,
            detail="A scanned statement is only accepted when its figures add "
                   "up to what the statement itself says — either its own "
                   "totals, or the opening and closing balances printed on it.")

    file_meta = {
        "file_name": file.filename, "file_size_bytes": len(content),
        "source_format": fmt, "file_hash": file_hash(content),
    }
    acknowledgement = None
    if check["acknowledged"]:
        tot = check["totals_check"]
        acknowledgement = {
            "reason": ack_reason,
            "debit_difference_paise": tot["debit_difference_paise"],
            "credit_difference_paise": tot["credit_difference_paise"],
            # public.users.id — the INTERNAL user id, because the column FKs
            # users(id) (CLAUDE.md). current_user carries both, and this module
            # already has one scar from passing auth_user_id to a column that
            # wanted the other: the column-mapping save below.
            "by": current_user.get("id"),
        }
    result = banking_service.import_normalized(
        db, current_user["firm_id"], client_id, bank_name, account_number, txns,
        bank_account_id=bank_account_id, actor_id=current_user.get("auth_user_id"),
        file_meta=file_meta, totals_acknowledgement=acknowledgement,
    )

    # The mapping is saved only AFTER the import succeeded, and only when asked.
    # Saving a mapping that then failed to import would teach the account a
    # layout that does not work, and apply it silently to the next upload.
    if save_mapping and mapping and bank_account_id:
        try:
            headers = inspect_statement(file.filename or "", content,
                                        pdf_password=pdf_password)["headers"]
            column_mappings.save_mapping(
                db, current_user["firm_id"], client_id, bank_account_id,
                headers, mapping,
                # public.users.id — the INTERNAL user id. current_user carries
                # BOTH, and created_by FKs the internal one (CLAUDE.md). Passing
                # auth_user_id here failed the FK on every save, and the failure
                # was swallowed into mapping_saved=False: the statement imported,
                # the layout was silently not learned, and the next month asked
                # again.
                actor_id=current_user.get("id"))
            result["mapping_saved"] = True
        except (StatementParseError, Exception) as e:            # noqa: BLE001
            # The statement is already in. Failing the whole upload because the
            # convenience could not be stored would be the wrong trade.
            _logger.warning("column mapping not saved for account %s: %s",
                            bank_account_id, e)
            result["mapping_saved"] = False

    # Say which way the columns were read. "detected" and "saved" look identical
    # in the resulting data, and a CA who has just mapped a bank should be able
    # to see that the mapping is what was used.
    result["column_source"] = mapping_source
    result["balance_check"] = balance_agreement(txns)
    # Always present, whether they verified anything or named themselves a gap.
    # An unchecked import and a checked one must not look the same to the
    # caller, and `verified` is the one field that says which this was without
    # the caller having to reason about two checks that answer different
    # questions.
    result["tie_out"] = check["tie_out"]
    result["totals_check"] = check["totals_check"]
    result["verified"] = check["verified"]
    result["verification_gap"] = check["gap"]
    result["totals_mismatch_acknowledged"] = check["acknowledged"]
    # What was NOT read, beside what was: a row with a figure in it that could not be read as a transaction is not in
    # `imported`, and an import that says "42 imported" over a file of 43 has to say which one is missing (POST-A-551).
    result.update(named)
    result.update(_stated_balance(says))
    # Say when a model read the statement. A CA reviewing these lines later is
    # entitled to know they came off a picture rather than a file, and the
    # source_format on the statement row records the same thing durably.
    result["read_with_ai"] = used_vision
    # Propose for what just landed — one chunk, so the upload stays fast; the
    # screen keeps redrafting while counts.undrafted is non-zero, then passes
    # the trusted-rule drafts with a progress bar (09-bank-entries.md).
    try:
        result["entries"] = bank_entry_service.redraft(
            db, current_user["firm_id"], client_id, limit=REDRAFT_CHUNK)
    except Exception as e:                                        # noqa: BLE001
        # The statement is in. A failed proposal costs the screen one extra
        # redraft call, not the import.
        _logger.warning("post-import redraft failed for client %s: %s", client_id, e)
        result["entries"] = {"drafted": 0, "changed": 0, "remaining": None}
    return result


# ─── Statement column mapping (audit Tier 3.2) ───────────────────────────────

def inspect_statement_file(*, file: UploadFile, client_id: str, bank_account_id: Optional[str], pdf_password: Optional[str] = None, current_user:
                           dict):
    """Show a statement's header row and first rows so a CA can map the columns.

    This is the way past 'Unsupported bank statement format'. Nothing is stored
    and nothing is parsed into transactions — the file is here precisely because
    parsing it failed, so anything needing a working mapping comes after the CA
    supplies one.

    When the account already has a mapping for this exact header layout it is
    returned as `saved_mapping`, so the CA sees what will be used rather than
    being asked the same question twice.
    """
    assert_client_access(current_user, client_id)
    # The account is read by id and firm alone below, so it has to be THIS client's before anything is read from it: a saved layout
    # is another client's record, and naming that client's account here would hand it over (POST-A-353).
    db = _db()
    if bank_account_id:
        bank_account_is_the_clients(db, current_user["firm_id"], client_id, bank_account_id)
    # Bounded read: at most _MAX_UPLOAD_BYTES + 1 bytes ever reach memory. It
    # used to read the whole body and then compare its length (SECURITY-PRIVACY-20).
    content = read_limited(file, _MAX_UPLOAD_BYTES, message="File too large (max 10 MB).")
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    try:
        info = inspect_statement(file.filename or "", content, pdf_password=pdf_password)
    except StatementParseError as e:
        raise _statement_refusal(e) from e

    saved = (column_mappings.find_mapping(db, current_user["firm_id"], bank_account_id,
                                          info["header_fingerprint"])
             if bank_account_id else None)
    info["saved_mapping"] = saved.get("mapping") if saved else None
    info["saved_mapping_id"] = saved.get("id") if saved else None
    # "account" | "firm" | None — see bank_column_mapping_service.find_mapping.
    info["saved_mapping_scope"] = saved.get("match_scope") if saved else None
    return info


def preview_statement_with_mapping(*, file: UploadFile, client_id: str, column_mapping: str, pdf_password: Optional[str] = None, current_user: dict):
    """Parse with the CA's mapping and show what it produces — WITHOUT importing.

    This is the safety net that replaces the column-label check an explicit
    mapping deliberately skips. Two things are returned and both matter: the
    parsed rows, so a human can see that the dates are dates and the money is
    the right way round; and `balance_check`, which tests the parse against the
    bank's OWN running balance. A mapping with debit and credit swapped parses
    perfectly and inverts the client's entire cash position — no label check
    would catch that, and the balance arithmetic catches it on the first row.
    """
    assert_client_access(current_user, client_id)
    # Bounded read: at most _MAX_UPLOAD_BYTES + 1 bytes ever reach memory. It
    # used to read the whole body and then compare its length (SECURITY-PRIVACY-20).
    content = read_limited(file, _MAX_UPLOAD_BYTES, message="File too large (max 10 MB).")
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    try:
        mapping = json.loads(column_mapping)
    except (TypeError, ValueError) as _cause:
        raise HTTPException(status_code=422,
                            detail="column_mapping must be a JSON object of column positions.") from _cause
    try:
        info = inspect_statement(file.filename or "", content, pdf_password=pdf_password)
        validate_mapping(mapping, len(info["headers"]))
        parsed = parse_statement_detailed(file.filename or "", content, mapping,
                                          pdf_password=pdf_password)
        txns = parsed.transactions
    except StatementParseError as e:
        raise _statement_refusal(e) from e

    return {
        "headers": info["headers"],
        "total_rows": info["total_rows"],
        "parsed_count": len(txns),
        # A row the mapping cannot read is skipped by _rows_to_txns, quietly and
        # for good reasons (totals lines, sub-headers). Reporting the gap turns
        # "quietly" into a number a CA can judge: 3 of 200 is a footer, 180 of
        # 200 is a wrong date column.
        "skipped_count": max(0, info["total_rows"] - len(txns)),
        # ...and the skipped rows that are NOT a footer: a row with a description and a figure whose date or amount could
        # not be read. Named, with the cell as printed, so the CA can correct the file or the mapping before importing
        # (POST-A-551).
        **_unread_as_answered(parsed.unread_rows),
        "rows": [{
            "transaction_date": t.transaction_date,
            "description": t.description,
            "reference_no": t.reference_no,
            "debit_paise": t.debit_paise,
            "credit_paise": t.credit_paise,
            "balance_paise": t.balance_paise,
        } for t in txns[:20]],
        "balance_check": balance_agreement(txns),
        # What the bank printed about itself, when it printed anything. The
        # preview is where a CA judges a mapping before importing under it, and
        # a mapping whose parse does not sum to the statement's own totals is
        # wrong however plausible the twenty rows above look.
        "totals_check": totals_agreement(txns, parsed.printed_totals),
    }


def list_column_mappings(*, client_id: Optional[str], bank_account_id: Optional[str], limit: int, current_user: dict):
    """Saved column mappings, so a CA can see and correct what a bank taught us: a window of the newest, and whether older exist.

    `has_more` is the read's (one row more than the window is asked for) and not what is left after the caller's client scope
    removed rows; a failed read is an error, never an empty list."""
    if client_id:
        assert_client_access(current_user, client_id)
    db = _db()
    rows = column_mappings.list_mappings(db, current_user["firm_id"],
                                         client_id=client_id,
                                         bank_account_id=bank_account_id,
                                         limit=limit,
                                         allowed_client_ids=effective_client_ids(current_user))
    window, has_more = split(rows, limit)
    mappings = bank_scope._scope_rows(current_user, client_id, window)
    return {
        "mappings": mappings,
        "returned": len(mappings),
        "has_more": has_more,
        "limit": limit,
        "max_limit": MAX_LIST_LIMIT,
    }


def delete_column_mapping(*, mapping_id: str, current_user: dict):
    """Forget a mapping. The next upload of that layout asks again.

    Scoped like every other row-addressed banking endpoint: resolve the row
    inside the firm, check the caller may reach its client, and 404 for both
    'no such row' and 'not your client' so the status cannot be used to probe
    which ids exist.
    """
    db = _db()
    rows = (privileged_for(db).table("bank_statement_column_mappings").select("id, client_id")
            .eq("firm_id", current_user["firm_id"]).eq("id", mapping_id)
            .limit(1).execute().data) or []
    if not rows:
        raise HTTPException(status_code=404, detail="Column mapping not found.")
    assert_client_access(current_user, rows[0].get("client_id"), detail="Column mapping not found.")
    ok = column_mappings.delete_mapping(db, current_user["firm_id"], mapping_id)
    return {"deleted": ok}


def list_statements(*, client_id: Optional[str], current_user: dict):
    db = _db()
    rows = banking_service.list_statements(db, current_user["firm_id"], client_id,
                                           allowed_client_ids=effective_client_ids(current_user))
    return bank_scope._scope_rows(current_user, client_id, rows)


def delete_statement(*, statement_id: str, current_user: dict):
    """Undo a mis-imported statement (BANK-06).

    The wrong file, the wrong client, the wrong month. Until this there was no
    way back: the only DELETE in this router was for a saved column mapping, so
    a statement imported by mistake stayed in the register for ever, and its
    lines kept surfacing in the match queue.

    WHY THIS IS A HARD DELETE AND NOT A SOFT ONE
        The whole point is to import the RIGHT file afterwards, and the import
        dedupes on a unique (client_id, import_hash) — see
        banking_service._existing_hashes. Rows left behind under a deleted_at
        would silently skip every line of the re-import, which is the failure
        this endpoint exists to end. So the statement and its lines go, and the
        audit_log keeps the whole of both.

    WHY ONLY AN UNTOUCHED STATEMENT
        A statement is the VOUCHER for every receipt and payment posted off it
        — Companies Act s. 128(5) reaches it expressly, which is why
        services/bank_erasure.py refuses to delete a bank account that has one.
        A statement nothing has been posted, matched, ignored or reconciled
        from is not yet the voucher for any entry: it is an import. That is the
        line, and it is drawn on the LINES rather than on the file.
    """
    db = _db()

    # Row-addressed with no client_id in the request, so the mount guard never
    # fires — the same helper every other row-addressed endpoint here uses.
    bank_scope._assert_statement_scope(db, current_user, statement_id)
    statement = (privileged_for(db).table("bank_statements").select("*")
                 .eq("firm_id", current_user["firm_id"]).eq("id", statement_id)
                 .limit(1).execute().data)[0]

    # EVERY line, in keyset pages: this read is the only thing that decides whether the statement can still go, and PostgREST cuts a
    # response at about a thousand rows without saying so, so a posted line past the thousandth was not seen and the statement and
    # all its lines, the posted one included, were deleted.
    txns = fetch_all(lambda: (privileged_for(db).table("bank_transactions").select("*")
                              .eq("firm_id", current_user["firm_id"]).eq("statement_id", statement_id)),
                     key="id", label="statement lines")

    posted = [t for t in txns if t.get("match_status") == "posted" or t.get("posted_journal_id")]
    decided = [t for t in txns if t.get("match_status") in ("matched", "ignored")]
    reconciled = [t for t in txns if t.get("reconciliation_id")]

    if posted or decided or reconciled:
        parts = []
        if posted:
            parts.append(f"{len(posted)} already posted to the ledger")
        if reconciled:
            parts.append(f"{len(reconciled)} in a completed reconciliation")
        if decided:
            parts.append(f"{len(decided)} matched or ignored")
        raise HTTPException(
            status_code=422,
            detail=("This statement can no longer be removed as a mis-import: "
                    + ", ".join(parts) + ". A statement lines have been posted "
                    "off is the voucher for those entries (Companies Act "
                    "s. 128(5)) — reverse the journals and unmatch the lines "
                    "first, or leave it and import the right file alongside it."))

    # The WHOLE statement and every line, before either goes — the log is what
    # is immutable, not the row (migrations 275/276's rule for a journal).
    log_event(
        current_user["firm_id"], "bank_statement", statement_id, "delete",
        actor_id=current_user.get("auth_user_id"), actor_email=current_user.get("email"),
        old_data=dict(statement),
        metadata={"transactions": txns, "transaction_count": len(txns)},
    )

    # bank_transactions FK to bank_statements ON DELETE CASCADE (migration 006),
    # so the lines go with the header; deleted explicitly first so a database
    # without the cascade cannot leave them orphaned and still matchable.
    privileged_for(db).table("bank_transactions").delete().eq(
        "firm_id", current_user["firm_id"]).eq("statement_id", statement_id).execute()
    privileged_for(db).table("bank_statements").delete().eq(
        "firm_id", current_user["firm_id"]).eq("id", statement_id).execute()

    return {
        "statement_id": statement_id,
        "deleted": True,
        "transactions_removed": len(txns),
    }
