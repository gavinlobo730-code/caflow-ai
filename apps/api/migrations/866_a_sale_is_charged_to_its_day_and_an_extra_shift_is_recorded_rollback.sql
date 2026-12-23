-- Rollback of 866. The recorded shift days, each asset's class and the choice made at a disposal are lost with their columns. Depreciation
-- already posted with an extra shift, or for the days before a sale, stays in the ledger and the register. The version trigger is 635's again.

BEGIN;

DROP FUNCTION IF EXISTS public.record_fixed_asset_shift_days(uuid, uuid, uuid, date, integer, integer, uuid);
DROP TABLE IF EXISTS public.fixed_asset_shift_days;

CREATE OR REPLACE FUNCTION public.fixed_assets_bump_register_version() RETURNS trigger
LANGUAGE plpgsql AS $fn$
BEGIN
    IF (NEW.accumulated_depreciation_paise, NEW.depreciation_posted_through, NEW.depreciation_reversal_month,
        NEW.is_disposed, NEW.accumulated_account_id, NEW.deleted_at)
       IS DISTINCT FROM
       (OLD.accumulated_depreciation_paise, OLD.depreciation_posted_through, OLD.depreciation_reversal_month,
        OLD.is_disposed, OLD.accumulated_account_id, OLD.deleted_at) THEN
        NEW.register_version := COALESCE(OLD.register_version, 0) + 1;
    ELSE
        NEW.register_version := OLD.register_version;
    END IF;
    RETURN NEW;
END
$fn$;

ALTER TABLE public.fixed_assets DROP CONSTRAINT IF EXISTS fixed_assets_disposal_day_belongs_to_a_disposal;
ALTER TABLE public.fixed_assets DROP CONSTRAINT IF EXISTS fixed_assets_extra_shift_class_is_a_key;
ALTER TABLE public.fixed_assets
  DROP COLUMN IF EXISTS disposal_day_counted,
  DROP COLUMN IF EXISTS extra_shift_class,
  DROP COLUMN IF EXISTS shift_days_changed_at;

COMMIT;
