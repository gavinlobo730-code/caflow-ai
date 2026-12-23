-- Rollback of migration 864: restore migration 685's text of numbered_document_atomic__unguarded (the lines INSERT without
-- income_account_id for the two sales notes) and drop the column from the three sales line tables and the catalogue, with the tenant guards
-- that watch it. The ledgers recorded on lines and items while 864 stood are lost; entries already posted keep the accounts they were posted
-- to. The API that writes the column must be rolled back first.
BEGIN;

CREATE OR REPLACE FUNCTION public.numbered_document_atomic__unguarded(p_header_table text, p_header jsonb, p_lines_table text, p_lines jsonb, p_lines_fk_column text)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public', 'pg_catalog'
AS $function$
DECLARE
  v_keys text;
  v_row  RECORD;
  v_itc_cols text := '';
  v_itc_vals text := '';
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
    v_itc_cols := ', itc_eligible, blocked_credit_reason';
    v_itc_vals := ', COALESCE((l->>''itc_eligible'')::boolean, true), NULLIF(l->>''blocked_credit_reason'', '''')';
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
      p_lines_table, p_lines_fk_column, v_itc_cols, v_itc_vals
    ) USING v_row.id, p_lines;
  END IF;

  RETURN to_jsonb(v_row);
END
$function$;

DO $$
DECLARE
  t TEXT;
BEGIN
  FOREACH t IN ARRAY ARRAY['client_sales_invoice_lines', 'credit_note_lines', 'sales_debit_note_lines', 'service_catalogue'] LOOP
    EXECUTE format('DROP TRIGGER IF EXISTS row_ledger_account_income_account_id_ins ON public.%I', t);
    EXECUTE format('DROP TRIGGER IF EXISTS row_ledger_account_income_account_id_upd ON public.%I', t);
    EXECUTE format('ALTER TABLE public.%I DROP COLUMN IF EXISTS income_account_id', t);
  END LOOP;
END $$;

COMMIT;
