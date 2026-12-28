-- Migration 949: a recorded asset is split into the whole and a significant part of it, and a life revised part way spreads what is left
-- (ledger POST-B-214 and POST-A-953).
--
-- WHAT WAS MISSING
--  * A significant part of an asset could be recorded as its component (825) only when it was entered on its own. An asset already recorded as one,
--    from one bill, could not be split after the fact.
--  * A straight-line asset whose life was revised part way was charged its whole cost over the new life. AS 10 paras 52, 53 and 63 with AS 5 para 24
--    spread what is LEFT over the life that is LEFT.
--
-- WHAT THIS DOES
--  * `fixed_assets.estimate_from` and `estimate_accumulated_paise`: the first month a revised estimate charges, and what had accumulated when it
--    began. Both or neither. NULL on every row there is: an estimate revised before this keeps the figure it has been charged on.
--  * `fixed_assets.split_through` and `split_year_opening_paise`, on both rows of a split: the last month charged while they were one, and what had
--    accumulated when that month's year opened, each row's own share. A month charged before a split is one entry for the two together.
--  * `fixed_assets.carved_out`, on the part alone: what it was given at the split. It says the part came out of the asset it is a component of, whose
--    acquisition entry is its own too, so it stays that asset's component.
--  * `split_fixed_asset(...)`: in ONE transaction locks the asset, refuses one that moved since it was read, writes the two rows, and refuses to
--    commit unless every shared figure of the two adds up to what the one held. No journal moves.
--  * `take_back_fixed_asset_split(...)`: puts the two together again while neither has been charged since, and takes the part off the register.
--  * The register's version (635, last restated by 866) also moves when the cost or the estimate does, so a month being posted on the figure from before a split is refused.
-- Both functions are SECURITY INVOKER and the service role's alone: the API asks who is calling. No row is written here.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.fixed_assets
    ADD COLUMN IF NOT EXISTS estimate_from              DATE,
    ADD COLUMN IF NOT EXISTS estimate_accumulated_paise BIGINT,
    ADD COLUMN IF NOT EXISTS split_through              DATE,
    ADD COLUMN IF NOT EXISTS split_year_opening_paise   BIGINT,
    ADD COLUMN IF NOT EXISTS carved_out                 JSONB;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fixed_assets_a_revised_estimate_is_whole') THEN
        ALTER TABLE public.fixed_assets ADD CONSTRAINT fixed_assets_a_revised_estimate_is_whole CHECK (
            (estimate_from IS NULL) = (estimate_accumulated_paise IS NULL)
            AND (estimate_from IS NULL OR (EXTRACT(DAY FROM estimate_from) = 1 AND estimate_accumulated_paise >= 0)));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fixed_assets_a_part_stays_a_component') THEN
        ALTER TABLE public.fixed_assets ADD CONSTRAINT fixed_assets_a_part_stays_a_component CHECK (
            carved_out IS NULL OR (component_of IS NOT NULL AND jsonb_typeof(carved_out) = 'object'));
    END IF;
END $$;

COMMENT ON COLUMN public.fixed_assets.estimate_from IS
    'POST-A-953, migration 949. The first day of the first month a revised life, rate, method or salvage charges; NULL on the estimate it was bought with.';
COMMENT ON COLUMN public.fixed_assets.estimate_accumulated_paise IS
    'POST-A-953, migration 949. What had accumulated when the revised estimate began; what is left is spread over the life that was left then.';
COMMENT ON COLUMN public.fixed_assets.split_through IS
    'POST-B-214, migration 949. The last month charged before the asset was split into parts, on the whole and on the part; NULL where none was.';
COMMENT ON COLUMN public.fixed_assets.split_year_opening_paise IS
    'POST-B-214, migration 949. This row''s share of what had accumulated when the financial year of split_through opened.';
COMMENT ON COLUMN public.fixed_assets.carved_out IS
    'POST-B-214, migration 949. On a part split out of the asset it is a component of: what it was given. Written by split_fixed_asset alone.';

CREATE OR REPLACE FUNCTION public.fixed_assets_bump_register_version() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_temp AS $fn$
BEGIN
    IF (NEW.accumulated_depreciation_paise, NEW.depreciation_posted_through, NEW.depreciation_reversal_month,
        NEW.is_disposed, NEW.accumulated_account_id, NEW.deleted_at, NEW.extra_shift_class, NEW.shift_days_changed_at,
        NEW.purchase_cost_paise, NEW.estimate_from)
       IS DISTINCT FROM
       (OLD.accumulated_depreciation_paise, OLD.depreciation_posted_through, OLD.depreciation_reversal_month,
        OLD.is_disposed, OLD.accumulated_account_id, OLD.deleted_at, OLD.extra_shift_class, OLD.shift_days_changed_at,
        OLD.purchase_cost_paise, OLD.estimate_from) THEN
        NEW.register_version := COALESCE(OLD.register_version, 0) + 1;
    ELSE
        NEW.register_version := OLD.register_version;
    END IF;
    RETURN NEW;
END
$fn$;

CREATE OR REPLACE FUNCTION public.split_fixed_asset(
    p_firm_id   uuid,
    p_client_id uuid,
    p_asset_id  uuid,
    p_version   bigint,
    p_whole     jsonb,
    p_part      jsonb
) RETURNS uuid
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    was    public.fixed_assets;
    whole  public.fixed_assets;
    part   public.fixed_assets;
    v_col  text;
    v_was  bigint;
    v_now  bigint;
BEGIN
    SELECT * INTO was FROM public.fixed_assets
     WHERE id = p_asset_id AND firm_id = p_firm_id AND client_id = p_client_id AND deleted_at IS NULL FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Asset not found' USING ERRCODE = 'P0002';
    END IF;
    IF was.register_version IS DISTINCT FROM p_version OR was.depreciation_reversal_month IS NOT NULL THEN
        RAISE EXCEPTION 'This asset changed while it was being split. Nothing was changed: look at it again and split it as it stands now.' USING ERRCODE = '55000';
    END IF;
    IF was.is_disposed OR was.component_of IS NOT NULL THEN
        RAISE EXCEPTION 'Only a whole asset still in use is split into parts.' USING ERRCODE = '23514';
    END IF;

    whole := jsonb_populate_record(was, p_whole);
    -- The part is the asset in everything but what is sent: its purchase, its ledgers, its place, its tax facts, and the entry that put it on the books.
    part  := jsonb_populate_record(was, p_part);
    part.id := gen_random_uuid();
    part.component_of := was.id;
    part.purchase_bill_id := NULL;                  -- a bill is capitalised once, by the whole asset
    part.attachments := '[]'::jsonb;
    part.before_disposal := NULL;
    part.corrections_count := 0;
    part.register_version := 0;
    part.created_at := now();
    part.updated_at := now();
    whole.updated_at := now();

    IF part.purchase_cost_paise <= 0 OR whole.purchase_cost_paise <= 0 THEN
        RAISE EXCEPTION 'Each part of the asset keeps some of its cost.' USING ERRCODE = '23514';
    END IF;
    FOREACH v_col IN ARRAY ARRAY['purchase_cost_paise', 'accumulated_depreciation_paise', 'salvage_value_paise', 'igst_paise', 'cgst_paise', 'sgst_paise',
                                 'depreciation_fy_start_accum_paise', 'opening_year_accumulated_paise', 'current_wdv_paise'] LOOP
        v_was := COALESCE((to_jsonb(was) ->> v_col)::bigint, 0);
        v_now := COALESCE((to_jsonb(whole) ->> v_col)::bigint, 0) + COALESCE((to_jsonb(part) ->> v_col)::bigint, 0);
        IF v_now <> v_was AND NOT (v_col = 'current_wdv_paise' AND was.current_wdv_paise IS NULL) THEN
            RAISE EXCEPTION 'The two parts do not add up to the asset (%: % and not %). Nothing was changed.', v_col, v_now, v_was USING ERRCODE = '23514';
        END IF;
    END LOOP;

    UPDATE public.fixed_assets SET
        purchase_cost_paise = whole.purchase_cost_paise, accumulated_depreciation_paise = whole.accumulated_depreciation_paise,
        current_wdv_paise = whole.current_wdv_paise, salvage_value_paise = whole.salvage_value_paise,
        igst_paise = whole.igst_paise, cgst_paise = whole.cgst_paise, sgst_paise = whole.sgst_paise,
        depreciation_fy_start_accum_paise = whole.depreciation_fy_start_accum_paise,
        opening_year_accumulated_paise = whole.opening_year_accumulated_paise, estimate_accumulated_paise = whole.estimate_accumulated_paise,
        split_through = whole.split_through, split_year_opening_paise = whole.split_year_opening_paise, updated_at = whole.updated_at
     WHERE id = was.id;
    INSERT INTO public.fixed_assets SELECT part.*;
    -- Extra shift days recorded for months still to be charged are the asset's, and so its part's.
    INSERT INTO public.fixed_asset_shift_days
    SELECT (jsonb_populate_record(d, jsonb_build_object('id', gen_random_uuid(), 'asset_id', part.id))).*
      FROM public.fixed_asset_shift_days d
     WHERE d.asset_id = was.id AND (was.depreciation_posted_through IS NULL OR d.month_start > was.depreciation_posted_through);
    RETURN part.id;
END;
$$;

CREATE OR REPLACE FUNCTION public.take_back_fixed_asset_split(
    p_firm_id    uuid,
    p_client_id  uuid,
    p_part_id    uuid,
    p_deleted_by uuid
) RETURNS uuid
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    whole      public.fixed_assets;
    part       public.fixed_assets;
    v_whole_id uuid;
    v_given    date;
    v_accum    bigint;
    v_estimate bigint;
BEGIN
    SELECT component_of INTO v_whole_id FROM public.fixed_assets
     WHERE id = p_part_id AND firm_id = p_firm_id AND client_id = p_client_id AND deleted_at IS NULL;
    IF v_whole_id IS NULL THEN
        RAISE EXCEPTION 'Asset not found' USING ERRCODE = 'P0002';
    END IF;
    -- The whole first and then its part, the order every caller takes them in.
    SELECT * INTO whole FROM public.fixed_assets WHERE id = v_whole_id AND firm_id = p_firm_id AND client_id = p_client_id FOR UPDATE;
    SELECT * INTO part FROM public.fixed_assets WHERE id = p_part_id AND firm_id = p_firm_id AND deleted_at IS NULL FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Asset not found' USING ERRCODE = 'P0002';
    END IF;
    IF part.carved_out IS NULL THEN
        RAISE EXCEPTION '% was recorded on its own, not split out of %. Delete it, or record it as a whole asset.', part.asset_code, whole.asset_code USING ERRCODE = '23514';
    END IF;
    IF part.is_disposed OR whole.is_disposed THEN
        RAISE EXCEPTION '% and % can be put together again only while both are in use. Take back the sale first.', whole.asset_code, part.asset_code USING ERRCODE = '23514';
    END IF;
    IF part.depreciation_reversal_month IS NOT NULL OR whole.depreciation_reversal_month IS NOT NULL THEN
        RAISE EXCEPTION 'A month of depreciation is being reversed on one of the two. Finish that first.' USING ERRCODE = '55000';
    END IF;
    v_given := (part.carved_out ->> 'through')::date;
    IF part.depreciation_posted_through IS DISTINCT FROM v_given OR whole.depreciation_posted_through IS DISTINCT FROM v_given THEN
        RAISE EXCEPTION 'Depreciation has been charged since the asset was split. Take those months back on % and on % first, latest first.',
            whole.asset_code, part.asset_code USING ERRCODE = '23514';
    END IF;
    IF part.accumulated_account_id IS DISTINCT FROM whole.accumulated_account_id THEN
        RAISE EXCEPTION 'The depreciation of % and of % is kept in two ledgers now, so they cannot be put together.', whole.asset_code, part.asset_code USING ERRCODE = '23514';
    END IF;
    IF jsonb_array_length(COALESCE(part.attachments, '[]'::jsonb)) > 0 THEN
        RAISE EXCEPTION 'Papers are kept with %. Take them off it first: a part put back is no longer on the register.', part.asset_code USING ERRCODE = '23514';
    END IF;

    v_accum := COALESCE(whole.accumulated_depreciation_paise, 0) + COALESCE(part.accumulated_depreciation_paise, 0);
    -- An estimate revised before the split was shared like every other figure. One revised on the whole since then began at what had accumulated on it.
    v_estimate := CASE WHEN whole.estimate_from IS NULL THEN NULL
                       WHEN whole.estimate_from IS NOT DISTINCT FROM (part.carved_out ->> 'estimate_from')::date
                       THEN whole.estimate_accumulated_paise + COALESCE((part.carved_out ->> 'estimate_accumulated_paise')::bigint, 0)
                       ELSE v_accum END;
    UPDATE public.fixed_assets SET deleted_at = now(), deleted_by = p_deleted_by, updated_at = now() WHERE id = part.id;
    UPDATE public.fixed_assets SET
        purchase_cost_paise = whole.purchase_cost_paise + part.purchase_cost_paise,
        accumulated_depreciation_paise = v_accum,
        current_wdv_paise = whole.purchase_cost_paise + part.purchase_cost_paise - v_accum,
        salvage_value_paise = COALESCE(whole.salvage_value_paise, 0) + COALESCE((part.carved_out ->> 'salvage_value_paise')::bigint, 0),
        igst_paise = COALESCE(whole.igst_paise, 0) + COALESCE(part.igst_paise, 0),
        cgst_paise = COALESCE(whole.cgst_paise, 0) + COALESCE(part.cgst_paise, 0),
        sgst_paise = COALESCE(whole.sgst_paise, 0) + COALESCE(part.sgst_paise, 0),
        depreciation_fy_start_accum_paise = whole.depreciation_fy_start_accum_paise + COALESCE(part.depreciation_fy_start_accum_paise, 0),
        opening_year_accumulated_paise = whole.opening_year_accumulated_paise + COALESCE(part.opening_year_accumulated_paise, 0),
        estimate_accumulated_paise = v_estimate,
        -- The months before stand under one entry for as long as another part of the asset is out.
        split_through = (SELECT max(o.split_through) FROM public.fixed_assets o WHERE o.component_of = whole.id AND o.carved_out IS NOT NULL AND o.deleted_at IS NULL),
        split_year_opening_paise = CASE WHEN EXISTS (SELECT 1 FROM public.fixed_assets o WHERE o.component_of = whole.id AND o.carved_out IS NOT NULL AND o.deleted_at IS NULL
                                                                                           AND o.split_through IS NOT DISTINCT FROM whole.split_through)
                                        THEN whole.split_year_opening_paise + COALESCE(part.split_year_opening_paise, 0) END,
        updated_at = now()
     WHERE id = whole.id;
    RETURN whole.id;
END;
$$;

COMMENT ON FUNCTION public.split_fixed_asset(uuid, uuid, uuid, bigint, jsonb, jsonb) IS
    'POST-B-214, migration 949. Writes the whole and the part a recorded asset is split into, in one transaction, and refuses two that do not add up to it.';
COMMENT ON FUNCTION public.take_back_fixed_asset_split(uuid, uuid, uuid, uuid) IS
    'POST-B-214, migration 949. Puts a part split out of an asset back into it while neither has been charged since.';

REVOKE ALL ON FUNCTION public.split_fixed_asset(uuid, uuid, uuid, bigint, jsonb, jsonb) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.take_back_fixed_asset_split(uuid, uuid, uuid, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.split_fixed_asset(uuid, uuid, uuid, bigint, jsonb, jsonb) TO service_role;
GRANT EXECUTE ON FUNCTION public.take_back_fixed_asset_split(uuid, uuid, uuid, uuid) TO service_role;

DO $$
BEGIN
    IF (SELECT count(*) FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'fixed_assets'
         AND column_name IN ('estimate_from', 'estimate_accumulated_paise', 'split_through', 'split_year_opening_paise', 'carved_out')) <> 5 THEN
        RAISE EXCEPTION '949: a column was not added to fixed_assets';
    END IF;
    IF has_function_privilege('authenticated', 'public.split_fixed_asset(uuid, uuid, uuid, bigint, jsonb, jsonb)', 'EXECUTE')
       OR has_function_privilege('authenticated', 'public.take_back_fixed_asset_split(uuid, uuid, uuid, uuid)', 'EXECUTE') THEN
        RAISE EXCEPTION '949: a signed-in session can still split an asset';
    END IF;
END $$;

COMMIT;
