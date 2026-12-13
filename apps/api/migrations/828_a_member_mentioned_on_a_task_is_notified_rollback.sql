-- Rollback of migration 828: back to migration 765's list. A task_mention notification already written would violate it, so they
-- are removed first (they are notices, and the comment that caused each is kept on the task's timeline).
DELETE FROM public.notifications WHERE type = 'task_mention';
ALTER TABLE public.notifications DROP CONSTRAINT IF EXISTS notifications_type_check;
ALTER TABLE public.notifications
    ADD CONSTRAINT notifications_type_check CHECK (type IN (
        'task_assigned', 'risk_detected', 'document_processed',
        'compliance_due', 'ai_recommendation', 'status_changed',
        'task_reassigned', 'due_soon', 'overdue', 'task_overdue',
        'recurring_generated',
        'workflow',
        'portal_message',
        'second_device'
    ));
