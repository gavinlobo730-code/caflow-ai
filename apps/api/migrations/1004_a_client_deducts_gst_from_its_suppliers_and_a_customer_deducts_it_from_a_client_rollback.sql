-- Undoes migration 1004. It refuses while a deduction or a credit is on the books: their journals would name a party no reader of the older functions looks for.
BEGIN;

DO $$
BEGIN
    IF to_regclass('public.gst_tds_deductions') IS NULL THEN RETURN; END IF;
    IF EXISTS (SELECT 1 FROM public.gst_tds_deductions) OR EXISTS (SELECT 1 FROM public.gst_tds_credits) THEN
        RAISE EXCEPTION 'Migration 1004 is not undone while tax deducted under GST is recorded';
    END IF;
END $$;

DROP TABLE IF EXISTS public.gst_tds_deductions, public.gst_tds_not_due, public.gst_tds_returns, public.gst_tds_credits;
DROP FUNCTION IF EXISTS public.a_filed_gstr7_keeps_its_rows();
DROP FUNCTION IF EXISTS public.record_gst_tds_deduction(uuid, uuid, jsonb, uuid[]);
DROP FUNCTION IF EXISTS public.take_back_gst_tds_deduction(uuid, uuid, uuid, uuid, uuid[]);
DROP FUNCTION IF EXISTS public.record_gst_tds_return(uuid, uuid, text, text, date, text, uuid);
DROP FUNCTION IF EXISTS public.bills_a_gst_deductor_may_deduct_from(uuid, uuid, text[], boolean, text, date, date, date, text[], text[], integer);
ALTER TABLE public.client_gst_registrations DROP COLUMN IF EXISTS deducts_on;
ALTER TABLE public.client_gst_registrations DROP CONSTRAINT IF EXISTS client_gst_registrations_gstin_check;
ALTER TABLE public.client_gst_registrations ADD CONSTRAINT client_gst_registrations_gstin_check CHECK (gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
ALTER TABLE public.clients DROP CONSTRAINT IF EXISTS clients_gstin_check;
ALTER TABLE public.clients ADD CONSTRAINT clients_gstin_check CHECK (gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
ALTER TABLE public.ecommerce_operator_supplies DROP CONSTRAINT IF EXISTS ecommerce_operator_supplies_gstin_check;
ALTER TABLE public.ecommerce_operator_supplies ADD CONSTRAINT ecommerce_operator_supplies_gstin_check CHECK (gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
ALTER TABLE public.ecommerce_operator_unregistered_supplies DROP CONSTRAINT IF EXISTS ecommerce_operator_unregistered_supplies_gstin_check;
ALTER TABLE public.ecommerce_operator_unregistered_supplies ADD CONSTRAINT ecommerce_operator_unregistered_supplies_gstin_check CHECK (gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
ALTER TABLE public.ecommerce_operator_supply_amendments DROP CONSTRAINT IF EXISTS ecommerce_operator_supply_amendments_gstin_check;
ALTER TABLE public.ecommerce_operator_supply_amendments ADD CONSTRAINT ecommerce_operator_supply_amendments_gstin_check CHECK (gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
ALTER TABLE public.ecommerce_operator_unregistered_supply_amendments DROP CONSTRAINT IF EXISTS ecommerce_operator_unregistered_supply_amendments_gstin_check;
ALTER TABLE public.ecommerce_operator_unregistered_supply_amendments ADD CONSTRAINT ecommerce_operator_unregistered_supply_amendments_gstin_check CHECK (gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$');
DELETE FROM public.chart_of_accounts c
 WHERE c.client_id IS NULL AND c.system_account_key IN ('gst_deducted_payable', 'gst_deducted_by_customers')
   AND NOT EXISTS (SELECT 1 FROM public.journal_lines l WHERE l.account_id = c.id)
   AND NOT EXISTS (SELECT 1 FROM public.chart_of_accounts k WHERE k.parent_id = c.id);

CREATE OR REPLACE FUNCTION public.assert_journal_lines_belong_to_the_client()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'public', 'pg_catalog'
AS $function$
DECLARE
    v_bad text;
    v_bad_cc text;
    v_wrong text;
BEGIN
    -- ONE anti-join over the whole statement. A line is bad when no account
    -- exists that is BOTH the named id and inside the entry's firm and client.
    SELECT string_agg(DISTINCT nl.account_id::text, ', ')
      INTO v_bad
      FROM new_lines nl
      JOIN public.journal_entries je ON je.id = nl.journal_entry_id
      LEFT JOIN public.chart_of_accounts coa
             ON coa.id = nl.account_id
            AND coa.firm_id = je.firm_id
            AND (coa.client_id = je.client_id OR coa.client_id IS NULL)
     WHERE coa.id IS NULL;

    IF v_bad IS NOT NULL THEN
        RAISE EXCEPTION
            'journal line account(s) % do not belong to this entry''s firm and client',
            v_bad
            USING ERRCODE = '42501';
    END IF;

    -- ACC-13, migration 418. THE SAME HOLE, ON THE SAME TABLE, FOR THE SAME
    -- REASON: `journal_lines.cost_centre_id` carries only a global FK to
    -- `cost_centres(id)`, so without this every cost centre in the database
    -- satisfies it and one firm's voucher can be tagged with another firm's
    -- department. It is here rather than in each posting function for 360's
    -- own reason: a rule enforced in twenty-six places is a rule with
    -- twenty-six chances to be forgotten.
    --
    -- A NULL cost centre PASSES, and must: it is the norm. A bank leg and a
    -- tax leg belong to no department, and a client who does not use the
    -- dimension has NULL on every line.
    --
    -- The client match is EXACT, with no `IS NULL` arm — unlike the account
    -- join above, which allows a firm-level account. A cost centre divides
    -- ONE CLIENT's own operations; a firm-level one would be a department of
    -- the practice, which is not what this dimension is for and which
    -- `cost_centres.client_id NOT NULL` forbids anyway.
    SELECT string_agg(DISTINCT nl.cost_centre_id::text, ', ')
      INTO v_bad_cc
      FROM new_lines nl
      JOIN public.journal_entries je ON je.id = nl.journal_entry_id
      LEFT JOIN public.cost_centres cc
             ON cc.id = nl.cost_centre_id
            AND cc.firm_id = je.firm_id
            AND cc.client_id = je.client_id
     WHERE nl.cost_centre_id IS NOT NULL
       AND cc.id IS NULL;

    IF v_bad_cc IS NOT NULL THEN
        RAISE EXCEPTION
            'journal line cost centre(s) % do not belong to this entry''s firm and client',
            v_bad_cc
            USING ERRCODE = '42501';
    END IF;
    -- 983: a line may name the customer or the supplier it moves and the document it settles, on a manual journal and its reversal only: every other entry
    -- has a document that names its party already. The names are this client's, the document is that party's own, and a line settles by crediting a customer
    -- or debiting a supplier (a reversal has the sides the other way round, which is what gives the settlement back).
    SELECT string_agg(DISTINCT CASE
             WHEN je.source_type IS DISTINCT FROM 'manual' THEN 'only a manual journal names a party on its lines'
             WHEN nl.customer_id IS NOT NULL AND c.id IS NULL THEN 'the customer is not one of this client''s'
             WHEN nl.vendor_id IS NOT NULL AND v.id IS NULL THEN 'the supplier is not one of this client''s'
             WHEN nl.settles_invoice_id IS NOT NULL AND i.id IS NULL THEN 'the invoice is not one of that customer''s'
             WHEN nl.settles_bill_id IS NOT NULL AND b.id IS NULL THEN 'the bill is not one of that supplier''s'
             WHEN je.reversal_of IS NULL AND nl.settles_invoice_id IS NOT NULL AND nl.credit_paise <= 0 THEN 'an invoice is settled by a credit'
             WHEN je.reversal_of IS NULL AND nl.settles_bill_id IS NOT NULL AND nl.debit_paise <= 0 THEN 'a bill is settled by a debit'
           END, '; ')
      INTO v_wrong
      FROM new_lines nl
      JOIN public.journal_entries je ON je.id = nl.journal_entry_id
      LEFT JOIN public.customers c ON c.id = nl.customer_id AND c.firm_id = je.firm_id AND c.client_id = je.client_id
      LEFT JOIN public.vendors   v ON v.id = nl.vendor_id   AND v.firm_id = je.firm_id AND v.client_id = je.client_id
      LEFT JOIN public.client_sales_invoices i ON i.id = nl.settles_invoice_id AND i.firm_id = je.firm_id AND i.client_id = je.client_id AND i.customer_id = nl.customer_id
      LEFT JOIN public.purchase_bills        b ON b.id = nl.settles_bill_id    AND b.firm_id = je.firm_id AND b.client_id = je.client_id AND b.vendor_id = nl.vendor_id
     WHERE nl.customer_id IS NOT NULL OR nl.vendor_id IS NOT NULL;

    IF v_wrong IS NOT NULL THEN
        RAISE EXCEPTION 'JOURNAL_PARTY: %', v_wrong USING ERRCODE = '42501';
    END IF;
    RETURN NULL;
END $function$;

CREATE OR REPLACE FUNCTION public.party_ledger_as_at(p_firm uuid, p_client uuid, p_account uuid, p_as_of date)
 RETURNS jsonb
 LANGUAGE plpgsql
 STABLE
 SET search_path TO 'public', 'pg_catalog'
AS $function$
DECLARE
  v_rows jsonb;
  v_att  bigint;
  v_un   bigint;
BEGIN
  WITH lines AS (
      SELECT je.source_type,
             je.source_id,
             je.id AS entry_id,
             jl.line_order,
             jl.customer_id AS named_customer,
             jl.vendor_id AS named_vendor,
             jl.debit_paise,
             jl.credit_paise
      FROM public.journal_lines jl
      JOIN public.journal_entries je ON je.id = jl.journal_entry_id
      WHERE je.firm_id    = p_firm
        AND je.client_id  = p_client
        AND jl.account_id = p_account
        AND je.is_posted
        AND je.deleted_at IS NULL
        AND je.entry_date <= p_as_of
  ),
  resolved AS (
      SELECT l.debit_paise,
             l.credit_paise,
             l.source_type,
             CASE l.source_type
                 WHEN 'sales_invoice'    THEN (SELECT customer_id FROM public.client_sales_invoices WHERE id = l.source_id)
                 WHEN 'credit_note'      THEN (SELECT customer_id FROM public.credit_notes          WHERE id = l.source_id)
                 WHEN 'sales_debit_note' THEN (SELECT customer_id FROM public.sales_debit_notes     WHERE id = l.source_id)
                 WHEN 'receipt'          THEN (SELECT customer_id FROM public.receipts              WHERE id = l.source_id)
                 -- A manual journal names its party on the line itself, or names nobody (migration 983).
                 WHEN 'manual'           THEN l.named_customer
                 -- A voucher of the old books can name several parties, so it is asked for the very line (migration 944).
                 WHEN 'carried_over_voucher' THEN (SELECT w.customer_id FROM public.carried_over_vouchers v
                                                     JOIN public.carried_over_voucher_parties w ON w.voucher_id = v.id
                                                    WHERE v.journal_entry_id = l.entry_id AND w.line_order = l.line_order)
             END AS customer_id,
             CASE l.source_type
                 WHEN 'purchase_bill'        THEN (SELECT vendor_id FROM public.purchase_bills        WHERE id = l.source_id)
                 WHEN 'debit_note'           THEN (SELECT vendor_id FROM public.debit_notes           WHERE id = l.source_id)
                 WHEN 'purchase_credit_note' THEN (SELECT vendor_id FROM public.purchase_credit_notes WHERE id = l.source_id)
                 WHEN 'purchase_payment'     THEN (SELECT vendor_id FROM public.purchase_payments     WHERE id = l.source_id)
                 WHEN 'manual'               THEN l.named_vendor
                 WHEN 'carried_over_voucher' THEN (SELECT w.vendor_id FROM public.carried_over_vouchers v
                                                     JOIN public.carried_over_voucher_parties w ON w.voucher_id = v.id
                                                    WHERE v.journal_entry_id = l.entry_id AND w.line_order = l.line_order)
             END AS vendor_id
      FROM lines l
  ),
  grouped AS (
      -- Customers.
      SELECT r.customer_id                          AS party_id,
             COALESCE(c.name, '(unnamed)')          AS party_name,
             'customer'::text                       AS party_kind,
             NULL::text                             AS unattributed_source,
             SUM(r.debit_paise)::bigint             AS debit_paise,
             SUM(r.credit_paise)::bigint            AS credit_paise
      FROM resolved r LEFT JOIN public.customers c ON c.id = r.customer_id
      WHERE r.customer_id IS NOT NULL
      GROUP BY r.customer_id, c.name

      UNION ALL
      -- Vendors.
      SELECT r.vendor_id, COALESCE(v.name, '(unnamed)'), 'vendor', NULL::text,
             SUM(r.debit_paise)::bigint, SUM(r.credit_paise)::bigint
      FROM resolved r LEFT JOIN public.vendors v ON v.id = r.vendor_id
      WHERE r.vendor_id IS NOT NULL
      GROUP BY r.vendor_id, v.name

      UNION ALL
      -- Everything the map could not attribute, grouped by the source it DID
      -- carry. Never dropped: these rows are what makes the parts sum to the
      -- account, and each source kind is its own row because the five reasons
      -- are not interchangeable.
      SELECT NULL::uuid, ''::text, NULL::text,
             COALESCE(r.source_type, ''),
             SUM(r.debit_paise)::bigint, SUM(r.credit_paise)::bigint
      FROM resolved r
      WHERE r.customer_id IS NULL AND r.vendor_id IS NULL
      GROUP BY COALESCE(r.source_type, '')
  )
  SELECT
      COALESCE(jsonb_agg(to_jsonb(g) ORDER BY
          (g.party_id IS NULL),                       -- parties first
          abs(g.debit_paise - g.credit_paise) DESC,   -- then by size
          g.party_name, g.unattributed_source), '[]'::jsonb),
      COALESCE(SUM(g.debit_paise - g.credit_paise) FILTER (WHERE g.party_id IS NOT NULL), 0),
      COALESCE(SUM(g.debit_paise - g.credit_paise) FILTER (WHERE g.party_id IS NULL), 0)
  INTO v_rows, v_att, v_un
  FROM grouped g;

  RETURN jsonb_build_object(
      'as_of',              to_char(p_as_of, 'YYYY-MM-DD'),
      'account_id',         p_account,
      'rows',               v_rows,
      'attributed_paise',   v_att,
      'unattributed_paise', v_un
  );
END;
$function$;

COMMIT;
