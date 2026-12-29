-- 989_a_clients_own_invoices_carry_the_clients_own_look.sql
--
-- WHAT IS WRONG
--     A client's sales invoice, and the mail that carries it, could say nothing of the client's own: no logo, no bank account to pay into, no UPI ID, no footer. The settings
--     of that kind (migration 126) are the PRACTICE's, and printing them there would ask the client's customer to pay the accountant.
--
-- WHAT THIS DOES
--   `client_invoice_looks`: one row a client. The bank account is one of the client's own accounts, chosen and not typed, so the number printed is the number whose statement
--   is reconciled. The logo is a file in the client's own private folder.
--
-- Written and read by the API alone, after it has asked who is calling. Nothing else changes.

BEGIN;

CREATE TABLE IF NOT EXISTS public.client_invoice_looks (
  id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id         UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id       UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  logo_path       TEXT,
  tagline         TEXT,
  accent_colour   TEXT,
  -- Whom the customer pays. Read under this client's own id, so an account of another client prints nothing.
  bank_account_id UUID        REFERENCES public.bank_accounts(id) ON DELETE SET NULL,
  upi_id          TEXT,
  footer_text     TEXT,
  mail_opening    TEXT,
  updated_by      UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT client_invoice_looks_one_a_client UNIQUE (client_id),
  CONSTRAINT client_invoice_looks_colour CHECK (accent_colour IS NULL OR accent_colour ~ '^#[0-9A-Fa-f]{6}$'),
  CONSTRAINT client_invoice_looks_lengths CHECK (length(coalesce(tagline, '')) <= 120 AND length(coalesce(footer_text, '')) <= 400
                                                 AND length(coalesce(mail_opening, '')) <= 2000 AND length(coalesce(upi_id, '')) <= 100)
);
CREATE INDEX IF NOT EXISTS idx_client_invoice_looks_firm ON public.client_invoice_looks (firm_id);
CREATE INDEX IF NOT EXISTS idx_client_invoice_looks_account ON public.client_invoice_looks (bank_account_id) WHERE bank_account_id IS NOT NULL;

ALTER TABLE public.client_invoice_looks ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "client_invoice_looks_firm_isolation" ON public.client_invoice_looks;
CREATE POLICY "client_invoice_looks_firm_isolation" ON public.client_invoice_looks
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "client_invoice_looks_assignment_scope" ON public.client_invoice_looks;
CREATE POLICY "client_invoice_looks_assignment_scope" ON public.client_invoice_looks
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "client_invoice_looks_internal_partner_only" ON public.client_invoice_looks;
CREATE POLICY "client_invoice_looks_internal_partner_only" ON public.client_invoice_looks
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "client_invoice_looks_ro_insert" ON public.client_invoice_looks;
CREATE POLICY "client_invoice_looks_ro_insert" ON public.client_invoice_looks
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_invoice_looks_ro_update" ON public.client_invoice_looks;
CREATE POLICY "client_invoice_looks_ro_update" ON public.client_invoice_looks
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_invoice_looks_ro_delete" ON public.client_invoice_looks;
CREATE POLICY "client_invoice_looks_ro_delete" ON public.client_invoice_looks
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.client_invoice_looks FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.client_invoice_looks TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.client_invoice_looks');
    PERFORM public.guard_member_firm('public.client_invoice_looks');
END $$;

COMMIT;
