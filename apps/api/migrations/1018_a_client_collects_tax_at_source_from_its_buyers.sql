-- Migration 1018: a client collects income tax at source from its buyers (ledger POST-A-590).
--
-- WHAT WAS MISSING
--     Section 394 of the Income-tax Act, 2025 (section 206C of the 1961 Act before it) makes a seller of scrap, timber, liquor, coal, a motor vehicle above Rs 10 lakh and the
--     rest of its Table collect tax from the buyer, pay it over by the 7th and file Form 143 each quarter. The product held the due dates and nothing else: no invoice could carry
--     the tax, no ledger owed it, and the statement could only be typed.
--
-- WHAT THIS DOES
--   1. client_sales_invoices: what the sale is under the Table, the amount the tax is on, its rate, the tax, and what changed the rate. The tax is in total_paise, because the
--      buyer owes it, and in no GST figure. NULL tcs_kind is an invoice no tax is collected on, and then every other column is empty: every invoice that exists is one.
--   2. TCS Payable: a ledger for every firm that has a chart, apart from TDS Payable, because what was collected and what was deducted are paid and reported apart.
--   3. issue_note_atomic: a credit note takes back no more than was charged for the goods. The tax collected is not the seller's to give back, so it is left out of that limit.
--      Restated from migration 1006, which defined it last; only that one expression moves.
--   4. customers: what the quarterly statement asks of a buyer and nothing else records (the kind of person, and whether they opted out of the new tax regime). NULL is nobody
--      having said.
--   5. tds_certificates: the certificate of tax collected (Form 133, Form 27D before it).
-- No figure of any existing document or entry moves.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.client_sales_invoices
  ADD COLUMN IF NOT EXISTS tcs_kind           TEXT,
  ADD COLUMN IF NOT EXISTS tcs_part_paise     BIGINT,
  ADD COLUMN IF NOT EXISTS tcs_base_paise     BIGINT  NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS tcs_rate_bps       INTEGER NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS tcs_paise          BIGINT  NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS tcs_reason         TEXT,
  ADD COLUMN IF NOT EXISTS tcs_certificate_no TEXT;

ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_tcs_is_whole_or_absent;
ALTER TABLE public.client_sales_invoices ADD CONSTRAINT client_sales_invoices_tcs_is_whole_or_absent CHECK (
  CASE WHEN tcs_kind IS NULL
       THEN tcs_part_paise IS NULL AND tcs_base_paise = 0 AND tcs_rate_bps = 0 AND tcs_paise = 0 AND tcs_reason IS NULL AND tcs_certificate_no IS NULL
       ELSE tcs_base_paise > 0 AND tcs_rate_bps BETWEEN 0 AND 2000 AND tcs_paise BETWEEN 0 AND tcs_base_paise AND COALESCE(txn_currency, 'INR') = 'INR'
            AND (tcs_part_paise IS NULL OR tcs_part_paise = tcs_base_paise) END);
ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_tcs_reason_check;
ALTER TABLE public.client_sales_invoices ADD CONSTRAINT client_sales_invoices_tcs_reason_check CHECK (
  tcs_reason IS NULL OR (tcs_reason IN ('A', 'B', 'C', 'Z') AND (tcs_reason <> 'B' OR tcs_paise = 0)));
ALTER TABLE public.client_sales_invoices DROP CONSTRAINT IF EXISTS client_sales_invoices_tcs_certificate_check;
ALTER TABLE public.client_sales_invoices ADD CONSTRAINT client_sales_invoices_tcs_certificate_check CHECK (
  (COALESCE(tcs_reason, '') = 'A') = (tcs_certificate_no IS NOT NULL) AND (tcs_certificate_no IS NULL OR tcs_certificate_no ~ '^([A-Z0-9]{10}|[A-Z0-9]{15})$'));
CREATE INDEX IF NOT EXISTS client_sales_invoices_tcs_idx ON public.client_sales_invoices (client_id, invoice_date) WHERE tcs_kind IS NOT NULL;
COMMENT ON COLUMN public.client_sales_invoices.tcs_kind IS 'Migration 1018: what the sale is under section 394(1) of the Income-tax Act, 2025 (domain/tcs/heads.py). NULL: no tax is collected on it.';
COMMENT ON COLUMN public.client_sales_invoices.tcs_part_paise IS 'Migration 1018: the part of the invoice the tax is on, where a person said it is not the whole. NULL: the whole.';
COMMENT ON COLUMN public.client_sales_invoices.tcs_paise IS 'Migration 1018: income tax collected from the buyer. In total_paise and in no GST figure.';
COMMENT ON COLUMN public.client_sales_invoices.tcs_reason IS 'Migration 1018: the letter of Annexure 6 of Form 143: A certificate, B declaration, C no PAN, Z notification.';

ALTER TABLE public.customers
  ADD COLUMN IF NOT EXISTS tcs_statement_status       SMALLINT,
  ADD COLUMN IF NOT EXISTS tcs_opts_out_of_new_regime BOOLEAN;
ALTER TABLE public.customers DROP CONSTRAINT IF EXISTS customers_tcs_statement_status_check;
ALTER TABLE public.customers ADD CONSTRAINT customers_tcs_statement_status_check CHECK (tcs_statement_status IS NULL OR tcs_statement_status BETWEEN 1 AND 10);
COMMENT ON COLUMN public.customers.tcs_statement_status IS 'Migration 1018: which of the ten kinds of person Form 143 takes (its Annexure 8), where the PAN does not say. NULL: nobody has said.';
COMMENT ON COLUMN public.customers.tcs_opts_out_of_new_regime IS 'Migration 1018: whether the buyer opts out of section 202(1), which Form 143 asks. NULL: nobody has said.';

ALTER TABLE public.tds_certificates DROP CONSTRAINT IF EXISTS tds_certificates_certificate_type_check;
ALTER TABLE public.tds_certificates ADD CONSTRAINT tds_certificates_certificate_type_check CHECK (certificate_type IN ('16', '16A', '16B', '16C', '27D'));

INSERT INTO public.chart_of_accounts
  (firm_id, client_id, account_code, account_name, account_type, account_subtype, is_active, system_account_key)
SELECT DISTINCT c.firm_id, NULL::uuid,
       CASE WHEN EXISTS (SELECT 1 FROM public.chart_of_accounts x WHERE x.firm_id = c.firm_id AND x.account_code = '2017') THEN '2017-TCS' ELSE '2017' END,
       'TCS Payable', 'Liability', 'Current Liability', TRUE, 'tcs_payable'
  FROM public.chart_of_accounts c
 WHERE c.client_id IS NULL
   AND NOT EXISTS (SELECT 1 FROM public.chart_of_accounts r
                    WHERE r.firm_id = c.firm_id AND r.client_id IS NULL AND (r.system_account_key = 'tcs_payable' OR lower(r.account_name) = 'tcs payable'))
ON CONFLICT DO NOTHING;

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
      SELECT d.id, d.invoice_no AS doc_no, d.status, d.deleted_at, COALESCE(d.txn_currency, 'INR') AS ccy, COALESCE(d.total_paise, 0) - COALESCE(d.round_off_paise, 0) - COALESCE(d.tcs_paise, 0) AS charged,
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

REVOKE ALL ON FUNCTION public.issue_note_atomic(jsonb, jsonb, jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.issue_note_atomic(jsonb, jsonb, jsonb) TO service_role;

COMMIT;
