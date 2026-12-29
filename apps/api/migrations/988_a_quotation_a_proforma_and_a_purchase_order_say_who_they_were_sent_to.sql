-- 988_a_quotation_a_proforma_and_a_purchase_order_say_who_they_were_sent_to.sql
--
-- WHAT IS WRONG
--     A quotation, a proforma invoice and a purchase order could be recorded and could be neither printed nor sent, so a client typed them again elsewhere. An invoice's
--     sends are rows of `invoice_deliveries`, whose key is to an invoice, so none of the three had anywhere to say when it went and to which address.
--
-- WHAT THIS DOES
--   `trade_document_deliveries`: one row a click on Send, naming the one document it carried with its number and total that day, the address, who clicked,
--   and what the mail service answered. A permanent
--   bounce marks it as it marks an invoice's.
--
-- Written and read by the API alone, after it has asked who is calling. Nothing else changes.

BEGIN;

CREATE TABLE IF NOT EXISTS public.trade_document_deliveries (
  id                  UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id             UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id           UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  -- The document it carried: a quotation or proforma invoice, or a purchase order.
  quotation_id        UUID        REFERENCES public.sales_quotations(id) ON DELETE CASCADE,
  purchase_order_id   UUID        REFERENCES public.purchase_orders(id)  ON DELETE CASCADE,
  -- What it said that day. All three can be amended afterwards, and the row is the record of what went.
  document_no         TEXT        NOT NULL,
  total_paise         BIGINT      NOT NULL,
  sent_to             TEXT        NOT NULL,
  sent_by             UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  status              TEXT        NOT NULL DEFAULT 'sending',
  provider_message_id TEXT,
  error_message       TEXT,
  sent_at             TIMESTAMPTZ,
  created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT trade_document_deliveries_one_document CHECK ((quotation_id IS NULL) <> (purchase_order_id IS NULL)),
  CONSTRAINT trade_document_deliveries_status CHECK (status IN ('sending', 'sent', 'failed', 'bounced')),
  CONSTRAINT trade_document_deliveries_sent CHECK (status NOT IN ('sent', 'bounced') OR sent_at IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS idx_trade_document_deliveries_quotation ON public.trade_document_deliveries (quotation_id, created_at DESC) WHERE quotation_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_trade_document_deliveries_order ON public.trade_document_deliveries (purchase_order_id, created_at DESC) WHERE purchase_order_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_trade_document_deliveries_client ON public.trade_document_deliveries (firm_id, client_id);
CREATE INDEX IF NOT EXISTS idx_trade_document_deliveries_message ON public.trade_document_deliveries (provider_message_id) WHERE provider_message_id IS NOT NULL;

ALTER TABLE public.trade_document_deliveries ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "trade_document_deliveries_firm_isolation" ON public.trade_document_deliveries;
CREATE POLICY "trade_document_deliveries_firm_isolation" ON public.trade_document_deliveries
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "trade_document_deliveries_assignment_scope" ON public.trade_document_deliveries;
CREATE POLICY "trade_document_deliveries_assignment_scope" ON public.trade_document_deliveries
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "trade_document_deliveries_internal_partner_only" ON public.trade_document_deliveries;
CREATE POLICY "trade_document_deliveries_internal_partner_only" ON public.trade_document_deliveries
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "trade_document_deliveries_ro_insert" ON public.trade_document_deliveries;
CREATE POLICY "trade_document_deliveries_ro_insert" ON public.trade_document_deliveries
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "trade_document_deliveries_ro_update" ON public.trade_document_deliveries;
CREATE POLICY "trade_document_deliveries_ro_update" ON public.trade_document_deliveries
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "trade_document_deliveries_ro_delete" ON public.trade_document_deliveries;
CREATE POLICY "trade_document_deliveries_ro_delete" ON public.trade_document_deliveries
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.trade_document_deliveries FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.trade_document_deliveries TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.trade_document_deliveries');
    PERFORM public.guard_member_firm('public.trade_document_deliveries');
END $$;

COMMIT;
