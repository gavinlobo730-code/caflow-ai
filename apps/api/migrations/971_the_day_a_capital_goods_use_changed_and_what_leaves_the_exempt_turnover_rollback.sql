-- Rollback of 971. The recorded changes of use and exclusions go with their tables; fixed_assets.rule_43_use keeps what it says now.

BEGIN;

DROP FUNCTION IF EXISTS public.withdraw_fixed_asset_gst_use(uuid, uuid, uuid, uuid);
DROP FUNCTION IF EXISTS public.record_fixed_asset_gst_use(uuid, uuid, uuid, date, text, text, boolean, text, uuid);
DROP TABLE IF EXISTS public.gst_exempt_turnover_exclusions;
DROP TABLE IF EXISTS public.fixed_asset_gst_uses;

COMMIT;
