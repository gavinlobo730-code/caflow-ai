"""The product's name, held once (POST-A-508).

Every text a person reads that the server writes (a mail, a PDF, a sentence on a screen, a prompt's own words about the product) names the
product through these two constants, so a rename is one edit here. Docstrings and comments are not read by a person and keep the name as
written. `tests/test_the_product_is_named_through_one_constant.py` holds the rule over the server's source.

What does not change with a rename, by CLAUDE.md's naming rule: the repository, the database project, the `caflow.*` log names, the
lower-case `practicesync` host names, seed data and migration history are identifiers, not the name a person reads.
"""

#: The product's name as a person reads it.
PRODUCT_NAME = "PracticeSync"

#: The AI features' name: the product's name and "AI", never the provider's (docs/design-record/ai.md).
AI_NAME = f"{PRODUCT_NAME} AI"


_VALUES = {"AI_NAME": AI_NAME, "PRODUCT_NAME": PRODUCT_NAME}
_NAMES = "AI_NAME|PRODUCT_NAME"


def as_read(src: str) -> str:
    """A source file as a person reads it, the name filled in where the code reads the constant.

    The guards that check a sentence a person is shown read source text, and since every such sentence names the product through the
    constant, a guard reading the raw text sees `{PRODUCT_NAME}` where a person sees the name. This puts it back in the shapes the code uses:
    a JSX attribute (`title={AI_NAME}`), a template literal or f-string part (`${PRODUCT_NAME}`, `{PRODUCT_NAME}`) and a bare value
    (`title: AI_NAME`); a template literal whose only substitutions were the name becomes the plain string it reads as. Import lines are left
    alone. apps/web's scripts/brandSource.ts is the same function for the guards written there.
    """
    import re

    s = re.sub(rf"=\{{({_NAMES})\}}", lambda m: f'="{_VALUES[m.group(1)]}"', src)

    def _template(m: re.Match) -> str:
        opened, body, closed = m.group(1), m.group(2), m.group(3)
        if not re.search(rf"\$\{{({_NAMES})\}}", body):
            return m.group(0)
        filled = re.sub(rf"\$\{{({_NAMES})\}}", lambda x: _VALUES[x.group(1)], body)
        plain = "${" not in filled and '"' not in filled and "\n" not in filled
        if not plain:
            return f"{opened or ''}`{filled}`{closed or ''}"
        return f'="{filled}"' if opened and closed else f'{opened or ""}"{filled}"{closed or ""}'

    s = re.sub(r"(=\{)?`([^`]*)`(\})?", _template, s)
    s = re.sub(rf"\$?\{{({_NAMES})\}}", lambda m: _VALUES[m.group(1)], s)
    out = []
    for line in s.split("\n"):
        if re.match(r"\s*(import\b|from\s+\S+\s+import\b)", line):
            out.append(line)
        else:
            out.append(re.sub(rf"\b({_NAMES})\b", lambda m: f'"{_VALUES[m.group(1)]}"', line))
    return "\n".join(out)
