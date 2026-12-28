-- 962: a firm may choose which coming deadlines its clients are reminded of, and how long before (POST-B-322, the deadline half).
--
-- THE OWNER'S DECISION (9-12-2026, IST): automatic mail to a client goes only once a firm sets its own rule ("which document requests or deadlines, how often, in its
-- own words") and switches it on, and one switch stops it all. Migration 835 holds the rule for documents and that switch, `automatic_on`. This adds the deadlines to
-- the same row, under the same switch:
--
--   * `deadline_kinds`: the kinds of obligation, by the calendar's own keys. EMPTY for every firm, so nobody is reminded of a deadline until a firm chooses one, and
--     a firm whose switch is already on for documents sends nothing new.
--   * `deadline_days_before`: up to three days before the due date, each from 1 to 30. Each is one reminder.
--   * `deadline_message`: the firm's own words, which open the mail; what is due and when is always added after them.
--
-- Nothing is stored for a reminder sent but its row in `practice_email_log` (event `deadline_reminder`). The table stays the API's alone (835).
--
-- Idempotent. Reversible: the rollback drops the three columns.

ALTER TABLE public.client_reminder_settings
    ADD COLUMN IF NOT EXISTS deadline_kinds text[] NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS deadline_days_before integer[] NOT NULL DEFAULT '{7,1}',
    ADD COLUMN IF NOT EXISTS deadline_message text NULL;

ALTER TABLE public.client_reminder_settings DROP CONSTRAINT IF EXISTS client_reminder_settings_days_before_check;
ALTER TABLE public.client_reminder_settings ADD CONSTRAINT client_reminder_settings_days_before_check
    CHECK (cardinality(deadline_days_before) BETWEEN 1 AND 3 AND 1 <= ALL (deadline_days_before) AND 30 >= ALL (deadline_days_before)
           AND array_position(deadline_days_before, NULL) IS NULL);
ALTER TABLE public.client_reminder_settings DROP CONSTRAINT IF EXISTS client_reminder_settings_deadline_message_check;
ALTER TABLE public.client_reminder_settings ADD CONSTRAINT client_reminder_settings_deadline_message_check
    CHECK (deadline_message IS NULL OR length(deadline_message) BETWEEN 1 AND 1000);

COMMENT ON COLUMN public.client_reminder_settings.deadline_kinds IS
    'The kinds of obligation a client is reminded of before they fall due (compliance_records.obligation_type). Empty: none (POST-B-322, migration 962).';
COMMENT ON COLUMN public.client_reminder_settings.deadline_days_before IS 'How many days before the due date each reminder goes; up to three, each 1 to 30.';
COMMENT ON COLUMN public.client_reminder_settings.deadline_message IS 'The firm''s own words that open the mail. What is due, and when, always follows them.';
COMMENT ON TABLE public.client_reminder_settings IS
    'A firm''s rule for automatic reminders to its clients about open document requests and coming deadlines (POST-B-322). OFF until automatic_on is set; written by the API only.';
