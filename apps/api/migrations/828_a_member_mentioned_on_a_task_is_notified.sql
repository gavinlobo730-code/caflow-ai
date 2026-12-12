-- POST-A-199: a member mentioned in a comment on a task is told, in the bell, by a notification of its own type.
--
-- The notification's type is held by notifications_type_check, last restated by migration 765 (found by number, as its comment
-- asks). This restates that list exactly and adds 'task_mention'; nothing else changes. One transaction, as every migration is.

ALTER TABLE public.notifications DROP CONSTRAINT IF EXISTS notifications_type_check;
ALTER TABLE public.notifications
    ADD CONSTRAINT notifications_type_check CHECK (type IN (
        'task_assigned', 'risk_detected', 'document_processed',
        'compliance_due', 'ai_recommendation', 'status_changed',
        'task_reassigned', 'due_soon', 'overdue', 'task_overdue',
        'recurring_generated',
        'workflow',
        'portal_message',
        -- migration 765: a login that already had a live session signed in on another device
        'second_device',
        -- migration 828: a member mentioned in a comment on a task
        'task_mention'
    ));

COMMENT ON CONSTRAINT notifications_type_check ON public.notifications IS
    'Superset of migration 765''s list (which was a superset of 450''s, 157''s and 122''s). The next widening must extend THIS list, found '
    'by number, not re-derive it. Migration 828 added task_mention.';
