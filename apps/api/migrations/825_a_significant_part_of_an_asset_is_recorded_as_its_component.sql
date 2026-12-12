-- 825: A SIGNIFICANT PART OF AN ASSET IS RECORDED AS ITS COMPONENT (POST-B-214).
--
-- Schedule II to the Companies Act 2013, paragraph 4(a) (mandatory for financial years from 1 April 2015 under 4(b)): the useful life in
-- Part C is for the whole asset, and where the cost of a part is significant to the asset's total cost and its useful life differs from the
-- rest, that part's useful life is determined separately. Which part is significant is a judgement about a specific asset, so the CA
-- records it; nothing here infers one.
--
-- THE SHAPE. A component is an ordinary row of `fixed_assets` with its own cost, its own useful life and its own depreciation, which is
-- what "determined separately" asks, and `component_of` names the asset it is a part of. The parent row carries the rest of the asset.
-- Nothing in the depreciation engine changes: each row is depreciated on its own life already.
--
-- THE RULES, held here so no door can break them:
--   * a component is a part of an asset of the SAME firm and the SAME client;
--   * one level only: a component has no components, and an asset with components is not itself a component;
--   * an asset is not a component of itself.
-- A soft-deleted or disposed parent is refused by the API's doors (a link to it is not created); the database holds the shape.

BEGIN;

ALTER TABLE public.fixed_assets
    ADD COLUMN IF NOT EXISTS component_of UUID REFERENCES public.fixed_assets(id) ON DELETE RESTRICT;

COMMENT ON COLUMN public.fixed_assets.component_of IS
    'The asset this row is a significant part of (Schedule II para 4(a), POST-B-214), depreciated over its own useful life; NULL for a whole asset.';

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fixed_assets_not_a_component_of_itself') THEN
        ALTER TABLE public.fixed_assets
            ADD CONSTRAINT fixed_assets_not_a_component_of_itself CHECK (component_of IS NULL OR component_of <> id);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS fixed_assets_component_of_idx ON public.fixed_assets (component_of) WHERE component_of IS NOT NULL;

CREATE OR REPLACE FUNCTION public.fixed_asset_component_shape()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    parent record;
BEGIN
    -- An asset that has components may not become a component (one level), whichever of its columns the update touches.
    IF NEW.component_of IS NOT NULL THEN
        SELECT id, firm_id, client_id, component_of INTO parent FROM public.fixed_assets WHERE id = NEW.component_of;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'The asset this is recorded as a component of does not exist.' USING ERRCODE = '23503';
        END IF;
        IF parent.firm_id <> NEW.firm_id OR parent.client_id <> NEW.client_id THEN
            RAISE EXCEPTION 'A component is a part of an asset of the same client.' USING ERRCODE = '23514';
        END IF;
        IF parent.component_of IS NOT NULL THEN
            RAISE EXCEPTION 'That asset is itself a component; a component is recorded against the whole asset.' USING ERRCODE = '23514';
        END IF;
        IF EXISTS (SELECT 1 FROM public.fixed_assets c WHERE c.component_of = NEW.id) THEN
            RAISE EXCEPTION 'This asset has components of its own, so it cannot be recorded as a component.' USING ERRCODE = '23514';
        END IF;
    END IF;
    -- A parent that moves to another client would leave its components behind.
    IF TG_OP = 'UPDATE' AND (NEW.client_id <> OLD.client_id OR NEW.firm_id <> OLD.firm_id)
       AND EXISTS (SELECT 1 FROM public.fixed_assets c WHERE c.component_of = NEW.id) THEN
        RAISE EXCEPTION 'This asset has components, which belong to the same client.' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS fixed_asset_component_shape ON public.fixed_assets;
CREATE TRIGGER fixed_asset_component_shape
    BEFORE INSERT OR UPDATE OF component_of, client_id, firm_id ON public.fixed_assets
    FOR EACH ROW EXECUTE FUNCTION public.fixed_asset_component_shape();

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns
                   WHERE table_schema = 'public' AND table_name = 'fixed_assets' AND column_name = 'component_of') THEN
        RAISE EXCEPTION '825: fixed_assets.component_of was not added';
    END IF;
END $$;

COMMIT;
