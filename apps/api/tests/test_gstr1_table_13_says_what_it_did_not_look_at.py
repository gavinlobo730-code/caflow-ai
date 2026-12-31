"""
GSTR-1 Table 13 declares the challans, self-invoices and payment vouchers the form's rows name, and says what it does not (POST-A-415).

WHAT WAS WRONG
    Table 13 lists twelve document natures and `gstr1_builder._NATURE_OF` reads three. A client that issued a delivery challan, a
    self-invoice for a supply from an unregistered person or a payment voucher filed a return whose Table 13 left it out. Slice 1
    (13-11-2026) made the return say so; this holds what replaced that sentence for six of the nine natures.

WHAT THIS HOLDS
    * each of the product's challan reasons goes in the row whose own words name it, and the two no row names (Rule 55(4) and (5), issued
      FOR a supply, which row 12 excludes in terms) go in none: they are counted, and the CA is asked;
    * a cancelled challan is in the cancelled count where the books record that it went out, and is not counted where they do not;
    * the rows are serial ranges, by `document_series`, as the invoices' are, and nothing else goes with the number: no value, no party;
    * the natures the product issues no document of are named, and the sentence says why there is no number for them;
    * the documents are the client's own, the firm's own, the window's own and the registration's own;
    * a read that failed is not a nil: `read` False, `count` None, a sentence saying so, and the rest of the return still builds;
    * it is its OWN FIELD and not a gap (a sentence true of every return would make every return a draft for ever);
    * the rebuild that compares a filed return with the books does not pay for it.
"""
from __future__ import annotations

from pathlib import Path

import services.gst_return_service as grs
import services.table_13_coverage_service as t13svc
from domain.gst import delivery_challan as dc
from domain.gst import gstr1_builder, registrations, table_13_coverage as t13
from tests import _gst_answers
from tests.e2e_harness import FakeDB
import pytest

FIRM, OTHER_FIRM = "FIRM-13", "FIRM-OTHER"
CLIENT, OTHER_CLIENT = "CLI-13", "CLI-OTHER"
GSTIN = "27AAPFU0939F1ZV"
JUNE = "062026"

ALL = gstr1_builder._DOC_NATURES
DECLARED = set(gstr1_builder._NATURE_OF.values()) | set(t13.NATURES)
#: The form's natures the product issues no document of, in the form's order.
NOT_ISSUED = ["Revised Invoice"]
NONE_HELD = t13.OtherDocuments(challans=[], vouchers=[])
UNREAD = t13.OtherDocuments(challans=None, vouchers=None)

#: Words that would turn "the build did not look" into "the client must declare", which is a reading of the Rules.
CLAIMS = ("must", "required", "liable", "mandatory", "shall", "obliged", "compulsory", "has to be declared", "should", "need ", "needs ", "owes", "owed",
          "ought", "has to", "have to", "entitled")


# ══════════════════════════════════════════════════════════════════════════════
# 1. The rule: which row each document goes in, from the form's own words
# ══════════════════════════════════════════════════════════════════════════════

FORM = (Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources" / "gst-notifications" / "FORM-GSTR-1-cbic-forms-page-copy.txt")


def _challans(*reasons, **kw):
    return [t13.Challan(number=f"DC/{i:03d}", reason=r, **kw) for i, r in enumerate(reasons, start=1)]


def test_the_forms_own_list_is_the_one_the_builder_holds():
    text = " ".join(FORM.read_text(encoding="utf-8").split()).lower()
    table = text[text.index("13. documents issued during the tax period"):][:1500]
    for words in ("delivery challan for job work", "delivery challan for supply on", "delivery challan in case of liquid",
                  "delivery challan in cases other than", "by way of supply (excluding at s no.", "payment voucher", "receipt voucher", "refund voucher", "invoices for inward supply from"):
        assert words in table, words


def test_every_challan_reason_is_in_the_row_that_names_it_or_in_none():
    rows = {r: t13.CHALLAN_NATURE.get(r) for r in dc.REASONS}
    assert {r: ALL.index(n) + 1 for r, n in rows.items() if n} == {
        dc.REASON_JOB_WORK: 9, dc.REASON_ON_APPROVAL: 10, dc.REASON_LIQUID_GAS: 11, dc.REASON_NOT_A_SUPPLY: 12}
    # Rule 55(4) and (5): issued for a supply, which row 12 leaves out in its own words and rows 9 to 11 do not name.
    assert [r for r, n in rows.items() if n is None] == [dc.REASON_INVOICE_TO_FOLLOW, dc.REASON_SKD_CKD_OR_LOTS]
    assert all(r in dc.REASONS_THAT_ARE_A_SUPPLY for r, n in rows.items() if n is None)
    assert {k: ALL.index(n) + 1 for k, n in t13.VOUCHER_NATURE.items()} == {
        "self_invoice": 2, "receipt_voucher": 6, "payment_voucher": 7, "refund_voucher": 8}


def test_the_natures_with_no_document_here_are_named_with_the_reason_there_is_no_number():
    out = gstr1_builder.table_13_coverage(NONE_HELD)
    assert out["not_read_natures"] == NOT_ISSUED
    assert out["declared_natures"] == [n for n in ALL if n not in NOT_ISSUED]
    note = out["note"]
    assert note.startswith("This build looks for 11 natures of document for Table 13: Invoices for outward supply; ")
    head, _, tail = note.partition("It does not look for the other 1 nature the form lists: ")
    assert tail.startswith("Revised Invoice. The product issues no such document, so it holds no numbers for it.")
    assert not any(n in head for n in NOT_ISSUED)


def test_a_nature_with_no_home_is_added_to_the_sentence_with_nothing_else_to_edit():
    out = t13.natures_note(ALL, [n for n in DECLARED if n != "Refund Voucher"])
    assert "the other 2 natures the form lists: Revised Invoice; Refund Voucher. The product issues none of them, so it holds no numbers for them." in out
    assert out.startswith("This build looks for 10 natures")


def test_one_nature_left_or_one_nature_read_is_singular():
    one_left = t13.natures_note(ALL, [n for n in ALL if n != "Revised Invoice"])
    assert ("It does not look for the other 1 nature the form lists: Revised Invoice. The product issues no such document, so it holds no "
            "numbers for it. Any this client issued in the period is not in this return and is for the CA to add on the portal.") in one_left
    assert t13.natures_note(ALL, ["Credit Note"]).startswith("This build looks for 1 nature of document for Table 13: Credit Note. ")


def test_a_table_that_looked_at_everything_has_no_sentence_to_say():
    assert t13.natures_note(ALL, ALL) == ""
    assert t13.not_read(ALL, ALL) == []


def test_the_sentences_never_say_what_the_client_must_declare():
    texts = [
        gstr1_builder.table_13_coverage(UNREAD)["note"],
        gstr1_builder.table_13_coverage(NONE_HELD, several_registrations=True)["note"],
        t13.challans_block(_challans(*dc.REASONS))["note"],
        t13.challans_block(_challans(dc.REASON_JOB_WORK, is_cancelled=True, went_out=False))["note"],
        t13.challans_block([])["note"], t13.challans_block(None)["note"],
        t13.vouchers_block([t13.Voucher("SI/1", "self_invoice")])["note"], t13.vouchers_block([])["note"], t13.vouchers_block(None)["note"],
    ]
    for text in texts:
        low = text.lower()
        for word in CLAIMS:
            assert word not in low, (word, text)
        assert "paise" not in low


# ══════════════════════════════════════════════════════════════════════════════
# 2. The answer about each kind
# ══════════════════════════════════════════════════════════════════════════════

def test_an_unreadable_register_is_not_a_nil_and_a_real_zero_is_a_reading():
    unread = t13.coverage(ALL, DECLARED, UNREAD)
    assert unread["challans"] == {"read": False, "count": None, "by_reason": [], "not_declared": None, "needs_answer": True,
                                  "note": t13.CHALLANS_NOT_READ}
    assert unread["vouchers"] == {"read": False, "count": None, "needs_answer": True, "note": t13.VOUCHERS_NOT_READ}
    none = t13.coverage(ALL, DECLARED, NONE_HELD)
    assert none["challans"]["read"] is True and none["challans"]["count"] == 0 and none["challans"]["needs_answer"] is False
    assert none["challans"]["note"] == t13.NO_CHALLANS and none["vouchers"]["note"] == t13.NO_VOUCHERS


def test_challans_the_form_names_are_said_to_be_in_the_table_under_the_forms_words_and_ask_nothing():
    out = t13.challans_block(_challans(dc.REASON_JOB_WORK, dc.REASON_JOB_WORK, dc.REASON_LIQUID_GAS))
    assert out["note"] == ('3 delivery challans issued in this period are in Table 13: 2 under "Delivery Challan for job work"; '
                           '1 under "Delivery Challan in case of liquid gas".')
    assert (out["count"], out["not_declared"], out["needs_answer"]) == (3, 0, False)
    assert t13.challans_block(_challans(dc.REASON_JOB_WORK))["note"].startswith("1 delivery challan issued in this period is in Table 13: 1 under ")


def test_a_challan_issued_for_a_supply_is_in_no_row_and_the_ca_is_asked():
    out = t13.challans_block(_challans(dc.REASON_JOB_WORK, dc.REASON_INVOICE_TO_FOLLOW, dc.REASON_SKD_CKD_OR_LOTS))
    assert (out["count"], out["not_declared"], out["needs_answer"]) == (3, 2, True)
    assert ("2 delivery challans issued in this period are not in Table 13: 1 for Supply — tax invoice to follow delivery (Rule 55(4)); "
            "1 for SKD/CKD or supplied in batches or lots (Rule 55(5)).") in out["note"]
    assert "none of them names this. Which row it goes in, if any, is for the CA to settle against the form." in out["note"]
    assert not t13.OtherDocuments(challans=_challans(dc.REASON_INVOICE_TO_FOLLOW, dc.REASON_SKD_CKD_OR_LOTS)).by_nature()


def test_a_cancelled_challan_is_counted_only_where_the_books_say_it_went_out():
    gone = _challans(dc.REASON_JOB_WORK, is_cancelled=True)
    untold = _challans(dc.REASON_JOB_WORK, is_cancelled=True, went_out=False)
    assert [d.is_cancelled for d in t13.OtherDocuments(challans=gone).by_nature()["Delivery Challan for job work"]] == [True]
    assert "1 of them was cancelled after going out and is in the table's cancelled count." in t13.challans_block(gone)["note"]
    assert not t13.OtherDocuments(challans=untold).by_nature()
    out = t13.challans_block(untold)
    assert out["count"] == 0 and out["note"] == t13.NO_CHALLANS + " 1 cancelled challan has no record of having gone out and is not counted."


def test_a_reason_outside_the_vocabulary_is_in_no_row_and_is_named_after_the_known_ones():
    rows = t13.by_reason({"zzz_other": 2, dc.REASON_JOB_WORK: 1})
    assert [r["reason"] for r in rows] == [dc.REASON_JOB_WORK, "zzz_other"] and rows[1]["label"] == "zzz_other"
    assert t13.challans_block(_challans("zzz_other"))["not_declared"] == 1


def test_the_two_reverse_charge_documents_are_said_under_the_forms_words():
    out = t13.vouchers_block([t13.Voucher("SI/1", "self_invoice"), t13.Voucher("SI/2", "self_invoice"), t13.Voucher("PV/1", "payment_voucher")])
    assert out == {"read": True, "count": 3, "needs_answer": False,
                   "note": 'Also in Table 13: 2 self-invoices under "Invoices for inward supply from unregistered person" and 1 payment voucher under "Payment Voucher".'}


# ══════════════════════════════════════════════════════════════════════════════
# 3. The service: the client's own challans in the window, and a failed read is said
# ══════════════════════════════════════════════════════════════════════════════

def _challan(db, *, on, reason=dc.REASON_JOB_WORK, status="issued", firm=FIRM, client=CLIENT, no=None, issued_at=None):
    return db.seed("delivery_challans", {
        "firm_id": firm, "client_id": client, "document_date": on, "reason": reason, "status": status, "issued_at": issued_at,
        "document_no": no or f"DC/{on}/{reason}/{status}/{firm}/{client}",
    })


def _voucher(db, *, on, no, kind="self_invoice", firm=FIRM, client=CLIENT, bill=None, deleted_at=None):
    return db.seed("rcm_documents", {"firm_id": firm, "client_id": client, "document_date": on, "kind": kind, "document_no": no,
                                     "purchase_bill_id": bill, "deleted_at": deleted_at})


def _table_13(db, period=JUNE, **kw):
    out = grs.gstr1_from_books(db, FIRM, CLIENT, period, GSTIN, **kw)
    return {d["doc_num"]: d for d in (out["payload"].get("doc_issue") or {}).get("doc_det", [])}


def test_the_documents_are_serial_ranges_in_the_forms_own_rows():
    db = FakeDB()
    for i in (1, 2, 3, 5):
        _challan(db, on="2026-06-10", no=f"DC/26-27/{i:03d}")
    _challan(db, on="2026-06-11", no="DC/26-27/006", status="cancelled", issued_at="2026-06-11T05:00:00+00:00")
    _challan(db, on="2026-06-11", no="DC/26-27/007", status="cancelled")
    _challan(db, on="2026-06-12", no="OT/9", reason=dc.REASON_NOT_A_SUPPLY)
    _challan(db, on="2026-06-12", no="IF/1", reason=dc.REASON_INVOICE_TO_FOLLOW)
    _voucher(db, on="2026-06-30", no="SI/001")
    _voucher(db, on="2026-06-30", no="PV/001", kind="payment_voucher")
    table = _table_13(db)
    assert sorted(table) == [2, 7, 9, 12]
    assert table[9]["doc_typ"] == "Delivery Challan for job work"
    assert table[9]["docs"] == [
        {"num": 1, "from": "DC/26-27/001", "to": "DC/26-27/003", "totnum": 3, "cancel": 0, "net_issue": 3},
        {"num": 2, "from": "DC/26-27/005", "to": "DC/26-27/006", "totnum": 2, "cancel": 1, "net_issue": 1}]
    assert table[2]["docs"][0]["from"] == "SI/001" and table[7]["docs"][0]["from"] == "PV/001"
    assert "IF/1" not in str(table)


def test_nothing_but_the_number_reaches_the_return():
    db = FakeDB()
    _challan(db, on="2026-06-10", no="DC/1")
    with_one = grs.gstr1_from_books(db, FIRM, CLIENT, JUNE, GSTIN)
    without = grs.gstr1_from_books(FakeDB(), FIRM, CLIENT, JUNE, GSTIN)
    a, b = dict(with_one["payload"]), dict(without["payload"])
    a.pop("doc_issue"), b.pop("doc_issue", None)
    assert a == b and with_one["taxable_total_paise"] == without["taxable_total_paise"]


def test_a_voucher_is_this_clients_this_windows_and_not_a_withdrawn_one():
    db = FakeDB()
    _voucher(db, on="2026-06-01", no="SI/1")
    _voucher(db, on="2026-05-31", no="SI/0")
    _voucher(db, on="2026-07-01", no="SI/2")
    _voucher(db, on="2026-06-10", no="SI/X", client=OTHER_CLIENT)
    _voucher(db, on="2026-06-10", no="SI/Y", firm=OTHER_FIRM)
    _voucher(db, on="2026-06-10", no="SI/Z", deleted_at="2026-06-11T00:00:00+00:00")
    assert [d["from"] for d in _table_13(db)[2]["docs"]] == ["SI/1"]


def test_a_document_goes_in_the_return_of_the_registration_it_was_issued_under(monkeypatch):
    main = registrations.Registration(gstin=GSTIN, state_code="27", is_primary=True)
    other = registrations.Registration(gstin="29AAPFU0939F1ZR", state_code="29", is_primary=False)
    monkeypatch.setattr("services.client_gst_registration_service.held", lambda *a, **k: [main, other])
    db = FakeDB()
    db.seed("purchase_bills", {"id": "b-29", "firm_id": FIRM, "client_id": CLIENT, "registration_gstin": other.gstin, "bill_date": "2026-06-05"})
    _voucher(db, on="2026-06-05", no="SI/29", bill="b-29")
    _challan(db, on="2026-06-05", no="DC/1")
    first = grs.gstr1_from_books(db, FIRM, CLIENT, JUNE, main.gstin)
    second = grs.gstr1_from_books(db, FIRM, CLIENT, JUNE, other.gstin)
    rows = lambda out: [d["doc_num"] for d in (out["payload"].get("doc_issue") or {}).get("doc_det", [])]  # noqa: E731
    assert rows(first) == [9] and rows(second) == [2]
    assert t13.NAMES_NO_REGISTRATION in second["table_13_coverage"]["note"]


def test_a_voucher_register_that_cannot_be_read_is_said_and_the_challans_still_go_in(monkeypatch):
    seen = []
    monkeypatch.setattr(t13svc, "capture_soft_failure", lambda exc, **ctx: seen.append(ctx["operation"]))

    class Broken(FakeDB):
        def table(self, name):
            if name == "rcm_documents":
                raise RuntimeError("PGRST: could not read")
            return super().table(name)

    db = Broken()
    _challan(db, on="2026-06-10", no="DC/1")
    out = grs.gstr1_from_books(db, FIRM, CLIENT, JUNE, GSTIN)
    assert out["table_13_coverage"]["vouchers"]["note"] == t13.VOUCHERS_NOT_READ
    assert [d["doc_num"] for d in out["payload"]["doc_issue"]["doc_det"]] == [9]
    assert seen == ["gstr1.table_13_vouchers"]


def _coverage(db, period=JUNE, **kw):
    return grs.gstr1_from_books(db, FIRM, CLIENT, period, GSTIN, **kw)["table_13_coverage"]


def test_it_counts_what_left_this_clients_premises_in_this_window_and_nothing_else():
    db = FakeDB()
    _challan(db, on="2026-06-10")                                          # issued, job work
    _challan(db, on="2026-06-12", status="received_back")                  # left and came back
    _challan(db, on="2026-06-30", reason=dc.REASON_ON_APPROVAL)            # last day, inclusive
    _challan(db, on="2026-06-01", reason=dc.REASON_LIQUID_GAS)             # first day, inclusive
    _challan(db, on="2026-06-15", status="draft")                          # never left
    _challan(db, on="2026-06-16", status="cancelled", reason=dc.REASON_LIQUID_GAS)
    _challan(db, on="2026-05-31")                                          # the day before
    _challan(db, on="2026-07-01")                                          # the day after
    _challan(db, on="2026-06-10", client=OTHER_CLIENT)                     # another client of the same firm
    _challan(db, on="2026-06-10", firm=OTHER_FIRM)                         # another firm's, same client id
    cov = _coverage(db)["challans"]
    assert cov["read"] is True
    assert cov["count"] == 4
    assert {r["reason"]: r["count"] for r in cov["by_reason"]} == {
        dc.REASON_JOB_WORK: 2, dc.REASON_ON_APPROVAL: 1, dc.REASON_LIQUID_GAS: 1}
    assert cov["note"].startswith("4 delivery challans issued in this period are in Table 13: ")


def test_a_quarterly_filers_window_is_the_quarter_and_a_monthly_one_is_the_month():
    db = FakeDB()
    _challan(db, on="2026-04-20")
    _challan(db, on="2026-05-20")
    _challan(db, on="2026-06-20")
    quarter = grs.gstr1_from_books(db, FIRM, CLIENT, "042026", GSTIN,
                                   frequency=registrations.QUARTERLY)["table_13_coverage"]
    month = grs.gstr1_from_books(db, FIRM, CLIENT, "042026", GSTIN)["table_13_coverage"]
    assert quarter["challans"]["count"] == 3
    assert month["challans"]["count"] == 1


def test_a_client_with_no_challan_is_told_there_was_none_and_the_natures_not_issued_here_are_still_named():
    cov = _coverage(FakeDB())
    assert cov["challans"]["note"] == t13.NO_CHALLANS
    assert cov["not_read_natures"] == NOT_ISSUED


def test_a_failed_read_says_it_could_not_look_and_the_return_still_builds(monkeypatch):
    seen = []
    monkeypatch.setattr(t13svc, "capture_soft_failure", lambda exc, **ctx: seen.append((exc, ctx)))

    class Broken(FakeDB):
        def table(self, name):
            if name == "delivery_challans":
                raise RuntimeError("PGRST: could not read")
            return super().table(name)

    out = grs.gstr1_from_books(Broken(), FIRM, CLIENT, JUNE, GSTIN)
    cov = out["table_13_coverage"]["challans"]
    assert cov == {"read": False, "count": None, "by_reason": [], "not_declared": None, "needs_answer": True, "note": t13.CHALLANS_NOT_READ}
    assert out["table_13_coverage"]["not_read_natures"] == NOT_ISSUED
    assert "payload" in out and isinstance(out["payload_gaps"], list)
    # It is reported to the people who run the service, not swallowed.
    assert len(seen) == 1 and seen[0][1]["operation"] == "gstr1.table_13_challans"
    assert seen[0][1]["firm_id"] == FIRM and seen[0][1]["client_id"] == CLIENT


def test_the_coverage_is_not_a_gap_so_it_cannot_make_a_return_a_draft_or_a_difference_in_the_tie_out():
    clean = grs.gstr1_from_books(FakeDB(), FIRM, CLIENT, JUNE, GSTIN)
    db = FakeDB()
    for reason in dc.REASONS:
        _challan(db, on="2026-06-10", reason=reason)
    with_challans = grs.gstr1_from_books(db, FIRM, CLIENT, JUNE, GSTIN)
    assert with_challans["table_13_coverage"]["challans"]["count"] == 6
    # Same gaps with six challans in the books as with none: nothing in `payload_gaps` is about them.
    assert ([g["kind"] for g in with_challans["payload_gaps"]]
            == [g["kind"] for g in clean["payload_gaps"]])
    assert not any("challan" in g["reason"].lower() or "Table 13" in g["reason"] for g in with_challans["payload_gaps"])
    # And no new gap kind exists for it.
    assert not [k for k in vars(gstr1_builder) if k.startswith("GAP_") and "CHALLAN" in k]


def test_the_rebuild_that_compares_a_filed_return_with_the_books_does_not_pay_for_it(monkeypatch):
    from services import gst_exception_service

    asked = {}

    def fake(db, firm_id, client_id, period, gstin, **kw):
        asked.update(kw)
        return {"payload": {}, "payload_gaps": []}

    monkeypatch.setattr(grs, "gstr1_from_books", fake)
    gst_exception_service.drift_since_filing(FakeDB(), FIRM, CLIENT, JUNE, GSTIN, {})
    assert asked.get("with_table_13_coverage") is False
    assert asked.get("reconcile_to_ledger") is False


def test_a_build_that_is_not_asked_for_it_reads_no_challan_and_says_none_not_zero():
    reads = []

    class Spy(FakeDB):
        def table(self, name):
            reads.append(name)
            return super().table(name)

    out = grs.gstr1_from_books(Spy(), FIRM, CLIENT, JUNE, GSTIN, with_table_13_coverage=False)
    assert out["table_13_coverage"] is None
    assert "delivery_challans" not in reads
    asked = grs.gstr1_from_books(Spy(), FIRM, CLIENT, JUNE, GSTIN)
    assert asked["table_13_coverage"] is not None


@pytest.fixture
def routed(monkeypatch):
    """The three routes that build a GSTR-1 from the books, driven for real over a FakeDB holding ONE issued challan in June 2026 (and one
    in another client's books). Only the access check, the registration lookup and the amendment fold are stubbed: whose books are read and
    what the fold carries are other tests' questions, and this one asks whether the key reaches the caller."""
    import routers.gst as g
    from services.gst_from_books import books_registration, books_returns
    from tests import seams

    db = FakeDB()
    _challan(db, on="2026-06-10", reason=dc.REASON_JOB_WORK)
    _challan(db, on="2026-06-10", reason=dc.REASON_JOB_WORK, client=OTHER_CLIENT)
    monkeypatch.setattr("core.supabase_client.get_supabase", lambda: db)
    seams.put(monkeypatch, "gst", "assert_client_access", lambda *a, **k: None)
    monkeypatch.setattr(books_registration, "_client_registration",
                        lambda *a, **k: registrations.Registration(gstin=GSTIN, state_code="27", is_primary=True))
    monkeypatch.setattr(books_returns, "_with_outstanding_amendments", lambda *a, **k: ({}, _gst_answers.amendments()))
    user = {"firm_id": FIRM, "id": "u-13", "auth_user_id": "auth-13", "email": "ca@13.test", "role": "Partner"}
    return g, user


def _one_challan(data):
    cov = data["table_13_coverage"]
    assert cov is not None, "the route dropped the coverage"
    assert cov["challans"]["read"] is True and cov["challans"]["count"] == 1
    assert [r["reason"] for r in cov["challans"]["by_reason"]] == [dc.REASON_JOB_WORK]
    assert cov["not_read_natures"] == NOT_ISSUED


def test_the_from_books_route_hands_the_coverage_on_with_the_amendments_in(routed):
    g, user = routed
    _one_challan(g.gstr1_from_books_endpoint(books_returns.GSTR1FromBooksRequest(client_id=CLIENT, period=JUNE), current_user=user)["data"])


def test_the_from_books_route_hands_the_coverage_on_with_the_amendments_out(routed):
    g, user = routed
    req = books_returns.GSTR1FromBooksRequest(client_id=CLIENT, period=JUNE, include_amendments=False)
    data = g.gstr1_from_books_endpoint(req, current_user=user)["data"]
    _one_challan(data)
    assert data["amendments"] == {"included": False}


def test_the_with_amendments_route_hands_the_coverage_on(routed):
    g, user = routed
    _one_challan(g.gstr1_with_amendments_endpoint(books_returns.FromBooksRequest(client_id=CLIENT, period=JUNE), current_user=user)["data"])


def test_the_reads_are_scoped_paged_and_outside_the_return_builder():
    import inspect

    for fn in (t13svc.issued_challans, t13svc.issued_vouchers):
        src = inspect.getsource(fn)
        assert '.eq("firm_id", firm_id).eq("client_id", client_id)' in src and "fetch_all(" in src
    # The return builder does not name the table: `test_no_return_builder_reads_any_of_the_six_tables` keeps the builders off documents that
    # do not declare a supply, and this module is the one reader, which hands over a number and nothing else.
    assert "delivery_challans" not in inspect.getsource(grs)
    assert "delivery_challans" not in inspect.getsource(gstr1_builder)


# ══════════════════════════════════════════════════════════════════════════════
# 4. The browser drive speaks the server's sentences, word for word
# ══════════════════════════════════════════════════════════════════════════════

import json
import re
from services.gst_from_books import books_returns

DRIVE = (Path(__file__).resolve().parents[3] / "apps" / "web" / "scripts" / "drive" / "scenarios" / "table13Coverage.mjs")


def _drive_block(name: str) -> dict:
    """The JSON of `const NAME = {...};` in the drive, which writes each served block on one line."""
    m = re.search(rf"^const {name} = (\{{.*\}});$", DRIVE.read_text(encoding="utf-8"), re.M)
    assert m, f"{name} is no longer written as a one-line constant in {DRIVE.name}, so the drive's copy of the server's answer cannot be compared"
    return json.loads(m.group(1))


@pytest.mark.parametrize("name,documents", [
    ("MIXED", t13.OtherDocuments(challans=_challans(dc.REASON_JOB_WORK, dc.REASON_JOB_WORK, dc.REASON_INVOICE_TO_FOLLOW),
                                 vouchers=[t13.Voucher("SI/1", "self_invoice")])),
    ("PLACED", t13.OtherDocuments(challans=_challans(dc.REASON_JOB_WORK, dc.REASON_JOB_WORK), vouchers=[])),
    ("UNREAD", UNREAD),
    ("NONE", NONE_HELD),
])
def test_the_drives_answers_are_what_the_rule_says(name, documents):
    assert _drive_block(name) == gstr1_builder.table_13_coverage(documents)


def test_the_comparison_with_a_filed_return_never_reads_table_13():
    """Why the rebuild may leave the challans and vouchers out: a filed return that declares them does not differ from a rebuild without."""
    from domain.gst.exception_report import compare_payloads

    filed = {"doc_issue": {"doc_det": [{"doc_num": 9, "docs": [{"num": 1, "from": "DC1", "to": "DC4", "totnum": 4, "cancel": 0, "net_issue": 4}]}]}}
    assert compare_payloads(filed, {}) == compare_payloads({}, {})

