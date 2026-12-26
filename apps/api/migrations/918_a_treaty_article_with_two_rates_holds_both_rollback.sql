-- Rollback of migration 918. A reading with two rates keeps its first; the tax already deducted stays as it was booked.
BEGIN;
ALTER TABLE public.vendors DROP CONSTRAINT IF EXISTS vendors_treaty_rate_condition_is_words;
ALTER TABLE public.vendors DROP COLUMN IF EXISTS treaty_rate_condition;
ALTER TABLE public.dtaa_treaty_rates DROP CONSTRAINT IF EXISTS dtaa_treaty_rates_two_rates_are_told_apart;
ALTER TABLE public.dtaa_treaty_rates DROP COLUMN IF EXISTS rate_condition, DROP COLUMN IF EXISTS second_rate_bps,
  DROP COLUMN IF EXISTS second_rate_condition;
COMMIT;
