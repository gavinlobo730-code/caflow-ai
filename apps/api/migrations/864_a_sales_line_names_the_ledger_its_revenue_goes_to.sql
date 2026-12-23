-- Migration 864: a sales line names the ledger its revenue goes to, and an item carries the one its lines start from (POST-B-177).
--
-- ====================================================================================================================================
-- WHAT WAS MISSING
-- ====================================================================================================================================
-- Every sales invoice, sales credit note and sales debit note moved ONE revenue account, the client's Sales ledger (system key `revenue`),
-- whatever was sold. A purchase line has carried `expense_account_id` since migration 050, so a bill splits its cost between ledgers and a
-- sale could not split its income: export sales, sales of services and sales by rate were one figure on the profit and loss account, and a
-- CA who keeps them apart in Tally had to pass a journal every month. The owner decided on 29-11-2026: a sales ledger per line, each product
-- or service carrying a default, the line able to override it, the invoice crediting each ledger its share, GST returns unaffected.
--
-- ====================================================================================================================================
-- WHAT THIS DOES
-- ====================================================================================================================================
-- 1. `income_account_id uuid`, nullable, a key to `chart_of_accounts`, on `client_sales_invoice_lines`, `credit_note_lines` and
--    `sales_debit_note_lines` (the ledger THIS line's taxable value moves) and on `service_catalogue` (the ledger a new line naming the item
--    starts from). NULL on a line means the client's Sales ledger, which is what every existing line posted to, so nothing is backfilled and
--    no posted entry is described differently.
-- 2. The tenant guard of migration 570 (`guard_ledger_account`) on all four: the account belongs to the document's (or the item's) own
--    client, or is a firm-level account of its own firm. The key alone would let a line name any account in the database.
-- 3. `public.numbered_document_atomic__unguarded`, the body every note's FIRST save goes through, inserts its lines with a fixed column
--    list. It is re-defined from the text migration 685 left (the last definition, found by number) with this column added for the two SALES
--    note line tables only, as 685 added its two for the purchase notes. Its two local names for the extra columns say `own` where they said
--    `itc`, because they now hold more than input credit. Nothing else changes: SECURITY DEFINER, the search path, the owner and the
--    privileges are kept by CREATE OR REPLACE, and the wrapper that asks who is calling (migration 486) is not touched. A draft's later saves
--    go through `replace_draft_document_lines` (migration 625), which inserts the columns its caller names.
--
-- The API settles the ledger when a line is saved, from the line, else the item (a note's line: else the ledger the invoice it corrects put
-- that item under), and stores it, so an item whose default changes later does not move a document already written.
-- No return reads the column: GSTR-1 and GSTR-3B are built from the documents' own values, rates and places of supply.
--
-- Rollback: 864_..._rollback.sql restores 685's text of the function and drops the four columns with their guards (the ledgers recorded on
-- lines and items while this stood are lost; entries already posted keep the accounts they were posted to). Idempotent.
-- Nothing here transmits anything to a portal.

BEGIN;

ALTER TABLE public.client_sales_invoice_lines
  ADD COLUMN IF NOT EXISTS income_account_id uuid REFERENCES public.chart_of_accounts(id) ON DELETE SET NULL;
ALTER TABLE public.credit_note_lines
  ADD COLUMN IF NOT EXISTS income_account_id uuid REFERENCES public.chart_of_accounts(id) ON DELETE SET NULL;
ALTER TABLE public.sales_debit_note_lines
  ADD COLUMN IF NOT EXISTS income_account_id uuid REFERENCES public.chart_of_accounts(id) ON DELETE SET NULL;
ALTER TABLE public.service_catalogue
  ADD COLUMN IF NOT EXISTS income_account_id uuid REFERENCES public.chart_of_accounts(id) ON DELETE SET NULL;

COMMENT ON COLUMN public.client_sales_invoice_lines.income_account_id IS
  'The revenue ledger this line''s taxable value is credited to when the invoice is issued. NULL is the client''s Sales ledger. Settled at '
  'save from the line or its item''s default. No GST return reads it. Migration 864.';
COMMENT ON COLUMN public.credit_note_lines.income_account_id IS
  'The revenue ledger this line''s taxable value is debited to: the one the invoice it corrects used for the item, unless the line says '
  'another. NULL is the client''s Sales ledger. No GST return reads it. Migration 864.';
COMMENT ON COLUMN public.sales_debit_note_lines.income_account_id IS
  'The revenue ledger this line''s taxable value is credited to: the one the invoice it corrects used for the item, unless the line says '
  'another. NULL is the client''s Sales ledger. No GST return reads it. Migration 864.';
COMMENT ON COLUMN public.service_catalogue.income_account_id IS
  'The revenue ledger a new sales line naming this item starts from. NULL is the client''s Sales ledger. A line keeps the ledger it was '
  'saved with when this changes. Migration 864.';

-- The four guards. A line is judged by its document; an item by itself.
SELECT public.guard_ledger_account('public.client_sales_invoice_lines', 'income_account_id', 'public.client_sales_invoices', 'sales_invoice_id');
SELECT public.guard_ledger_account('public.credit_note_lines', 'income_account_id', 'public.credit_notes', 'credit_note_id');
SELECT public.guard_ledger_account('public.sales_debit_note_lines', 'income_account_id', 'public.sales_debit_notes', 'debit_note_id');
SELECT public.guard_ledger_account('public.service_catalogue', 'income_account_id');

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

  -- Migration 864: the two sales-note line tables say which ledger the line's revenue moves.
  IF p_lines_table IN ('credit_note_lines', 'sales_debit_note_lines') THEN
    v_own_cols := ', income_account_id';
    v_own_vals := ', NULLIF(l->>''income_account_id'', '''')::uuid';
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

COMMIT;
