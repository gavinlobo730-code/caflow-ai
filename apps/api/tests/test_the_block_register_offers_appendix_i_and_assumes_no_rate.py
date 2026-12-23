"""The section 32 block register offers Appendix I's common blocks as a choice the CA confirms, and assumes no rate
(POST-A-634).

Read on 12-12-2026 in docs/compliance/sources/income-tax/income-tax-rules-1962-part-6.txt and part-7.txt (the New
Appendix I to the Income-tax Rules 1962). Every offered block's rate is held to the line of the stored table it comes from;
nothing in the module applies one, and the new-block form no longer starts at 15%.
Negative control: against the previous code there is no list, no route, and the form's rate box starts at "15".
"""
from __future__ import annotations

import re
from pathlib import Path

from domain.income_tax import appendix_i as s32

ROOT = Path(__file__).resolve().parents[3]
TEXT = "\n".join((ROOT / "docs" / "compliance" / "sources" / "income-tax" / f"income-tax-rules-1962-part-{n}.txt")
                 .read_text(encoding="utf-8") for n in (6, 7))

# The phrase on the stored table's line for each item, and the rate printed against it there.
LINES = {
    "Part A, I(1)": ("Buildings which are used mainly for residential purposes except hotels and boarding houses", 5),
    "Part A, I(2)": ("Buildings other than those used mainly for residential purposes", 10),
    "Part A, II": ("Furniture and fittings including electrical fittings", 10),
    "Part A, III(1)": ("Machinery and plant other than those covered by sub-items (2), (3) and (8) below", 15),
    "Part A, III(2)(i)": ("Motor cars, other than those used in a business of running them on hire, acquired or put to use", 15),
    "Part A, III(3)(i)": ("Aeroplanes - Aeroengines", 40),
    "Part B": ("Know-how, patents, copyrights, trademarks, licences, franchises or any other business or commercial rights", 25),
}


def test_every_offered_rate_is_the_one_printed_against_its_item():
    assert "TABLE OF RATES AT WHICH DEPRECIATION IS ADMISSIBLE" in TEXT and "NEW APPENDIX I" in TEXT
    offered = {b["item"]: b["rate_percent"] for b in s32.APPENDIX_I_BLOCKS}
    for item, (phrase, rate) in LINES.items():
        line = next(ln for ln in TEXT.splitlines() if phrase in ln)
        assert re.search(rf"\b{rate}\s*$", line.rstrip()), f"{item}: the stored line does not end in {rate}"
        assert offered[item] == rate, item


def test_the_ships_books_and_containers_rates_are_the_tables():
    assert "Ocean-going ships" in TEXT and re.search(r"Vessels ordinarily operating on inland waters, not covered.*\b20\s*$",
                                                      TEXT, re.M)
    offered = {b["item"]: b["rate_percent"] for b in s32.APPENDIX_I_BLOCKS}
    assert offered["Part A, IV"] == 20 and offered["Part A, III(5)"] == 40 and offered["Part A, III(4)"] == 40


def test_the_list_is_served_and_nothing_applies_it():
    from routers import income_tax as it
    got = it.section_32_appendix_i({"firm_id": "F1", "role": "Partner"})
    served = [{k: v for k, v in b.items() if k != "block_key"} for b in got["data"]["blocks"]]
    assert got["success"] and served == list(s32.APPENDIX_I_BLOCKS)
    engine = (ROOT / "apps" / "api" / "domain" / "income_tax" / "section_32.py").read_text(encoding="utf-8")
    assert "appendix_i" not in engine and "APPENDIX_I" not in engine, "the engine never reads the offered list"


def test_the_form_offers_the_list_and_starts_with_no_rate():
    web = (ROOT / "apps" / "web" / "components" / "tax" / "Section32Depreciation.tsx").read_text(encoding="utf-8")
    assert 'useState("15")' not in web and 'const [rate, setRate] = useState("");' in web
    assert '"/api/income-tax/section-32/appendix-i"' in web
