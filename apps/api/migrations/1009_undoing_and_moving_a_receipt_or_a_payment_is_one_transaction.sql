-- Migration 1009: undoing a receipt or a payment, and moving a rupee one to other documents, is one transaction each (POST-A-971).
--
-- WHAT WAS WRONG
--   Recording a receipt, a payment or a refund is one database transaction (migrations 160, 781, 784 and 1007). Undoing a receipt or a payment was not: each invoice or bill was given
--   back what it had been paid, the allocations were voided, the entry was reversed and the document was marked reversed in separate writes, and moving a rupee receipt or payment to
--   other documents was the same. A request that died in the middle left the books between the two states until a person looked.
--   Three smaller faults went with it, each found while this was written:
--     * the realised exchange difference of a receipt or a payment in a foreign currency stayed in the exchange report after the receipt was undone, while the ledger had taken it back;
--     * a receipt that had been undone could still be put against invoices, which then read as paid with money that had gone back (a payment was refused, a receipt was not);
--     * moving a receipt deleted every allocation and wrote them again, so one that had not changed read as made today. What was adjusted against an advance by the end of a month is
--       read off that date for GSTR-1 Table 11.
--
-- WHAT THIS ADDS
--   1. reverse_settlement_atomic: locks the receipt or the payment, then its documents in the order of their ids, gives each back what it was paid, voids the allocations, posts the
--      reversal and those of the exchange differences recognised on it later, writes the exchange differences the other way, and marks it reversed, with why if a cheque came back.
--   2. reallocate_settlement_atomic: under the same locks, moves a rupee receipt or payment to the documents asked for. An allocation that is not changing is not touched, one that
--      grows gets a row for what is added, and one that shrinks loses its newest rows first.
--   3. Migration 955's rule of one row to a receipt and its invoice becomes one row to each time they are put together, so that what is added on a later day keeps its own day.
--   Each is the server's alone and asks for itself what its caller has asked already: the firm, the client, the closed year, the party, the currency and what is left of the document.
--
-- THE LAW. The Companies Act 2013 s.128(1) asks for books that give a true and fair view on an accrual basis and double entry; AS 11 paragraph 13 takes the exchange difference on
-- settling a monetary item to the statement of profit and loss of the period. No figure of either is held here.

BEGIN;

-- One row for a receipt and an invoice each time they are put together. `created_at` is the transaction's own clock, so one transaction still writes one row for the pair.
DROP INDEX IF EXISTS public.uq_receipt_allocations_with_the_receipt;
CREATE UNIQUE INDEX uq_receipt_allocations_with_the_receipt ON public.receipt_allocations (receipt_id, sales_invoice_id, created_at) WHERE applied_on IS NULL;
DROP INDEX IF EXISTS public.uq_purchase_payment_allocations_with_the_payment;
CREATE UNIQUE INDEX uq_purchase_payment_allocations_with_the_payment ON public.purchase_payment_allocations (purchase_payment_id, purchase_bill_id, created_at) WHERE applied_on IS NULL;

CREATE OR REPLACE FUNCTION public.settlement_status_of(p_on_a_bill boolean, p_worth bigint, p_settled_by_notes bigint, p_paid bigint, p_was text)
 RETURNS text
 LANGUAGE sql
 IMMUTABLE
 SET search_path TO 'public', 'pg_temp'
AS $function$
  -- The status a document takes from what has been paid of it, as `settle_receipt_atomic` and `settle_payment_atomic` give it. A draft or a cancelled one keeps its own.
  SELECT CASE WHEN p_was IN ('draft', 'cancelled') THEN p_was
              WHEN (p_on_a_bill OR p_worth > 0) AND p_paid + p_settled_by_notes >= p_worth THEN 'paid'
              WHEN p_paid > 0 THEN 'partially_paid'
              WHEN p_on_a_bill THEN 'received'
              ELSE 'issued' END
$function$;

CREATE OR REPLACE FUNCTION public.reverse_settlement_atomic(p_undo jsonb, p_journal_entry jsonb, p_journal_lines jsonb, p_exchange jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public', 'pg_temp'
AS $function$
DECLARE
  v_kind    text := p_undo->>'kind';
  v_bills   boolean := v_kind = 'payment';
  v_id      uuid := NULLIF(p_undo->>'id', '')::uuid;
  v_firm    uuid := NULLIF(p_undo->>'firm_id', '')::uuid;
  v_client  uuid := NULLIF(p_undo->>'client_id', '')::uuid;
  v_on      date := NULLIF(p_undo->>'reversed_on', '')::date;
  v_returned boolean := COALESCE((p_undo->>'cheque_returned')::boolean, false);
  v_row     record;
  v_doc     record;
  v_give    record;
  v_found   jsonb;
  v_entries uuid[];
  v_named   uuid[];
  v_entry   uuid;
  v_undone  uuid;
  v_status  text;
  v_reason  text;
  v_docs    jsonb := '[]'::jsonb;
  v_x       jsonb;
BEGIN
  IF v_kind IS NULL OR v_kind NOT IN ('receipt', 'payment') OR v_id IS NULL OR v_on IS NULL THEN
    RAISE EXCEPTION 'reverse_settlement_atomic: say which receipt or payment is undone, and on which day';
  END IF;
  -- No signed-in caller holds EXECUTE (below); a grant restored by hand would meet this check first.
  PERFORM public.assert_caller_acts_for('reverse_settlement_atomic', v_firm, v_client, '[["accounting","approve","Partner"]]'::jsonb);
  IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = v_client AND c.firm_id = v_firm) THEN
    RAISE EXCEPTION 'reverse_settlement_atomic: client % is not a client of firm %', v_client, v_firm USING ERRCODE = '42501';
  END IF;
  PERFORM public.carry_audit_actor(p_undo->>'audit_actor', p_undo->>'created_by', v_firm);
  v_reason := public.period_closure_reason(v_firm, v_client, v_on);
  IF v_reason IS NOT NULL THEN
    RAISE EXCEPTION '%', v_reason;
  END IF;

  -- 1. The receipt or the payment, before its documents, as putting it against one locks them.
  IF v_bills THEN
    SELECT p.id, p.payment_no AS doc_no, p.payment_date AS on_date, p.purchase_bill_id AS bill_id, p.amount_paise, COALESCE(p.txn_amount, 0) AS txn_amount, p.journal_entry_id,
           COALESCE(p.is_reversed, false) AS gone, p.refunded_paise INTO v_row
      FROM public.purchase_payments p WHERE p.id = v_id AND p.firm_id = v_firm AND p.client_id = v_client FOR UPDATE;
  ELSE
    SELECT r.id, r.receipt_no AS doc_no, r.receipt_date AS on_date, NULL::uuid AS bill_id, r.amount_paise, COALESCE(r.txn_amount, 0) AS txn_amount, r.journal_entry_id,
           COALESCE(r.is_reversed, false) AS gone, r.refunded_paise INTO v_row
      FROM public.receipts r WHERE r.id = v_id AND r.firm_id = v_firm AND r.client_id = v_client FOR UPDATE;
  END IF;
  IF v_row.id IS NULL THEN
    RAISE EXCEPTION 'reverse_settlement_atomic: % % is not part of this client''s books', v_kind, v_id USING ERRCODE = '42501';
  END IF;
  IF v_row.gone THEN
    RAISE EXCEPTION 'reverse_settlement_atomic: % has been reversed already', v_row.doc_no USING ERRCODE = '55000';
  END IF;
  IF v_row.refunded_paise > 0 THEN
    RAISE EXCEPTION 'reverse_settlement_atomic: some of % has been paid back, so it is not reversed over that', v_row.doc_no USING ERRCODE = 'VP001';
  END IF;
  IF v_on < v_row.on_date THEN
    RAISE EXCEPTION 'reverse_settlement_atomic: % is dated % and cannot be reversed on %', v_row.doc_no, v_row.on_date, v_on;
  END IF;
  IF v_row.journal_entry_id IS NULL OR (p_journal_entry->>'firm_id')::uuid IS DISTINCT FROM v_firm OR (p_journal_entry->>'client_id')::uuid IS DISTINCT FROM v_client
     OR (p_journal_entry->>'entry_date')::date IS DISTINCT FROM v_on OR (p_journal_entry->>'reversal_of')::uuid IS DISTINCT FROM v_row.journal_entry_id THEN
    RAISE EXCEPTION 'reverse_settlement_atomic: the entry does not reverse % on %', v_row.doc_no, v_on USING ERRCODE = '42501';
  END IF;

  -- 2. The exchange differences recognised later, on the parts of it applied to other documents, and those undone for one taken back since: each has an entry, and every one is undone
  --    here or none is (POST-A-957, POST-A-969). One applied between the read and this lock is a reason to read again.
  IF v_bills THEN
    SELECT COALESCE(array_agg(DISTINCT e.id), '{}') INTO v_entries FROM (
      SELECT a.fx_entry_id AS id FROM public.purchase_payment_allocations a WHERE a.purchase_payment_id = v_id AND a.fx_entry_id IS NOT NULL AND NOT COALESCE(a.is_voided, false)
      UNION
      SELECT t.take_back_entry_id FROM public.purchase_payment_allocations t WHERE t.purchase_payment_id = v_id AND t.take_back_entry_id IS NOT NULL
         AND EXISTS (SELECT 1 FROM public.purchase_payment_allocations a WHERE a.purchase_payment_id = v_id AND a.fx_entry_id = t.fx_entry_id AND NOT COALESCE(a.is_voided, false))) AS e;
  ELSE
    SELECT COALESCE(array_agg(DISTINCT e.id), '{}') INTO v_entries FROM (
      SELECT a.fx_entry_id AS id FROM public.receipt_allocations a WHERE a.receipt_id = v_id AND a.fx_entry_id IS NOT NULL AND NOT COALESCE(a.is_voided, false)
      UNION
      SELECT t.take_back_entry_id FROM public.receipt_allocations t WHERE t.receipt_id = v_id AND t.take_back_entry_id IS NOT NULL
         AND EXISTS (SELECT 1 FROM public.receipt_allocations a WHERE a.receipt_id = v_id AND a.fx_entry_id = t.fx_entry_id AND NOT COALESCE(a.is_voided, false))) AS e;
  END IF;
  SELECT COALESCE(array_agg((x->'entry'->>'reversal_of')::uuid), '{}') INTO v_named FROM jsonb_array_elements(COALESCE(p_exchange, '[]'::jsonb)) AS x;
  IF cardinality(v_named) <> cardinality(v_entries) OR NOT (v_named @> v_entries AND v_entries @> v_named) THEN
    RAISE EXCEPTION 'reverse_settlement_atomic: what % was applied to changed while this was being prepared', v_row.doc_no USING ERRCODE = 'VP001';
  END IF;

  -- 3. Each document gives back what it was paid. A payment recorded against one bill settled it at the bill's own booked rate: the cash, and the difference between the two.
  FOR v_give IN
    SELECT g.document_id, sum(g.paise)::bigint AS paise, sum(g.txn)::bigint AS txn FROM (
      SELECT a.sales_invoice_id AS document_id, a.allocated_paise AS paise, COALESCE(a.allocated_txn, 0) AS txn FROM public.receipt_allocations a
       WHERE NOT v_bills AND a.receipt_id = v_id AND NOT COALESCE(a.is_voided, false)
      UNION ALL
      SELECT a.purchase_bill_id, a.allocated_paise, COALESCE(a.allocated_txn, 0) FROM public.purchase_payment_allocations a
       WHERE v_bills AND v_row.bill_id IS NULL AND a.purchase_payment_id = v_id AND NOT COALESCE(a.is_voided, false)
      UNION ALL
      SELECT v_row.bill_id, v_row.amount_paise + COALESCE((SELECT sum(f.base_delta_paise) FROM public.fx_adjustments f WHERE f.firm_id = v_firm AND f.client_id = v_client
                                                              AND f.document_type = 'purchase_payment' AND f.document_id = v_id), 0), v_row.txn_amount
       WHERE v_row.bill_id IS NOT NULL) AS g
     GROUP BY g.document_id ORDER BY g.document_id LOOP
    IF v_bills THEN
      SELECT b.id, b.bill_no AS doc_no, b.status, COALESCE(b.paid_paise, 0) AS paid, COALESCE(b.paid_txn, 0) AS paid_txn,
             COALESCE(b.net_payable_paise, 0) + COALESCE(b.credit_note_paise, 0) AS worth, COALESCE(b.debited_paise, 0) AS by_notes INTO v_doc
        FROM public.purchase_bills b WHERE b.id = v_give.document_id AND b.firm_id = v_firm AND b.client_id = v_client FOR NO KEY UPDATE;
    ELSE
      SELECT i.id, i.invoice_no AS doc_no, i.status, COALESCE(i.paid_paise, 0) AS paid, COALESCE(i.paid_txn, 0) AS paid_txn,
             COALESCE(i.total_paise, 0) + COALESCE(i.debit_note_paise, 0) AS worth, COALESCE(i.credited_paise, 0) AS by_notes INTO v_doc
        FROM public.client_sales_invoices i WHERE i.id = v_give.document_id AND i.firm_id = v_firm AND i.client_id = v_client FOR NO KEY UPDATE;
    END IF;
    CONTINUE WHEN v_doc.id IS NULL;
    v_status := public.settlement_status_of(v_bills, v_doc.worth, v_doc.by_notes, GREATEST(v_doc.paid - v_give.paise, 0), v_doc.status);
    IF v_bills THEN
      UPDATE public.purchase_bills SET paid_paise = GREATEST(v_doc.paid - v_give.paise, 0), paid_txn = GREATEST(v_doc.paid_txn - v_give.txn, 0), status = v_status, updated_at = now() WHERE id = v_doc.id;
    ELSE
      UPDATE public.client_sales_invoices SET paid_paise = GREATEST(v_doc.paid - v_give.paise, 0), paid_txn = GREATEST(v_doc.paid_txn - v_give.txn, 0), status = v_status, updated_at = now() WHERE id = v_doc.id;
    END IF;
    v_docs := v_docs || jsonb_build_object('id', v_doc.id, 'number', v_doc.doc_no, 'gave_back_paise', v_give.paise, 'status', v_status);
  END LOOP;

  -- 4. The entries: the document's own the other way, and each exchange difference's. The report of realised differences reads its rows and not the ledger, so each row it holds for what
  --    is undone gets one the other way, under a name of its own: what a payment relieved a bill of is worked out from the rows under the first name, on any day before this one.
  v_entry := public.post_journal_atomic(p_journal_entry, p_journal_lines);
  INSERT INTO public.fx_adjustments (firm_id, client_id, kind, document_type, document_id, currency, original_rate, settlement_rate, base_delta_paise, journal_entry_id, rate_source, created_by)
  SELECT f.firm_id, f.client_id, f.kind, f.document_type || '_reversal', f.document_id, f.currency, f.original_rate, f.settlement_rate, -f.base_delta_paise, v_entry, f.rate_source,
         NULLIF(p_undo->>'created_by', '')::uuid
    FROM public.fx_adjustments f WHERE f.firm_id = v_firm AND f.client_id = v_client AND f.kind = 'realized' AND f.document_id = v_id
     AND f.document_type = CASE WHEN v_bills THEN 'purchase_payment' ELSE 'receipt' END;
  FOR v_x IN SELECT x FROM jsonb_array_elements(COALESCE(p_exchange, '[]'::jsonb)) AS x LOOP
    IF (v_x->'entry'->>'firm_id')::uuid IS DISTINCT FROM v_firm OR (v_x->'entry'->>'client_id')::uuid IS DISTINCT FROM v_client OR (v_x->'entry'->>'entry_date')::date < v_on THEN
      RAISE EXCEPTION 'reverse_settlement_atomic: an exchange difference is undone in these books, on the day of the reversal or later' USING ERRCODE = '42501';
    END IF;
    v_undone := public.post_journal_atomic(v_x->'entry', v_x->'lines');
    INSERT INTO public.fx_adjustments (firm_id, client_id, kind, document_type, document_id, currency, original_rate, settlement_rate, base_delta_paise, journal_entry_id, rate_source, created_by)
    SELECT f.firm_id, f.client_id, f.kind, f.document_type || '_reversal', f.document_id, f.currency, f.original_rate, f.settlement_rate, -f.base_delta_paise, v_undone, f.rate_source,
           NULLIF(p_undo->>'created_by', '')::uuid
      FROM public.fx_adjustments f WHERE f.firm_id = v_firm AND f.client_id = v_client AND f.kind = 'realized' AND f.journal_entry_id = (v_x->'entry'->>'reversal_of')::uuid;
  END LOOP;

  -- 5. The allocations settle nothing any more, and the document says it was undone.
  IF v_bills THEN
    UPDATE public.purchase_payment_allocations SET is_voided = true WHERE purchase_payment_id = v_id AND NOT COALESCE(is_voided, false);
    UPDATE public.purchase_payments SET is_reversed = true, updated_at = now(), cheque_returned_on = CASE WHEN v_returned THEN v_on END,
           cheque_return_reason = CASE WHEN v_returned THEN p_undo->>'cheque_return_reason' END WHERE id = v_id;
  ELSE
    UPDATE public.receipt_allocations SET is_voided = true WHERE receipt_id = v_id AND NOT COALESCE(is_voided, false);
    UPDATE public.receipts SET is_reversed = true, updated_at = now(), cheque_returned_on = CASE WHEN v_returned THEN v_on END,
           cheque_return_reason = CASE WHEN v_returned THEN p_undo->>'cheque_return_reason' END WHERE id = v_id;
  END IF;
  RETURN jsonb_build_object('id', v_id, 'journal_entry_id', v_entry, 'documents', v_docs);
END $function$;

CREATE OR REPLACE FUNCTION public.reallocate_settlement_atomic(p_move jsonb, p_allocations jsonb)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public', 'pg_temp'
AS $function$
DECLARE
  v_kind    text := p_move->>'kind';
  v_bills   boolean := v_kind = 'payment';
  v_id      uuid := NULLIF(p_move->>'id', '')::uuid;
  v_firm    uuid := NULLIF(p_move->>'firm_id', '')::uuid;
  v_client  uuid := NULLIF(p_move->>'client_id', '')::uuid;
  v_row     record;
  v_doc     record;
  v_each    record;
  v_old     record;
  v_total   bigint;
  v_less    bigint;
  v_left    bigint;
  v_status  text;
  v_docs    jsonb := '[]'::jsonb;
BEGIN
  IF v_kind IS NULL OR v_kind NOT IN ('receipt', 'payment') OR v_id IS NULL THEN
    RAISE EXCEPTION 'reallocate_settlement_atomic: say which receipt or payment is moved';
  END IF;
  PERFORM public.assert_caller_acts_for('reallocate_settlement_atomic', v_firm, v_client, '[["accounting","write","Executive"]]'::jsonb);
  IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = v_client AND c.firm_id = v_firm) THEN
    RAISE EXCEPTION 'reallocate_settlement_atomic: client % is not a client of firm %', v_client, v_firm USING ERRCODE = '42501';
  END IF;
  PERFORM public.carry_audit_actor(p_move->>'audit_actor', p_move->>'created_by', v_firm);
  IF EXISTS (SELECT 1 FROM jsonb_array_elements(COALESCE(p_allocations, '[]'::jsonb)) AS a
              WHERE NULLIF(a->>'document_id', '') IS NULL OR COALESCE((a->>'allocated_paise')::bigint, 0) <= 0) THEN
    RAISE EXCEPTION 'reallocate_settlement_atomic: each part names a document and is above nil';
  END IF;

  -- 1. The receipt or the payment. What a write-off, a discount or a foreign currency belongs to is not moved: the service says so in words before this is reached.
  IF v_bills THEN
    SELECT p.id, p.payment_no AS doc_no, p.vendor_id AS party, upper(COALESCE(p.txn_currency, 'INR')) AS ccy, COALESCE(p.is_reversed, false) AS gone, p.purchase_bill_id IS NOT NULL
           OR COALESCE(p.discount_paise, 0) <> 0 AS fixed, p.amount_paise - p.refunded_paise AS worth INTO v_row
      FROM public.purchase_payments p WHERE p.id = v_id AND p.firm_id = v_firm AND p.client_id = v_client FOR UPDATE;
  ELSE
    SELECT r.id, r.receipt_no AS doc_no, r.customer_id AS party, upper(COALESCE(r.txn_currency, 'INR')) AS ccy, COALESCE(r.is_reversed, false) AS gone,
           COALESCE(r.writeoff_paise, 0) <> 0 AS fixed, r.amount_paise + COALESCE(r.tds_paise, 0) - r.refunded_paise AS worth INTO v_row
      FROM public.receipts r WHERE r.id = v_id AND r.firm_id = v_firm AND r.client_id = v_client FOR UPDATE;
  END IF;
  IF v_row.id IS NULL THEN
    RAISE EXCEPTION 'reallocate_settlement_atomic: % % is not part of this client''s books', v_kind, v_id USING ERRCODE = '42501';
  END IF;
  SELECT COALESCE(sum((a->>'allocated_paise')::bigint), 0) INTO v_total FROM jsonb_array_elements(COALESCE(p_allocations, '[]'::jsonb)) AS a;
  IF v_row.gone OR v_row.fixed OR v_row.ccy <> 'INR' OR v_total > v_row.worth THEN
    RAISE EXCEPTION 'reallocate_settlement_atomic: % changed while this was being prepared', v_row.doc_no USING ERRCODE = 'VP001';
  END IF;

  -- 2. Each document it is on or is to be on, in the order of their ids: by how much it goes up or down.
  FOR v_each IN
    SELECT COALESCE(h.document_id, w.document_id) AS document_id, COALESCE(h.paise, 0)::bigint AS has, COALESCE(w.paise, 0)::bigint AS wants
      FROM (SELECT x.document_id, sum(x.paise) AS paise FROM (
              SELECT a.sales_invoice_id AS document_id, a.allocated_paise AS paise FROM public.receipt_allocations a WHERE NOT v_bills AND a.receipt_id = v_id AND NOT COALESCE(a.is_voided, false)
              UNION ALL
              SELECT a.purchase_bill_id, a.allocated_paise FROM public.purchase_payment_allocations a WHERE v_bills AND a.purchase_payment_id = v_id AND NOT COALESCE(a.is_voided, false)) AS x
             GROUP BY x.document_id) AS h
      FULL JOIN (SELECT (a->>'document_id')::uuid AS document_id, sum((a->>'allocated_paise')::bigint) AS paise FROM jsonb_array_elements(COALESCE(p_allocations, '[]'::jsonb)) AS a
                  GROUP BY 1) AS w ON w.document_id = h.document_id
     ORDER BY 1 LOOP
    CONTINUE WHEN v_each.has = v_each.wants;
    IF v_bills THEN
      SELECT b.id, b.bill_no AS doc_no, b.vendor_id AS party, upper(COALESCE(NULLIF(btrim(b.txn_currency), ''), 'INR')) AS ccy, b.status, COALESCE(b.paid_paise, 0) AS paid,
             COALESCE(b.net_payable_paise, 0) + COALESCE(b.credit_note_paise, 0) AS worth, COALESCE(b.debited_paise, 0) AS by_notes INTO v_doc
        FROM public.purchase_bills b WHERE b.id = v_each.document_id AND b.firm_id = v_firm AND b.client_id = v_client FOR NO KEY UPDATE;
    ELSE
      SELECT i.id, i.invoice_no AS doc_no, i.customer_id AS party, upper(COALESCE(NULLIF(btrim(i.txn_currency), ''), 'INR')) AS ccy, i.status, COALESCE(i.paid_paise, 0) AS paid,
             COALESCE(i.total_paise, 0) + COALESCE(i.debit_note_paise, 0) AS worth, COALESCE(i.credited_paise, 0) AS by_notes INTO v_doc
        FROM public.client_sales_invoices i WHERE i.id = v_each.document_id AND i.firm_id = v_firm AND i.client_id = v_client FOR NO KEY UPDATE;
    END IF;
    IF v_doc.id IS NULL THEN
      RAISE EXCEPTION 'reallocate_settlement_atomic: document % is not part of this client''s books', v_each.document_id USING ERRCODE = '42501';
    END IF;
    IF v_each.wants > v_each.has AND (v_doc.status IN ('draft', 'cancelled') OR v_doc.ccy <> 'INR' OR (v_row.party IS NOT NULL AND v_doc.party IS DISTINCT FROM v_row.party)
                                      OR v_each.wants - v_each.has > v_doc.worth - v_doc.by_notes - v_doc.paid) THEN
      RAISE EXCEPTION 'reallocate_settlement_atomic: % changed while this was being prepared', v_doc.doc_no USING ERRCODE = 'VP001';
    END IF;

    IF v_each.wants > v_each.has THEN
      IF v_bills THEN
        INSERT INTO public.purchase_payment_allocations (purchase_payment_id, purchase_bill_id, allocated_paise) VALUES (v_id, v_doc.id, v_each.wants - v_each.has);
      ELSE
        INSERT INTO public.receipt_allocations (receipt_id, sales_invoice_id, allocated_paise) VALUES (v_id, v_doc.id, v_each.wants - v_each.has);
      END IF;
    ELSE
      v_less := v_each.has - v_each.wants;
      FOR v_old IN SELECT x.id, x.paise FROM (
          SELECT a.id, a.allocated_paise AS paise, a.created_at FROM public.receipt_allocations a WHERE NOT v_bills AND a.receipt_id = v_id AND a.sales_invoice_id = v_doc.id AND NOT COALESCE(a.is_voided, false)
          UNION ALL
          SELECT a.id, a.allocated_paise, a.created_at FROM public.purchase_payment_allocations a WHERE v_bills AND a.purchase_payment_id = v_id AND a.purchase_bill_id = v_doc.id
             AND NOT COALESCE(a.is_voided, false)) AS x ORDER BY x.created_at DESC, x.id DESC LOOP
        EXIT WHEN v_less = 0;
        IF v_bills THEN
          IF v_old.paise <= v_less THEN DELETE FROM public.purchase_payment_allocations WHERE id = v_old.id;
          ELSE UPDATE public.purchase_payment_allocations SET allocated_paise = v_old.paise - v_less WHERE id = v_old.id; END IF;
        ELSE
          IF v_old.paise <= v_less THEN DELETE FROM public.receipt_allocations WHERE id = v_old.id;
          ELSE UPDATE public.receipt_allocations SET allocated_paise = v_old.paise - v_less WHERE id = v_old.id; END IF;
        END IF;
        v_less := v_less - LEAST(v_old.paise, v_less);
      END LOOP;
    END IF;

    v_status := public.settlement_status_of(v_bills, v_doc.worth, v_doc.by_notes, GREATEST(v_doc.paid + v_each.wants - v_each.has, 0), v_doc.status);
    IF v_bills THEN
      UPDATE public.purchase_bills SET paid_paise = GREATEST(v_doc.paid + v_each.wants - v_each.has, 0), status = v_status, updated_at = now() WHERE id = v_doc.id;
    ELSE
      UPDATE public.client_sales_invoices SET paid_paise = GREATEST(v_doc.paid + v_each.wants - v_each.has, 0), status = v_status, updated_at = now() WHERE id = v_doc.id;
    END IF;
    v_docs := v_docs || jsonb_build_object('id', v_doc.id, 'number', v_doc.doc_no, 'from_paise', v_each.has, 'to_paise', v_each.wants, 'status', v_status);
  END LOOP;

  -- 3. What is left of it.
  v_left := v_row.worth - v_total;
  IF v_bills THEN
    UPDATE public.purchase_payments SET unallocated_paise = v_left, updated_at = now() WHERE id = v_id;
  ELSE
    UPDATE public.receipts SET unallocated_paise = v_left, updated_at = now() WHERE id = v_id;
  END IF;
  RETURN jsonb_build_object('id', v_id, 'unallocated_paise', v_left, 'documents', v_docs);
END $function$;

COMMENT ON FUNCTION public.reverse_settlement_atomic(jsonb, jsonb, jsonb, jsonb) IS 'Migration 1009: undoes a customer receipt or a supplier payment whole, or not at all. Called by the server through the ledger door.';
COMMENT ON FUNCTION public.reallocate_settlement_atomic(jsonb, jsonb) IS 'Migration 1009: moves a rupee receipt or payment to the documents asked for, whole or not at all. Called by the server through the ledger door.';
REVOKE ALL ON FUNCTION public.settlement_status_of(boolean, bigint, bigint, bigint, text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.settlement_status_of(boolean, bigint, bigint, bigint, text) TO service_role;
REVOKE ALL ON FUNCTION public.reverse_settlement_atomic(jsonb, jsonb, jsonb, jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.reverse_settlement_atomic(jsonb, jsonb, jsonb, jsonb) TO service_role;
REVOKE ALL ON FUNCTION public.reallocate_settlement_atomic(jsonb, jsonb) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.reallocate_settlement_atomic(jsonb, jsonb) TO service_role;

COMMIT;
