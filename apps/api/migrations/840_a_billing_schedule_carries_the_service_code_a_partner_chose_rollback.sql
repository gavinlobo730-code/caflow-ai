-- Rollback of 840. Refuses while any schedule carries a code a Partner chose, because dropping the column would put every such
-- schedule back to billing nothing until a code is chosen again, and lose the choice.
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM public.billing_schedules WHERE sac_code IS NOT NULL) THEN
    RAISE EXCEPTION 'billing_schedules.sac_code holds codes Partners chose; not rolled back';
  END IF;
END $$;

ALTER TABLE public.billing_schedules DROP CONSTRAINT IF EXISTS billing_schedules_sac_code_check;
ALTER TABLE public.billing_schedules DROP COLUMN IF EXISTS sac_code;
