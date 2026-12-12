-- Rollback of 825: the component link goes, and every asset is a whole asset again (each keeps its own cost, life and depreciation).
BEGIN;
DROP TRIGGER IF EXISTS fixed_asset_component_shape ON public.fixed_assets;
DROP FUNCTION IF EXISTS public.fixed_asset_component_shape();
DROP INDEX IF EXISTS public.fixed_assets_component_of_idx;
ALTER TABLE public.fixed_assets DROP CONSTRAINT IF EXISTS fixed_assets_not_a_component_of_itself;
ALTER TABLE public.fixed_assets DROP COLUMN IF EXISTS component_of;
COMMIT;
