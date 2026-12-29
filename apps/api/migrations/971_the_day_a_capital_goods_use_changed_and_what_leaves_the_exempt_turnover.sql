-- 971: the day a capital good's use changed, and what comes out of the exempt turnover (POST-B-111; CGST Rule 43, and Rule 42 for the second).
--
-- WHAT WAS MISSING. `fixed_assets.rule_43_use` says what an asset is used for now and not since when. Rule 43 gives a figure for the change itself: an asset used only
-- for exempt supplies that comes into common use claims its credit and gives back five percentage points of it for each quarter or part of one it was so used; one used only
-- for taxable supplies joins the common credit from then on. And the Explanations to Rules 42 and 43 take named amounts out of the exempt turnover (excise duty and sales tax
-- in the value of petroleum, tobacco and liquor; interest; duty credit scrips; ocean freight until August 2023), which no invoice here states.
--
-- WHAT THIS DOES
--  * `fixed_asset_gst_uses`: one row for each change, dated, with what the asset was used for before and after, and whether its credit was claimed on the change.
--    `record_fixed_asset_gst_use` writes the row and the asset's own column together; `withdraw_fixed_asset_gst_use` takes the latest one back, which is how a mistyped
--    day is put right. Both are the server's alone.
--  * `gst_exempt_turnover_exclusions`: an amount for each kind and tax period.
-- No row is written and no stored figure changes.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.fixed_asset_gst_uses (
  id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id         UUID        NOT NULL REFERENCES public.firms(id)        ON DELETE CASCADE,
  client_id       UUID        NOT NULL REFERENCES public.clients(id)      ON DELETE CASCADE,
  asset_id        UUID        NOT NULL REFERENCES public.fixed_assets(id) ON DELETE CASCADE,
  changed_on      DATE        NOT NULL,
  from_use        TEXT        NOT NULL,
  to_use          TEXT        NOT NULL,
  -- Rule 43(1)(c), first proviso: asked only of an asset that comes into common use from exempt use alone. A credit barred by section 17(5) is not claimed.
  credit_claimed  BOOLEAN,
  note            TEXT,
  created_by      UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT fixed_asset_gst_uses_uses CHECK (from_use IN ('common', 'exclusively_exempt', 'exclusively_taxable') AND to_use IN ('common', 'exclusively_exempt', 'exclusively_taxable') AND from_use <> to_use),
  CONSTRAINT fixed_asset_gst_uses_claim CHECK ((credit_claimed IS NOT NULL) = (from_use = 'exclusively_exempt' AND to_use = 'common')),
  CONSTRAINT fixed_asset_gst_uses_note CHECK (length(coalesce(note, '')) <= 500),
  CONSTRAINT fixed_asset_gst_uses_one_a_day UNIQUE (asset_id, changed_on)
);
CREATE INDEX IF NOT EXISTS idx_fixed_asset_gst_uses_client ON public.fixed_asset_gst_uses (firm_id, client_id);
COMMENT ON TABLE public.fixed_asset_gst_uses IS
  'POST-B-111, migration 971. One row for each change of what a capital good is used for (CGST Rule 43(1)). Written only by record_fixed_asset_gst_use and '
  'withdraw_fixed_asset_gst_use, which keep fixed_assets.rule_43_use in step.';

ALTER TABLE public.fixed_asset_gst_uses ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "fixed_asset_gst_uses_firm_isolation" ON public.fixed_asset_gst_uses;
CREATE POLICY "fixed_asset_gst_uses_firm_isolation" ON public.fixed_asset_gst_uses
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "fixed_asset_gst_uses_assignment_scope" ON public.fixed_asset_gst_uses;
CREATE POLICY "fixed_asset_gst_uses_assignment_scope" ON public.fixed_asset_gst_uses
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "fixed_asset_gst_uses_internal_partner_only" ON public.fixed_asset_gst_uses;
CREATE POLICY "fixed_asset_gst_uses_internal_partner_only" ON public.fixed_asset_gst_uses
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "fixed_asset_gst_uses_ro_insert" ON public.fixed_asset_gst_uses;
CREATE POLICY "fixed_asset_gst_uses_ro_insert" ON public.fixed_asset_gst_uses
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "fixed_asset_gst_uses_ro_update" ON public.fixed_asset_gst_uses;
CREATE POLICY "fixed_asset_gst_uses_ro_update" ON public.fixed_asset_gst_uses
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "fixed_asset_gst_uses_ro_delete" ON public.fixed_asset_gst_uses;
CREATE POLICY "fixed_asset_gst_uses_ro_delete" ON public.fixed_asset_gst_uses
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.fixed_asset_gst_uses FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.fixed_asset_gst_uses TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.fixed_asset_gst_uses');
    PERFORM public.guard_member_firm('public.fixed_asset_gst_uses');
END $$;

CREATE TABLE IF NOT EXISTS public.gst_exempt_turnover_exclusions (
  id            UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id       UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id     UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  -- The tax period, MMYYYY, as every GST table here writes it.
  period        TEXT        NOT NULL,
  kind          TEXT        NOT NULL,
  amount_paise  BIGINT      NOT NULL,
  created_by    UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT gst_exempt_turnover_exclusions_period CHECK (period ~ '^(0[1-9]|1[0-2])20[0-9]{2}$'),
  CONSTRAINT gst_exempt_turnover_exclusions_kind CHECK (kind IN ('duty_or_tax', 'interest_or_discount', 'ocean_freight', 'duty_credit_scrips')),
  CONSTRAINT gst_exempt_turnover_exclusions_amount CHECK (amount_paise > 0),
  CONSTRAINT gst_exempt_turnover_exclusions_once UNIQUE (client_id, period, kind)
);
CREATE INDEX IF NOT EXISTS idx_gst_exempt_turnover_exclusions_client ON public.gst_exempt_turnover_exclusions (firm_id, client_id, period);
COMMENT ON TABLE public.gst_exempt_turnover_exclusions IS
  'POST-B-111, migration 971. An amount the Explanations to CGST Rules 42 and 43 take out of the exempt turnover of a tax period, as the CA states it.';

ALTER TABLE public.gst_exempt_turnover_exclusions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "gst_exempt_turnover_exclusions_firm_isolation" ON public.gst_exempt_turnover_exclusions;
CREATE POLICY "gst_exempt_turnover_exclusions_firm_isolation" ON public.gst_exempt_turnover_exclusions
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "gst_exempt_turnover_exclusions_assignment_scope" ON public.gst_exempt_turnover_exclusions;
CREATE POLICY "gst_exempt_turnover_exclusions_assignment_scope" ON public.gst_exempt_turnover_exclusions
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "gst_exempt_turnover_exclusions_internal_partner_only" ON public.gst_exempt_turnover_exclusions;
CREATE POLICY "gst_exempt_turnover_exclusions_internal_partner_only" ON public.gst_exempt_turnover_exclusions
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "gst_exempt_turnover_exclusions_ro_insert" ON public.gst_exempt_turnover_exclusions;
CREATE POLICY "gst_exempt_turnover_exclusions_ro_insert" ON public.gst_exempt_turnover_exclusions
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gst_exempt_turnover_exclusions_ro_update" ON public.gst_exempt_turnover_exclusions;
CREATE POLICY "gst_exempt_turnover_exclusions_ro_update" ON public.gst_exempt_turnover_exclusions
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gst_exempt_turnover_exclusions_ro_delete" ON public.gst_exempt_turnover_exclusions;
CREATE POLICY "gst_exempt_turnover_exclusions_ro_delete" ON public.gst_exempt_turnover_exclusions
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.gst_exempt_turnover_exclusions FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.gst_exempt_turnover_exclusions TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.gst_exempt_turnover_exclusions');
    PERFORM public.guard_member_firm('public.gst_exempt_turnover_exclusions');
END $$;

CREATE OR REPLACE FUNCTION public.record_fixed_asset_gst_use(
    p_firm_id uuid, p_client_id uuid, p_asset_id uuid, p_changed_on date, p_from_use text, p_to_use text, p_credit_claimed boolean, p_note text, p_created_by uuid
) RETURNS public.fixed_asset_gst_uses
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_asset   public.fixed_assets;
    v_latest  date;
    v_row     public.fixed_asset_gst_uses;
    v_today   date := (now() AT TIME ZONE 'Asia/Kolkata')::date;
BEGIN
    SELECT * INTO v_asset FROM public.fixed_assets
     WHERE id = p_asset_id AND firm_id = p_firm_id AND client_id = p_client_id AND deleted_at IS NULL
       FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Asset not found' USING ERRCODE = 'P0002';
    END IF;
    -- What the form said the asset was used for until then must still be the register's, or a form opened before somebody else recorded a change would date it wrongly.
    IF v_asset.rule_43_use IS NOT NULL AND v_asset.rule_43_use IS DISTINCT FROM p_from_use THEN
        RAISE EXCEPTION 'What this asset is used for has changed since this was opened. Nothing was recorded. Open it again.' USING ERRCODE = '55000';
    END IF;
    IF p_from_use = p_to_use THEN
        RAISE EXCEPTION 'Used for: choose a different use. The asset is already recorded under this one.' USING ERRCODE = '23514';
    END IF;
    IF p_changed_on > v_today THEN
        RAISE EXCEPTION 'Changed on: % has not come yet. A change is recorded once it has happened.', to_char(p_changed_on, 'DD Mon YYYY') USING ERRCODE = '23514';
    END IF;
    IF v_asset.purchase_date IS NOT NULL AND p_changed_on <= v_asset.purchase_date THEN
        RAISE EXCEPTION 'Changed on: the asset was bought on %. A use it has had from the start is put right by correcting the asset, not by a change.',
            to_char(v_asset.purchase_date, 'DD Mon YYYY') USING ERRCODE = '23514';
    END IF;
    IF v_asset.disposal_date IS NOT NULL AND p_changed_on > v_asset.disposal_date THEN
        RAISE EXCEPTION 'Changed on: the asset was disposed of on %, before this day.', to_char(v_asset.disposal_date, 'DD Mon YYYY') USING ERRCODE = '23514';
    END IF;
    SELECT max(changed_on) INTO v_latest FROM public.fixed_asset_gst_uses WHERE asset_id = p_asset_id;
    IF v_latest IS NOT NULL AND p_changed_on <= v_latest THEN
        RAISE EXCEPTION 'Changed on: the asset''s latest change is dated %. Record changes in the order they happened, or take that one back first.',
            to_char(v_latest, 'DD Mon YYYY') USING ERRCODE = '23514';
    END IF;

    INSERT INTO public.fixed_asset_gst_uses (firm_id, client_id, asset_id, changed_on, from_use, to_use, credit_claimed, note, created_by)
    VALUES (p_firm_id, p_client_id, p_asset_id, p_changed_on, p_from_use, p_to_use, p_credit_claimed, nullif(btrim(coalesce(p_note, '')), ''), p_created_by)
    RETURNING * INTO v_row;
    UPDATE public.fixed_assets SET rule_43_use = p_to_use, updated_at = now() WHERE id = p_asset_id;
    RETURN v_row;
END;
$$;
COMMENT ON FUNCTION public.record_fixed_asset_gst_use(uuid, uuid, uuid, date, text, text, boolean, text, uuid) IS
  'POST-B-111, migration 971. Records that a capital good is used for something else from a day on, and changes the register with it. The API calls it after asking who is calling.';

CREATE OR REPLACE FUNCTION public.withdraw_fixed_asset_gst_use(p_firm_id uuid, p_client_id uuid, p_asset_id uuid, p_change_id uuid)
RETURNS public.fixed_asset_gst_uses
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_latest  public.fixed_asset_gst_uses;
BEGIN
    PERFORM 1 FROM public.fixed_assets
      WHERE id = p_asset_id AND firm_id = p_firm_id AND client_id = p_client_id AND deleted_at IS NULL FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Asset not found' USING ERRCODE = 'P0002';
    END IF;
    SELECT * INTO v_latest FROM public.fixed_asset_gst_uses WHERE asset_id = p_asset_id AND firm_id = p_firm_id ORDER BY changed_on DESC LIMIT 1;
    IF v_latest.id IS NULL THEN
        RAISE EXCEPTION 'This asset has no recorded change of use.' USING ERRCODE = '23514';
    END IF;
    IF v_latest.id IS DISTINCT FROM p_change_id THEN
        RAISE EXCEPTION 'Only the latest change can be taken back, and that one is dated %.', to_char(v_latest.changed_on, 'DD Mon YYYY') USING ERRCODE = '23514';
    END IF;
    DELETE FROM public.fixed_asset_gst_uses WHERE id = v_latest.id;
    UPDATE public.fixed_assets SET rule_43_use = v_latest.from_use, updated_at = now() WHERE id = p_asset_id;
    RETURN v_latest;
END;
$$;
COMMENT ON FUNCTION public.withdraw_fixed_asset_gst_use(uuid, uuid, uuid, uuid) IS
  'POST-B-111, migration 971. Takes back the latest recorded change of what a capital good is used for, and puts the register back to what it said before.';

REVOKE ALL ON FUNCTION public.record_fixed_asset_gst_use(uuid, uuid, uuid, date, text, text, boolean, text, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.record_fixed_asset_gst_use(uuid, uuid, uuid, date, text, text, boolean, text, uuid) TO service_role;
REVOKE ALL ON FUNCTION public.withdraw_fixed_asset_gst_use(uuid, uuid, uuid, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.withdraw_fixed_asset_gst_use(uuid, uuid, uuid, uuid) TO service_role;

COMMIT;
