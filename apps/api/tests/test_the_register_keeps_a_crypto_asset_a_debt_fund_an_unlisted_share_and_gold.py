"""The capital gains register keeps the four kinds of asset the calculator works out and it did not take (POST-A-864, migration 900).

A CA who recorded a crypto asset or a debt fund put it under "Other", where the register taxed it 12.5% after twenty-four months.
s.115BBH charges a crypto gain 30%, and s.50AA makes a debt fund bought from 1 April 2023 short-term at the slab rate.
"""
from __future__ import annotations

import re
from datetime import date
from functools import cache, partial
from pathlib import Path

import pytest

import services.capital_gain_exemption_service as cgx
from domain.income_tax import capital_gains_engine as cg
from domain.income_tax.capital_gains_engine import compute_capital_gains
from core.migration_files import in_order

#: Nothing was spent on selling, and it is said (POST-A-998): what these tests are about is the other facts.
compute_capital_gains = partial(compute_capital_gains, transfer_expense_paise=0)

L = 100_000 * 100   # Rs 1 lakh in paise
_REPO = Path(__file__).resolve().parents[3]
_API = Path(__file__).resolve().parents[1]
ADDED = ("debt_mf", "unlisted", "vda", "gold")


@cache
def _flat(path: str) -> str:
    return " ".join((_REPO / "docs" / "compliance" / "sources" / path).read_text(encoding="utf-8", errors="ignore").split())


@pytest.mark.parametrize("path,words", [
    ("income-tax/ita-1961-pages-0401-0500.txt",
     "no set off of loss from transfer of the virtual digital asset computed under clause (a) of sub-section (1) shall be allowed "
     "against income computed under any provision of this Act to the assessee and such loss shall not be allowed to be carried "
     "forward to succeeding assessment years"),
    ("gst-notifications/finance-act-2022-gazette.txt",
     "with effect from the 1st day of April, 2023, namely:— 115BBH and 115BBI."),
])
def test_the_acts_say_so(path, words):
    assert words in _flat(path)


def _check_words(name: str) -> tuple[str, ...]:
    sql = "\n".join(line for line in (_API / "migrations" / name).read_text(encoding="utf-8").splitlines()
                    if not line.lstrip().startswith("--"))
    listed = re.search(r"CHECK \(asset_type IN \(([^)]*)\)\)", sql)
    assert listed, name
    return tuple(re.findall(r"'([^']+)'", listed.group(1)))


def test_the_tables_check_is_the_engines_list():
    mine = "900_the_capital_gains_register_takes_four_more_kinds_of_asset.sql"
    assert set(_check_words(mine)) == set(cg.REGISTER_ASSET_TYPES) and set(ADDED) < set(cg.REGISTER_ASSET_TYPES)
    assert set(_check_words(mine.replace(".sql", "_rollback.sql"))) == set(cg.REGISTER_ASSET_TYPES) - set(ADDED)
    newest = [p.name for p in in_order(_API / "migrations", rollbacks=True)
              if "rollback" not in p.name and "ADD CONSTRAINT capital_gains_asset_type_check" in p.read_text(encoding="utf-8")]
    assert newest[-1] == mine, "a later migration rewrote the check: pin that one"


def test_the_screens_list_is_the_engines_list():
    src = (_REPO / "apps" / "web" / "components" / "tax" / "CapitalGains.tsx").read_text(encoding="utf-8")
    block = src.split("const ASSET_TYPES_REG")[1].split("];")[0]
    assert set(re.findall(r'value: "([a-z_]+)"', block)) == set(cg.REGISTER_ASSET_TYPES)


def test_what_each_costs_as_itself_and_as_other():
    """Rs 10 lakh in June 2023 to Rs 30 lakh in September 2025."""
    def tax(asset_type):
        return compute_capital_gains(asset_type, date(2023, 6, 1), date(2025, 9, 1), 10 * L, 30 * L, is_listed_security=False)
    assert tax("other").tax_liability_paise == int(2.5 * L)
    assert tax("vda").tax_liability_paise == 6 * L and tax("vda").section_ref == "Section 115BBH"
    assert tax("debt_mf").is_at_slab_rate is True and tax("debt_mf").is_long_term is False


def test_a_crypto_loss_says_it_goes_nowhere_and_a_gain_does_not():
    kw = dict(asset_type="vda", purchase_date=date(2024, 1, 1), sale_date=date(2025, 6, 2), purchase_cost_paise=10 * L)
    loss = compute_capital_gains(**kw, sale_value_paise=4 * L)
    assert loss.tax_liability_paise == 0
    assert "not set off against any income and is not carried forward" in loss.note
    assert "not carried forward" not in compute_capital_gains(**kw, sale_value_paise=20 * L).note


@pytest.mark.parametrize("sold,asked", [(date(2022, 3, 31), True), (date(2022, 4, 1), False)])
def test_a_crypto_sale_before_the_section_began_has_no_figure(sold, asked):
    """The section's own 30% was shown for it, until POST-A-998."""
    if not asked:
        assert compute_capital_gains("vda", date(2021, 1, 1), sold, 1 * L, 2 * L).tax_liability_paise == int(0.3 * L)
        return
    with pytest.raises(cg.GainNotKnown, match="before 1 April 2022"):
        compute_capital_gains("vda", date(2021, 1, 1), sold, 1 * L, 2 * L)


@pytest.mark.parametrize("asset_type,section,said", [("vda", "54F", True), ("gold", "54F", False), ("vda", "54EC", False)])
def test_whether_a_new_house_can_exempt_a_crypto_gain_is_put_to_the_ca(asset_type, section, said):
    entry = {"asset_type": asset_type, "purchase_date": "2020-01-01", "sale_date": "2025-06-02", "purchase_cost_paise": 10 * L,
             "sale_value_paise": 50 * L, "transfer_expense_paise": None if asset_type == "vda" else 0, "gain_type": "LTCG", "transferred_asset_nature": "other"}
    claim = {"id": "r1", "section": section, "cost_paise": 50 * L, "acquisition_kind": "purchase", "acquisition_date": "2025-09-01"}
    r = cgx.exemption_for_entry(entry, [claim], client_id="C1")
    assert any("section 115BBH charges is not settled" in c for c in r.caveats) is said
