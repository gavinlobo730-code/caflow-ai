"""Income tax, one module per part of the work. `routers/income_tax.py` reads the request, asks who may, calls one of these and wraps the answer. The tax itself is
worked in `domain/income_tax/`.

    return_working        the tax on a year's income, and which years can be worked
    audit_and_regime      whether an audit is owed (s.44AB), and which regime applies (s.115BAC)
    gains_register        capital gains worked and kept, and the claims made against them
    advance_tax_desk      advance tax, its interest, and the income nobody could foresee
    late_interest_desk    interest under ss.234A and 234B
    presumptive_desk      presumptive income (ss.44AD, 44ADA, 44AE)
    own_tax_challans      tax paid before the return is filed (s.140A)
    depreciation_desk     depreciation under s.32, block by block
    other_deductions      s.80JJAA, and what s.43B(h) adds back
    tax_audit_desk        profit per the books down to taxable income, and FORM 3CD

WHICH CLIENT OF THE DATABASE. `_db` in these modules is the server's own (`db_provider.service_db`): a signed-in session holds no write on the capital gains and
advance tax registers, and every
route has asked its permission and its client before it calls.
"""
