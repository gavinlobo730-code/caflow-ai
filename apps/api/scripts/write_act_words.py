"""Write the income-tax screens' labels in the Income-tax Act 2025's own section numbers (POST-B-119).

    cd apps/api && python3 -m scripts.write_act_words          writes apps/web/lib/incomeTax/act2025Words.ts
    cd apps/api && python3 -m scripts.write_act_words --check  says whether it is what the table and the screens ask for

Every label a screen hands to `say("…")` or keeps with `cited("…")` is read out of the web app's source and said by `act_2025_places.in_label_words`, so the
browser holds no table of sections and no rule about them. A label no later Act changes is left out of the file.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from domain.income_tax import rent_cities
from domain.income_tax.act_2025_places import FROM_YEAR, in_label_words

WEB = Path(__file__).resolve().parents[2] / "web"
OUT = WEB / "lib/incomeTax/act2025Words.ts"
_HANDED = re.compile(r'\b(?:say\w*|cited)\(\s*("(?:[^"\\\n]|\\.)*")\s*\)')


def labels() -> set[str]:
    """Every label the screens hand over. Only a file that imports the helper is read, so another module's `say` is not one of these."""
    found: set[str] = set()
    for folder in ("app", "components", "lib"):
        for path in (WEB / folder).rglob("*.ts*"):
            text = path.read_text(encoding="utf-8")
            if "incomeTax/actWords" in text:
                found |= {json.loads(m) for m in _HANDED.findall(text)}
    return found


def wanted() -> str:
    words = {label: in_label_words(label) for label in sorted(labels())}
    rows = "".join(f"  {json.dumps(k, ensure_ascii=False)}:\n    {json.dumps(v, ensure_ascii=False)},\n" for k, v in words.items() if v != k)
    cities = "".join(f"  {when}: {{ or: {json.dumps(rent_cities.named(places, 'or'))}, and: {json.dumps(rent_cities.named(places, 'and'))} }},\n" for when, places in
                     (("before", rent_cities.UNDER_THE_1962_RULES), ("from", rent_cities.UNDER_THE_2026_RULES)))
    return ("// Written by apps/api/scripts/write_act_words.py from the server's table of places. Not edited by hand.\n"
            f"export const ACT_2025_FROM_YEAR = {json.dumps(FROM_YEAR)};\n\nexport const ACT_2025_WORDS: Readonly<Record<string, string>> = {{\n{rows}}};\n\n"
            "/** Where the rent exemption counts half of the salary, before the year above and from it (domain/income_tax/rent_cities.py). */\n"
            f"export const HALF_SALARY_CITIES = {{\n{cities}}} as const;\n")


def main(argv: list[str]) -> int:
    text = wanted()
    if "--check" in argv:
        same = OUT.exists() and OUT.read_text(encoding="utf-8") == text
        print("the screens' words are up to date" if same else "run: cd apps/api && python3 -m scripts.write_act_words")
        return 0 if same else 1
    OUT.write_text(text, encoding="utf-8")
    print(f"{OUT.name}: {len(labels())} labels read")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
