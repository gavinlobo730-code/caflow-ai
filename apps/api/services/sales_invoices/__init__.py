"""A client's sales invoices, one module per part of the work. `routers/sales_invoices.py` reads the request, asks who may, calls one of these and wraps the answer.

    invoice_scope       who may reach an invoice, and which client's it is
    invoice_numbers     the number an invoice may take (CGST Rule 46(b))
    credit_terms        the days a customer has to pay, and their credit limit
    supply_treatment    which GSTR-1 table a supply is in, and whether it owes an e-way bill or an IRN
    invoice_pricing     a line's value and tax, and the invoice's totals in rupees
    line_memory         the HSN or SAC a firm uses for a description
    invoice_creation    an invoice made, one or many
    invoice_edits       a draft changed or deleted
    invoice_issue       an invoice issued or cancelled, with its ledger entry
    ledger_repair       an issued invoice with no entry, and a draft with one
    invoice_reads       invoices listed and opened
    invoice_mail        the PDF, and what was sent to the customer
"""
