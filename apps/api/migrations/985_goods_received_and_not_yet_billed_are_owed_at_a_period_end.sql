-- 985_goods_received_and_not_yet_billed_are_owed_at_a_period_end.sql  (POST-B-210)
--
-- WHAT IS WRONG
--     Goods that arrived in March and are billed in April are owed for on 31 March, and nothing said so: a goods receipt posts nothing and the bill posts on its own
--     day, so the year's stock or cost and what is owed to suppliers are both short by the same amount and the balance sheet still balances. Section 128(1) of the
--     Companies Act keeps the books "on accrual basis", and AS 1 calls accrual a fundamental assumption: costs are recognised as they are incurred.
--     And nothing could have worked it out: no bill line has ever named the order line it bills, so every order said nothing was billed.
--
-- WHAT THIS DOES
--   1. A bill line names an order line of its own client's (a trigger; migration 589 did it for the sales side). The column has been there since migration 393.
--   2. goods_receipts_billed: which bill a delivery with no order was billed on. A delivery against an order is billed by the lines that name the order's.
--   3. goods_received_not_billed: what had arrived by a day and was not billed by it. One row for each order line still short, and one for each line of a delivery
--      nobody ordered and nobody has billed, as one document; so the answer is the size of what is owed for, not of everything ever received.
--   4. goods_accruals and goods_accrual_lines: each time a CA records the figure for a day, what it was made of, its entry and the entry that takes it back the next day.
--   5. Two ledgers: Goods Received, Bill Awaited (stock) and Goods Received Not Invoiced (owed). The second is marked as holding unbilled dues, which Schedule III
--      asks to be shown separately in the trade payables ageing.
--   6. An undone Tally import asks an accrual too before it takes an account away (accounts_named_elsewhere, 984's body with one line added).
--
-- The tables are the API's alone. No entry is posted and no figure moves until a CA records one.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE OR REPLACE FUNCTION public.assert_bill_line_names_its_clients_order_line()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public, pg_temp
AS $fn$
BEGIN
    IF NEW.purchase_order_line_id IS NULL THEN
        RETURN NEW;
    END IF;
    IF NOT EXISTS (
        SELECT 1
          FROM public.purchase_order_lines AS ol
          JOIN public.purchase_bills AS b ON b.id = NEW.bill_id
         WHERE ol.id = NEW.purchase_order_line_id
           AND ol.firm_id = b.firm_id
           AND ol.client_id = b.client_id
    ) THEN
        RAISE EXCEPTION 'A bill line can bill only an order line of the bill''s own client.'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$fn$;

REVOKE ALL ON FUNCTION public.assert_bill_line_names_its_clients_order_line() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS trg_bill_line_names_its_clients_order_line ON public.purchase_bill_lines;
CREATE TRIGGER trg_bill_line_names_its_clients_order_line
    BEFORE INSERT OR UPDATE OF purchase_order_line_id ON public.purchase_bill_lines
    FOR EACH ROW EXECUTE FUNCTION public.assert_bill_line_names_its_clients_order_line();

CREATE TABLE IF NOT EXISTS public.goods_receipts_billed (
  id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  receipt_id UUID NOT NULL UNIQUE REFERENCES public.goods_receipt_notes(id) ON DELETE CASCADE,
  firm_id    UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
  client_id  UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  bill_id    UUID NOT NULL REFERENCES public.purchase_bills(id) ON DELETE CASCADE,
  said_by    UUID REFERENCES public.users(id),
  said_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS goods_receipts_billed_bill_idx ON public.goods_receipts_billed (bill_id);

CREATE TABLE IF NOT EXISTS public.goods_accruals (
  id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id           UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
  client_id         UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  as_at             DATE NOT NULL,
  run_no            INTEGER NOT NULL CHECK (run_no > 0),
  total_paise       BIGINT NOT NULL CHECK (total_paise >= 0),
  journal_entry_id  UUID REFERENCES public.journal_entries(id) ON DELETE SET NULL,
  reversal_entry_id UUID REFERENCES public.journal_entries(id) ON DELETE SET NULL,
  finished          BOOLEAN NOT NULL DEFAULT false,
  made_by           UUID REFERENCES public.users(id),
  made_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (client_id, as_at, run_no)
);

CREATE TABLE IF NOT EXISTS public.goods_accrual_lines (
  id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id           UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
  client_id         UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  accrual_id        UUID NOT NULL REFERENCES public.goods_accruals(id) ON DELETE CASCADE,
  line_no           INTEGER NOT NULL,
  order_line_id     UUID REFERENCES public.purchase_order_lines(id) ON DELETE SET NULL,
  receipt_line_id   UUID REFERENCES public.goods_receipt_lines(id) ON DELETE SET NULL,
  document_no       TEXT,
  description       TEXT NOT NULL,
  quantity          NUMERIC(10,3) NOT NULL CHECK (quantity > 0),
  rate_paise        BIGINT NOT NULL CHECK (rate_paise >= 0),
  currency          TEXT NOT NULL DEFAULT 'INR',
  exchange_rate     NUMERIC,
  value_paise       BIGINT NOT NULL CHECK (value_paise >= 0),
  blocked_tax_paise BIGINT NOT NULL DEFAULT 0 CHECK (blocked_tax_paise >= 0),
  goes_to           TEXT NOT NULL CHECK (goes_to IN ('held', 'sold', 'cost')),
  account_id        UUID NOT NULL REFERENCES public.chart_of_accounts(id),
  UNIQUE (accrual_id, line_no)
);

COMMENT ON TABLE public.goods_receipts_billed IS 'Migration 985 (POST-B-210): the bill a delivery nobody ordered was billed on. A delivery against an order needs none: its bill''s lines name the order''s.';
COMMENT ON TABLE public.goods_accruals IS 'Migration 985: goods received and not billed, recorded as owed on a day and taken back the next. The latest run of a day is what stands; each entry posts the change from the run before.';
COMMENT ON COLUMN public.goods_accrual_lines.rate_paise IS 'The rate before GST for one unit, in the hundredths of `currency`.';
COMMENT ON COLUMN public.goods_accrual_lines.goes_to IS 'held: stock still here. sold: stock already sold, so a cost of the period. cost: not stock.';

ALTER TABLE public.goods_receipts_billed ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "goods_receipts_billed_firm_isolation" ON public.goods_receipts_billed;
CREATE POLICY "goods_receipts_billed_firm_isolation" ON public.goods_receipts_billed
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "goods_receipts_billed_assignment_scope" ON public.goods_receipts_billed;
CREATE POLICY "goods_receipts_billed_assignment_scope" ON public.goods_receipts_billed
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "goods_receipts_billed_internal_partner_only" ON public.goods_receipts_billed;
CREATE POLICY "goods_receipts_billed_internal_partner_only" ON public.goods_receipts_billed
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "goods_receipts_billed_ro_insert" ON public.goods_receipts_billed;
CREATE POLICY "goods_receipts_billed_ro_insert" ON public.goods_receipts_billed
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "goods_receipts_billed_ro_update" ON public.goods_receipts_billed;
CREATE POLICY "goods_receipts_billed_ro_update" ON public.goods_receipts_billed
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "goods_receipts_billed_ro_delete" ON public.goods_receipts_billed;
CREATE POLICY "goods_receipts_billed_ro_delete" ON public.goods_receipts_billed
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.goods_receipts_billed FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.goods_receipts_billed TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.goods_receipts_billed');
    PERFORM public.guard_member_firm('public.goods_receipts_billed');
END $$;


ALTER TABLE public.goods_accruals ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "goods_accruals_firm_isolation" ON public.goods_accruals;
CREATE POLICY "goods_accruals_firm_isolation" ON public.goods_accruals
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "goods_accruals_assignment_scope" ON public.goods_accruals;
CREATE POLICY "goods_accruals_assignment_scope" ON public.goods_accruals
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "goods_accruals_internal_partner_only" ON public.goods_accruals;
CREATE POLICY "goods_accruals_internal_partner_only" ON public.goods_accruals
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "goods_accruals_ro_insert" ON public.goods_accruals;
CREATE POLICY "goods_accruals_ro_insert" ON public.goods_accruals
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "goods_accruals_ro_update" ON public.goods_accruals;
CREATE POLICY "goods_accruals_ro_update" ON public.goods_accruals
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "goods_accruals_ro_delete" ON public.goods_accruals;
CREATE POLICY "goods_accruals_ro_delete" ON public.goods_accruals
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.goods_accruals FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.goods_accruals TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.goods_accruals');
    PERFORM public.guard_member_firm('public.goods_accruals');
END $$;


ALTER TABLE public.goods_accrual_lines ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "goods_accrual_lines_firm_isolation" ON public.goods_accrual_lines;
CREATE POLICY "goods_accrual_lines_firm_isolation" ON public.goods_accrual_lines
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "goods_accrual_lines_assignment_scope" ON public.goods_accrual_lines;
CREATE POLICY "goods_accrual_lines_assignment_scope" ON public.goods_accrual_lines
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "goods_accrual_lines_internal_partner_only" ON public.goods_accrual_lines;
CREATE POLICY "goods_accrual_lines_internal_partner_only" ON public.goods_accrual_lines
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "goods_accrual_lines_ro_insert" ON public.goods_accrual_lines;
CREATE POLICY "goods_accrual_lines_ro_insert" ON public.goods_accrual_lines
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "goods_accrual_lines_ro_update" ON public.goods_accrual_lines;
CREATE POLICY "goods_accrual_lines_ro_update" ON public.goods_accrual_lines
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "goods_accrual_lines_ro_delete" ON public.goods_accrual_lines;
CREATE POLICY "goods_accrual_lines_ro_delete" ON public.goods_accrual_lines
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.goods_accrual_lines FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.goods_accrual_lines TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.goods_accrual_lines');
    PERFORM public.guard_member_firm('public.goods_accrual_lines');
END $$;


DO $$
BEGIN
    PERFORM public.guard_ledger_account('public.goods_accrual_lines', 'account_id');
END $$;

-- What had arrived by a day and was not billed by it. A receipt that is cancelled delivered nothing; what was rejected on arrival was not kept. A bill counts once it
-- is in the books on or before the day. More billed than received is not this: those goods are still to come.
CREATE OR REPLACE FUNCTION public.goods_received_not_billed(p_firm_id uuid, p_client_id uuid, p_as_at date)
RETURNS jsonb
LANGUAGE sql
STABLE
SET search_path = public, pg_temp
AS $$
  WITH kept AS (
    SELECT gl.order_line_id, sum(gl.quantity - gl.rejected_qty) AS qty, max(g.received_on) AS last_on
      FROM public.goods_receipt_lines gl JOIN public.goods_receipt_notes g ON g.id = gl.receipt_id
     WHERE g.firm_id = p_firm_id AND g.client_id = p_client_id AND g.status <> 'cancelled' AND g.received_on <= p_as_at AND gl.order_line_id IS NOT NULL
     GROUP BY gl.order_line_id
  ), billed AS (
    SELECT bl.purchase_order_line_id AS order_line_id, sum(bl.quantity) AS qty
      FROM kept k JOIN public.purchase_bill_lines bl ON bl.purchase_order_line_id = k.order_line_id
      JOIN public.purchase_bills b ON b.id = bl.bill_id
     WHERE b.firm_id = p_firm_id AND b.client_id = p_client_id AND b.deleted_at IS NULL AND b.status NOT IN ('draft', 'cancelled') AND b.bill_date <= p_as_at
     GROUP BY bl.purchase_order_line_id
  ), found AS (
  SELECT ol.id AS order_line_id, NULL::uuid AS receipt_line_id, NULL::uuid AS receipt_id, o.document_no, o.vendor_id, COALESCE(v.name, o.vendor_name) AS vendor_name,
         COALESCE(v.tds_applicable, false) OR ol.tds_applicable AS tds_applicable, ol.description, ol.unit, ol.is_service, ol.service_catalogue_id,
         ol.expense_account_id, ol.itc_eligible, o.currency, o.is_inter_state, ol.rate_paise, ol.gst_rate_percent::text AS gst_rate_percent, ol.cess_rate_bps,
         ol.cess_specific_paise_per_unit, k.qty::text AS received, COALESCE(b.qty, 0)::text AS billed, (k.qty - COALESCE(b.qty, 0))::text AS unbilled, k.last_on AS last_received_on
    FROM kept k JOIN public.purchase_order_lines ol ON ol.id = k.order_line_id
    JOIN public.purchase_orders o ON o.id = ol.order_id
    LEFT JOIN billed b ON b.order_line_id = k.order_line_id
    LEFT JOIN public.vendors v ON v.id = o.vendor_id
   WHERE k.qty > COALESCE(b.qty, 0)
  UNION ALL
  SELECT NULL::uuid, gl.id, g.id, g.document_no, g.vendor_id, COALESCE(v.name, g.vendor_name), COALESCE(v.tds_applicable, false),
         gl.description, gl.unit, false, gl.service_catalogue_id, NULL::uuid, true, 'INR', false, NULL::bigint, NULL::text, NULL::integer, NULL::bigint,
         (gl.quantity - gl.rejected_qty)::text, '0', (gl.quantity - gl.rejected_qty)::text, g.received_on
    FROM public.goods_receipt_lines gl JOIN public.goods_receipt_notes g ON g.id = gl.receipt_id
    LEFT JOIN public.vendors v ON v.id = g.vendor_id
   WHERE g.firm_id = p_firm_id AND g.client_id = p_client_id AND g.status <> 'cancelled' AND g.received_on <= p_as_at AND gl.order_line_id IS NULL
     AND gl.quantity > gl.rejected_qty
     AND NOT EXISTS (SELECT 1 FROM public.goods_receipts_billed s JOIN public.purchase_bills b ON b.id = s.bill_id
                      WHERE s.receipt_id = g.id AND b.deleted_at IS NULL AND b.status NOT IN ('draft', 'cancelled') AND b.bill_date <= p_as_at)
  )
  SELECT COALESCE(jsonb_agg(to_jsonb(f) ORDER BY f.vendor_name, f.document_no, f.description, f.order_line_id, f.receipt_line_id), '[]'::jsonb) FROM found f;
$$;

REVOKE ALL ON FUNCTION public.goods_received_not_billed(uuid, uuid, date) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.goods_received_not_billed(uuid, uuid, date) TO service_role;

INSERT INTO public.chart_of_accounts
  (firm_id, client_id, account_code, account_name, account_type, account_subtype, is_active, system_account_key, unbilled_dues_side)
SELECT DISTINCT c.firm_id, NULL::uuid,
       CASE WHEN EXISTS (SELECT 1 FROM public.chart_of_accounts x WHERE x.firm_id = c.firm_id AND x.account_code = l.code) THEN l.code || '-GRNI' ELSE l.code END,
       l.name, l.type, l.subtype, TRUE, l.key, l.side
  FROM public.chart_of_accounts c
 CROSS JOIN (VALUES ('1203', 'Goods Received, Bill Awaited', 'Asset', 'Inventory', 'goods_bill_awaited', '%Goods Received, Bill Awaited%', NULL),
                    ('2015', 'Goods Received Not Invoiced', 'Liability', 'Payable', 'goods_not_invoiced', '%Goods Received Not Invoiced%', 'payable')) AS l(code, name, type, subtype, key, pattern, side)
 WHERE c.client_id IS NULL
   AND NOT EXISTS (SELECT 1 FROM public.chart_of_accounts r
                    WHERE r.firm_id = c.firm_id AND r.client_id IS NULL
                      AND (r.system_account_key = l.key OR r.account_name ILIKE l.pattern))
ON CONFLICT DO NOTHING;

CREATE OR REPLACE FUNCTION public.accounts_named_elsewhere(p_firm_id uuid, p_account_ids uuid[])
RETURNS TABLE (account_id uuid, named_by text)
LANGUAGE sql
STABLE
SET search_path = public, pg_temp
AS $$
  WITH a AS (
    SELECT c.id FROM public.chart_of_accounts c WHERE c.firm_id = p_firm_id AND c.id = ANY (p_account_ids)
  ), said (account_id, named_by) AS (
    SELECT a.id, 'entries' FROM a WHERE EXISTS (
      SELECT 1 FROM public.journal_lines l JOIN public.journal_entries je ON je.id = l.journal_entry_id
       WHERE l.account_id = a.id AND je.deleted_at IS NULL AND COALESCE(je.source_type, '') <> 'TrialBalance')
    UNION ALL SELECT a.id, 'opening_entries' FROM a WHERE EXISTS (
      SELECT 1 FROM public.journal_lines l JOIN public.journal_entries je ON je.id = l.journal_entry_id
       WHERE l.account_id = a.id AND (je.deleted_at IS NOT NULL OR COALESCE(je.source_type, '') = 'TrialBalance'))
    UNION ALL SELECT a.id, 'bank_account' FROM a JOIN public.bank_accounts x ON x.coa_account_id = a.id
    UNION ALL SELECT a.id, 'bank_lines' FROM a JOIN public.bank_transactions x ON a.id IN (x.account_id, x.draft_account_id)
    UNION ALL SELECT a.id, 'bank_lines' FROM a JOIN public.bank_transaction_splits x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'bank_rule' FROM a JOIN public.bank_matching_rules x ON x.suggested_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.purchase_bill_lines x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.purchase_order_lines x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.purchase_bill_landed_costs x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.bills_of_entry x ON a.id IN (x.duty_expense_account_id, x.payment_account_id, x.tax_waiting_account_id, x.duty_paid_from_account_id, x.duty_interest_account_id)
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.customs_duty_refunds x ON a.id IN (x.received_in_account_id, x.credit_account_id, x.interest_account_id)
    UNION ALL SELECT a.id, 'sales' FROM a JOIN public.client_sales_invoice_lines x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'sales' FROM a JOIN public.credit_note_lines x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'sales' FROM a JOIN public.sales_debit_note_lines x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'stock_item' FROM a JOIN public.service_catalogue x ON x.income_account_id = a.id
    UNION ALL SELECT a.id, 'fixed_asset' FROM a JOIN public.fixed_assets x ON x.accumulated_account_id = a.id
    UNION ALL SELECT a.id, 'schedule' FROM a JOIN public.recurring_journal_template_lines x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'schedule' FROM a JOIN public.recurring_purchase_bill_template_lines x ON x.expense_account_id = a.id
    UNION ALL SELECT a.id, 'production' FROM a JOIN public.manufacturing_ledgers x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'production' FROM a JOIN public.production_voucher_costs x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'year_end' FROM a JOIN public.year_end_adjustments x ON a.id IN (x.debit_account_id, x.credit_account_id)
    UNION ALL SELECT a.id, 'year_end' FROM a JOIN public.account_group_mappings x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'budget' FROM a JOIN public.account_budgets x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'purchases' FROM a JOIN public.goods_accrual_lines x ON x.account_id = a.id
    UNION ALL SELECT a.id, 'loan' FROM a JOIN public.loan_schedules x ON a.id IN (x.principal_account_id, x.interest_account_id)
    UNION ALL SELECT a.id, 'account_under_it' FROM a JOIN public.chart_of_accounts x ON x.parent_id = a.id
  )
  SELECT DISTINCT said.account_id, said.named_by FROM said;
$$;

REVOKE ALL ON FUNCTION public.accounts_named_elsewhere(uuid, uuid[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.accounts_named_elsewhere(uuid, uuid[]) TO service_role;

COMMIT;
