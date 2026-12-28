-- Rollback of 962: no firm has chosen a deadline any more, so none is reminded of. The rule on documents and the log of what was sent stay.
ALTER TABLE public.client_reminder_settings
    DROP CONSTRAINT IF EXISTS client_reminder_settings_days_before_check,
    DROP CONSTRAINT IF EXISTS client_reminder_settings_deadline_message_check,
    DROP COLUMN IF EXISTS deadline_kinds,
    DROP COLUMN IF EXISTS deadline_days_before,
    DROP COLUMN IF EXISTS deadline_message;
