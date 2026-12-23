"""Appendix I's common blocks, OFFERED to the section 32 block register and never applied (POST-A-634).

Kept apart from `domain/income_tax/section_32`, the engine, which holds no rate table on purpose (a block IS a rate under
§2(11), and the CA who decides the block decides the rate): nothing in the engine reads this list, so it cannot be
silently wrong there. It is the screen's choice list, read from the stored Rules, and a test holds every rate to its line.
"""
from __future__ import annotations


# ── Appendix I's blocks (POST-A-634) ──────────────────────────────────────────────────────────
#
# READ on 12-12-2026 (IST): the New Appendix I to the Income-tax Rules 1962 ("Effective from assessment year 2006-07
# onwards", "See rule 5", "TABLE OF RATES AT WHICH DEPRECIATION IS ADMISSIBLE"), in
# docs/compliance/sources/income-tax/income-tax-rules-1962-part-6.txt (Part A from line 3146) and part-7.txt (the books,
# ships and Part B). These are the blocks a practice's clients commonly hold, each with the item it is and the rate
# against it; the table's narrower entries (water supply plant, pollution control, energy saving devices, period-limited
# vehicles and the rest) are not listed, and a block of any of them is typed as before. NOTHING here is applied: the
# block register offers these as a choice that fills a new block's name and rate, which the CA confirms or changes,
# because which block an asset falls in is the CA's decision (§2(11)) and the engine holds no rate of its own.
# SEVERAL ITEMS ARE ONE BLOCK. §2(11) makes a block of a CLASS at one percentage, so computers, books and aeroplanes (all under III, all at 40)
# are the one block "Plant and machinery 40%". `itr_schedule_row` is the row of the return an item's block is declared on, and choosing the
# item records that block's name (POST-B-220, `block_names`).
APPENDIX_I_SOURCE = "New Appendix I to the Income-tax Rules 1962 (rule 5), effective from assessment year 2006-07"
APPENDIX_I_BLOCKS: tuple[dict, ...] = (
    {"item": "Part A, I(1)", "block": "Buildings used mainly for residential purposes (not hotels or boarding houses)", "rate_percent": 5, "itr_schedule_row": "Building.Rate5"},
    {"item": "Part A, I(2)", "block": "Buildings other than those used mainly for residential purposes", "rate_percent": 10, "itr_schedule_row": "Building.Rate10"},
    {"item": "Part A, I(4)", "block": "Purely temporary erections such as wooden structures", "rate_percent": 40, "itr_schedule_row": "Building.Rate40"},
    {"item": "Part A, II", "block": "Furniture and fittings, including electrical fittings", "rate_percent": 10, "itr_schedule_row": "FurnitureFittings.Rate10"},
    {"item": "Part A, III(1)", "block": "Machinery and plant (general)", "rate_percent": 15, "itr_schedule_row": "PlantMachinery.Rate15"},
    {"item": "Part A, III(2)(i)", "block": "Motor cars not used in a business of running them on hire", "rate_percent": 15, "itr_schedule_row": "PlantMachinery.Rate15"},
    {"item": "Part A, III(3)(i)", "block": "Aeroplanes and aeroengines", "rate_percent": 40, "itr_schedule_row": "PlantMachinery.Rate40"},
    {"item": "Part A, III(3)(ii)(a)", "block": "Motor buses, lorries and taxis used in a business of running them on hire", "rate_percent": 30, "itr_schedule_row": "PlantMachinery.Rate30"},
    {"item": "Part A, III(4)", "block": "Containers made of glass or plastic used as re-fills", "rate_percent": 40, "itr_schedule_row": "PlantMachinery.Rate40"},
    {"item": "Part A, III(5)", "block": "Computers, including computer software", "rate_percent": 40, "itr_schedule_row": "PlantMachinery.Rate40"},
    {"item": "Part A, III(9)", "block": "Books owned by a profession, or by a business running a lending library", "rate_percent": 40, "itr_schedule_row": "PlantMachinery.Rate40"},
    {"item": "Part A, IV", "block": "Ships and vessels", "rate_percent": 20, "itr_schedule_row": "Ships.Rate20"},
    {"item": "Part B", "block": "Know-how, patents, copyrights, trademarks, licences, franchises and similar rights", "rate_percent": 25, "itr_schedule_row": "IntangibleAssets.Rate25"},
)
