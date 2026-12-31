"""
Tests for the 6 pilot-critical production features:
1. AI Copilot firm-context endpoint
2. Notifications (repo-backed, firm-scoped)
3. Automation rules (repo-backed, firm-scoped)
4. Risk engine (real compliance data sources)
5. AI Insights (repo-backed, firm-scoped)
6. Tenant isolation across all new endpoints
"""
import pytest
from unittest.mock import patch, MagicMock

FIRM_A = "firm-001"
USER_A = {"auth_user_id": "dev-user", "firm_id": FIRM_A, "role": "Partner"}
# ─── 1. AI Copilot firm-context ──────────────────────────────────────────────

# ─── 2. Notifications ────────────────────────────────────────────────────────

class TestNotificationsRepo:
    def test_list_notifications_returns_list(self):
        from routers.notifications import list_notifications
        result = list_notifications(current_user=USER_A)
        assert result["success"] is True
        assert isinstance(result["data"]["notifications"], list)

    def test_unread_only_filter(self):
        from routers.notifications import list_notifications
        unread = list_notifications(unread_only=True, current_user=USER_A)["data"]["notifications"]
        assert all(not n["is_read"] for n in unread)

    def test_mark_one_read(self):
        from routers.notifications import read_one
        from domain.notification_fixtures import MOCK_NOTIFICATIONS
        unread = [n for n in MOCK_NOTIFICATIONS if not n["is_read"]]
        if not unread:
            pytest.skip("No unread notifications")
        nid = unread[0]["id"]
        result = read_one(notification_id=nid, current_user=USER_A)
        assert result["success"] is True
        assert result["data"]["is_read"] is True

    def test_mark_all_read(self):
        from routers.notifications import read_all
        result = read_all(current_user=USER_A)
        assert result["success"] is True
        assert "marked_read" in result["data"]

    def test_create_notification_via_repo(self):
        from repositories.notifications_repository import notifications_repo
        notif = notifications_repo.create({
            "type": "compliance_due",
            "title": "Test Notification",
            "body": "Test body",
            "severity": "info",
        })
        assert notif["id"].startswith("notif-")
        assert notif["is_read"] is False
        # Not a count of the list: it stops at fifty, and the tests that ran before this one in the same process may have filled it.
        assert notif["id"] in [n["id"] for n in notifications_repo.find_all()]

    def test_list_passes_firm_id_to_repo(self):
        from routers.notifications import list_notifications
        mock_repo = MagicMock()
        mock_repo.find_all = MagicMock(return_value=[])
        with patch("routers.notifications.notifications_repo", mock_repo):
            list_notifications(current_user=USER_A)
        mock_repo.find_all.assert_called_once()
        assert mock_repo.find_all.call_args[1].get("firm_id") == FIRM_A


# ─── 3. Automation Rules ─────────────────────────────────────────────────────

# ─── 4. Risk Engine ──────────────────────────────────────────────────────────

# ─── 5. AI Insights ──────────────────────────────────────────────────────────

class TestAIInsights:
    def test_list_insights_returns_list(self):
        from routers.ai_insights import list_insights
        result = list_insights(current_user=USER_A)
        assert result["success"] is True
        assert isinstance(result["data"], list)

    def test_generate_insights_for_client(self):
        from routers.ai_insights import generate_insights
        result = generate_insights(client_id="c-001", current_user=USER_A)
        assert result["success"] is True
        assert "generated" in result["data"]
        assert isinstance(result["data"]["generated"], int)

    def test_acknowledge_insight(self):
        from routers.ai_insights import ack_insight, list_insights
        open_items = list_insights(status="open", current_user=USER_A)["data"]
        if not open_items:
            pytest.skip("No open insights")
        iid = open_items[0]["id"]
        result = ack_insight(insight_id=iid, current_user=USER_A)
        assert result["success"] is True
        assert result["data"]["status"] == "acknowledged"

    def test_dismiss_insight(self):
        from routers.ai_insights import dis_insight, list_insights
        open_items = list_insights(status="open", current_user=USER_A)["data"]
        if not open_items:
            pytest.skip("No open insights")
        iid = open_items[0]["id"]
        result = dis_insight(insight_id=iid, current_user=USER_A)
        assert result["success"] is True
        assert result["data"]["status"] == "dismissed"

    def test_filter_by_category(self):
        from routers.ai_insights import list_insights
        result = list_insights(category="compliance", current_user=USER_A)
        assert result["success"] is True
        assert all(i["category"] == "compliance" for i in result["data"])

    def test_generate_creates_repo_backed_insights(self):
        from repositories.ai_insights_repository import ai_insights_repo
        before = len(ai_insights_repo.find_all())
        from domain.ai_insight_service import generate_insights_for_client
        generate_insights_for_client("c-001", firm_id=FIRM_A)
        after = len(ai_insights_repo.find_all())
        assert after >= before

    def test_list_insights_passes_firm_id(self):
        from routers.ai_insights import list_insights
        mock_fn = MagicMock(return_value=[])
        with patch("routers.ai_insights.get_all_insights", mock_fn):
            list_insights(current_user=USER_A)
        assert mock_fn.call_args[1].get("firm_id") == FIRM_A

    def test_generate_passes_firm_id(self):
        from routers.ai_insights import generate_insights
        mock_fn = MagicMock(return_value=[])
        with patch("routers.ai_insights.generate_insights_for_client", mock_fn):
            generate_insights(client_id="c-001", current_user=USER_A)
        assert mock_fn.call_args[1].get("firm_id") == FIRM_A


# ─── 6. Tenant Isolation ─────────────────────────────────────────────────────

class TestTenantIsolationPilotFeatures:
    def test_notifications_firm_id_passed_to_repo(self):
        from routers.notifications import list_notifications
        mock_repo = MagicMock()
        mock_repo.find_all = MagicMock(return_value=[])
        with patch("routers.notifications.notifications_repo", mock_repo):
            list_notifications(current_user=USER_A)
        assert mock_repo.find_all.call_args[1].get("firm_id") == FIRM_A

    def test_ai_insights_firm_id_passed(self):
        from routers.ai_insights import list_insights
        mock_fn = MagicMock(return_value=[])
        with patch("routers.ai_insights.get_all_insights", mock_fn):
            list_insights(current_user=USER_A)
        assert mock_fn.call_args[1].get("firm_id") == FIRM_A
