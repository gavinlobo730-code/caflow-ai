"""DIR-3 KYC is three-yearly since 31-03-2026, and the product computes no KYC year (POST-A-735).

WHAT WAS WRONG
    G.S.R. 943(E) of 31-12-2025, the Companies (Appointment and Qualification of Directors) Amendment Rules, 2025, in force on
    31-03-2026 (stored at docs/compliance/sources/companies-act/aqd-amendment-rules-2025-gsr-943e.txt), substitutes Rule 12A:
    12A(1) asks every individual who holds a DIN on 31 March of a financial year for Form No. DIR-3 KYC Web "on or before the 30th
    June of the immediately following every third consecutive financial year", and 12A(2) within thirty days of a change in their
    personal mobile number, email address or residential address. The firm's MCA screen still dated a DIR-3 KYC card on the AGM
    default ("Rule 12A — Director KYC annual") and told the CA "Director KYC due date: 30 Sep annually"; the assistant's brief said
    "DIR-3 KYC: 30 September annually" and the ROC engagement letter template promised "Director KYC (DIR-3 KYC) annually". And a
    director with no KYC due date recorded read "Due in 0d" and was counted among the KYC due within 30 days, because nothing could
    record one.

WHAT IT DOES NOW
    Every one states the rule as it now stands. No KYC date is computed: the notification has no transition provision and does not
    say from which financial year the three are counted, so a director's KYC due date is the one the CA records on the director,
    which the director API now takes (create and edit), and a director with none reads "Date not recorded" and is counted nowhere.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests import stores

ITS_CLIENTS = {"firm-1": ["client-123"]}

pytestmark = pytest.mark.usefixtures("dev_header_auth")

_REPO = Path(__file__).resolve().parents[3]
_FIRM_MCA = _REPO / "apps/web/app/mca/page.tsx"
_CLIENT_MCA = _REPO / "apps/web/app/clients/[id]/compliance/mca/page.tsx"
_SOURCE = _REPO / "docs/compliance/sources/companies-act/aqd-amendment-rules-2025-gsr-943e.txt"

_HEADERS = {"X-User-Email": "partner@test.com", "X-User-Role": "partner", "X-Firm-ID": "firm-1"}

#: "annual", "annually", "every year", "30 Sep" or "30 September" within a short reach of DIR-3 KYC or Director KYC.
_YEARLY = re.compile(r"(DIR-?3[ -]?KYC|Director KYC)[^\n]{0,80}(annual|every year|30 Sep)", re.IGNORECASE)


def test_the_rule_this_file_holds_is_the_one_the_stored_notification_states():
    text = " ".join(_SOURCE.read_text(encoding="utf-8").split())
    assert "They shall come into force on the 31st day of March, 2026." in text
    assert "on or before the 30th June of the immediately following every third consecutive financial year" in text
    assert "within a period of thirty days of such change" in text


@pytest.mark.parametrize("path", [
    "apps/web/app/mca/page.tsx",
    "apps/web/app/clients/[id]/compliance/mca/page.tsx",
    "apps/api/routers/assistant.py",
    "apps/api/routers/engagement_letters.py",
])
def test_no_screen_prompt_or_template_says_dir3_kyc_is_yearly(path):
    src = (_REPO / path).read_text(encoding="utf-8")
    hit = _YEARLY.search(src)
    assert hit is None, f"{path} still states DIR-3 KYC as yearly: {hit.group(0)!r}"


def test_the_assistant_states_the_three_year_rule_and_names_no_year():
    from routers import assistant
    prompt = " ".join(assistant.SYSTEM_PROMPT.split())
    assert "by 30 June after every third consecutive financial year" in prompt
    assert "within 30 days of a change in the director's mobile number, email or residential address" in prompt
    assert "never state a director's next KYC year" in prompt


def test_the_firm_mca_deadlines_compute_no_dir3_kyc_date():
    src = _FIRM_MCA.read_text(encoding="utf-8")
    body = src[src.index("function keyDeadlines()"):]
    body = body[:body.index("\n}\n")]
    assert "DIR-3" not in body, "the Deadlines cards date DIR-3 KYC again; no KYC year is computed (POST-A-735)"
    assert "{DIR3_KYC_RULE}" in src and "{DIR3_KYC_NO_DATE}" in src


def test_a_director_with_no_kyc_date_is_not_due_in_zero_days():
    src = _FIRM_MCA.read_text(encoding="utf-8")
    assert re.search(r"function daysUntilKyc\(kycDueDate: string\): number \| null", src)
    assert "?? 0" not in src[src.index("function daysUntilKyc"):src.index("function daysUntilKyc") + 300]
    assert "diff !== null && diff >= 0 && diff <= 30" in src
    assert "Date not recorded" in src


def test_the_client_workspace_records_the_date():
    src = _CLIENT_MCA.read_text(encoding="utf-8")
    assert 'kyc_due_date: form.kyc_due_date || null' in src
    assert "JSON.stringify({ kyc_due_date: due } satisfies" in src


@pytest.fixture
def client():
    from main import app
    stores.MCA_DIRECTORS.clear()
    yield TestClient(app)
    stores.MCA_DIRECTORS.clear()


def _director(client, **extra):
    return client.post("/api/mca-workspace/directors", json={
        "client_id": "client-123", "din": "12345678", "name": "Ravi Kumar", "designation": "Director", **extra,
    }, headers=_HEADERS)


def test_a_director_is_created_with_the_kyc_due_date_the_ca_records(client):
    res = _director(client, kyc_due_date="2029-06-30")
    assert res.status_code == 200, res.text
    assert res.json()["data"]["kyc_due_date"] == "2029-06-30"


def test_a_blank_kyc_due_date_on_a_new_director_is_no_date(client):
    res = _director(client, kyc_due_date="")
    assert res.status_code == 200, res.text
    assert res.json()["data"]["kyc_due_date"] is None


def test_an_edit_records_the_kyc_due_date_and_refuses_a_blank_or_a_non_date(client):
    director_id = _director(client).json()["data"]["id"]
    res = client.patch(f"/api/mca-workspace/directors/{director_id}", json={"kyc_due_date": "2029-06-30"}, headers=_HEADERS)
    assert res.json()["success"] is True and res.json()["data"]["kyc_due_date"] == "2029-06-30"
    for bad in ("", "30/06/2029"):
        refused = client.patch(f"/api/mca-workspace/directors/{director_id}", json={"kyc_due_date": bad}, headers=_HEADERS)
        assert refused.status_code == 422, (bad, refused.text)
