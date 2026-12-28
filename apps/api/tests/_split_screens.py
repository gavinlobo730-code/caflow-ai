"""A screen that was split is still one screen to a test that reads it (POST-A-133).

The payroll, fixed-asset and tax-computation screens each stood in one file; their tabs and sections stand in files of their own since 28-12-2026. `read_screen`
hands a test the screen's own file followed by its parts, in the order they stood in, and any other file as it is. The list of parts is the web app's own
(`apps/web/scripts/screenParts.ts`), read and not copied, so there is one of it.
"""
import re
from functools import lru_cache
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"


@lru_cache(maxsize=1)
def screen_parts() -> dict[str, list[str]]:
    text = (WEB / "scripts" / "screenParts.ts").read_text(encoding="utf-8")
    body = text[text.index("export const SCREEN_PARTS"):text.index("\n};")]
    parts = {m.group(1): re.findall(r'"([^"]+)"', m.group(2)) for m in re.finditer(r'\n  "([^"]+)": \[(.*?)\n  \],', body, re.S)}
    assert len(parts) >= 3 and all(parts.values()), "the web app's list of a split screen's parts could not be read"
    return parts


def read_screen(path: Path | str) -> str:
    """The text of a web file, given by its whole path or from `apps/web`, with its parts after it where the screen was split."""
    where = Path(path)
    rel = (where if where.is_absolute() else WEB / where).resolve().relative_to(WEB.resolve()).as_posix()
    return "\n".join((WEB / f).read_text(encoding="utf-8") for f in [rel, *screen_parts().get(rel, [])])
