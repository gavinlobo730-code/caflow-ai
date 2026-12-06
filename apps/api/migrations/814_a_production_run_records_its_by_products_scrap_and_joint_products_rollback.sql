-- Rollback of migration 814. Refused while any run records another output: dropping the table would lose what those runs made and
-- at what value. Puts back migration 813's two function definitions, copied from 813 itself.

BEGIN;

DO $$
BEGIN
    IF to_regclass('public.production_voucher_outputs') IS NOT NULL
       AND EXISTS (SELECT 1 FROM public.production_voucher_outputs) THEN
        RAISE EXCEPTION 'rollback of migration 814 refused: production_voucher_outputs holds outputs';
    END IF;
END $$;

DROP TRIGGER IF EXISTS production_voucher_outputs_items_are_the_clients_goods ON public.production_voucher_outputs;
DROP TABLE IF EXISTS public.production_voucher_outputs;
ALTER TABLE public.production_vouchers DROP CONSTRAINT IF EXISTS production_vouchers_other_outputs_not_negative;
ALTER TABLE public.production_vouchers DROP COLUMN IF EXISTS other_outputs_value_paise;

DROP FUNCTION IF EXISTS public.save_production_voucher(uuid, uuid, uuid, text, date, uuid, uuid, numeric, text, jsonb, jsonb, uuid, jsonb);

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
    ELSE
        v_item := NEW.component_item_id;
        SELECT p.finished_item_id INTO v_finished
          FROM public.production_vouchers p
         WHERE p.id = NEW.production_voucher_id AND p.client_id = NEW.client_id;
        IF v_finished IS NOT DISTINCT FROM v_item THEN
            RAISE EXCEPTION 'a run''s component cannot be the item the run makes'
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

CREATE OR REPLACE FUNCTION public.save_production_voucher(
    p_firm_id uuid, p_client_id uuid, p_voucher_id uuid, p_voucher_no text, p_production_date date,
    p_bill_of_materials_id uuid, p_finished_item_id uuid, p_quantity_produced numeric, p_notes text,
    p_components jsonb, p_costs jsonb, p_actor uuid)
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
    RETURN v_id;
END
$$;

REVOKE ALL ON FUNCTION public.save_production_voucher(uuid, uuid, uuid, text, date, uuid, uuid, numeric, text, jsonb, jsonb, uuid)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.save_production_voucher(uuid, uuid, uuid, text, date, uuid, uuid, numeric, text, jsonb, jsonb, uuid)
    TO service_role;

COMMIT;
