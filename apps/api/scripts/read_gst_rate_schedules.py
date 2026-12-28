"""Read the seven schedules of Notification 9/2025-Central Tax (Rate) out of the stored text, one row an entry (POST-B-107).

    cd apps/api && python -m scripts.read_gst_rate_schedules > the INSERT of migration 976

The list is GENERATED so no rate is typed. `tests/test_the_gst_rate_list_is_the_notifications_own_text.py` reads the text again and
holds two things: every word of the schedules is in exactly one row's codes or description, and the migration holds these rows.

The text is a page layout: a serial number, the codes and the description in columns whose place moves with each page. An entry begins
at its serial number; a later line's codes are what stands to the left of the description and is written as codes are. `HAND` names
the three entries whose first line does not say where its second column begins.
"""
from __future__ import annotations

import re
from pathlib import Path

TEXT = Path(__file__).resolve().parents[3] / "docs/compliance/sources/gst-notifications/09-2025-central-tax-rate.txt"

_SCHEDULE = re.compile(r"^\s+Schedule\s+([IV]+)\s*[–-]\s*([\d.]+)\s*%")
_ENTRY = re.compile(r"^(\s{0,12}(\d{1,3})\.\s+)(\S.*)$")
_CODES = re.compile(r"^(?:[\d\s,;().\-–]|\bor\b|\band\b|\bany\b|\bAny\b|\bother\b|\bthan\b|\bto\b|\b[Cc]hapters?\b|\b[Ee]xcept\b|\[|\])+$")
_END = "Explanation.— For the purposes of this notification"
_LIST_1 = "List 1 [See S. No. 478 of the Schedule I]"

#: (schedule, serial number) -> how many words at the start of the entry's first line are its codes.
HAND = {("I", "143"): 0, ("II", "11"): 1, ("II", "564"): 1}


def _plain(parts: list[str]) -> str:
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def _split_first(schedule: str, serial: str, body: str) -> tuple[str, str, int]:
    """(codes, description, where the description begins in the body) of an entry's first line."""
    if (schedule, serial) in HAND:
        words = body.split()
        n = HAND[(schedule, serial)]
        return " ".join(words[:n]), " ".join(words[n:]), 20
    codes, gap, rest = re.split(r"(\s{2,})", body.rstrip(), maxsplit=1)
    return codes, rest, len(codes) + len(gap)


def _entry(schedule: str, cgst: str, lines: list[str]) -> dict:
    head = _ENTRY.match(lines[0])
    serial = head.group(2)
    codes, description, column = _split_first(schedule, serial, head.group(3))
    column += len(head.group(1))
    left, right = [codes], [description]
    for line in lines[1:]:
        text = line.strip()
        first, *more = re.split(r"\s{2,}", text, maxsplit=1)
        if len(line) - len(line.lstrip()) < column - 3 and _CODES.match(first) and re.search(r"\d|[Aa]ny|Chapter|xcept", first):
            left.append(first)
            right += more
        else:
            right.append(text)
    return {"schedule": schedule, "serial_no": serial, "cgst_percent": cgst, "codes": _plain(left), "description": _plain(right)}


def raw_entries(text: str | None = None) -> list[tuple[str, str, list[str]]]:
    """(schedule, central tax per cent, the entry's own lines) for every entry of the seven schedules, in the order printed."""
    out: list[tuple[str, str, list[str]]] = []
    schedule = None
    for line in (text or TEXT.read_text(encoding="utf-8")).replace("\f", "").split("\n"):
        if line.startswith(_END):
            break
        head = _SCHEDULE.match(line)
        if head:
            schedule, cgst, taking = head.group(1), head.group(2), False
        elif schedule is None or not line.strip():
            continue
        elif _LIST_1 in line:
            taking = False  # the list the notification prints after Schedule I belongs to S. No. 478 and is not an entry's words
        elif _ENTRY.match(line) and (taking or _ENTRY.match(line).group(2) == "1"):
            taking = True
            out.append((schedule, cgst, [line]))
        elif taking:
            out[-1][2].append(line)
    return out


def rows(text: str | None = None) -> list[dict]:
    return [_entry(*raw) for raw in raw_entries(text)]


def main() -> None:
    from domain.gst.rate_list import codes_read

    def quoted(value: str) -> str:
        return "'" + value.replace("'", "''") + "'"

    print("INSERT INTO _rate_rows (schedule, serial_no, rate_bps, codes_as_printed, code_prefixes, code_exceptions, any_chapter, description) VALUES")
    lines = []
    for r in rows():
        read = codes_read(r["codes"])
        lines.append("(%s,%s,%d,%s,%s,%s,%s,%s)" % (
            quoted(r["schedule"]), quoted(r["serial_no"]), round(float(r["cgst_percent"]) * 200), quoted(r["codes"]),
            quoted("{" + ",".join(read.prefixes) + "}"), quoted("{" + ",".join(read.exceptions) + "}"), str(read.any_chapter).lower(),
            quoted(r["description"])))
    print(",\n".join(lines) + ";")


if __name__ == "__main__":
    main()
