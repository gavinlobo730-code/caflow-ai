-- Rollback of migration 1006. Refused once a note in a foreign currency, or a note put against a second document, is on record: neither could be told without the columns.
BEGIN;
DO $$
DECLARE
  v_any boolean;
BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'credit_notes' AND column_name = 'txn_currency') THEN
    EXECUTE 'SELECT EXISTS (SELECT 1 FROM public.credit_notes WHERE txn_currency <> ''INR'') OR EXISTS (SELECT 1 FROM public.debit_notes WHERE txn_currency <> ''INR'') OR EXISTS (SELECT 1 FROM public.sales_debit_notes WHERE txn_currency <> ''INR'') OR EXISTS (SELECT 1 FROM public.purchase_credit_notes WHERE txn_currency <> ''INR'') OR EXISTS (SELECT 1 FROM public.credit_note_allocations WHERE applied_on IS NOT NULL) OR EXISTS (SELECT 1 FROM public.debit_note_allocations WHERE applied_on IS NOT NULL)' INTO v_any;
    IF v_any THEN
      RAISE EXCEPTION 'migration 1006 rollback: a credit or debit note in a foreign currency, or one put against a second document, is on record';
    END IF;
  END IF;
END $$;
CREATE OR REPLACE FUNCTION public.settle_receipt_atomic__unguarded(
  p_receipt jsonb,
  p_journal_entry jsonb,
  p_journal_lines jsonb,
  p_allocations jsonb
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $$
DECLARE
  v_journal_id        uuid;
  v_receipt_id        uuid;
  v_receipt_row       public.receipts;
  v_invoice_id        uuid;
  v_invoice_status     text;
  v_invoice_customer  uuid;      -- migration 785
  v_total_paise       bigint;
  v_paid_paise        bigint;
  v_credited_paise    bigint;
  v_debit_note_paise  bigint;
  v_allocated_paise   bigint;
  v_new_paid          bigint;
  v_new_status        text;
  v_alloc_results     jsonb := '[]'::jsonb;
  v_total_debit       bigint;
  v_total_credit      bigint;
  -- migration 781: a receipt in a foreign currency
  v_ccy               text := upper(COALESCE(NULLIF(btrim(p_receipt->>'txn_currency'), ''), 'INR'));
  v_foreign           boolean;
  v_invoice_ccy       text;
  v_txn_total         bigint;
  v_paid_txn          bigint;
  v_allocated_txn     bigint;
  v_new_paid_txn      bigint;
  v_expect_paid       bigint;
  v_expect_paid_txn   bigint;
  v_expect_credited   bigint;
  v_readings_agree    boolean;
  v_fx                jsonb := p_receipt->'fx_adjustment';
  v_fx_delta          bigint := 0;
BEGIN
  v_foreign := v_ccy <> 'INR';

  -- 0. Balance/non-zero guard (mirrors phase2_journal_service._create_journal)
  SELECT COALESCE(sum(COALESCE((l->>'debit_paise')::bigint, 0)), 0),
         COALESCE(sum(COALESCE((l->>'credit_paise')::bigint, 0)), 0)
    INTO v_total_debit, v_total_credit
    FROM jsonb_array_elements(p_journal_lines) AS l;

  IF v_total_debit <> v_total_credit THEN
    RAISE EXCEPTION 'settle_receipt_atomic: journal imbalance debit=% credit=% for ref=%',
      v_total_debit, v_total_credit, p_journal_entry->>'reference_no';
  END IF;
  IF v_total_debit = 0 THEN
    RAISE EXCEPTION 'settle_receipt_atomic: refusing to post a zero-value journal entry for ref=%',
      p_journal_entry->>'reference_no';
  END IF;

  -- 1. Journal header. The three rate columns are what the posting kernel stamps when a rate was chosen (migration 781): for a
  -- rupee receipt the payload carries none of them and the row takes the same values the column defaults gave it.
  INSERT INTO public.journal_entries (
    firm_id, client_id, entry_date, reference_no, narration, entry_type,
    is_posted, status, posted_at, posted_by, created_by, source_type, source_id,
    rate_overridden, rate_selected_by, rate_selected_at
  )
  VALUES (
    (p_journal_entry->>'firm_id')::uuid,
    (p_journal_entry->>'client_id')::uuid,
    (p_journal_entry->>'entry_date')::date,
    p_journal_entry->>'reference_no',
    p_journal_entry->>'narration',
    p_journal_entry->>'entry_type',
    COALESCE((p_journal_entry->>'is_posted')::boolean, true),
    COALESCE(p_journal_entry->>'status', 'posted'),
    NULLIF(p_journal_entry->>'posted_at', '')::timestamptz,
    NULLIF(p_journal_entry->>'posted_by', '')::uuid,
    NULLIF(p_journal_entry->>'created_by', '')::uuid,
    p_journal_entry->>'source_type',
    NULLIF(p_journal_entry->>'source_id', '')::uuid,
    COALESCE((p_journal_entry->>'rate_overridden')::boolean, false),
    NULLIF(p_journal_entry->>'rate_selected_by', '')::uuid,
    NULLIF(p_journal_entry->>'rate_selected_at', '')::timestamptz
  )
  RETURNING id INTO v_journal_id;

  -- 2. Journal lines (same transaction -- no orphan header possible)
  -- `line_order` (migration 781): the position each line held in the array, as post_journal_atomic and edit_posted_journal record it
  -- (migration 384). This function never did, so a receipt's lines were shown in the fallback order (debits, then credits); a foreign
  -- receipt used to be posted through post_journal_atomic and would have lost the order it had.
  INSERT INTO public.journal_lines (
    journal_entry_id, account_id, debit_paise, credit_paise, narration,
    txn_currency, base_currency, exchange_rate, txn_debit, txn_credit,
    rate_source, rate_type, rate_date, line_order
  )
  SELECT
    v_journal_id,
    (l->>'account_id')::uuid,
    COALESCE((l->>'debit_paise')::bigint, 0),
    COALESCE((l->>'credit_paise')::bigint, 0),
    l->>'narration',
    COALESCE(NULLIF(l->>'txn_currency', ''), 'INR'),
    COALESCE(NULLIF(l->>'base_currency', ''), 'INR'),
    COALESCE((l->>'exchange_rate')::numeric, 1),
    NULLIF(l->>'txn_debit', '')::bigint,
    NULLIF(l->>'txn_credit', '')::bigint,
    l->>'rate_source',
    COALESCE(NULLIF(l->>'rate_type', ''), 'booking'),
    NULLIF(l->>'rate_date', '')::date,
    (ord - 1)::integer
  FROM jsonb_array_elements(p_journal_lines) WITH ORDINALITY AS t(l, ord);

  -- 3. Receipt row. The eight currency columns (migration 781) default to what the table's own defaults are, so a rupee receipt,
  -- whose payload names none of them, is stored exactly as it was.
  INSERT INTO public.receipts (
    id, firm_id, client_id, customer_id, receipt_no, receipt_date, amount_paise,
    tds_paise, unallocated_paise, payment_mode, reference_no, notes,
    bank_account_id, gst_rate_bps, place_of_supply, is_interstate,
    journal_entry_id, created_at,
    txn_currency, exchange_rate, txn_amount, rate_source, rate_type, rate_date, rate_selected_by, rate_overridden,
    registration_gstin,  -- migration 795 (POST-B-091)
    writeoff_paise, writeoff_kind   -- migration 826 (POST-B-172)
  )
  VALUES (
    COALESCE(NULLIF(p_receipt->>'id', '')::uuid, gen_random_uuid()),
    (p_receipt->>'firm_id')::uuid,
    (p_receipt->>'client_id')::uuid,
    (p_receipt->>'customer_id')::uuid,
    p_receipt->>'receipt_no',
    (p_receipt->>'receipt_date')::date,
    COALESCE((p_receipt->>'amount_paise')::bigint, 0),
    COALESCE((p_receipt->>'tds_paise')::bigint, 0),
    COALESCE((p_receipt->>'unallocated_paise')::bigint, 0),
    COALESCE(NULLIF(p_receipt->>'payment_mode', ''), 'bank'),
    p_receipt->>'reference_no',
    p_receipt->>'notes',
    NULLIF(p_receipt->>'bank_account_id', '')::uuid,
    NULLIF(p_receipt->>'gst_rate_bps', '')::integer,
    NULLIF(p_receipt->>'place_of_supply', ''),
    NULLIF(p_receipt->>'is_interstate', '')::boolean,
    v_journal_id,
    COALESCE((p_receipt->>'created_at')::timestamptz, now()),
    v_ccy,
    COALESCE(NULLIF(p_receipt->>'exchange_rate', '')::numeric, 1),
    NULLIF(p_receipt->>'txn_amount', '')::bigint,
    NULLIF(p_receipt->>'rate_source', ''),
    COALESCE(NULLIF(p_receipt->>'rate_type', ''), 'booking'),
    NULLIF(p_receipt->>'rate_date', '')::date,
    NULLIF(p_receipt->>'rate_selected_by', '')::uuid,
    COALESCE((p_receipt->>'rate_overridden')::boolean, false),
    NULLIF(btrim(p_receipt->>'registration_gstin'), ''),
    COALESCE((p_receipt->>'writeoff_paise')::bigint, 0),
    NULLIF(btrim(p_receipt->>'writeoff_kind'), '')
  )
  RETURNING * INTO v_receipt_row;

  v_receipt_id := v_receipt_row.id;

  -- 4. Allocations -- pre-aggregate duplicate rows per invoice, then lock,
  -- re-validate, update, record. (See migration 162 for the full rationale on
  -- pre-aggregation and row locking -- unchanged here.)
  --
  -- A FOREIGN receipt (migration 781) settles each invoice in TWO amounts: `allocated_txn`, the foreign money applied, and
  -- `allocated_paise`, the rupees of receivable it relieves at the INVOICE's own booked rate. The second was worked out by the
  -- caller from a read of the invoice taken before this transaction, so each row also says what that read saw
  -- (`expect_paid_paise`, `expect_paid_txn`, `expect_credited_paise`) and the row, once locked, must still say the same: if
  -- another settlement or a credit note landed in between, the rupee figure (and the journal built from it) is stale and the
  -- whole receipt is refused (state RC001) for the caller to prepare again. Nothing is recomputed here, so there
  -- is no second copy of the conversion rule.
  FOR v_invoice_id, v_allocated_paise, v_allocated_txn, v_expect_paid, v_expect_paid_txn, v_expect_credited, v_readings_agree IN
    SELECT (x->>'sales_invoice_id')::uuid,
           sum(COALESCE((x->>'allocated_paise')::bigint, 0)),
           sum(COALESCE(NULLIF(x->>'allocated_txn', '')::bigint, 0)),
           min(NULLIF(x->>'expect_paid_paise', '')::bigint),
           min(NULLIF(x->>'expect_paid_txn', '')::bigint),
           min(NULLIF(x->>'expect_credited_paise', '')::bigint),
           -- several rows for one invoice are one settlement, so they must say ONE thing about what was read of it
           count(DISTINCT COALESCE(x->>'expect_paid_paise', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_paid_txn', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_credited_paise', '')) = 1
      FROM jsonb_array_elements(p_allocations) AS x
     WHERE COALESCE((x->>'allocated_paise')::bigint, 0) > 0
        OR (v_foreign AND COALESCE(NULLIF(x->>'allocated_txn', '')::bigint, 0) > 0)
     GROUP BY (x->>'sales_invoice_id')::uuid
     -- migration 785 (POST-A-581): in one order, so two receipts across the same invoices cannot each lock one and wait for the
     -- other (a deadlock, one of them killed). The supplier payment's function has taken its bills this way since migration 784.
     ORDER BY 1
  LOOP
    SELECT status, total_paise, paid_paise, credited_paise, debit_note_paise,
           upper(COALESCE(NULLIF(btrim(txn_currency), ''), 'INR')), COALESCE(txn_total, 0), COALESCE(paid_txn, 0), customer_id
      INTO v_invoice_status, v_total_paise, v_paid_paise, v_credited_paise, v_debit_note_paise,
           v_invoice_ccy, v_txn_total, v_paid_txn, v_invoice_customer
      FROM public.client_sales_invoices
     WHERE id = v_invoice_id
       AND firm_id = (p_receipt->>'firm_id')::uuid
       AND client_id = (p_receipt->>'client_id')::uuid
     FOR UPDATE;

    IF NOT FOUND THEN
      RAISE EXCEPTION 'settle_receipt_atomic: invoice % is not part of this client''s books', v_invoice_id;
    END IF;

    -- One customer's receipt does not settle another customer's invoice (migration 785, POST-A-580): both statements would be
    -- wrong, one showing an invoice paid by a receipt it never made and the other no advance. The API refuses it first, in a
    -- person's words; this is the second lock.
    IF v_invoice_customer IS DISTINCT FROM NULLIF(p_receipt->>'customer_id', '')::uuid THEN
      RAISE EXCEPTION 'settle_receipt_atomic: invoice % was issued to another customer', v_invoice_id;
    END IF;

    -- task #227: a draft invoice was never issued (no AR journal exists to
    -- settle) and a cancelled one is terminal -- neither can be settled.
    IF v_invoice_status IN ('draft', 'cancelled') THEN
      RAISE EXCEPTION 'settle_receipt_atomic: invoice % is % and cannot receive a payment',
        v_invoice_id, v_invoice_status;
    END IF;

    -- A sales debit note (CGST Act sec 34(3)) increases what's collectible.
    v_total_paise := v_total_paise + COALESCE(v_debit_note_paise, 0);

    v_new_paid := COALESCE(v_paid_paise, 0) + v_allocated_paise;

    -- A FOREIGN receipt's amounts mean something only against the invoice the caller read, so whether the invoice still reads the
    -- same is asked BEFORE any amount is judged: a receipt that lost a race is told so (RC001, prepare it again), never that its
    -- stale rupee figure "exceeds the outstanding", which is what the amount check below would say of the same receipt.
    IF v_foreign THEN
      IF v_invoice_ccy <> v_ccy THEN
        RAISE EXCEPTION 'settle_receipt_atomic: the receipt is in % and invoice % is billed in %', v_ccy, v_invoice_id, v_invoice_ccy;
      END IF;
      IF v_allocated_txn <= 0 THEN
        RAISE EXCEPTION 'settle_receipt_atomic: the allocation to invoice % names no foreign amount', v_invoice_id;
      END IF;
      -- A foreign allocation that does not say what was read of the invoice cannot be checked at all: that is a caller's defect, said
      -- as one, and never the "changed" refusal a caller answers by preparing the receipt again.
      IF NOT v_readings_agree THEN
        RAISE EXCEPTION 'settle_receipt_atomic: the allocations to invoice % do not agree about what was read of the invoice', v_invoice_id;
      END IF;
      IF v_expect_paid IS NULL OR v_expect_paid_txn IS NULL THEN
        RAISE EXCEPTION 'settle_receipt_atomic: the allocation to invoice % does not say what was read of the invoice (expect_paid_paise, expect_paid_txn)', v_invoice_id;
      END IF;
      IF COALESCE(v_paid_paise, 0) <> v_expect_paid OR v_paid_txn <> v_expect_paid_txn
         OR (v_expect_credited IS NOT NULL AND COALESCE(v_credited_paise, 0) <> v_expect_credited) THEN
        -- RC001, a state of this function's own, and NOT serialization_failure (40001). PostgREST runs every request inside a
        -- transaction that its database library re-runs by itself when the server answers 40001 (read in PostgREST's source by the
        -- review of this change; not tried against the live gateway), and this refusal is permanent for the payload that met it
        -- (the figures have to be worked out again), so a re-run could only loop.
        RAISE EXCEPTION 'settle_receipt_atomic: invoice % changed while this receipt was being prepared', v_invoice_id
          USING ERRCODE = 'RC001';
      END IF;
    END IF;

    -- A RUPEE receipt does not settle an invoice billed in a foreign currency (migration 782). It moved the rupees paid and left the
    -- foreign amount paid at nothing, so the invoice read 'paid' by its rupee total with its whole foreign amount outstanding and no
    -- realised difference recorded. The API refuses it first, in a person's words; this is the second lock.
    IF NOT v_foreign AND v_invoice_ccy <> 'INR' THEN
      RAISE EXCEPTION 'settle_receipt_atomic: the receipt is in INR and invoice % is billed in %', v_invoice_id, v_invoice_ccy;
    END IF;

    IF v_new_paid + COALESCE(v_credited_paise, 0) > v_total_paise THEN
      RAISE EXCEPTION 'settle_receipt_atomic: allocation to invoice % (% paise) exceeds its outstanding',
        v_invoice_id, v_allocated_paise;
    END IF;

    IF v_foreign THEN
      IF v_allocated_txn > v_txn_total - v_paid_txn THEN
        RAISE EXCEPTION 'settle_receipt_atomic: allocation to invoice % (% in %) exceeds its outstanding',
          v_invoice_id, v_allocated_txn, v_ccy;
      END IF;
      v_new_paid_txn := v_paid_txn + v_allocated_txn;
      -- a foreign invoice is paid when its FOREIGN total is settled; the rupees clear exactly because the caller snaps the last
      -- settlement to what is left
      v_new_status := CASE WHEN v_new_paid_txn >= v_txn_total THEN 'paid' ELSE 'partially_paid' END;

      UPDATE public.client_sales_invoices
         SET paid_paise = v_new_paid, paid_txn = v_new_paid_txn, status = v_new_status
       WHERE id = v_invoice_id;

      INSERT INTO public.receipt_allocations (receipt_id, sales_invoice_id, allocated_paise, allocated_txn)
      VALUES (v_receipt_id, v_invoice_id, v_allocated_paise, v_allocated_txn);

      v_alloc_results := v_alloc_results || jsonb_build_object(
        'sales_invoice_id', v_invoice_id,
        'allocated_paise', v_allocated_paise,
        'allocated_txn', v_allocated_txn,
        'new_paid_paise', v_new_paid,
        'new_paid_txn', v_new_paid_txn,
        'new_status', v_new_status
      );
    ELSE
      v_new_status := CASE WHEN v_new_paid + COALESCE(v_credited_paise, 0) >= v_total_paise
                            THEN 'paid' ELSE 'partially_paid' END;

      UPDATE public.client_sales_invoices
         SET paid_paise = v_new_paid, status = v_new_status
       WHERE id = v_invoice_id;

      INSERT INTO public.receipt_allocations (receipt_id, sales_invoice_id, allocated_paise)
      VALUES (v_receipt_id, v_invoice_id, v_allocated_paise);

      v_alloc_results := v_alloc_results || jsonb_build_object(
        'sales_invoice_id', v_invoice_id,
        'allocated_paise', v_allocated_paise,
        'new_paid_paise', v_new_paid,
        'new_status', v_new_status
      );
    END IF;
  END LOOP;

  -- 5. The realised exchange difference of a foreign receipt (migration 781): the record of it is written with the receipt, the
  -- entry and the settlements, or not at all. It used to be a separate write after them.
  IF v_foreign AND v_fx IS NOT NULL AND jsonb_typeof(v_fx) = 'object' THEN
    v_fx_delta := COALESCE(NULLIF(v_fx->>'base_delta_paise', '')::bigint, 0);
    IF v_fx_delta <> 0 THEN
      INSERT INTO public.fx_adjustments (
        firm_id, client_id, kind, document_type, document_id, currency,
        settlement_rate, base_delta_paise, journal_entry_id, rate_source, created_by
      )
      VALUES (
        (p_receipt->>'firm_id')::uuid, (p_receipt->>'client_id')::uuid, 'realized', 'receipt', v_receipt_id, v_ccy,
        NULLIF(v_fx->>'settlement_rate', '')::numeric, v_fx_delta, v_journal_id,
        NULLIF(v_fx->>'rate_source', ''), NULLIF(v_fx->>'created_by', '')::uuid
      );
    END IF;
  END IF;

  RETURN jsonb_build_object(
    'receipt_id', v_receipt_id,
    'journal_entry_id', v_journal_id,
    'receipt', to_jsonb(v_receipt_row),
    'allocations', v_alloc_results,
    'realized_fx_paise', v_fx_delta
  );
END
$$;

CREATE OR REPLACE FUNCTION public.settle_payment_atomic__unguarded(
  p_payment jsonb,
  p_journal_entry jsonb,
  p_journal_lines jsonb,
  p_allocations jsonb
) RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $$
DECLARE
  v_firm              uuid := NULLIF(p_payment->>'firm_id', '')::uuid;
  v_client            uuid := NULLIF(p_payment->>'client_id', '')::uuid;
  v_vendor            uuid := NULLIF(p_payment->>'vendor_id', '')::uuid;
  v_payment_id        uuid := NULLIF(p_payment->>'id', '')::uuid;
  v_single_bill       uuid := NULLIF(p_payment->>'purchase_bill_id', '')::uuid;
  v_ccy               text := upper(COALESCE(NULLIF(btrim(p_payment->>'txn_currency'), ''), 'INR'));
  v_foreign           boolean;
  v_journal_id        uuid;
  v_row               jsonb;
  v_keys              text;
  v_payment_row       public.purchase_payments;
  v_total_debit       bigint;
  v_total_credit      bigint;
  v_bill_id           uuid;
  v_bills             integer := 0;
  v_total_allocated   bigint := 0;
  v_allocated_paise   bigint;
  v_allocated_txn     bigint;
  v_expect_paid       bigint;
  v_expect_paid_txn   bigint;
  v_expect_debited    bigint;
  v_readings_agree    boolean;
  v_bill              record;
  v_new_paid          bigint;
  v_new_paid_txn      bigint;
  v_new_status        text;
  v_alloc_results     jsonb := '[]'::jsonb;
  v_fx                jsonb := p_payment->'fx_adjustment';
  v_fx_delta          bigint := 0;
BEGIN
  v_foreign := v_ccy <> 'INR';

  -- The payment's id is the caller's, chosen before the call, because the entry names the payment it belongs to (source_id) and the
  -- reversal finds the entry by it. An entry that names another document is a caller's defect and is said as one.
  IF v_payment_id IS NULL THEN
    RAISE EXCEPTION 'settle_payment_atomic: the payment carries no id';
  END IF;
  IF NULLIF(p_journal_entry->>'source_id', '')::uuid IS DISTINCT FROM v_payment_id THEN
    RAISE EXCEPTION 'settle_payment_atomic: the entry does not name this payment as its source';
  END IF;

  -- A payment is recorded live: the reversal is its own act, with its own entry.
  IF COALESCE((p_payment->>'is_reversed')::boolean, false) THEN
    RAISE EXCEPTION 'settle_payment_atomic: a payment is not recorded as already reversed';
  END IF;
  -- The realised exchange difference of a foreign payment, read here because the older shape's settlement is checked against it.
  IF v_foreign AND v_fx IS NOT NULL AND jsonb_typeof(v_fx) = 'object' THEN
    v_fx_delta := COALESCE(NULLIF(v_fx->>'base_delta_paise', '')::bigint, 0);
  END IF;

  -- 0. Balance/non-zero guard (mirrors phase2_journal_service._create_journal)
  SELECT COALESCE(sum(COALESCE((l->>'debit_paise')::bigint, 0)), 0),
         COALESCE(sum(COALESCE((l->>'credit_paise')::bigint, 0)), 0)
    INTO v_total_debit, v_total_credit
    FROM jsonb_array_elements(p_journal_lines) AS l;

  IF v_total_debit <> v_total_credit THEN
    RAISE EXCEPTION 'settle_payment_atomic: journal imbalance debit=% credit=% for ref=%',
      v_total_debit, v_total_credit, p_journal_entry->>'reference_no';
  END IF;
  IF v_total_debit = 0 THEN
    RAISE EXCEPTION 'settle_payment_atomic: refusing to post a zero-value journal entry for ref=%',
      p_journal_entry->>'reference_no';
  END IF;

  -- 1. Journal header: the columns the receipt function writes (migration 781), which are the ones the posting kernel stamps.
  INSERT INTO public.journal_entries (
    firm_id, client_id, entry_date, reference_no, narration, entry_type,
    is_posted, status, posted_at, posted_by, created_by, source_type, source_id,
    rate_overridden, rate_selected_by, rate_selected_at
  )
  VALUES (
    (p_journal_entry->>'firm_id')::uuid,
    (p_journal_entry->>'client_id')::uuid,
    (p_journal_entry->>'entry_date')::date,
    p_journal_entry->>'reference_no',
    p_journal_entry->>'narration',
    p_journal_entry->>'entry_type',
    COALESCE((p_journal_entry->>'is_posted')::boolean, true),
    COALESCE(p_journal_entry->>'status', 'posted'),
    NULLIF(p_journal_entry->>'posted_at', '')::timestamptz,
    NULLIF(p_journal_entry->>'posted_by', '')::uuid,
    NULLIF(p_journal_entry->>'created_by', '')::uuid,
    p_journal_entry->>'source_type',
    v_payment_id,
    COALESCE((p_journal_entry->>'rate_overridden')::boolean, false),
    NULLIF(p_journal_entry->>'rate_selected_by', '')::uuid,
    NULLIF(p_journal_entry->>'rate_selected_at', '')::timestamptz
  )
  RETURNING id INTO v_journal_id;

  -- 2. Journal lines, each in the position it held in the array (journal_lines.line_order, migration 384).
  INSERT INTO public.journal_lines (
    journal_entry_id, account_id, debit_paise, credit_paise, narration,
    txn_currency, base_currency, exchange_rate, txn_debit, txn_credit,
    rate_source, rate_type, rate_date, line_order
  )
  SELECT
    v_journal_id,
    (l->>'account_id')::uuid,
    COALESCE((l->>'debit_paise')::bigint, 0),
    COALESCE((l->>'credit_paise')::bigint, 0),
    l->>'narration',
    COALESCE(NULLIF(l->>'txn_currency', ''), 'INR'),
    COALESCE(NULLIF(l->>'base_currency', ''), 'INR'),
    COALESCE((l->>'exchange_rate')::numeric, 1),
    NULLIF(l->>'txn_debit', '')::bigint,
    NULLIF(l->>'txn_credit', '')::bigint,
    l->>'rate_source',
    COALESCE(NULLIF(l->>'rate_type', ''), 'booking'),
    NULLIF(l->>'rate_date', '')::date,
    (ord - 1)::integer
  FROM jsonb_array_elements(p_journal_lines) WITH ORDINALITY AS t(l, ord);

  -- 3. The payment row, from the payload's OWN keys (the posting function's way, migration 384): a column the caller names is stored,
  -- a column it leaves out takes the table's default, and a key that is no column fails the whole call. `fx_adjustment` is the one
  -- key that is not the row's (it is the exchange record written at step 5), and the entry's id is this function's to set.
  v_row := (p_payment - 'fx_adjustment') || jsonb_build_object('journal_entry_id', v_journal_id);
  SELECT string_agg(quote_ident(k), ', ' ORDER BY k) INTO v_keys FROM jsonb_object_keys(v_row) AS k;
  EXECUTE format(
    'INSERT INTO public.purchase_payments (%1$s) '
    'SELECT %1$s FROM jsonb_populate_record(NULL::public.purchase_payments, $1) '
    'RETURNING *', v_keys
  ) INTO v_payment_row USING v_row;

  -- 4. The bills. Rows for one bill are one settlement and are added up first; the bills are locked in one order (by id), so two
  -- payments for the same bills wait for each other and cannot each hold what the other wants.
  FOR v_bill_id, v_allocated_paise, v_allocated_txn, v_expect_paid, v_expect_paid_txn, v_expect_debited, v_readings_agree IN
    SELECT (x->>'purchase_bill_id')::uuid,
           sum(COALESCE((x->>'allocated_paise')::bigint, 0)),
           sum(COALESCE(NULLIF(x->>'allocated_txn', '')::bigint, 0)),
           min(NULLIF(x->>'expect_paid_paise', '')::bigint),
           min(NULLIF(x->>'expect_paid_txn', '')::bigint),
           min(NULLIF(x->>'expect_debited_paise', '')::bigint),
           -- several rows for one bill must say ONE thing about what was read of it
           count(DISTINCT COALESCE(x->>'expect_paid_paise', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_paid_txn', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_debited_paise', '')) = 1
      FROM jsonb_array_elements(COALESCE(p_allocations, '[]'::jsonb)) AS x
     WHERE COALESCE((x->>'allocated_paise')::bigint, 0) > 0
        OR (v_foreign AND COALESCE(NULLIF(x->>'allocated_txn', '')::bigint, 0) > 0)
     GROUP BY (x->>'purchase_bill_id')::uuid
     ORDER BY 1
  LOOP
    v_bills := v_bills + 1;
    v_total_allocated := v_total_allocated + v_allocated_paise;

    SELECT b.status, b.vendor_id,
           COALESCE(b.net_payable_paise, 0) AS net_payable, COALESCE(b.paid_paise, 0) AS paid,
           COALESCE(b.debited_paise, 0) AS debited, COALESCE(b.credit_note_paise, 0) AS credit_note,
           upper(COALESCE(NULLIF(btrim(b.txn_currency), ''), 'INR')) AS ccy,
           COALESCE(b.txn_net_payable, 0) AS txn_net_payable, COALESCE(b.paid_txn, 0) AS paid_txn
      INTO v_bill
      FROM public.purchase_bills b
     WHERE b.id = v_bill_id
       AND b.firm_id = v_firm
       AND b.client_id = v_client
     -- FOR NO KEY UPDATE, and not FOR UPDATE. The payment row inserted at step 3 may name this bill (purchase_bill_id), and its
     -- foreign-key check holds FOR KEY SHARE on the bill until the transaction ends. FOR UPDATE conflicts with that: two payments
     -- that name the same bill would each hold the key share and each wait for the other's to go, and one would be killed as a
     -- deadlock (the window migration 572 closed on the receipt side). NO KEY UPDATE is what the UPDATE below takes anyway (it
     -- changes no key column); it lets a key share stand and still makes the second payment wait for the first.
     FOR NO KEY UPDATE;

    IF NOT FOUND THEN
      RAISE EXCEPTION 'settle_payment_atomic: bill % is not part of this client''s books', v_bill_id;
    END IF;

    -- A payment that names its bill on its own row settles that bill and no other (the reversal rolls that one bill back).
    IF v_single_bill IS NOT NULL AND v_bill_id <> v_single_bill THEN
      RAISE EXCEPTION 'settle_payment_atomic: the payment names bill % and its settlement names bill %', v_single_bill, v_bill_id;
    END IF;

    -- One supplier's payment does not settle another supplier's bill (POST-A-580): both statements would be wrong.
    IF v_bill.vendor_id IS DISTINCT FROM v_vendor THEN
      RAISE EXCEPTION 'settle_payment_atomic: bill % was raised by another supplier', v_bill_id;
    END IF;

    -- A draft bill was never received (no payable was posted) and a cancelled one is terminal: neither can be paid.
    IF v_bill.status IN ('draft', 'cancelled') THEN
      RAISE EXCEPTION 'settle_payment_atomic: bill % is % and cannot be paid', v_bill_id, v_bill.status;
    END IF;

    -- A settlement never takes rupees back from a bill. (A foreign row is admitted by its foreign amount alone, so its rupees are
    -- asked here: a bill whose debit notes exceed what was left would otherwise be "relieved" of a negative figure.)
    IF v_allocated_paise < 0 THEN
      RAISE EXCEPTION 'settle_payment_atomic: the allocation to bill % relieves a negative amount', v_bill_id;
    END IF;

    v_new_paid := v_bill.paid + v_allocated_paise;

    IF v_foreign THEN
      -- A FOREIGN payment's amounts mean something only against the bill the caller read, so whether the bill still reads the
      -- same is asked BEFORE any amount is judged: a payment that lost a race is told so (VP001, prepare it again), never that
      -- its stale rupee figure "exceeds the outstanding".
      IF v_bill.ccy <> v_ccy THEN
        RAISE EXCEPTION 'settle_payment_atomic: the payment is in % and bill % is billed in %', v_ccy, v_bill_id, v_bill.ccy;
      END IF;
      IF v_allocated_txn <= 0 THEN
        RAISE EXCEPTION 'settle_payment_atomic: the allocation to bill % names no foreign amount', v_bill_id;
      END IF;
      IF NOT v_readings_agree THEN
        RAISE EXCEPTION 'settle_payment_atomic: the allocations to bill % do not agree about what was read of the bill', v_bill_id;
      END IF;
      IF v_expect_paid IS NULL OR v_expect_paid_txn IS NULL THEN
        RAISE EXCEPTION 'settle_payment_atomic: the allocation to bill % does not say what was read of the bill (expect_paid_paise, expect_paid_txn)', v_bill_id;
      END IF;
      IF v_bill.paid <> v_expect_paid OR v_bill.paid_txn <> v_expect_paid_txn
         OR (v_expect_debited IS NOT NULL AND v_bill.debited <> v_expect_debited) THEN
        -- VP001, a state of this function's own, and NOT serialization_failure (40001), which the gateway re-runs by itself: this
        -- refusal is permanent for the payload that met it (the figures have to be worked out again), so a re-run could only loop.
        RAISE EXCEPTION 'settle_payment_atomic: bill % changed while this payment was being prepared', v_bill_id
          USING ERRCODE = 'VP001';
      END IF;
    ELSIF v_bill.ccy <> 'INR' THEN
      -- A rupee payment would move the bill's rupee paid amount and not its foreign one (the receipt function's rule, migration 782).
      RAISE EXCEPTION 'settle_payment_atomic: the payment is in rupees and bill % is billed in %', v_bill_id, v_bill.ccy;
    END IF;

    -- What is payable: the bill's net payable, raised by a purchase credit note (the increase document, migration 210) and
    -- already reduced by what was paid and by debit notes.
    IF v_new_paid + v_bill.debited > v_bill.net_payable + v_bill.credit_note THEN
      RAISE EXCEPTION 'settle_payment_atomic: allocation to bill % (% paise) exceeds its outstanding', v_bill_id, v_allocated_paise;
    END IF;

    IF v_foreign THEN
      IF v_allocated_txn > v_bill.txn_net_payable - v_bill.paid_txn THEN
        RAISE EXCEPTION 'settle_payment_atomic: allocation to bill % (% in %) exceeds its outstanding', v_bill_id, v_allocated_txn, v_ccy;
      END IF;
      -- the older shape's reversal gives the bill back the payment's whole foreign amount, so that is what it must have taken
      IF v_single_bill IS NOT NULL AND v_allocated_txn IS DISTINCT FROM NULLIF(p_payment->>'txn_amount', '')::bigint THEN
        RAISE EXCEPTION 'settle_payment_atomic: a payment that names its bill settles it for the payment''s whole foreign amount';
      END IF;
      -- and the rupees it relieves are the cash that left plus the realised difference, which is the figure the reversal works
      -- out from the payment's row and the exchange record when it gives the bill its money back
      IF v_single_bill IS NOT NULL
         AND v_allocated_paise IS DISTINCT FROM COALESCE((p_payment->>'amount_paise')::bigint, 0) + v_fx_delta THEN
        RAISE EXCEPTION 'settle_payment_atomic: a payment that names its bill relieves it of the cash paid plus the exchange difference';
      END IF;
      v_new_paid_txn := v_bill.paid_txn + v_allocated_txn;
      -- a foreign bill is paid when its FOREIGN total is settled; the rupees clear exactly because the caller snaps the last
      -- settlement to what is left
      v_new_status := CASE WHEN v_new_paid_txn >= v_bill.txn_net_payable THEN 'paid' ELSE 'partially_paid' END;

      UPDATE public.purchase_bills
         SET paid_paise = v_new_paid, paid_txn = v_new_paid_txn, status = v_new_status, updated_at = now()
       WHERE id = v_bill_id;

      IF v_single_bill IS NULL THEN
        INSERT INTO public.purchase_payment_allocations (purchase_payment_id, purchase_bill_id, allocated_paise, allocated_txn)
        VALUES (v_payment_row.id, v_bill_id, v_allocated_paise, v_allocated_txn);
      END IF;

      v_alloc_results := v_alloc_results || jsonb_build_object(
        'purchase_bill_id', v_bill_id,
        'allocated_paise', v_allocated_paise,
        'allocated_txn', v_allocated_txn,
        'new_paid_paise', v_new_paid,
        'new_paid_txn', v_new_paid_txn,
        'new_status', v_new_status
      );
    ELSE
      -- the older shape's reversal gives the bill back the payment's whole amount, so that is what it must have taken
      IF v_single_bill IS NOT NULL AND v_allocated_paise IS DISTINCT FROM COALESCE((p_payment->>'amount_paise')::bigint, 0) THEN
        RAISE EXCEPTION 'settle_payment_atomic: a payment that names its bill settles it for the payment''s whole amount';
      END IF;
      v_new_status := CASE WHEN v_new_paid + v_bill.debited >= v_bill.net_payable + v_bill.credit_note
                            THEN 'paid' ELSE 'partially_paid' END;

      UPDATE public.purchase_bills
         SET paid_paise = v_new_paid, status = v_new_status, updated_at = now()
       WHERE id = v_bill_id;

      IF v_single_bill IS NULL THEN
        INSERT INTO public.purchase_payment_allocations (purchase_payment_id, purchase_bill_id, allocated_paise)
        VALUES (v_payment_row.id, v_bill_id, v_allocated_paise);
      END IF;

      v_alloc_results := v_alloc_results || jsonb_build_object(
        'purchase_bill_id', v_bill_id,
        'allocated_paise', v_allocated_paise,
        'new_paid_paise', v_new_paid,
        'new_status', v_new_status
      );
    END IF;
  END LOOP;

  -- A payment that names its bill and settled nothing has claimed a bill it did not pay.
  IF v_single_bill IS NOT NULL AND v_bills <> 1 THEN
    RAISE EXCEPTION 'settle_payment_atomic: the payment names bill % and settles nothing against it', v_single_bill;
  END IF;

  -- What a RUPEE payment says is left of it (the advance: the AP ageing and a later re-allocation read it) is its amount less
  -- what this call gave to bills. A foreign payment's is carried at the payment's own rate and is the caller's figure.
  IF NOT v_foreign AND v_payment_row.unallocated_paise IS DISTINCT FROM v_payment_row.amount_paise - v_total_allocated THEN
    RAISE EXCEPTION 'settle_payment_atomic: the payment says % paise are left of it and % are (amount % less % allocated)',
      v_payment_row.unallocated_paise, v_payment_row.amount_paise - v_total_allocated, v_payment_row.amount_paise, v_total_allocated;
  END IF;

  -- 5. The realised exchange difference of a foreign payment: its record is written with the payment, the entry and the
  -- settlements, or not at all.
  IF v_foreign AND v_fx IS NOT NULL AND jsonb_typeof(v_fx) = 'object' THEN
    IF v_fx_delta <> 0 THEN
      INSERT INTO public.fx_adjustments (
        firm_id, client_id, kind, document_type, document_id, currency,
        settlement_rate, base_delta_paise, journal_entry_id, rate_source, created_by
      )
      VALUES (
        v_firm, v_client, 'realized', 'purchase_payment', v_payment_row.id, v_ccy,
        NULLIF(v_fx->>'settlement_rate', '')::numeric, v_fx_delta, v_journal_id,
        NULLIF(v_fx->>'rate_source', ''), NULLIF(v_fx->>'created_by', '')::uuid
      );
    END IF;
  END IF;

  RETURN jsonb_build_object(
    'payment_id', v_payment_row.id,
    'journal_entry_id', v_journal_id,
    'payment', to_jsonb(v_payment_row),
    'allocations', v_alloc_results,
    'realized_fx_paise', v_fx_delta
  );
END
$$;

CREATE OR REPLACE FUNCTION public.apply_foreign_advance_atomic(p_apply jsonb, p_journal_entry jsonb, p_journal_lines jsonb)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_catalog
AS $fn$
DECLARE
  v_kind      text := p_apply->>'kind';                               -- 'payment' or 'receipt'
  v_firm      uuid := NULLIF(p_apply->>'firm_id', '')::uuid;
  v_client    uuid := NULLIF(p_apply->>'client_id', '')::uuid;
  v_paid_id   uuid := NULLIF(p_apply->>'paid_id', '')::uuid;
  v_on        date := NULLIF(p_apply->>'applied_on', '')::date;
  v_ccy       text := upper(COALESCE(NULLIF(btrim(p_apply->>'txn_currency'), ''), 'INR'));
  v_advance   record;
  v_applied   bigint;
  v_left_txn  bigint;
  v_txn       bigint;
  v_carried   bigint;
  v_booked    bigint;
  v_moved     bigint;
  v_entry     uuid;
  v_row       jsonb;
  v_doc       record;
  v_f         bigint;
  v_r         bigint;
  v_a         bigint;
  v_new_txn   bigint;
  v_status    text;
  v_alloc     uuid;
  v_out       jsonb := '[]'::jsonb;
  v_reason    text;
BEGIN
  IF v_kind IS NULL OR v_kind NOT IN ('payment', 'receipt') THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: say whether a payment or a receipt is applied';
  END IF;
  IF v_on IS NULL THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: the day it is applied is missing';
  END IF;
  -- No signed-in caller holds EXECUTE (below); a grant restored by hand would meet this check first.
  PERFORM public.assert_caller_acts_for('apply_foreign_advance_atomic', v_firm, v_client, '[["accounting","write","Executive"]]'::jsonb);
  -- The server's own call names a client of its firm (the ledger functions' rule, migration 546).
  IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = v_client AND c.firm_id = v_firm) THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: client % is not a client of firm %', v_client, v_firm USING ERRCODE = '42501';
  END IF;
  PERFORM public.carry_audit_actor(p_apply->>'audit_actor', p_apply->>'created_by', v_firm);
  -- A closed year is asked for every application and not only one with an entry: what a bill had paid at that date moves with it.
  v_reason := public.period_closure_reason(v_firm, v_client, v_on);
  IF v_reason IS NOT NULL THEN
    RAISE EXCEPTION '%', v_reason;
  END IF;

  -- 1. The advance, locked first.
  IF v_kind = 'payment' THEN
    SELECT p.id, p.payment_no AS doc_no, p.vendor_id AS party, p.payment_date AS on_date, COALESCE(p.is_reversed, false) AS reversed,
           upper(COALESCE(p.txn_currency, 'INR')) AS ccy, COALESCE(p.txn_amount, 0) AS txn, COALESCE(p.unallocated_paise, 0) AS carried,
           p.purchase_bill_id AS named
      INTO v_advance FROM public.purchase_payments p
     WHERE p.id = v_paid_id AND p.firm_id = v_firm AND p.client_id = v_client FOR NO KEY UPDATE;
    SELECT COALESCE(sum(a.allocated_txn), 0) INTO v_applied FROM public.purchase_payment_allocations a
     WHERE a.purchase_payment_id = v_paid_id AND NOT COALESCE(a.is_voided, false);
  ELSE
    SELECT r.id, r.receipt_no AS doc_no, r.customer_id AS party, r.receipt_date AS on_date, COALESCE(r.is_reversed, false) AS reversed,
           upper(COALESCE(r.txn_currency, 'INR')) AS ccy, COALESCE(r.txn_amount, 0) AS txn, COALESCE(r.unallocated_paise, 0) AS carried,
           NULL::uuid AS named
      INTO v_advance FROM public.receipts r
     WHERE r.id = v_paid_id AND r.firm_id = v_firm AND r.client_id = v_client FOR NO KEY UPDATE;
    SELECT COALESCE(sum(a.allocated_txn), 0) INTO v_applied FROM public.receipt_allocations a
     WHERE a.receipt_id = v_paid_id AND NOT COALESCE(a.is_voided, false);
  END IF;
  IF v_advance.id IS NULL THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % is not part of this client''s books', v_kind, v_paid_id;
  END IF;
  IF v_advance.reversed THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % has been reversed', v_kind, v_advance.doc_no;
  END IF;
  IF v_advance.named IS NOT NULL OR v_ccy = 'INR' OR v_advance.ccy <> v_ccy THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % is not an advance in %', v_kind, v_advance.doc_no, v_ccy;
  END IF;
  IF v_on < v_advance.on_date THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % was made on % and cannot be applied on %', v_kind, v_advance.doc_no, v_advance.on_date, v_on;
  END IF;
  v_left_txn := v_advance.txn - v_applied;
  -- VP001 is `settle_payment_atomic`'s state for "what you read has moved: prepare it again" (migration 784), never 40001.
  IF v_left_txn IS DISTINCT FROM NULLIF(p_apply->>'expect_left_txn', '')::bigint
     OR v_advance.carried IS DISTINCT FROM NULLIF(p_apply->>'expect_unallocated_paise', '')::bigint THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % % changed while this was being prepared', v_kind, v_advance.doc_no USING ERRCODE = 'VP001';
  END IF;

  SELECT COALESCE(sum((x->>'txn')::bigint), 0), COALESCE(sum((x->>'advance_paise')::bigint), 0), COALESCE(sum((x->>'booked_paise')::bigint), 0)
    INTO v_txn, v_carried, v_booked FROM jsonb_array_elements(COALESCE(p_apply->'allocations', '[]'::jsonb)) AS x;
  IF v_txn <= 0 OR v_txn > v_left_txn THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: % of % is applied and % is left of it', v_txn, v_ccy, v_left_txn;
  END IF;
  -- the last of the foreign money takes the last of the rupees, and nothing takes more than is there
  IF v_carried > v_advance.carried OR (v_txn = v_left_txn AND v_carried <> v_advance.carried) THEN
    RAISE EXCEPTION 'apply_foreign_advance_atomic: the advance is carried at % paise and % are applied', v_advance.carried, v_carried;
  END IF;

  -- 2. The exchange difference: one entry, and only where there is one. Gain (+) or loss (-) as the settlement functions sign it: a
  -- payable cleared for less than it was booked at is a gain, a receivable cleared for more than it was booked at is a gain.
  v_moved := CASE WHEN v_kind = 'payment' THEN v_booked - v_carried ELSE v_carried - v_booked END;
  IF EXISTS (SELECT 1 FROM jsonb_array_elements(p_apply->'allocations') AS x WHERE (x->>'advance_paise')::bigint <> (x->>'booked_paise')::bigint) THEN
    IF p_journal_entry IS NULL OR jsonb_typeof(p_journal_entry) <> 'object' THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: the exchange difference has no entry';
    END IF;
    IF (p_journal_entry->>'firm_id')::uuid IS DISTINCT FROM v_firm OR (p_journal_entry->>'client_id')::uuid IS DISTINCT FROM v_client
       OR (p_journal_entry->>'entry_date')::date IS DISTINCT FROM v_on OR (p_journal_entry->>'source_id')::uuid IS DISTINCT FROM v_paid_id THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: the entry is not of this client, this day and this %', v_kind USING ERRCODE = '42501';
    END IF;
    v_entry := public.post_journal_atomic(p_journal_entry, p_journal_lines);
  END IF;

  -- 3. The documents, each once, locked in one order.
  FOR v_row IN SELECT x FROM jsonb_array_elements(p_apply->'allocations') AS x ORDER BY (x->>'document_id')::uuid LOOP
    v_f := (v_row->>'txn')::bigint; v_r := (v_row->>'booked_paise')::bigint; v_a := (v_row->>'advance_paise')::bigint;
    IF v_kind = 'payment' THEN
      SELECT b.id, b.bill_no AS doc_no, b.vendor_id AS party, b.bill_date AS on_date, b.status, upper(COALESCE(b.txn_currency, 'INR')) AS ccy,
             COALESCE(b.txn_net_payable, 0) AS txn, COALESCE(b.paid_txn, 0) AS paid_txn, COALESCE(b.paid_paise, 0) AS paid,
             COALESCE(b.debited_paise, 0) AS lowered, COALESCE(b.net_payable_paise, 0) + COALESCE(b.credit_note_paise, 0) AS payable
        INTO v_doc FROM public.purchase_bills b
       WHERE b.id = (v_row->>'document_id')::uuid AND b.firm_id = v_firm AND b.client_id = v_client FOR NO KEY UPDATE;
    ELSE
      SELECT i.id, i.invoice_no AS doc_no, i.customer_id AS party, i.invoice_date AS on_date, i.status, upper(COALESCE(i.txn_currency, 'INR')) AS ccy,
             COALESCE(i.txn_total, 0) AS txn, COALESCE(i.paid_txn, 0) AS paid_txn, COALESCE(i.paid_paise, 0) AS paid,
             COALESCE(i.credited_paise, 0) AS lowered, COALESCE(i.total_paise, 0) + COALESCE(i.debit_note_paise, 0) AS payable
        INTO v_doc FROM public.client_sales_invoices i
       WHERE i.id = (v_row->>'document_id')::uuid AND i.firm_id = v_firm AND i.client_id = v_client FOR NO KEY UPDATE;
    END IF;
    IF v_doc.id IS NULL THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: document % is not part of this client''s books', v_row->>'document_id';
    END IF;
    IF v_doc.party IS DISTINCT FROM v_advance.party THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: % belongs to another party', v_doc.doc_no;
    END IF;
    IF v_doc.status IN ('draft', 'cancelled') OR v_doc.ccy <> v_ccy OR v_on < v_doc.on_date THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: % (%, %, %) cannot take this advance on %', v_doc.doc_no, v_doc.status, v_doc.ccy, v_doc.on_date, v_on;
    END IF;
    IF v_doc.paid IS DISTINCT FROM NULLIF(v_row->>'expect_paid_paise', '')::bigint
       OR v_doc.paid_txn IS DISTINCT FROM NULLIF(v_row->>'expect_paid_txn', '')::bigint
       OR v_doc.lowered IS DISTINCT FROM NULLIF(v_row->>'expect_lowered_paise', '')::bigint THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: % changed while this was being prepared', v_doc.doc_no USING ERRCODE = 'VP001';
    END IF;
    IF v_f <= 0 OR v_r < 0 OR v_a < 0 OR v_f > v_doc.txn - v_doc.paid_txn OR v_doc.paid + v_r + v_doc.lowered > v_doc.payable THEN
      RAISE EXCEPTION 'apply_foreign_advance_atomic: % is more than % has left', v_f, v_doc.doc_no;
    END IF;
    v_new_txn := v_doc.paid_txn + v_f;
    v_status := CASE WHEN v_new_txn >= v_doc.txn THEN 'paid' ELSE 'partially_paid' END;
    IF v_kind = 'payment' THEN
      UPDATE public.purchase_bills SET paid_paise = v_doc.paid + v_r, paid_txn = v_new_txn, status = v_status, updated_at = now() WHERE id = v_doc.id;
      INSERT INTO public.purchase_payment_allocations (purchase_payment_id, purchase_bill_id, allocated_paise, allocated_txn, applied_on, advance_paise, fx_entry_id)
      VALUES (v_paid_id, v_doc.id, v_r, v_f, v_on, v_a, CASE WHEN v_a <> v_r THEN v_entry END) RETURNING id INTO v_alloc;
    ELSE
      UPDATE public.client_sales_invoices SET paid_paise = v_doc.paid + v_r, paid_txn = v_new_txn, status = v_status, updated_at = now() WHERE id = v_doc.id;
      INSERT INTO public.receipt_allocations (receipt_id, sales_invoice_id, allocated_paise, allocated_txn, applied_on, advance_paise, fx_entry_id)
      VALUES (v_paid_id, v_doc.id, v_r, v_f, v_on, v_a, CASE WHEN v_a <> v_r THEN v_entry END) RETURNING id INTO v_alloc;
    END IF;
    IF v_a <> v_r THEN
      INSERT INTO public.fx_adjustments (firm_id, client_id, kind, document_type, document_id, currency, original_rate, settlement_rate,
                                         base_delta_paise, journal_entry_id, rate_source, created_by)
      VALUES (v_firm, v_client, 'realized', CASE WHEN v_kind = 'payment' THEN 'purchase_payment_allocation' ELSE 'receipt_allocation' END, v_alloc,
              v_ccy, NULLIF(v_row->>'document_rate', '')::numeric, NULLIF(p_apply->>'settlement_rate', '')::numeric,
              CASE WHEN v_kind = 'payment' THEN v_r - v_a ELSE v_a - v_r END, v_entry, 'advance', NULLIF(p_apply->>'created_by', '')::uuid);
    END IF;
    v_out := v_out || jsonb_build_object('allocation_id', v_alloc, 'document_id', v_doc.id, 'document_no', v_doc.doc_no, 'txn', v_f,
                                         'booked_paise', v_r, 'advance_paise', v_a, 'new_status', v_status);
  END LOOP;

  -- 4. What is left of the advance.
  IF v_kind = 'payment' THEN
    UPDATE public.purchase_payments SET unallocated_paise = v_advance.carried - v_carried, updated_at = now() WHERE id = v_paid_id;
  ELSE
    UPDATE public.receipts SET unallocated_paise = v_advance.carried - v_carried, updated_at = now() WHERE id = v_paid_id;
  END IF;
  RETURN jsonb_build_object('allocations', v_out, 'journal_entry_id', v_entry, 'realized_fx_paise', v_moved,
                            'left_txn', v_left_txn - v_txn, 'unallocated_paise', v_advance.carried - v_carried);
END
$fn$;

CREATE OR REPLACE FUNCTION public.party_opening_position(p_firm uuid, p_client uuid, p_party uuid, p_kind text, p_before date)
 RETURNS jsonb
 LANGUAGE plpgsql
 STABLE SECURITY DEFINER
 SET search_path TO 'public', 'pg_catalog'
AS $function$
DECLARE
    v_my_firm  uuid;
    v_internal uuid;
    v_seed     bigint := 0;
    v_out      jsonb;
BEGIN
    IF p_kind NOT IN ('customer', 'vendor') THEN
        RAISE EXCEPTION 'party_opening_position: p_kind must be customer or vendor, got %', p_kind
            USING ERRCODE = '22023';
    END IF;

    IF auth.uid() IS NOT NULL THEN
        v_my_firm := public.get_my_firm_id();

        IF v_my_firm IS NULL THEN
            RAISE EXCEPTION 'party_opening_position: caller has no user record in this database'
                USING ERRCODE = '42501';
        END IF;

        IF p_firm IS DISTINCT FROM v_my_firm THEN
            RAISE EXCEPTION 'party_opening_position: firm % is not the caller''s firm', p_firm
                USING ERRCODE = '42501';
        END IF;

        IF NOT public.can_access_client(p_client::text) THEN
            RAISE EXCEPTION 'party_opening_position: client % is not assigned to the caller', p_client
                USING ERRCODE = '42501';
        END IF;

        v_internal := public.my_internal_client_id();
        IF v_internal IS NOT NULL
           AND p_client = v_internal
           AND COALESCE(public.get_my_role(), '') <> 'Partner' THEN
            RAISE EXCEPTION 'party_opening_position: only a Partner may read the firm''s internal client'
                USING ERRCODE = '42501';
        END IF;
    END IF;

    IF p_kind = 'customer' THEN
        SELECT COALESCE(c.opening_balance_paise, 0) INTO v_seed
          FROM public.customers c
         WHERE c.id = p_party AND c.firm_id = p_firm AND c.client_id = p_client;
    ELSE
        SELECT COALESCE(v.opening_balance_paise, 0) INTO v_seed
          FROM public.vendors v
         WHERE v.id = p_party AND v.firm_id = p_firm AND v.client_id = p_client;
    END IF;
    v_seed := COALESCE(v_seed, 0);

    WITH ev AS (
        -- ── receivable side ──────────────────────────────────────────────────
        -- Invoice: DEBIT. Foreign leg is txn_total, falling back to the base
        -- amount, which is _ccy_view's rule for every stream below too.
        SELECT i.invoice_date AS when_on,
               COALESCE(i.total_paise, 0) AS dr, 0::bigint AS cr,
               upper(COALESCE(i.txn_currency, 'INR')) AS cur,
               COALESCE(i.txn_total, COALESCE(i.total_paise, 0)) AS txn
          FROM public.client_sales_invoices i
         WHERE p_kind = 'customer'
           AND i.firm_id = p_firm AND i.client_id = p_client AND i.customer_id = p_party
           AND i.deleted_at IS NULL
           AND COALESCE(i.status, '') NOT IN ('draft', 'cancelled')
           AND NOT i.is_opening          -- already in the seed: it is the breakup of the opening balance (POST-A-943)
           AND i.invoice_date < p_before

        UNION ALL
        -- Debit note: DEBIT (CGST Act §34(3) undercharge correction).
        SELECT d.debit_note_date, COALESCE(d.total_paise, 0), 0::bigint,
               'INR', COALESCE(d.total_paise, 0)
          FROM public.sales_debit_notes d
         WHERE p_kind = 'customer'
           AND d.firm_id = p_firm AND d.client_id = p_client AND d.customer_id = p_party
           AND d.deleted_at IS NULL
           AND COALESCE(d.status, '') NOT IN ('draft', 'cancelled')
           AND d.debit_note_date < p_before

        UNION ALL
        -- Credit note: CREDIT.
        SELECT n.credit_note_date, 0::bigint, COALESCE(n.total_paise, 0),
               'INR', COALESCE(n.total_paise, 0)
          FROM public.credit_notes n
         WHERE p_kind = 'customer'
           AND n.firm_id = p_firm AND n.client_id = p_client AND n.customer_id = p_party
           AND n.deleted_at IS NULL
           AND COALESCE(n.status, '') NOT IN ('draft', 'cancelled')
           AND n.credit_note_date < p_before

        UNION ALL
        -- Receipt: CREDIT, by its true AR relief — allocations at each invoice's
        -- BOOKED rate plus any unallocated excess, not the cash-rate total.
        -- receipt_allocations deliberately unfiltered on is_voided: see header.
        -- A part put against an invoice LATER came off the customer on the receipt's own day at what the advance was carried at; the
        -- difference from the invoice's booked rate is a movement of the day it was applied, the arm below (migration 955).
        SELECT r.receipt_date, 0::bigint,
               COALESCE((SELECT SUM(COALESCE(ra.advance_paise, ra.allocated_paise, 0))
                           FROM public.receipt_allocations ra
                          WHERE ra.receipt_id = r.id), 0)
             + COALESCE(r.unallocated_paise, 0),
               upper(COALESCE(r.txn_currency, 'INR')),
               COALESCE(r.txn_amount,
                        COALESCE((SELECT SUM(COALESCE(ra.advance_paise, ra.allocated_paise, 0))
                                    FROM public.receipt_allocations ra
                                   WHERE ra.receipt_id = r.id), 0)
                      + COALESCE(r.unallocated_paise, 0))
          FROM public.receipts r
         WHERE p_kind = 'customer'
           AND r.firm_id = p_firm AND r.client_id = p_client AND r.customer_id = p_party
           AND NOT COALESCE(r.is_reversed, false)
           AND r.receipt_date < p_before

        UNION ALL
        -- An advance put against an invoice after it was received: the exchange difference, on the day it was applied (migration 955).
        SELECT ra.applied_on, GREATEST(ra.advance_paise - ra.allocated_paise, 0), GREATEST(ra.allocated_paise - ra.advance_paise, 0),
               upper(COALESCE(r.txn_currency, 'INR')), 0::bigint
          FROM public.receipt_allocations ra
          JOIN public.receipts r ON r.id = ra.receipt_id
         WHERE p_kind = 'customer'
           AND r.firm_id = p_firm AND r.client_id = p_client AND r.customer_id = p_party
           AND NOT COALESCE(r.is_reversed, false)
           AND ra.applied_on IS NOT NULL AND ra.advance_paise <> ra.allocated_paise
           AND ra.applied_on < p_before

        UNION ALL
        -- A voucher of the old books that names this customer, on whichever side it moved them (migration 944).
        SELECT w.voucher_date, w.debit_paise, w.credit_paise, 'INR', w.debit_paise + w.credit_paise
          FROM public.carried_over_voucher_parties w
         WHERE p_kind = 'customer'
           AND w.firm_id = p_firm AND w.client_id = p_client AND w.customer_id = p_party
           AND w.voucher_date < p_before

        UNION ALL
        -- A manual journal that names this customer, on whichever side it moved them (migration 983).
        SELECT je.entry_date, jl.debit_paise, jl.credit_paise, 'INR', jl.debit_paise + jl.credit_paise
          FROM public.journal_lines jl
          JOIN public.journal_entries je ON je.id = jl.journal_entry_id
         WHERE p_kind = 'customer'
           AND jl.customer_id = p_party
           AND je.firm_id = p_firm AND je.client_id = p_client
           AND je.is_posted AND je.deleted_at IS NULL
           AND je.entry_date < p_before

        -- ── payable side ─────────────────────────────────────────────────────
        UNION ALL
        -- Bill: CREDIT (increases what is owed to the vendor).
        SELECT b.bill_date, 0::bigint, COALESCE(b.net_payable_paise, 0),
               upper(COALESCE(b.txn_currency, 'INR')),
               COALESCE(b.txn_net_payable, COALESCE(b.net_payable_paise, 0))
          FROM public.purchase_bills b
         WHERE p_kind = 'vendor'
           AND b.firm_id = p_firm AND b.client_id = p_client AND b.vendor_id = p_party
           AND b.deleted_at IS NULL
           AND COALESCE(b.status, '') NOT IN ('draft', 'cancelled')
           AND NOT b.is_opening          -- already in the seed, as above
           AND b.bill_date < p_before

        UNION ALL
        -- Purchase credit note: CREDIT.
        SELECT pn.credit_note_date, 0::bigint, COALESCE(pn.total_paise, 0),
               'INR', COALESCE(pn.total_paise, 0)
          FROM public.purchase_credit_notes pn
         WHERE p_kind = 'vendor'
           AND pn.firm_id = p_firm AND pn.client_id = p_client AND pn.vendor_id = p_party
           AND pn.deleted_at IS NULL
           AND COALESCE(pn.status, '') NOT IN ('draft', 'cancelled')
           AND pn.credit_note_date < p_before

        UNION ALL
        -- Debit note raised on the vendor: DEBIT (reduces the payable).
        SELECT vd.debit_note_date, COALESCE(vd.total_paise, 0), 0::bigint,
               'INR', COALESCE(vd.total_paise, 0)
          FROM public.debit_notes vd
         WHERE p_kind = 'vendor'
           AND vd.firm_id = p_firm AND vd.client_id = p_client AND vd.vendor_id = p_party
           AND vd.deleted_at IS NULL
           AND COALESCE(vd.status, '') NOT IN ('draft', 'cancelled')
           AND vd.debit_note_date < p_before

        UNION ALL
        -- Payment: DEBIT, by its true AP relief — the cash amount plus the
        -- booked/settlement rate delta that fx_adjustments recorded. Zero for an
        -- INR payment, so this is the same number the old formula gave there.
        SELECT p.payment_date,
               COALESCE(p.amount_paise, 0)
             + COALESCE((SELECT SUM(COALESCE(a.base_delta_paise, 0))
                           FROM public.fx_adjustments a
                          WHERE a.firm_id = p_firm AND a.client_id = p_client
                            AND a.document_type = 'purchase_payment'
                            AND a.document_id = p.id), 0),
               0::bigint,
               upper(COALESCE(p.txn_currency, 'INR')),
               COALESCE(p.txn_amount,
                        COALESCE(p.amount_paise, 0)
                      + COALESCE((SELECT SUM(COALESCE(a.base_delta_paise, 0))
                                    FROM public.fx_adjustments a
                                   WHERE a.firm_id = p_firm AND a.client_id = p_client
                                     AND a.document_type = 'purchase_payment'
                                     AND a.document_id = p.id), 0))
          FROM public.purchase_payments p
         WHERE p_kind = 'vendor'
           AND p.firm_id = p_firm AND p.client_id = p_client AND p.vendor_id = p_party
           AND NOT COALESCE(p.is_reversed, false)
           AND p.payment_date < p_before

        UNION ALL
        -- An advance put against a bill after it was paid: the exchange difference, on the day it was applied (migration 955).
        SELECT pa.applied_on, GREATEST(pa.allocated_paise - pa.advance_paise, 0), GREATEST(pa.advance_paise - pa.allocated_paise, 0),
               upper(COALESCE(p.txn_currency, 'INR')), 0::bigint
          FROM public.purchase_payment_allocations pa
          JOIN public.purchase_payments p ON p.id = pa.purchase_payment_id
         WHERE p_kind = 'vendor'
           AND p.firm_id = p_firm AND p.client_id = p_client AND p.vendor_id = p_party
           AND NOT COALESCE(p.is_reversed, false)
           AND pa.applied_on IS NOT NULL AND pa.advance_paise <> pa.allocated_paise
           AND pa.applied_on < p_before

        UNION ALL
        -- A voucher of the old books that names this supplier (migration 944).
        SELECT w.voucher_date, w.debit_paise, w.credit_paise, 'INR', w.debit_paise + w.credit_paise
          FROM public.carried_over_voucher_parties w
         WHERE p_kind = 'vendor'
           AND w.firm_id = p_firm AND w.client_id = p_client AND w.vendor_id = p_party
           AND w.voucher_date < p_before

        UNION ALL
        -- A manual journal that names this supplier, on whichever side it moved them (migration 983).
        SELECT je.entry_date, jl.debit_paise, jl.credit_paise, 'INR', jl.debit_paise + jl.credit_paise
          FROM public.journal_lines jl
          JOIN public.journal_entries je ON je.id = jl.journal_entry_id
         WHERE p_kind = 'vendor'
           AND jl.vendor_id = p_party
           AND je.firm_id = p_firm AND je.client_id = p_client
           AND je.is_posted AND je.deleted_at IS NULL
           AND je.entry_date < p_before
    ),
    signed AS (
        -- One place decides the sign, as build_statement does: receivable is
        -- debit-positive, payable is credit-positive. The foreign leg moves with
        -- the base leg, which is attach_currency_outstanding's fx_signed rule.
        SELECT cur,
               CASE WHEN p_kind = 'customer' THEN dr - cr ELSE cr - dr END AS base_delta,
               txn
          FROM ev
    ),
    per_ccy AS (
        SELECT cur,
               SUM(base_delta)::bigint AS base_paise,
               SUM(CASE WHEN base_delta >= 0 THEN txn ELSE -txn END)::bigint AS foreign_minor
          FROM signed
         GROUP BY cur
    ),
    -- The seed is booked to INR, and the INR slot must exist even when the party
    -- has no INR movements at all, or the split loses it.
    with_seed AS (
        SELECT 'INR'::text AS currency, v_seed AS base_paise, v_seed AS foreign_minor
        UNION ALL
        SELECT cur, base_paise, foreign_minor FROM per_ccy
    ),
    rolled AS (
        SELECT currency,
               SUM(base_paise)::bigint    AS base_paise,
               SUM(foreign_minor)::bigint AS foreign_minor
          FROM with_seed
         GROUP BY currency
    )
    SELECT jsonb_build_object(
               'opening_balance_paise',
               v_seed + COALESCE((SELECT SUM(base_delta) FROM signed), 0),
               'by_currency',
               COALESCE((SELECT jsonb_agg(jsonb_build_object(
                                    'currency',      currency,
                                    'base_paise',    base_paise,
                                    'foreign_minor', foreign_minor)
                                ORDER BY currency)
                           FROM rolled), '[]'::jsonb)
           )
      INTO v_out;

    RETURN v_out;
END
$function$;

CREATE OR REPLACE FUNCTION public.trade_payables_by_supplier_class(
    p_firm   uuid,
    p_client uuid,
    p_dates  date[]
) RETURNS jsonb
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = public, pg_catalog
AS $fn$
    WITH days AS (
        SELECT DISTINCT d AS as_of FROM unnest(p_dates) AS d WHERE d IS NOT NULL
    ), bills AS (
        SELECT b.id, b.bill_date, b.vendor_id, COALESCE(b.outstanding_paise, 0) AS owed_now,
               CASE WHEN v.msme_status IN ('micro', 'small') THEN 'msme'
                    WHEN v.msme_status IS NULL THEN 'unclassified'
                    ELSE 'others' END AS supplier_class
          FROM public.purchase_bills b
          LEFT JOIN public.vendors v ON v.id = b.vendor_id AND v.firm_id = p_firm AND v.client_id = p_client
         WHERE b.firm_id = p_firm AND b.client_id = p_client
           AND b.deleted_at IS NULL AND b.status NOT IN ('draft', 'cancelled')
    ), payments AS (
        SELECT p.id, p.payment_date, p.purchase_bill_id, p.amount_paise, COALESCE(p.is_reversed, false) AS is_reversed,
               CASE WHEN p.is_reversed THEN
                   (SELECT min(r.entry_date) FROM public.journal_entries r
                     WHERE r.reversal_of = p.journal_entry_id AND r.firm_id = p_firm AND r.client_id = p_client
                       AND r.is_posted AND r.deleted_at IS NULL) END AS reversed_on
          FROM public.purchase_payments p
         WHERE p.firm_id = p_firm AND p.client_id = p_client
    ), paid AS (
        -- What each payment took off each bill, in the two shapes a payment is recorded in.
        -- A part put against the bill later (migration 955) came off it on the day it was applied.
        SELECT a.purchase_bill_id AS bill_id, COALESCE(a.applied_on, p.payment_date) AS payment_date, p.is_reversed, p.reversed_on, a.allocated_paise AS off_paise
          FROM payments p
          JOIN public.purchase_payment_allocations a ON a.purchase_payment_id = p.id
         WHERE p.is_reversed OR NOT COALESCE(a.is_voided, false)
        UNION ALL
        SELECT p.purchase_bill_id, p.payment_date, p.is_reversed, p.reversed_on,
               p.amount_paise + COALESCE((SELECT sum(x.base_delta_paise) FROM public.fx_adjustments x
                                           WHERE x.firm_id = p_firm AND x.client_id = p_client
                                             AND x.document_type = 'purchase_payment' AND x.document_id = p.id), 0)
          FROM payments p
         WHERE p.purchase_bill_id IS NOT NULL
    ), moved AS (
        -- Each dated movement of a bill's balance; `off_paise` is what it took OFF, so an addition is negative.
        SELECT bill_id, payment_date AS on_date, off_paise FROM paid WHERE NOT is_reversed OR reversed_on IS NOT NULL
        UNION ALL
        SELECT bill_id, reversed_on, -off_paise FROM paid WHERE is_reversed AND reversed_on IS NOT NULL
        UNION ALL
        SELECT a.purchase_bill_id, n.debit_note_date, a.allocated_paise
          FROM public.debit_note_allocations a
          JOIN public.debit_notes n ON n.id = a.debit_note_id
         WHERE a.firm_id = p_firm AND n.firm_id = p_firm AND n.client_id = p_client
           AND n.deleted_at IS NULL AND n.status NOT IN ('draft', 'cancelled')
        UNION ALL
        SELECT a.purchase_bill_id, n.credit_note_date, -a.allocated_paise
          FROM public.purchase_credit_note_allocations a
          JOIN public.purchase_credit_notes n ON n.id = a.credit_note_id
         WHERE a.firm_id = p_firm AND n.firm_id = p_firm AND n.client_id = p_client
           AND n.deleted_at IS NULL AND n.status NOT IN ('draft', 'cancelled')
        UNION ALL
        SELECT l.applied_to_id, (l.created_at AT TIME ZONE 'Asia/Kolkata')::date, -l.amount_paise
          FROM public.party_credit_ledger l
         WHERE l.firm_id = p_firm AND l.client_id = p_client
           AND l.kind = 'application' AND l.applied_to_type = 'purchase_bill'
    ), owed AS (
        SELECT d.as_of, b.supplier_class, b.vendor_id,
               GREATEST(b.owed_now + COALESCE(sum(m.off_paise) FILTER (WHERE m.on_date > d.as_of), 0), 0) AS owed_paise
          FROM days d
          JOIN bills b ON b.bill_date <= d.as_of
          LEFT JOIN moved m ON m.bill_id = b.id
         GROUP BY d.as_of, b.id, b.supplier_class, b.vendor_id, b.owed_now
    )
    SELECT COALESCE(jsonb_object_agg(as_of, answer), '{}'::jsonb)
      FROM (SELECT d.as_of, jsonb_build_object(
                       'msme_paise', COALESCE(sum(o.owed_paise) FILTER (WHERE o.supplier_class = 'msme'), 0),
                       'others_paise', COALESCE(sum(o.owed_paise) FILTER (WHERE o.supplier_class = 'others'), 0),
                       'unclassified_paise', COALESCE(sum(o.owed_paise) FILTER (WHERE o.supplier_class = 'unclassified'), 0),
                       'unclassified_suppliers', count(DISTINCT o.vendor_id)
                                                 FILTER (WHERE o.supplier_class = 'unclassified' AND o.owed_paise > 0)) AS answer
              FROM days d LEFT JOIN owed o ON o.as_of = d.as_of
             GROUP BY d.as_of) AS each_day;
$fn$;

CREATE OR REPLACE FUNCTION public.gstr9_inward_by_code(
  p_firm_id UUID, p_client_id UUID, p_from DATE, p_to DATE, p_gstin TEXT DEFAULT NULL, p_is_main BOOLEAN DEFAULT TRUE)
RETURNS TABLE (hsn TEXT, unit TEXT, gst_rate_bps INTEGER, quantity NUMERIC, taxable_paise BIGINT, igst_paise BIGINT, cgst_paise BIGINT, sgst_paise BIGINT, cess_paise BIGINT)
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = public, pg_catalog
AS $$
  WITH imports AS (
    SELECT b.id, b.purchase_bill_id
      FROM bills_of_entry b
     WHERE b.firm_id = p_firm_id AND b.client_id = p_client_id AND b.deleted_at IS NULL AND b.status = 'posted' AND p_is_main
       AND EXISTS (SELECT 1 FROM bill_of_entry_lines l WHERE l.bill_of_entry_id = b.id AND l.firm_id = p_firm_id)
  ),
  parts AS (
    -- A bill's own lines, in rupees: a foreign bill's are in its own currency and its header was converted once (`amount_in_rupees`).
    SELECT l.hsn_sac AS hsn, l.unit, l.gst_rate_bps, l.quantity,
           CASE WHEN f.is_foreign AND b.txn_taxable > 0 THEN floor((2 * l.taxable_amount_paise::numeric * b.taxable_amount_paise + b.txn_taxable) / (2 * b.txn_taxable))
                ELSE l.taxable_amount_paise END AS taxable,
           CASE WHEN f.is_foreign AND b.txn_taxable > 0 THEN floor((2 * coalesce(l.igst_paise, 0)::numeric * b.taxable_amount_paise + b.txn_taxable) / (2 * b.txn_taxable))
                ELSE coalesce(l.igst_paise, 0) END AS igst,
           coalesce(l.cgst_paise, 0) AS cgst, coalesce(l.sgst_paise, 0) AS sgst, coalesce(l.cess_paise, 0) AS cess
      FROM purchase_bills b
      JOIN purchase_bill_lines l ON l.bill_id = b.id
      CROSS JOIN LATERAL (SELECT upper(btrim(coalesce(b.txn_currency, 'INR'))) <> 'INR' AS is_foreign) f
     WHERE b.firm_id = p_firm_id AND b.client_id = p_client_id AND b.status IN ('received', 'partially_paid', 'paid') AND NOT coalesce(b.is_opening, FALSE)
       AND b.bill_date BETWEEN p_from AND p_to
       AND (p_gstin IS NULL OR upper(b.registration_gstin) = p_gstin OR (p_is_main AND b.registration_gstin IS NULL))
       AND NOT EXISTS (SELECT 1 FROM imports i WHERE i.purchase_bill_id = b.id)
    UNION ALL
    SELECT l.hsn_sac, l.unit, l.gst_rate_bps, l.quantity, l.taxable_amount_paise, coalesce(l.igst_paise, 0), coalesce(l.cgst_paise, 0), coalesce(l.sgst_paise, 0), coalesce(l.cess_paise, 0)
      FROM purchase_credit_notes n JOIN purchase_credit_note_lines l ON l.credit_note_id = n.id
     WHERE n.firm_id = p_firm_id AND n.client_id = p_client_id AND n.status = 'issued' AND n.credit_note_date BETWEEN p_from AND p_to
       AND (p_gstin IS NULL OR upper(n.registration_gstin) = p_gstin OR (p_is_main AND n.registration_gstin IS NULL))
    UNION ALL
    -- Quantity is reported net of returns (the form's instruction 8).
    SELECT l.hsn_sac, l.unit, l.gst_rate_bps, -l.quantity, -l.taxable_amount_paise, -coalesce(l.igst_paise, 0), -coalesce(l.cgst_paise, 0), -coalesce(l.sgst_paise, 0),
           -coalesce(l.cess_paise, 0)
      FROM debit_notes n JOIN debit_note_lines l ON l.debit_note_id = n.id
     WHERE n.firm_id = p_firm_id AND n.client_id = p_client_id AND n.status = 'issued' AND n.debit_note_date BETWEEN p_from AND p_to
       AND (p_gstin IS NULL OR upper(n.registration_gstin) = p_gstin OR (p_is_main AND n.registration_gstin IS NULL))
    UNION ALL
    -- The rate is not kept on a Bill of Entry's item, so it is left empty and never worked back from the tax.
    SELECT l.hsn_code, l.uqc, NULL, l.quantity, l.assessable_value_paise, l.igst_paise, 0, 0, l.cess_paise
      FROM imports i JOIN bills_of_entry b ON b.id = i.id JOIN bill_of_entry_lines l ON l.bill_of_entry_id = i.id
     WHERE l.firm_id = p_firm_id AND b.be_date BETWEEN p_from AND p_to
  ), named AS (
    SELECT nullif(btrim(p.hsn), '') AS code, nullif(upper(btrim(p.unit)), '') AS uqc, p.gst_rate_bps::integer AS rate, p.quantity, p.taxable, p.igst, p.cgst, p.sgst, p.cess
      FROM parts p
  )
  SELECT n.code, n.uqc, n.rate, sum(coalesce(n.quantity, 0)), sum(n.taxable)::bigint, sum(n.igst)::bigint, sum(n.cgst)::bigint, sum(n.sgst)::bigint, sum(n.cess)::bigint
    FROM named n
   GROUP BY n.code, n.uqc, n.rate
   ORDER BY n.code COLLATE "C" NULLS LAST, n.uqc COLLATE "C" NULLS LAST, n.rate NULLS LAST;
$$;

CREATE OR REPLACE FUNCTION public.refuse_a_signed_in_edit_of_a_document_that_is_not_a_draft()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
DECLARE
  v_role     text := COALESCE(current_setting('role', true), 'none');
  v_allowed  text[] := string_to_array(COALESCE(TG_ARGV[0], ''), ',');
  v_opening  boolean := COALESCE(TG_ARGV[1], '') LIKE 'opening:%';
  v_open_st  text := split_part(COALESCE(TG_ARGV[1], ''), ':', 2);
  v_label    text := COALESCE(TG_ARGV[2], 'document');
  v_old_open boolean;
  v_changed  text[];
  v_frozen   text[];
  v_loaded   text[];
  v_old      jsonb;
  v_new      jsonb;
BEGIN
  -- The test of 498 and 539: PostgREST sets the role setting for a caller, and inside a SECURITY DEFINER function it stays the
  -- caller's. The privileged client, the database owner and the firm purge (replica triggers off) pass untouched.
  IF v_role NOT IN ('authenticated', 'anon') THEN
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
  END IF;

  IF TG_OP = 'INSERT' THEN
    IF NEW.status IS DISTINCT FROM 'draft' THEN
      v_new := to_jsonb(NEW);                           -- read once, and only on the path that needs it
      IF NOT (v_opening AND COALESCE((v_new ->> 'is_opening')::boolean, false)) THEN
        RAISE EXCEPTION 'A % can only be created as a draft from a signed-in session (this one is %). Nothing was saved.',
          v_label, COALESCE(NEW.status, 'without a status') USING ERRCODE = '42501';
      END IF;
      -- an opening document is a balance carried over from the old books: the status the API gives it, no tax, nothing paid or
      -- applied and no journal (the API's opening_documents.row_for writes exactly that), so the exemption cannot be used to
      -- create an issued, paid or cancelled document with tax on it
      IF NEW.status IS DISTINCT FROM v_open_st THEN
        RAISE EXCEPTION 'An opening % can only be created as %, from a signed-in session (this one is %). Nothing was saved.',
          v_label, v_open_st, COALESCE(NEW.status, 'without a status') USING ERRCODE = '42501';
      END IF;
      SELECT array_agg(n.key ORDER BY n.key) INTO v_loaded
        FROM jsonb_each_text(v_new) AS n
       WHERE n.key IN ('taxable_amount_paise', 'cgst_paise', 'sgst_paise', 'igst_paise', 'total_gst_paise', 'cess_paise',
                       'tds_paise', 'tds_rate_bps', 'tds_surcharge_paise', 'tds_cess_paise', 'tds_advance_adjusted_paise',
                       'ineligible_itc_igst_paise', 'ineligible_itc_cgst_paise', 'ineligible_itc_sgst_paise',
                       'ineligible_itc_cess_paise', 'discount_paise', 'discount_percent_bps', 'round_off_paise',
                       'paid_paise', 'paid_txn', 'credited_paise', 'debit_note_paise', 'debited_paise', 'credit_note_paise')
         AND COALESCE(n.value::numeric, 0) <> 0;
      IF v_loaded IS NOT NULL OR (v_new ->> 'journal_entry_id') IS NOT NULL THEN
        RAISE EXCEPTION 'An opening % carries no tax, no payment and no journal entry, from a signed-in session (% set). Nothing was saved.',
          v_label, array_to_string(COALESCE(v_loaded, ARRAY['journal_entry_id']), ', ') USING ERRCODE = '42501';
      END IF;
    END IF;
    RETURN NEW;
  END IF;

  IF TG_OP = 'DELETE' THEN
    -- a foreign-key cascade (the delete of the customer, vendor, client or firm) reaches here one trigger level deeper than a statement
    IF OLD.status IS DISTINCT FROM 'draft' AND pg_trigger_depth() <= 1 THEN
      RAISE EXCEPTION 'The % that is % cannot be deleted from a signed-in session. Only a draft can be deleted; correct an issued document with a credit or debit note.',
        v_label, COALESCE(OLD.status, 'without a status') USING ERRCODE = '42501';
    END IF;
    RETURN OLD;
  END IF;

  -- UPDATE. A draft is the API's to judge, and a foreign-key action (ON DELETE SET NULL of a link) runs one level deeper.
  IF OLD.status = 'draft' OR pg_trigger_depth() > 1 THEN
    RETURN NEW;
  END IF;

  -- read once, and only for a document that is not a draft: a draft's update is not judged and costs nothing here
  v_old := to_jsonb(OLD);
  v_new := to_jsonb(NEW);

  -- the two generated outstanding columns are recomputed AFTER a BEFORE trigger, so NEW does not carry their new value: they are
  -- derived from the paid columns and are never what a person changed
  SELECT array_agg(n.key ORDER BY n.key) INTO v_changed
    FROM jsonb_each(v_new) AS n
   WHERE n.value IS DISTINCT FROM (v_old -> n.key)
     AND n.key NOT IN ('outstanding_paise', 'txn_outstanding');
  IF v_changed IS NULL THEN
    RETURN NEW;                                       -- nothing changed
  END IF;

  -- the journal link, once made, is not a signed-in member's to move or clear (the writers only ever link a document that has none:
  -- the receive, the repost and the issue), and it is what the way back to a draft below stands on
  IF 'journal_entry_id' = ANY (v_changed) AND (v_old ->> 'journal_entry_id') IS NOT NULL THEN
    RAISE EXCEPTION 'The % that is % keeps the journal entry it was posted with: the link cannot be changed from a signed-in session.',
      v_label, COALESCE(OLD.status, 'without a status') USING ERRCODE = '42501';
  END IF;

  -- back to a draft: only the received bill whose journal failed, the one move of that kind the API makes: a bill the API received
  -- in this request (received_at set within the last ten minutes, an opening bill has none), with no journal link yet, nothing
  -- paid, debited or credited against it, and nothing changed but the status and received_at
  IF NEW.status IS NOT DISTINCT FROM 'draft' THEN
    IF TG_TABLE_NAME = 'purchase_bills' AND OLD.status = 'received'
       AND (v_old ->> 'journal_entry_id') IS NULL
       AND NOT COALESCE((v_old ->> 'is_opening')::boolean, false)
       AND (v_old ->> 'received_at') IS NOT NULL
       AND (v_old ->> 'received_at')::timestamptz > now() - interval '10 minutes'
       AND (v_new ->> 'received_at') IS NULL
       AND COALESCE((v_old ->> 'paid_paise')::numeric, 0) = 0
       AND COALESCE((v_old ->> 'debited_paise')::numeric, 0) = 0
       AND COALESCE((v_old ->> 'credit_note_paise')::numeric, 0) = 0
       AND v_changed <@ ARRAY['status', 'received_at', 'updated_at'] THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'The % that is % cannot be moved back to a draft from a signed-in session.',
      v_label, COALESCE(OLD.status, 'without a status') USING ERRCODE = '42501';
  END IF;

  -- the soft delete is the opening document's alone, and only while nothing has been paid against it (the API's own 409)
  v_old_open := v_opening AND COALESCE((v_old ->> 'is_opening')::boolean, false)
                AND COALESCE((v_old ->> 'paid_paise')::numeric, 0) = 0;
  SELECT array_agg(c ORDER BY c) INTO v_frozen
    FROM unnest(v_changed) AS c
   WHERE NOT (c = ANY (v_allowed))
     AND NOT (c = 'deleted_at' AND v_old_open);
  IF v_frozen IS NOT NULL THEN
    RAISE EXCEPTION 'The % that is % cannot be changed from a signed-in session: % can no longer be edited. Correct an issued document with a credit or debit note.',
      v_label, COALESCE(OLD.status, 'without a status'), array_to_string(v_frozen[1:6], ', ') USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END;
$$;

CREATE OR REPLACE TRIGGER a_documents_settlement_is_written_by_the_api_only
  BEFORE INSERT OR UPDATE OF status, journal_entry_id, issued_at, paid_paise, paid_txn, credited_paise, debit_note_paise ON public.client_sales_invoices
  FOR EACH ROW EXECUTE FUNCTION public.refuse_a_signed_in_change_of_a_documents_settlement('status,journal_entry_id,issued_at,paid_paise,paid_txn,credited_paise,debit_note_paise', 'invoice');
CREATE OR REPLACE TRIGGER a_documents_settlement_is_written_by_the_api_only
  BEFORE INSERT OR UPDATE OF status, journal_entry_id, received_at, cancelled_at, paid_paise, paid_txn, debited_paise, credit_note_paise ON public.purchase_bills
  FOR EACH ROW EXECUTE FUNCTION public.refuse_a_signed_in_change_of_a_documents_settlement('status,journal_entry_id,received_at,cancelled_at,paid_paise,paid_txn,debited_paise,credit_note_paise', 'bill');
CREATE OR REPLACE TRIGGER a_documents_settlement_is_written_by_the_api_only
  BEFORE INSERT OR UPDATE OF status, journal_entry_id, applied_paise ON public.credit_notes
  FOR EACH ROW EXECUTE FUNCTION public.refuse_a_signed_in_change_of_a_documents_settlement('status,journal_entry_id,applied_paise', 'credit note');
CREATE OR REPLACE TRIGGER a_documents_settlement_is_written_by_the_api_only
  BEFORE INSERT OR UPDATE OF status, journal_entry_id, applied_paise ON public.debit_notes
  FOR EACH ROW EXECUTE FUNCTION public.refuse_a_signed_in_change_of_a_documents_settlement('status,journal_entry_id,applied_paise', 'debit note');
CREATE OR REPLACE TRIGGER a_documents_settlement_is_written_by_the_api_only
  BEFORE INSERT OR UPDATE OF status, journal_entry_id, applied_paise ON public.sales_debit_notes
  FOR EACH ROW EXECUTE FUNCTION public.refuse_a_signed_in_change_of_a_documents_settlement('status,journal_entry_id,applied_paise', 'sales debit note');
CREATE OR REPLACE TRIGGER a_documents_settlement_is_written_by_the_api_only
  BEFORE INSERT OR UPDATE OF status, journal_entry_id, applied_paise ON public.purchase_credit_notes
  FOR EACH ROW EXECUTE FUNCTION public.refuse_a_signed_in_change_of_a_documents_settlement('status,journal_entry_id,applied_paise', 'purchase credit note');
DROP FUNCTION IF EXISTS public.issue_note_atomic(jsonb, jsonb, jsonb);
DO $open$
BEGIN
  IF COALESCE((SELECT pg_get_expr(d.adbin, d.adrelid) FROM pg_attrdef d JOIN pg_attribute a ON a.attrelid = d.adrelid AND a.attnum = d.adnum
       WHERE a.attrelid = 'public.client_sales_invoices'::regclass AND a.attname = 'txn_outstanding' AND NOT a.attisdropped) LIKE '%credited_txn%', false) THEN
    DROP INDEX IF EXISTS public.idx_csi_open_foreign;
    ALTER TABLE public.client_sales_invoices DROP COLUMN IF EXISTS txn_outstanding;
    ALTER TABLE public.client_sales_invoices ADD COLUMN txn_outstanding bigint GENERATED ALWAYS AS (COALESCE(txn_total, 0) - COALESCE(paid_txn, 0)) STORED;
    COMMENT ON COLUMN public.client_sales_invoices.txn_outstanding IS 'Amount still open in the TRANSACTION currency, in minor units: txn_total - paid_txn. Generated, so it cannot drift from its parts. Migration 280.';
    CREATE INDEX idx_csi_open_foreign ON public.client_sales_invoices (firm_id, client_id, invoice_date)
      WHERE txn_currency <> 'INR' AND txn_outstanding > 0 AND status NOT IN ('draft', 'cancelled', 'paid');
  END IF;
END $open$;
ALTER TABLE public.client_sales_invoices DROP COLUMN IF EXISTS credited_txn, DROP COLUMN IF EXISTS debit_note_txn;
DO $open$
BEGIN
  IF COALESCE((SELECT pg_get_expr(d.adbin, d.adrelid) FROM pg_attrdef d JOIN pg_attribute a ON a.attrelid = d.adrelid AND a.attnum = d.adnum
       WHERE a.attrelid = 'public.purchase_bills'::regclass AND a.attname = 'txn_outstanding' AND NOT a.attisdropped) LIKE '%debited_txn%', false) THEN
    DROP INDEX IF EXISTS public.idx_pb_open_foreign;
    ALTER TABLE public.purchase_bills DROP COLUMN IF EXISTS txn_outstanding;
    ALTER TABLE public.purchase_bills ADD COLUMN txn_outstanding bigint GENERATED ALWAYS AS (COALESCE(txn_net_payable, 0) - COALESCE(paid_txn, 0)) STORED;
    COMMENT ON COLUMN public.purchase_bills.txn_outstanding IS 'Amount still open in the TRANSACTION currency, in minor units: txn_net_payable - paid_txn. Generated, so it cannot drift from its parts. Migration 280.';
    CREATE INDEX idx_pb_open_foreign ON public.purchase_bills (firm_id, client_id, bill_date)
      WHERE txn_currency <> 'INR' AND txn_outstanding > 0 AND status NOT IN ('draft', 'cancelled', 'paid');
  END IF;
END $open$;
ALTER TABLE public.purchase_bills DROP COLUMN IF EXISTS debited_txn, DROP COLUMN IF EXISTS credit_note_txn;

DROP INDEX IF EXISTS public.uq_credit_note_allocations_with_the_note;
ALTER TABLE public.credit_note_allocations DROP CONSTRAINT IF EXISTS credit_note_allocations_an_application_is_whole;
ALTER TABLE public.credit_note_allocations DROP CONSTRAINT IF EXISTS credit_note_allocations_allocated_paise_check;
ALTER TABLE public.credit_note_allocations ADD CONSTRAINT credit_note_allocations_allocated_paise_check CHECK (allocated_paise > 0);
ALTER TABLE public.credit_note_allocations DROP CONSTRAINT IF EXISTS credit_note_allocations_credit_note_id_sales_invoice_id_key;
ALTER TABLE public.credit_note_allocations ADD CONSTRAINT credit_note_allocations_credit_note_id_sales_invoice_id_key UNIQUE (credit_note_id, sales_invoice_id);
ALTER TABLE public.credit_note_allocations DROP COLUMN IF EXISTS allocated_txn, DROP COLUMN IF EXISTS applied_on, DROP COLUMN IF EXISTS advance_paise, DROP COLUMN IF EXISTS fx_entry_id;
DROP INDEX IF EXISTS public.uq_debit_note_allocations_with_the_note;
ALTER TABLE public.debit_note_allocations DROP CONSTRAINT IF EXISTS debit_note_allocations_an_application_is_whole;
ALTER TABLE public.debit_note_allocations DROP CONSTRAINT IF EXISTS debit_note_allocations_allocated_paise_check;
ALTER TABLE public.debit_note_allocations ADD CONSTRAINT debit_note_allocations_allocated_paise_check CHECK (allocated_paise > 0);
ALTER TABLE public.debit_note_allocations DROP CONSTRAINT IF EXISTS debit_note_allocations_debit_note_id_purchase_bill_id_key;
ALTER TABLE public.debit_note_allocations ADD CONSTRAINT debit_note_allocations_debit_note_id_purchase_bill_id_key UNIQUE (debit_note_id, purchase_bill_id);
ALTER TABLE public.debit_note_allocations DROP COLUMN IF EXISTS allocated_txn, DROP COLUMN IF EXISTS applied_on, DROP COLUMN IF EXISTS advance_paise, DROP COLUMN IF EXISTS fx_entry_id;
DROP INDEX IF EXISTS public.uq_sales_debit_note_allocations_with_the_note;
DROP INDEX IF EXISTS public.uq_purchase_credit_note_allocations_with_the_note;
ALTER TABLE public.sales_debit_note_allocations DROP COLUMN IF EXISTS allocated_txn;
ALTER TABLE public.purchase_credit_note_allocations DROP COLUMN IF EXISTS allocated_txn;
DROP INDEX IF EXISTS public.idx_credit_notes_with_credit_left;
ALTER TABLE public.credit_notes DROP COLUMN IF EXISTS left_paise;
DROP INDEX IF EXISTS public.idx_debit_notes_with_credit_left;
ALTER TABLE public.debit_notes DROP COLUMN IF EXISTS left_paise;
ALTER TABLE public.credit_notes DROP CONSTRAINT IF EXISTS credit_notes_a_note_abroad_is_whole;
ALTER TABLE public.credit_notes DROP COLUMN IF EXISTS txn_currency, DROP COLUMN IF EXISTS exchange_rate, DROP COLUMN IF EXISTS txn_taxable, DROP COLUMN IF EXISTS txn_total_gst,
  DROP COLUMN IF EXISTS txn_total, DROP COLUMN IF EXISTS rate_basis, DROP COLUMN IF EXISTS books_rate, DROP COLUMN IF EXISTS books_rate_source,
  DROP COLUMN IF EXISTS party_paise, DROP COLUMN IF EXISTS applied_txn;
ALTER TABLE public.debit_notes DROP CONSTRAINT IF EXISTS debit_notes_a_note_abroad_is_whole;
ALTER TABLE public.debit_notes DROP COLUMN IF EXISTS txn_currency, DROP COLUMN IF EXISTS exchange_rate, DROP COLUMN IF EXISTS txn_taxable, DROP COLUMN IF EXISTS txn_total_gst,
  DROP COLUMN IF EXISTS txn_total, DROP COLUMN IF EXISTS rate_basis, DROP COLUMN IF EXISTS books_rate, DROP COLUMN IF EXISTS books_rate_source,
  DROP COLUMN IF EXISTS party_paise, DROP COLUMN IF EXISTS applied_txn;
ALTER TABLE public.sales_debit_notes DROP CONSTRAINT IF EXISTS sales_debit_notes_a_note_abroad_is_whole;
ALTER TABLE public.sales_debit_notes DROP COLUMN IF EXISTS txn_currency, DROP COLUMN IF EXISTS exchange_rate, DROP COLUMN IF EXISTS txn_taxable, DROP COLUMN IF EXISTS txn_total_gst,
  DROP COLUMN IF EXISTS txn_total, DROP COLUMN IF EXISTS rate_basis, DROP COLUMN IF EXISTS books_rate, DROP COLUMN IF EXISTS books_rate_source,
  DROP COLUMN IF EXISTS party_paise, DROP COLUMN IF EXISTS applied_txn;
ALTER TABLE public.purchase_credit_notes DROP CONSTRAINT IF EXISTS purchase_credit_notes_a_note_abroad_is_whole;
ALTER TABLE public.purchase_credit_notes DROP COLUMN IF EXISTS txn_currency, DROP COLUMN IF EXISTS exchange_rate, DROP COLUMN IF EXISTS txn_taxable, DROP COLUMN IF EXISTS txn_total_gst,
  DROP COLUMN IF EXISTS txn_total, DROP COLUMN IF EXISTS rate_basis, DROP COLUMN IF EXISTS books_rate, DROP COLUMN IF EXISTS books_rate_source,
  DROP COLUMN IF EXISTS party_paise, DROP COLUMN IF EXISTS applied_txn;
COMMIT;
