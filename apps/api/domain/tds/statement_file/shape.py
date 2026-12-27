"""How a value is written in the government's statement file: the pieces every kind of statement shares (POST-B-132)."""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import Any, Mapping

from domain.tds.statement_file import formats

#: The Department's words for a payee whose PAN is not available, where none was given. The other two (PANAPPLIED, PANINVALID) are statements by
#: the payee, which nothing here records.
NO_PAN = "PANNOTAVBL"


def money(p: int) -> str:
    """Rupees and two decimals with no grouping, as the format asks: a program reads it."""
    return f"{p // 100}.{p % 100:02d}"


def day(iso: Any) -> str:
    d = date.fromisoformat(str(iso)[:10])
    return f"{d.day:02d}{d.month:02d}{d.year:04d}"


def rate(pct: Any) -> str:
    return f"{float(pct or 0):.4f}"


def ascii_text(value: Any) -> str:
    """The text as the file can carry it: accents dropped, the field separator and anything still outside ASCII a space, single spaces."""
    said = unicodedata.normalize("NFKD", str(value or "")).replace("’", "'").replace("–", "-").replace("—", "-")
    return " ".join("".join(" " if c == "^" or not (32 <= ord(c) < 127) else c for c in said if not unicodedata.combining(c)).split())


def digits(value: Any) -> str:
    return re.sub(r"\D", "", str(value or ""))


def mobile(value: Any) -> str:
    """Ten digits, with the country code or a leading nought taken off, or nothing."""
    d = digits(value)
    d = d[2:] if len(d) == 12 and d.startswith("91") else d[1:] if len(d) == 11 and d.startswith("0") else d
    return d if len(d) == 10 else ""


def email_ok(value: str) -> bool:
    return len(value) <= 75 and bool(re.fullmatch(r"[^\s@^]+@[^\s@^]+\.[^\s@^]+", value))


def record(kind: str, layout: formats.Layout, values: Mapping[int, str]) -> list[str]:
    out = [""] * layout.fields[kind]
    out[1] = kind
    for position, value in values.items():
        out[position - 1] = value
    return out


def and_list(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def several(names: list[str]) -> str:
    seen = list(dict.fromkeys(names))
    return ", ".join(seen[:5]) + (f" and {len(seen) - 5} more" if len(seen) > 5 else "")


def certificate_number(d: dict) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(d.get("lower_deduction_cert") or "").upper())
