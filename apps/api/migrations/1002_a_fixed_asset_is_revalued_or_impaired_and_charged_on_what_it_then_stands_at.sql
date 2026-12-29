-- Migration 1002: a fixed asset is revalued or impaired, and from then on it is charged on what it stands at (ledger POST-B-222).
--
-- WHAT WAS MISSING
--     Neither could be recorded. A CA posted a journal by hand, the asset's own ledger moved, and the register went on charging depreciation on the cost it was
--     bought at: AS 10 paragraph 44 has it charged on the revalued amount and AS 28 paragraph 61 on the reduced one, over the life that is left.
--
-- WHAT THIS DOES
--   1. fixed_assets: what revaluations have moved the asset's own ledger by, its accumulated impairment, the surplus held for it, the falls charged to profit and loss
--      that a later rise reverses first (AS 10 paragraph 42), and the day it was last revalued. The cost it was bought at is never rewritten: income tax, GST and the
--      year's additions read it. All nil on every asset there is.
--   2. fixed_asset_valuations and fixed_asset_valuation_lines: each entry, what it was based on (who valued, what can be recovered and how that was found, why), what it did
--      to each asset, and the register's row before and after, which is what taking it back restores.
--   3. record_fixed_asset_valuation: in ONE transaction locks the assets, refuses one that moved since it was read, writes the register and the entry's rows.
--      turn_fixed_asset_valuation: takes one back while the assets stand as it left them, or puts it on again where its journal could not be reversed.
--   4. Three ledgers: Revaluation Reserve, and one for the losses and one for their reversal in profit and loss. An impairment is credited to the ledger the asset's
--      depreciation is kept in, because AS 10 paragraph 81(d) has the two shown together.
--   5. The register's version (635, last restated by 949) also moves with the new columns, so a month being posted on the amount from before one is refused.
--   6. cash_flow_report, restated from 881: a value change that is part surplus and part profit and loss is in the net profit its working starts from.
--   7. fixed_asset_charges_by_year: what each asset was charged in each financial year, off the ledger's own entries. The register keeps the last year's alone, and a year end is
--      prepared in the year after, when its first months are usually charged: the note then had no charge of the year by class, and a closing figure with the later months in it.
-- The functions and the tables are the API's alone. No row is written here but the ledgers, and no figure moves.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.fixed_assets
    ADD COLUMN IF NOT EXISTS revaluation_paise         BIGINT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS impairment_paise          BIGINT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS revaluation_surplus_paise BIGINT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS revaluation_loss_paise    BIGINT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS revalued_on               DATE;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fixed_assets_a_revaluation_adds_up') THEN
        ALTER TABLE public.fixed_assets ADD CONSTRAINT fixed_assets_a_revaluation_adds_up CHECK (
            impairment_paise >= 0 AND revaluation_surplus_paise >= 0 AND revaluation_loss_paise >= 0
            AND purchase_cost_paise + revaluation_paise >= 0
            AND (revalued_on IS NOT NULL OR (revaluation_paise = 0 AND revaluation_surplus_paise = 0 AND revaluation_loss_paise = 0)));
    END IF;
END $$;

COMMENT ON COLUMN public.fixed_assets.revaluation_paise IS
    'POST-B-222, migration 1002. What revaluations have moved the asset''s own ledger by, up or down. The cost it was bought at stays purchase_cost_paise.';
COMMENT ON COLUMN public.fixed_assets.impairment_paise IS
    'POST-B-222, migration 1002. Accumulated impairment (AS 28), kept in the ledger its depreciation is kept in. Stands at = cost + revaluation - depreciation - this.';
COMMENT ON COLUMN public.fixed_assets.revaluation_surplus_paise IS
    'POST-B-222, migration 1002. What the revaluation reserve holds for this asset; a later fall is taken from it first (AS 10 paragraph 43).';
COMMENT ON COLUMN public.fixed_assets.revaluation_loss_paise IS
    'POST-B-222, migration 1002. Falls of this asset, while carried at a revalued amount, charged to profit and loss and not yet reversed (AS 10 paragraph 42).';
COMMENT ON COLUMN public.fixed_assets.revalued_on IS
    'POST-B-222, migration 1002. The effective date of its last revaluation (AS 10 paragraph 85(a)); NULL where it is carried at cost.';

CREATE TABLE IF NOT EXISTS public.fixed_asset_valuations (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id          UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id        UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    valuation_no     TEXT NOT NULL,
    kind             TEXT NOT NULL CHECK (kind IN ('revaluation', 'impairment', 'impairment_reversal', 'surplus_transfer')),
    valued_on        DATE NOT NULL,
    charges_from     DATE CHECK (charges_from IS NULL OR EXTRACT(DAY FROM charges_from) = 1),
    asset_category   TEXT,
    treatment        TEXT CHECK (treatment IN ('eliminate', 'proportionate')),
    particulars      JSONB NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(particulars) = 'object'),
    journal_entry_id UUID REFERENCES public.journal_entries(id) ON DELETE SET NULL,
    attachments      JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_by       UUID REFERENCES public.users(id),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    taken_back_at    TIMESTAMPTZ,
    taken_back_by    UUID REFERENCES public.users(id),
    CONSTRAINT fixed_asset_valuations_attachments_is_a_short_list CHECK (
        CASE WHEN jsonb_typeof(attachments) = 'array' THEN jsonb_array_length(attachments) <= 20 ELSE false END),
    CONSTRAINT fixed_asset_valuations_a_revaluation_says_its_class CHECK (kind <> 'revaluation' OR (asset_category IS NOT NULL AND treatment IS NOT NULL)),
    UNIQUE (firm_id, client_id, valuation_no)
);
CREATE INDEX IF NOT EXISTS fixed_asset_valuations_client_idx ON public.fixed_asset_valuations (client_id, valued_on);

CREATE TABLE IF NOT EXISTS public.fixed_asset_valuation_lines (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id           UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id         UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    valuation_id      UUID NOT NULL REFERENCES public.fixed_asset_valuations(id) ON DELETE CASCADE,
    asset_id          UUID NOT NULL REFERENCES public.fixed_assets(id) ON DELETE CASCADE,
    given_paise       BIGINT CHECK (given_paise IS NULL OR given_paise >= 0),
    stood_at_paise    BIGINT NOT NULL,
    stands_at_paise   BIGINT NOT NULL,
    gross_paise       BIGINT NOT NULL DEFAULT 0,
    accumulated_paise BIGINT NOT NULL DEFAULT 0,
    impairment_paise  BIGINT NOT NULL DEFAULT 0,
    surplus_paise     BIGINT NOT NULL DEFAULT 0,
    loss_paise        BIGINT NOT NULL DEFAULT 0 CHECK (loss_paise >= 0),
    gain_paise        BIGINT NOT NULL DEFAULT 0 CHECK (gain_paise >= 0),
    earnings_paise    BIGINT NOT NULL DEFAULT 0 CHECK (earnings_paise >= 0),
    before            JSONB NOT NULL CHECK (jsonb_typeof(before) = 'object'),
    after             JSONB NOT NULL CHECK (jsonb_typeof(after) = 'object'),
    UNIQUE (valuation_id, asset_id),
    CONSTRAINT fixed_asset_valuation_lines_balance CHECK (
        gross_paise - accumulated_paise - impairment_paise = stands_at_paise - stood_at_paise
        AND stands_at_paise - stood_at_paise = surplus_paise + gain_paise + earnings_paise - loss_paise)
);
CREATE INDEX IF NOT EXISTS fixed_asset_valuation_lines_asset_idx ON public.fixed_asset_valuation_lines (asset_id);
CREATE INDEX IF NOT EXISTS fixed_asset_valuation_lines_client_idx ON public.fixed_asset_valuation_lines (client_id);

COMMENT ON TABLE public.fixed_asset_valuations IS 'Migration 1002 (POST-B-222): one revaluation, impairment, reversal of an impairment or transfer of revaluation surplus, and what it was based on.';
COMMENT ON TABLE public.fixed_asset_valuation_lines IS 'Migration 1002: what one of them did to one asset, with the register''s row before and after it.';

ALTER TABLE public.fixed_asset_valuations ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "fixed_asset_valuations_firm_isolation" ON public.fixed_asset_valuations;
CREATE POLICY "fixed_asset_valuations_firm_isolation" ON public.fixed_asset_valuations
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "fixed_asset_valuations_assignment_scope" ON public.fixed_asset_valuations;
CREATE POLICY "fixed_asset_valuations_assignment_scope" ON public.fixed_asset_valuations
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "fixed_asset_valuations_internal_partner_only" ON public.fixed_asset_valuations;
CREATE POLICY "fixed_asset_valuations_internal_partner_only" ON public.fixed_asset_valuations
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "fixed_asset_valuations_ro_insert" ON public.fixed_asset_valuations;
CREATE POLICY "fixed_asset_valuations_ro_insert" ON public.fixed_asset_valuations
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "fixed_asset_valuations_ro_update" ON public.fixed_asset_valuations;
CREATE POLICY "fixed_asset_valuations_ro_update" ON public.fixed_asset_valuations
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "fixed_asset_valuations_ro_delete" ON public.fixed_asset_valuations;
CREATE POLICY "fixed_asset_valuations_ro_delete" ON public.fixed_asset_valuations
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.fixed_asset_valuations FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.fixed_asset_valuations TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.fixed_asset_valuations');
    PERFORM public.guard_member_firm('public.fixed_asset_valuations');
END $$;

ALTER TABLE public.fixed_asset_valuation_lines ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "fixed_asset_valuation_lines_firm_isolation" ON public.fixed_asset_valuation_lines;
CREATE POLICY "fixed_asset_valuation_lines_firm_isolation" ON public.fixed_asset_valuation_lines
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "fixed_asset_valuation_lines_assignment_scope" ON public.fixed_asset_valuation_lines;
CREATE POLICY "fixed_asset_valuation_lines_assignment_scope" ON public.fixed_asset_valuation_lines
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "fixed_asset_valuation_lines_internal_partner_only" ON public.fixed_asset_valuation_lines;
CREATE POLICY "fixed_asset_valuation_lines_internal_partner_only" ON public.fixed_asset_valuation_lines
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "fixed_asset_valuation_lines_ro_insert" ON public.fixed_asset_valuation_lines;
CREATE POLICY "fixed_asset_valuation_lines_ro_insert" ON public.fixed_asset_valuation_lines
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "fixed_asset_valuation_lines_ro_update" ON public.fixed_asset_valuation_lines;
CREATE POLICY "fixed_asset_valuation_lines_ro_update" ON public.fixed_asset_valuation_lines
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "fixed_asset_valuation_lines_ro_delete" ON public.fixed_asset_valuation_lines;
CREATE POLICY "fixed_asset_valuation_lines_ro_delete" ON public.fixed_asset_valuation_lines
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.fixed_asset_valuation_lines FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.fixed_asset_valuation_lines TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.fixed_asset_valuation_lines');
    PERFORM public.guard_member_firm('public.fixed_asset_valuation_lines');
END $$;

DO $$
BEGIN
    PERFORM public.guard_journal_entry('public.fixed_asset_valuations', 'journal_entry_id');
END $$;

CREATE OR REPLACE FUNCTION public.fixed_assets_bump_register_version() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_temp AS $fn$
BEGIN
    IF (NEW.accumulated_depreciation_paise, NEW.depreciation_posted_through, NEW.depreciation_reversal_month,
        NEW.is_disposed, NEW.accumulated_account_id, NEW.deleted_at, NEW.extra_shift_class, NEW.shift_days_changed_at,
        NEW.purchase_cost_paise, NEW.estimate_from, NEW.revaluation_paise, NEW.impairment_paise, NEW.revaluation_surplus_paise)
       IS DISTINCT FROM
       (OLD.accumulated_depreciation_paise, OLD.depreciation_posted_through, OLD.depreciation_reversal_month,
        OLD.is_disposed, OLD.accumulated_account_id, OLD.deleted_at, OLD.extra_shift_class, OLD.shift_days_changed_at,
        OLD.purchase_cost_paise, OLD.estimate_from, OLD.revaluation_paise, OLD.impairment_paise, OLD.revaluation_surplus_paise) THEN
        NEW.register_version := COALESCE(OLD.register_version, 0) + 1;
    ELSE
        NEW.register_version := OLD.register_version;
    END IF;
    RETURN NEW;
END
$fn$;

-- The register and the entry's rows, with nothing between them. The amounts are worked out by the API; what is held here is that no asset moved since it was read.
CREATE OR REPLACE FUNCTION public.record_fixed_asset_valuation(p_firm_id uuid, p_client_id uuid, p_entry jsonb, p_lines jsonb)
RETURNS uuid
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    made uuid;
    l    jsonb;
    was  public.fixed_assets;
    ask  public.fixed_assets;
BEGIN
    IF jsonb_typeof(p_lines) IS DISTINCT FROM 'array' OR jsonb_array_length(p_lines) = 0 THEN
        RAISE EXCEPTION 'No asset was given.' USING ERRCODE = '23514';
    END IF;
    INSERT INTO public.fixed_asset_valuations
        (firm_id, client_id, valuation_no, kind, valued_on, charges_from, asset_category, treatment, particulars, created_by)
    VALUES (p_firm_id, p_client_id, p_entry->>'valuation_no', p_entry->>'kind', (p_entry->>'valued_on')::date, (p_entry->>'charges_from')::date,
            p_entry->>'asset_category', p_entry->>'treatment', COALESCE(p_entry->'particulars', '{}'::jsonb), (p_entry->>'created_by')::uuid)
    RETURNING id INTO made;
    FOR l IN SELECT value FROM jsonb_array_elements(p_lines) ORDER BY value->>'asset_id' LOOP
        SELECT * INTO was FROM public.fixed_assets
         WHERE id = (l->>'asset_id')::uuid AND firm_id = p_firm_id AND client_id = p_client_id AND deleted_at IS NULL FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Asset not found' USING ERRCODE = 'P0002';
        END IF;
        IF COALESCE(was.register_version, 0) <> COALESCE((l->>'version')::bigint, 0) OR was.depreciation_reversal_month IS NOT NULL
           OR (was.is_disposed AND p_entry->>'kind' <> 'surplus_transfer') THEN
            RAISE EXCEPTION '% changed while this was being recorded (a month was posted or taken back, or it was sold). Nothing was recorded; work it out again.',
                COALESCE(was.asset_code, was.asset_name) USING ERRCODE = '55000';
        END IF;
        ask := jsonb_populate_record(was, l->'after');
        UPDATE public.fixed_assets AS a
           SET revaluation_paise = ask.revaluation_paise,
               impairment_paise = ask.impairment_paise,
               revaluation_surplus_paise = ask.revaluation_surplus_paise,
               revaluation_loss_paise = ask.revaluation_loss_paise,
               revalued_on = ask.revalued_on,
               accumulated_depreciation_paise = ask.accumulated_depreciation_paise,
               current_wdv_paise = ask.current_wdv_paise,
               estimate_from = ask.estimate_from,
               estimate_accumulated_paise = ask.estimate_accumulated_paise,
               depreciation_fy_start_accum_paise = ask.depreciation_fy_start_accum_paise,
               useful_life_years = ask.useful_life_years,
               salvage_value_paise = ask.salvage_value_paise,
               wdv_rate_percent = ask.wdv_rate_percent,
               updated_at = now()
         WHERE a.id = was.id;
        INSERT INTO public.fixed_asset_valuation_lines
            (firm_id, client_id, valuation_id, asset_id, given_paise, stood_at_paise, stands_at_paise, gross_paise, accumulated_paise, impairment_paise,
             surplus_paise, loss_paise, gain_paise, earnings_paise, before, after)
        VALUES (p_firm_id, p_client_id, made, was.id, (l->>'given_paise')::bigint, (l->>'stood_at_paise')::bigint, (l->>'stands_at_paise')::bigint,
                (l->>'gross_paise')::bigint, (l->>'accumulated_paise')::bigint, (l->>'impairment_paise')::bigint, (l->>'surplus_paise')::bigint,
                (l->>'loss_paise')::bigint, (l->>'gain_paise')::bigint, (l->>'earnings_paise')::bigint, l->'before', l->'after');
    END LOOP;
    RETURN made;
END
$$;

-- p_back true: the assets go back to how they stood before it, while they stand as it left them. false: it is put on again, because its journal could not be reversed.
CREATE OR REPLACE FUNCTION public.turn_fixed_asset_valuation(p_firm_id uuid, p_client_id uuid, p_valuation_id uuid, p_back boolean, p_by uuid)
RETURNS void
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
DECLARE
    v     public.fixed_asset_valuations;
    l     public.fixed_asset_valuation_lines;
    was   public.fixed_assets;
    ask   public.fixed_assets;
    found_as public.fixed_assets;
BEGIN
    SELECT * INTO v FROM public.fixed_asset_valuations
     WHERE id = p_valuation_id AND firm_id = p_firm_id AND client_id = p_client_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Not found' USING ERRCODE = 'P0002';
    END IF;
    IF (v.taken_back_at IS NOT NULL) = p_back THEN
        RAISE EXCEPTION 'This entry was already taken back.' USING ERRCODE = '55000';
    END IF;
    FOR l IN SELECT * FROM public.fixed_asset_valuation_lines WHERE valuation_id = v.id ORDER BY asset_id LOOP
        SELECT * INTO was FROM public.fixed_assets WHERE id = l.asset_id AND deleted_at IS NULL FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Asset not found' USING ERRCODE = 'P0002';
        END IF;
        found_as := jsonb_populate_record(was, CASE WHEN p_back THEN l.after ELSE l.before END);
        IF (was.revaluation_paise, was.impairment_paise, was.revaluation_surplus_paise, was.revaluation_loss_paise, was.revalued_on, was.accumulated_depreciation_paise, was.current_wdv_paise, was.estimate_from, was.estimate_accumulated_paise, was.depreciation_fy_start_accum_paise, was.useful_life_years, was.salvage_value_paise, was.wdv_rate_percent) IS DISTINCT FROM
           (found_as.revaluation_paise, found_as.impairment_paise, found_as.revaluation_surplus_paise, found_as.revaluation_loss_paise, found_as.revalued_on, found_as.accumulated_depreciation_paise, found_as.current_wdv_paise, found_as.estimate_from, found_as.estimate_accumulated_paise, found_as.depreciation_fy_start_accum_paise, found_as.useful_life_years, found_as.salvage_value_paise, found_as.wdv_rate_percent)
           OR was.depreciation_reversal_month IS NOT NULL THEN
            RAISE EXCEPTION '% has changed since: depreciation was charged on it, its life or its value was changed again, or it was sold. Undo what came after this first.',
                COALESCE(was.asset_code, was.asset_name) USING ERRCODE = '55000';
        END IF;
        ask := jsonb_populate_record(was, CASE WHEN p_back THEN l.before ELSE l.after END);
        UPDATE public.fixed_assets AS a
           SET revaluation_paise = ask.revaluation_paise,
               impairment_paise = ask.impairment_paise,
               revaluation_surplus_paise = ask.revaluation_surplus_paise,
               revaluation_loss_paise = ask.revaluation_loss_paise,
               revalued_on = ask.revalued_on,
               accumulated_depreciation_paise = ask.accumulated_depreciation_paise,
               current_wdv_paise = ask.current_wdv_paise,
               estimate_from = ask.estimate_from,
               estimate_accumulated_paise = ask.estimate_accumulated_paise,
               depreciation_fy_start_accum_paise = ask.depreciation_fy_start_accum_paise,
               useful_life_years = ask.useful_life_years,
               salvage_value_paise = ask.salvage_value_paise,
               wdv_rate_percent = ask.wdv_rate_percent,
               updated_at = now()
         WHERE a.id = was.id;
    END LOOP;
    UPDATE public.fixed_asset_valuations
       SET taken_back_at = CASE WHEN p_back THEN now() END, taken_back_by = CASE WHEN p_back THEN p_by END
     WHERE id = v.id;
END
$$;

REVOKE ALL ON FUNCTION public.record_fixed_asset_valuation(uuid, uuid, jsonb, jsonb) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.turn_fixed_asset_valuation(uuid, uuid, uuid, boolean, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.record_fixed_asset_valuation(uuid, uuid, jsonb, jsonb) TO service_role;
GRANT EXECUTE ON FUNCTION public.turn_fixed_asset_valuation(uuid, uuid, uuid, boolean, uuid) TO service_role;

INSERT INTO public.chart_of_accounts
  (firm_id, client_id, account_code, account_name, account_type, account_subtype, is_active, system_account_key)
SELECT DISTINCT c.firm_id, NULL::uuid,
       CASE WHEN EXISTS (SELECT 1 FROM public.chart_of_accounts x WHERE x.firm_id = c.firm_id AND x.account_code = l.code) THEN l.code || '-FAV' ELSE l.code END,
       l.name, l.type, l.subtype, TRUE, l.key
  FROM public.chart_of_accounts c
 CROSS JOIN (VALUES ('3005', 'Revaluation Reserve', 'Equity', 'Reserves & Surplus', 'revaluation_reserve', '%Revaluation Reserve%'),
                    ('5902', 'Impairment & Revaluation Loss on Assets', 'Expense', 'Other Expense', 'asset_value_loss', '%Impairment%Loss on Assets%'),
                    ('4902', 'Impairment & Revaluation Loss Reversed', 'Revenue', 'Other Income', 'asset_value_loss_reversed', '%Impairment%Loss Reversed%')) AS l(code, name, type, subtype, key, pattern)
 WHERE c.client_id IS NULL
   AND NOT EXISTS (SELECT 1 FROM public.chart_of_accounts r
                    WHERE r.firm_id = c.firm_id AND r.client_id IS NULL
                      AND (r.system_account_key = l.key OR r.account_name ILIKE l.pattern))
ON CONFLICT DO NOTHING;

CREATE OR REPLACE FUNCTION public.fixed_asset_charges_by_year(p_firm_id uuid, p_client_id uuid, p_from date)
RETURNS jsonb
LANGUAGE sql STABLE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $$
    SELECT COALESCE(jsonb_object_agg(a.asset, a.years), '{}'::jsonb)
      FROM (SELECT y.asset, jsonb_object_agg(y.starts_in, y.paise) AS years
              FROM (SELECT e.source_id AS asset, EXTRACT(YEAR FROM e.entry_date - INTERVAL '3 months')::int AS starts_in, SUM(l.debit_paise - l.credit_paise)::bigint AS paise
                      FROM public.journal_entries e
                      JOIN public.journal_lines l ON l.journal_entry_id = e.id
                      JOIN public.chart_of_accounts c ON c.id = l.account_id AND c.account_type = 'Expense'
                     WHERE e.firm_id = p_firm_id AND e.client_id = p_client_id AND e.source_type = 'depreciation' AND e.source_id IS NOT NULL
                       AND e.is_posted AND e.deleted_at IS NULL AND e.entry_date >= p_from
                     GROUP BY 1, 2) y
             GROUP BY y.asset) a
$$;
REVOKE ALL ON FUNCTION public.fixed_asset_charges_by_year(uuid, uuid, date) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.fixed_asset_charges_by_year(uuid, uuid, date) TO service_role;
COMMENT ON FUNCTION public.fixed_asset_charges_by_year(uuid, uuid, date) IS
    'Migration 1002: {asset: {the year its financial year starts in: paise}}, what each fixed asset''s posted depreciation entries charged from a day on, an entry and its reversal netted. The register keeps the last year''s charge alone (domain/reporting/fixed_asset_movement._charged).';

CREATE OR REPLACE FUNCTION public.cash_flow_report(
    p_firm   uuid,
    p_client uuid,
    p_start  date,
    p_end    date
) RETURNS jsonb
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = public, pg_catalog
AS $fn$
DECLARE
    v_my_firm  uuid;
    v_internal uuid;
    v_out      jsonb;
BEGIN
    -- Restates the RLS that SECURITY DEFINER bypasses. Transcribed from
    -- post_journal_atomic (migration 271) so the two cannot drift in what they
    -- consider an authorised caller.
    IF auth.uid() IS NOT NULL THEN
        v_my_firm := public.get_my_firm_id();

        IF v_my_firm IS NULL THEN
            RAISE EXCEPTION 'cash_flow_report: caller has no user record in this database'
                USING ERRCODE = '42501';
        END IF;

        IF p_firm IS DISTINCT FROM v_my_firm THEN
            RAISE EXCEPTION 'cash_flow_report: firm % is not the caller''s firm', p_firm
                USING ERRCODE = '42501';
        END IF;

        IF NOT public.can_access_client(p_client::text) THEN
            RAISE EXCEPTION 'cash_flow_report: client % is not assigned to the caller', p_client
                USING ERRCODE = '42501';
        END IF;

        -- The firm's own internal client is Partner-only (migration 073's pattern).
        v_internal := public.my_internal_client_id();
        IF v_internal IS NOT NULL
           AND p_client = v_internal
           AND COALESCE(public.get_my_role(), '') <> 'Partner' THEN
            RAISE EXCEPTION 'cash_flow_report: only a Partner may read the firm''s internal client'
                USING ERRCODE = '42501';
        END IF;
    END IF;

    SELECT (
    WITH acct AS (
        -- Scoped exactly as sources._accounts: the firm's accounts, plus any shared
        -- account with a NULL client_id.
        SELECT c.id,
               COALESCE(c.account_code, '') AS code,
               COALESCE(c.account_name, '') AS name,
               COALESCE(c.account_type, '') AS type,
               c.account_subtype            AS subtype,
               c.system_account_key         AS system_key
          FROM public.chart_of_accounts c
         WHERE c.firm_id = p_firm
           AND (c.client_id = p_client OR c.client_id IS NULL)
    ),
    keyed_bank AS (SELECT 1 FROM acct WHERE system_key = 'bank' LIMIT 1),
    base AS (
        SELECT a.*,
               (a.type IN ('Revenue', 'Income')) AS is_income,
               (a.type = 'Expense')              AS is_expense,
               (a.type = 'Expense'
                AND lower(btrim(COALESCE(a.subtype, ''))) = 'depreciation') AS is_depreciation,
               -- resolver._resolve_bank: the keyed account, and every Asset account
               -- whose SUBTYPE says bank or cash, which is what the balance sheet
               -- calls cash; a NAME decides ONLY when no account carries the key.
               (COALESCE(a.system_key, '') = 'bank'
                OR (a.type = 'Asset'
                    AND (lower(COALESCE(a.subtype, '')) ~ 'bank|cash'
                         OR (NOT EXISTS (SELECT 1 FROM keyed_bank)
                             AND lower(a.name) ~ 'bank|cash')))
               ) AS is_bank,
               -- builders._classify_activity, in its own order.
               CASE
                 WHEN a.system_key IN ('ar', 'ap', 'gst_input', 'gst_output', 'gst_cgst',
                                       'gst_sgst', 'gst_igst', 'tds_payable', 'tds_receivable',
                                       'advance_customer', 'advance_vendor')
                   THEN 'operating'
                 WHEN a.type = 'Asset' THEN
                   CASE WHEN lower(COALESCE(a.subtype, '')) ~ 'fixed|investment|non-current|non current|intangible|goodwill|software|capital work|cwip|under construction|tangible|plant|machinery|furniture|building|vehicle'
                        THEN 'investing' ELSE 'operating' END
                 WHEN a.type = 'Equity' THEN 'financing'
                 WHEN a.type = 'Liability' THEN
                   CASE WHEN lower(COALESCE(a.subtype, '')) ~ 'loan|borrow|long-term|long term|non-current|non current|share application|application money|share warrant'
                        THEN 'financing' ELSE 'operating' END
                 ELSE 'operating'
               END AS activity
          FROM acct a
    ),
    cls AS (
        -- builders._funds_kind and builders._is_income_tax. Interest and dividends are told by the word, because the chart has no field
        -- for them: AS 3 paragraph 30 puts interest paid under financing, and interest and dividends received under investing, for an
        -- enterprise that is not a financial one. Interest on a late tax, and a bank's charges, are neither.
        SELECT b.*,
               CASE
                 WHEN b.is_bank OR b.type = 'Equity' OR COALESCE(b.system_key, '') <> '' THEN NULL
                 WHEN b.label ~ '\m(gst|cgst|sgst|igst|tds|tcs|cess|customs|duty|tax|taxes)\M|bank charge' THEN NULL
                 WHEN b.type = 'Expense'
                      AND (b.label ~ '\minterest\M' OR lower(COALESCE(b.subtype, '')) ~ 'finance cost|borrowing cost') THEN 'financing'
                 WHEN b.type = 'Liability' AND b.label ~ '\m(interest|dividends?)\M' THEN 'financing'
                 WHEN b.type IN ('Revenue', 'Income', 'Asset') AND b.label ~ '\m(interest|dividends?)\M' THEN 'investing'
               END AS funds,
               (b.type <> 'Equity'
                AND b.label ~ 'income[- ]tax|advance tax|self[- ]assessment tax|provision for tax|current tax'
                AND b.label !~ 'deferred|tds|tcs|deducted|collected') AS is_income_tax
          FROM (SELECT c.*, lower(c.name || ' ' || COALESCE(c.subtype, '')) AS label FROM base c) b
    ),
    ln AS (
        -- LEFT JOIN on lines: builders iterates ENTRIES, so an entry with no lines
        -- is still an entry with zero cash and still counts as non-cash excluded.
        --
        -- An OPENING entry (entry_type = 'Opening', or the auto-maintained
        -- family's own source_type = 'Opening' — services/opening_balance_
        -- service.py) is a POSITION, not a period FLOW, and is excluded here —
        -- whole, before any classification runs, never just an equity leg. See
        -- `opening_fold` below for where its bank legs go instead.
        SELECT je.id                             AS entry_id,
               jl.account_id,
               COALESCE(jl.debit_paise, 0)       AS debit_paise,
               COALESCE(jl.credit_paise, 0)      AS credit_paise,
               COALESCE(c.is_bank, false)        AS is_bank,
               COALESCE(c.activity, 'operating') AS activity,
               COALESCE(c.is_income, false)      AS is_income,
               COALESCE(c.is_expense, false)     AS is_expense,
               c.type                            AS acct_type,
               COALESCE(c.is_depreciation, false) AS is_depreciation,
               c.funds,
               COALESCE(c.is_income_tax, false)  AS is_income_tax,
               (jl.id IS NOT NULL)               AS is_line,
               COALESCE(je.source_type = 'asset_valuation', false) AS is_value_change
          FROM public.journal_entries je
          LEFT JOIN public.journal_lines jl ON jl.journal_entry_id = je.id
          LEFT JOIN cls c ON c.id = jl.account_id
         WHERE je.firm_id = p_firm
           AND je.client_id = p_client
           AND je.is_posted
           AND je.deleted_at IS NULL
           AND je.entry_date BETWEEN p_start AND p_end
           AND je.entry_type <> 'Opening'
           AND COALESCE(je.source_type, '') <> 'Opening'
    ),
    ent AS (
        -- ONE pass over the lines, and everything later that is a sum comes from this one row per entry. Until migration 858
        -- `nonop` and `recon` each joined the lines back to their entries, which was two more passes over the whole ledger.
        -- Every amount below is credit less debit, so it is the cash that leg brought in.
        SELECT l.entry_id,
               COALESCE(SUM(CASE WHEN l.is_bank THEN l.debit_paise - l.credit_paise END), 0)::bigint AS cash,
               COALESCE(bool_or(l.is_leg AND l.funds IS NULL AND l.activity = 'investing'), false) AS has_investing,
               COALESCE(bool_or(l.is_leg AND l.funds IS NULL AND l.activity = 'financing'), false) AS has_financing,
               COALESCE(bool_or(l.is_leg AND l.funds IS NOT NULL), false)       AS has_funds,
               COALESCE(bool_or(l.is_leg AND l.acct_type = 'Equity'), false)    AS has_equity,
               bool_or(l.is_value_change)                                       AS is_value_change,
               COALESCE(SUM(l.amount) FILTER (WHERE l.is_leg AND l.is_pl), 0)::bigint                      AS profit,
               COALESCE(-SUM(l.amount) FILTER (WHERE l.is_leg AND l.is_depreciation), 0)::bigint           AS depreciation,
               COALESCE(SUM(l.amount) FILTER (WHERE l.is_leg AND l.is_pl AND l.funds IS NULL), 0)::bigint  AS plain_profit,
               COALESCE(SUM(l.amount) FILTER (WHERE l.is_leg AND NOT l.is_pl AND l.funds IS NULL
                                                AND l.activity = 'operating'), 0)::bigint                  AS working_capital,
               COALESCE(SUM(l.amount) FILTER (WHERE l.is_leg AND NOT l.is_pl
                                                AND (l.funds IS NOT NULL OR l.activity <> 'operating')), 0)::bigint AS other_legs,
               COALESCE(SUM(l.amount) FILTER (WHERE l.is_leg AND l.funds = 'financing'), 0)::bigint        AS interest_paid,
               COALESCE(SUM(l.amount) FILTER (WHERE l.is_leg AND l.funds = 'investing'), 0)::bigint        AS interest_received,
               COALESCE(SUM(l.amount) FILTER (WHERE l.is_leg AND l.is_income_tax), 0)::bigint              AS income_tax
          FROM (SELECT x.*, (x.is_line AND NOT x.is_bank) AS is_leg, (x.is_income OR x.is_expense) AS is_pl,
                       x.credit_paise - x.debit_paise AS amount
                  FROM ln x) l
         GROUP BY l.entry_id
    ),
    reval AS (
        -- The entries by which a foreign-currency BANK balance was restated at a rate, and their reversals. Cash held is worth more or
        -- less; none came in or went out. AS 3 paragraphs 25 and 27: shown on a line of its own, apart from the three activities.
        SELECT f.journal_entry_id AS entry_id FROM public.fx_revaluations f
         WHERE f.firm_id = p_firm AND f.client_id = p_client AND f.item_type = 'bank' AND f.journal_entry_id IS NOT NULL
        UNION
        SELECT f.reversal_entry_id FROM public.fx_revaluations f
         WHERE f.firm_id = p_firm AND f.client_id = p_client AND f.item_type = 'bank' AND f.reversal_entry_id IS NOT NULL
    ),
    ent2 AS (
        -- builders._split_cash, the first half. The entry's cash without its sign, and which activity its main part belongs to:
        -- investing beats financing, so disposal proceeds land in investing with the gain in them.
        SELECT e.*, abs(e.cash) AS size, sign(e.cash)::bigint AS dir,
               (r.entry_id IS NOT NULL) AS is_reval,
               CASE WHEN e.cash = 0 OR r.entry_id IS NOT NULL THEN NULL
                    WHEN e.has_investing THEN 'investing'
                    WHEN e.has_financing THEN 'financing' END AS main
          FROM ent e LEFT JOIN reval r ON r.entry_id = e.entry_id
    ),
    ent3 AS (
        -- The operating part: the legs that are neither fixed assets, funds nor interest, as far as they moved cash the way the entry
        -- did. GST paid with a machine, or a cost paid with an instalment's interest. A leg the other way (tax withheld, an amount still
        -- owed) moved no cash and takes none.
        SELECT e.*,
               CASE WHEN e.is_reval THEN 0
                    WHEN e.main IS NULL AND NOT e.has_funds THEN e.size
                    ELSE GREATEST(0, LEAST(e.size, e.dir * (e.working_capital
                                                            + CASE WHEN e.main IS NULL THEN e.plain_profit ELSE 0 END)))
               END AS op_size
          FROM ent2 e
    ),
    ent4 AS (
        SELECT e.*, CASE WHEN e.is_reval THEN 0 ELSE GREATEST(0, LEAST(e.size - e.op_size, e.dir * e.interest_paid)) END AS paid_size
          FROM ent3 e
    ),
    ent5 AS (
        SELECT e.*, CASE WHEN e.is_reval THEN 0
                         ELSE GREATEST(0, LEAST(e.size - e.op_size - e.paid_size, e.dir * e.interest_received)) END AS received_size
          FROM ent4 e
    ),
    -- What part of a purchase bill's price became a fixed asset, read from the ledger: the investing legs of the bill's own entry, and of
    -- the entry that moved its cost to an asset or to work in progress recorded from that bill. AS 3 paragraph 15(a): cash paid to acquire
    -- fixed assets is investing, and a supplier's bill is paid later than it is booked, out of Trade Payables.
    cap_entries AS (
        SELECT f.purchase_bill_id AS bill_id, f.journal_entry_id AS entry_id
          FROM public.fixed_assets f
         WHERE f.firm_id = p_firm AND f.client_id = p_client AND f.acquisition_mode = 'from_bill'
           AND f.purchase_bill_id IS NOT NULL AND f.journal_entry_id IS NOT NULL AND f.deleted_at IS NULL
        UNION
        SELECT w.purchase_bill_id, w.journal_entry_id
          FROM public.cwip_additions w
         WHERE w.firm_id = p_firm AND w.client_id = p_client AND w.acquisition_mode = 'from_bill'
           AND w.purchase_bill_id IS NOT NULL AND w.journal_entry_id IS NOT NULL AND w.deleted_at IS NULL
        UNION
        SELECT b.id, b.journal_entry_id
          FROM cls c
          JOIN public.journal_lines jl ON jl.account_id = c.id
          JOIN public.purchase_bills b ON b.journal_entry_id = jl.journal_entry_id
         WHERE c.activity = 'investing' AND c.funds IS NULL AND NOT c.is_bank
           AND b.firm_id = p_firm AND b.client_id = p_client
    ),
    cap AS MATERIALIZED (
        SELECT k.bill_id, jl.account_id, SUM(jl.debit_paise - jl.credit_paise) AS cost
          FROM cap_entries k
          JOIN public.journal_lines jl ON jl.journal_entry_id = k.entry_id
          JOIN cls c ON c.id = jl.account_id AND c.activity = 'investing' AND c.funds IS NULL AND NOT c.is_bank
         GROUP BY k.bill_id, jl.account_id
        HAVING SUM(jl.debit_paise - jl.credit_paise) > 0
    ),
    cap_bill AS (
        SELECT t.bill_id, GREATEST(COALESCE(b.total_paise, 0), t.cost) AS price
          FROM (SELECT bill_id, SUM(cost) AS cost FROM cap GROUP BY bill_id) t
          JOIN public.purchase_bills b ON b.id = t.bill_id
    ),
    settled AS (
        -- Both shapes a payment records its bills in: an allocation row for each, or the one bill named on the payment itself. A payment
        -- since reversed paid for nothing, and its entry and the reversal both stay operating. `amount_paise` holds the tax withheld at
        -- the payment, so with the discount it is what was taken off Trade Payables.
        SELECT p.journal_entry_id AS entry_id, a.purchase_bill_id AS bill_id, a.allocated_paise AS paise,
               GREATEST(p.amount_paise + COALESCE(p.discount_paise, 0),
                        SUM(a.allocated_paise) OVER (PARTITION BY p.id)) AS whole
          FROM public.purchase_payments p
          JOIN public.purchase_payment_allocations a ON a.purchase_payment_id = p.id AND NOT COALESCE(a.is_voided, false)
         WHERE p.firm_id = p_firm AND p.client_id = p_client AND NOT COALESCE(p.is_reversed, false)
        UNION ALL
        SELECT p.journal_entry_id, p.purchase_bill_id, 1, 1
          FROM public.purchase_payments p
         WHERE p.firm_id = p_firm AND p.client_id = p_client AND NOT COALESCE(p.is_reversed, false)
           AND p.purchase_bill_id IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM public.purchase_payment_allocations a
                            WHERE a.purchase_payment_id = p.id AND NOT COALESCE(a.is_voided, false))
    ),
    paid_for AS MATERIALIZED (
        -- builders._paid_for_assets: the bill's share of the payment, then the asset's share of the bill, in whole paise.
        SELECT e.entry_id, c.account_id,
               SUM(div(e.size::numeric * s.paise * c.cost, s.whole::numeric * b.price))::bigint AS paid
          FROM settled s
          JOIN cap_bill b ON b.bill_id = s.bill_id
          JOIN cap c      ON c.bill_id = s.bill_id
          JOIN ent5 e     ON e.entry_id = s.entry_id
         WHERE e.cash < 0 AND e.main IS NULL AND NOT e.has_funds AND NOT e.is_reval
           AND s.whole > 0 AND b.price > 0
         GROUP BY e.entry_id, c.account_id
    ),
    split AS (
        -- builders._split_cash, the second half: one row per entry, signed again. What is left after the operating part and the interest
        -- is the main part; an entry with none, which only an entry that does not balance can leave, keeps it in operating.
        SELECT e.*,
               e.dir * (e.op_size - COALESCE(p.paid, 0)
                        + CASE WHEN e.main IS NULL AND NOT e.is_reval
                               THEN e.size - e.op_size - e.paid_size - e.received_size ELSE 0 END) AS operating,
               e.dir * CASE WHEN e.main IS NOT NULL THEN e.size - e.op_size - e.paid_size - e.received_size ELSE 0 END AS main_cash,
               e.dir * e.paid_size     AS paid_cash,
               e.dir * e.received_size AS received_cash,
               CASE WHEN e.is_reval THEN e.cash ELSE 0 END AS exchange,
               COALESCE(p.paid, 0)     AS paid_for_assets
          FROM ent5 e
          LEFT JOIN (SELECT entry_id, SUM(paid)::bigint AS paid FROM paid_for GROUP BY entry_id) p ON p.entry_id = e.entry_id
    ),
    totals AS (
        SELECT COALESCE(SUM(cash), 0)      AS total_cash,
               COALESCE(SUM(operating), 0) AS operating_cash,
               COALESCE(SUM(CASE WHEN main = 'investing' THEN main_cash ELSE 0 END + received_cash - paid_for_assets), 0) AS investing_cash,
               COALESCE(SUM(CASE WHEN main = 'financing' THEN main_cash ELSE 0 END + paid_cash), 0) AS financing_cash,
               COALESCE(SUM(exchange), 0)  AS exchange_effect,
               COALESCE(SUM(dir * GREATEST(0, LEAST(op_size, dir * income_tax))), 0) AS income_tax_paid,
               COUNT(*) FILTER (WHERE cash = 0) AS non_cash_count
          FROM split
    ),
    nonop AS (
        -- Income and expense whose cash is under investing or financing: a gain or loss inside such an entry, and interest and dividends.
        SELECT COALESCE(SUM((e.profit - e.plain_profit) + CASE WHEN e.main IS NOT NULL THEN e.plain_profit ELSE 0 END), 0)
                 AS non_operating_pl
          FROM split e
         WHERE e.cash <> 0 AND NOT e.is_reval
    ),
    recon AS (
        -- A NON-CASH entry touching equity is skipped WHOLE — the year-end close,
        -- reserve transfers, or any other equity-only journal not tagged
        -- entry_type = 'Opening' above (migration 276). An OPENING entry never
        -- reaches here at all now — it was excluded from `ln` in full, cash legs
        -- included — so this guard is scoped to the case 276 fixed and no wider.
        --
        -- `other_items` is what AS 3 paragraph 20(b) and (c) adjusts for besides depreciation: a fixed asset or a loan that moved without
        -- cash (paragraph 40), and the cash paid for assets bought on credit. It is added up from the legs that are NOT operating, so
        -- the tie-out below still compares two different sums, and an entry that does not balance still fails it.
        SELECT COALESCE(SUM(e.profit), 0)          AS net_profit,
               COALESCE(SUM(e.depreciation), 0)    AS depreciation,
               COALESCE(SUM(e.working_capital), 0) AS working_capital,
               COALESCE(SUM(e.other_legs
                            + CASE WHEN e.cash <> 0 AND NOT e.is_reval
                                   THEN (e.profit - e.plain_profit) + CASE WHEN e.main IS NOT NULL THEN e.plain_profit ELSE 0 END
                                   ELSE 0 END
                            - (e.cash - e.operating) - e.depreciation), 0) AS other_items
          FROM split e
         WHERE NOT (e.cash = 0 AND e.has_equity AND NOT e.is_value_change)
    ),
    -- Opening and closing cash are computed INDEPENDENTLY of the sections above, so
    -- the reconciliation stays a real check rather than a tautology
    -- (service._cash_balance): the bank accounts' own movement through a date. The
    -- cash legs of an OPENING entry dated INSIDE the window, which `ln` excluded,
    -- belong to the opening figure too (migration 434): they are a position brought
    -- forward, not a flow. Everything read here is dated on or before p_end, so
    -- "before the window, or an opening entry" is exactly that. The closing figure
    -- sums every bank leg through p_end and so already carries that cash.
    bal AS (
        SELECT COALESCE(SUM(jl.debit_paise - jl.credit_paise)
                        FILTER (WHERE je.entry_date < p_start
                                   OR je.entry_type = 'Opening'
                                   OR je.source_type = 'Opening'), 0)    AS opening_cash,
               COALESCE(SUM(jl.debit_paise - jl.credit_paise), 0)        AS closing_cash
          FROM public.journal_entries je
          JOIN public.journal_lines jl ON jl.journal_entry_id = je.id
          JOIN cls c ON c.id = jl.account_id AND c.is_bank
         WHERE je.firm_id = p_firm AND je.client_id = p_client
           AND je.is_posted AND je.deleted_at IS NULL
           AND je.entry_date <= p_end
    ),
    attr AS (
        -- builders._row_account: a part of an entry's cash is shown against the most material ledger of its own kind. Ties break on
        -- account_id DESC, matching Python. A leg is of one kind only (interest paid, interest or dividends received, or the entry's
        -- main part), so one pass over the lines finds all three.
        SELECT DISTINCT ON (l.entry_id, COALESCE(l.funds, 'main'))
               l.account_id,
               COALESCE(l.funds, e.main) AS activity,
               CASE l.funds WHEN 'financing' THEN e.paid_cash WHEN 'investing' THEN e.received_cash ELSE e.main_cash END AS cash
          FROM split e JOIN ln l ON l.entry_id = e.entry_id
         WHERE (e.main IS NOT NULL OR (e.has_funds AND e.cash <> 0 AND NOT e.is_reval))
           AND l.is_line AND NOT l.is_bank
           AND (l.funds IS NOT NULL OR l.activity = e.main)
         ORDER BY l.entry_id, COALESCE(l.funds, 'main'), (l.debit_paise + l.credit_paise) DESC, l.account_id DESC
    ),
    sect AS (
        SELECT t.activity, a.code,
               jsonb_build_object(
                 'account_id', t.account_id, 'account_code', a.code,
                 'account_name', a.name, 'account_type', a.type,
                 'account_subtype', a.subtype, 'amount_paise', t.amount
               ) AS row
          FROM (SELECT activity, account_id, SUM(cash) AS amount
                  FROM (SELECT account_id, activity, cash FROM attr
                        UNION ALL SELECT account_id, 'investing', -paid FROM paid_for) x
                 GROUP BY activity, account_id) t
          JOIN cls a ON a.id = t.account_id
         WHERE t.amount <> 0
    ),
    -- COLLATE "C" is byte order, which is what Python's list.sort() on the code
    -- string does. A locale collation would order differently.
    inv AS (SELECT COALESCE(jsonb_agg(row ORDER BY code COLLATE "C", (row->>'account_name') COLLATE "C"), '[]'::jsonb) AS lines
              FROM sect WHERE activity = 'investing'),
    fin AS (SELECT COALESCE(jsonb_agg(row ORDER BY code COLLATE "C", (row->>'account_name') COLLATE "C"), '[]'::jsonb) AS lines
              FROM sect WHERE activity = 'financing'),
    op_lines AS (
        SELECT jsonb_agg(x.row ORDER BY x.ord) AS lines FROM (
            SELECT 1 AS ord, jsonb_build_object(
                     'account_id', '__net_profit__', 'account_code', '',
                     'account_name', 'Net profit for the period', 'account_type', '',
                     'account_subtype', NULL, 'amount_paise', r.net_profit) AS row
              FROM recon r
            UNION ALL
            SELECT 2, jsonb_build_object(
                     'account_id', '__noncash__', 'account_code', '',
                     'account_name', 'Add back: depreciation & non-operating items',
                     'account_type', '', 'account_subtype', NULL,
                     'amount_paise', r.depreciation - n.non_operating_pl)
              FROM recon r, nonop n WHERE (r.depreciation - n.non_operating_pl) <> 0
            UNION ALL
            SELECT 3, jsonb_build_object(
                     'account_id', '__wc__', 'account_code', '',
                     'account_name', 'Changes in working capital', 'account_type', '',
                     'account_subtype', NULL, 'amount_paise', r.working_capital)
              FROM recon r WHERE r.working_capital <> 0
            UNION ALL
            SELECT 4, jsonb_build_object(
                     'account_id', '__other__', 'account_code', '',
                     'account_name', 'Fixed assets, loans and interest not settled in cash', 'account_type', '',
                     'account_subtype', NULL, 'amount_paise', r.other_items)
              FROM recon r WHERE r.other_items <> 0
        ) x
    ),
    calc AS (
        SELECT t.*, n.non_operating_pl, r.net_profit, r.depreciation, r.working_capital, r.other_items,
               b.opening_cash, b.closing_cash,
               ((r.net_profit - n.non_operating_pl) + r.depreciation + r.working_capital + r.other_items)
                 = t.operating_cash                                          AS op_reconciles,
               t.operating_cash + t.investing_cash + t.financing_cash
                 + t.exchange_effect                                         AS net_change
          FROM totals t, nonop n, recon r, bal b
    )
    SELECT jsonb_build_object(
        'start_date', to_char(p_start, 'YYYY-MM-DD'),
        'end_date',   to_char(p_end,   'YYYY-MM-DD'),
        'operating',  jsonb_build_object('label', 'Cash from Operating Activities',
                                         'lines', o.lines, 'total_paise', c.operating_cash),
        'investing',  jsonb_build_object('label', 'Cash from Investing Activities',
                                         'lines', i.lines, 'total_paise', c.investing_cash),
        'financing',  jsonb_build_object('label', 'Cash from Financing Activities',
                                         'lines', f.lines, 'total_paise', c.financing_cash),
        'exchange_effect_paise', c.exchange_effect,
        'income_tax_paid_paise', c.income_tax_paid,
        'net_change_paise',   c.net_change,
        'opening_cash_paise', c.opening_cash,
        'closing_cash_paise', c.closing_cash,
        'reconciles', (c.net_change = c.total_cash)
                  AND ((c.closing_cash - c.opening_cash) = c.net_change)
                  AND c.op_reconciles,
        'non_cash_excluded_count', c.non_cash_count,
        'operating_reconciliation', jsonb_build_object(
            'net_profit_paise',             c.net_profit,
            'non_operating_adjust_paise',   -c.non_operating_pl,
            'depreciation_addback_paise',   c.depreciation,
            'working_capital_change_paise', c.working_capital,
            'other_items_paise',            c.other_items,
            'net_cash_operating_paise',     c.operating_cash,
            'ties_out',                     c.op_reconciles
        )
    )
      FROM calc c, op_lines o, inv i, fin f
    ) INTO v_out;

    RETURN v_out;
END
$fn$;

COMMENT ON FUNCTION public.cash_flow_report(uuid, uuid, date, date) IS
    'AS-3 cash flow statement (indirect), computed in the database. SECURITY DEFINER with journal_entries/journal_lines RLS restated in the body. An Opening entry is a position '
    'and is counted in opening cash (434); the lines are totalled in one pass (858); a revaluation or impairment of fixed assets moves no cash and its profit or loss is still in '
    'the net profit the working starts from (1002). Held identical to domain/reporting/cash_flow.cash_flow by tests/test_cash_flow_sql_parity_pg.py. '
    'Migrations 277, 279, 434, 858, 867, 881, 1002.';

COMMIT;
