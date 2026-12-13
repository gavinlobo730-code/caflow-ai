-- Rollback of 835: a firm's rule for automatic reminders to clients. With the table gone no firm has the rule switched on, so
-- nothing is mailed automatically; the log rows already written in practice_email_log stay.
BEGIN;
DROP TABLE IF EXISTS public.client_reminder_settings;
COMMIT;
