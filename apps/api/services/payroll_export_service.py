"""A client's payroll as an export of its own (POST-A-205, slice 6).

Payroll is the most sensitive data the product holds: what each person earns, their PAN, bank account and family's rent. So it is never in a file somebody took for
the books, it asks the payroll permission beside the export's own, and it says at the top what it is. The build is the books' own
(`client_books_export_service.build`), given the payroll tables; the papers kept with employees and the salary TDS certificates are added beside it by
`documents_export_service`, because they are payroll and not the client's documents.
"""
from __future__ import annotations

from services import export_sections
from services.client_books_export_service import _EVERY_ROW, Plan

TIERS = {"payroll": "payroll (employees, runs, payslips, declarations, statutory payments and returns)"}

PLAN = Plan(
    title="PAYROLL EXPORT", schema="practicesync-payroll-export/1", sections=export_sections.PAYROLL, tiers=TIERS,
    scope=f"One client's payroll, every month. It names every employee with what they earn, their PAN and their bank account: keep it as you would a salary register. {_EVERY_ROW}",
    not_included=(
        "Only the files listed in manifest.json are here. Any other record in the product is not, whether or not it is named below.",
        "The books: a payroll run's own entries are journal entries, in the books export (payroll_runs.csv names them in journal_entry_id).",
        "A secret that opens an employee's portal: the invitation codes are never exported.",
        "Payslips, Form 16 and the returns as PDF or upload files: those are made on the payroll screens from these same figures.",
        "What was filed on the EPFO, ESIC or income-tax portals: a return here is the one the product prepared and the CA recorded.",
    ),
    references=("any journal_entry_id (the entries are in the books export)", "any column naming a member of the practice (those are in the whole firm's books export)"),
    nothing_for_them="You are blocked from payroll for this firm, so there is nothing this export may hand you.")
