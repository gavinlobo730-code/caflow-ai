-- Migration 812: a finished good has a bill of materials (POST-B-217, the first slice of manufacturing).
--
-- ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
-- WHAT THE OWNER DECIDED
-- ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
-- On 29-11-2026 the owner decided that manufacturing is in scope: a client that makes goods keeps a bill of materials for each
-- thing it makes, and a production voucher consumes the components and produces the finished goods. Until now the inventory
-- had items, godowns, batches and movements, and nothing that said what a finished good is made of.
--
-- ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
-- WHAT THIS DOES
-- ═════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════════
-- `public.bills_of_materials`: one row per recipe a client keeps for a finished good. It names the finished item, a name for the
-- recipe (a client may keep more than one for the same item, as Tally does: "Standard", "Export pack"), and the quantity of the
-- finished item the components make (`output_quantity`, in the item's own stock unit, so a recipe for a batch of 100 kg is
-- written as it is made and not divided down to one unit).
--
-- `public.bill_of_materials_components`: one row per component, in the order the CA wrote them, with the quantity of the
-- component that goes into `output_quantity` of the finished item, in the component's own stock unit. A component appears once
-- in a recipe. A recipe is kept, never deleted: an archived recipe (`archived_at`) is offered for nothing new and stays readable,
-- because the production vouchers of the next slice will name the recipe they followed.
--
-- WHAT IT DOES NOT DO, AND WHY
--   * It values nothing and posts nothing. A recipe is a quantity statement; what a production run costs is decided when it runs,
--     from the client's own cost formula (AS-2 paragraph 16) and the conversion costs recorded on it (AS-2 paragraphs 8 to 10),
--     and that is the production voucher's job, not the recipe's.
--   * It holds no scrap, by-product or joint-product line. AS-2 paragraph 10 allocates the conversion costs of joint products
--     "on a rational and consistent basis", and says an immaterial by-product, scrap or waste is often measured at net
--     realisable value and deducted from the cost of the main product: both are valuations made when production happens, so
--     they belong with the voucher too.
--   * It holds no alternate unit. A quantity is in the item's stock unit (`service_catalogue.unit`), the unit the stock ledger
--     keeps; an alternate unit is converted at the door (migration 409's `units_per_alternate`) if a screen offers one.
--
-- INTEGRITY
--   * Every item a recipe names is the recipe's own client's GOODS (`service_catalogue.kind = 'good'` and the same firm and
--     client), checked by a trigger on both tables, so a recipe cannot name a sibling client's item or a service. The API asks
--     first and says it in words; the trigger is the second lock for a writer that does not come through the API.
--   * A component is never the recipe's own finished item. A loop through other recipes (A is made of B, B is made of A) is the
--     API's to refuse, because it is a walk over every live recipe of the client and a trigger that walked it would run on each
--     component row.
--   * A component row's client is its recipe's (composite key onto `bills_of_materials(id, client_id)`, the shape of migration 459).
--   * Quantities are NUMERIC(10,3), the stock ledger's own type, and strictly positive.
--   * An item named by a recipe cannot be deleted from under it (ON DELETE RESTRICT); the catalogue's "is this item still used?"
--     check names the recipe first, in words.
--
-- SECURITY, the shape of migrations 641, 799 and 801: row security on, nothing granted to the signed-in or anonymous roles (the
-- API reads and writes both tables with its privileged client, naming the firm and the client), the service role's usual four,
-- and the policies every client table carries as the second lock. The members named are the row's own firm's
-- (`guard_member_firm`), and the client is the firm's (`guard_client_firm`). Both tables carry the change-log trigger of migration
-- 111, and the API's writes name the person they are made for (migration 547), so the edit log says who changed a recipe.
--
-- ALSO HERE: THREE COMMENTS RESTATED. Migrations 394, 398 and 408 left database comments citing AS 2 from memory: paragraph 14
-- for the two cost formulas (it is 16), 13 for specific identification (it is 14), and an Ind AS 2 sentence quoted as AS 2's.
-- The code was corrected under POST-A-640 against the Standard as the Companies (Accounting Standards) Rules 2021 print it
-- (docs/compliance/sources/accounting-standards/); an applied migration is never edited, so the comments are restated here.
--
-- ADDITIVE AND IDEMPOTENT. Two new tables, no existing row touched, no policy removed. The rollback drops the two tables and puts
-- the three comments back as they were.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.bills_of_materials (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id           UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id         UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    finished_item_id  UUID NOT NULL REFERENCES public.service_catalogue(id) ON DELETE RESTRICT,
    name              TEXT NOT NULL,
    output_quantity   NUMERIC(10,3) NOT NULL,
    notes             TEXT,
    archived_at       TIMESTAMPTZ,
    archived_by       UUID REFERENCES public.users(id) ON DELETE SET NULL,
    created_by        UUID REFERENCES public.users(id) ON DELETE SET NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by        UUID REFERENCES public.users(id) ON DELETE SET NULL,
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT bills_of_materials_id_client_key UNIQUE (id, client_id),
    CONSTRAINT bills_of_materials_name_present CHECK (btrim(name) <> '' AND char_length(name) <= 120),
    CONSTRAINT bills_of_materials_output_positive CHECK (output_quantity > 0),
    CONSTRAINT bills_of_materials_notes_bounded CHECK (notes IS NULL OR char_length(notes) <= 2000),
    CONSTRAINT bills_of_materials_archive_says_when CHECK (archived_by IS NULL OR archived_at IS NOT NULL)
);

-- One live recipe of a name per finished item, without regard to case or spacing. An archived one frees its name.
CREATE UNIQUE INDEX IF NOT EXISTS uq_bills_of_materials_live_name
    ON public.bills_of_materials (client_id, finished_item_id, lower(btrim(name)))
    WHERE archived_at IS NULL;

CREATE INDEX IF NOT EXISTS idx_bills_of_materials_list
    ON public.bills_of_materials (firm_id, client_id, created_at DESC, id);

CREATE INDEX IF NOT EXISTS idx_bills_of_materials_finished_item
    ON public.bills_of_materials (finished_item_id);

CREATE TABLE IF NOT EXISTS public.bill_of_materials_components (
    id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id               UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id             UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    bill_of_materials_id  UUID NOT NULL,
    line_no               INTEGER NOT NULL,
    component_item_id     UUID NOT NULL REFERENCES public.service_catalogue(id) ON DELETE RESTRICT,
    quantity              NUMERIC(10,3) NOT NULL,
    notes                 TEXT,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT bill_of_materials_components_recipe_fk
        FOREIGN KEY (bill_of_materials_id, client_id)
        REFERENCES public.bills_of_materials(id, client_id) ON DELETE CASCADE,
    CONSTRAINT bill_of_materials_components_line_no_range CHECK (line_no BETWEEN 1 AND 500),
    CONSTRAINT bill_of_materials_components_quantity_positive CHECK (quantity > 0),
    CONSTRAINT bill_of_materials_components_notes_bounded CHECK (notes IS NULL OR char_length(notes) <= 500),
    CONSTRAINT bill_of_materials_components_one_line_per_position UNIQUE (bill_of_materials_id, line_no),
    CONSTRAINT bill_of_materials_components_one_line_per_item UNIQUE (bill_of_materials_id, component_item_id)
);

CREATE INDEX IF NOT EXISTS idx_bill_of_materials_components_item
    ON public.bill_of_materials_components (component_item_id);

COMMENT ON TABLE public.bills_of_materials IS
  'POST-B-217, migration 812. A recipe a client keeps for a finished good: the finished item, a name, and the quantity of it the '
  'components make (output_quantity, in the item''s stock unit). Values nothing and posts nothing; a production voucher costs a run '
  'when it happens. Archived, never deleted.';

COMMENT ON TABLE public.bill_of_materials_components IS
  'POST-B-217, migration 812. One component of a recipe, in the order written: the item (the client''s own goods, never the '
  'recipe''s finished item) and the quantity of it that goes into the recipe''s output_quantity, in the component''s stock unit.';

-- Every item a recipe names is the recipe's own client's goods. Runs as the writer (no SECURITY DEFINER): only the service role
-- holds a grant on these tables, and it can read the catalogue.
CREATE OR REPLACE FUNCTION public.bill_of_materials_items_are_the_clients_goods()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_item uuid;
    v_finished uuid;
BEGIN
    IF TG_TABLE_NAME = 'bills_of_materials' THEN
        v_item := NEW.finished_item_id;
    ELSE
        v_item := NEW.component_item_id;
        SELECT b.finished_item_id INTO v_finished
          FROM public.bills_of_materials b
         WHERE b.id = NEW.bill_of_materials_id AND b.client_id = NEW.client_id;
        IF v_finished IS NOT DISTINCT FROM v_item THEN
            RAISE EXCEPTION 'a recipe''s component cannot be the item the recipe makes'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM public.service_catalogue c
         WHERE c.id = v_item AND c.firm_id = NEW.firm_id AND c.client_id = NEW.client_id AND c.kind = 'good'
    ) THEN
        RAISE EXCEPTION 'a recipe names only goods in its own client''s catalogue (item %)', v_item
            USING ERRCODE = 'foreign_key_violation';
    END IF;
    RETURN NEW;
END
$$;

REVOKE ALL ON FUNCTION public.bill_of_materials_items_are_the_clients_goods() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS bills_of_materials_items_are_the_clients_goods ON public.bills_of_materials;
CREATE TRIGGER bills_of_materials_items_are_the_clients_goods
    BEFORE INSERT OR UPDATE OF finished_item_id, firm_id, client_id ON public.bills_of_materials
    FOR EACH ROW EXECUTE FUNCTION public.bill_of_materials_items_are_the_clients_goods();

DROP TRIGGER IF EXISTS bill_of_materials_components_items_are_the_clients_goods ON public.bill_of_materials_components;
CREATE TRIGGER bill_of_materials_components_items_are_the_clients_goods
    BEFORE INSERT OR UPDATE OF component_item_id, bill_of_materials_id, firm_id, client_id ON public.bill_of_materials_components
    FOR EACH ROW EXECUTE FUNCTION public.bill_of_materials_items_are_the_clients_goods();

DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['bills_of_materials', 'bill_of_materials_components'] LOOP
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
        RAISE EXCEPTION 'migration 812: a signed-in or anonymous role still reaches %', t;
    END IF;
    END LOOP;
END $$;

-- ── Saving a recipe is one transaction ──────────────────────────────────────────────────────────────────────────────────────
-- A recipe is a header and its lines, and an edit replaces the lines. Done as two or three requests from the API, a failure between
-- them would leave a recipe with no components, or with the old ones gone and the new ones not written. So the save is one
-- function: it creates the header or updates a LIVE one of this firm and client (an archived recipe is not edited; what it makes
-- cannot change, because a recipe for another item is another recipe), replaces the lines in the order given, and returns the id.
-- The API has already checked everything it can say in words (`domain/inventory/bill_of_materials.py`); the constraints and the
-- trigger above refuse what it did not. Runs as the caller, and only the service role may call it: a signed-in role holds no grant on
-- either table, and EXECUTE is revoked from it as well.
CREATE OR REPLACE FUNCTION public.save_bill_of_materials(
    p_firm_id uuid, p_client_id uuid, p_recipe_id uuid, p_finished_item_id uuid, p_name text,
    p_output_quantity numeric, p_notes text, p_components jsonb, p_actor uuid)
RETURNS uuid
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_id uuid;
    v_finished uuid;
BEGIN
    IF jsonb_typeof(p_components) IS DISTINCT FROM 'array' OR jsonb_array_length(p_components) = 0 THEN
        RAISE EXCEPTION 'recipe_needs_a_component' USING ERRCODE = 'check_violation';
    END IF;
    IF p_recipe_id IS NULL THEN
        INSERT INTO public.bills_of_materials (firm_id, client_id, finished_item_id, name, output_quantity, notes,
                                               created_by, updated_by)
        VALUES (p_firm_id, p_client_id, p_finished_item_id, btrim(p_name), p_output_quantity, NULLIF(btrim(p_notes), ''),
                p_actor, p_actor)
        RETURNING id INTO v_id;
    ELSE
        SELECT b.finished_item_id INTO v_finished
          FROM public.bills_of_materials b
         WHERE b.id = p_recipe_id AND b.firm_id = p_firm_id AND b.client_id = p_client_id AND b.archived_at IS NULL
         FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'recipe_not_found' USING ERRCODE = 'no_data_found';
        END IF;
        IF v_finished IS DISTINCT FROM p_finished_item_id THEN
            RAISE EXCEPTION 'recipe_makes_another_item' USING ERRCODE = 'check_violation';
        END IF;
        UPDATE public.bills_of_materials
           SET name = btrim(p_name), output_quantity = p_output_quantity, notes = NULLIF(btrim(p_notes), ''),
               updated_by = p_actor, updated_at = now()
         WHERE id = p_recipe_id
        RETURNING id INTO v_id;
        DELETE FROM public.bill_of_materials_components WHERE bill_of_materials_id = v_id;
    END IF;
    INSERT INTO public.bill_of_materials_components (firm_id, client_id, bill_of_materials_id, line_no, component_item_id,
                                                     quantity, notes)
    SELECT p_firm_id, p_client_id, v_id, t.n::int, (t.c->>'component_item_id')::uuid, (t.c->>'quantity')::numeric,
           NULLIF(btrim(t.c->>'notes'), '')
      FROM jsonb_array_elements(p_components) WITH ORDINALITY AS t(c, n);
    RETURN v_id;
END
$$;

REVOKE ALL ON FUNCTION public.save_bill_of_materials(uuid, uuid, uuid, uuid, text, numeric, text, jsonb, uuid)
    FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.save_bill_of_materials(uuid, uuid, uuid, uuid, text, numeric, text, jsonb, uuid) TO service_role;

COMMENT ON FUNCTION public.save_bill_of_materials(uuid, uuid, uuid, uuid, text, numeric, text, jsonb, uuid) IS
  'POST-B-217, migration 812. Creates a recipe, or updates a live one of this firm and client, and replaces its components in the '
  'order given, in one transaction. The service role alone may call it.';

-- The policies above are made in a loop, so their names are declared here for the guard that compares the migrations with
-- production (`tests/test_guards_match_production_pg.py`), which treats a policy a newer migration creates as on its way:
-- guards in flight: policies named like ^bills_of_materials_
-- guards in flight: policies named like ^bill_of_materials_components_

-- ── Three comments restated with the paragraphs AS 2 gives (POST-A-640) ─────────────────────────────────────────────────────

COMMENT ON COLUMN public.clients.inventory_costing_method IS
  'AS-2 paragraph 16''s cost formula for this client''s inventories: '
  '''moving_average'' or ''fifo''. The choice is an accounting policy, applied '
  'consistently (AS-1 paragraph 10(b)) and disclosed (AS-2 paragraph 26(a)), '
  'which is why it lives here and not on a receipt. NULL means nobody has chosen — and the engine answers '
  'weighted average for a NULL because that is how these books were ACTUALLY '
  'kept, it being the only formula the product had. No default and no '
  'backfill: a default would make the choice look made. Restated by migration 812: '
  'migration 394 cited paragraph 14 and quoted Ind AS 2.';

COMMENT ON COLUMN public.inventory_stock_ledger.batch_id IS
  'Which lot moved. Nullable and not backfilled, for the same reason as '
  'godown_id. A batch is a TRACEABILITY and EXPIRY device and NOT a cost '
  'formula: AS-2 paragraph 14''s specific identification is a third formula '
  'beside the two migration 394 made a client policy, and costing an issue at '
  'its own batch''s cost would give a client a closing stock figure their own '
  'accounting policy note does not describe. Restated by migration 812 (398 cited paragraph 13).';

COMMENT ON FUNCTION public.stock_ageing_as_at(uuid, uuid, date, uuid) IS
    'Stock ageing as at a date: the units ON HAND bucketed by how long they '
    'have been held, first-in-first-out, with the item''s own carrying amount '
    'split across the bands in proportion to quantity (largest remainder, so '
    'it foots). FIFO whatever the client''s AS-2 paragraph 16 cost formula is — '
    'this is a physical question about the godown, not a cost assignment, and '
    'nothing here reads inventory_costing_method. The bands are a reporting '
    'convention: Schedule III prescribes ageing for trade receivables and '
    'payables only. One row per item, per CLAUDE.md''s reporting rule. '
    'domain/reporting/stock_ageing.py is the identical rule for mock mode and '
    'the two are pinned by tests/test_stock_ageing_parity_pg.py. Migration 408, restated by 812 (408 cited paragraph 14).';

COMMIT;
