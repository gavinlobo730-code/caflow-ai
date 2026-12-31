"""A bank's OFX or QFX export is read without mapping a column (POST-B-242).

The file names each value, the account and the currency. So nothing is detected, a file of another account is refused before a line is stored,
and a row that contradicts itself is named to the CA and not guessed.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from domain.banking import ofx
from domain.banking.normalizer import StatementParseError, inspect_statement, parse_statement_detailed
from main import app
from routers import banking
from tests import seams
from tests.e2e_harness import FakeDB

ITS_CLIENTS = {"F": ["CLI"]}


SGML = b"""OFXHEADER:100
DATA:OFXSGML
VERSION:102
ENCODING:USASCII
CHARSET:1252

<OFX><SIGNONMSGSRSV1><SONRS><STATUS><CODE>0<SEVERITY>INFO</STATUS><DTSERVER>20261006</SONRS></SIGNONMSGSRSV1>
<BANKMSGSRSV1><STMTTRNRS><TRNUID>1<STMTRS><CURDEF>INR
<BANKACCTFROM><BANKID>HDFC<ACCTID>XXXXXXXX4321<ACCTTYPE>CURRENT</BANKACCTFROM>
<BANKTRANLIST><DTSTART>20261001<DTEND>20261005
<STMTTRN><TRNTYPE>DEBIT<DTPOSTED>20261001<TRNAMT>-590.00<FITID>A1<NAME>BANK CHARGES<MEMO>CHG QTR &amp; GST
<STMTTRN><TRNTYPE>CHECK<DTPOSTED>20261002120000[+5.5:IST]<TRNAMT>-1,25,000.00<FITID>A2<CHECKNUM>000123<NAME>SHARMA TRADERS
<STMTTRN><TRNTYPE>XFER<DTPOSTED>20261002200000.000[0:GMT]<TRNAMT>50000<FITID>A3<NAME>ACME LTD<MEMO>NEFT ACME LTD INV 7
<STMTTRN><TRNTYPE>OTHER<DTPOSTED>20261003<TRNAMT>0.00<FITID>A4<MEMO>LIMIT RENEWED
</BANKTRANLIST><LEDGERBAL><BALAMT>75410.50<DTASOF>20261005</LEDGERBAL><AVAILBAL><BALAMT>99999.00<DTASOF>20261005</AVAILBAL>
</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>"""

XML = b"""<?xml version="1.0" encoding="UTF-8"?><?OFX OFXHEADER="200" VERSION="211"?>
<OFX><CREDITCARDMSGSRSV1><CCSTMTTRNRS><CCSTMTRS><CURDEF>INR</CURDEF><CCACCTFROM><ACCTID>4111-1111-1111-9876</ACCTID></CCACCTFROM>
<BANKTRANLIST><STMTTRN><TRNTYPE>POS</TRNTYPE><DTPOSTED>20261001</DTPOSTED><TRNAMT>-1200,50</TRNAMT><FITID>1</FITID>
<NAME><![CDATA[SWIGGY <BLR>]]></NAME></STMTTRN></BANKTRANLIST></CCSTMTRS></CCSTMTTRNRS></CREDITCARDMSGSRSV1></OFX>"""


def _one(txn: bytes) -> bytes:
    head, rest = SGML.split(b"<STMTTRN>", 1)
    return head + b"<STMTTRN>" + txn + b"\n</BANKTRANLIST>" + rest.split(b"</BANKTRANLIST>", 1)[1]


def test_the_older_spelling_is_read_whole():
    read = parse_statement_detailed("oct.ofx", SGML)
    assert [(t.transaction_date, t.description, t.reference_no, t.debit_paise, t.credit_paise) for t in read.transactions] == [
        ("2026-10-01", "BANK CHARGES CHG QTR & GST", None, 59_000, 0),
        ("2026-10-02", "SHARMA TRADERS", "000123", 12_500_000, 0),
        ("2026-10-03", "NEFT ACME LTD INV 7", None, 0, 5_000_000)], "20:00 GMT on the 2nd is the 3rd in India"
    assert read.unread_rows == () and read.printed_totals is None
    says = read.names_account
    assert (says.account_no, says.currency, says.stated_balance_paise, says.stated_balance_on) == ("XXXXXXXX4321", "INR", 7_541_050, "2026-10-05")


def test_the_xml_spelling_and_a_card_are_read_too():
    read = parse_statement_detailed("card.QFX", XML)
    assert [(t.description, t.debit_paise) for t in read.transactions] == [("SWIGGY <BLR>", 120_050)]
    assert read.names_account.account_no == "4111-1111-1111-9876"


@pytest.mark.parametrize("txn, column, cell", [
    (b"<TRNTYPE>DEBIT<DTPOSTED>20261001<TRNAMT>590.00<NAME>CHARGES", "amount", "DEBIT 590.00"),
    (b"<TRNTYPE>DEP<DTPOSTED>20261001<TRNAMT>-590.00<NAME>CASH", "amount", "DEP -590.00"),
    (b"<TRNTYPE>OTHER<DTPOSTED>20261001<TRNAMT>12x4<NAME>CHARGES", "amount", "12x4"),
    (b"<TRNTYPE>OTHER<DTPOSTED>20261301<TRNAMT>-5.00<NAME>CHARGES", "date", "20261301"),
    (b"<TRNTYPE>OTHER<DTPOSTED>20261001<TRNAMT>-5.00<NAME>AWS<CURRENCY><CURRATE>83<CURSYM>USD</CURRENCY>", "currency", "USD"),
])
def test_a_row_that_cannot_be_read_is_named_and_not_guessed(txn, column, cell):
    read = parse_statement_detailed("a.ofx", _one(txn + b"\n<STMTTRN><TRNTYPE>OTHER<DTPOSTED>20261001<TRNAMT>-1.00<NAME>FINE"))
    assert [t.description for t in read.transactions] == ["FINE"]
    assert [(u.column, u.cell) for u in read.unread_rows] == [(column, cell)]


def test_a_file_whose_every_row_is_unread_says_which_and_loads_nothing():
    with pytest.raises(StatementParseError, match="DEBIT 590.00"):
        parse_statement_detailed("a.ofx", _one(b"<TRNTYPE>DEBIT<DTPOSTED>20261001<TRNAMT>590.00<NAME>CHARGES"))


@pytest.mark.parametrize("content, says", [
    (b"Date,Narration\n1,2", "no <OFX> section"),
    (b"<OFX><INVSTMTMSGSRSV1><INVSTMTRS></INVSTMTRS></INVSTMTMSGSRSV1></OFX>", "investment statement is not read"),
    (SGML.replace(b"</STMTTRNRS>", b"</STMTTRNRS><STMTTRNRS><STMTRS><BANKACCTFROM><ACCTID>00009999</BANKACCTFROM></STMTRS></STMTTRNRS>"), "statements of 2 accounts"),
    (_one(b"").replace(b"<STMTTRN>", b""), "No transactions found"),
])
def test_a_file_that_is_not_one_statement_is_refused_in_words(content, says):
    with pytest.raises(StatementParseError, match=says):
        parse_statement_detailed("a.ofx", content)


def test_an_entity_a_file_defines_is_never_expanded():
    planted = XML.replace(b"<OFX>", b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><OFX>', 1).replace(b"SWIGGY <BLR>", b"&e;")
    assert parse_statement_detailed("a.ofx", planted).transactions[0].description == "&e;"


def test_there_is_no_column_to_map_and_the_refusal_says_so():
    with pytest.raises(StatementParseError, match="no columns to map"):
        inspect_statement("a.ofx", SGML)


@pytest.mark.parametrize("theirs, ours, refused", [
    ("XXXXXXXX4321", "50100012344321", False), ("XXXXXXXX4321", "50100012349999", True), ("XX21", "50100012349999", False), (None, "9999", False)])
def test_another_accounts_file_is_told_by_its_last_four_digits(theirs, ours, refused):
    assert bool(ofx.account_mismatch(theirs, ours)) is refused


def test_a_dollar_file_is_not_a_rupee_accounts():
    assert "USD" in ofx.currency_mismatch("USD", "INR") and ofx.currency_mismatch("USD", None)
    assert ofx.currency_mismatch(None, "USD") is None and ofx.currency_mismatch("inr", "INR") is None


@pytest.fixture()
def world(monkeypatch):
    db = FakeDB()
    db.seed("bank_accounts", {"id": "B1", "firm_id": "F", "client_id": "CLI", "account_no": "50100012344321", "currency": "INR",
                              "coa_account_id": "L1", "bank_name": "HDFC", "is_active": True})
    seams.put(monkeypatch, "banking", "_db", lambda: db)
    seams.put(monkeypatch, "banking", "assert_client_access", lambda *a, **k: None)
    return db


def _file(content, name="oct.ofx"):
    import io
    from starlette.datastructures import UploadFile
    return UploadFile(filename=name, file=io.BytesIO(content))


def _upload(content, name="oct.ofx"):
    return banking.upload_statement(
        file=_file(content, name), client_id="CLI", bank_name="HDFC", account_number=None, bank_account_id="B1", column_mapping=None,
        save_mapping=False, opening_balance_paise=None, closing_balance_paise=None, allow_vision=False, acknowledge_totals_mismatch=None,
        pdf_password=None, current_user={"firm_id": "F", "id": "u1", "auth_user_id": "a1", "email": "ca@f.test", "role": "Partner"})["data"]


def test_the_upload_stores_the_lines_shows_the_banks_balance_and_a_second_upload_adds_nothing(world):
    first = _upload(SGML)
    assert (first["imported"], first["duplicates_skipped"]) == (3, 0)
    assert first["stated_balance"] == {"balance_paise": 7_541_050, "on": "2026-10-05"}
    assert not first["verified"], "a balance with no opening balance proves nothing"
    assert world.rows("bank_statements")[0]["source_format"] == "ofx"
    assert len(world.rows("bank_transactions")) == 3
    again = _upload(SGML + b"\n")
    assert (again["imported"], again["duplicates_skipped"]) == (0, 3)


def test_another_accounts_file_stores_nothing(world):
    with pytest.raises(HTTPException) as refused:
        _upload(SGML.replace(b"XXXXXXXX4321", b"XXXXXXXX8888"))
    assert refused.value.status_code == 422 and "ending 8888" in refused.value.detail
    assert not world.rows("bank_transactions") and not world.rows("bank_statements")


def test_the_door_takes_the_ending_and_names_it_when_another_is_refused():
    answer = TestClient(app).post(
        "/api/banking/statements/upload", headers={"X-User-Role": "Partner", "X-Firm-Id": "F"},
        files={"file": ("a.docx", b"x")}, data={"client_id": "CLI", "bank_account_id": "B1"})
    assert ".ofx" in answer.text and ".qfx" in answer.text
