"""No digital signature's private key is ever stored (POST-A-699).

THE RULE

A DSC's private key, and the .pfx or .p12 file that carries it, belongs to the person whose signature it is. It stays on
their token or their computer and is used on the portal; this product never holds one. The owner decided on 9-12-2026
(IST) that signing through a licensed eSign provider waits for the filing registrations (POST-B-031); this rule needs no
registration and is held now, at every door a key could come in by:

  * a COLUMN: no migration creates or adds a column whose name says private key, key store, PKCS#12 or a DSC password;
  * a STORED-FILE KIND: the upload module accepts no .pfx, .p12, .pem, .key or key-store extension, and no route names one;
  * a REQUEST FIELD: no request model takes a field with such a name, and the DSC register takes only facts about the
    certificate (holder, PAN, class, purpose, dates, issuer, token number, notes);
  * the BROWSER: no file picker in the web app offers one.

The DSC register (`dsc_records`, migration 014) is a register of expiry dates, which is what a practice needs to chase a
renewal, and it stays that.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path
from core.migration_files import in_order

API_ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = API_ROOT.parents[1] / "apps" / "web"

# Words that name a private key or its container, or the secret that unlocks one. A word boundary or an underscore on
# each side, so `p12` matches `dsc_p12` and not `gstr_p12x`; `pin` alone is NOT here (a year-lock PIN is a different
# thing and is a hash), only a PIN or password that belongs to a DSC, token or certificate.
KEY_NAME = re.compile(
    r"(?:^|_)(?:private_?key|privkey|key_?store|keystore|pfx|p12|pkcs_?12|pkcs_?8|pem_key|signing_?key"
    r"|(?:dsc|token|cert|certificate)_(?:password|passphrase|pin|secret|key))(?:_|$)",
    re.IGNORECASE)

KEY_EXTENSIONS = {"pfx", "p12", "pem", "key", "jks", "keystore", "p8"}

DSC_REGISTER_FIELDS = {"holder_name", "pan", "dsc_type", "purpose", "issued_date", "expiry_date", "issued_by",
                       "token_no", "notes", "new_expiry_date", "new_issued_date"}


def _sql_columns():
    """(file, column) for every column a migration creates or adds."""
    out = []
    for f in in_order(API_ROOT / "migrations", rollbacks=True):
        sql = re.sub(r"--[^\n]*", "", f.read_text(encoding="utf-8", errors="replace"))
        for m in re.finditer(r"ADD\s+COLUMN\s+(?:IF\s+NOT\s+EXISTS\s+)?\"?([a-z_][a-z0-9_]*)", sql, re.IGNORECASE):
            out.append((f.name, m.group(1)))
        for body in re.finditer(r"CREATE\s+TABLE[^(]*\((.*?)\);", sql, re.IGNORECASE | re.DOTALL):
            for line in body.group(1).split("\n"):
                m = re.match(r"\s*\"?([a-z_][a-z0-9_]*)\"?\s+[A-Za-z]", line)
                if m:
                    out.append((f.name, m.group(1)))
    return out


def _request_fields():
    """(file, class, field) for every annotated field of a BaseModel subclass in models/ and routers/."""
    out = []
    for folder in ("models", "routers"):
        for f in sorted((API_ROOT / folder).rglob("*.py")):
            tree = ast.parse(f.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.ClassDef):
                    continue
                for item in node.body:
                    if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                        out.append((f"{folder}/{f.name}", node.name, item.target.id))
    return out


def test_the_scans_see_what_they_claim_to():
    """Vacuity floors: a scan that finds nothing to check passes for the wrong reason."""
    cols = _sql_columns()
    assert len(cols) > 2000 and ("014_complete_missing_tables.sql", "token_no") in cols
    fields = _request_fields()
    assert len(fields) > 500 and ("routers/dsc.py", "DSCCreate", "holder_name") in fields
    assert KEY_NAME.search("dsc_password") and KEY_NAME.search("private_key") and KEY_NAME.search("client_pfx_file")
    assert not KEY_NAME.search("token_no") and not KEY_NAME.search("year_lock_pin_hash")


def test_no_column_holds_a_private_key():
    bad = [f"{f}: {c}" for f, c in _sql_columns() if KEY_NAME.search(c)]
    assert not bad, "a column that would hold a digital signature's private key or its secret: " + ", ".join(bad)


def test_no_request_field_takes_a_private_key():
    bad = [f"{f} {k}.{n}" for f, k, n in _request_fields() if KEY_NAME.search(n)]
    assert not bad, "a request field that would take a digital signature's private key or its secret: " + ", ".join(bad)


def test_the_dsc_register_takes_only_facts_about_the_certificate():
    fields = {(k, n) for f, k, n in _request_fields() if f == "routers/dsc.py"}
    extra = sorted(n for _k, n in fields if n not in DSC_REGISTER_FIELDS)
    assert not extra, f"the DSC register takes a field that is not a fact about the certificate: {extra}"


def test_no_upload_accepts_a_key_file():
    from core import uploads
    assert not (KEY_EXTENSIONS & set(uploads._TYPES)), "the upload module accepts a key file"
    for f in sorted((API_ROOT / "routers").rglob("*.py")) + sorted((API_ROOT / "services").rglob("*.py")):
        src = f.read_text(encoding="utf-8")
        for m in re.finditer(r"allowed\s*=\s*([\(\[\{][^)\]\}]*[\)\]\}])", src):
            named = set(re.findall(r"[\"']\.?([a-z0-9]+)[\"']", m.group(1)))
            assert not (named & KEY_EXTENSIONS), f"{f.name} lets a key file be uploaded: {named & KEY_EXTENSIONS}"


def test_no_file_picker_in_the_web_app_offers_a_key_file():
    bad = []
    for f in sorted(WEB_ROOT.glob("app/**/*.tsx")) + sorted(WEB_ROOT.glob("components/**/*.tsx")):
        for m in re.finditer(r"accept=(?:\{?[\"'`])([^\"'`]*)", f.read_text(encoding="utf-8")):
            exts = {e.strip().lstrip(".").lower() for e in m.group(1).split(",")}
            if exts & KEY_EXTENSIONS or "application/x-pkcs12" in m.group(1):
                bad.append(f"{f.relative_to(WEB_ROOT)}: {m.group(1)}")
    assert not bad, "a file picker offers a key file: " + "; ".join(bad)
