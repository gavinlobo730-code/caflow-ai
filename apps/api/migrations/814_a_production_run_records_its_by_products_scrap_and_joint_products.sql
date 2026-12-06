-- Migration 814: a production run records its by-products, scrap and joint products (POST-B-217).
--
-- WHAT AS 2 SAYS (paragraph 10, as the Companies (Accounting Standards) Rules 2021 print it)
--   "A production process may result in more than one product being produced simultaneously. This is the case, for example, when
--   joint products are produced or when there is a main product and a by-product. When the costs of conversion of each product are
--   not separately identifiable, they are allocated between the products on a rational and consistent basis. ... Most by-products as
--   well as scrap or waste materials, by their nature, are immaterial. When this is the case, they are often measured at net
--   realisable value and this value is deducted from the cost of the main product."
--
-- WHAT THIS DOES
--   `production_voucher_outputs`: the other things a run makes, beside its finished item: a by-product, scrap or a joint product,
--   each with a quantity and the VALUE THE CA STATES for it and how it was arrived at (`basis`): the net realisable value of a
--   by-product or of scrap, or the share of the run's cost a joint product takes on the CA's rational and consistent basis. The
--   product computes neither: a net realisable value is an estimate about a market (paragraph 3.2), and the allocation basis is the
--   enterprise's policy. At posting each one comes into stock at its stated value, and the run's finished item takes what is left of
--   the components and the conversion, which is paragraph 10's "deducted from the cost of the main product". The values together
--   never exceed the run's cost: the API refuses it before the first movement.
--   `production_vouchers.other_outputs_value_paise`: at posting, the sum of those values, so the run's row says how its cost was
--   divided (components + conversion = finished item + other outputs).
--
-- THE TWO FUNCTIONS MIGRATION 813 DEFINED ARE RESTATED HERE, each from 813's body (the last to define them):
--   * `production_items_are_the_clients_goods` also guards an output line (the client's goods, never the run's finished item, never
--     one of its components) and a component line (never one of its outputs), so an item cannot be both used and made by a run;
--   * `save_production_voucher` takes the outputs too and replaces them with the rest of the draft. Its argument list changes, so
--     813's version is dropped first: two versions of one name would leave the API's named-argument call ambiguous.
--
-- SECURITY, the shape of 813: row security on, nothing granted to the signed-in or anonymous roles, the service role's four, every
-- client-table policy, the member and client guards and the change-log trigger; the save is the service role's alone.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.production_vouchers
    ADD COLUMN IF NOT EXISTS other_outputs_value_paise BIGINT;
ALTER TABLE public.production_vouchers
    DROP CONSTRAINT IF EXISTS production_vouchers_other_outputs_not_negative;
ALTER TABLE public.production_vouchers
    ADD CONSTRAINT production_vouchers_other_outputs_not_negative
        CHECK (other_outputs_value_paise IS NULL OR other_outputs_value_paise >= 0);

CREATE TABLE IF NOT EXISTS public.production_voucher_outputs (
    id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id                UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id              UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    production_voucher_id  UUID NOT NULL,
    line_no                INTEGER NOT NULL,
    output_item_id         UUID NOT NULL REFERENCES public.service_catalogue(id) ON DELETE RESTRICT,
    kind                   TEXT NOT NULL,
    quantity               NUMERIC(10,3) NOT NULL,
    value_paise            BIGINT NOT NULL,
    basis                  TEXT NOT NULL,
    movement_id            UUID,
    reversal_movement_id   UUID,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT production_voucher_outputs_voucher_fk
        FOREIGN KEY (production_voucher_id, client_id) REFERENCES public.production_vouchers(id, client_id) ON DELETE CASCADE,
    CONSTRAINT production_voucher_outputs_line_no_range CHECK (line_no BETWEEN 1 AND 50),
    CONSTRAINT production_voucher_outputs_kind_known CHECK (kind IN ('by_product', 'scrap', 'joint_product')),
    CONSTRAINT production_voucher_outputs_quantity_positive CHECK (quantity > 0),
    CONSTRAINT production_voucher_outputs_value_not_negative CHECK (value_paise >= 0),
    CONSTRAINT production_voucher_outputs_basis_present CHECK (btrim(basis) <> '' AND char_length(basis) <= 300),
    CONSTRAINT production_voucher_outputs_one_line_per_position UNIQUE (production_voucher_id, line_no),
    CONSTRAINT production_voucher_outputs_one_line_per_item UNIQUE (production_voucher_id, output_item_id)
);

CREATE INDEX IF NOT EXISTS idx_production_voucher_outputs_item
    ON public.production_voucher_outputs (output_item_id);

COMMENT ON TABLE public.production_voucher_outputs IS
  'POST-B-217, migration 814. A by-product, scrap or joint product a run makes beside its finished item (AS-2 paragraph 10), with '
  'the value the CA states for it and how it was arrived at (net realisable value, or the joint product''s share on the CA''s '
  'basis). At posting it comes into stock at that value and the finished item takes what is left of the run''s cost.';
COMMENT ON COLUMN public.production_vouchers.other_outputs_value_paise IS
  'POST-B-217, migration 814. At posting, the sum of the values stated for the run''s other outputs; the finished item''s value '
  'is the components and the conversion less this.';

-- ── What a run names is its own client's, and an item is used or made by it, not both ───────────────────────────────────
-- Restated from migration 813, the last to define it: the finished item and the component checks are 813's, word for word; the
-- output branch and the component-is-not-an-output check are new.
CREATE OR REPLACE FUNCTION public.production_items_are_the_clients_goods()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_item uuid;
    v_finished uuid;
BEGIN
    IF TG_TABLE_NAME = 'production_vouchers' THEN
        v_item := NEW.finished_item_id;
    ELSIF TG_TABLE_NAME = 'production_voucher_outputs' THEN
        v_item := NEW.output_item_id;
        SELECT p.finished_item_id INTO v_finished
          FROM public.production_vouchers p
         WHERE p.id = NEW.production_voucher_id AND p.client_id = NEW.client_id;
        IF v_finished IS NOT DISTINCT FROM v_item THEN
            RAISE EXCEPTION 'a run''s other output cannot be the item the run makes'
                USING ERRCODE = 'check_violation';
        END IF;
        IF EXISTS (SELECT 1 FROM public.production_voucher_components c
                    WHERE c.production_voucher_id = NEW.production_voucher_id AND c.component_item_id = v_item) THEN
            RAISE EXCEPTION 'a run''s other output cannot be one of its components'
                USING ERRCODE = 'check_violation';
        END IF;
    ELSE
        v_item := NEW.component_item_id;
        SELECT p.finished_item_id INTO v_finished
          FROM public.production_vouchers p
         WHERE p.id = NEW.production_voucher_id AND p.client_id = NEW.client_id;
        IF v_finished IS NOT DISTINCT FROM v_item THEN
            RAISE EXCEPTION 'a run''s component cannot be the item the run makes'
                USING ERRCODE = 'check_violation';
        END IF;
        IF EXISTS (SELECT 1 FROM public.production_voucher_outputs o
                    WHERE o.production_voucher_id = NEW.production_voucher_id AND o.output_item_id = v_item) THEN
            RAISE EXCEPTION 'a run''s component cannot be one of its other outputs'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.service_catalogue c
         WHERE c.id = v_item AND c.firm_id = NEW.firm_id AND c.client_id = NEW.client_id AND c.kind = 'good'
    ) THEN
        RAISE EXCEPTION 'a production run names only goods in its own client''s catalogue (item %)', v_item
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    RETURN NEW;
END
$$;

REVOKE ALL ON FUNCTION public.production_items_are_the_clients_goods() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS production_voucher_outputs_items_are_the_clients_goods ON public.production_voucher_outputs;
CREATE TRIGGER production_voucher_outputs_items_are_the_clients_goods
    BEFORE INSERT OR UPDATE OF output_item_id, production_voucher_id, firm_id, client_id ON public.production_voucher_outputs
    FOR EACH ROW EXECUTE FUNCTION public.production_items_are_the_clients_goods();

-- ── The save takes the outputs ───────────────────────────────────────────────────────────────────────────────────────────
-- Restated from migration 813's body with the outputs added: a draft's outputs are replaced with its components and costs.
DROP FUNCTION IF EXISTS public.save_production_voucher(uuid, uuid, uuid, text, date, uuid, uuid, numeric, text, jsonb, jsonb, uuid);

CREATE OR REPLACE FUNCTION public.save_production_voucher(
    p_firm_id uuid, p_client_id uuid, p_voucher_id uuid, p_voucher_no text, p_production_date date,
    p_bill_of_materials_id uuid, p_finished_item_id uuid, p_quantity_produced numeric, p_notes text,
    p_components jsonb, p_costs jsonb, p_actor uuid, p_outputs jsonb DEFAULT '[]'::jsonb)
RETURNS uuid
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_id uuid;
    v_conversion bigint;
BEGIN
    IF jsonb_typeof(p_components) IS DISTINCT FROM 'array' OR jsonb_array_length(p_components) = 0 THEN
        RAISE EXCEPTION 'run_needs_a_component' USING ERRCODE = 'check_violation';
    END IF;
    IF jsonb_typeof(COALESCE(p_costs, '[]'::jsonb)) IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'run_costs_are_a_list' USING ERRCODE = 'check_violation';
    END IF;
    IF jsonb_typeof(COALESCE(p_outputs, '[]'::jsonb)) IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION 'run_outputs_are_a_list' USING ERRCODE = 'check_violation';
    END IF;
    SELECT COALESCE(sum((c->>'amount_paise')::bigint), 0) INTO v_conversion
      FROM jsonb_array_elements(COALESCE(p_costs, '[]'::jsonb)) AS c;
    IF p_voucher_id IS NULL THEN
        INSERT INTO public.production_vouchers (firm_id, client_id, voucher_no, production_date, bill_of_materials_id,
                                                finished_item_id, quantity_produced, conversion_paise, notes, created_by, updated_by)
        VALUES (p_firm_id, p_client_id, btrim(p_voucher_no), p_production_date, p_bill_of_materials_id, p_finished_item_id,
                p_quantity_produced, v_conversion, NULLIF(btrim(p_notes), ''), p_actor, p_actor)
        RETURNING id INTO v_id;
    ELSE
        UPDATE public.production_vouchers
           SET production_date = p_production_date, bill_of_materials_id = p_bill_of_materials_id,
               finished_item_id = p_finished_item_id, quantity_produced = p_quantity_produced, conversion_paise = v_conversion,
               notes = NULLIF(btrim(p_notes), ''), updated_by = p_actor, updated_at = now()
         WHERE id = p_voucher_id AND firm_id = p_firm_id AND client_id = p_client_id AND status = 'draft'
        RETURNING id INTO v_id;
        IF v_id IS NULL THEN
            RAISE EXCEPTION 'run_not_a_draft' USING ERRCODE = 'no_data_found';
        END IF;
        DELETE FROM public.production_voucher_outputs WHERE production_voucher_id = v_id;
        DELETE FROM public.production_voucher_components WHERE production_voucher_id = v_id;
        DELETE FROM public.production_voucher_costs WHERE production_voucher_id = v_id;
    END IF;
    INSERT INTO public.production_voucher_components (firm_id, client_id, production_voucher_id, line_no, component_item_id, quantity)
    SELECT p_firm_id, p_client_id, v_id, t.n::int, (t.c->>'component_item_id')::uuid, (t.c->>'quantity')::numeric
      FROM jsonb_array_elements(p_components) WITH ORDINALITY AS t(c, n);
    INSERT INTO public.production_voucher_costs (firm_id, client_id, production_voucher_id, line_no, account_id, description,
                                                 amount_paise)
    SELECT p_firm_id, p_client_id, v_id, t.n::int, (t.c->>'account_id')::uuid, btrim(t.c->>'description'),
           (t.c->>'amount_paise')::bigint
      FROM jsonb_array_elements(COALESCE(p_costs, '[]'::jsonb)) WITH ORDINALITY AS t(c, n);
    INSERT INTO public.production_voucher_outputs (firm_id, client_id, production_voucher_id, line_no, output_item_id, kind, quantity,
                                                   value_paise, basis)
    SELECT p_firm_id, p_client_id, v_id, t.n::int, (t.c->>'output_item_id')::uuid, t.c->>'kind', (t.c->>'quantity')::numeric,
           (t.c->>'value_paise')::bigint, btrim(t.c->>'basis')
      FROM jsonb_array_elements(COALESCE(p_outputs, '[]'::jsonb)) WITH ORDINALITY AS t(c, n);
    RETURN v_id;
END
$$;

REVOKE ALL ON FUNCTION public.save_production_voucher(uuid, uuid, uuid, text, date, uuid, uuid, numeric, text, jsonb, jsonb, uuid, jsonb)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.save_production_voucher(uuid, uuid, uuid, text, date, uuid, uuid, numeric, text, jsonb, jsonb, uuid, jsonb)
    TO service_role;

COMMENT ON FUNCTION public.save_production_voucher(uuid, uuid, uuid, text, date, uuid, uuid, numeric, text, jsonb, jsonb, uuid, jsonb) IS
  'POST-B-217, migrations 813 and 814. Creates a draft production run, or updates a draft of this firm and client, and replaces '
  'its components, conversion costs and other outputs in the order given, in one transaction. The service role alone may call it.';

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['production_voucher_outputs'] LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('REVOKE ALL ON public.%I FROM PUBLIC, anon, authenticated', t);
    EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON public.%I TO service_role', t);

    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_firm_isolation', t);
    EXECUTE format('CREATE POLICY %I ON public.%I FOR ALL TO authenticated '
                   'USING (firm_id = (SELECT public.get_my_firm_id())) WITH CHECK (firm_id = (SELECT public.get_my_firm_id()))',
                   t || '_firm_isolation', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_assignment_scope', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR ALL '
                   'USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false)) '
                   'WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))',
                   t || '_assignment_scope', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_internal_partner_only', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR ALL '
                   'USING ((SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text) '
                   'WITH CHECK ((SELECT public.get_my_role()) = ''Partner''::text '
                   'OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)',
                   t || '_internal_partner_only', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_insert', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR INSERT TO authenticated WITH CHECK '
                   '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                   t || '_ro_insert', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_update', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR UPDATE TO authenticated USING '
                   '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false)) '
                   'WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                   t || '_ro_update', t);
    EXECUTE format('DROP POLICY IF EXISTS %I ON public.%I', t || '_ro_delete', t);
    EXECUTE format('CREATE POLICY %I ON public.%I AS RESTRICTIVE FOR DELETE TO authenticated USING '
                   '(COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))',
                   t || '_ro_delete', t);

    PERFORM public.guard_client_firm(format('public.%I', t)::regclass);
    PERFORM public.guard_member_firm(format('public.%I', t)::regclass);

    EXECUTE format('DROP TRIGGER IF EXISTS trg_audit_capture ON public.%I', t);
    EXECUTE format('CREATE TRIGGER trg_audit_capture AFTER INSERT OR UPDATE OR DELETE ON public.%I '
                   'FOR EACH ROW EXECUTE FUNCTION public.audit_capture()', t);

    IF has_table_privilege('authenticated', format('public.%I', t), 'SELECT, INSERT, UPDATE, DELETE')
       OR has_table_privilege('anon', format('public.%I', t), 'SELECT, INSERT, UPDATE, DELETE') THEN
        RAISE EXCEPTION 'migration 814: a signed-in or anonymous role still reaches %', t;
    END IF;
    END LOOP;
END $$;

-- The policies above are made in a loop, so their names are declared here for the guard that compares the migrations with
-- production (`tests/test_guards_match_production_pg.py`), which treats a policy a newer migration creates as on its way:
-- guards in flight: policies named like ^production_voucher_outputs_

COMMIT;
