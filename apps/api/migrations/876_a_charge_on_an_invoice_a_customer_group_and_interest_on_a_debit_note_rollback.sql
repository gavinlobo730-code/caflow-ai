-- Rollback of migration 876. WHAT IS LOST: which invoice and note lines were charges (each stays a line at its own HSN and rate, and its quantity is counted in
-- GSTR-1 Table 12 again), the documents kept with invoices, the customer groups and who was in them, and which debit note an interest claim was put
-- on (the claim then reads as released, so the preview offers its days again: delete those drafts first). The API must be rolled back before this.
BEGIN;
ALTER TABLE public.late_interest_charges DROP CONSTRAINT IF EXISTS late_interest_charges_is_on_one_document;
ALTER TABLE public.late_interest_charges DROP COLUMN IF EXISTS interest_debit_note_id;
ALTER TABLE public.customers DROP CONSTRAINT IF EXISTS customers_group_is_this_clients;
ALTER TABLE public.customers DROP COLUMN IF EXISTS customer_group_id;
DROP TABLE IF EXISTS public.customer_groups;
ALTER TABLE public.client_sales_invoices DROP COLUMN IF EXISTS attachments;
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
ALTER TABLE public.sales_debit_note_lines DROP COLUMN IF EXISTS charge_kind;
ALTER TABLE public.credit_note_lines DROP COLUMN IF EXISTS charge_kind;
ALTER TABLE public.client_sales_invoice_lines DROP COLUMN IF EXISTS charge_kind;
COMMIT;
