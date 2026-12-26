-- Rollback of migration 924. WHAT IS LOST: which weeks of time were sent, approved or sent back, by whom and why; what the time on an invoice that
-- asks for less was worth, and why it does (the invoice keeps its own discount); and the bell notices of the two kinds. No time entry and no invoice is touched. The API
-- must be rolled back before this.
BEGIN;
DROP TRIGGER IF EXISTS a_kept_week_keeps_its_time ON public.time_entries;
DROP FUNCTION IF EXISTS public.a_kept_week_keeps_its_time();
DROP FUNCTION IF EXISTS public.timesheet_week_totals(uuid, timestamptz, timestamptz);
DROP TABLE IF EXISTS public.time_write_downs;
DROP TABLE IF EXISTS public.timesheet_weeks;
DELETE FROM public.notifications WHERE type IN ('timesheet', 'engagement_budget');
ALTER TABLE public.notifications DROP CONSTRAINT IF EXISTS notifications_type_check;
ALTER TABLE public.notifications
    ADD CONSTRAINT notifications_type_check CHECK (type IN (
        'task_assigned', 'risk_detected', 'document_processed',
        'compliance_due', 'ai_recommendation', 'status_changed',
        'task_reassigned', 'due_soon', 'overdue', 'task_overdue',
        'recurring_generated', 'workflow', 'portal_message', 'second_device', 'task_mention', 'ai_allowance'
    ));
COMMENT ON CONSTRAINT notifications_type_check ON public.notifications IS
    'Superset of migration 828''s list (which was a superset of 765''s, 450''s, 157''s and 122''s). The next widening must extend THIS list, found '
    'by number, not re-derive it. Migration 878 added ai_allowance.';
COMMIT;
