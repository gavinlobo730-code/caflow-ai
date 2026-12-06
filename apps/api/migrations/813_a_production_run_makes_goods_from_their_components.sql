-- Migration 813: a production run makes goods from their components (POST-B-217, the third slice of manufacturing).
--
-- ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
-- WHAT THIS IS FOR
-- ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
-- Migration 812 let a client keep a recipe (a bill of materials) for a finished good. This is the voucher that uses one: a
-- production run takes components out of stock and puts the finished good into stock, on a date, as one document.
--
-- WHAT THE RUN COSTS (AS 2, as the Companies (Accounting Standards) Rules 2021 print it)
--   * Paragraph 6: the cost of inventories comprises costs of purchase, costs of conversion and other costs incurred in bringing
--     them to their present location and condition. The components are taken out of stock at the client's own cost formula
--     (paragraph 16, FIFO or weighted average, the formula every other issue in these books is priced on), and that value goes
--     into the finished good.
--   * Paragraphs 8 and 9: the costs of conversion (direct labour, and a systematic allocation of fixed and variable production
--     overheads, the fixed ones on the normal capacity of the facilities). How much of them a run absorbs is the CA's judgement
--     and is RECORDED on the run, line by line, each naming the expense account the cost was first booked to. Nothing here
--     computes an allocation.
--   * Paragraph 13: abnormal wasted materials, labour or other production costs are excluded from cost. They are not a line of
--     this voucher: a quantity lost abnormally is written off through the stock adjustment that already exists, so it never
--     enters the finished good's cost.
--   * Paragraph 10 (joint products, by-products and scrap) is not modelled in this slice: a run makes one finished item.
--
-- THE TABLES
--   `production_vouchers`: one row per run: its number (PRD-0001, a series per client), date, the recipe it followed (if any),
--   the finished item and quantity made, and its state: draft (editable), posting (stock movement began and did not finish; the
--   API finishes it on request and moves nothing twice), posted, reversing (a reversal began and did not finish; finished the same
--   way) and reversed. A reversal says why, who and when, and records its own movements and its own journal. After posting the row records the value of the components
--   consumed, the conversion absorbed, the value of the goods made, the output movement and the journal.
--   `production_voucher_components`: the components consumed, in the order written, one line per item, each quantity in the
--   item's stock unit; at posting, the value its stock movement took and that movement's id.
--   `production_voucher_costs`: the conversion costs absorbed, each an amount in paise against the expense account it was
--   booked to. At posting the journal debits Inventory and credits each of these accounts.
--
-- WHY THE COMPONENTS' VALUE POSTS NO JOURNAL. Components and finished goods are both carried on the Inventory control account,
-- so moving value from one to the other leaves the account where it was, as a godown transfer does. The stock ledger records
-- both movements; the general ledger moves by exactly the conversion absorbed, which is the journal. The Inventory account and
-- the stock ledger therefore still tie: Σ value_delta of the run = − components + (components + conversion) = conversion.
--
-- THE THREE NEW MOVEMENT KINDS. `production_consumption` (a component out, priced on the client's formula),
-- `production_output` (the finished good in, at the run's cost) and `production_reversal` (a run undone: the finished good out at
-- exactly the value it came in at, and each component back at exactly the value it went out at, so the run and its reversal net
-- to nothing in both ledgers) join the stock ledger's list.
--
-- INTEGRITY
--   * Every item a run names is its own client's GOODS, and a component is never the finished item (a trigger, as on 812's
--     recipes). A run's recipe is its own client's (composite key).
--   * A conversion cost's account is one of the firm's accounts, the client's own or a firm-level one (migration 570's guard).
--   * Quantities NUMERIC(10,3) and positive; amounts in paise and positive; one line per component; numbers unique per client.
--   * An item or an account a run names cannot be deleted from under it.
--
-- SECURITY, the shape of 812: row security on, nothing granted to the signed-in or anonymous roles, the service role's four,
-- every client-table policy as the second lock, the member and client guards, the change-log trigger; the API writes through the
-- privileged client that names the acting person. `save_production_voucher` writes a draft and its lines in one transaction and
-- only the service role may call it.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

-- ── The stock ledger learns the two kinds ────────────────────────────────────────────────────────────────────────────────
ALTER TABLE public.inventory_stock_ledger
  DROP CONSTRAINT IF EXISTS inventory_stock_ledger_movement_type_check;
ALTER TABLE public.inventory_stock_ledger
  ADD CONSTRAINT inventory_stock_ledger_movement_type_check
    CHECK (movement_type IN
      ('opening', 'purchase', 'sale', 'sale_reversal', 'purchase_reversal',
       'adjustment', 'sale_return', 'purchase_return', 'nrv_writedown',
       'transfer', 'production_consumption', 'production_output', 'production_reversal'));

-- ── The run ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS public.production_vouchers (
    id                       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id                  UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id                UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    voucher_no               TEXT NOT NULL,
    production_date          DATE NOT NULL,
    bill_of_materials_id     UUID,
    finished_item_id         UUID NOT NULL REFERENCES public.service_catalogue(id) ON DELETE RESTRICT,
    quantity_produced        NUMERIC(10,3) NOT NULL,
    status                   TEXT NOT NULL DEFAULT 'draft',
    components_value_paise   BIGINT,
    conversion_paise         BIGINT NOT NULL DEFAULT 0,
    output_value_paise       BIGINT,
    output_movement_id       UUID,
    journal_entry_id         UUID REFERENCES public.journal_entries(id) ON DELETE SET NULL,
    posting_stopped          TEXT,
    notes                    TEXT,
    created_by               UUID REFERENCES public.users(id) ON DELETE SET NULL,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by               UUID REFERENCES public.users(id) ON DELETE SET NULL,
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    posted_by                UUID REFERENCES public.users(id) ON DELETE SET NULL,
    posted_at                TIMESTAMPTZ,
    reversal_reason          TEXT,
    reversal_output_movement_id UUID,
    reversal_journal_entry_id UUID REFERENCES public.journal_entries(id) ON DELETE SET NULL,
    reversed_by              UUID REFERENCES public.users(id) ON DELETE SET NULL,
    reversed_at              TIMESTAMPTZ,
    CONSTRAINT production_vouchers_id_client_key UNIQUE (id, client_id),
    CONSTRAINT production_vouchers_number_per_client UNIQUE (firm_id, client_id, voucher_no),
    CONSTRAINT production_vouchers_recipe_fk
        FOREIGN KEY (bill_of_materials_id, client_id) REFERENCES public.bills_of_materials(id, client_id) ON DELETE RESTRICT,
    CONSTRAINT production_vouchers_number_present CHECK (btrim(voucher_no) <> '' AND char_length(voucher_no) <= 40),
    CONSTRAINT production_vouchers_quantity_positive CHECK (quantity_produced > 0),
    CONSTRAINT production_vouchers_status_known CHECK (status IN ('draft', 'posting', 'posted', 'reversing', 'reversed')),
    CONSTRAINT production_vouchers_conversion_not_negative CHECK (conversion_paise >= 0),
    CONSTRAINT production_vouchers_values_not_negative CHECK (
        (components_value_paise IS NULL OR components_value_paise >= 0)
        AND (output_value_paise IS NULL OR output_value_paise >= 0)),
    CONSTRAINT production_vouchers_posted_says_when CHECK (status NOT IN ('posted', 'reversing', 'reversed')
                                                        OR (posted_at IS NOT NULL AND output_value_paise IS NOT NULL)),
    CONSTRAINT production_vouchers_reversal_says_why CHECK (status NOT IN ('reversing', 'reversed')
                                                        OR (reversal_reason IS NOT NULL AND btrim(reversal_reason) <> '')),
    CONSTRAINT production_vouchers_reversed_says_when CHECK (status <> 'reversed' OR reversed_at IS NOT NULL),
    CONSTRAINT production_vouchers_notes_bounded CHECK (notes IS NULL OR char_length(notes) <= 2000)
);

CREATE INDEX IF NOT EXISTS idx_production_vouchers_list
    ON public.production_vouchers (firm_id, client_id, production_date DESC, id);
CREATE INDEX IF NOT EXISTS idx_production_vouchers_finished_item
    ON public.production_vouchers (finished_item_id);
CREATE INDEX IF NOT EXISTS idx_production_vouchers_recipe
    ON public.production_vouchers (bill_of_materials_id) WHERE bill_of_materials_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS public.production_voucher_components (
    id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id                UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id              UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    production_voucher_id  UUID NOT NULL,
    line_no                INTEGER NOT NULL,
    component_item_id      UUID NOT NULL REFERENCES public.service_catalogue(id) ON DELETE RESTRICT,
    quantity               NUMERIC(10,3) NOT NULL,
    value_paise            BIGINT,
    movement_id            UUID,
    reversal_movement_id   UUID,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT production_voucher_components_voucher_fk
        FOREIGN KEY (production_voucher_id, client_id) REFERENCES public.production_vouchers(id, client_id) ON DELETE CASCADE,
    CONSTRAINT production_voucher_components_line_no_range CHECK (line_no BETWEEN 1 AND 500),
    CONSTRAINT production_voucher_components_quantity_positive CHECK (quantity > 0),
    CONSTRAINT production_voucher_components_value_not_negative CHECK (value_paise IS NULL OR value_paise >= 0),
    CONSTRAINT production_voucher_components_one_line_per_position UNIQUE (production_voucher_id, line_no),
    CONSTRAINT production_voucher_components_one_line_per_item UNIQUE (production_voucher_id, component_item_id)
);

CREATE INDEX IF NOT EXISTS idx_production_voucher_components_item
    ON public.production_voucher_components (component_item_id);

CREATE TABLE IF NOT EXISTS public.production_voucher_costs (
    id                     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id                UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id              UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    production_voucher_id  UUID NOT NULL,
    line_no                INTEGER NOT NULL,
    account_id             UUID NOT NULL REFERENCES public.chart_of_accounts(id) ON DELETE RESTRICT,
    description            TEXT NOT NULL,
    amount_paise           BIGINT NOT NULL,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT production_voucher_costs_voucher_fk
        FOREIGN KEY (production_voucher_id, client_id) REFERENCES public.production_vouchers(id, client_id) ON DELETE CASCADE,
    CONSTRAINT production_voucher_costs_line_no_range CHECK (line_no BETWEEN 1 AND 50),
    CONSTRAINT production_voucher_costs_amount_positive CHECK (amount_paise > 0),
    CONSTRAINT production_voucher_costs_description_present CHECK (btrim(description) <> '' AND char_length(description) <= 200),
    CONSTRAINT production_voucher_costs_one_line_per_position UNIQUE (production_voucher_id, line_no)
);

CREATE INDEX IF NOT EXISTS idx_production_voucher_costs_account
    ON public.production_voucher_costs (account_id);

COMMENT ON TABLE public.production_vouchers IS
  'POST-B-217, migration 813. A production run: components out of stock at the client''s cost formula (AS-2 paragraph 16), the '
  'finished good in at their value plus the conversion costs the CA records (paragraphs 6, 8, 9). draft, posting (began and did '
  'not finish; finished on request, nothing moved twice), posted, reversing (the same, for a reversal) or reversed (undone at '
  'exactly the values it moved, with its reason, who and when).';
COMMENT ON TABLE public.production_voucher_components IS
  'POST-B-217, migration 813. A component a run consumes, in its stock unit; at posting, the value its movement took and the '
  'movement''s id.';
COMMENT ON TABLE public.production_voucher_costs IS
  'POST-B-217, migration 813. A conversion cost a run absorbs (AS-2 paragraphs 8 and 9): an amount against the expense account it '
  'was booked to. The posting journal debits Inventory and credits this account.';

-- ── What a run names is its own client's ─────────────────────────────────────────────────────────────────────────────────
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

REVOKE ALL ON FUNCTION public.production_items_are_the_clients_goods() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS production_vouchers_items_are_the_clients_goods ON public.production_vouchers;
CREATE TRIGGER production_vouchers_items_are_the_clients_goods
    BEFORE INSERT OR UPDATE OF finished_item_id, firm_id, client_id ON public.production_vouchers
    FOR EACH ROW EXECUTE FUNCTION public.production_items_are_the_clients_goods();

DROP TRIGGER IF EXISTS production_voucher_components_items_are_the_clients_goods ON public.production_voucher_components;
CREATE TRIGGER production_voucher_components_items_are_the_clients_goods
    BEFORE INSERT OR UPDATE OF component_item_id, production_voucher_id, firm_id, client_id ON public.production_voucher_components
    FOR EACH ROW EXECUTE FUNCTION public.production_items_are_the_clients_goods();

-- A conversion cost names a ledger account of its own client or its firm: migration 570's guard, the one every column that names a
-- ledger account carries (`tests/test_570_a_row_names_a_ledger_account_of_its_own_client_pg.py` counts them).
SELECT public.guard_ledger_account('public.production_voucher_costs', 'account_id');

-- ── A draft and its lines are saved in one transaction ───────────────────────────────────────────────────────────────────
-- Creates a draft, or updates a DRAFT of this firm and client (a run that began posting is no longer edited), and replaces its
-- components and costs in the order given; returns the id. `conversion_paise` is the sum of the costs, written here so the row
-- cannot disagree with its own lines. The API has already said every refusal it can in words.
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

COMMENT ON FUNCTION public.save_production_voucher(uuid, uuid, uuid, text, date, uuid, uuid, numeric, text, jsonb, jsonb, uuid) IS
  'POST-B-217, migration 813. Creates a draft production run, or updates a draft of this firm and client, and replaces its '
  'components and conversion costs in the order given, in one transaction. The service role alone may call it.';

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['production_vouchers', 'production_voucher_components', 'production_voucher_costs'] LOOP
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
        RAISE EXCEPTION 'migration 813: a signed-in or anonymous role still reaches %', t;
    END IF;
    END LOOP;
END $$;

-- The policies above are made in a loop, so their names are declared here for the guard that compares the migrations with
-- production (`tests/test_guards_match_production_pg.py`), which treats a policy a newer migration creates as on its way:
-- guards in flight: policies named like ^production_vouchers_
-- guards in flight: policies named like ^production_voucher_components_
-- guards in flight: policies named like ^production_voucher_costs_

COMMIT;
