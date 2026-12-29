"""The assistant's statutory facts are generated from the registries, for the
year it is NOW, and name both Acts (ai-19).

WHAT WAS WRONG
    Only the TDS block of the prompt was generated. The slabs, the §87A rebate,
    the surcharge ladder, the e-invoice threshold and the GST registration
    thresholds were typed text for FY 2025-26; the prompt was a module-level
    string built ONCE at import, so a process that stayed up across 1 April kept
    briefing the model for a year that had ended; and neither the assistant nor
    the copilot prompt knew that the Income-tax Act 2025 took over the TDS
    vocabulary on 01-04-2026. For a payment on 15 May 2026 the chat cited the
    1961 section, which that Act's successor does not contain, while
    `domain/tds/vocabulary` held the whole mapping and the product's own 26Q
    already used it.

WHAT THESE ASSERT
    A change to a registry changes the prompt with NO other edit — each block is
    tested by moving its registry and reading the prompt, which is the only way to
    show a block is derived rather than retyped. The clock is moved the same way.
    `tests/test_system_prompts_agree_with_the_code.py` carries the older checks
    (the Q4 date, the TDS thresholds); this file carries the new ones.
"""
from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import core.ist_clock as clock
from core.auth import get_current_user
from domain.ai import groq_text, statutory_brief as sb
from domain.day_text import day_text
from domain.gst import irn_scope
from domain.income_tax import statutory_rates as sr
from domain.tds import section_rates
from domain.tds import vocabulary as vocab
from routers import assistant

TODAY = date(2026, 10, 1)          # FY 2026-27, a 2025-Act period


def _prompt(today: date = TODAY) -> str:
    return assistant.build_system_prompt(today)


# ── the income-tax block is the registry ─────────────────────────────────────

def test_the_slab_block_reads_exactly_as_the_registry_says():
    p = _prompt()
    assert ("- New Tax Regime (default): 0-4L Nil, 4L-8L 5%, 8L-12L 10%, 12L-16L 15%, "
            "16L-20L 20%, 20L-24L 25%, above 24L 30%") in p
    assert "- Old Tax Regime slabs (below 60): 0-2.5L Nil, 2.5L-5L 5%, 5L-10L 20%, above 10L 30%" in p
    assert "- Old Tax Regime slabs (60 to 79): 0-3L Nil, 3L-5L 5%, 5L-10L 20%, above 10L 30%" in p
    assert "- Old Tax Regime slabs (80 and above): 0-5L Nil, 5L-10L 20%, above 10L 30%" in p
    assert "- Surcharge: 10% (50L-1Cr), 15% (1Cr-2Cr), 25% (2Cr-5Cr), 37% (above 5Cr)" in p
    assert "capped at 25% under the new regime" in p
    assert "- Health & Education Cess: 4% on tax plus surcharge" in p
    # The rebate reaches the tax at the slab rates only (s.156(3) of the 2025 Act; the proviso the Finance Act 2025 put in s.87A).
    assert "no tax payable at the slab rates if total income <= Rs 12,00,000, capped at Rs 60,000" in p
    assert "Standard deduction for salaried: Rs 75,000 under the new regime, Rs 50,000 under the old" in p
    assert "no marginal relief" in p, "the old regime's rebate is a hard cliff and must say so"


def test_moving_the_registry_moves_the_prompt_with_no_other_edit(monkeypatch):
    """The regression that matters: a figure typed into the prose passes on the day
    it is written and drifts the first time the Finance Act moves it."""
    real = sr.RATES_BY_FY[sr.LATEST_VERIFIED_FY]
    moved = replace(
        real,
        new_regime_rebate=replace(real.new_regime_rebate, threshold_paise=15_00_000_00),
        new_regime_slabs=(sr.SlabBracket(5_00_000_00, 0), sr.SlabBracket(None, 35)),
        cess_percent=5,
    )
    monkeypatch.setitem(sr.RATES_BY_FY, sr.LATEST_VERIFIED_FY, moved)
    p = _prompt()
    assert "no tax payable at the slab rates if total income <= Rs 15,00,000" in p
    assert "New Tax Regime (default): 0-5L Nil, above 5L 35%" in p
    assert "Cess: 5% on tax plus surcharge" in p
    assert "Rs 12,00,000" not in p, "the old figure survived somewhere in the prose"


def test_the_table_is_headed_with_the_verified_year_and_the_current_one_is_named_with_its_gap(monkeypatch):
    # FY 2026-27 was verified on 05-12-2026; the gap sentence is proved on it put back as unverified.
    from tests._an_unverified_year import an_unverified_2026_27
    an_unverified_2026_27(monkeypatch)
    p = _prompt()
    heading = next(ln for ln in p.splitlines() if ln.startswith("INCOME TAX RATES"))
    assert f"verified for FY {sr.LATEST_VERIFIED_FY} / AY 2026-27" in heading
    assert "Finance Act 2025" in heading
    status = next(ln for ln in p.splitlines() if ln.startswith("STATUS OF THE CURRENT YEAR"))
    assert "FY 2026-27" in status and sr.fy_rate_gap("2026-27") in status


def test_a_year_the_registry_does_not_hold_says_so_in_the_registrys_words():
    p = _prompt(date(2031, 6, 1))
    assert "STATUS OF THE CURRENT YEAR (FY 2031-32)" in p
    assert sr.fy_rate_gap("2031-32") in p, "the substitution sentence is not in the prompt"
    assert section_rates.fy_rate_gap("2031-32") in p
    assert "TDS, FY 2031-32" in p


def test_a_verified_year_carries_no_gap_sentence(monkeypatch):
    verified = replace(sr.RATES_BY_FY["2026-27"], verified=True)
    monkeypatch.setitem(sr.RATES_BY_FY, "2026-27", verified)
    monkeypatch.setattr(sr, "LATEST_VERIFIED_FY", "2026-27")
    p = _prompt()
    # The Income-tax Act 2025 has a tax year (s.3) and no assessment year, so a year under it is headed with none (POST-A-732).
    assert "verified for tax year 2026-27, the Income-tax Act 2025's name (s.3) for FY 2026-27" in p and "AY 2027-28" not in p
    assert "Finance Act 2026" in p
    assert "carried forward" not in p.split("INCOME TAX RATES")[1].split("INCOME-TAX ACT 1961")[0]
    assert "has verified them against its Finance Act" in p


# ── the clock, not a constant ────────────────────────────────────────────────

def test_the_prompt_is_built_per_request_and_not_at_import(monkeypatch):
    """`SYSTEM_PROMPT` is a computed attribute: reading it twice across a financial
    year boundary gives two different prompts, which a string built at import
    cannot."""
    monkeypatch.setattr(clock, "ist_today", lambda: date(2027, 3, 31))
    before = assistant.SYSTEM_PROMPT
    monkeypatch.setattr(clock, "ist_today", lambda: date(2027, 4, 1))
    after = assistant.SYSTEM_PROMPT
    assert "TDS, FY 2026-27" in before and "TDS, FY 2027-28" in after
    assert before != after


def test_the_handler_builds_the_prompt_at_request_time_and_does_not_read_a_frozen_one():
    """Asked of the CODE, not its text: the handler's own comments name the old
    constant (they explain why it is not used), and a substring test would fail
    on the explanation."""
    import ast
    import inspect
    import textwrap
    tree = ast.parse(textwrap.dedent(inspect.getsource(assistant.assistant)))
    called = {n.func.id for n in ast.walk(tree)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    read = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | \
           {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert "build_system_prompt" in called
    assert "SYSTEM_PROMPT" not in read


# ── both Acts ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind", vocab.STATEMENT_KINDS)
def test_every_statement_form_is_given_under_both_acts(kind):
    old = vocab.statement_form(kind, fy_label="2025-26")
    new = vocab.statement_form(kind, fy_label="2026-27")
    assert f"Form {old} -> Form {new}" in _prompt()


@pytest.mark.parametrize("kind", vocab.CERTIFICATE_KINDS)
def test_every_certificate_form_is_given_under_both_acts(kind):
    old = vocab.certificate_form(kind, fy_label="2025-26")
    new = vocab.certificate_form(kind, fy_label="2026-27")
    assert f"Form {old} -> Form {new}" in _prompt()


@pytest.mark.parametrize("section", ["192", "194C", "194J", "195", "206C"])
def test_a_section_is_given_under_both_numberings(section):
    new = vocab.section_code(section, fy_label="2026-27")
    assert f"s.{section} -> s.{new}" in _prompt()


def test_the_event_rule_and_the_refusals_are_stated():
    p = _prompt()
    assert "01 Apr 2026" in p
    assert "whichever is EARLIER" in p and "never by the date of filing" in p
    assert "s.393(1) has NO single 1961 equivalent" in p
    assert vocab.payment_code_position().note in p, "the payment-code position is the vocabulary's own"
    assert "ITR-1 to ITR-7 were not renumbered" in p
    assert "s.202(1) the new regime (1961: s.115BAC), s.156 the rebate (1961: s.87A)" in p
    assert "say its place in the 2025 Act is not confirmed in this application" in p, "any other 2025-Act section must be refused, not guessed"
    assert "falls under the Income-tax Act, 2025" in p


def test_the_live_registry_heads_the_table_with_fy_2026_27_and_no_gap():
    p = _prompt()
    heading = next(ln for ln in p.splitlines() if ln.startswith("INCOME TAX RATES"))
    assert "verified for tax year 2026-27" in heading and "AY 2027-28" not in heading and "Finance Act 2026" in heading
    assert sr.fy_rate_gap("2026-27") is None


def test_the_copilot_prompts_name_both_acts_too(monkeypatch):
    from tests._an_unverified_year import an_unverified_2026_27
    an_unverified_2026_27(monkeypatch)
    from domain.ai_copilot_service import _system_prompt
    p = _system_prompt()
    assert "Income-tax Act 2025" in p and "Income-tax Act 1961" in p
    assert f"Form {vocab.statement_form('resident_non_salary', fy_label='2025-26')} -> Form " \
           f"{vocab.statement_form('resident_non_salary', fy_label='2026-27')}" in p
    assert sr.fy_rate_gap(clock.ist_fy_label()) in p, "the copilot carries no rate table and must not imply one"
    # The Q4 pin of the older test still holds with the new text appended.
    assert "31 MAY" in p and "30 April" in p


def test_the_firm_copilot_route_appends_the_same_brief():
    import inspect
    from routers import ai_copilot
    src = inspect.getsource(ai_copilot.copilot_chat)
    assert "act_transition_block()" in src and "rates_status_line()" in src


# ── a question that names a date ─────────────────────────────────────────────

def test_a_payment_dated_15_may_2026_gets_both_numberings():
    brief = sb.event_brief("What TDS applies to a contractor payment dated 15 May 2026?")
    assert brief
    assert "Income-tax Act 2025 governs" in brief
    assert "s.393(1) (1961: s.194C, s.194J, s.194H)" in brief
    assert "s.392 (1961: s.192)" in brief
    assert "s.393(2) (1961: s.195)" in brief
    assert "Form 140 (1961: 26Q)" in brief
    assert "credited or paid (whichever is earlier)" in brief, "a date in a question is not always the event"


def test_a_payment_before_commencement_keeps_the_1961_labels():
    brief = sb.event_brief("TDS on rent paid on 15/01/2026")
    assert "BEFORE 01 Apr 2026" in brief and "do not substitute the 2025-Act numbering" in brief
    assert "393" not in brief


def test_the_earlier_of_two_dates_decides():
    """Credit and payment: whichever is earlier is the event."""
    brief = sb.event_brief("credited on 25 March 2026 and paid on 10 April 2026")
    assert "BEFORE 01 Apr 2026" in brief and "25 March 2026" in brief


@pytest.mark.parametrize("text,expected", [
    ("paid on 15 May 2026", date(2026, 5, 15)),
    ("paid on 15th May, 2026", date(2026, 5, 15)),
    ("paid on 3 Sept 2026", date(2026, 9, 3)),
    ("paid on 15-05-2026", date(2026, 5, 15)),
    ("paid on 15/05/2026", date(2026, 5, 15)),
    ("paid on 2026-05-15", date(2026, 5, 15)),
])
def test_the_date_forms_a_ca_types(text, expected):
    assert sb._dates_in(text) == [expected]


def test_a_question_with_no_date_or_an_impossible_one_adds_nothing():
    assert sb.event_brief("When is GSTR-1 due?") is None
    assert sb.event_brief("") is None
    assert sb.event_brief("on 31 February 2026") is None
    assert sb.event_brief("FY 2026-27 and AY 2027-28") is None, "a year label is not a date"


# ── the handler end to end ───────────────────────────────────────────────────

_real_chat = groq_text.chat
PARTNER = {"id": "u-1", "auth_user_id": "a-1", "firm_id": "firm-1",
           "email": "p@f.test", "role": "Partner"}


@pytest.fixture
def ask(monkeypatch):
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "Answer.\nSource: Income-tax Act, Section 393"}}],
            "usage": {"total_tokens": 5}})

    transport = httpx.MockTransport(handler)

    # The REAL `groq_text.chat` runs (so redaction and the payload are the production
    # ones) against a stand-in Groq: `chat` takes the transport for exactly this.
    async def chat_against_the_stand_in(messages, **kw):
        return await _real_chat(messages, transport=transport, **kw)

    monkeypatch.setattr(groq_text, "chat", chat_against_the_stand_in)
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    app = FastAPI()
    app.include_router(assistant.router)
    app.dependency_overrides[get_current_user] = lambda: PARTNER
    client = TestClient(app, raise_server_exceptions=False)

    def _ask(question: str) -> list[dict]:
        r = client.post("/api/assistant", json={"question": question})
        assert r.status_code == 200, r.text
        return sent[-1]["messages"]
    return _ask


def test_the_model_is_sent_both_labels_for_a_payment_dated_15_may_2026(ask):
    messages = ask("TDS on a payment to a contractor dated 15 May 2026")
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    assert "s.393(1)" in system and "s.194C" in system
    assert "Form 140" in system and "26Q" in system
    assert "Income-tax Act 2025 governs" in system
    # The standing brief is first and unchanged in role; the per-question note is its own message.
    assert messages[0]["role"] == "system" and "INCOME-TAX ACT 1961 AND INCOME-TAX ACT 2025" in messages[0]["content"]
    assert messages[-1] == {"role": "user", "content": "TDS on a payment to a contractor dated 15 May 2026"}


def test_a_question_with_no_date_gets_the_standing_brief_and_the_stored_law(ask):
    messages = ask("When is GSTR-1 due?")
    assert [m["role"] for m in messages] == ["system", "system", "user"]
    assert messages[1]["content"].startswith("THE LAW'S OWN WORDS")  # POST-C-025: a question of law, and nothing about a date


def test_a_question_that_is_not_of_law_gets_the_standing_brief_only(ask):
    messages = ask("Draft a polite reminder to a client who has not replied")
    assert [m["role"] for m in messages] == ["system", "user"]


# ── the e-invoice threshold ──────────────────────────────────────────────────

def test_the_einvoice_line_is_the_ladder_the_gst_engine_holds():
    p = _prompt()
    latest_from, latest_paise, cite = irn_scope.THRESHOLDS[-1]
    assert f"Rs {latest_paise // 10_000_000_00} crore today ({cite}, from 01 Aug 2023)" in p
    for frm, paise, _ in irn_scope.THRESHOLDS:
        assert f"from {day_text(frm)}: Rs {paise // 10_000_000_00} crore" in p
    assert "E-invoicing (CGST Rule 48(4))" in p
    # The steps were read off their notifications (POST-A-632): the prompt says so, and how far a later change was looked for.
    assert irn_scope.VERIFIED is True
    assert "NOT been read against the notifications" not in p
    assert irn_scope.LATER_CHANGES_CHECKED_TO in p


def test_a_new_einvoice_threshold_reaches_the_prompt_with_no_other_edit(monkeypatch):
    monkeypatch.setattr(irn_scope, "THRESHOLDS",
                        irn_scope.THRESHOLDS + (("2027-04-01", 3_00_00_000_00, "Notification 99/2027-Central Tax"),))
    p = _prompt()
    assert "Rs 3 crore today (Notification 99/2027-Central Tax, from 01 Apr 2027)" in p


def test_the_old_typed_einvoice_sentence_is_gone():
    assert "E-invoicing mandatory above Rs 5 crore turnover" not in _prompt()


# ── GST registration limits: from the register, with what was not checked ─────

SOURCES = Path(__file__).resolve().parents[3] / "docs" / "compliance" / "sources"


def _flat(name: str) -> str:
    return " ".join((SOURCES / name).read_text(encoding="utf-8").split())


def test_the_registration_limits_are_the_registers_and_say_what_was_not_checked(monkeypatch):
    from domain.gst import registration_limit as rl
    line = next(ln for ln in _prompt().splitlines() if ln.startswith("- GST registration"))
    assert "above Rs 20,00,000, or above Rs 10,00,000 for a supply from Manipur, Mizoram, Nagaland or Tripura" in line
    assert "up to Rs 40,00,000, except for supplies within" in line and "Telangana" in line and "pan masala" in line
    assert rl.NOT_CHECKED in line
    monkeypatch.setattr(rl, "GOODS_ONLY_LIMIT_PAISE", 45_00_000_00)
    assert "up to Rs 45,00,000" in _prompt(), "the figure is typed in the prompt, not read"


def test_the_register_is_what_the_stored_texts_say():
    from domain.gst import registration_limit as rl
    act = _flat("gst-acts/cgst-act-2017-consolidated-to-2022-09-28.txt")
    assert "aggregate turnover in a financial year exceeds twenty lakh rupees" in act
    assert "aggregate turnover in a financial year exceeds ten lakh rupees" in act
    assert ("[except the State of Jammu and Kashmir] 4 [and States of Arunachal Pradesh, Assam, Himachal Pradesh, Meghalaya, Sikkim and "
            "Uttarakhand.]") in act
    article = _flat("central-acts/constitution-article-279A-as-on-2026-09-10.txt")
    assert ("special provision with respect to the States of Arunachal Pradesh, Assam, Jammu and Kashmir, Manipur, Meghalaya, Mizoram, "
            "Nagaland, Sikkim, Tripura, Himachal Pradesh and Uttarakhand") in article
    assert set(rl.LEFT_OUT_BY_SECTION_22) < set(rl.ARTICLE_279A_STATES) and rl.SPECIAL_CATEGORY_STATES == ("Manipur", "Mizoram", "Nagaland", "Tripura")
    goods = _flat("gst-notifications/10-2019-central-tax-as-amended-to-2022-07-13-cbic-reference-text.txt")
    assert "does not exceed forty lakh rupees" in goods and ", ".join(rl.GOODS_ONLY_NOT_IN[:9]) in goods
    assert "twenty lakh rupees in a financial year" in _flat("gst-notifications/65-2017-central-tax.txt").replace(" aC ", " ")


# ── the 2025 Act's section numbers, for more than TDS (POST-C-024) ───────────

def test_the_prompt_gives_the_2025_section_of_what_the_table_confirms_and_nothing_else(monkeypatch):
    from domain.income_tax import act_2025
    p = _prompt()
    assert "s.80C -> s.123" in p and "s.139 -> s.263" in p and "s.44AB -> s.63" in p
    assert "No other 2025-Act section" not in p, "the prompt still says none is given"
    real = act_2025.section_2025
    monkeypatch.setattr(act_2025, "section_2025", lambda s: None if s == "80C" else real(s))
    assert "s.80C ->" not in _prompt(), "a row that is not confirmed must leave the prompt"


@pytest.mark.parametrize("question,has,hasnt", [
    ("What is the limit under section 80C?", "s.80C is s.123 of the Income-tax Act 2025", "not confirmed"),
    ("Explain §44AA please", "the place of s.44AA in the 2025 Act is not confirmed", "s.62"),
    ("u/s 54F and s. 194J", "s.54F is s.86", "194J"),
    ("Is ITC blocked u/s 80C or section 16 of the CGST Act?", "s.80C is s.123", "s.16 is")])
def test_a_section_a_question_names_is_answered_with_its_2025_place_or_that_none_is_confirmed(question, has, hasnt):
    said = sb.section_brief(question)
    assert has in said and hasnt not in said and "If it is a section of the Income-tax Act 1961" in said


@pytest.mark.parametrize("question", ["When is GSTR-1 due?", "", "TDS under section 194C", "credit under section 16 of the CGST Act"])
def test_a_question_that_names_no_other_income_tax_section_adds_nothing(question):
    assert sb.section_brief(question) is None


# ── the pieces ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("paise,label", [
    (0, "0L"), (4_00_000_00, "4L"), (2_50_000_00, "2.5L"), (3_00_000_00, "3L"),
    (50_00_000_00, "50L"), (1_00_00_000_00, "1Cr"), (5_00_00_000_00, "5Cr"),
    (2_37_500_00, "Rs 2,37,500"),
])
def test_lakh_label(paise, label):
    assert sb.lakh_label(paise) == label


# ── the two-limb paragraph: generated, because the typed one went stale ──────

_LIMB_SECTIONS = [("194I", "A"), ("194I", "B"), ("194J", "A"), ("194J", "B")]


@pytest.mark.parametrize("section,letter", _LIMB_SECTIONS)
def test_each_limbs_rate_in_the_prompt_is_the_registrys(section, letter):
    """TDS-22 (25-09-2026) put the confirmed 2% for 194I(a) and 194J(a) in the
    registry; the prompt went on telling the model the application held neither."""
    fy = clock.ist_fy_label()
    rule = section_rates.tds_rates_for(fy).sections[f"{section}({letter})"]
    assert rule.rate_gap is None, "premise: the registry holds this limb's own rate"
    assert f"{section}({letter.lower()}) " in _prompt()
    line = next(ln for ln in _prompt().splitlines() if ln.startswith("- Sections 194I and 194J"))
    assert f"{rule.individual_rate_bps / 100:g}%" in line


def test_the_prompt_no_longer_says_the_concessional_rates_are_not_held():
    p = _prompt()
    assert "does not hold either concessional rate" not in p
    assert "do NOT quote a figure for them" not in p
    assert "two places in the codebase state" not in p


def test_the_lower_limbs_are_stated_as_the_two_per_cent_the_registry_holds():
    line = next(ln for ln in _prompt().splitlines() if ln.startswith("- Sections 194I and 194J"))
    assert "194I(a) rent of plant, machinery or equipment: 2%" in line
    assert "194J(a) fees for technical services: 2%" in line
    assert "194I(b) rent of land, building, furniture or fittings: 10%" in line


def test_a_rate_changed_in_the_registry_reaches_the_prompt_with_no_other_edit(monkeypatch):
    real = section_rates.tds_rates_for

    def moved(fy=None):
        rates = real(fy)
        sections = dict(rates.sections)
        sections["194J(A)"] = replace(sections["194J(A)"],
                                      individual_rate_bps=300, company_rate_bps=300)
        return replace(rates, sections=sections)

    monkeypatch.setattr(section_rates, "tds_rates_for", moved)
    assert "194J(a) fees for technical services: 3%" in sb.two_limb_block(clock.ist_fy_label())


def test_a_limb_whose_own_rate_is_not_held_is_said_to_be_unheld_and_given_no_figure(monkeypatch):
    real = section_rates.tds_rates_for

    def withdrawn(fy=None):
        rates = real(fy)
        sections = dict(rates.sections)
        sections["194I(A)"] = replace(sections["194I(A)"], rate_gap="not read")
        return replace(rates, sections=sections)

    monkeypatch.setattr(section_rates, "tds_rates_for", withdrawn)
    text = sb.two_limb_block(clock.ist_fy_label())
    assert "194I(a) rent of plant, machinery or equipment: rate not held by this application" in text
    assert "194I(a) rent of plant, machinery or equipment: 2%" not in text
