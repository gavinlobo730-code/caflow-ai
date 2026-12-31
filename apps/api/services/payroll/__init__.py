"""Payroll, one module per part of the work. `routers/payroll.py` reads the request, asks who may, calls one of these and wraps the answer.

    payroll_scope       who may reach a run, an employee or a payslip, and which client's it is
    slip_engine         one month's payslip: what is paid, what is held back, and the month's income tax (IT Act s.192, 2025 Act s.392)
    contributions       provident fund and ESI on a month's wages
    pt_schedule         professional tax by State, and the rates a firm records
    slip_inputs         what a payslip is worked from: declarations, openings, another employer's salary, perquisites
    slip_gaps           what a run says it did not compute
    run_builder         a month's run: made, worked out again, deleted
    run_release         a run released, paid and reversed
    slip_reads          runs and payslips read back
    the rest            one module per screen
"""
