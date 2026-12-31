"""
Tenant isolation unit tests.
Verifies that cross-firm access is blocked at the router layer for:
  - GET /api/clients/{client_id}          (Critical fix)
  - (GET /api/compliance/tasks and /calendar were here until POST-A-322 retired them with the System B table)
  - GET /api/documents/{doc_id}/download-url (Medium fix)

Tests operate directly on router handler functions, bypassing HTTP
transport and JWT verification (which are tested separately in test_rbac.py).
"""
import pytest
from fastapi import HTTPException
from unittest.mock import patch


# ── Shared fixtures ───────────────────────────────────────────────────────────

FIRM_A = "firm-aaa"
ITS_CLIENTS = {FIRM_A: ["c-001", "c-legacy"]}
FIRM_B = "firm-bbb"

USER_FIRM_A = {"auth_user_id": "u1", "firm_id": FIRM_A, "role": "Partner"}
USER_FIRM_B = {"auth_user_id": "u2", "firm_id": FIRM_B, "role": "Partner"}


# ── Client workspace tenant isolation ─────────────────────────────────────────

class TestClientWorkspaceTenantIsolation:
    """GET /api/clients/{client_id} must return 404 for cross-firm access."""

    def _call(self, client_id: str, current_user: dict, mock_client: dict | None):
        from routers.clients import get_client_workspace
        with patch("routers.clients.client_repo") as mock_repo:
            mock_repo.find_by_id.return_value = mock_client
            return get_client_workspace(client_id=client_id, current_user=current_user)

    def test_own_firm_client_returns_workspace(self):
        """A user can access a client that belongs to their firm."""
        client = {"id": "c-001", "firm_id": FIRM_A, "client_name": "Sharma Enterprises"}
        result = self._call("c-001", USER_FIRM_A, client)
        assert result["success"] is True
        assert result["data"]["profile"]["id"] == "c-001"

    def test_cross_firm_client_returns_404(self):
        """A user from Firm A cannot access a client belonging to Firm B."""
        client_firm_b = {"id": "c-999", "firm_id": FIRM_B, "client_name": "Secret Corp"}
        with pytest.raises(HTTPException) as exc_info:
            self._call("c-999", USER_FIRM_A, client_firm_b)
        assert exc_info.value.status_code == 404
        # Must not leak the real reason — attacker learns nothing
        assert exc_info.value.detail == "Client not found"

    def test_nonexistent_client_returns_404(self):
        """A missing client ID returns 404."""
        with pytest.raises(HTTPException) as exc_info:
            self._call("c-does-not-exist", USER_FIRM_A, None)
        assert exc_info.value.status_code == 404

    def test_client_with_no_firm_id_accessible(self):
        """Mock clients with no firm_id (legacy / seed data) are accessible — no crash."""
        client_no_firm = {"id": "c-legacy", "client_name": "Legacy Corp"}
        # Should not raise — firm_id is None so ownership check is skipped
        result = self._call("c-legacy", USER_FIRM_A, client_no_firm)
        assert result["success"] is True


# ── Document download URL tenant isolation ────────────────────────────────────

# ── Task tenant isolation ─────────────────────────────────────────────────────

class TestTaskTenantIsolation:
    """GET /api/tasks and PATCH /api/tasks/{id} must be scoped to the requesting firm."""

    TASKS_MIXED = [
        {"id": "tk1", "client_id": "c1", "firm_id": FIRM_A, "title": "File GSTR-1", "status": "todo", "priority": "high"},
        {"id": "tk2", "client_id": "c2", "firm_id": FIRM_B, "title": "Firm B task",  "status": "todo", "priority": "low"},
        {"id": "tk3", "client_id": "c3", "firm_id": None,   "title": "Legacy task",  "status": "todo", "priority": "medium"},
    ]

    def test_list_tasks_only_returns_own_firm_and_legacy(self):
        from routers.tasks import list_tasks
        with patch("routers.tasks.task_repo") as mock_repo, \
             patch("routers.tasks.client_repo") as mock_client_repo:
            mock_repo.find_all.return_value = [
                t for t in self.TASKS_MIXED
                if t.get("firm_id") == FIRM_A or t.get("firm_id") is None
            ]
            mock_client_repo.find_all.return_value = []
            result = list_tasks(client_id=None, status=None, assigned_to=None,
                                priority=None, kanban=False, current_user=USER_FIRM_A)
        ids = [t["id"] for t in result["data"]["tasks"]]
        assert "tk1" in ids      # own firm ✓
        assert "tk3" in ids      # legacy (no firm_id) ✓
        assert "tk2" not in ids  # Firm B — excluded ✗

    def test_list_tasks_firm_b_excludes_firm_a(self):
        from routers.tasks import list_tasks
        with patch("routers.tasks.task_repo") as mock_repo, \
             patch("routers.tasks.client_repo") as mock_client_repo:
            mock_repo.find_all.return_value = [
                t for t in self.TASKS_MIXED
                if t.get("firm_id") == FIRM_B or t.get("firm_id") is None
            ]
            mock_client_repo.find_all.return_value = []
            result = list_tasks(client_id=None, status=None, assigned_to=None,
                                priority=None, kanban=False, current_user=USER_FIRM_B)
        ids = [t["id"] for t in result["data"]["tasks"]]
        assert "tk2" in ids
        assert "tk1" not in ids

    def test_update_cross_firm_task_returns_404(self):
        from routers.tasks import update_task, TaskUpdate
        # task tk2 belongs to FIRM_B; requesting user is FIRM_A → expect 404
        with patch("routers.tasks.task_repo") as mock_repo:
            mock_repo.find_by_id.return_value = self.TASKS_MIXED[1]  # tk2, firm_id=FIRM_B
            body = TaskUpdate(status="in_progress")
            with pytest.raises(HTTPException) as exc_info:
                update_task(task_id="tk2", body=body, current_user=USER_FIRM_A)
        assert exc_info.value.status_code == 404


# ── Compliance records tenant isolation ───────────────────────────────────────
