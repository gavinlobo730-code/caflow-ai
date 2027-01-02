"""What each obligation on the compliance calendar is called on a screen (POST-A-687).

The calendar stores a stable key per obligation (`compliance_records.obligation_type`: "GSTR1", "TDS_SALARY_DEPOSIT"), and the
generator deduplicates on it, so it is never renamed. Screens showed the key itself ("GSTR3B", "TDS_SALARY_DEP…", "ESI_DEPOSIT",
seen on the demo company on 7-12-2026 IST) where a CA expects "GSTR-3B" or "TDS deposit — salaries". This is the one list of names,
served by `GET /api/compliance/obligation-names`, so every screen says the same; a test fails a key the generator can write that has
no name here.

The names say WHAT the obligation is and nothing about its form NUMBER where that number changed: the TDS statements were renumbered
from FY 2026-27 (24Q is 138, 26Q is 140, 27Q is 144, 27EQ is 143; `domain/tds/vocabulary.py`), and a row's own `period_label`
already carries the number of its year.
"""
from __future__ import annotations

OBLIGATION_NAMES: dict[str, str] = {
    "GSTR1": "GSTR-1",
    "GSTR3B": "GSTR-3B",
    "GSTR9": "GSTR-9",
    "GSTR9C": "GSTR-9C",
    "CMP08": "CMP-08",
    "GSTR4": "GSTR-4",
    "GSTR5": "GSTR-5",
    "GSTR6": "GSTR-6",
    "GSTR7": "GSTR-7",
    "GSTR8": "GSTR-8",
    "PMT06": "PMT-06 payment",
    "ITR": "Income-tax return",
    "ITR_E_VERIFICATION": "Income-tax return: verify it",
    "ADVANCE_TAX": "Advance tax",
    "TAX_AUDIT": "Tax audit report",
    "TDS": "TDS",
    "TDS24Q": "TDS statement — salaries",
    "TDS26Q": "TDS statement — other payments to residents",
    "TDS27Q": "TDS statement — payments to non-residents",
    "TDS27EQ": "TCS statement",
    "TDS_SALARY_DEPOSIT": "TDS deposit — salaries",
    "TDS_NON_SALARY_DEPOSIT": "TDS deposit — other payments",
    "TCS_DEPOSIT": "TCS deposit — collected from buyers",
    "TDS_CHALLAN_STATEMENT": "TDS on property, rent and large payments (Form 141)",
    "EPF_DEPOSIT": "EPF contribution",
    "ESI_DEPOSIT": "ESI contribution",
    "ESI_FORM_8B": "ESI Form 8B return",
    "LABOUR_ANNUAL_RETURN": "Labour annual return (Form XXIII)",
    "PT_MH_DEPOSIT": "Professional tax, Maharashtra (monthly)",
    "PT_MH_YEARLY_DEPOSIT": "Professional tax, Maharashtra (yearly)",
    "PT_KA_DEPOSIT": "Professional tax, Karnataka",
    "PT_KA_RETURN": "Professional tax return, Karnataka",
    "PT_WB_DEPOSIT": "Professional tax, West Bengal",
    "PT_TN_CHENNAI_DEPOSIT": "Professional tax, Greater Chennai",
    "PT_WB_RETURN": "Professional tax return, West Bengal",
    "PT_JH_DEPOSIT": "Professional tax, Jharkhand (quarterly)",
    "PT_MP_DEPOSIT": "Professional tax, Madhya Pradesh",
    "PT_MP_RETURN": "Professional tax return, Madhya Pradesh",
    "PT_PB_RETURN": "Professional tax return, Punjab",
    "PT_TR_DEPOSIT": "Professional tax, Tripura",
    "PT_AS_DEPOSIT": "Professional tax, Assam",
    "PT_GJ_DEPOSIT": "Professional tax, Gujarat",
    "PT_GJ_QUARTERLY_DEPOSIT": "Professional tax, Gujarat (quarterly)",
    "PT_KL_DEPOSIT": "Professional tax, Kerala (half-yearly)",
    "PT_TG_DEPOSIT": "Professional tax, Telangana",
    "LWF_MH_DEPOSIT": "Labour Welfare Fund, Maharashtra",
    "LWF_KA_DEPOSIT": "Labour Welfare Fund, Karnataka",
    # A State whose amounts the firm recorded itself (POST-B-159).
    "LWF_AP_DEPOSIT": "Labour Welfare Fund, Andhra Pradesh",
    "LWF_CG_DEPOSIT": "Labour Welfare Fund, Chhattisgarh",
    "LWF_CH_DEPOSIT": "Labour Welfare Fund, Chandigarh",
    "LWF_DL_DEPOSIT": "Labour Welfare Fund, Delhi",
    "LWF_GA_DEPOSIT": "Labour Welfare Fund, Goa",
    "LWF_GJ_DEPOSIT": "Labour Welfare Fund, Gujarat",
    "LWF_HR_DEPOSIT": "Labour Welfare Fund, Haryana",
    "LWF_KL_DEPOSIT": "Labour Welfare Fund, Kerala",
    "LWF_MP_DEPOSIT": "Labour Welfare Fund, Madhya Pradesh",
    "LWF_OD_DEPOSIT": "Labour Welfare Fund, Odisha",
    "LWF_PB_DEPOSIT": "Labour Welfare Fund, Punjab",
    "LWF_TG_DEPOSIT": "Labour Welfare Fund, Telangana",
    "LWF_TN_DEPOSIT": "Labour Welfare Fund, Tamil Nadu",
    "LWF_WB_DEPOSIT": "Labour Welfare Fund, West Bengal",
    "MCA_ADT1": "Form ADT-1",
    "MCA_AOC4": "Form AOC-4",
    "MCA_MGT7": "Form MGT-7",
    "LLP_FORM_8": "LLP Form 8",
    "LLP_FORM_11": "LLP Form 11",
}


def name_of(obligation_type: str | None) -> str:
    """The obligation's name, or its key where none is held (so nothing is shown blank)."""
    key = str(obligation_type or "")
    return OBLIGATION_NAMES.get(key, key)
