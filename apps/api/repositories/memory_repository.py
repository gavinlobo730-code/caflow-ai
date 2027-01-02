"""Repository for Phase 13 AI Memory & Compounding Intelligence.


Tables used:
    client_profiles, client_profile_history,
    firm_profiles,
    ai_memory_triggers,
    pattern_anomalies,
    year_end_reports
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Optional

from repositories.base import BaseRepository
from core import db_provider


_get_db = db_provider.request_db


def _write_db():
    """The client every INSERT and UPDATE in this repository goes through: the privileged one (POST-A-257).

    A signed-in session holds no write privilege on any of these tables (migration 507), so nothing here may write as the
    caller. Reads stay on `_get_db` (the caller's own session, so row security still narrows them). Writing privileged means
    row security is no longer the second lock on a write, so every write names its firm and an update addresses a row by
    firm AND id."""
    return db_provider.service_db()


def _now() -> str:
    return datetime.utcnow().isoformat()


def _uid() -> str:
    return str(uuid.uuid4())


class MemoryRepository(BaseRepository):
    """AI Memory & Compounding Intelligence — five-table repository."""

    # ── Client Profiles ───────────────────────────────────────────────────────

    def get_current_profile(
        self, firm_id: str, client_id: str
    ) -> Optional[dict]:
        """Return the active profile for a client, or None."""

        result = (
            _get_db()
            .table("client_profiles")
            .select("*")
            .eq("firm_id", firm_id)
            .eq("client_id", client_id)
            .eq("is_current", True)
            .order("profile_version", desc=True)
            .limit(1)
            .execute()
        )
        return result.data[0] if result.data else None

    def upsert_profile(
        self, firm_id: str, client_id: str, profile_data: dict
    ) -> dict:
        """Retire the current profile, insert the new one, and snapshot the old."""
        now = _now()

        # --- Supabase path ---
        db = _get_db()          # reads, on the caller's own session
        write = _write_db()     # every write below, privileged and firm-scoped

        # Determine next version
        existing = (
            db.table("client_profiles")
            .select("id, profile_version")
            .eq("firm_id", firm_id)
            .eq("client_id", client_id)
            .eq("is_current", True)
            .limit(1)
            .execute()
        )
        old_version = existing.data[0]["profile_version"] if existing.data else 0
        old_profile_id = existing.data[0]["id"] if existing.data else None

        # Retire old profile and snapshot it
        if old_profile_id:
            write.table("client_profiles").update(
                {"is_current": False, "updated_at": now}
            ).eq("id", old_profile_id).eq("firm_id", firm_id).execute()

            snapshot_result = (
                db.table("client_profiles")
                .select("*")
                .eq("id", old_profile_id)
                .eq("firm_id", firm_id)
                .maybe_single()
                .execute()
            )
            if snapshot_result.data:
                write.table("client_profile_history").insert({
                    "id": _uid(),
                    "firm_id": firm_id,
                    "client_id": client_id,
                    "profile_id": old_profile_id,
                    "profile_version": old_version,
                    "snapshot": snapshot_result.data,
                    "computed_at": now,
                }).execute()

        # Written inline rather than as `.insert(record)`. Every one of these
        # names is a column, and tests/test_backend_columns_exist_pg.py reads
        # them as TEXT out of the call — a payload built in a variable hides all
        # eighteen from it. That blind spot is why nobody noticed that the
        # migrations' client_profiles had NINE columns while production had
        # twenty-nine, so this table's writes could not have run on any
        # database built from the repository (migration 320).
        result = write.table("client_profiles").insert({
            "id": _uid(),
            "firm_id": firm_id,
            "client_id": client_id,
            "profile_version": old_version + 1,
            "preferred_contact": None,
            "missed_deadline_count": 0,
            "notice_count": 0,
            "compliance_score": None,
            "cash_flow_risk_months": [],
            "recurring_issues": [],
            "common_provisions": [],
            "common_auditor_requests": [],
            "last_computed_at": now,
            "data_points_used": 0,
            "is_current": True,
            "created_at": now,
            "updated_at": now,
            **profile_data,
        }).execute()
        return result.data[0]

    def list_profiles(self, firm_id: str, limit: int = 50) -> list[dict]:
        """Return all current client profiles for a firm."""

        result = (
            _get_db()
            .table("client_profiles")
            .select("*")
            .eq("firm_id", firm_id)
            .eq("is_current", True)
            .order("compliance_score")
            .limit(limit)
            .execute()
        )
        rows = result.data or []
        # By name: the screen printed the client's id.
        named = (_get_db().table("clients").select("id, client_name").eq("firm_id", firm_id).in_("id", [r["client_id"] for r in rows]).execute().data or []) if rows else []
        names = {c["id"]: c.get("client_name") for c in named}
        return [{**r, "client_name": names.get(r["client_id"])} for r in rows]

    # ── Firm Profiles ─────────────────────────────────────────────────────────

    def get_firm_profile(self, firm_id: str) -> Optional[dict]:
        """Return the current firm-level intelligence profile."""

        result = (
            _get_db()
            .table("firm_profiles")
            .select("*")
            .eq("firm_id", firm_id)
            .eq("is_current", True)
            .maybe_single()
            .execute()
        )
        return result.data

    def upsert_firm_profile(self, firm_id: str, profile_data: dict) -> dict:
        """Create or replace the firm profile."""
        now = _now()

        # Supabase: retire existing and insert fresh (UNIQUE constraint on firm_id
        # means we UPDATE if exists, else INSERT)
        db = _get_db()          # the read, on the caller's own session
        existing = (
            db.table("firm_profiles")
            .select("id")
            .eq("firm_id", firm_id)
            .maybe_single()
            .execute()
        )
        if existing.data:
            result = (
                _write_db().table("firm_profiles")
                .update({**profile_data, "last_computed_at": now, "updated_at": now})
                .eq("firm_id", firm_id)
                .execute()
            )
            return result.data[0]

        record = {
            "id": _uid(),
            "firm_id": firm_id,
            "peak_workload_months": [],
            "avg_tasks_per_client": None,
            "common_bottleneck_types": None,
            "team_utilisation_trend": None,
            "portfolio_compliance_score": None,
            "common_risk_categories": None,
            "portfolio_health_trend": None,
            "avg_revenue_per_client_paise": None,
            "revenue_growth_trend": None,
            "billing_recovery_rate": None,
            "deadline_concentration": {},
            "capacity_risk_months": [],
            "last_computed_at": now,
            "is_current": True,
            "created_at": now,
            "updated_at": now,
            **profile_data,
        }
        result = _write_db().table("firm_profiles").insert(record).execute()
        return result.data[0]

    # ── AI Memory Triggers ────────────────────────────────────────────────────

    def create_trigger(
        self,
        firm_id: str,
        client_id: Optional[str],
        trigger_type: str,
        title: str,
        what_detected: str,
        evidence: list,
        why_it_matters: str,
        recommended_action: str,
        confidence: float,
        severity: str,
        source_data: Optional[dict] = None,
        profile_version: Optional[int] = None,
    ) -> dict:
        now = _now()
        record = {
            "id": _uid(),
            "firm_id": firm_id,
            "client_id": client_id,
            "trigger_type": trigger_type,
            "title": title,
            "what_detected": what_detected,
            "evidence": evidence,
            "why_it_matters": why_it_matters,
            "recommended_action": recommended_action,
            "confidence": confidence,
            "severity": severity,
            "status": "active",
            "acknowledged_by": None,
            "acknowledged_at": None,
            "resolved_at": None,
            "source_data": source_data or {},
            "profile_version": profile_version,
            "created_at": now,
            "updated_at": now,
        }

        result = _write_db().table("ai_memory_triggers").insert(record).execute()
        return result.data[0]

    def list_triggers(
        self,
        firm_id: str,
        client_id: Optional[str] = None,
        trigger_type: Optional[str] = None,
        status: str = "active",
        limit: int = 50,
    ) -> list[dict]:

        query = (
            _get_db()
            .table("ai_memory_triggers")
            .select("*")
            .eq("firm_id", firm_id)
        )
        if client_id:
            query = query.eq("client_id", client_id)
        if trigger_type:
            query = query.eq("trigger_type", trigger_type)
        if status:
            query = query.eq("status", status)
        result = query.order("created_at", desc=True).limit(limit).execute()
        return result.data or []

    def get_trigger(self, firm_id: str, trigger_id: str) -> Optional[dict]:
        """One trigger, firm-scoped. Exists so the router can resolve its client
        BEFORE acknowledge/dismiss writes."""
        rows = (_get_db().table("ai_memory_triggers").select("*")
                .eq("id", trigger_id).eq("firm_id", firm_id)
                .limit(1).execute().data) or []
        return rows[0] if rows else None

    def get_anomaly(self, firm_id: str, anomaly_id: str) -> Optional[dict]:
        """One anomaly, firm-scoped. Same reason as get_trigger."""
        rows = (_get_db().table("pattern_anomalies").select("*")
                .eq("id", anomaly_id).eq("firm_id", firm_id)
                .limit(1).execute().data) or []
        return rows[0] if rows else None

    def acknowledge_trigger(
        self, firm_id: str, trigger_id: str, user_id: str
    ) -> Optional[dict]:
        now = _now()
        updates = {
            "status": "acknowledged",
            "acknowledged_by": user_id,
            "acknowledged_at": now,
            "updated_at": now,
        }

        result = (
            _write_db()
            .table("ai_memory_triggers")
            .update(updates)
            .eq("id", trigger_id)
            .eq("firm_id", firm_id)
            .execute()
        )
        return result.data[0] if result.data else None

    def resolve_trigger(self, firm_id: str, trigger_id: str) -> Optional[dict]:
        now = _now()
        updates = {
            "status": "resolved",
            "resolved_at": now,
            "updated_at": now,
        }

        result = (
            _write_db()
            .table("ai_memory_triggers")
            .update(updates)
            .eq("id", trigger_id)
            .eq("firm_id", firm_id)
            .execute()
        )
        return result.data[0] if result.data else None

    def dismiss_trigger(self, firm_id: str, trigger_id: str) -> Optional[dict]:
        now = _now()
        updates = {"status": "dismissed", "updated_at": now}

        result = (
            _write_db()
            .table("ai_memory_triggers")
            .update(updates)
            .eq("id", trigger_id)
            .eq("firm_id", firm_id)
            .execute()
        )
        return result.data[0] if result.data else None

    def get_recent_triggers(
        self,
        firm_id: str,
        client_id: str,
        trigger_type: str,
        days: int = 90,
    ) -> list[dict]:
        """Return recent triggers for deduplication — avoids re-raising known issues."""
        cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()

        result = (
            _get_db()
            .table("ai_memory_triggers")
            .select("*")
            .eq("firm_id", firm_id)
            .eq("client_id", client_id)
            .eq("trigger_type", trigger_type)
            .gte("created_at", cutoff)
            .order("created_at", desc=True)
            .execute()
        )
        return result.data or []

    # ── Pattern Anomalies ─────────────────────────────────────────────────────

    def create_anomaly(
        self,
        firm_id: str,
        client_id: Optional[str],
        anomaly_type: str,
        metric_name: str,
        baseline: Optional[float],
        actual: Optional[float],
        period: str,
        explanation: Optional[str] = None,
        evidence: Optional[list] = None,
    ) -> dict:
        deviation_pct = None
        deviation_score = None
        if baseline is not None and actual is not None and baseline != 0:
            deviation_pct = round(((actual - baseline) / abs(baseline)) * 100, 2)

        now = _now()
        record = {
            "id": _uid(),
            "firm_id": firm_id,
            "client_id": client_id,
            "anomaly_type": anomaly_type,
            "metric_name": metric_name,
            "baseline_value": baseline,
            "actual_value": actual,
            "deviation_pct": deviation_pct,
            "deviation_score": deviation_score,
            "period": period,
            "explanation": explanation,
            "evidence": evidence or [],
            "status": "open",
            "created_at": now,
        }

        result = _write_db().table("pattern_anomalies").insert(record).execute()
        return result.data[0]

    def list_anomalies(
        self,
        firm_id: str,
        client_id: Optional[str] = None,
        status: str = "open",
        limit: int = 50,
    ) -> list[dict]:

        query = (
            _get_db()
            .table("pattern_anomalies")
            .select("*")
            .eq("firm_id", firm_id)
        )
        if client_id:
            query = query.eq("client_id", client_id)
        if status:
            query = query.eq("status", status)
        result = query.order("created_at", desc=True).limit(limit).execute()
        return result.data or []

    def update_anomaly_status(
        self, firm_id: str, anomaly_id: str, status: str
    ) -> Optional[dict]:

        result = (
            _write_db()
            .table("pattern_anomalies")
            .update({"status": status})
            .eq("id", anomaly_id)
            .eq("firm_id", firm_id)
            .execute()
        )
        return result.data[0] if result.data else None

    # ── Year-End Reports ──────────────────────────────────────────────────────

    def create_year_end_report(
        self,
        firm_id: str,
        client_id: str,
        financial_year: str,
        data: dict,
    ) -> dict:
        now = _now()
        record = {
            "id": _uid(),
            "firm_id": firm_id,
            "client_id": client_id,
            "financial_year": financial_year,
            "prior_year_lessons": [],
            "recurring_provisions": [],
            "auditor_requests": [],
            "historical_bottlenecks": [],
            "planning_recommendations": [],
            "ai_narrative": None,
            "generated_at": now,
            "status": "draft",
            **data,
        }

        result = _write_db().table("year_end_reports").insert(record).execute()
        return result.data[0]

    def get_year_end_report(
        self, firm_id: str, client_id: str, financial_year: str
    ) -> Optional[dict]:

        result = (
            _get_db()
            .table("year_end_reports")
            .select("*")
            .eq("firm_id", firm_id)
            .eq("client_id", client_id)
            .eq("financial_year", financial_year)
            .order("generated_at", desc=True)
            .limit(1)
            .execute()
        )
        return result.data[0] if result.data else None

memory_repo = MemoryRepository()


# ── Mock data ─────────────────────────────────────────────────────────────────

