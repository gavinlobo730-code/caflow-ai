-- 1014: a payment to a supplier that takes a discount is recorded (ledger POST-A-979).
--
-- WHAT WAS WRONG. A payment that settles its bills short records the rest as discount received (POST-B-172, migration 826:
-- `purchase_payments.discount_paise`). It gives the bills MORE than the money that left: 97,000 paid and 3,000 of discount settle a
-- bill of 1,00,000, and nothing is left. `settle_payment_atomic` (migration 784, restated by 1006) checks that what a rupee payment
-- says is left of it is its amount less what it gave to bills. It was written before the discount had a column and never counted it,
-- so it read 97,000 less 1,00,000, found that 3,000 less than nothing should be left, and refused EVERY supplier payment with a
-- discount. The screen offers the discount, the service works it out, and the save failed. No such payment is stored, so no figure in
-- the books is wrong. The tests did not see it because the only one that recorded such a payment ran without a database.
--
-- WHAT THIS DOES. The same function with that one check counting the discount, and one more that says what a discount is: it is taken
-- on bills in rupees that the payment settles in full, which the service refuses in words before it gets here.
--
-- The body is migration 1006's, restated whole (a replacement replaces everything). The function's signature, its owner's rights, its
-- search path and who may execute it are unchanged: CREATE OR REPLACE keeps the grants migration 784 gave.
BEGIN;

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
  v_expect_open_txn   bigint;      -- migration 1006
  v_expect_open_paise bigint;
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
  FOR v_bill_id, v_allocated_paise, v_allocated_txn, v_expect_paid, v_expect_paid_txn, v_expect_debited, v_expect_open_txn, v_expect_open_paise, v_readings_agree IN
    SELECT (x->>'purchase_bill_id')::uuid,
           sum(COALESCE((x->>'allocated_paise')::bigint, 0)),
           sum(COALESCE(NULLIF(x->>'allocated_txn', '')::bigint, 0)),
           min(NULLIF(x->>'expect_paid_paise', '')::bigint),
           min(NULLIF(x->>'expect_paid_txn', '')::bigint),
           min(NULLIF(x->>'expect_debited_paise', '')::bigint),
           min(NULLIF(x->>'expect_open_txn', '')::bigint),
           min(NULLIF(x->>'expect_open_paise', '')::bigint),
           -- several rows for one bill must say ONE thing about what was read of it
           count(DISTINCT COALESCE(x->>'expect_paid_paise', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_paid_txn', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_debited_paise', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_open_txn', '')) = 1
             AND count(DISTINCT COALESCE(x->>'expect_open_paise', '')) = 1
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
           COALESCE(b.txn_outstanding, 0) AS open_txn, COALESCE(b.outstanding_paise, 0) AS open_paise, COALESCE(b.paid_txn, 0) AS paid_txn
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
         OR (v_expect_debited IS NOT NULL AND v_bill.debited <> v_expect_debited)
         -- migration 1006: a note of either kind moves what is open in both amounts, so what is open is what is compared
         OR (v_expect_open_txn IS NOT NULL AND v_bill.open_txn <> v_expect_open_txn)
         OR (v_expect_open_paise IS NOT NULL AND v_bill.open_paise <> v_expect_open_paise) THEN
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
      IF v_allocated_txn > v_bill.open_txn THEN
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
      -- a foreign bill is paid when nothing of it is left open in ITS currency, what its notes took off or added counted
      -- (migration 1006); the rupees clear exactly because the caller snaps the last settlement to what is left
      v_new_status := CASE WHEN v_allocated_txn >= v_bill.open_txn THEN 'paid' ELSE 'partially_paid' END;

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

  -- What a RUPEE payment says is left of it (the advance: the AP ageing and a later re-allocation read it) is its amount and the
  -- discount received with it, less what this call gave to bills (migration 1014). A foreign payment's is carried at the payment's own
  -- rate and is the caller's figure.
  IF NOT v_foreign AND v_payment_row.unallocated_paise
                       IS DISTINCT FROM v_payment_row.amount_paise + v_payment_row.discount_paise - v_total_allocated THEN
    RAISE EXCEPTION 'settle_payment_atomic: the payment says % paise are left of it and % are (amount % and discount % less % allocated)',
      v_payment_row.unallocated_paise, v_payment_row.amount_paise + v_payment_row.discount_paise - v_total_allocated,
      v_payment_row.amount_paise, v_payment_row.discount_paise, v_total_allocated;
  END IF;
  -- A discount received is the rest of the bills it was taken on. Left unapplied it would be an advance nobody paid.
  IF v_payment_row.discount_paise <> 0 AND (v_foreign OR v_payment_row.unallocated_paise <> 0) THEN
    RAISE EXCEPTION 'settle_payment_atomic: a discount received is taken on rupee bills it settles in full, and % paise of this payment are left',
      v_payment_row.unallocated_paise;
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


DO $check$
BEGIN
  IF position('v_payment_row.discount_paise - v_total_allocated' IN
              (SELECT prosrc FROM pg_proc WHERE oid = 'public.settle_payment_atomic__unguarded(jsonb, jsonb, jsonb, jsonb)'::regprocedure)) = 0 THEN
    RAISE EXCEPTION 'migration 1014: the function does not count a discount';
  END IF;
  IF has_function_privilege('authenticated', 'public.settle_payment_atomic__unguarded(jsonb, jsonb, jsonb, jsonb)', 'EXECUTE')
     OR has_function_privilege('anon', 'public.settle_payment_atomic__unguarded(jsonb, jsonb, jsonb, jsonb)', 'EXECUTE') THEN
    RAISE EXCEPTION 'migration 1014: a signed-in session may execute the function';
  END IF;
END
$check$;

COMMIT;
