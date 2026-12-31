"""A refusal of what a person asked is logged as a warning, and only a fault as an error (POST-A-671).

Sentry raises an issue and emails the owner for an ERROR log and keeps a WARNING only as a breadcrumb. The document doors logged every
failure at ERROR before answering, so a CA typing an account code already in use paged the owner (Sentry PRACTICESYNC-38, 7 December
2026, 08:58 IST, which was the nightly robot doing it). These hold:
  * `core.exceptions.log_door_failure` logs a refusal the database made of what was asked (a duplicate, a rule, a constraint) at
    WARNING, without a stack, and anything else at ERROR, with its stack;
  * no `except` handler in a router both logs at ERROR and answers with `document_failure_detail`, unless it answers with a fixed
    status of 500 or more, which is a fault by its own statement.
"""
from __future__ import annotations

import ast
import logging
import pathlib

from postgrest.exceptions import APIError

from core.exceptions import document_failure_status, log_door_failure
from tests import seams

ROUTERS = pathlib.Path(__file__).resolve().parents[1] / "routers"


def _duplicate_code() -> APIError:
    return APIError({"code": "23505", "message": 'duplicate key value violates unique constraint "chart_of_accounts_shared_code_unique"',
                     "details": "Key (firm_id, account_code)=(f, 1401) already exists.", "hint": None})


def test_a_duplicate_is_a_warning_with_no_stack(caplog):
    assert document_failure_status(_duplicate_code()) < 500
    log = logging.getLogger("test.door")
    with caplog.at_level(logging.DEBUG, logger="test.door"):
        log_door_failure(log, _duplicate_code(), "create_account failed for firm %s", "f")
    [rec] = caplog.records
    assert rec.levelno == logging.WARNING and rec.exc_info is None
    assert rec.getMessage().startswith("create_account failed for firm f: ")


def test_a_fault_is_an_error_with_its_stack(caplog):
    log = logging.getLogger("test.door")
    try:
        raise RuntimeError("connection reset")
    except RuntimeError as e:
        with caplog.at_level(logging.DEBUG, logger="test.door"):
            log_door_failure(log, e, "list_receipts")
    [rec] = caplog.records
    assert rec.levelno == logging.ERROR and rec.exc_info and rec.getMessage() == "list_receipts: connection reset"


def _logs_at_error(node: ast.AST) -> bool:
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("error", "exception")
               and isinstance(n.func.value, ast.Name) and "log" in n.func.value.id.lower() for n in ast.walk(node))


def _answers_with_the_door_sentence(node: ast.AST) -> bool:
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "document_failure_detail"
               for n in ast.walk(node))


def _answers_a_fixed_fault(node: ast.AST) -> bool:
    for n in ast.walk(node):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "HTTPException":
            for kw in n.keywords:
                if kw.arg == "status_code" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, int):
                    return kw.value.value >= 500
    return False


def offenders(source: str, name: str) -> list[str]:
    out = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ExceptHandler) and _logs_at_error(node) and _answers_with_the_door_sentence(node) \
                and not _answers_a_fixed_fault(node):
            out.append(f"{name}:{node.lineno}")
    return out


def test_no_router_logs_a_refusal_as_a_fault():
    seen = 0
    bad: list[str] = []
    for path in sorted(ROUTERS.glob("*.py")):
        text = seams.text(path)
        seen += text.count("document_failure_detail(")
        bad += offenders(text, path.name)
    assert seen >= 20, f"only {seen} uses of document_failure_detail were found: the rule is reading nothing"
    assert bad == [], "log through core.exceptions.log_door_failure, which chooses the level from what the database said"


def test_the_rule_tells_the_two_apart():
    flagged = (
        "def f():\n    try:\n        g()\n    except Exception as e:\n"
        "        _logger.error('x: %s', e)\n"
        "        raise HTTPException(status_code=document_failure_status(e), detail=document_failure_detail(e, action='a'))\n")
    helper = flagged.replace("_logger.error('x: %s', e)", "log_door_failure(_logger, e, 'x')")
    fault = flagged.replace("status_code=document_failure_status(e)", "status_code=503")
    assert offenders(flagged, "probe") == ["probe:4"]
    assert offenders(helper, "probe") == [] and offenders(fault, "probe") == []
