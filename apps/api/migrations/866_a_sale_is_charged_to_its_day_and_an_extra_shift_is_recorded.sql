-- Migration 866: the month of a sale is charged up to the sale, and an asset's extra shift days are recorded (POST-A-113, POST-A-597).
--
-- WHY. Companies Act 2013, Schedule II Part C. Note 2: depreciation of an asset sold is pro rata "up to the date" of the sale. The days of the
-- month before a sale were never charged. The words do not settle whether the day of the sale is one of them, so the CA chooses where it
-- matters, and the choice is kept with the disposal. Note 6: an asset worked on double shift bears 50% more depreciation for that period and on
-- triple shift 100% more, except a class marked NESD. Nothing recorded which class an asset is, or the days.
--
-- WHAT THIS DOES
--  * `fixed_assets.disposal_day_counted`: whether the day of the sale was charged. NULL where nobody had to choose, and on every asset sold
--    before this.
--  * `fixed_assets.extra_shift_class`: which of Part C's classes that are NOT marked NESD the asset is, as the API lists them. NULL: nobody has
--    said, and no extra shift depreciation is charged.
--  * `fixed_assets.shift_days_changed_at`: moves whenever the days below change, so a depreciation post that read the days before them misses
--    its compare-and-set (migration 635) instead of charging the month without them.
--  * `fixed_asset_shift_days`: one row per asset per month, the days on double and on triple shift. Read and written by the
--    API's privileged client alone, the shape of migrations 852 and 853.
--  * `record_fixed_asset_shift_days(...)`: the one way the days are written. In ONE transaction it locks the asset and refuses what cannot be
--    recorded: an asset that is not this client's, is deleted or is sold, one with no class, a month already charged, before the purchase or not
--    begun, and more days than the asset was held or have passed. Nil days take the row away.
--  * The version trigger of 635 also counts a change of the class or of the days. Its body is 635's with those two columns added.
-- Nothing is backfilled. Rollback file beside it.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.fixed_assets
  ADD COLUMN IF NOT EXISTS disposal_day_counted  BOOLEAN,
  ADD COLUMN IF NOT EXISTS extra_shift_class     TEXT,
  ADD COLUMN IF NOT EXISTS shift_days_changed_at TIMESTAMPTZ;

ALTER TABLE public.fixed_assets DROP CONSTRAINT IF EXISTS fixed_assets_disposal_day_belongs_to_a_disposal;
ALTER TABLE public.fixed_assets ADD CONSTRAINT fixed_assets_disposal_day_belongs_to_a_disposal
  CHECK (disposal_day_counted IS NULL OR is_disposed);
ALTER TABLE public.fixed_assets DROP CONSTRAINT IF EXISTS fixed_assets_extra_shift_class_is_a_key;
ALTER TABLE public.fixed_assets ADD CONSTRAINT fixed_assets_extra_shift_class_is_a_key
  CHECK (extra_shift_class IS NULL OR extra_shift_class ~ '^[a-z_]{3,40}$');

COMMENT ON COLUMN public.fixed_assets.disposal_day_counted IS
  'POST-A-113, migration 866. Whether the day of the disposal was charged depreciation (Schedule II Part C Note 2, "up to the date"), as the CA '
  'chose. NULL where the choice changed nothing, and on a disposal before this migration.';
COMMENT ON COLUMN public.fixed_assets.extra_shift_class IS
  'POST-A-597, migration 866. Which class of Schedule II Part C that is not marked NESD the asset is (domain/fixed_assets/extra_shift). NULL: '
  'not said, so no extra shift depreciation is charged.';
COMMENT ON COLUMN public.fixed_assets.shift_days_changed_at IS
  'POST-A-597, migration 866. When fixed_asset_shift_days last changed for this asset; part of what register_version counts.';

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

CREATE TABLE IF NOT EXISTS public.fixed_asset_shift_days (
  id           UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id      UUID        NOT NULL REFERENCES public.firms(id)        ON DELETE CASCADE,
  client_id    UUID        NOT NULL REFERENCES public.clients(id)      ON DELETE CASCADE,
  asset_id     UUID        NOT NULL REFERENCES public.fixed_assets(id) ON DELETE CASCADE,
  month_start  DATE        NOT NULL,
  double_days  SMALLINT    NOT NULL DEFAULT 0,
  triple_days  SMALLINT    NOT NULL DEFAULT 0,
  created_by   UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT fixed_asset_shift_days_one_row_a_month UNIQUE (asset_id, month_start),
  CONSTRAINT fixed_asset_shift_days_a_month CHECK (EXTRACT(DAY FROM month_start) = 1),
  CONSTRAINT fixed_asset_shift_days_within_the_month
    CHECK (double_days >= 0 AND triple_days >= 0 AND double_days + triple_days BETWEEN 1 AND 31)
);

COMMENT ON TABLE public.fixed_asset_shift_days IS
  'POST-A-597, migration 866. The days of a month an asset worked on double and on triple shift (Schedule II Part C Note 6). Written only by '
  'record_fixed_asset_shift_days, and read and written by the API''s privileged client alone.';

CREATE INDEX IF NOT EXISTS idx_fixed_asset_shift_days_client ON public.fixed_asset_shift_days (firm_id, client_id, month_start);

ALTER TABLE public.fixed_asset_shift_days ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "fixed_asset_shift_days_firm_isolation" ON public.fixed_asset_shift_days;
CREATE POLICY "fixed_asset_shift_days_firm_isolation" ON public.fixed_asset_shift_days
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "fixed_asset_shift_days_assignment_scope" ON public.fixed_asset_shift_days;
CREATE POLICY "fixed_asset_shift_days_assignment_scope" ON public.fixed_asset_shift_days
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "fixed_asset_shift_days_internal_partner_only" ON public.fixed_asset_shift_days;
CREATE POLICY "fixed_asset_shift_days_internal_partner_only" ON public.fixed_asset_shift_days
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

-- A member made read-only on a client writes nothing in it (797), as on every table that asks the assignment scope.
DROP POLICY IF EXISTS "fixed_asset_shift_days_ro_insert" ON public.fixed_asset_shift_days;
CREATE POLICY "fixed_asset_shift_days_ro_insert" ON public.fixed_asset_shift_days
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "fixed_asset_shift_days_ro_update" ON public.fixed_asset_shift_days;
CREATE POLICY "fixed_asset_shift_days_ro_update" ON public.fixed_asset_shift_days
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "fixed_asset_shift_days_ro_delete" ON public.fixed_asset_shift_days;
CREATE POLICY "fixed_asset_shift_days_ro_delete" ON public.fixed_asset_shift_days
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

-- No signed-in session holds any privilege on it: the API reads and writes it with its privileged client, naming the firm. The
-- policies stay as the second lock.
REVOKE ALL ON public.fixed_asset_shift_days FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.fixed_asset_shift_days TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.fixed_asset_shift_days');
    PERFORM public.guard_member_firm('public.fixed_asset_shift_days');
END $$;

CREATE OR REPLACE FUNCTION public.record_fixed_asset_shift_days(
    p_firm_id      uuid,
    p_client_id    uuid,
    p_asset_id     uuid,
    p_month_start  date,
    p_double_days  integer,
    p_triple_days  integer,
    p_created_by   uuid
) RETURNS boolean
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_asset   public.fixed_assets;
    v_today   date := (now() AT TIME ZONE 'Asia/Kolkata')::date;
    v_last    date;
    v_first   date;
    v_words   text := to_char(p_month_start, 'FMMonth YYYY');
    v_double  integer := coalesce(p_double_days, 0);
    v_triple  integer := coalesce(p_triple_days, 0);
BEGIN
    SELECT * INTO v_asset FROM public.fixed_assets
     WHERE id = p_asset_id AND firm_id = p_firm_id AND client_id = p_client_id AND deleted_at IS NULL
       FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Asset not found' USING ERRCODE = 'P0002';
    END IF;
    IF coalesce(v_asset.is_disposed, false) THEN
        RAISE EXCEPTION 'This asset has been disposed of, so nothing more is charged on it.' USING ERRCODE = '23514';
    END IF;
    IF p_month_start IS NULL OR EXTRACT(DAY FROM p_month_start) <> 1 THEN
        RAISE EXCEPTION 'Choose the month the days were worked in.' USING ERRCODE = '23514';
    END IF;
    IF v_asset.depreciation_posted_through IS NOT NULL AND v_asset.depreciation_posted_through >= p_month_start THEN
        RAISE EXCEPTION 'Depreciation for % is already posted, so its shift days are settled. Reverse that month first.', v_words
            USING ERRCODE = '55000';
    END IF;
    IF v_double < 0 OR v_triple < 0 THEN
        RAISE EXCEPTION 'A number of days cannot be negative.' USING ERRCODE = '23514';
    END IF;
    IF v_double + v_triple > 0 THEN
        IF v_asset.extra_shift_class IS NULL THEN
            RAISE EXCEPTION 'Say which class of Schedule II the asset is first. A class marked NESD bears no extra shift depreciation.'
                USING ERRCODE = '23514';
        END IF;
        IF p_month_start > v_today THEN
            RAISE EXCEPTION '% has not begun. Shift days are recorded once they have been worked.', v_words USING ERRCODE = '23514';
        END IF;
        v_last := LEAST((p_month_start + interval '1 month' - interval '1 day')::date, v_today);
        v_first := GREATEST(p_month_start, v_asset.purchase_date);
        IF v_first > v_last THEN
            RAISE EXCEPTION 'The asset was bought on %, after %.', to_char(v_asset.purchase_date, 'DD Mon YYYY'), v_words USING ERRCODE = '23514';
        END IF;
        IF v_double + v_triple > v_last - v_first + 1 THEN
            RAISE EXCEPTION 'That is % days, and the asset was held for % in % so far. A day is on double shift or on triple shift, not both.',
                v_double + v_triple, v_last - v_first + 1, v_words USING ERRCODE = '23514';
        END IF;
        INSERT INTO public.fixed_asset_shift_days (firm_id, client_id, asset_id, month_start, double_days, triple_days, created_by)
        VALUES (p_firm_id, p_client_id, p_asset_id, p_month_start, v_double, v_triple, p_created_by)
        ON CONFLICT (asset_id, month_start) DO UPDATE
           SET double_days = EXCLUDED.double_days, triple_days = EXCLUDED.triple_days, created_by = EXCLUDED.created_by, updated_at = now();
    ELSE
        DELETE FROM public.fixed_asset_shift_days WHERE asset_id = p_asset_id AND month_start = p_month_start;
    END IF;
    UPDATE public.fixed_assets SET shift_days_changed_at = clock_timestamp() WHERE id = p_asset_id;
    RETURN v_double + v_triple > 0;
END;
$$;

COMMENT ON FUNCTION public.record_fixed_asset_shift_days(uuid, uuid, uuid, date, integer, integer, uuid) IS
  'POST-A-597, migration 866. Records the double and triple shift days of one asset for one month, or takes them away, under the asset''s lock. '
  'The API''s privileged client calls it after asking who is calling; no signed-in session may execute it.';

REVOKE ALL ON FUNCTION public.record_fixed_asset_shift_days(uuid, uuid, uuid, date, integer, integer, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.record_fixed_asset_shift_days(uuid, uuid, uuid, date, integer, integer, uuid) TO service_role;

DO $$
DECLARE
    r text;
    verb text;
BEGIN
    FOREACH r IN ARRAY ARRAY['authenticated', 'anon'] LOOP
        FOREACH verb IN ARRAY ARRAY['INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER'] LOOP
            IF has_table_privilege(r, 'public.fixed_asset_shift_days', verb) THEN
                RAISE EXCEPTION 'migration 866: % still holds % on fixed_asset_shift_days', r, verb;
            END IF;
        END LOOP;
        IF has_function_privilege(r, 'public.record_fixed_asset_shift_days(uuid, uuid, uuid, date, integer, integer, uuid)', 'EXECUTE') THEN
            RAISE EXCEPTION 'migration 866: % may execute record_fixed_asset_shift_days', r;
        END IF;
    END LOOP;
    IF NOT has_function_privilege('service_role', 'public.record_fixed_asset_shift_days(uuid, uuid, uuid, date, integer, integer, uuid)', 'EXECUTE') THEN
        RAISE EXCEPTION 'migration 866: the API (service_role) cannot record shift days';
    END IF;
END $$;

COMMIT;
