"""Banking and reconciliation routes.

Each route reads the request, asks who may (`rbac`), calls `services/banking/` and wraps the answer. Nothing is worked out here and no table is read
here (POST-A-039); `services/banking/__init__.py` says which module holds what. A draft is a proposal: nothing reaches the ledger without a person's click
or a rule a person marked trusted.
"""

from fastapi import APIRouter, Depends, Path, Query, UploadFile, File, Form
from typing import Annotated, Optional
from models.answers import answers
from models.banking_answers import BankLineCostCentre
from models.common import api_response
from services.audit_service import audited
from core.list_window import MAX_LIST_LIMIT
from models.banking import (
    BankAccountIn, BankAccountUpdateIn, TransactionAccountIn, MatchingRuleIn, MatchingRuleUpdateIn, MatchIn, BankMatchMultiIn, BankCostCentreIn,
    BankMemoIn, BankSplitsIn, BankPayeeIn, ForeignBankEntryIn, ReturnedChequeIn, BankTransferPairIn, BankBatchIn, BankAttachmentIn,
    BankAttachmentRemoveIn, ReconciliationCreateIn, ReconciliationUpdateIn, ReconciliationAdjustmentIn, ReconcileItemsIn, ReconciliationReopenIn,
    EntriesRedraftIn, EntriesPassReadyIn, PassEntryIn, BankTieIn,
)
from core.permissions import rbac
from services.banking import bank_account_desk, entry_desk, line_desk, line_papers, reconciliation_desk, rule_desk, statement_desk


# EVERY banking route also asks `banking:read`, and asks it FIRST (a router-level dependency runs before a route's own). Migration 524 makes
# the database answer ZERO ROWS to a person whose Banking read a Partner has blocked; the services below read with the API's privileged
# client since POST-A-339 (no row security, so the door is now the ONLY place this tier is asked: this dependency and each route's own).
# Before that they read under the caller's own sign-in, and a person left with `banking:write` or `banking:approve` and no read passed
# their route's guard and then met a 404, a "0 changed" that read as success, or (on an insert, which asks for the new row back and so
# meets the read policy too) a database refusal worded as a server fault. Refusing at the door says what is wrong, in the words every
# other refusal uses (POST-A-219's finalise-tier rule for payroll is the precedent).
# `tests/test_a_banking_route_also_asks_for_banking_read.py` holds it over the route table.
router = APIRouter(prefix="/api/banking", tags=["banking"], dependencies=[Depends(rbac("banking", "read"))])


# ─── Bank Accounts ────────────────────────────────────────────────────────────

@router.get("/account-types")
def list_bank_account_types(
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The kinds of bank account this product supports, and what each one is."""
    return api_response(True, bank_account_desk.list_bank_account_types(current_user=current_user))


@router.get("/accounts")
def list_bank_accounts(
    client_id: str = Query(...),
    # A bare default, not Query(False, ...): the routers in this codebase are also
    # called directly from tests, and a Query() instance is truthy — which would
    # silently return deactivated accounts to every caller that omitted the flag.
    include_inactive: bool = False,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The client's bank accounts, active only unless asked otherwise."""
    return api_response(True, bank_account_desk.list_bank_accounts(client_id=client_id, include_inactive=include_inactive, current_user=current_user))


@router.get("/accounts/ledger-choices")
def bank_ledger_choices(
    client_id: str = Query(...),
    account_id: Optional[str] = Query(None, description="The account being edited: its own ledger stays on the list"),
    bank_name: str = Query("", description="With account_no, names the ledger a new account would get"),
    account_no: str = Query(""),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The ledgers a bank account of this client may be linked to, and the name a new one would be given (POST-A-492)."""
    return api_response(True, bank_account_desk.bank_ledger_choices(client_id=client_id, account_id=account_id, bank_name=bank_name,
                                                                    account_no=account_no, current_user=current_user))


@router.post("/accounts")
def create_bank_account(
    data: BankAccountIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    return api_response(True, bank_account_desk.create_bank_account(data=data, current_user=current_user))


@router.patch("/accounts/{account_id}")
def update_bank_account(
    account_id: str,
    data: BankAccountUpdateIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    return api_response(True, bank_account_desk.update_bank_account(account_id=account_id, data=data, current_user=current_user))


@router.get("/accounts/deletable")
def bank_accounts_deletable(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Which of the client's bank accounts can be permanently deleted, and what is stopping the rest."""
    return api_response(True, bank_account_desk.bank_accounts_deletable(client_id=client_id, current_user=current_user))


@router.delete("/accounts/{account_id}")
def delete_bank_account(
    account_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Permanently delete a bank account that has no footprint."""
    return api_response(True, bank_account_desk.delete_bank_account(account_id=account_id, current_user=current_user))


@router.post("/statements/upload")
def upload_statement(
    file: UploadFile = File(...),
    client_id: str = Form(...),
    bank_name: str = Form("Bank"),
    account_number: Optional[str] = Form(None),
    # REQUIRED (BANK-22) — see tests/test_a_statement_belongs_to_a_bank_account.py for why an
    # unlinked statement is a statement nothing downstream can place.
    bank_account_id: str = Form(...),
    column_mapping: Optional[str] = Form(None),
    save_mapping: bool = Form(False),
    opening_balance_paise: Optional[int] = Form(None),
    closing_balance_paise: Optional[int] = Form(None),
    allow_vision: bool = Form(False),
    acknowledge_totals_mismatch: Optional[str] = Form(None),
    # The password of a LOCKED PDF (accounting-23). A FORM field and never a query
    # parameter: a query string is written to every access log between the
    # browser and this process, a multipart body is not. It is passed to the one
    # open of this file and nowhere else — not stored, not logged, not in any
    # message, not sent to a model. See normalizer.PdfPasswordError.
    # `Annotated[..., Form()] = None` and NOT `Form(None)`: a route called as a
    # function (the suites do) gets a `Form(None)` default as the Form OBJECT —
    # truthy, and not a password — which the PDF library then tried to use as one.
    pdf_password: Annotated[Optional[str], Form()] = None,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Upload a CSV/XLSX/PDF/OFX bank statement, or a scan of one."""
    return api_response(True, statement_desk.upload_statement(file=file, client_id=client_id, bank_name=bank_name, account_number=account_number,
                                                              bank_account_id=bank_account_id, column_mapping=column_mapping,
                                                              save_mapping=save_mapping, opening_balance_paise=opening_balance_paise,
                                                              closing_balance_paise=closing_balance_paise, allow_vision=allow_vision,
                                                              acknowledge_totals_mismatch=acknowledge_totals_mismatch, pdf_password=pdf_password,
                                                              current_user=current_user))


# ─── Statement column mapping (audit Tier 3.2) ───────────────────────────────

@router.post("/statements/inspect")
def inspect_statement_file(
    file: UploadFile = File(...),
    client_id: str = Form(...),
    bank_account_id: Optional[str] = Form(None),
    pdf_password: Annotated[Optional[str], Form()] = None,      # accounting-23 — see upload_statement
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Show a statement's header row and first rows so a CA can map the columns."""
    return api_response(True, statement_desk.inspect_statement_file(file=file, client_id=client_id, bank_account_id=bank_account_id,
                                                                    pdf_password=pdf_password, current_user=current_user))


@router.post("/statements/preview")
def preview_statement_with_mapping(
    file: UploadFile = File(...),
    client_id: str = Form(...),
    column_mapping: str = Form(...),
    pdf_password: Annotated[Optional[str], Form()] = None,      # accounting-23 — see upload_statement
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Parse with the CA's mapping and show what it produces — WITHOUT importing."""
    return api_response(True, statement_desk.preview_statement_with_mapping(file=file, client_id=client_id, column_mapping=column_mapping,
                                                                            pdf_password=pdf_password, current_user=current_user))


@router.get("/statements/column-mappings")
def list_column_mappings(
    client_id: Optional[str] = Query(None),
    bank_account_id: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=MAX_LIST_LIMIT),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Saved column mappings, so a CA can see and correct what a bank taught us: a window of the newest, and whether older exist."""
    return api_response(True, statement_desk.list_column_mappings(client_id=client_id, bank_account_id=bank_account_id, limit=limit,
                                                                  current_user=current_user))


@router.delete("/statements/column-mappings/{mapping_id}")
@audited("bank_statement_column_mapping", "delete")
def delete_column_mapping(
    mapping_id: str = Path(...),
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Forget a mapping."""
    return api_response(True, statement_desk.delete_column_mapping(mapping_id=mapping_id, current_user=current_user))


@router.get("/statements")
def list_statements(
    client_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("banking", "read")),
):
    return api_response(True, statement_desk.list_statements(client_id=client_id, current_user=current_user))


@router.delete("/statements/{statement_id}")
def delete_statement(
    statement_id: str = Path(...),
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Undo a mis-imported statement (BANK-06)."""
    return api_response(True, statement_desk.delete_statement(statement_id=statement_id, current_user=current_user))


# ─── Transactions ─────────────────────────────────────────────────────────────

@router.get("/transactions")
def list_transactions(
    statement_id: Optional[str] = Query(None),
    client_id: Optional[str] = Query(None),
    match_status: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    min_amount_paise: Optional[int] = Query(None),
    max_amount_paise: Optional[int] = Query(None),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """List bank transactions with date / amount / account filters (B.1, Part E)."""
    return api_response(True, line_desk.list_transactions(statement_id=statement_id, client_id=client_id, match_status=match_status,
                                                          date_from=date_from, date_to=date_to, min_amount_paise=min_amount_paise,
                                                          max_amount_paise=max_amount_paise, current_user=current_user))


@router.get("/worth-a-look")
def worth_a_look(
    client_id: str = Query(..., description="The client whose bank is being reviewed."),
    from_date: str = Query(..., description="Period start, YYYY-MM-DD. REQUIRED."),
    to_date: str = Query(..., description="Period end, YYYY-MM-DD. REQUIRED."),
    bank_account_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Posted bank lines carrying a reason for a partner to look, worst first."""
    return api_response(True, line_desk.worth_a_look(client_id=client_id, from_date=from_date, to_date=to_date, bank_account_id=bank_account_id,
                                                     current_user=current_user))


# ─── Bank register (Tier 1.1) ────────────────────────────────────────────────

@router.get("/register")
def bank_register(
    bank_account_id: str = Query(..., description="The bank account to show the register for"),
    client_id: Optional[str] = Query(None),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    status: str = Query("all", pattern="^(all|uncleared|pending|reconciled|unposted)$"),
    q: Optional[str] = Query(None, description="Search narration, reference or category"),
    sort: str = Query("date", pattern="^(date|amount|description|balance|cleared)$"),
    desc: bool = Query(False),
    limit: int = Query(200, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The ledger view of ONE bank account: every line the bank sent, in bank order, with the running balance after each and its cleared status."""
    return api_response(True, line_desk.bank_register(bank_account_id=bank_account_id, client_id=client_id, date_from=date_from, date_to=date_to,
                                                      status=status, q=q, sort=sort, desc=desc, limit=limit, offset=offset,
                                                      current_user=current_user))


@router.get("/transactions/{txn_id}/candidate-search")
def transaction_candidate_search(
    txn_id: str,
    q: Optional[str] = Query(None, max_length=120),
    date_from: Optional[str] = Query(None),
    date_to: Optional[str] = Query(None),
    min_amount_paise: Optional[int] = Query(None, ge=0),
    max_amount_paise: Optional[int] = Query(None, ge=0),
    entity_type: Optional[str] = Query(None, max_length=40),
    party_id: Optional[str] = Query(None, max_length=64),
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Find other matches (B.1.6) — the candidate list with the amount band lifted."""
    return api_response(True, line_desk.transaction_candidate_search(txn_id=txn_id, q=q, date_from=date_from, date_to=date_to,
                                                                     min_amount_paise=min_amount_paise, max_amount_paise=max_amount_paise,
                                                                     entity_type=entity_type, party_id=party_id, limit=limit, offset=offset,
                                                                     current_user=current_user))


@router.post("/transactions/{txn_id}/match")
def match_transaction(
    txn_id: str,
    data: MatchIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Accept a suggestion / manually link a transaction to an entity (B.2.5)."""
    return api_response(True, line_desk.match_transaction(txn_id=txn_id, data=data, current_user=current_user))


@router.post("/transactions/{txn_id}/unmatch")
def unmatch_transaction(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Reject a suggestion / clear a manual match (B.2.5)."""
    return api_response(True, line_desk.unmatch_transaction(txn_id=txn_id, current_user=current_user))


@router.post("/transactions/{txn_id}/undo")
def undo_transaction(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Put a posted transaction back in the queue."""
    return api_response(True, line_desk.undo_transaction(txn_id=txn_id, current_user=current_user))


@router.post("/transactions/{txn_id}/match-multi")
def match_transaction_multi(
    txn_id: str,
    data: BankMatchMultiIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Multi-invoice bank allocation: match ONE bank transaction to MULTIPLE sales invoices (a credit transaction) or purchase bills (a debit transaction) in
    a single settlement."""
    return api_response(True, line_desk.match_transaction_multi(txn_id=txn_id, data=data, current_user=current_user))


@router.get("/transactions/{txn_id}/entries-that-moved-it")
def tie_candidates(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The ledger entries already in the books that this bank line could be (POST-A-660): a salary payment, an asset paid for, a journal."""
    return api_response(True, line_desk.tie_candidates(txn_id=txn_id, current_user=current_user))


@router.post("/transactions/{txn_id}/tie")
def tie_transaction(
    txn_id: str,
    data: BankTieIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Tie this bank line to the ledger entry that already moved the bank for it (POST-A-660)."""
    return api_response(True, line_desk.tie_transaction(txn_id=txn_id, data=data, current_user=current_user))


@router.patch("/transactions/{txn_id}")
def set_transaction_account(
    txn_id: str,
    data: TransactionAccountIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Map a transaction to a GL account (status → matched)."""
    return api_response(True, line_desk.set_transaction_account(txn_id=txn_id, data=data, current_user=current_user))


@router.post("/transactions/{txn_id}/ignore")
def ignore_transaction(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    return api_response(True, line_desk.ignore_transaction(txn_id=txn_id, current_user=current_user))


@router.post("/transactions/{txn_id}/unignore")
def unignore_transaction(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Undo an ignore — the transaction returns to the work queue."""
    return api_response(True, line_desk.unignore_transaction(txn_id=txn_id, current_user=current_user))


# ─── Posting Engine (B.3) ─────────────────────────────────────────────────────

@router.post("/transactions/batch-exclude")
def batch_exclude(
    data: BankBatchIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Exclude several transactions at once (Tier 1.7)."""
    return api_response(True, line_desk.batch_exclude(data=data, current_user=current_user))


@router.post("/transactions/batch-include")
def batch_include(
    data: BankBatchIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Bring several excluded transactions back into the queue (Tier 1.7)."""
    return api_response(True, line_desk.batch_include(data=data, current_user=current_user))


@router.get("/transactions/{txn_id}/attachments")
def list_transaction_attachments(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Supporting documents on a bank transaction (Tier 1.8)."""
    return api_response(True, line_papers.list_transaction_attachments(txn_id=txn_id, current_user=current_user))


@router.post("/transactions/{txn_id}/attachments")
def add_transaction_attachment(
    txn_id: str,
    data: BankAttachmentIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Attach a receipt, invoice or cheque image to a bank line (Tier 1.8)."""
    return api_response(True, line_papers.add_transaction_attachment(txn_id=txn_id, data=data, current_user=current_user))


@router.post("/transactions/{txn_id}/attachments/remove")
def remove_transaction_attachment(
    txn_id: str,
    data: BankAttachmentRemoveIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Detach a document."""
    return api_response(True, line_papers.remove_transaction_attachment(txn_id=txn_id, data=data, current_user=current_user))


@router.post("/transactions/{txn_id}/transfer-pair")
def pair_transfer(
    txn_id: str,
    data: BankTransferPairIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Confirm that two bank lines are one transfer (Tier 1.5)."""
    return api_response(True, line_desk.pair_transfer(txn_id=txn_id, data=data, current_user=current_user))


@router.delete("/transactions/{txn_id}/transfer-pair")
def unpair_transfer(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Undo a transfer pairing."""
    return api_response(True, line_desk.unpair_transfer(txn_id=txn_id, current_user=current_user))


@router.put("/transactions/{txn_id}/payee")
def set_transaction_payee(
    txn_id: str,
    data: BankPayeeIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Name who the money went to or came from (Tier 1.3)."""
    return api_response(True, line_desk.set_transaction_payee(txn_id=txn_id, data=data, current_user=current_user))


@router.post("/accounts/{bank_account_id}/foreign-entries/preview")
def preview_foreign_entry(
    bank_account_id: str,
    data: ForeignBankEntryIn,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """What recording this transaction on a foreign-currency account would post (POST-A-617)."""
    return api_response(True, line_desk.preview_foreign_entry(bank_account_id=bank_account_id, data=data, current_user=current_user))


@router.post("/accounts/{bank_account_id}/foreign-entries")
def record_foreign_entry(
    bank_account_id: str,
    data: ForeignBankEntryIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Record one transaction on a foreign-currency account at the day's rate, with the exchange difference where rupees moved on the other side (POST-A-617;
    AS 11, paragraphs 9 and 13)."""
    return api_response(True, line_desk.record_foreign_entry(bank_account_id=bank_account_id, data=data, current_user=current_user))


@router.get("/transactions/{txn_id}/returned-cheque-candidates", dependencies=[Depends(rbac("accounting", "read"))])
def returned_cheque_candidates(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The cheques this statement line could be the return of (POST-B-234)."""
    return api_response(True, line_desk.returned_cheque_candidates(txn_id=txn_id, current_user=current_user))


@router.post("/transactions/{txn_id}/returned-cheque", dependencies=[Depends(rbac("accounting", "approve"))])
def record_returned_cheque(
    txn_id: str,
    data: ReturnedChequeIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """This line is the bank returning a cheque (POST-B-234): undo the receipt or payment on the line's day and tie the line to the entry that undid it."""
    return api_response(True, line_desk.record_returned_cheque(txn_id=txn_id, data=data, current_user=current_user))


@router.put("/transactions/{txn_id}/memo")
def set_transaction_memo(
    txn_id: str,
    data: BankMemoIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Keep the CA's own words beside the bank's, and say whether the voucher takes them (POST-B-229)."""
    return api_response(True, line_desk.set_transaction_memo(txn_id=txn_id, data=data, current_user=current_user))


@router.put("/transactions/{txn_id}/cost-centre", responses=answers(BankLineCostCentre))
def set_bank_transaction_cost_centre(
    txn_id: str,
    data: BankCostCentreIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Say which cost centre the other side of a bank line belongs to, before the line is passed (POST-A-965)."""
    return api_response(True, line_desk.set_bank_transaction_cost_centre(txn_id=txn_id, data=data, current_user=current_user))


@router.get("/transactions/{txn_id}/splits")
def get_transaction_splits(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """A transaction's split allocation, plus what is still unallocated (Tier 1.2)."""
    return api_response(True, line_desk.get_transaction_splits(txn_id=txn_id, current_user=current_user))


@router.put("/transactions/{txn_id}/splits")
def replace_transaction_splits(
    txn_id: str,
    data: BankSplitsIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Allocate one bank line across several GL accounts (Tier 1.2)."""
    return api_response(True, line_desk.replace_transaction_splits(txn_id=txn_id, data=data, current_user=current_user))


@router.get("/gst-facts")
def gst_facts_vocabulary(current_user: dict = Depends(rbac("banking", "read"))):
    """What the posting drawer offers for a bank line that carries GST (POST-A-615): the clauses of CGST Act s.17(5), each in the Act's words, and GSTR-3B
    Table 3.2's three recipients."""
    return api_response(True, line_desk.gst_facts_vocabulary(current_user=current_user))


@router.get("/entries")
def list_entries(
    client_id: str = Query(...),
    state: str = Query("to_do", pattern=entry_desk._ENTRY_STATES),
    bank_account_id: Optional[str] = Query(None),
    # 1000, not 200: DataTable's shared "rows per page" control
    # (components/ui/data-table.tsx PAGE_SIZES) offers up to 1000, and this
    # was the one screen capped below that. Picking 1000 in the Entries
    # toolbar sent limit=1000 straight into a 422 "Input should be less than
    # or equal to 200" — a plain validation error, but the screen has no
    # request-level error copy, so it rendered as the same "Something went
    # wrong" card a real 500 does. The other server-paged screen
    # (GET /accounting/ledger) already allows 1000; this endpoint's per-row
    # work (kind_for, narration parsing, one chunked splits query, GST
    # eligibility) is no heavier, so there is no reason for a lower ceiling.
    limit: int = Query(50, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    q: Optional[str] = Query(None, max_length=200),
    # D19. Not a ninth `state`: a flagged line is `passed`, so this is a
    # question ABOUT a passed line rather than a state it can be in, and the
    # service replaces the state filter rather than ANDing with it — see
    # list_entries, where the reason lives.
    tds_pending: bool = Query(False),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """One page of entries in a state, with the total."""
    return api_response(True, entry_desk.list_entries(client_id=client_id, state=state, bank_account_id=bank_account_id, limit=limit, offset=offset,
                                                      q=q, tds_pending=tds_pending, current_user=current_user))


@router.get("/entries/counts")
def entry_counts(
    client_id: str = Query(...),
    bank_account_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """One number per state, plus undrafted (the screen redrafts while it is non-zero) and trusted_pending (the screen passes these with a progress bar)."""
    return api_response(True, entry_desk.entry_counts(client_id=client_id, bank_account_id=bank_account_id, current_user=current_user))


@router.get("/unmatched-count")
def unmatched_count(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """How many of the client's bank lines have no match yet (`match_status` is `unmatched`), over every account: the figure on the accounting dashboard's
    "Unmatched Bank Txns" tile."""
    return api_response(True, entry_desk.unmatched_count(client_id=client_id, current_user=current_user))


@router.get("/entries/{txn_id}")
def get_entry(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The one line the CA opened: the row, live document candidates, the payee's history with its evidence, and any transfer counterpart."""
    return api_response(True, entry_desk.get_entry(txn_id=txn_id, current_user=current_user))


@router.post("/entries/redraft")
def redraft_entries(
    data: EntriesRedraftIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Propose for one chunk of open lines and say how many remain."""
    return api_response(True, entry_desk.redraft_entries(data=data, current_user=current_user))


@router.post("/entries/pass-ready")
def pass_ready_entries(
    data: EntriesPassReadyIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """One chunk of "Pass N ready"."""
    return api_response(True, entry_desk.pass_ready_entries(data=data, current_user=current_user))


@router.post("/transactions/{txn_id}/pass")
def pass_entry(
    txn_id: str,
    data: Optional[PassEntryIn] = None,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Pass ONE line: apply THE DRAFT ON THE ROW and post it through the one posting path."""
    return api_response(True, entry_desk.pass_entry(txn_id=txn_id, data=data, current_user=current_user))


@router.post("/transactions/{txn_id}/tds-decision/resolve")
def resolve_tds_decision(
    txn_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Record that a person answered the withholding question on this line."""
    return api_response(True, entry_desk.resolve_tds_decision(txn_id=txn_id, current_user=current_user))


# ─── Reconciliation Engine (B.4) ──────────────────────────────────────────────

@router.post("/reconciliations")
def create_reconciliation(
    data: ReconciliationCreateIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Open a reconciliation session for a bank account + statement period (B.4.1)."""
    return api_response(True, reconciliation_desk.create_reconciliation(data=data, current_user=current_user))


@router.get("/reconciliations")
def list_reconciliations(
    client_id: Optional[str] = Query(None),
    bank_account_id: Optional[str] = Query(None),
    current_user: dict = Depends(rbac("banking", "read")),
):
    return api_response(True, reconciliation_desk.list_reconciliations(client_id=client_id, bank_account_id=bank_account_id,
                                                                       current_user=current_user))


@router.get("/reconciliations/opening-suggestion")
def reconciliation_opening_suggestion(
    client_id: str = Query(...),
    bank_account_id: str = Query(...),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Where a new reconciliation for this account should start (B.4.1)."""
    return api_response(True, reconciliation_desk.reconciliation_opening_suggestion(client_id=client_id, bank_account_id=bank_account_id,
                                                                                    current_user=current_user))


@router.get("/reconciliations/{recon_id}")
def get_reconciliation(
    recon_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Session header + live tie-out summary + counts."""
    return api_response(True, reconciliation_desk.get_reconciliation(recon_id=recon_id, current_user=current_user))


@router.patch("/reconciliations/{recon_id}")
def update_reconciliation(
    recon_id: str,
    data: ReconciliationUpdateIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Adjust the opening/closing balance (rejected once completed)."""
    return api_response(True, reconciliation_desk.update_reconciliation(recon_id=recon_id, data=data, current_user=current_user))


@router.get("/reconciliations/{recon_id}/brs")
def reconciliation_statement(
    recon_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The two-sided Bank Reconciliation Statement (BANK-04)."""
    return api_response(True, reconciliation_desk.reconciliation_statement(recon_id=recon_id, current_user=current_user))


@router.put("/reconciliations/{recon_id}/adjustment")
def set_reconciliation_adjustment(
    recon_id: str,
    data: ReconciliationAdjustmentIn,
    current_user: dict = Depends(rbac("banking", "approve")),
):
    """Record — or clear — the documented difference the reconciled lines do not explain."""
    return api_response(True, reconciliation_desk.set_reconciliation_adjustment(recon_id=recon_id, data=data, current_user=current_user))


@router.post("/reconciliations/{recon_id}/reconcile")
def reconcile_items(
    recon_id: str,
    data: ReconcileItemsIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Manually reconcile posted transactions — explicit human confirmation (B.4.2)."""
    return api_response(True, reconciliation_desk.reconcile_items(recon_id=recon_id, data=data, current_user=current_user))


@router.post("/reconciliations/{recon_id}/unreconcile")
def unreconcile_items(
    recon_id: str,
    data: ReconcileItemsIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Manually unreconcile transactions (B.4.2)."""
    return api_response(True, reconciliation_desk.unreconcile_items(recon_id=recon_id, data=data, current_user=current_user))


@router.post("/reconciliations/{recon_id}/complete")
def complete_reconciliation(
    recon_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Finalize the reconciliation."""
    return api_response(True, reconciliation_desk.complete_reconciliation(recon_id=recon_id, current_user=current_user))


@router.post("/reconciliations/{recon_id}/preview")
def preview_reconciliation(
    recon_id: str,
    data: ReconcileItemsIn,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The tie-out as if these transactions were also reconciled (B.4 / 2.4)."""
    return api_response(True, reconciliation_desk.preview_reconciliation(recon_id=recon_id, data=data, current_user=current_user))


@router.get("/reconciliations/{recon_id}/history")
def reconciliation_history(
    recon_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Every certification this session has carried, newest first (B.4 / 2.7)."""
    return api_response(True, reconciliation_desk.reconciliation_history(recon_id=recon_id, current_user=current_user))


@router.get("/reconciliations/{recon_id}/report.pdf")
def reconciliation_report_pdf(
    recon_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """The reconciliation statement as a PDF (B.4 / 2.6)."""
    return reconciliation_desk.reconciliation_report_pdf(recon_id=recon_id, current_user=current_user)


@router.post("/reconciliations/{recon_id}/reopen")
def reopen_reconciliation(
    recon_id: str,
    data: ReconciliationReopenIn,
    current_user: dict = Depends(rbac("accounting", "approve")),
):
    """Undo a completion so a certified period can be corrected."""
    return api_response(True, reconciliation_desk.reopen_reconciliation(recon_id=recon_id, data=data, current_user=current_user))


@router.get("/reconciliations/{recon_id}/report")
def reconciliation_report(
    recon_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Full backend-driven reconciliation report (B.4.4)."""
    return api_response(True, reconciliation_desk.reconciliation_report(recon_id=recon_id, current_user=current_user))


@router.get("/reconciliations/{recon_id}/report.csv")
def reconciliation_report_csv(
    recon_id: str,
    current_user: dict = Depends(rbac("banking", "read")),
):
    """CSV export of the reconciliation report (B.4.4)."""
    return reconciliation_desk.reconciliation_report_csv(recon_id=recon_id, current_user=current_user)


@router.get("/rules")
def list_rules(
    client_id: str = Query(...),
    current_user: dict = Depends(rbac("banking", "read")),
):
    """Every rule for the client — INACTIVE ONES INCLUDED."""
    return api_response(True, rule_desk.list_rules(client_id=client_id, current_user=current_user))


@router.post("/rules")
def create_rule(
    data: MatchingRuleIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    return api_response(True, rule_desk.create_rule(data=data, current_user=current_user))


@router.patch("/rules/{rule_id}")
def update_rule(
    rule_id: str,
    data: MatchingRuleUpdateIn,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Edit a rule, or toggle it with {"is_active": false}."""
    return api_response(True, rule_desk.update_rule(rule_id=rule_id, data=data, current_user=current_user))


@router.delete("/rules/{rule_id}")
def delete_rule(
    rule_id: str,
    current_user: dict = Depends(rbac("banking", "write")),
):
    """Remove a rule outright."""
    return api_response(True, rule_desk.delete_rule(rule_id=rule_id, current_user=current_user))
