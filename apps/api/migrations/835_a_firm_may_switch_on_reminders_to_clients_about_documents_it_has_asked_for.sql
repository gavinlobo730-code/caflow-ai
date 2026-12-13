-- 835: a firm may switch on automatic reminders to its clients about documents it has asked for (POST-B-322, slice 1).
--
-- THE OWNER'S DECISION (9-12-2026, IST): reminders to clients go by email both ways. By hand, a CA sends one with one click, as
-- now. Automatically, only once a firm sets its own rule (how often, in its own words) and switches it on: until a firm does,
-- nothing goes to a client by itself. Every automatic mail goes in the firm's name through the practice mail door
-- (`practice_mail_service.deliver`, which asks the deployment's mail switch first), each one is listed in a log the firm can
-- read, and one switch stops them all.
--
-- WHAT THIS HOLDS: one row per firm with that rule. `automatic_on` is the one switch and is false until somebody sets it true;
-- a firm with no row has the rule's defaults and is OFF. `chase_every_days` is how long an open request waits before the first
-- reminder and between reminders; `chase_at_most` is how many reminders one request may get; `message` is the firm's own words,
-- which open the mail (the request's name, its due date and the portal link are always added by the server, so the firm's words
-- cannot leave a client without what was asked for). The log is `practice_email_log` (migration 450), event
-- `document_request_chase`; nothing new is stored for it.
--
-- The table is the API's alone: row security on, no policy, no grant to the signed-in role. `guard_member_firm` holds
-- `updated_by` to a member of the row's own firm.

BEGIN;

CREATE TABLE IF NOT EXISTS public.client_reminder_settings (
    firm_id           uuid PRIMARY KEY REFERENCES public.firms(id) ON DELETE CASCADE,
    automatic_on      boolean NOT NULL DEFAULT false,
    chase_every_days  integer NOT NULL DEFAULT 7,
    chase_at_most     integer NOT NULL DEFAULT 3,
    message           text,
    updated_by        uuid REFERENCES public.users(id),
    updated_at        timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT client_reminder_settings_every_check CHECK (chase_every_days BETWEEN 1 AND 60),
    CONSTRAINT client_reminder_settings_at_most_check CHECK (chase_at_most BETWEEN 1 AND 10),
    CONSTRAINT client_reminder_settings_message_check CHECK (message IS NULL OR length(message) BETWEEN 1 AND 1000)
);

COMMENT ON TABLE public.client_reminder_settings IS
    'A firm''s rule for automatic reminders to its clients about open document requests (POST-B-322). OFF until automatic_on is set; written by the API only.';

SELECT public.guard_member_firm('public.client_reminder_settings');

ALTER TABLE public.client_reminder_settings ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.client_reminder_settings FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.client_reminder_settings TO service_role;

DO $$
BEGIN
    IF has_table_privilege('authenticated', 'public.client_reminder_settings', 'SELECT') THEN
        RAISE EXCEPTION 'migration 835: the signed-in role can still read client_reminder_settings';
    END IF;
END $$;

COMMIT;
