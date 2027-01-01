"""
R3.1a — statutory rules-as-data registry consolidation (quick wins), following
the R3.1 re-scoping audit.

Capital-gains rate migration (itr_engine.py -> statutory_rates.py) is covered
by test_itr_engine.py/test_statutory_rates.py. This file covers the
due-date-calculation consolidations:
  - gst_workspace.py's GSTR-1/GSTR-3B due dates, which used to hand-roll their
    own next-month arithmetic instead of calling services/compliance_engine.py
    (the canonical source every other GST/TDS/ITR due date already used).
  - The Companies Act AOC-4/MGT-7/ADT-1 AGM-offset days, which used to be
    hardcoded independently in both compliance_obligation_service.py's
    _roc_obligations (AOC-4/MGT-7 only) and mca_workspace.py's /calendar
    endpoint (all three) -- now both read compliance_engine.MCA_AGM_OFFSET_DAYS
    via compliance_engine.mca_due_date().

DIR-3 KYC has no computed due date anywhere, by decision (POST-A-735): Rule 12A
as substituted by G.S.R. 943(E) from 31-03-2026 asks for it by 30 June after
every third consecutive financial year and within 30 days of a change in
contact details, and does not say from which year the three are counted, so a
director's KYC due date is the one the CA records on the director.
"""
from datetime import date

from services.gst_workspace.return_desk import _gstr1_due_date, _gstr3b_due_date
from services.compliance_engine import mca_due_date, MCA_AGM_OFFSET_DAYS
from services.compliance_obligation_service import _roc_obligations


class TestGstr1Gstr3bDueDatesDelegateToComplianceEngine:
    def test_gstr1_due_11th_of_following_month(self):
        assert _gstr1_due_date("042026") == "2026-05-11"

    def test_gstr3b_due_20th_of_following_month(self):
        assert _gstr3b_due_date("042026") == "2026-05-20"

    def test_gstr1_december_period_rolls_to_january(self):
        assert _gstr1_due_date("122026") == "2027-01-11"

    def test_gstr3b_december_period_rolls_to_january(self):
        assert _gstr3b_due_date("122026") == "2027-01-20"


class TestMcaDueDatesShareOneOffsetTable:
    def test_offsets_match_companies_act_sections(self):
        assert MCA_AGM_OFFSET_DAYS == {"ADT-1": 15, "AOC-4": 30, "MGT-7": 60}

    def test_mca_due_date_adds_the_right_offset(self):
        agm = date(2026, 8, 15)
        assert mca_due_date(agm, "ADT-1") == date(2026, 8, 30)
        assert mca_due_date(agm, "AOC-4") == date(2026, 9, 14)
        assert mca_due_date(agm, "MGT-7") == date(2026, 10, 14)

    def test_roc_obligations_use_the_same_offsets(self):
        """compliance_obligation_service.py's tracked-obligation generator
        must agree with mca_workspace.py's /calendar endpoint -- both now
        read the same table, so this proves they can't drift again."""
        agm = "2026-08-15"
        specs = _roc_obligations("2025-26", agm_date=agm)
        by_type = {s["obligation_type"]: s["due_date"] for s in specs}
        assert by_type["MCA_AOC4"] == mca_due_date(date(2026, 8, 15), "AOC-4").isoformat()
        assert by_type["MCA_MGT7"] == mca_due_date(date(2026, 8, 15), "MGT-7").isoformat()


def test_the_engine_has_one_home_and_the_old_name_is_the_same_module():
    """POST-A-032: the engine lives in `domain/compliance_engine.py` and `services.compliance_engine` is the SAME module object,
    not a copy or a re-export. A second module would let a patch on one name miss the code the other runs, and a function defined
    in one would not be the function in the other; the five domain modules that need a due date import it without reaching up."""
    import sys
    from pathlib import Path

    import domain.compliance_engine as home
    import services.compliance_engine as old_name
    from services import compliance_engine as from_the_package

    assert old_name is home and from_the_package is home and sys.modules["services.compliance_engine"] is home
    assert home.itr_due_date is old_name.itr_due_date
    api = Path(__file__).resolve().parents[1]
    shim = (api / "services" / "compliance_engine.py").read_text(encoding="utf-8")
    assert "def " not in shim, "the old name holds a definition of its own again: it would be a second engine"
    for rel in ("domain/dpdp/retention.py", "domain/gst/correction_window.py", "domain/gst/credit_note_window.py",
                "domain/gst/itc_04.py", "domain/income_tax/regime_election.py"):
        src = (api / rel).read_text(encoding="utf-8")
        # The engine, or the dates in force built on it (POST-A-624: ITC-04's interest reads a date an extension can move). GSTR-3B's own
        # interest is dated in `services/gst_return_service`, which knows how the client files (POST-A-998).
        assert "from services.compliance_engine" not in src and ("from domain.compliance_engine import" in src
                                                                 or "from domain.compliance import dates_in_force" in src), rel

