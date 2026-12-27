-- Rollback of migration 949. A part split out of an asset stays on the register as its component; what told it apart from one recorded on its own goes,
-- and a life revised part way is charged as it was before.

BEGIN;

DROP FUNCTION IF EXISTS public.take_back_fixed_asset_split(uuid, uuid, uuid, uuid);
DROP FUNCTION IF EXISTS public.split_fixed_asset(uuid, uuid, uuid, bigint, jsonb, jsonb);

CREATE OR REPLACE FUNCTION public.fixed_assets_bump_register_version() RETURNS trigger
LANGUAGE plpgsql AS $fn$
BEGIN
    IF (NEW.accumulated_depreciation_paise, NEW.depreciation_posted_through, NEW.depreciation_reversal_month,
        NEW.is_disposed, NEW.accumulated_account_id, NEW.deleted_at, NEW.extra_shift_class, NEW.shift_days_changed_at)
       IS DISTINCT FROM
       (OLD.accumulated_depreciation_paise, OLD.depreciation_posted_through, OLD.depreciation_reversal_month,
        OLD.is_disposed, OLD.accumulated_account_id, OLD.deleted_at, OLD.extra_shift_class, OLD.shift_days_changed_at) THEN
        NEW.register_version := COALESCE(OLD.register_version, 0) + 1;
    ELSE
        NEW.register_version := OLD.register_version;
    END IF;
    RETURN NEW;
END
$fn$;

ALTER TABLE public.fixed_assets DROP CONSTRAINT IF EXISTS fixed_assets_a_revised_estimate_is_whole;
ALTER TABLE public.fixed_assets DROP CONSTRAINT IF EXISTS fixed_assets_a_part_stays_a_component;
ALTER TABLE public.fixed_assets
    DROP COLUMN IF EXISTS estimate_from, DROP COLUMN IF EXISTS estimate_accumulated_paise, DROP COLUMN IF EXISTS split_through,
    DROP COLUMN IF EXISTS split_year_opening_paise, DROP COLUMN IF EXISTS carved_out;

COMMIT;
