-- Migration 880: a recurring task keeps the day it started on, and a billing engagement and a billing schedule name the signed letter they came from
-- (ledger POST-B-334, POST-B-332).
--
-- WHY
--   A recurring task was stepped from its last due date, so one on the 31st became one on the 28th in February and stayed there for ever. The rule
--   the recurring invoices and journals already use measures every occurrence from the day the series started on; a recurring task had nowhere to
--   keep that day. Its frequency was also any text, and a word the engine did not know was treated as "every day".
--   A billing engagement made from a signed letter named the letter only inside a sentence in its notes, and a billing schedule, which is what
--   bills the fee now, named it nowhere, so nothing could say that a fee had come to differ from what the client signed.
--
-- WHAT THIS DOES
--   `task_recurring_configs.anchor_date`, filled from the next due date on what exists, and a check on the frequency (NOT VALID, so a row that
--   holds another word is reported by the VALIDATE below and does not stop the deploy).
--   `engagement_letter_id` on `fee_engagements` and `billing_schedules`: a link only. No fee is changed, now or later, by either.
--   An engagement whose notes say "Auto-created from signed engagement <number>" is linked to that letter where the letter is of the same firm and
--   the same client (a letter's number is unique in its firm). Nothing else is guessed.
--   A trigger on each table refuses a letter of another firm or client, whichever door writes the row.
--
-- SECURITY
--   No grant changes. The check function runs as its owner, because the caller's own sign-in may not see the letter it is refusing; only the
--   trigger machinery runs it.
--
-- ROLLBACK: 880_a_recurring_task_keeps_its_day_and_a_billing_engagement_names_its_signed_letter_rollback.sql, which says what is lost.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

-- 1. The day a recurring task started on.
ALTER TABLE public.task_recurring_configs
  ADD COLUMN IF NOT EXISTS anchor_date DATE;
UPDATE public.task_recurring_configs SET anchor_date = next_due_date WHERE anchor_date IS NULL;
COMMENT ON COLUMN public.task_recurring_configs.anchor_date IS
  'The day the series is measured from: every due date is this day plus a whole number of periods, so the 31st is the last day of a short month and the 31st again after it. Set with next_due_date whenever a person states one. Migration 880.';

ALTER TABLE public.task_recurring_configs DROP CONSTRAINT IF EXISTS task_recurring_configs_frequency_is_known;
ALTER TABLE public.task_recurring_configs
  ADD CONSTRAINT task_recurring_configs_frequency_is_known
  CHECK (frequency IN ('daily', 'weekly', 'monthly', 'quarterly', 'annual')) NOT VALID;
DO $$
DECLARE
    v_other int;
BEGIN
    SELECT count(*) INTO v_other FROM public.task_recurring_configs
     WHERE frequency NOT IN ('daily', 'weekly', 'monthly', 'quarterly', 'annual');
    IF v_other = 0 THEN
        ALTER TABLE public.task_recurring_configs VALIDATE CONSTRAINT task_recurring_configs_frequency_is_known;
    ELSE
        RAISE WARNING 'migration 880: % recurring task(s) hold a frequency the engine does not know; the check binds new rows only.', v_other;
    END IF;
END $$;

-- 2. The signed letter a fee came from.
ALTER TABLE public.fee_engagements
  ADD COLUMN IF NOT EXISTS engagement_letter_id UUID REFERENCES public.engagements(id) ON DELETE SET NULL;
ALTER TABLE public.billing_schedules
  ADD COLUMN IF NOT EXISTS engagement_letter_id UUID REFERENCES public.engagements(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS idx_fee_engagements_engagement_letter
    ON public.fee_engagements (engagement_letter_id) WHERE engagement_letter_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_billing_schedules_engagement_letter
    ON public.billing_schedules (engagement_letter_id) WHERE engagement_letter_id IS NOT NULL;
COMMENT ON COLUMN public.fee_engagements.engagement_letter_id IS
  'The signed engagement letter this billing engagement was made from. A link: the fee is never changed from it, and a difference is shown. Migration 880.';
COMMENT ON COLUMN public.billing_schedules.engagement_letter_id IS
  'The signed engagement letter that agreed this fee, as a Partner chose it. A link: the fee is never changed from it, and a difference is shown. Migration 880.';

-- 3. The letter is one of the row's own firm and client.
CREATE OR REPLACE FUNCTION public.assert_row_names_an_engagement_letter_of_its_client()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path TO 'pg_catalog', 'public'
AS $$
DECLARE
    v_firm uuid;
    v_client uuid;
BEGIN
    IF NEW.engagement_letter_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT e.firm_id, e.client_id INTO v_firm, v_client FROM public.engagements e WHERE e.id = NEW.engagement_letter_id;
    IF NOT FOUND THEN
        RETURN NEW;                       -- no such letter: the foreign key refuses it, in its own words
    END IF;
    IF v_firm IS DISTINCT FROM NEW.firm_id OR v_client IS DISTINCT FROM NEW.client_id THEN
        RAISE EXCEPTION 'That engagement letter belongs to another client or firm, so it cannot be tied to this record (%).', TG_TABLE_NAME;
    END IF;
    RETURN NEW;
END $$;
COMMENT ON FUNCTION public.assert_row_names_an_engagement_letter_of_its_client() IS
  'POST-B-332. Row-level check: the engagement letter a billing engagement or a billing schedule names belongs to the row''s own firm and client. A letter that does not exist is left to the foreign key. Migration 880.';
REVOKE ALL ON FUNCTION public.assert_row_names_an_engagement_letter_of_its_client() FROM PUBLIC;
REVOKE ALL ON FUNCTION public.assert_row_names_an_engagement_letter_of_its_client() FROM anon;
REVOKE ALL ON FUNCTION public.assert_row_names_an_engagement_letter_of_its_client() FROM authenticated;

DROP TRIGGER IF EXISTS row_names_its_clients_engagement_letter ON public.fee_engagements;
CREATE TRIGGER row_names_its_clients_engagement_letter
  BEFORE INSERT OR UPDATE OF engagement_letter_id, client_id, firm_id ON public.fee_engagements
  FOR EACH ROW EXECUTE FUNCTION public.assert_row_names_an_engagement_letter_of_its_client();
DROP TRIGGER IF EXISTS row_names_its_clients_engagement_letter ON public.billing_schedules;
CREATE TRIGGER row_names_its_clients_engagement_letter
  BEFORE INSERT OR UPDATE OF engagement_letter_id, client_id, firm_id ON public.billing_schedules
  FOR EACH ROW EXECUTE FUNCTION public.assert_row_names_an_engagement_letter_of_its_client();

-- 4. The engagements a conversion made before this, from the number it wrote in their notes.
UPDATE public.fee_engagements f
   SET engagement_letter_id = e.id
  FROM public.engagements e
 WHERE f.engagement_letter_id IS NULL
   AND e.firm_id = f.firm_id
   AND e.client_id = f.client_id
   AND e.status = 'Signed'
   AND e.engagement_number = substring(f.notes FROM '^Auto-created from signed engagement (\S+)');

COMMIT;
