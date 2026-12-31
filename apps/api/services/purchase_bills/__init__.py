"""A client's purchase bills, one module per part of the work. `routers/purchase_bills.py` reads the request, asks who may, calls one of these and wraps the answer.

    bill_scope          who may reach a bill, and which client's it is
    bill_likeness       a bill that may be a second copy of one already held, and what a supplier's earlier bills say
    bill_tds            what a bill withholds, and the TDS register kept in step with it
    bill_dates          the day a bill is booked on, and the time left for its credit (CGST Act s.16(4))
    bill_figures        a line's value and tax, and the bill's totals in rupees
    bill_creation       a bill made, one or many
    bill_edits          a draft changed or deleted
    bill_receipt        a bill received or cancelled, with its ledger entry
    bill_reads          bills listed and opened
    bill_from_papers    a draft made from a document or from GSTR-2B
    landed_costs        what else the goods on a bill cost to get here
"""
