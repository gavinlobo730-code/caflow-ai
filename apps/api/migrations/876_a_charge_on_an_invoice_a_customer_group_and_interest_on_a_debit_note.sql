-- Migration 876: a charge line on a sales invoice, documents kept with an invoice, customer groups on a price list, and interest on a debit note
-- (ledger POST-B-199, POST-B-202, POST-B-205, POST-B-209).
--
-- WHY
--   Freight, packing and insurance charged with goods are part of a composite supply whose principal supply is the goods (CGST Act s.2(30),
--   illustration; s.8(a)), and incidental expenses are in the value of supply (s.15(2)(c)). The product had only a catalogue item to bill them
--   under, at a rate of its own and counted as a quantity in GSTR-1 Table 12. A line now says it is a charge, and what kind.
--   A purchase order or work order had nowhere to sit on the invoice it was billed under. A price list could be given to one customer at a time.
--   Interest for delayed payment is in the value of the supply it is late for (s.15(2)(d)), and s.34(3) corrects an invoice whose value was
--   short with a debit note; the claim an interest draft makes could name only a sales invoice.
--
-- WHAT THIS DOES
--   `charge_kind` on the lines of a sales invoice, a credit note and a sales debit note: NULL on an ordinary line. A note's first save goes through
--   `numbered_document_atomic__unguarded`, which inserts lines with a fixed column list: it is re-defined from the text migration 864 left (the last
--   definition, found by number) with this one column added beside 864's for the same two tables. CREATE OR REPLACE keeps its owner and privileges,
--   and the wrapper that asks who is calling (migration 486) is not touched.
--   `client_sales_invoices.attachments`: a list of {name, url or document_id},
--   never part of a tax or a posting. `customer_groups`: a name and the price list its members use, owned by one client.
--   `customers.customer_group_id`. `late_interest_charges.interest_debit_note_id`, never beside an interest invoice.
--   No row changes: every new column is NULL or an empty list on what exists.
--
-- SECURITY
--   No signed-in session holds a privilege on `customer_groups`: the API reads and writes it with its privileged client, naming the firm and the
--   client. A group's list and a customer's group are of the same client by a composite key. An issued invoice's attachments are frozen with its
--   particulars by the trigger of migration 541, whose list of what may still change does not name them.
--
-- ROLLBACK: 876_a_charge_on_an_invoice_a_customer_group_and_interest_on_a_debit_note_rollback.sql, which says what is lost.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.client_sales_invoice_lines
  ADD COLUMN IF NOT EXISTS charge_kind TEXT;
ALTER TABLE public.client_sales_invoice_lines DROP CONSTRAINT IF EXISTS client_sales_invoice_lines_charge_kind_is_known;
ALTER TABLE public.client_sales_invoice_lines
  ADD CONSTRAINT client_sales_invoice_lines_charge_kind_is_known
  CHECK (charge_kind IS NULL OR charge_kind IN ('freight', 'packing', 'insurance', 'other'));
ALTER TABLE public.credit_note_lines
  ADD COLUMN IF NOT EXISTS charge_kind TEXT;
ALTER TABLE public.credit_note_lines DROP CONSTRAINT IF EXISTS credit_note_lines_charge_kind_is_known;
ALTER TABLE public.credit_note_lines
  ADD CONSTRAINT credit_note_lines_charge_kind_is_known
  CHECK (charge_kind IS NULL OR charge_kind IN ('freight', 'packing', 'insurance', 'other'));
ALTER TABLE public.sales_debit_note_lines
  ADD COLUMN IF NOT EXISTS charge_kind TEXT;
ALTER TABLE public.sales_debit_note_lines DROP CONSTRAINT IF EXISTS sales_debit_note_lines_charge_kind_is_known;
ALTER TABLE public.sales_debit_note_lines
  ADD CONSTRAINT sales_debit_note_lines_charge_kind_is_known
  CHECK (charge_kind IS NULL OR charge_kind IN ('freight', 'packing', 'insurance', 'other'));
COMMENT ON COLUMN public.client_sales_invoice_lines.charge_kind IS
  'POST-B-199, migration 876. NULL is an ordinary line. Otherwise what is charged with the supply (freight, packing, insurance, other): part of the '
  'value of the line it goes with (CGST Act s.2(30), 8(a), 15(2)(c)), at that line''s HSN and rate, and never a quantity in GSTR-1 Table 12.';
COMMENT ON COLUMN public.credit_note_lines.charge_kind IS
  'POST-B-199, migration 876. NULL is an ordinary line. Otherwise the charge on the invoice this line corrects: an amount and never a quantity.';
COMMENT ON COLUMN public.sales_debit_note_lines.charge_kind IS
  'POST-B-199, migration 876. NULL is an ordinary line. Otherwise the charge on the invoice this line corrects: an amount and never a quantity.';

CREATE OR REPLACE FUNCTION public.numbered_document_atomic__unguarded(p_header_table text, p_header jsonb, p_lines_table text, p_lines jsonb, p_lines_fk_column text)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public', 'pg_catalog'
AS $function$
DECLARE
  v_keys text;
  v_row  RECORD;
  v_own_cols text := '';
  v_own_vals text := '';
BEGIN
  SELECT string_agg(quote_ident(k), ', ') INTO v_keys FROM jsonb_object_keys(p_header) AS k;
  IF v_keys IS NULL THEN
    RAISE EXCEPTION 'numbered_document_atomic: empty header payload';
  END IF;

  EXECUTE format(
    'INSERT INTO public.%1$I (%2$s) '
    'SELECT %2$s FROM jsonb_populate_record(NULL::public.%1$I, $1) '
    'RETURNING *',
    p_header_table, v_keys
  ) INTO v_row USING p_header;

  -- Migration 685: the two purchase-note line tables say whether a line's credit is blocked (CGST Act s.17(5)).
  IF p_lines_table IN ('debit_note_lines', 'purchase_credit_note_lines') THEN
    v_own_cols := ', itc_eligible, blocked_credit_reason';
    v_own_vals := ', COALESCE((l->>''itc_eligible'')::boolean, true), NULLIF(l->>''blocked_credit_reason'', '''')';
  END IF;

  -- Migration 864: the two sales-note line tables say which ledger the line's revenue moves. Migration 876: and whether it is a charge.
  IF p_lines_table IN ('credit_note_lines', 'sales_debit_note_lines') THEN
    v_own_cols := ', income_account_id, charge_kind';
    v_own_vals := ', NULLIF(l->>''income_account_id'', '''')::uuid, NULLIF(l->>''charge_kind'', '''')';
  END IF;

  IF jsonb_array_length(p_lines) > 0 THEN
    EXECUTE format(
      'INSERT INTO public.%1$I ('
      '  %2$I, description, hsn_sac, quantity, rate_paise, gst_rate_bps, '
      '  taxable_amount_paise, cgst_paise, sgst_paise, igst_paise, line_total_paise, '
      '  unit, service_catalogue_id, '
      '  cess_rate_bps, cess_specific_paise_per_unit, cess_paise%3$s'
      ') SELECT '
      '  $1, l->>''description'', l->>''hsn_sac'', '
      '  COALESCE((l->>''quantity'')::numeric, 1), '
      '  COALESCE((l->>''rate_paise'')::bigint, 0), '
      '  COALESCE((l->>''gst_rate_bps'')::int, 0), '
      '  COALESCE((l->>''taxable_amount_paise'')::bigint, 0), '
      '  COALESCE((l->>''cgst_paise'')::bigint, 0), '
      '  COALESCE((l->>''sgst_paise'')::bigint, 0), '
      '  COALESCE((l->>''igst_paise'')::bigint, 0), '
      '  COALESCE((l->>''line_total_paise'')::bigint, 0), '
      '  NULLIF(l->>''unit'', ''''), '
      '  NULLIF(l->>''service_catalogue_id'', '''')::uuid, '
      '  COALESCE((l->>''cess_rate_bps'')::int, 0), '
      '  COALESCE((l->>''cess_specific_paise_per_unit'')::bigint, 0), '
      '  COALESCE((l->>''cess_paise'')::bigint, 0)%4$s '
      'FROM jsonb_array_elements($2) AS l',
      p_lines_table, p_lines_fk_column, v_own_cols, v_own_vals
    ) USING v_row.id, p_lines;
  END IF;

  RETURN to_jsonb(v_row);
END
$function$;

ALTER TABLE public.client_sales_invoices
  ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_attachments_is_a_short_list;
ALTER TABLE public.client_sales_invoices
  ADD CONSTRAINT client_sales_invoices_attachments_is_a_short_list
  CHECK (CASE WHEN jsonb_typeof(attachments) = 'array' THEN jsonb_array_length(attachments) <= 20 ELSE false END);
COMMENT ON COLUMN public.client_sales_invoices.attachments IS
  'POST-B-202, migration 876. Documents kept with the invoice (a purchase order, a work order): a list of {name, url} or {name, document_id}, '
  'validated by domain/attachments.py. Never part of a tax, a return or a posting. Frozen when the invoice is issued.';

CREATE TABLE IF NOT EXISTS public.customer_groups (
  id             UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id        UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id      UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  name           TEXT        NOT NULL,
  -- The price list its members use where they have none of their own. NULL is a group with no list yet.
  price_list_id  UUID,
  created_by     UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT customer_groups_name_present CHECK (btrim(name) <> ''),
  -- The target of the customer's composite key below.
  CONSTRAINT customer_groups_id_client_key UNIQUE (id, client_id),
  CONSTRAINT customer_groups_list_is_this_clients
    FOREIGN KEY (price_list_id, client_id) REFERENCES public.price_lists (id, client_id) ON DELETE SET NULL (price_list_id)
);

COMMENT ON TABLE public.customer_groups IS
  'POST-B-205, migration 876. A named group of one client''s customers that share a price list. A pre-fill source for a line''s rate and nothing else; '
  'a customer''s own list comes first. Read and written by the API''s privileged client alone.';

CREATE UNIQUE INDEX IF NOT EXISTS uq_customer_groups_client_name ON public.customer_groups (client_id, lower(btrim(name)));
CREATE INDEX IF NOT EXISTS idx_customer_groups_price_list ON public.customer_groups (price_list_id) WHERE price_list_id IS NOT NULL;

ALTER TABLE public.customers ADD COLUMN IF NOT EXISTS customer_group_id UUID;
ALTER TABLE public.customers DROP CONSTRAINT IF EXISTS customers_group_is_this_clients;
ALTER TABLE public.customers
  ADD CONSTRAINT customers_group_is_this_clients
  FOREIGN KEY (customer_group_id, client_id) REFERENCES public.customer_groups (id, client_id) ON DELETE SET NULL (customer_group_id);
CREATE INDEX IF NOT EXISTS idx_customers_group ON public.customers (customer_group_id) WHERE customer_group_id IS NOT NULL;
COMMENT ON COLUMN public.customers.customer_group_id IS
  'POST-B-205, migration 876. The group whose price list pre-fills this customer''s lines where the customer has no list of its own. NULL means none.';

ALTER TABLE public.late_interest_charges
  ADD COLUMN IF NOT EXISTS interest_debit_note_id UUID REFERENCES public.sales_debit_notes(id) ON DELETE SET NULL;
ALTER TABLE public.late_interest_charges DROP CONSTRAINT IF EXISTS late_interest_charges_is_on_one_document;
ALTER TABLE public.late_interest_charges
  ADD CONSTRAINT late_interest_charges_is_on_one_document CHECK (interest_invoice_id IS NULL OR interest_debit_note_id IS NULL);
CREATE INDEX IF NOT EXISTS idx_late_interest_charges_debit_note
  ON public.late_interest_charges (interest_debit_note_id) WHERE interest_debit_note_id IS NOT NULL;
COMMENT ON COLUMN public.late_interest_charges.interest_debit_note_id IS
  'POST-B-209, migration 876. The draft debit note the interest was put on (CGST Act s.15(2)(d), s.34(3)), when it was not put on a draft invoice. '
  'NULL when that draft was deleted, which releases the period as it does for an invoice.';

ALTER TABLE public.customer_groups ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "customer_groups_firm_isolation" ON public.customer_groups;
CREATE POLICY "customer_groups_firm_isolation" ON public.customer_groups
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "customer_groups_assignment_scope" ON public.customer_groups;
CREATE POLICY "customer_groups_assignment_scope" ON public.customer_groups
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "customer_groups_internal_partner_only" ON public.customer_groups;
CREATE POLICY "customer_groups_internal_partner_only" ON public.customer_groups
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

-- A member made read-only on a client writes nothing in it (797), as on every table that asks the assignment scope.
DROP POLICY IF EXISTS "customer_groups_ro_insert" ON public.customer_groups;
CREATE POLICY "customer_groups_ro_insert" ON public.customer_groups
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "customer_groups_ro_update" ON public.customer_groups;
CREATE POLICY "customer_groups_ro_update" ON public.customer_groups
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "customer_groups_ro_delete" ON public.customer_groups;
CREATE POLICY "customer_groups_ro_delete" ON public.customer_groups
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.customer_groups FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.customer_groups TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.customer_groups');
    PERFORM public.guard_member_firm('public.customer_groups');
END $$;

COMMIT;
