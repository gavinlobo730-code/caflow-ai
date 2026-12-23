-- Rollback of migration 878. WHAT IS LOST: every limit set for one person or one feature, the level at which a firm asked to be told and the month it was
-- last told, the notices of that kind (their type is not in the older list, so they are deleted), and the fingerprint of each file stored since. No
-- document, no usage row and no firm-wide limit is touched. The API must be rolled back before this.
BEGIN;
DROP INDEX IF EXISTS public.idx_client_profile_history_profile;
DROP INDEX IF EXISTS public.idx_client_documents_client_content;
ALTER TABLE public.client_documents DROP CONSTRAINT IF EXISTS client_documents_content_sha256_is_a_digest;
ALTER TABLE public.client_documents DROP COLUMN IF EXISTS content_sha256;
DELETE FROM public.notifications WHERE type = 'ai_allowance';
ALTER TABLE public.notifications DROP CONSTRAINT IF EXISTS notifications_type_check;
ALTER TABLE public.notifications
    ADD CONSTRAINT notifications_type_check CHECK (type IN (
        'task_assigned', 'risk_detected', 'document_processed',
        'compliance_due', 'ai_recommendation', 'status_changed',
        'task_reassigned', 'due_soon', 'overdue', 'task_overdue',
        'recurring_generated', 'workflow', 'portal_message', 'second_device', 'task_mention'
    ));
COMMENT ON CONSTRAINT notifications_type_check ON public.notifications IS
    'Superset of migration 765''s list (which was a superset of 450''s, 157''s and 122''s). The next widening must extend THIS list, found '
    'by number, not re-derive it. Migration 828 added task_mention.';
DROP FUNCTION IF EXISTS public.ai_usage_by_person_and_feature(uuid, timestamptz, timestamptz);
DROP TABLE IF EXISTS public.ai_usage_limits;
ALTER TABLE public.ai_firm_budgets DROP CONSTRAINT IF EXISTS ai_firm_budgets_alerted_month_is_a_month;
ALTER TABLE public.ai_firm_budgets DROP CONSTRAINT IF EXISTS ai_firm_budgets_alert_percent_is_a_share;
ALTER TABLE public.ai_firm_budgets DROP COLUMN IF EXISTS alerted_month;
ALTER TABLE public.ai_firm_budgets DROP COLUMN IF EXISTS alert_percent;
COMMIT;
