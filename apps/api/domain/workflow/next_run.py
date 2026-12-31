"""When a saved schedule is next due."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

logger = logging.getLogger("caflow.scheduler")


def _compute_next_run(cron_expression: str, timezone_str: str = "Asia/Kolkata") -> str:
    """Compute the next run time from a standard 5-field cron expression.

    Uses APScheduler's own CronTrigger.from_crontab (already a hard
    dependency) plus the stdlib zoneinfo — NOT croniter/pytz, which were
    never added to requirements.txt: every call silently hit the except
    branch and fell back to "now + 1 day", so no workflow schedule's cron
    expression was ever actually honored (R2.7 adversarial-review finding).
    """
    try:
        from zoneinfo import ZoneInfo
        from apscheduler.triggers.cron import CronTrigger
        tz = ZoneInfo(timezone_str)
        trigger = CronTrigger.from_crontab(cron_expression, timezone=tz)
        now = datetime.now(tz)
        next_dt = trigger.get_next_fire_time(None, now)
        if next_dt is None:
            raise ValueError(f"cron expression '{cron_expression}' has no future fire time")
        return next_dt.astimezone(timezone.utc).isoformat()
    except Exception as e:
        logger.error("Failed to compute next run for cron %s: %s", cron_expression, e)
        from datetime import timedelta
        return (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

compute_next_run = _compute_next_run
