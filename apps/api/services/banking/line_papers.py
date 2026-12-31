"""The receipt, invoice or cheque image attached to a bank line."""

from models.banking import BankAttachmentIn, BankAttachmentRemoveIn
from services.bank_batch_service import bank_batch_service
from core import db_provider
from services.banking import bank_scope

_db = db_provider.request_db


def list_transaction_attachments(*, txn_id: str, current_user: dict):
    """Supporting documents on a bank transaction (Tier 1.8)."""
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return bank_batch_service.list_attachments(
        db, current_user["firm_id"], txn_id)


def add_transaction_attachment(*, txn_id: str, data: BankAttachmentIn, current_user: dict):
    """Attach a receipt, invoice or cheque image to a bank line (Tier 1.8).

    Either a pasted link, which must be http or https — a javascript: or data:
    URL stored here and rendered as a link is stored XSS, so the scheme
    vocabulary is closed rather than sanitised — or a file already uploaded to
    the firm's document store, by its document id. An uploaded document is
    NEVER stored as a url: the store's link is signed and expires within the
    hour, so a fresh one is minted when someone opens it.
    """
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return bank_batch_service.add_attachment(
        db, current_user["firm_id"], txn_id, data.name, data.url, data.document_id,
        actor_id=current_user.get("auth_user_id"))


# POST rather than DELETE: the URL to remove is a body, and DELETE-with-a-body
# is unevenly supported by proxies and clients. A distinct path says the same
# thing without relying on that.
def remove_transaction_attachment(*, txn_id: str, data: BankAttachmentRemoveIn, current_user: dict):
    """Detach a document. Removing one already gone is not an error — the list
    ends up in the state the caller asked for."""
    db = _db()
    bank_scope._assert_txn_scope(db, current_user, txn_id)
    return bank_batch_service.remove_attachment(
        db, current_user["firm_id"], txn_id, data.url, data.document_id,
        actor_id=current_user.get("auth_user_id"))
