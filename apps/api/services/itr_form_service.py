"""Which return form a client may use, asked of the client's own record (POST-C-073).

`domain/income_tax/form_eligibility` holds the rule; this reads the entity type and the saved computation a return is to be built on, puts the CA's own
answers beside them, and words the answer. The screen and the create door ask the same function, so what one recommends the other does not refuse.
"""
from __future__ import annotations

from typing import Iterable, Optional

from fastapi import HTTPException

from core import db_provider
from core.ist_clock import assessment_year_for
from domain.income_tax import form_eligibility as FE
from domain.income_tax.assessee import assessee_kind_for_entity_type, implies_business_income, is_trust_or_society

NO_ENTITY_TYPE = "Which form this client may use depends on what the client is, and no entity type is recorded. Set it on the client's record."


def _entity_type(firm_id: str, client_id: str) -> Optional[str]:
    db = db_provider.request_db_or_none()
    if db is None:
        return None
    rows = db.table("clients").select("entity_type").eq("firm_id", firm_id).eq("id", client_id).limit(1).execute().data or []
    return (rows[0].get("entity_type") if rows else None) or None


def _computation(firm_id: str, snapshot_id: Optional[str]) -> Optional[dict]:
    if not snapshot_id:
        return None
    from domain.income_tax.computation_workspace import get_snapshot
    found = (get_snapshot(firm_id, snapshot_id) or {}).get("computation_json")
    return found if isinstance(found, dict) else None


def _known(entity_type: Optional[str], computation: Optional[dict], true_of_the_client: Iterable[str], rest_checked: bool) -> dict[str, Optional[bool]]:
    """Every question's answer. The computation is the record: where it holds the fact, a different answer given by hand does not replace it."""
    given = set(true_of_the_client)
    known: dict[str, Optional[bool]] = {c: True if c in given else (False if rest_checked else None) for c in FE.CODES}
    if implies_business_income(entity_type):
        # The entity type is itself a business. A saved figure of nil does not settle whether there was one, so the CA's answer stands.
        known[FE.BUSINESS] = True
    held = FE.facts_from_computation(computation)
    if implies_business_income(entity_type) and not held.get(FE.BUSINESS):
        held.pop(FE.BUSINESS, None)
    known.update(held)
    return known


def check(entity_type: Optional[str], financial_year: str, computation: Optional[dict] = None, true_of_the_client: Iterable[str] = (),
          rest_checked: bool = False) -> Optional[FE.Check]:
    """The rule's answer, or None where the entity type is not one it can be asked of."""
    person, refusal = assessee_kind_for_entity_type(entity_type)
    if is_trust_or_society(entity_type):
        person = None                                      # which form it uses turns on the return, not on how it is taxed
    elif refusal:
        return None
    return FE.check(assessment_year_for(financial_year) or "", person, _known(entity_type, computation, true_of_the_client, rest_checked))


def check_for_client(firm_id: str, client_id: str, financial_year: str, *, computation_snapshot_id: Optional[str] = None,
                     true_of_the_client: Iterable[str] = (), rest_checked: bool = False) -> dict:
    """The answer the screen draws. A form's `questions` are every one the record leaves open, answered on this request or not, so a tick can be taken
    back; its `status` is with the answers given."""
    entity_type, computation = _entity_type(firm_id, client_id), _computation(firm_id, computation_snapshot_id)
    result = check(entity_type, financial_year, computation, true_of_the_client, rest_checked)
    asked = check(entity_type, financial_year, computation)
    if result is None or asked is None:
        return {"rule": None, "recommended": None, "note": NO_ENTITY_TYPE, "forms": []}
    return {
        "rule": result.rule, "recommended": result.recommended, "note": result.note,
        "forms": [{"form": a.form, "status": a.status, "because": list(a.because),
                   "questions": [{"code": c, "ask": FE.the_ask(c)} for c in FE.in_order(asked.of(a.form).unanswered)]} for a in result.forms],
    }


def refuse_a_form_that_is_ruled_out(firm_id: str, client_id: str, financial_year: str, itr_form: str, *, computation_snapshot_id: Optional[str] = None,
                                    true_of_the_client: Iterable[str] = (), rest_checked: bool = False) -> Optional[str]:
    """A 422 with the fact that rules the form out; otherwise the sentence to show beside a form some question of which is unanswered, or None."""
    form = (itr_form or "").strip().upper()
    if form not in FE.FORMS:
        return None                                        # `itr_workflow.validated_form` refuses it, naming the seven
    result = check(_entity_type(firm_id, client_id), financial_year, _computation(firm_id, computation_snapshot_id), true_of_the_client, rest_checked)
    if result is None:
        return None
    answer = result.of(form)
    if answer.status == FE.RULED_OUT:
        instead = f" {result.recommended} is the form that fits." if result.recommended else ""
        raise HTTPException(422, detail=f"{' '.join(answer.because)}{instead}")
    if form in FE.SIMPLE and answer.status == FE.NOT_TOLD:
        if result.rule is None:
            return result.note
        return f"{form} may be used only if none of its exclusions applies to the client, and {len(answer.unanswered)} of its questions have not been answered."
    return None
