-- Rollback of migration 880.
--
-- WHAT IS LOST: which signed letter a billing engagement or a billing schedule was linked to (an engagement made by a conversion still names the
-- letter's number in its notes; a schedule's link is gone), and the day each recurring task is measured from (its next due date stays, so a task
-- on the 31st slides to the 28th again after a February).

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

DROP TRIGGER IF EXISTS row_names_its_clients_engagement_letter ON public.billing_schedules;
DROP TRIGGER IF EXISTS row_names_its_clients_engagement_letter ON public.fee_engagements;
DROP FUNCTION IF EXISTS public.assert_row_names_an_engagement_letter_of_its_client();
DROP INDEX IF EXISTS public.idx_billing_schedules_engagement_letter;
DROP INDEX IF EXISTS public.idx_fee_engagements_engagement_letter;
ALTER TABLE public.billing_schedules DROP COLUMN IF EXISTS engagement_letter_id;
ALTER TABLE public.fee_engagements DROP COLUMN IF EXISTS engagement_letter_id;
ALTER TABLE public.task_recurring_configs DROP CONSTRAINT IF EXISTS task_recurring_configs_frequency_is_known;
ALTER TABLE public.task_recurring_configs DROP COLUMN IF EXISTS anchor_date;

COMMIT;
