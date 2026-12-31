"""A client's bank accounts and what the bank says of them, one module per part of the work. `routers/banking.py` reads the request, asks who may, calls one of
these and wraps the answer.

    bank_scope            who may reach a bank row, and which client's it is
    bank_account_desk     the accounts themselves, each with a ledger of its own
    statement_desk        a statement read, mapped, brought in and taken out
    line_desk             one line of a statement: what it settles, whose it is, how it is split
    line_papers           the papers attached to a line
    entry_desk            the work queue: a line drafted and passed to the ledger
    reconciliation_desk   a period agreed with the bank, and its certificates
    rule_desk             the rules that draft a line by its words
"""
