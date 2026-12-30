-- Migration 1005: a line of a bill, an invoice, a note or a bank entry, and an employee, can say which cost centre it belongs to (ledger POST-A-965).
--
-- WHAT WAS MISSING
--     `journal_lines.cost_centre_id` (418) was filled by a journal typed by hand and by nothing else. A purchase bill's line, a sales invoice's, a note's, a bank line and a
--     payslip had no centre to give, so a department's sales, purchases and wages reached its own profit and loss only through a journal or a rule that shares a cost out (995).
--
-- WHAT THIS DOES
--   1. A nullable column on each, with no default and no backfill, for 418's reason: a line saved before this was saved by a door that did not ask.
--   2. `guard_cost_centre`: a row names a centre of its own client. The foreign key is global, so without it every centre in the database would do.
--   3. `numbered_document_atomic__unguarded` (last stated in 876) and `replace_bank_transaction_splits` (875) list the columns they write, so each is restated with this one more.
--
-- IT CHANGES NO FIGURE. The posting groups what it already posts by ledger AND centre; a receivable, a payable and a tax line name no centre. Nothing is posted by this migration.
BEGIN;

ALTER TABLE public.client_sales_invoice_lines ADD COLUMN IF NOT EXISTS cost_centre_id uuid REFERENCES public.cost_centres(id) ON DELETE SET NULL;
ALTER TABLE public.credit_note_lines ADD COLUMN IF NOT EXISTS cost_centre_id uuid REFERENCES public.cost_centres(id) ON DELETE SET NULL;
ALTER TABLE public.sales_debit_note_lines ADD COLUMN IF NOT EXISTS cost_centre_id uuid REFERENCES public.cost_centres(id) ON DELETE SET NULL;
ALTER TABLE public.purchase_bill_lines ADD COLUMN IF NOT EXISTS cost_centre_id uuid REFERENCES public.cost_centres(id) ON DELETE SET NULL;
ALTER TABLE public.debit_note_lines ADD COLUMN IF NOT EXISTS cost_centre_id uuid REFERENCES public.cost_centres(id) ON DELETE SET NULL;
ALTER TABLE public.purchase_credit_note_lines ADD COLUMN IF NOT EXISTS cost_centre_id uuid REFERENCES public.cost_centres(id) ON DELETE SET NULL;
ALTER TABLE public.recurring_invoice_template_lines ADD COLUMN IF NOT EXISTS cost_centre_id uuid REFERENCES public.cost_centres(id) ON DELETE SET NULL;
ALTER TABLE public.recurring_purchase_bill_template_lines ADD COLUMN IF NOT EXISTS cost_centre_id uuid REFERENCES public.cost_centres(id) ON DELETE SET NULL;
ALTER TABLE public.purchase_bill_landed_costs ADD COLUMN IF NOT EXISTS cost_centre_id uuid REFERENCES public.cost_centres(id) ON DELETE SET NULL;
ALTER TABLE public.bank_transactions ADD COLUMN IF NOT EXISTS cost_centre_id uuid REFERENCES public.cost_centres(id) ON DELETE SET NULL;
ALTER TABLE public.bank_transaction_splits ADD COLUMN IF NOT EXISTS cost_centre_id uuid REFERENCES public.cost_centres(id) ON DELETE SET NULL;
ALTER TABLE public.payroll_employees ADD COLUMN IF NOT EXISTS cost_centre_id uuid REFERENCES public.cost_centres(id) ON DELETE SET NULL;
ALTER TABLE public.payroll_slips ADD COLUMN IF NOT EXISTS cost_centre_id uuid REFERENCES public.cost_centres(id) ON DELETE SET NULL;

COMMENT ON COLUMN public.client_sales_invoice_lines.cost_centre_id IS 'The cost centre this line''s income belongs to. NULL is none, which is the norm. No return and no statement reads it. Migration 1005.';
COMMENT ON COLUMN public.credit_note_lines.cost_centre_id IS 'The cost centre this line takes income back from. NULL is none, which is the norm. No return and no statement reads it. Migration 1005.';
COMMENT ON COLUMN public.sales_debit_note_lines.cost_centre_id IS 'The cost centre this line''s further income belongs to. NULL is none, which is the norm. No return and no statement reads it. Migration 1005.';
COMMENT ON COLUMN public.purchase_bill_lines.cost_centre_id IS 'The cost centre this line''s cost belongs to. NULL is none, which is the norm. No return and no statement reads it. Migration 1005.';
COMMENT ON COLUMN public.debit_note_lines.cost_centre_id IS 'The cost centre this line takes cost back from. NULL is none, which is the norm. No return and no statement reads it. Migration 1005.';
COMMENT ON COLUMN public.purchase_credit_note_lines.cost_centre_id IS 'The cost centre this line''s further cost belongs to. NULL is none, which is the norm. No return and no statement reads it. Migration 1005.';
COMMENT ON COLUMN public.recurring_invoice_template_lines.cost_centre_id IS 'The cost centre each invoice made from this line names. NULL is none, which is the norm. No return and no statement reads it. Migration 1005.';
COMMENT ON COLUMN public.recurring_purchase_bill_template_lines.cost_centre_id IS 'The cost centre each bill made from this line names. NULL is none, which is the norm. No return and no statement reads it. Migration 1005.';
COMMENT ON COLUMN public.purchase_bill_landed_costs.cost_centre_id IS 'The cost centre the charge was booked under, which the receipt of the goods takes it out of. NULL is none, which is the norm. No return and no statement reads it. Migration 1005.';
COMMENT ON COLUMN public.bank_transactions.cost_centre_id IS 'The cost centre the other side of this bank line belongs to. NULL is none, which is the norm. No return and no statement reads it. Migration 1005.';
COMMENT ON COLUMN public.bank_transaction_splits.cost_centre_id IS 'The cost centre this part of a bank line belongs to. NULL is none, which is the norm. No return and no statement reads it. Migration 1005.';
COMMENT ON COLUMN public.payroll_employees.cost_centre_id IS 'The cost centre this person works in. A payslip keeps the one it was worked out with. NULL is none, which is the norm. No return and no statement reads it. Migration 1005.';
COMMENT ON COLUMN public.payroll_slips.cost_centre_id IS 'The cost centre this person worked in when the payslip was worked out. NULL is none, which is the norm. No return and no statement reads it. Migration 1005.';

-- A centre belongs to one client. SECURITY DEFINER because the check has to SEE another client's centre, which row security hides from the writer.
CREATE OR REPLACE FUNCTION public.assert_row_names_a_cost_centre_of_its_client()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
    v_client uuid;
BEGIN
    -- TG_ARGV: the parent table and the column that names it, for a row with no client of its own.
    IF TG_NARGS = 0 THEN
        v_client := (to_jsonb(NEW) ->> 'client_id')::uuid;
    ELSE
        EXECUTE format('SELECT client_id FROM public.%I WHERE id = $1', TG_ARGV[0]) INTO v_client USING (to_jsonb(NEW) ->> TG_ARGV[1])::uuid;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.cost_centres c WHERE c.id = NEW.cost_centre_id AND c.client_id = v_client) THEN
        RAISE EXCEPTION 'That cost centre belongs to another client, so it cannot be used on this record (%: %).', TG_TABLE_NAME, NEW.cost_centre_id;
    END IF;
    RETURN NEW;
END $$;
REVOKE EXECUTE ON FUNCTION public.assert_row_names_a_cost_centre_of_its_client() FROM PUBLIC, anon, authenticated;

CREATE OR REPLACE FUNCTION public.guard_cost_centre(p_table regclass, p_parent regclass DEFAULT NULL, p_parent_fk text DEFAULT NULL)
RETURNS void
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    EXECUTE format('DROP TRIGGER IF EXISTS row_cost_centre_is_its_clients ON %s', p_table);
    EXECUTE format('CREATE TRIGGER row_cost_centre_is_its_clients BEFORE INSERT OR UPDATE OF cost_centre_id, %I ON %s FOR EACH ROW '
                   'WHEN (NEW.cost_centre_id IS NOT NULL) EXECUTE FUNCTION public.assert_row_names_a_cost_centre_of_its_client(%s)',
                   COALESCE(p_parent_fk, 'client_id'), p_table,
                   CASE WHEN p_parent IS NULL THEN '' ELSE format('%L, %L', (SELECT relname FROM pg_class WHERE oid = p_parent), p_parent_fk) END);
END $$;
REVOKE EXECUTE ON FUNCTION public.guard_cost_centre(regclass, regclass, text) FROM PUBLIC, anon, authenticated;
COMMENT ON FUNCTION public.guard_cost_centre(regclass, regclass, text) IS
    'POST-A-965. Installs the check that a row names a cost centre of its own client. Give the parent and the column naming it for a row with no client_id. DDL: not for a signed-in role. Migration 1005.';

SELECT public.guard_cost_centre('public.client_sales_invoice_lines', 'public.client_sales_invoices', 'sales_invoice_id');
SELECT public.guard_cost_centre('public.credit_note_lines', 'public.credit_notes', 'credit_note_id');
SELECT public.guard_cost_centre('public.sales_debit_note_lines', 'public.sales_debit_notes', 'debit_note_id');
SELECT public.guard_cost_centre('public.purchase_bill_lines', 'public.purchase_bills', 'bill_id');
SELECT public.guard_cost_centre('public.debit_note_lines', 'public.debit_notes', 'debit_note_id');
SELECT public.guard_cost_centre('public.purchase_credit_note_lines', 'public.purchase_credit_notes', 'credit_note_id');
SELECT public.guard_cost_centre('public.recurring_invoice_template_lines', 'public.recurring_invoice_templates', 'template_id');
SELECT public.guard_cost_centre('public.recurring_purchase_bill_template_lines', 'public.recurring_purchase_bill_templates', 'template_id');
SELECT public.guard_cost_centre('public.purchase_bill_landed_costs');
SELECT public.guard_cost_centre('public.bank_transactions');
SELECT public.guard_cost_centre('public.bank_transaction_splits');
SELECT public.guard_cost_centre('public.payroll_employees');
SELECT public.guard_cost_centre('public.payroll_slips', 'public.payroll_runs', 'run_id');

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

  -- Migration 1005: every note's line may name the cost centre it belongs to.
  v_own_cols := v_own_cols || ', cost_centre_id';
  v_own_vals := v_own_vals || ', NULLIF(l->>''cost_centre_id'', '''')::uuid';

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

CREATE OR REPLACE FUNCTION public.replace_bank_transaction_splits(
    p_firm_id  UUID,
    p_txn_id   UUID,
    p_splits   JSONB,           -- [{account_id, amount_paise, narration, and the gst_* columns of the table}, ...]
    p_actor_id UUID DEFAULT NULL
)
RETURNS SETOF public.bank_transaction_splits
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $$
DECLARE
    v_txn      public.bank_transactions%ROWTYPE;
    v_amount   BIGINT;
    v_total    BIGINT;
    v_count    INTEGER;
    v_bad      INTEGER;
BEGIN
    SELECT * INTO v_txn
      FROM public.bank_transactions
     WHERE id = p_txn_id AND firm_id = p_firm_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Bank transaction not found for this firm.'
            USING ERRCODE = 'no_data_found';
    END IF;

    -- The journal built from these splits is already posted and immutable
    -- (migration 251). Changing the splits under it would leave the ledger and
    -- its explanation disagreeing, with no trace of which is right.
    IF v_txn.posted_journal_id IS NOT NULL THEN
        RAISE EXCEPTION
            'This transaction already has a journal. Reverse it before changing '
            'how the amount is split.'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;

    v_amount := GREATEST(COALESCE(v_txn.debit_paise, 0), COALESCE(v_txn.credit_paise, 0));
    IF v_amount <= 0 THEN
        RAISE EXCEPTION 'The transaction has no amount to split.'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;

    DELETE FROM public.bank_transaction_splits WHERE bank_transaction_id = p_txn_id;

    -- Clearing the splits entirely is legitimate: it returns the transaction to
    -- an ordinary single-account posting.
    IF p_splits IS NULL OR jsonb_array_length(p_splits) = 0 THEN
        RETURN;
    END IF;

    SELECT count(*), coalesce(sum((e->>'amount_paise')::bigint), 0),
           count(*) FILTER (WHERE (e->>'amount_paise')::bigint <= 0)
      INTO v_count, v_total, v_bad
      FROM jsonb_array_elements(p_splits) e;

    IF v_bad > 0 THEN
        RAISE EXCEPTION
            'Every split must be a positive amount — they all move in the same '
            'direction as the bank line.'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF v_count < 2 THEN
        RAISE EXCEPTION
            'A split needs at least two lines — for a single account, post it the '
            'ordinary way.'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF v_total <> v_amount THEN
        RAISE EXCEPTION
            'The splits come to % paise but the transaction is % paise. Every '
            'paise the bank moved has to be accounted for.', v_total, v_amount
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    -- Credit is blocked on what was paid for, and Table 3.2 lists what was supplied (migration 857's rules for a whole line).
    IF coalesce(v_txn.debit_paise, 0) = 0 AND EXISTS (
        SELECT 1 FROM jsonb_array_elements(p_splits) e WHERE nullif(e->>'gst_credit_blocked_clause', '') IS NOT NULL) THEN
        RAISE EXCEPTION 'Only money paid out can have its credit blocked under section 17(5).'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;
    IF coalesce(v_txn.credit_paise, 0) = 0 AND EXISTS (
        SELECT 1 FROM jsonb_array_elements(p_splits) e WHERE nullif(e->>'gst_place_of_supply', '') IS NOT NULL) THEN
        RAISE EXCEPTION 'A place of supply is recorded only on money received.'
            USING ERRCODE = 'integrity_constraint_violation';
    END IF;

    RETURN QUERY
    INSERT INTO public.bank_transaction_splits
        (firm_id, client_id, bank_transaction_id, account_id, amount_paise,
         narration, sequence_no, created_by, gst_rate_bps, gst_is_interstate, gst_credit_blocked_clause,
         gst_place_of_supply, gst_recipient_class, cost_centre_id)
    SELECT p_firm_id, v_txn.client_id, p_txn_id,
           (e->>'account_id')::uuid,
           (e->>'amount_paise')::bigint,
           nullif(btrim(coalesce(e->>'narration', '')), ''),
           (ord - 1)::int,
           p_actor_id,
           (e->>'gst_rate_bps')::int,
           coalesce((e->>'gst_is_interstate')::boolean, false),
           nullif(e->>'gst_credit_blocked_clause', ''),
           nullif(e->>'gst_place_of_supply', ''),
           nullif(e->>'gst_recipient_class', ''),
           nullif(e->>'cost_centre_id', '')::uuid
      FROM jsonb_array_elements(p_splits) WITH ORDINALITY AS t(e, ord)
    RETURNING *;
END;
$$;

COMMIT;
