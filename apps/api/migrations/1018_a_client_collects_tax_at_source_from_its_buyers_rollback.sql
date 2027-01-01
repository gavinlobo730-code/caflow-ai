-- Undoes migration 1018. REFUSED while any invoice carries tax collected: the tax is in its total and in the ledger, and dropping the columns would leave neither explained.
BEGIN;
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM public.client_sales_invoices WHERE tcs_kind IS NOT NULL) THEN
    RAISE EXCEPTION 'migration 1018 cannot be undone: an invoice carries tax collected at source';
  END IF;
  IF EXISTS (SELECT 1 FROM public.tds_certificates WHERE certificate_type = '27D') THEN
    RAISE EXCEPTION 'migration 1018 cannot be undone: a certificate of tax collected is recorded';
  END IF;
END $$;

CREATE OR REPLACE FUNCTION public.issue_note_atomic(p_note jsonb, p_entry jsonb, p_lines jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public', 'pg_temp'
AS $function$
DECLARE
  v_kind        text := p_note->>'kind';                              -- 'credit_note', 'sales_debit_note', 'debit_note' or 'purchase_credit_note'
  v_lowers      boolean := COALESCE(p_note->>'kind', '') IN ('credit_note', 'debit_note');
  v_note_id     uuid := NULLIF(p_note->>'note_id', '')::uuid;
  v_firm        uuid := NULLIF(p_entry->>'firm_id', '')::uuid;
  v_client      uuid := NULLIF(p_entry->>'client_id', '')::uuid;
  v_applied     bigint := COALESCE(NULLIF(p_note->>'applied_paise', '')::bigint, 0);
  v_applied_txn bigint := COALESCE(NULLIF(p_note->>'applied_txn', '')::bigint, 0);
  v_party       bigint := NULLIF(p_note->>'party_paise', '')::bigint;
  v_exchange    bigint := COALESCE(NULLIF(p_note->>'exchange_paise', '')::bigint, 0);
  v_expect      jsonb := COALESCE(p_note->'expect', '{}'::jsonb);
  v_note        record;
  v_doc         record;
  v_abroad      boolean;
  v_total       bigint;
  v_before      bigint := 0;
  v_open        bigint;
  v_status      text;
  v_entry       uuid;
BEGIN
  IF v_kind IS NULL OR v_kind NOT IN ('credit_note', 'sales_debit_note', 'debit_note', 'purchase_credit_note') THEN
    RAISE EXCEPTION 'issue_note_atomic: say which of the four notes is issued';
  END IF;
  IF v_note_id IS NULL OR p_entry IS NULL OR p_entry = '{}'::jsonb OR p_lines IS NULL THEN
    RAISE EXCEPTION 'issue_note_atomic: a note, its entry and its lines are all required';
  END IF;
  -- No signed-in caller holds EXECUTE (below); a grant restored by hand would meet this check first.
  PERFORM public.assert_caller_acts_for('issue_note_atomic', v_firm, v_client, '[["accounting","write","Executive"]]'::jsonb);
  IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = v_client AND c.firm_id = v_firm) THEN
    RAISE EXCEPTION 'issue_note_atomic: client % is not a client of firm %', v_client, v_firm USING ERRCODE = '42501';
  END IF;
  PERFORM public.carry_audit_actor(p_entry->>'audit_actor', p_entry->>'created_by', v_firm);

  -- 1. THE LOCK. A second issue of this note waits here and then finds it issued.
  IF v_kind = 'credit_note' THEN
    SELECT n.id, n.credit_note_no AS note_no, n.credit_note_date AS on_date, n.customer_id AS party, n.sales_invoice_id AS document_id, n.status, n.deleted_at, n.total_paise,
           n.txn_currency AS ccy, n.txn_total, n.exchange_rate, n.rate_basis, n.books_rate, n.books_rate_source
      INTO v_note FROM public.credit_notes n WHERE n.id = v_note_id AND n.firm_id = v_firm AND n.client_id = v_client FOR UPDATE;
  ELSIF v_kind = 'sales_debit_note' THEN
    SELECT n.id, n.debit_note_no AS note_no, n.debit_note_date AS on_date, n.customer_id AS party, n.sales_invoice_id AS document_id, n.status, n.deleted_at, n.total_paise,
           n.txn_currency AS ccy, n.txn_total, n.exchange_rate, n.rate_basis, n.books_rate, n.books_rate_source
      INTO v_note FROM public.sales_debit_notes n WHERE n.id = v_note_id AND n.firm_id = v_firm AND n.client_id = v_client FOR UPDATE;
  ELSIF v_kind = 'debit_note' THEN
    SELECT n.id, n.debit_note_no AS note_no, n.debit_note_date AS on_date, n.vendor_id AS party, n.purchase_bill_id AS document_id, n.status, n.deleted_at, n.total_paise,
           n.txn_currency AS ccy, n.txn_total, n.exchange_rate, n.rate_basis, n.books_rate, n.books_rate_source
      INTO v_note FROM public.debit_notes n WHERE n.id = v_note_id AND n.firm_id = v_firm AND n.client_id = v_client FOR UPDATE;
  ELSE
    SELECT n.id, n.credit_note_no AS note_no, n.credit_note_date AS on_date, n.vendor_id AS party, n.purchase_bill_id AS document_id, n.status, n.deleted_at, n.total_paise,
           n.txn_currency AS ccy, n.txn_total, n.exchange_rate, n.rate_basis, n.books_rate, n.books_rate_source
      INTO v_note FROM public.purchase_credit_notes n WHERE n.id = v_note_id AND n.firm_id = v_firm AND n.client_id = v_client FOR UPDATE;
  END IF;
  IF v_note.id IS NULL THEN
    RAISE EXCEPTION 'issue_note_atomic: % is not a note of this client', v_note_id USING ERRCODE = '42501';
  END IF;
  IF v_note.status IS DISTINCT FROM 'draft' OR v_note.deleted_at IS NOT NULL THEN
    RAISE EXCEPTION 'issue_note_atomic: the note is % and not a draft', CASE WHEN v_note.deleted_at IS NOT NULL THEN 'removed' ELSE COALESCE(v_note.status, 'unknown') END
      USING ERRCODE = '55000';
  END IF;
  v_abroad := upper(COALESCE(v_note.ccy, 'INR')) <> 'INR';
  v_total := CASE WHEN v_abroad THEN COALESCE(v_note.txn_total, 0) ELSE v_note.total_paise END;
  -- What was worked out was worked out from this note as it stood: a draft edited meanwhile is prepared again.
  IF v_note.document_id IS DISTINCT FROM NULLIF(p_note->>'document_id', '')::uuid OR v_total IS DISTINCT FROM NULLIF(p_note->>'total', '')::bigint
     OR v_note.total_paise IS DISTINCT FROM NULLIF(p_note->>'total_paise', '')::bigint THEN
    RAISE EXCEPTION 'issue_note_atomic: % changed while this was being prepared', v_note.note_no USING ERRCODE = 'VP001';
  END IF;
  -- The entry is this note's own: its number, its day, its source.
  IF p_entry->>'reference_no' IS DISTINCT FROM v_note.note_no OR NULLIF(p_entry->>'entry_date', '')::date IS DISTINCT FROM v_note.on_date
     OR p_entry->>'source_id' IS DISTINCT FROM v_note.id::text OR p_entry->>'source_type' IS DISTINCT FROM v_kind
     OR COALESCE((p_entry->>'is_posted')::boolean, false) IS NOT TRUE THEN
    RAISE EXCEPTION 'issue_note_atomic: the entry is not the posted entry of this note (number, date and source must be its own)' USING ERRCODE = '42501';
  END IF;
  IF (v_abroad AND v_party IS NULL) OR (NOT v_abroad AND (v_party IS NOT NULL OR v_applied_txn <> 0 OR v_exchange <> 0)) THEN
    RAISE EXCEPTION 'issue_note_atomic: a note in rupees is worth itself, and one in another currency says what it moved the party''s account by';
  END IF;

  -- 2. The document it corrects.
  IF v_note.document_id IS NOT NULL THEN
    IF v_kind IN ('credit_note', 'sales_debit_note') THEN
      SELECT d.id, d.invoice_no AS doc_no, d.status, d.deleted_at, COALESCE(d.txn_currency, 'INR') AS ccy, COALESCE(d.total_paise, 0) - COALESCE(d.round_off_paise, 0) AS charged,
             COALESCE(d.txn_total, 0) AS charged_txn, COALESCE(d.paid_paise, 0) AS paid, COALESCE(d.paid_txn, 0) AS paid_txn, COALESCE(d.credited_paise, 0) AS less,
             COALESCE(d.credited_txn, 0) AS less_txn, COALESCE(d.debit_note_paise, 0) AS more, COALESCE(d.debit_note_txn, 0) AS more_txn,
             COALESCE(d.outstanding_paise, 0) AS open_paise, COALESCE(d.txn_outstanding, 0) AS open_txn
        INTO v_doc FROM public.client_sales_invoices d WHERE d.id = v_note.document_id AND d.firm_id = v_firm AND d.client_id = v_client FOR NO KEY UPDATE;
    ELSE
      SELECT d.id, d.bill_no AS doc_no, d.status, d.deleted_at, COALESCE(d.txn_currency, 'INR') AS ccy, COALESCE(d.total_paise, 0) - COALESCE(d.round_off_paise, 0) AS charged,
             COALESCE(d.txn_total, 0) AS charged_txn, COALESCE(d.paid_paise, 0) AS paid, COALESCE(d.paid_txn, 0) AS paid_txn, COALESCE(d.debited_paise, 0) AS less,
             COALESCE(d.debited_txn, 0) AS less_txn, COALESCE(d.credit_note_paise, 0) AS more, COALESCE(d.credit_note_txn, 0) AS more_txn,
             COALESCE(d.outstanding_paise, 0) AS open_paise, COALESCE(d.txn_outstanding, 0) AS open_txn
        INTO v_doc FROM public.purchase_bills d WHERE d.id = v_note.document_id AND d.firm_id = v_firm AND d.client_id = v_client FOR NO KEY UPDATE;
    END IF;
    IF v_doc.id IS NULL THEN
      RAISE EXCEPTION 'issue_note_atomic: document % is not part of this client''s books', v_note.document_id USING ERRCODE = '42501';
    END IF;
    IF v_doc.paid IS DISTINCT FROM NULLIF(v_expect->>'paid_paise', '')::bigint OR v_doc.paid_txn IS DISTINCT FROM NULLIF(v_expect->>'paid_txn', '')::bigint
       OR v_doc.less IS DISTINCT FROM NULLIF(v_expect->>'less_paise', '')::bigint OR v_doc.less_txn IS DISTINCT FROM NULLIF(v_expect->>'less_txn', '')::bigint
       OR v_doc.more IS DISTINCT FROM NULLIF(v_expect->>'more_paise', '')::bigint OR v_doc.more_txn IS DISTINCT FROM NULLIF(v_expect->>'more_txn', '')::bigint
       OR v_doc.status IS DISTINCT FROM v_expect->>'status' THEN
      RAISE EXCEPTION 'issue_note_atomic: % changed while this was being prepared', v_doc.doc_no USING ERRCODE = 'VP001';
    END IF;
    IF v_doc.status IN ('draft', 'cancelled') OR v_doc.deleted_at IS NOT NULL OR upper(v_doc.ccy) <> upper(COALESCE(v_note.ccy, 'INR')) THEN
      RAISE EXCEPTION 'issue_note_atomic: % (%, %) cannot take this note', v_doc.doc_no, v_doc.status, v_doc.ccy;
    END IF;
    v_open := CASE WHEN v_abroad THEN v_doc.open_txn ELSE v_doc.open_paise END;
    IF v_lowers THEN
      -- A note takes back no more than was charged, with the notes already issued counted under this lock (CGST Act s.34(1)): two issued at once cannot pass it together.
      IF v_kind = 'credit_note' THEN
      SELECT COALESCE(sum(CASE WHEN v_abroad THEN COALESCE(n.txn_total, 0) ELSE n.total_paise END), 0) INTO v_before
        FROM public.credit_notes n WHERE n.firm_id = v_firm AND n.client_id = v_client AND n.sales_invoice_id = v_doc.id AND n.id <> v_note.id AND n.status IN ('issued', 'applied') AND n.deleted_at IS NULL;
      ELSE
      SELECT COALESCE(sum(CASE WHEN v_abroad THEN COALESCE(n.txn_total, 0) ELSE n.total_paise END), 0) INTO v_before
        FROM public.debit_notes n WHERE n.firm_id = v_firm AND n.client_id = v_client AND n.purchase_bill_id = v_doc.id AND n.id <> v_note.id AND n.status IN ('issued', 'applied') AND n.deleted_at IS NULL;
      END IF;
      IF v_total + v_before > (CASE WHEN v_abroad THEN v_doc.charged_txn + v_doc.more_txn ELSE v_doc.charged + v_doc.more END) THEN
        RAISE EXCEPTION 'issue_note_atomic: % changed while this was being prepared: the notes on it now come to more than it charged', v_doc.doc_no USING ERRCODE = 'VP001';
      END IF;
      IF v_applied < 0 OR v_applied_txn < 0 OR v_applied > GREATEST(v_doc.open_paise, 0) OR (CASE WHEN v_abroad THEN v_applied_txn ELSE v_applied END) <> LEAST(v_total, GREATEST(v_open, 0)) THEN
        RAISE EXCEPTION 'issue_note_atomic: % of the note is taken off %, which owes %', CASE WHEN v_abroad THEN v_applied_txn ELSE v_applied END, v_doc.doc_no, v_open;
      END IF;
      v_open := v_open - CASE WHEN v_abroad THEN v_applied_txn ELSE v_applied END;
    ELSE
      IF v_applied < 0 OR (CASE WHEN v_abroad THEN v_applied_txn ELSE v_applied END) <> v_total THEN
        RAISE EXCEPTION 'issue_note_atomic: a note that raises % is all added to it', v_doc.doc_no;
      END IF;
      v_open := v_open + CASE WHEN v_abroad THEN v_applied_txn ELSE v_applied END;
    END IF;
    v_status := CASE WHEN v_open <= 0 THEN 'paid' WHEN v_doc.paid + v_doc.less + CASE WHEN v_lowers THEN v_applied ELSE 0 END > 0 THEN 'partially_paid' ELSE v_doc.status END;
    IF v_applied > 0 OR v_applied_txn > 0 THEN
      IF v_kind = 'credit_note' THEN
        UPDATE public.client_sales_invoices SET credited_paise = COALESCE(credited_paise, 0) + v_applied, credited_txn = credited_txn + CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
               status = v_status, updated_at = now() WHERE id = v_doc.id;
        INSERT INTO public.credit_note_allocations (firm_id, credit_note_id, sales_invoice_id, allocated_paise, allocated_txn)
        VALUES (v_firm, v_note.id, v_doc.id, v_applied, CASE WHEN v_abroad THEN v_applied_txn END);
      ELSIF v_kind = 'sales_debit_note' THEN
        UPDATE public.client_sales_invoices SET debit_note_paise = COALESCE(debit_note_paise, 0) + v_applied, debit_note_txn = debit_note_txn + CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
               status = v_status, updated_at = now() WHERE id = v_doc.id;
        INSERT INTO public.sales_debit_note_allocations (firm_id, debit_note_id, sales_invoice_id, allocated_paise, allocated_txn)
        VALUES (v_firm, v_note.id, v_doc.id, v_applied, CASE WHEN v_abroad THEN v_applied_txn END);
      ELSIF v_kind = 'debit_note' THEN
        UPDATE public.purchase_bills SET debited_paise = COALESCE(debited_paise, 0) + v_applied, debited_txn = debited_txn + CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
               status = v_status, updated_at = now() WHERE id = v_doc.id;
        INSERT INTO public.debit_note_allocations (firm_id, debit_note_id, purchase_bill_id, allocated_paise, allocated_txn)
        VALUES (v_firm, v_note.id, v_doc.id, v_applied, CASE WHEN v_abroad THEN v_applied_txn END);
      ELSE
        UPDATE public.purchase_bills SET credit_note_paise = COALESCE(credit_note_paise, 0) + v_applied, credit_note_txn = credit_note_txn + CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
               status = v_status, updated_at = now() WHERE id = v_doc.id;
        INSERT INTO public.purchase_credit_note_allocations (firm_id, credit_note_id, purchase_bill_id, allocated_paise, allocated_txn)
        VALUES (v_firm, v_note.id, v_doc.id, v_applied, CASE WHEN v_abroad THEN v_applied_txn END);
      END IF;
    END IF;
  ELSIF v_applied <> 0 OR v_applied_txn <> 0 OR v_abroad THEN
    RAISE EXCEPTION 'issue_note_atomic: a note against no document is in rupees and is put against nothing';
  END IF;

  -- 3. The entry, by the ledger's own writer: it asks the balance and whether the year is closed, and answers a retry with the entry that is already there.
  v_entry := public.post_journal_atomic(p_entry, p_lines);
  IF NOT EXISTS (SELECT 1 FROM public.journal_entries e WHERE e.id = v_entry AND e.firm_id = v_firm AND e.client_id = v_client AND e.source_type = v_kind AND e.source_id = v_note.id
                    AND e.is_posted AND e.deleted_at IS NULL AND NOT COALESCE(e.is_reversed, false)) THEN
    RAISE EXCEPTION 'issue_note_atomic: the ledger entry under this note''s number and date is not this note''s own' USING ERRCODE = '42501';
  END IF;
  IF v_exchange <> 0 AND NOT EXISTS (SELECT 1 FROM public.fx_adjustments f WHERE f.firm_id = v_firm AND f.document_type = v_kind AND f.document_id = v_note.id AND f.journal_entry_id = v_entry) THEN
    INSERT INTO public.fx_adjustments (firm_id, client_id, kind, document_type, document_id, currency, original_rate, settlement_rate, base_delta_paise, journal_entry_id, rate_source, created_by)
    VALUES (v_firm, v_client, 'realized', v_kind, v_note.id, v_note.ccy, v_note.exchange_rate, CASE WHEN v_note.rate_basis = 'own_day_rate' THEN v_note.books_rate ELSE v_note.exchange_rate END,
            v_exchange, v_entry, CASE WHEN v_note.rate_basis = 'own_day_rate' THEN v_note.books_rate_source ELSE 'document' END, NULLIF(p_entry->>'created_by', '')::uuid);
  END IF;

  -- 4. The note.
  IF v_kind = 'credit_note' THEN
    UPDATE public.credit_notes SET status = 'issued', journal_entry_id = v_entry, applied_paise = v_applied, applied_txn = CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
           party_paise = CASE WHEN v_abroad THEN v_party END, updated_at = now() WHERE id = v_note.id;
  ELSIF v_kind = 'sales_debit_note' THEN
    UPDATE public.sales_debit_notes SET status = 'issued', journal_entry_id = v_entry, applied_paise = v_applied, applied_txn = CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
           party_paise = CASE WHEN v_abroad THEN v_party END, updated_at = now() WHERE id = v_note.id;
  ELSIF v_kind = 'debit_note' THEN
    UPDATE public.debit_notes SET status = 'issued', journal_entry_id = v_entry, applied_paise = v_applied, applied_txn = CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
           party_paise = CASE WHEN v_abroad THEN v_party END WHERE id = v_note.id;
  ELSE
    UPDATE public.purchase_credit_notes SET status = 'issued', journal_entry_id = v_entry, applied_paise = v_applied, applied_txn = CASE WHEN v_abroad THEN v_applied_txn ELSE 0 END,
           party_paise = CASE WHEN v_abroad THEN v_party END WHERE id = v_note.id;
  END IF;
  RETURN jsonb_build_object('journal_entry_id', v_entry, 'document_status', v_status);
END
$function$;

ALTER TABLE public.tds_certificates DROP CONSTRAINT IF EXISTS tds_certificates_certificate_type_check;
ALTER TABLE public.tds_certificates ADD CONSTRAINT tds_certificates_certificate_type_check CHECK (certificate_type IN ('16', '16A', '16B', '16C'));
ALTER TABLE public.customers DROP COLUMN IF EXISTS tcs_statement_status, DROP COLUMN IF EXISTS tcs_opts_out_of_new_regime;
DROP INDEX IF EXISTS public.client_sales_invoices_tcs_idx;
ALTER TABLE public.client_sales_invoices
  DROP CONSTRAINT IF EXISTS client_sales_invoices_tcs_is_whole_or_absent, DROP CONSTRAINT IF EXISTS client_sales_invoices_tcs_reason_check,
  DROP CONSTRAINT IF EXISTS client_sales_invoices_tcs_certificate_check,
  DROP COLUMN IF EXISTS tcs_kind, DROP COLUMN IF EXISTS tcs_part_paise, DROP COLUMN IF EXISTS tcs_base_paise, DROP COLUMN IF EXISTS tcs_rate_bps,
  DROP COLUMN IF EXISTS tcs_paise, DROP COLUMN IF EXISTS tcs_reason, DROP COLUMN IF EXISTS tcs_certificate_no;
DELETE FROM public.chart_of_accounts c
 WHERE c.system_account_key = 'tcs_payable' AND c.client_id IS NULL
   AND NOT EXISTS (SELECT 1 FROM public.journal_lines l WHERE l.account_id = c.id)
   AND NOT EXISTS (SELECT 1 FROM public.chart_of_accounts k WHERE k.parent_id = c.id);
COMMIT;
