"""The GSTR-3B filing demo — the one statutory walk-through that PAYS.

WHAT IS SPECIFIC TO GSTR-3B AND PINNED HERE
    - THE PAYMENT STAGE. GSTR-1 declares outward supplies and pays nothing;
      GSTR-3B discharges the liability (CGST Act §39 with §49), and Table 6.1
      is the screen the CA actually makes a decision on. The stage sequence
      below is asserted in full so it cannot be flattened back into a "net
      tax" figure.
    - TABLE 6 SETS OFF 4(C), NEVER 4(A). §49(4) permits payment only out of
      credit available in the electronic credit ledger, and credit reversed in
      this same return is not available. The fixture deliberately makes 4(A)
      and 4(C) differ per head, so a flow that reached for the gross figure
      fails test_table_6_sets_off_4c_and_never_4a rather than passing quietly.
    - TABLE 4's post-01-09-2022 layout (Notification 14/2022-Central Tax with
      Circular 170/02/2022-GST): 4(A) GROSS, 4(B)(1) absolute reversals,
      4(B)(2) reclaimable ones, 4(C) = 4(A) − 4(B), and §17(5) in 4(B)(1) and
      not repeated in 4(D).
    - IMS, BETWEEN 3.1 AND 4. Supplier documents land on the recipient's
      Invoice Management System dashboard, so what the CA does there decides
      GSTR-2B and therefore Table 4(A). The stage is pinned here as a RULE, not
      as a spelling: the practical advice (open IMS before Table 4, the four
      actions, the link to 4(A)) is present; every statement of how IMS behaves
      cites the question of GSTN's IMS FAQs it comes from (read 8-12-2026 and
      stored, POST-A-598), and every cited question exists there; the one
      statement resting on a notice not stored says so and keeps a hedge; and
      the two trade-press claims it must NOT repeat stay out.
    - The demo is gated on the SAME status the screen gates its button on:
      ca_approved. A submitted return already carries its real ARN.
    - Every figure is integer paise read off the saved gstr3b_returns record —
      the module computes nothing.

The framework rules (writes nothing, honest envelope, labelled realism) are
held for this module automatically by tests/test_filing_demo_framework.py,
whose scans walk the whole services/filing_demo package. Run the two together.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from services.filing_demo import common, gstr3b
from tests.e2e_harness import FakeDB

FIRM = "FIRM-A"
CLIENT = "CLI"
PERIOD = "042026"          # April 2026 → FY 2026-27
GSTIN = "27ABCDE1234F1Z5"

# ── The fixture's arithmetic, stated once ───────────────────────────────────
#
# Table 3.1(a) output tax     IGST 90,000  CGST 45,000  SGST 45,000
# Table 3.1(d) reverse charge IGST  5,000  CGST  2,500  SGST  2,500
# Table 4(A) gross credit     IGST 60,000  CGST 60,000  SGST 60,000
# Table 4(B)(1) permanent     IGST 10,000  CGST  5,000  SGST  5,000
# Table 4(B)(2) reclaimable   IGST  5,000  CGST  2,000  SGST  2,000
# Table 4(C) = 4(A) − 4(B)    IGST 45,000  CGST 53,000  SGST 53,000
# Table 6 after §49(5)        IGST 45,000  CGST      0  SGST      0
#
# 4(A) and 4(C) differ on every head, and on CGST/SGST the gross figure would
# leave a DIFFERENT cash number — which is the whole point of the fixture.
OUT_IGST, OUT_CGST, OUT_SGST = 90_000_00, 45_000_00, 45_000_00
RCM_VALUE = 7_50_000_00
RCM_IGST, RCM_CGST, RCM_SGST = 5_000_00, 2_500_00, 2_500_00
AVAIL_IGST, AVAIL_CGST, AVAIL_SGST = 60_000_00, 60_000_00, 60_000_00
PERM_IGST, PERM_CGST, PERM_SGST = 10_000_00, 5_000_00, 5_000_00
RECL_IGST, RECL_CGST, RECL_SGST = 5_000_00, 2_000_00, 2_000_00
NET_IGST, NET_CGST, NET_SGST = 45_000_00, 53_000_00, 53_000_00      # 4(C)
CASH_IGST, CASH_CGST, CASH_SGST = 45_000_00, 0, 0                   # Table 6

TAXABLE_VALUE = 10_00_000_00
ZERO_RATED = 2_00_000_00
NIL_EXEMPT = 50_000_00
# 3.1(e). A separate figure from NIL_EXEMPT and deliberately a different one,
# so a row that reads the wrong key fails rather than matching by coincidence.
NON_GST = 75_000_00

LIABILITY = (OUT_IGST + OUT_CGST + OUT_SGST) + (RCM_IGST + RCM_CGST + RCM_SGST)
ITC_CLAIMED = NET_IGST + NET_CGST + NET_SGST          # 4(C) across the heads
NET_TAX = CASH_IGST + CASH_CGST + CASH_SGST
CONSUMED = (OUT_IGST + OUT_CGST + OUT_SGST) - NET_TAX
CARRIED_FORWARD = ITC_CLAIMED - CONSUMED


def _working() -> dict:
    """summary_json exactly as gst_return_service.gstr3b_from_books saves it
    (its `working` block), integer paise throughout."""
    return {
        "outward": {"taxable_value_paise": TAXABLE_VALUE,
                    "taxable_igst_paise": OUT_IGST,
                    "taxable_cgst_paise": OUT_CGST,
                    "taxable_sgst_paise": OUT_SGST,
                    "zero_rated_paise": ZERO_RATED,
                    "nil_exempt_paise": NIL_EXEMPT,
                    "non_gst_paise": NON_GST},
        "rcm_inward": {"taxable_value_paise": RCM_VALUE, "igst_paise": RCM_IGST, "cgst_paise": RCM_CGST,
                       "sgst_paise": RCM_SGST},
        "itc": {"avail_igst_paise": AVAIL_IGST, "avail_cgst_paise": AVAIL_CGST,
                "avail_sgst_paise": AVAIL_SGST,
                "net_igst_paise": NET_IGST, "net_cgst_paise": NET_CGST,
                "net_sgst_paise": NET_SGST},
        "itc_reversal": {
            "permanent_paise": {"igst_paise": PERM_IGST,
                                "cgst_paise": PERM_CGST,
                                "sgst_paise": PERM_SGST},
            "reclaimable_paise": {"igst_paise": RECL_IGST,
                                  "cgst_paise": RECL_CGST,
                                  "sgst_paise": RECL_SGST},
        },
        "net_payable": {"igst_paise": CASH_IGST, "cgst_paise": CASH_CGST,
                        "sgst_paise": CASH_SGST, "total_paise": NET_TAX},
        "itc_utilisation": {"available_paise": ITC_CLAIMED,
                            "consumed_paise": CONSUMED,
                            "carried_forward_paise": CARRIED_FORWARD},
    }


def _db(**overrides) -> FakeDB:
    db = FakeDB()
    row = {
        "id": "R3B", "firm_id": FIRM, "client_id": CLIENT,
        "period": PERIOD, "gstin": GSTIN, "status": "ca_approved",
        "tax_liability_paise": LIABILITY,
        "itc_claimed_paise": ITC_CLAIMED,
        "net_tax_paise": NET_TAX,
        "summary_json": _working(),
    }
    row.update(overrides)
    db.seed("gstr3b_returns", row)
    return db


def _build(db=None, ref=None) -> dict:
    return gstr3b.build(db or _db(), FIRM, CLIENT,
                        {"return_id": "R3B"} if ref is None else ref)


def _stage(out: dict, title_starts: str) -> dict:
    return next(s for s in out["stages"]
                if str(s.get("title") or "").startswith(title_starts))


def _cells(row: list) -> list:
    """A table row's money cells, paise or the literal dash."""
    return [c.get("paise", c.get("text")) for c in row]


# ── Rule 2: the envelope is honest ──────────────────────────────────────────

def test_envelope_is_honest():
    out = _build()
    assert out["simulated"] is True
    assert out["filed"] is False
    assert out["acknowledgement"].startswith("SIM-NOT-FILED-GSTR3B-")
    assert "nothing has been filed" in out["disclaimer"]
    assert out["flow"] == "gstr3b"
    assert out["title"] == "File GSTR-3B"
    assert out["subtitle"] == f"{GSTIN} · {PERIOD}"
    assert out["real_channel"]["software_permitted"] is False, (
        "GSTN filing needs a GSP; claiming software may file GST today would "
        "teach a CA something false")
    assert "GST Suvidha Provider" in out["real_channel"]["how"]
    assert "PMT-06" in out["real_channel"]["how"], (
        "the cash leg is part of the real channel, not an afterthought")


# ── The portal's sequence, payment stage included ───────────────────────────

def test_follows_the_portal_sequence_including_the_payment_stage():
    """summary → 3.1 → IMS → 4 → 5.1 → 6.1 → tax liability breakup → freeze
    warning → declaration → signature → otp → transmit → result. The breakup
    is the manual's step 24, shown once the tax is paid (POST-A-733 (9)).

    Four of the five tables are the form's own order, and the last of them is
    the payment step. GSTR-1's flow has no equivalent: it declares supplies
    and pays nothing. Losing that stage would turn the walk-through into
    GSTR-1 with a different title. The fifth table is IMS, which is not on the
    form at all and is where Table 4 comes from."""
    out = _build()
    kinds = [s["kind"] for s in out["stages"]]
    assert kinds == ["summary", "table", "table", "table", "table", "table",
                     "table", "warning", "declaration", "signature", "otp",
                     "transmit", "result"]
    titles = [s["title"] for s in out["stages"] if s.get("title")]
    assert titles == [
        f"GSTR-3B · {PERIOD}",
        "Table 3.1 — Outward supplies and inward supplies liable to reverse charge",
        # IMS sits BETWEEN 3.1 and 4, because that is where it sits in the
        # month: what the CA did (or did not do) on the dashboard decides
        # GSTR-2B, and GSTR-2B is what auto-populates 4(A).
        "Before Table 4 — IMS and GSTR-2B",
        "Table 4 — Eligible ITC",
        "Table 5.1 — Interest and late fee",
        "Table 6.1 — Payment of tax",
        "Tax liability breakup, as applicable",
    ]


# ── IMS: where Table 4 actually comes from ──────────────────────────────────
#
# THE RULE, NOT A SPELLING. How IMS behaves (what silence does, when the draft
# 2B is generated, recomputing, how long Pending waits, what a rejected credit
# note does to the supplier) is GSTN's IMS FAQs, read on 8-12-2026 and stored
# in docs/compliance/sources/gstn-faqs/ims-faqs.txt (POST-A-598). What these
# tests hold is (1) the practical advice is there, (2) every sentence stating a
# portal mechanic cites the FAQ question it comes from, or keeps a hedge where
# it rests on a notice not stored, (3) every cited question exists in the
# stored FAQs, and (4) the only statutory citation is section 16(4), which the
# FAQs themselves name. They pin no sentence, so a reworded citation passes and
# an uncited new sentence fails.

FAQS = (Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gstn-faqs"
        / "ims-faqs.txt").read_text(encoding="utf-8")
HEDGE_MARKERS = ("as reported in", "as reported,", "confirm on the portal")
FAQ_CITE = re.compile(r"\bQ(\d+)\b")
# A portal mechanic: what IMS or GSTR-2B generation DOES, as opposed to the
# advice to open it. Stems, so "recomputed", "generated" and "waits" all count.
MECHANIC = re.compile(
    r"deem|recomput|generat|\b14th\b|window|\bwait|stays on|kept out|"
    r"treated as|reaches|goes to|auto-populates", re.IGNORECASE)
# A statutory citation or effective date.
CITATION = re.compile(
    r"\bRule\s+\d|\bNotification\s+\d|\b\d+/20\d\d\b|§\s*\d|\bsection\s+\d+(?:\(\d+\))?|"
    r"\bwith effect from\b|\bsubstituted\b|\b\d{2}-\d{2}-\d{4}\b",
    re.IGNORECASE)
# Read in the FAQs themselves (Q14, Q21: "the timeline prescribed in Section 16(4) of CGST Act"), and the date of GSTN's
# advisory 624, which is stored and read (docs/compliance/sources/gstn-advisories/, POST-A-733 (12)); a test below holds the
# stored file to that date, so the allowance cannot outlive the source.
CITATIONS_THE_FAQS_MAKE = {"section 16(4)", "23-09-2025"}
ADVISORY_624 = (Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gstn-advisories"
                / "advisory-624-ims-pending-for-one-tax-period-and-itc-reduction-2025-09-23.txt")


def _hedged(text: str) -> bool:
    low = text.lower()
    return any(m in low for m in HEDGE_MARKERS)


def _cited(text: str) -> bool:
    return bool(FAQ_CITE.search(text))


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


def _ims_units(ims: dict) -> list[str]:
    """Every piece of the IMS stage the user reads as a statement: the note and
    each row's effect cell (the first column is only the action's name)."""
    return [ims["note"]] + [r[1]["text"] for r in ims["rows"]]


def _uncited_mechanics(units: list[str]) -> list[str]:
    return [s for u in units for s in _sentences(u)
            if MECHANIC.search(s) and not (_cited(s) or _hedged(s))]


def _citations(units: list[str]) -> list[str]:
    return [m.group(0) for u in units for m in CITATION.finditer(u)]


def test_the_ims_stage_teaches_the_four_actions_and_the_practical_advice():
    """The part that survives hedging is the advice: supplier documents are
    Accepted, Rejected or kept Pending on the IMS dashboard, that decides
    GSTR-2B and so Table 4(A), and the CA opens IMS BEFORE Table 4.
    PracticeSync itself does not act on IMS, and the stage says so."""
    out = _build()
    ims = _stage(out, "Before Table 4")
    actions = [r[0]["text"] for r in ims["rows"]]
    assert actions == ["Accept", "Reject", "Pending", "No action"]
    effects = {r[0]["text"]: r[1]["text"] for r in ims["rows"]}
    assert "4(A)" in effects["Accept"], "the link to Table 4 is the point"
    assert "silence" in effects["No action"].lower(), (
        "what doing nothing amounts to is why a CA opens IMS at all; it may "
        "be hedged but it may not be dropped")
    note = ims["note"]
    assert "open IMS before Table 4" in note
    assert "PracticeSync does not act on IMS" in note


def test_every_statement_of_how_ims_behaves_cites_the_faq_it_comes_from():
    """The rule: a sentence that states a portal mechanic names the question of
    GSTN's IMS FAQs it comes from, or, resting on a notice not stored, keeps a
    hedge. The note must still carry the recompute advice (the step that
    silently loses an ITC decision) rather than dropping it."""
    ims = _stage(_build(), "Before Table 4")
    uncited = _uncited_mechanics(_ims_units(ims))
    assert not uncited, f"these sentences state how IMS behaves and cite no FAQ question: {uncited}"
    assert "recomput" in ims["note"].lower()
    assert "14th" in ims["note"]


def test_every_cited_faq_question_exists_and_says_what_it_is_cited_for():
    faq = " ".join(FAQS.split())
    ims = _stage(_build(), "Before Table 4")
    cited = {int(n) for u in _ims_units(ims) for n in FAQ_CITE.findall(u)}
    assert cited, "the stage cites no FAQ"
    for n in cited:
        assert re.search(rf"(?:^|\s){n}\. [A-Z]", faq), f"Q{n} is not in the stored FAQs"
    # The four things a CA is told, in the FAQs' own words.
    assert "records with “No Action” will be deemed accepted at the time of GSTR-2B generation" in faq
    assert "GSTR-2B will continue to be generated on 14th of every month" in faq
    assert "there is no restriction on number of times such GSTR-2B can be recomputed" in faq
    assert "till the time timeline prescribed in Section 16(4) of CGST Act" in faq
    assert "the corresponding liability will be added to the supplier liability in the GSTR 3B of subsequent tax period" in faq


def test_the_ims_stage_cites_only_what_the_faqs_themselves_name():
    """No rule, notification, effective date or section beyond the one the FAQs
    cite. The section substitution and the notification that brought IMS into
    force are still unread here."""
    ims = _stage(_build(), "Before Table 4")
    assert {c.lower() for c in _citations(_ims_units(ims))} <= CITATIONS_THE_FAQS_MAKE


def test_the_advisory_the_pending_row_cites_is_stored_and_says_so():
    """(12) The one-period Pending rule is advisory 624's, and the row states
    its four record kinds. The stored text must hold them, or the row is a
    citation with nothing behind it."""
    text = " ".join(ADVISORY_624.read_text(encoding="utf-8").split())
    assert "one tax period" in text.lower()
    row = next(r[1]["text"] for r in _stage(_build(), "Before Table 4")["rows"]
               if r[0]["text"].lower().startswith("pending")
               or "neither accepted nor rejected" in r[1]["text"].lower())
    assert "advisory 624 of 23-09-2025" in row
    assert "ONE tax period" in row


def test_the_ims_detectors_catch_the_copy_that_was_removed():
    """The negative control, kept: the detectors must flag sentences that state
    a mechanic with no source, and the statutory citations the stage may not
    carry."""
    old_units = [
        "CGST Act §38 was substituted with effect from 01-10-2025 "
        "(Notification 16/2025-Central Tax) and this is now the route by "
        "which input tax credit is communicated.",
        "Rejecting a supplier's credit note adds the liability back to the "
        "SUPPLIER's next GSTR-3B (CGST Rule 67B).",
        "Neither accepted nor rejected: it reaches no return this period and "
        "waits on the dashboard. Deferred, not lost — but the window is "
        "finite, and it is narrower for credit notes than for invoices.",
        "DEEMED ACCEPTED when GSTR-2B is generated. Silence takes in "
        "everything every supplier filed.",
        "The draft GSTR-2B is cut on the 14th of the following month, and "
        "there is no limit on recomputing before filing.",
    ]
    assert len(_uncited_mechanics(old_units)) >= 4
    assert len(_citations(old_units)) >= 5
    assert _uncited_mechanics(["A record with no action is deemed accepted when GSTR-2B is generated (Q10)."]) == []


def test_the_ims_stage_does_not_repeat_the_trade_presss_two_wrong_claims():
    """docs/audits/2026-09-07-market-research/gst-primary.md §1d grades "IMS
    became mandatory" [U] and believes "from 01-04-2026 silence is deemed
    REJECTION" false. A demo shown to CAs must not launder either claim into
    confidence."""
    ims = _stage(_build(), "Before Table 4")
    text = str(ims)
    assert "deemed rejection" not in text.lower()
    # Recomputing GSTR-2B is mandatory after a late action (FAQ Q29); using IMS is not shown to be.
    assert not re.search(r"IMS (?:is|became|has become) (?:now )?mandatory|mandatory to (?:use|act on) IMS",
                         text, re.IGNORECASE), (
        "the mandatoriness of IMS is unestablished; the stage teaches what "
        "the CA must DO, not a compulsion nobody has shown")


def test_table_31_says_the_outward_rows_are_locked_on_the_portal():
    """GSTN advisory 606 of 07-06-2025, from the July 2025 tax period: the
    outward rows are auto-populated from GSTR-1/1A/IFF and non-editable. A CA
    who last filed before it still expects to type over these boxes, and the
    answer to a wrong figure is now GSTR-1A rather than this table."""
    note = _stage(_build(), "Table 3.1")["note"]
    assert "not editable" in note.lower()
    assert "GSTR-1A" in note
    assert "606" in note


def test_table_3_2_is_said_to_lock_from_november_2025_not_july():
    """GSTN news 640 of 05-12-2025, read 30-11-2026: "from November-2025 tax
    period onwards, value of supplies auto-populated in Table 3.2 of GSTR-3B
    ... shall be made non-editable". The note used to put 3.2 in advisory
    606's July lock."""
    note = _stage(_build(), "Table 3.1")["note"]
    assert "Table 3.2 from the November 2025 period" in note
    assert "and Table 3.2 are auto-populated" not in note


def test_the_payment_stage_is_the_last_step_before_the_ceremony():
    """On the portal, PROCEED TO PAYMENT comes before PROCEED TO FILE — the
    liability is settled and only then is the return signed. A payment stage
    after the declaration would teach the sequence backwards."""
    out = _build()
    kinds = [s["kind"] for s in out["stages"]]
    payment = out["stages"].index(_stage(out, "Table 6.1"))
    assert payment < kinds.index("declaration")
    assert out["stages"][payment]["cta"] == "Proceed to file"


# ── Table 6.1: the rule that is easiest to get backwards ────────────────────

def test_table_6_sets_off_4c_and_never_4a():
    """CGST Act §49(4): payment may be made only out of credit AVAILABLE in
    the electronic credit ledger, and credit reversed in this same return is
    not available.

    The fixture reverses ₹15,000 of IGST and ₹7,000 each of CGST/SGST, so 4(A)
    and 4(C) differ on every head. Reaching for the gross figure here would
    tell the client their credit covers more than it does — the classic error,
    and the one that surfaces later as interest under §50."""
    out = _build()
    rows = {r[0]["text"]: r for r in _stage(out, "Table 6.1")["rows"]}
    credit = {head: rows[head][2]["paise"] for head in ("IGST", "CGST", "SGST")}

    assert credit == {"IGST": NET_IGST, "CGST": NET_CGST, "SGST": NET_SGST}, (
        "Table 6.1's credit column must be Table 4(C)")
    assert credit["IGST"] != AVAIL_IGST
    assert credit["CGST"] != AVAIL_CGST
    assert credit["SGST"] != AVAIL_SGST, (
        "the credit shown as paying the tax is 4(A), the GROSS figure — "
        "§49(4) does not allow credit reversed in this return to pay it")

    # And the column is labelled as the ledger's credit — opening balance plus
    # 4(C) — so nobody reading the screen has to infer which figure it is. With
    # no opening recorded (this fixture's row has none) it IS 4(C), as above.
    assert _stage(out, "Table 6.1")["columns"] == [
        "Head", "Liability (3.1(a))", "Credit available (opening + 4C)",
        "Paid through ITC", "Paid in cash"]


def test_table_6_1_shows_the_ledgers_opening_balance_as_credit_the_head_could_spend():
    """gst-06: a head the ledger paid from its BROUGHT-FORWARD balance must not
    render as "paid through ITC" more than the credit shown. The saved return
    records the opening it was set off against, and the credit column adds it."""
    opening = 7_00_000_00
    db = _db(credit_opening_igst_paise=opening, credit_opening_cgst_paise=0,
             credit_opening_sgst_paise=0, credit_opening_cess_paise=0)
    rows = {r[0]["text"]: r for r in _stage(_build(db), "Table 6.1")["rows"]}
    assert rows["IGST"][2]["paise"] == NET_IGST + opening
    assert rows["CGST"][2]["paise"] == NET_CGST, "only the head that had an opening moves"
    assert "electronic credit ledger already held" in _stage(_build(db), "Table 6.1")["note"]


def test_the_payment_note_states_the_rule_and_cites_the_section():
    out = _build()
    note = _stage(out, "Table 6.1")["note"]
    assert "Table 4(C)" in note and "never 4(A)" in note
    assert "§49(4)" in note
    assert "§49(5)" in note, "the cross-utilisation order is part of the screen"
    assert "PMT-06" in note, "cash is paid by challan before the return can be filed"


def test_table_6_rows_are_paise_exact_and_reconcile_per_head():
    """Liability = what the credit paid + what cash paid, per head. A split
    that does not add up is worse than no split."""
    out = _build()
    rows = {r[0]["text"]: r for r in _stage(out, "Table 6.1")["rows"]}
    expected = {
        "IGST": (OUT_IGST, NET_IGST, OUT_IGST - CASH_IGST, CASH_IGST),
        "CGST": (OUT_CGST, NET_CGST, OUT_CGST - CASH_CGST, CASH_CGST),
        "SGST": (OUT_SGST, NET_SGST, OUT_SGST - CASH_SGST, CASH_SGST),
    }
    for head, (liab, credit, by_itc, cash) in expected.items():
        cells = [c["paise"] for c in rows[head][1:]]
        assert cells == [liab, credit, by_itc, cash], head
        assert cells[2] + cells[3] == cells[0], f"{head} does not add up"


def test_table_6_footer_totals_tie_to_the_saved_header_figures():
    out = _build()
    footer = _stage(out, "Table 6.1")["footer"]
    assert footer[0]["text"] == "Total"
    assert footer[1]["paise"] == OUT_IGST + OUT_CGST + OUT_SGST
    assert footer[2]["paise"] == ITC_CLAIMED, (
        "the credit column's total is the return's own ITC claimed — 4(C)")
    assert footer[3]["paise"] == CONSUMED
    assert footer[4]["paise"] == NET_TAX


def test_credit_is_never_shown_paying_more_than_the_liability():
    """max(liability − cash, 0). If Table 6 ever exceeded 3.1(a) — a bug
    elsewhere — this must not render a negative contribution from the
    ledger."""
    working = _working()
    working["outward"]["taxable_igst_paise"] = 1_000_00
    working["net_payable"]["igst_paise"] = 5_000_00
    out = _build(_db(summary_json=working))
    igst = next(r for r in _stage(out, "Table 6.1")["rows"]
                if r[0]["text"] == "IGST")
    assert igst[3]["paise"] == 0


# ── Table 4: the layout Notification 14/2022 put on the portal ──────────────

def test_table_4_reports_4a_gross_and_4c_as_the_total_line():
    """4(A) is auto-populated from GSTR-2B, so blocked credit stays in it —
    netting §17(5) out breaks the tie-up with the portal's own figure. 4(C) is
    the footer because it is what the rows above add up to."""
    out = _build()
    table = _stage(out, "Table 4")
    assert table["columns"] == ["", "IGST", "CGST", "SGST"]
    labels = [r[0]["text"] for r in table["rows"]]
    assert labels[0].startswith("4(A)") and "gross" in labels[0]
    assert labels[1].startswith("4(B)(1)")
    assert labels[2].startswith("4(B)(2)")

    assert _cells(table["rows"][0])[1:] == [AVAIL_IGST, AVAIL_CGST, AVAIL_SGST]
    assert _cells(table["rows"][1])[1:] == [PERM_IGST, PERM_CGST, PERM_SGST]
    assert _cells(table["rows"][2])[1:] == [RECL_IGST, RECL_CGST, RECL_SGST]

    assert table["footer"][0]["text"] == "4(C) Net ITC available (4A − 4B)"
    assert [c["paise"] for c in table["footer"][1:]] == [
        NET_IGST, NET_CGST, NET_SGST]


def test_table_4_rows_arithmetically_agree_with_the_circular():
    """4(C) = 4(A) − 4(B)(1) − 4(B)(2), on every head, in paise."""
    out = _build()
    table = _stage(out, "Table 4")
    gross = _cells(table["rows"][0])[1:]
    perm = _cells(table["rows"][1])[1:]
    recl = _cells(table["rows"][2])[1:]
    net = [c["paise"] for c in table["footer"][1:]]
    assert [g - p - r for g, p, r in zip(gross, perm, recl, strict=False)] == net


def test_table_4_names_the_notification_the_circular_and_where_17_5_sits():
    out = _build()
    note = _stage(out, "Table 4")["note"]
    assert "Notification 14/2022-Central Tax" in note
    assert "170/02/2022-GST" in note
    # POST-A-732: the day (01-09-2022) is in no stored text. GSTN's GSTR-3B manual gives the tax period: the old Table 4 "up to 07 2022",
    # the new "from 08 2022".
    assert "from the August 2022 tax period" in note and "01-09-2022" not in note
    assert "GROSS" in note and "GSTR-2B" in note
    assert "§17(5)" in note and "4(B)(1)" in note
    assert "NOT repeated in 4(D)" in note, (
        "reporting §17(5) again in 4(D) double-counts the reversal")
    labels = [r[0]["text"] for r in _stage(out, "Table 4")["rows"]]
    assert "Rules 38/42/43, §17(5)" in labels[1], (
        "4(B)(1) takes the reversals that are absolute and not reclaimable")
    assert "Rule 37/37A, §16(2)(b)/(c)" in labels[2], (
        "4(B)(2) takes the ones that come back")


# ── Table 3.1 and Table 5.1 ─────────────────────────────────────────────────

def test_table_31_carries_the_five_lines_the_working_supports():
    """(e) joined the four when GST-06 gave the computer its accumulator. Until
    then non-GST outward supplies fell off the end of gstr3b_computer's
    classification chain, so the demo omitted the row rather than print a nil
    the books had not asserted — which was the honest choice while it was
    true."""
    out = _build()
    table = _stage(out, "Table 3.1")
    assert table["columns"] == ["", "Taxable value", "IGST", "CGST", "SGST"]
    rows = table["rows"]
    assert [r[0]["text"][:3] for r in rows] == ["(a)", "(b)", "(c)", "(d)", "(e)"]
    assert _cells(rows[0]) == [rows[0][0]["text"], TAXABLE_VALUE,
                               OUT_IGST, OUT_CGST, OUT_SGST]
    assert _cells(rows[1])[1:] == [ZERO_RATED, "—", "—", "—"], (
        "a zero-rated supply bears no output tax; a nil would read as a figure")
    assert _cells(rows[2])[1:] == [NIL_EXEMPT, "—", "—", "—"]
    assert _cells(rows[3])[1:] == [RCM_VALUE, RCM_IGST, RCM_CGST, RCM_SGST]
    assert _cells(rows[4])[1:] == [NON_GST, "—", "—", "—"], (
        "3.1(e) is a value-only line — a supply outside the levy bears no tax")
    assert NON_GST != NIL_EXEMPT, "the fixture must tell (c) and (e) apart"
    assert "§9(3)/(4)" in table["note"] and "§49(4)" in table["note"], (
        "3.1(d) is self-assessed by the recipient and paid in cash")


def test_table_51_is_nil_and_says_why_rather_than_inventing_a_figure():
    """Both turn on the day the return is filed, which the walk-through does not ask: it says where they are worked out, and does not say the
    product computes neither (it does, given that day)."""
    out = _build()
    table = _stage(out, "Table 5.1")
    labels = [r[0]["text"] for r in table["rows"]]
    assert labels == ["Interest (CGST Act §50)", "Late fee (CGST Act §47)"]
    assert [r[1]["paise"] for r in table["rows"]] == [0, 0]
    note = table["note"]
    assert "does not compute" not in note
    assert "Compute from Books works them out for a date you give it" in note
    assert "RE-COMPUTE INTEREST" in note
    assert "payable in CASH" in note and "§49(4)" in note, (
        "the credit ledger may pay output tax only — never interest or fee")
    assert "20 May 2026" in note, (
        "late fee runs from the due date, which comes from "
        "compliance_engine.gstr3b_due_date and is never restated here")


# ── The figures are the record's own ────────────────────────────────────────

def test_summary_figures_are_the_saved_returns_own_paise():
    out = _build()
    figures = {f["label"]: f for f in out["stages"][0]["figures"]}
    assert figures["Tax liability (Table 3.1)"]["paise"] == LIABILITY
    assert figures["ITC claimed (Table 4(C))"]["paise"] == ITC_CLAIMED
    assert figures["Net tax payable in cash (Table 6)"]["paise"] == NET_TAX
    assert figures["Credit carried forward"]["paise"] == CARRIED_FORWARD
    assert all(isinstance(f.get("paise"), int)
               for f in out["stages"][0]["figures"] if "paise" in f), (
        "money crosses the API as integer paise, never a float")


def test_the_due_date_comes_from_the_compliance_engine():
    """CGST Act §39 — the 20th of the following month for a monthly filer.
    services/compliance_engine.py::gstr3b_due_date is the single authority and
    the demo never restates a date of its own."""
    from services.compliance_engine import gstr3b_due_date
    out = _build()
    figures = {f["label"]: f for f in out["stages"][0]["figures"]}
    assert (figures["Due date (CGST Act §39)"]["text"]
            == gstr3b_due_date(2026, 4).isoformat() == "2026-05-20")


def test_the_freeze_warning_names_the_correction_route_and_its_early_close():
    """CGST §39(9) is the route, and §37(3)/§39(9)/§16(4) close it at 30
    November following the FY OR the date GSTR-9 is furnished, whichever is
    EARLIER — compliance_engine.correction_window_closes, never the outer
    limit on its own."""
    out = _build()
    warning = next(s for s in out["stages"] if s["kind"] == "warning")
    assert "cannot be revised" in warning["text"]
    assert "§39(9)" in warning["text"]
    assert "30 Nov 2027" in warning["text"], (
        "April 2026 falls in FY 2026-27, which ends 31 Mar 2027")
    assert "whichever is EARLIER" in warning["text"]


def test_the_freeze_warning_also_carries_the_three_year_bar():
    """CGST §37(5)/§39(11)/§44(2) (Finance Act 2023, in force 01-10-2023,
    implemented on the portal from the November 2025 tax period, GSTN's
    advisory of 29-10-2025, and rolling monthly): past three years from its due date a return cannot be furnished
    at all. That is a different failure from a shut correction window — the
    period stops being late and becomes unfileable — and a CA looking at an
    old unfiled month needs to know which one they are in."""
    warning = next(s for s in _build()["stages"] if s["kind"] == "warning")
    assert "THREE YEARS" in warning["text"]
    assert "§37(5)/§39(11)/§44(2)" in warning["text"]
    assert warning["text"].endswith(common.THREE_YEAR_BAR.rstrip()), (
        "the bar is shared copy in services/filing_demo/common.py, so the "
        "three GST flows cannot drift apart on it")


def test_the_flow_says_what_changes_when_filing_is_real():
    """Every envelope carries it — common.envelope will not build without
    one. For GSTR-3B the answer has to name the GSP AND the two steps that do
    not move, or a reader concludes real filing means the software pays the
    tax and holds the signature."""
    note = _build()["when_this_is_real"]
    assert "GST Suvidha Provider" in note or "GSP" in note
    assert "PMT-06" in note, "the cash leg stays the taxpayer's challan"
    assert "DSC or EVC" in note, "the signature stays the taxpayer's"


def test_a_return_saved_without_its_working_still_walks_through():
    """A return created by hand from + New GSTR-3B has no summary_json. The
    demo must open, show nil tables, and SAY that is what it is doing."""
    out = _build(_db(summary_json=None, tax_liability_paise=0,
                     itc_claimed_paise=0, net_tax_paise=0))
    kinds = [s["kind"] for s in out["stages"]]
    assert kinds[0] == "summary" and kinds[-1] == "result"
    assert kinds.count("table") == 6, "the payment stage survives an empty working"
    assert "nothing is invented" in out["stages"][0]["note"]
    footer = _stage(out, "Table 6.1")["footer"]
    assert [c.get("paise") for c in footer[1:]] == [0, 0, 0, 0]


# ── Declaration, signature, and the specimen ────────────────────────────────

def test_the_declaration_is_the_forms_own_wording():
    """FORM GSTR-3B's verification, verbatim. Paraphrasing a statutory
    declaration misrepresents what the signatory affirms."""
    out = _build()
    decl = next(s for s in out["stages"] if s["kind"] == "declaration")
    assert decl["text"] == (
        "I/We hereby solemnly affirm and declare that the information given "
        "herein above is true and correct to the best of my/our knowledge and "
        "belief and nothing has been concealed therefrom.")
    assert decl["signatory_label"] == "Authorised signatory"
    assert decl["signatory_options"] == [
        "Authorised signatory on the GST registration"]
    assert "taxpayer's signatory, not the firm's" in decl["note"], (
        "whose signature this is — the one thing every demo must teach")


def test_signature_methods_evc_takes_otp_dsc_does_not():
    out = _build()
    methods = {m["key"]: m for s in out["stages"] if s["kind"] == "signature"
               for m in s["methods"]}
    assert methods["evc"]["otp"] is True
    assert "registered mobile" in methods["evc"]["note"]
    assert methods["dsc"]["otp"] is False
    # GSTN's GSTR-3B manual, step 25.1: select the certificate and sign; no utility is named (POST-A-733 (13)).
    assert "certificate" in methods["dsc"]["note"] and "sign" in methods["dsc"]["note"]
    assert "GSTR-3B manual" in methods["dsc"]["note"]
    assert [s["kind"] for s in out["stages"]].count("otp") == 1, (
        "one otp stage for the EVC route; the wizard skips it for DSC")


def test_the_transmit_steps_describe_a_filing_without_claiming_one():
    out = _build()
    transmit = next(s for s in out["stages"] if s["kind"] == "transmit")
    assert [s["key"] for s in transmit["steps"]] == [
        "validate", "authenticate", "upload", "process", "acknowledge"]
    joined = " ".join(s["label"] for s in transmit["steps"]).lower()
    assert "gstn" in joined or "gst portal" in joined


def test_the_result_specimen_never_travels_without_its_note():
    out = _build()
    result = next(s for s in out["stages"] if s["kind"] == "result")
    assert result["authority"] == "GSTN"
    # POST-A-732: GSTN's own texts expand ARN as "Application Reference Number"; held to them in
    # test_the_filing_walk_throughs_say_what_the_stored_texts_say.py.
    assert result["reference_label"] == "Application Reference Number (ARN)"
    specimen = result["specimen"]
    assert len(specimen) == 15, specimen
    assert specimen.startswith("AA27"), "two letters then the GSTIN's state code"
    assert specimen[4:8] == "0426", "MMYY of the period"
    assert specimen[8:14].isdigit() and specimen[14].isalpha()
    assert "SPECIMEN" in result["specimen_note"]
    assert "not issued" in result["specimen_note"]
    assert any("Nothing was filed" in t for t in result["truth"])
    assert any("no ledger moved" in t for t in result["truth"]), (
        "a return that pays must say no money moved either")
    assert any("PMT-06" in t for t in result["truth"]), (
        "filing for real starts with paying the cash balance")


def test_the_specimen_is_deterministic_and_period_sensitive():
    """Two runs of the same demo must show the same reference; two periods
    must not, or anyone comparing screenshots reads it as a bug."""
    assert _build()["stages"][-1]["specimen"] == _build()["stages"][-1]["specimen"]
    other = _build(_db(period="052026"))["stages"][-1]["specimen"]
    assert other != _build()["stages"][-1]["specimen"]
    assert other[4:8] == "0526"


# ── Refusals: answers, not incidents ────────────────────────────────────────

def test_a_missing_ref_is_an_answer():
    with pytest.raises(ValueError, match="return_id"):
        _build(ref={})


def test_an_unknown_return_is_an_answer():
    with pytest.raises(ValueError, match="not found"):
        _build(ref={"return_id": "NOPE"})


def test_a_wrong_firm_or_client_sees_nothing():
    db = _db()
    with pytest.raises(ValueError, match="not found"):
        gstr3b.build(db, "FIRM-B", CLIENT, {"return_id": "R3B"})
    with pytest.raises(ValueError, match="not found"):
        gstr3b.build(db, FIRM, "OTHER-CLIENT", {"return_id": "R3B"})


@pytest.mark.parametrize("status", ["draft", "validated", ""])
def test_an_unapproved_return_is_refused_in_words_a_ca_understands(status):
    """The same gate the screen puts on its button: filing starts from a
    CA-approved return, and the demo starts where filing does."""
    with pytest.raises(ValueError, match="starts where filing does"):
        _build(_db(status=status))


def test_an_already_filed_return_is_refused():
    """A submitted return carries its real ARN and the filing record the
    period lock reads. Ending a walk-through for it on a specimen ARN would
    put two references against one return."""
    with pytest.raises(ValueError, match="already recorded as filed"):
        _build(_db(status="submitted"))


# ── The flow is registered, and gated like the GST module ───────────────────

def test_the_flow_is_registered_under_gst():
    import services.filing_demo as fd
    builder, resource = fd.FLOWS["gstr3b"]
    assert builder is gstr3b.build
    assert resource == "gst", (
        "the demo shows the client's real GST figures, so it gates like the "
        "GST module")


def test_the_setoff_note_states_the_rule_that_actually_governs():
    """Rule 88A, not a sequential §49(5) order.

    The note sits directly above the numbers it describes, so it is the one
    sentence in this flow a CA is most likely to take as law. Two things were
    wrong with the earlier wording, and each is pinned here.

    First the law: §49(5)(a) fixes only that IGST credit goes against IGST
    first. Rule 88A (Notification 16/2019-Central Tax of 29-03-2019, the date the
    stored Rules' footnote gives it) then allows the balance against CGST and SGST "in any order".
    The rule's text says nothing of proportion, so the note quotes the order
    and claims no proportion (POST-A-733 (10), POST-A-728 (5)). "Then CGST,
    then SGST" was the pre-2019 rule.

    Second the honesty: the figures beside the note come from the saved
    working, and domain/gst/gstr3b_computer.py splits excess IGST credit
    FIFTY-FIFTY between CGST and SGST (`half_excess = excess_igst_itc // 2`),
    which is a permissible split under Rule 88A but not the only one and not a
    sequential one. The note must therefore not describe the split as a rule
    it re-derives.
    """
    note = _stage(_build(), "Table 6.1")["note"]

    assert "Rule 88A" in note
    rule = " ".join((Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-notifications"
                     / "cgst-rules-consolidated-to-2022-12-26-part-2.txt").read_text(encoding="utf-8").split())
    assert "as the case may be, in any order:" in rule, "the stored Rule 88A says 'in any order'"
    assert "proportion" not in rule[rule.index("Rule 88A."):rule.index("Rule 88A.") + 900]
    assert '"in any order"' in note
    assert "proportion" not in note.lower(), "the rule's text gives no proportion"
    assert "then CGST, then SGST" not in note, (
        "the strict sequential order was superseded by Rule 88A in 2019; "
        "stating it teaches a CA a rule neither the portal nor this engine "
        "applies"
    )
    assert "gstr3b_computer" in note, (
        "the note must attribute the split to the saved working rather than "
        "present it as derived law"
    )


def test_the_engine_really_does_split_excess_igst_credit_in_half():
    """The negative control for the test above, pointed at the engine itself.

    If gstr3b_computer ever switches to a sequential set-off, the note's
    attribution stops being merely cautious and starts being wrong in the
    other direction — so pin the behaviour the note is written against, at
    the source, rather than trusting a comment to stay true.
    """
    import inspect
    from domain.gst import gstr3b_computer
    src = inspect.getsource(gstr3b_computer)
    assert "half_excess = excess_igst_itc // 2" in src, (
        "the engine no longer halves excess IGST credit — revisit the Table "
        "6.1 note in services/filing_demo/gstr3b.py, which is written against "
        "this behaviour"
    )


# ── The challan is not the set-off ──────────────────────────────────────────

def _working_with_cash(rcm_cash: int, zero_rated_igst: int = 0) -> dict:
    """The saved working as gst_return_service writes it since 2026-09-08."""
    w = _working()
    w["net_payable"]["rcm_cash_paise"] = rcm_cash
    w["net_payable"]["challan_total_paise"] = w["net_payable"]["total_paise"] + rcm_cash
    w["outward"]["zero_rated_igst_paise"] = zero_rated_igst
    return w


def test_the_payment_table_carries_reverse_charge_as_its_own_row():
    """CGST Act §49(4) permits the electronic credit ledger to pay only
    "output tax", and §2(82) defines output tax as EXCLUDING "tax payable by
    him on reverse charge basis". So §9(3)/(4) tax is cash whatever credit is
    available.

    The note under this table already said so. The TABLE did not, and the
    total under it is the figure a CA reads off and pays — so the walk-through
    showed a challan short by the whole of Table 3.1(d), on the one screen
    this flow exists to put in front of them.
    """
    db = _db(summary_json=_working_with_cash(15_000_00))
    table = _stage(_build(db), "Table 6.1")

    labels = [str(r[0].get("text") or "") for r in table["rows"]]
    assert any("Reverse charge" in ln for ln in labels), labels

    row = next(r for r in table["rows"] if "Reverse charge" in str(r[0].get("text") or ""))
    cells = _cells(row)
    assert cells[1] == 15_000_00, "the liability column must carry the 3.1(d) tax"
    assert cells[2] == "—" and cells[3] == "—", (
        "the credit columns must be dashes, not zeroes — a zero reads as "
        "'no credit was available', and the point is that credit is barred"
    )
    assert cells[4] == 15_000_00, "and all of it is cash"


def test_the_payment_total_is_the_challan_figure():
    """The footer is what gets carried to PMT-06."""
    rcm = 15_000_00
    db = _db(summary_json=_working_with_cash(rcm))
    table = _stage(_build(db), "Table 6.1")

    cash_column = [_cells(r)[4] for r in table["rows"] if isinstance(_cells(r)[4], int)]
    assert _cells(table["footer"])[4] == sum(cash_column)
    assert _cells(table["footer"])[4] == CASH_IGST + CASH_CGST + CASH_SGST + rcm


def test_a_period_with_no_reverse_charge_shows_no_row():
    """A nil row on every other client's return is noise. The row appears only
    where there is tax on it — and its absence must not change the total."""
    db = _db(summary_json=_working_with_cash(0))
    table = _stage(_build(db), "Table 6.1")

    labels = [str(r[0].get("text") or "") for r in table["rows"]]
    assert not any("Reverse charge" in ln for ln in labels)
    assert _cells(table["footer"])[4] == CASH_IGST + CASH_CGST + CASH_SGST


def test_the_igst_liability_includes_a_zero_rated_supply_taxed_on_payment():
    """An export made ON PAYMENT OF TAX (§16(3)(b)) carries real IGST —
    refunded later under §54, but a liability in THIS return, and Table 6.1 on
    the portal includes it. Nil under an LUT or bond (§16(3)(a)), which is why
    this adds nothing for most clients and everything for an exporter who does
    not use one."""
    zr_igst = 90_000_00
    db = _db(summary_json=_working_with_cash(0, zero_rated_igst=zr_igst))
    table = _stage(_build(db), "Table 6.1")

    igst_row = next(r for r in table["rows"] if str(r[0].get("text") or "").startswith("IGST"))
    assert _cells(igst_row)[1] == OUT_IGST + zr_igst


def test_a_working_saved_before_these_fields_existed_still_walks_through():
    """The saved working is a JSON column. Rows written before 2026-09-08 carry
    neither key, and must render exactly as they did — _p() answers 0 for a
    missing key, which is the same as no reverse charge and an LUT export."""
    before = _stage(_build(_db(summary_json=_working())), "Table 6.1")
    after = _stage(_build(_db(summary_json=_working_with_cash(0, 0))), "Table 6.1")
    assert before["rows"] == after["rows"]
    assert before["footer"] == after["footer"]


def test_the_table_4_stage_says_the_portal_keeps_it_editable_and_names_the_two_announced_checks():
    """POST-A-729 (read 19-12-2026, IST): GSTN advisory 535 locked the auto-populated LIABILITY and deferred the ITC lock to an advisory of
    its own, which none of 536 to 694 is; advisory 643 announced two checks instead. A CA who expects the ITC to be locked as the
    liability is, or who reclaims more than the reclaim statement holds, is told so on the stage where Table 4 is shown."""
    stage = _stage(_build(), "Table 4")
    note = " ".join(str(v) for v in stage.values() if isinstance(v, str))
    assert "TABLE 4 STAYS EDITABLE" in note and "advisory 535 of 17-10-2024" in note and "advisory 694" in note
    assert "advisory 643" in note and "4(D)(1)" in note and "Re-claimed Statement" in note
    assert "4(A)(2)" in note and "3.1(d)" in note and "RCM Liability/ITC Statement" in note
