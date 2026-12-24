"""POST-A-732, the e-invoice and e-way bill sentences: each corrected sentence is held to the words of the stored text it rests on.

What was wrong on 24-12-2026, sentence by sentence:

  * the classes left out of e-invoicing were put on "the first proviso to Rule 48(4)". The sub-rule has one proviso, a power for the
    Commissioner to exempt for a specified period; the classes are left out by Notification 13/2020-Central Tax itself;
  * one sentence said of an export, an SEZ supply and a deemed export alike that "the sub-rule names exports ... the recipient's
    registration does not enter it". The NOTIFICATION names a supply "to a registered person or for exports", and NIC takes an SEZ
    supply or a deemed export only with the recipient's GSTIN;
  * how far a later change to the turnover limit was looked for named a list read on a day; Notification 04/2026-Central Tax recites
    the last amendment before it;
  * the goods that need no e-way bill left out "other than de-oiled cake" and gave the Annexure to the wrong instrument;
  * the extension of an e-way bill was said to be allowed "where a consignment is still in transit", with none of the rule's conditions;
  * the ITC-04 gap said the form asks for the job worker's challan, which it does only where a fresh challan had to be issued.
"""
from pathlib import Path

from domain.gst import eway, eway_expiry, irn_scope, itc_04
from domain.gst import treatment as _treatment

_SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"


def _text(*parts: str) -> str:
    return " ".join((_SOURCES.joinpath(*parts)).read_text(encoding="utf-8").split())


RULES_1 = _text("gst-notifications", "cgst-rules-consolidated-to-2022-12-26-part-1.txt")
RULES_2 = _text("gst-notifications", "cgst-rules-consolidated-to-2022-12-26-part-2.txt")
N13 = _text("gst-notifications", "13-2020-central-tax-as-amended-to-2022-08-01-cbic-reference-text.txt")
N04 = _text("gst-notifications", "04-2026-central-tax.txt")
NIC = _text("e-invoice", "generate-irn-api-and-validations.txt")
FORM_ITC_04 = _text("gst-notifications", "FORM-GST-ITC-04-cbic-forms-page-copy.txt")


def test_the_classes_left_out_are_the_notifications_and_the_sub_rule_has_one_proviso():
    sub_rule = RULES_1[RULES_1.index("[(4) The invoice shall be prepared by such class of registered persons"):]
    sub_rule = sub_rule[:sub_rule.index("(5) Every invoice issued by a person to whom sub-rule (4) applies")]
    assert sub_rule.count("Provided") == 1
    assert "Provided that the Commissioner may, on the recommendations of the Council, by notification, exempt" in sub_rule
    for words in ("a government department, a local authority,", "a Special Economic Zone unit and",
                  "those referred to in sub-rules (2), (3), (4) and (4A) of rule 54"):
        assert words in N13
    said = irn_scope._exempted_classes_sentence()
    assert "Notification 13/2020-Central Tax" in said and "proviso" not in said
    assert len(irn_scope.EXEMPTED_CLASSES) == 6


def test_the_supply_limb_is_the_notifications_and_an_sez_supply_is_not_a_limb_of_its_own():
    assert "to a registered person" in N13 and "[or for exports]" in N13
    assert ("SEZWP and SEZWOP supply type is allowed only if the taxpayer type of recipient GSTIN is ‘SEZ Unit’ or ‘SEZ Developer’"
            in NIC)
    assert "Deemed exports is allowed for recipient taxpayers with taxpayer type as Regular or Casual" in NIC
    for kind in (_treatment.EXPORT_WITH_PAYMENT, _treatment.EXPORT_WITHOUT_PAYMENT):
        in_scope, reason, _ = irn_scope.supply_scope(treatment=kind, recipient_gstin=None)
        assert in_scope and "for exports" in reason and "does not enter it" in reason
    for kind in (_treatment.SEZ_WITH_PAYMENT, _treatment.SEZ_WITHOUT_PAYMENT, _treatment.DEEMED_EXPORT):
        in_scope, reason, _ = irn_scope.supply_scope(treatment=kind, recipient_gstin=None)
        # The verdict did not move: with no GSTIN recorded it is still listed as owing an IRN.
        assert in_scope and "registered person" in reason and "recipient's GSTIN" in reason
        assert "does not enter it" not in reason and "sub-rule names" not in reason
    in_scope, reason, _ = irn_scope.supply_scope(treatment=_treatment.REGULAR, recipient_gstin=None)
    assert not in_scope and "to a registered person or for exports" in reason


def test_how_far_a_later_limit_was_looked_for_is_what_the_2026_notification_recites():
    assert "Notification No. 04/2026– Central Tax" in N04 and "dated the 26th of October, 2026" in N04
    assert "were last amended, vide notification No. 10/2023-Central Tax" in N04
    assert "ten crore" not in N04 and "five crore" not in N04      # it changes the supplies reached, and no limit
    said = irn_scope.LATER_CHANGES_CHECKED_TO
    assert "04/2026-Central Tax of 26 October 2026" in said and "10/2023" in said


def test_an_invoice_before_commencement_cites_the_notifications_own_date():
    assert "This notification shall come into force from the 1st October, 2020" in N13
    out = irn_scope.assess(treatment=_treatment.REGULAR, recipient_gstin="27AAPFU0939F1ZV", invoice_date="2020-09-30",
                           highest_aato_paise=900_00_00_000_00)
    assert out.verdict == "not_required"
    assert "Notification 13/2020-Central Tax" in out.reason and "came into force on" in out.reason
    assert "notified no class" not in out.reason


def test_the_goods_that_need_no_eway_bill_are_worded_as_rule_138_14_words_them():
    assert "(a) where the goods being transported are specified in Annexure;" in RULES_2
    assert ("(e) where the goods, other than de-oiled cake, being transported, are specified in the Schedule appended to Notification "
            "No 2/2017- Central tax (Rate)") in RULES_2
    said = eway.EXEMPT_GOODS_NOT_SAID
    assert "the Annexure to Rule 138" in said and "other than de-oiled cake" in said and "its Annexure" not in said


def test_an_extension_carries_the_rules_conditions():
    assert ("Provided further that where, under circumstances of an exceptional nature, including trans-shipment, the goods cannot be "
            "transported within the validity period of the e-way bill, the transporter may extend the validity period") in RULES_2
    assert "Provided also that the validity of the e-way bill may be extended within eight hours from the time of its expiry" in RULES_2
    said = eway_expiry.EXTENSION_IS_THE_ACTION
    for words in ("exceptional nature", "trans-shipment", "the transporter", "within eight hours from the time of its expiry",
                  "second and third provisos to Rule 138(10)"):
        assert words in said
    assert "still in transit" not in said


def test_the_job_workers_challan_is_asked_for_only_where_a_fresh_one_had_to_be_issued():
    assert ("Columns (2) & (3) in Table (A) and Table (B) are mandatory in cases where fresh challan are required to be issued by the "
            "job worker. Otherwise, columns (2) & (3) in Table (A) and Table (B) are optional.") in FORM_ITC_04
    import inspect
    src = " ".join(inspect.getsource(itc_04).split())
    assert "where the job worker had to issue a fresh" in src and "and the form asks for its number" not in src
