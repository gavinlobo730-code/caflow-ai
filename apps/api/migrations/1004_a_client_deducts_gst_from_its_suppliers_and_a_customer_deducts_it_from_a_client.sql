-- Migration 1004: a client deducts GST from its suppliers and files Form GSTR-7, and a customer deducts it from a client (ledger POST-B-102).
--
-- WHAT WAS MISSING
--     CGST Act s.51 makes a Government body, and since 10 October 2024 every registered buyer of metal scrap (Notification 25/2024-Central Tax), deduct 2 per cent. of what it pays a
--     supplier and file Form GSTR-7 by the 10th. A client's registration to deduct could be recorded and nothing more. And neither it nor an e-commerce operator's could be recorded
--     with its real number: both are shaped differently from an ordinary GSTIN (Rule 10(1); GSTN's GSTR-8 utility) and every check asked for a Z in the fourteenth place.
--
-- WHAT THIS DOES
--   1. The number of a registration to deduct or to collect is checked by its own shape, on the registration, on the client's main number, and on the operator's own statements.
--   2. client_gst_registrations.deducts_on: which of the two a deductor is, because it decides what it deducts from. NULL is nobody having said.
--   3. gst_tds_deductions: what was deducted from a supplier, by bill or by a document typed in, with its journal. A row of a filed month is corrected by one that says the whole of it
--      again in a later month, and names it. record_gst_tds_deduction and take_back_gst_tds_deduction write them, each in one transaction.
--   4. gst_tds_not_due: a bill a person said needs no deduction, and why. The contract's value is in no bill, so nobody's answer is assumed.
--   5. gst_tds_returns: the month's Form GSTR-7 as recorded filed. A trigger refuses a deduction added to such a month or taken out of it.
--   6. gst_tds_credits: what a customer deducted from this client (s.51), or an operator collected (s.52), and the day it was accepted on the portal.
--   7. bills_a_gst_deductor_may_deduct_from: the bills nobody has deducted from or answered for, picked in the database because a client's bills are many and these are few.
--   8. Two ledgers for every firm that has a chart, and the two functions that say whom a journal line is for, restated from migration 983 so that such an entry names its party.
-- Every table is the API's alone. No figure of any existing document or entry moves.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

-- The only constraints these widen: every ordinary number is judged as before.
ALTER TABLE public.client_gst_registrations DROP CONSTRAINT IF EXISTS client_gst_registrations_gstin_check;
ALTER TABLE public.client_gst_registrations ADD CONSTRAINT client_gst_registrations_gstin_check CHECK (
  CASE registration_type WHEN 'tcs_collector' THEN gstin ~ '^[0-9]{2}[A-Z]{4}[0-9A-Z][0-9]{4}[A-Z][1-9A-Z]C[0-9A-Z]$' WHEN 'tds_deductor' THEN gstin ~ '^[0-9]{2}([A-Z]{5}[0-9]{4}[A-Z]|[A-Z]{4}[0-9]{5}[A-Z])[0-9A-Z]{2}[0-9A-Z]$' ELSE gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$' END);
ALTER TABLE public.clients DROP CONSTRAINT IF EXISTS clients_gstin_check;
ALTER TABLE public.clients ADD CONSTRAINT clients_gstin_check CHECK (
  CASE gst_registration_type WHEN 'tcs_collector' THEN gstin ~ '^[0-9]{2}[A-Z]{4}[0-9A-Z][0-9]{4}[A-Z][1-9A-Z]C[0-9A-Z]$' WHEN 'tds_deductor' THEN gstin ~ '^[0-9]{2}([A-Z]{5}[0-9]{4}[A-Z]|[A-Z]{4}[0-9]{5}[A-Z])[0-9A-Z]{2}[0-9A-Z]$' ELSE gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$' END);
ALTER TABLE public.ecommerce_operator_supplies DROP CONSTRAINT IF EXISTS ecommerce_operator_supplies_gstin_check;
ALTER TABLE public.ecommerce_operator_supplies ADD CONSTRAINT ecommerce_operator_supplies_gstin_check CHECK (gstin ~ '^[0-9]{2}[A-Z]{4}[0-9A-Z][0-9]{4}[A-Z][1-9A-Z]C[0-9A-Z]$');
ALTER TABLE public.ecommerce_operator_unregistered_supplies DROP CONSTRAINT IF EXISTS ecommerce_operator_unregistered_supplies_gstin_check;
ALTER TABLE public.ecommerce_operator_unregistered_supplies ADD CONSTRAINT ecommerce_operator_unregistered_supplies_gstin_check CHECK (gstin ~ '^[0-9]{2}[A-Z]{4}[0-9A-Z][0-9]{4}[A-Z][1-9A-Z]C[0-9A-Z]$');
ALTER TABLE public.ecommerce_operator_supply_amendments DROP CONSTRAINT IF EXISTS ecommerce_operator_supply_amendments_gstin_check;
ALTER TABLE public.ecommerce_operator_supply_amendments ADD CONSTRAINT ecommerce_operator_supply_amendments_gstin_check CHECK (gstin ~ '^[0-9]{2}[A-Z]{4}[0-9A-Z][0-9]{4}[A-Z][1-9A-Z]C[0-9A-Z]$');
ALTER TABLE public.ecommerce_operator_unregistered_supply_amendments DROP CONSTRAINT IF EXISTS ecommerce_operator_unregistered_supply_amendments_gstin_check;
ALTER TABLE public.ecommerce_operator_unregistered_supply_amendments ADD CONSTRAINT ecommerce_operator_unregistered_supply_amendments_gstin_check CHECK (gstin ~ '^[0-9]{2}[A-Z]{4}[0-9A-Z][0-9]{4}[A-Z][1-9A-Z]C[0-9A-Z]$');

ALTER TABLE public.client_gst_registrations ADD COLUMN IF NOT EXISTS deducts_on TEXT;
ALTER TABLE public.client_gst_registrations DROP CONSTRAINT IF EXISTS client_gst_registrations_deducts_on_check;
ALTER TABLE public.client_gst_registrations ADD CONSTRAINT client_gst_registrations_deducts_on_check CHECK (
  deducts_on IS NULL OR (registration_type = 'tds_deductor' AND deducts_on IN ('every_supply', 'metal_scrap')));
COMMENT ON COLUMN public.client_gst_registrations.deducts_on IS 'Migration 1004: for a registration to deduct tax (CGST Act s.51), what it deducts from. NULL: nobody has said.';

CREATE TABLE IF NOT EXISTS public.gst_tds_deductions (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id          UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id        UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    deductor_gstin   TEXT NOT NULL CHECK (deductor_gstin ~ '^[0-9]{2}([A-Z]{5}[0-9]{4}[A-Z]|[A-Z]{4}[0-9]{5}[A-Z])[0-9A-Z]{2}[0-9A-Z]$'),
    voucher_no       TEXT NOT NULL,
    vendor_id        UUID NOT NULL REFERENCES public.vendors(id),
    deductee_gstin   TEXT NOT NULL CHECK (deductee_gstin ~ '^[0-9A-Z]{15}$'),
    purchase_bill_id UUID REFERENCES public.purchase_bills(id),
    document_no      TEXT NOT NULL CHECK (btrim(document_no) <> ''),
    document_date    DATE NOT NULL,
    document_value_paise BIGINT NOT NULL CHECK (document_value_paise > 0),
    deducted_on      DATE NOT NULL,
    liable_paise     BIGINT NOT NULL CHECK (liable_paise >= 0),
    igst_paise       BIGINT NOT NULL DEFAULT 0 CHECK (igst_paise >= 0),
    cgst_paise       BIGINT NOT NULL DEFAULT 0 CHECK (cgst_paise >= 0),
    sgst_paise       BIGINT NOT NULL DEFAULT 0 CHECK (sgst_paise >= 0),
    is_amendment     BOOLEAN NOT NULL DEFAULT FALSE,
    replaced_by      UUID REFERENCES public.gst_tds_deductions(id),
    journal_entry_id UUID REFERENCES public.journal_entries(id),
    created_by       UUID REFERENCES public.users(id),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    cancelled_at     TIMESTAMPTZ,
    cancelled_by     UUID REFERENCES public.users(id),
    CONSTRAINT gst_tds_deductions_the_halves_are_equal CHECK (cgst_paise = sgst_paise),
    -- A row that amends an earlier one may bring it to nothing (GSTN's GSTR-7 manual, Table 4, Note 1).
    CONSTRAINT gst_tds_deductions_tax_is_within_the_amount CHECK (igst_paise + cgst_paise + sgst_paise BETWEEN CASE WHEN is_amendment THEN 0 ELSE 1 END AND liable_paise),
    UNIQUE (firm_id, client_id, voucher_no)
);
CREATE INDEX IF NOT EXISTS gst_tds_deductions_month_idx ON public.gst_tds_deductions (client_id, deductor_gstin, deducted_on);
CREATE INDEX IF NOT EXISTS gst_tds_deductions_bill_idx ON public.gst_tds_deductions (purchase_bill_id) WHERE purchase_bill_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS gst_tds_deductions_vendor_idx ON public.gst_tds_deductions (vendor_id);
CREATE INDEX IF NOT EXISTS gst_tds_deductions_entry_idx ON public.gst_tds_deductions (journal_entry_id) WHERE journal_entry_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS gst_tds_deductions_replaced_idx ON public.gst_tds_deductions (replaced_by) WHERE replaced_by IS NOT NULL;
COMMENT ON COLUMN public.gst_tds_deductions.is_amendment IS 'Migration 1004: this row says again the whole of a row of an earlier month''s return (Table 4 of Form GSTR-7).';
COMMENT ON COLUMN public.gst_tds_deductions.replaced_by IS 'Migration 1004: the amendment that says this one again. A row stands when it is neither cancelled nor replaced.';

CREATE TABLE IF NOT EXISTS public.gst_tds_not_due (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id          UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id        UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    purchase_bill_id UUID NOT NULL REFERENCES public.purchase_bills(id) ON DELETE CASCADE,
    bill_dated       DATE NOT NULL,
    reason           TEXT NOT NULL CHECK (reason IN ('contract_within_the_limit', 'between_public_bodies', 'both_public_sector_undertakings', 'not_metal_scrap', 'reverse_charge', 'other')),
    note             TEXT,
    said_by          UUID REFERENCES public.users(id),
    said_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT gst_tds_not_due_another_reason_is_written CHECK (reason <> 'other' OR btrim(COALESCE(note, '')) <> ''),
    UNIQUE (purchase_bill_id)
);
CREATE INDEX IF NOT EXISTS gst_tds_not_due_client_idx ON public.gst_tds_not_due (client_id, bill_dated);

CREATE TABLE IF NOT EXISTS public.gst_tds_returns (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id          UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id        UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    deductor_gstin   TEXT NOT NULL CHECK (deductor_gstin ~ '^[0-9]{2}([A-Z]{5}[0-9]{4}[A-Z]|[A-Z]{4}[0-9]{5}[A-Z])[0-9A-Z]{2}[0-9A-Z]$'),
    period           TEXT NOT NULL CHECK (period ~ '^(0[1-9]|1[0-2])[0-9]{4}$'),
    filed_on         DATE NOT NULL,
    arn              TEXT NOT NULL CHECK (btrim(arn) <> ''),
    recorded_by      UUID REFERENCES public.users(id),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (client_id, deductor_gstin, period)
);

CREATE TABLE IF NOT EXISTS public.gst_tds_credits (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id          UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id        UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    gstin            TEXT NOT NULL CHECK (gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
    voucher_no       TEXT NOT NULL,
    kind             TEXT NOT NULL CHECK (kind IN ('tds', 'tcs')),
    customer_id      UUID NOT NULL REFERENCES public.customers(id),
    sales_invoice_id UUID REFERENCES public.client_sales_invoices(id),
    taken_by_gstin   TEXT,
    taken_on         DATE NOT NULL,
    liable_paise     BIGINT NOT NULL CHECK (liable_paise >= 0),
    igst_paise       BIGINT NOT NULL DEFAULT 0 CHECK (igst_paise >= 0),
    cgst_paise       BIGINT NOT NULL DEFAULT 0 CHECK (cgst_paise >= 0),
    sgst_paise       BIGINT NOT NULL DEFAULT 0 CHECK (sgst_paise >= 0),
    accepted_on      DATE,
    journal_entry_id UUID REFERENCES public.journal_entries(id),
    created_by       UUID REFERENCES public.users(id),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    cancelled_at     TIMESTAMPTZ,
    cancelled_by     UUID REFERENCES public.users(id),
    CONSTRAINT gst_tds_credits_the_halves_are_equal CHECK (cgst_paise = sgst_paise),
    CONSTRAINT gst_tds_credits_tax_is_within_the_amount CHECK (igst_paise + cgst_paise + sgst_paise BETWEEN 1 AND liable_paise),
    CONSTRAINT gst_tds_credits_number_is_the_deductors CHECK (taken_by_gstin IS NULL OR CASE kind WHEN 'tcs' THEN taken_by_gstin ~ '^[0-9]{2}[A-Z]{4}[0-9A-Z][0-9]{4}[A-Z][1-9A-Z]C[0-9A-Z]$' ELSE taken_by_gstin ~ '^[0-9]{2}([A-Z]{5}[0-9]{4}[A-Z]|[A-Z]{4}[0-9]{5}[A-Z])[0-9A-Z]{2}[0-9A-Z]$' END),
    CONSTRAINT gst_tds_credits_accepted_after_it_was_taken CHECK (accepted_on IS NULL OR accepted_on >= taken_on),
    UNIQUE (firm_id, client_id, voucher_no)
);
CREATE INDEX IF NOT EXISTS gst_tds_credits_client_idx ON public.gst_tds_credits (client_id, gstin, taken_on);
CREATE INDEX IF NOT EXISTS gst_tds_credits_customer_idx ON public.gst_tds_credits (customer_id);
CREATE INDEX IF NOT EXISTS gst_tds_credits_invoice_idx ON public.gst_tds_credits (sales_invoice_id) WHERE sales_invoice_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS gst_tds_credits_entry_idx ON public.gst_tds_credits (journal_entry_id) WHERE journal_entry_id IS NOT NULL;

ALTER TABLE public.gst_tds_deductions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "gst_tds_deductions_firm_isolation" ON public.gst_tds_deductions;
CREATE POLICY "gst_tds_deductions_firm_isolation" ON public.gst_tds_deductions
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "gst_tds_deductions_assignment_scope" ON public.gst_tds_deductions;
CREATE POLICY "gst_tds_deductions_assignment_scope" ON public.gst_tds_deductions
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "gst_tds_deductions_internal_partner_only" ON public.gst_tds_deductions;
CREATE POLICY "gst_tds_deductions_internal_partner_only" ON public.gst_tds_deductions
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "gst_tds_deductions_ro_insert" ON public.gst_tds_deductions;
CREATE POLICY "gst_tds_deductions_ro_insert" ON public.gst_tds_deductions
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gst_tds_deductions_ro_update" ON public.gst_tds_deductions;
CREATE POLICY "gst_tds_deductions_ro_update" ON public.gst_tds_deductions
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gst_tds_deductions_ro_delete" ON public.gst_tds_deductions;
CREATE POLICY "gst_tds_deductions_ro_delete" ON public.gst_tds_deductions
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.gst_tds_deductions FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.gst_tds_deductions TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.gst_tds_deductions');
    PERFORM public.guard_member_firm('public.gst_tds_deductions');
END $$;

ALTER TABLE public.gst_tds_not_due ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "gst_tds_not_due_firm_isolation" ON public.gst_tds_not_due;
CREATE POLICY "gst_tds_not_due_firm_isolation" ON public.gst_tds_not_due
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "gst_tds_not_due_assignment_scope" ON public.gst_tds_not_due;
CREATE POLICY "gst_tds_not_due_assignment_scope" ON public.gst_tds_not_due
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "gst_tds_not_due_internal_partner_only" ON public.gst_tds_not_due;
CREATE POLICY "gst_tds_not_due_internal_partner_only" ON public.gst_tds_not_due
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "gst_tds_not_due_ro_insert" ON public.gst_tds_not_due;
CREATE POLICY "gst_tds_not_due_ro_insert" ON public.gst_tds_not_due
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gst_tds_not_due_ro_update" ON public.gst_tds_not_due;
CREATE POLICY "gst_tds_not_due_ro_update" ON public.gst_tds_not_due
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gst_tds_not_due_ro_delete" ON public.gst_tds_not_due;
CREATE POLICY "gst_tds_not_due_ro_delete" ON public.gst_tds_not_due
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.gst_tds_not_due FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.gst_tds_not_due TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.gst_tds_not_due');
    PERFORM public.guard_member_firm('public.gst_tds_not_due');
END $$;

ALTER TABLE public.gst_tds_returns ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "gst_tds_returns_firm_isolation" ON public.gst_tds_returns;
CREATE POLICY "gst_tds_returns_firm_isolation" ON public.gst_tds_returns
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "gst_tds_returns_assignment_scope" ON public.gst_tds_returns;
CREATE POLICY "gst_tds_returns_assignment_scope" ON public.gst_tds_returns
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "gst_tds_returns_internal_partner_only" ON public.gst_tds_returns;
CREATE POLICY "gst_tds_returns_internal_partner_only" ON public.gst_tds_returns
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "gst_tds_returns_ro_insert" ON public.gst_tds_returns;
CREATE POLICY "gst_tds_returns_ro_insert" ON public.gst_tds_returns
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gst_tds_returns_ro_update" ON public.gst_tds_returns;
CREATE POLICY "gst_tds_returns_ro_update" ON public.gst_tds_returns
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gst_tds_returns_ro_delete" ON public.gst_tds_returns;
CREATE POLICY "gst_tds_returns_ro_delete" ON public.gst_tds_returns
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.gst_tds_returns FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.gst_tds_returns TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.gst_tds_returns');
    PERFORM public.guard_member_firm('public.gst_tds_returns');
END $$;

ALTER TABLE public.gst_tds_credits ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "gst_tds_credits_firm_isolation" ON public.gst_tds_credits;
CREATE POLICY "gst_tds_credits_firm_isolation" ON public.gst_tds_credits
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "gst_tds_credits_assignment_scope" ON public.gst_tds_credits;
CREATE POLICY "gst_tds_credits_assignment_scope" ON public.gst_tds_credits
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "gst_tds_credits_internal_partner_only" ON public.gst_tds_credits;
CREATE POLICY "gst_tds_credits_internal_partner_only" ON public.gst_tds_credits
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "gst_tds_credits_ro_insert" ON public.gst_tds_credits;
CREATE POLICY "gst_tds_credits_ro_insert" ON public.gst_tds_credits
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gst_tds_credits_ro_update" ON public.gst_tds_credits;
CREATE POLICY "gst_tds_credits_ro_update" ON public.gst_tds_credits
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gst_tds_credits_ro_delete" ON public.gst_tds_credits;
CREATE POLICY "gst_tds_credits_ro_delete" ON public.gst_tds_credits
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.gst_tds_credits FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.gst_tds_credits TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.gst_tds_credits');
    PERFORM public.guard_member_firm('public.gst_tds_credits');
END $$;

-- A GSTIN one of these rows calls the client's is one of its registrations (the trigger function is migration 1003's).
DROP TRIGGER IF EXISTS gst_tds_deductions_name_their_registration ON public.gst_tds_deductions;
CREATE TRIGGER gst_tds_deductions_name_their_registration BEFORE INSERT ON public.gst_tds_deductions
    FOR EACH ROW EXECUTE FUNCTION public.a_row_names_its_clients_own_registrations('deductor_gstin');
DROP TRIGGER IF EXISTS gst_tds_returns_name_their_registration ON public.gst_tds_returns;
CREATE TRIGGER gst_tds_returns_name_their_registration BEFORE INSERT ON public.gst_tds_returns
    FOR EACH ROW EXECUTE FUNCTION public.a_row_names_its_clients_own_registrations('deductor_gstin');
DROP TRIGGER IF EXISTS gst_tds_credits_name_their_registration ON public.gst_tds_credits;
CREATE TRIGGER gst_tds_credits_name_their_registration BEFORE INSERT ON public.gst_tds_credits
    FOR EACH ROW EXECUTE FUNCTION public.a_row_names_its_clients_own_registrations('gstin');

DO $$
BEGIN
    PERFORM public.guard_journal_entry('public.gst_tds_deductions', 'journal_entry_id');
    PERFORM public.guard_journal_entry('public.gst_tds_credits', 'journal_entry_id');
END $$;

-- A month whose return is recorded as filed keeps what it said. Both sides take one lock for the registration, so a deduction and the filing of its month cannot pass each other.
CREATE OR REPLACE FUNCTION public.a_filed_gstr7_keeps_its_rows()
RETURNS trigger
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $fn$
DECLARE
    v_filed date;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('gstr7:' || NEW.client_id::text || NEW.deductor_gstin, 0));
    IF TG_TABLE_NAME = 'gst_tds_returns' THEN RETURN NEW; END IF;
    IF TG_OP = 'UPDATE' AND (NEW.deducted_on, NEW.liable_paise, NEW.igst_paise, NEW.cgst_paise, NEW.sgst_paise, NEW.document_no, NEW.document_date, NEW.document_value_paise,
                             NEW.deductee_gstin, NEW.cancelled_at)
                        IS NOT DISTINCT FROM (OLD.deducted_on, OLD.liable_paise, OLD.igst_paise, OLD.cgst_paise, OLD.sgst_paise, OLD.document_no, OLD.document_date,
                             OLD.document_value_paise, OLD.deductee_gstin, OLD.cancelled_at) THEN
        RETURN NEW;
    END IF;
    SELECT r.filed_on INTO v_filed FROM public.gst_tds_returns r
     WHERE r.client_id = NEW.client_id AND r.deductor_gstin = NEW.deductor_gstin
       AND r.period IN (to_char(NEW.deducted_on, 'MMYYYY'), CASE WHEN TG_OP = 'UPDATE' THEN to_char(OLD.deducted_on, 'MMYYYY') END) LIMIT 1;
    IF v_filed IS NOT NULL THEN
        RAISE EXCEPTION 'The GSTR-7 of this month is recorded as filed on %. Correct it in a later month.', to_char(v_filed, 'FMDD FMMonth YYYY') USING ERRCODE = '55000';
    END IF;
    RETURN NEW;
END
$fn$;
REVOKE ALL ON FUNCTION public.a_filed_gstr7_keeps_its_rows() FROM PUBLIC, anon, authenticated;
DROP TRIGGER IF EXISTS gst_tds_deductions_filed_month ON public.gst_tds_deductions;
CREATE TRIGGER gst_tds_deductions_filed_month BEFORE INSERT OR UPDATE ON public.gst_tds_deductions FOR EACH ROW EXECUTE FUNCTION public.a_filed_gstr7_keeps_its_rows();
DROP TRIGGER IF EXISTS gst_tds_returns_one_at_a_time ON public.gst_tds_returns;
CREATE TRIGGER gst_tds_returns_one_at_a_time BEFORE INSERT OR UPDATE ON public.gst_tds_returns FOR EACH ROW EXECUTE FUNCTION public.a_filed_gstr7_keeps_its_rows();

-- p_row: the deduction's own columns; the firm and the client are the caller's, whatever the row says. p_replaces: every deduction of the row it says again, all of one filed month.
CREATE OR REPLACE FUNCTION public.record_gst_tds_deduction(p_firm_id uuid, p_client_id uuid, p_row jsonb, p_replaces uuid[] DEFAULT '{}')
RETURNS jsonb
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $fn$
DECLARE
    d       public.gst_tds_deductions := jsonb_populate_record(NULL::public.gst_tds_deductions, p_row);
    lead_   text;
    claimed int;
BEGIN
    d.firm_id := p_firm_id;
    d.client_id := p_client_id;
    IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = d.client_id AND c.firm_id = d.firm_id) THEN
        RAISE EXCEPTION 'Client not found' USING ERRCODE = 'P0002';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('gstr7:' || d.client_id::text || d.deductor_gstin, 0));
    IF d.purchase_bill_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM public.purchase_bills b WHERE b.id = d.purchase_bill_id AND b.firm_id = d.firm_id AND b.client_id = d.client_id
                                                         AND b.vendor_id = d.vendor_id AND b.deleted_at IS NULL) THEN
        RAISE EXCEPTION 'Purchase bill not found' USING ERRCODE = 'P0002';
    END IF;
    lead_ := 'GTD/' || to_char(d.deducted_on - INTERVAL '3 months', 'YY') || '-' || to_char(d.deducted_on + INTERVAL '9 months', 'YY') || '/';
    SELECT lead_ || lpad((COALESCE(max(substr(o.voucher_no, length(lead_) + 1)::int), 0) + 1)::text, 4, '0') INTO d.voucher_no
      FROM public.gst_tds_deductions o
     WHERE o.firm_id = d.firm_id AND o.client_id = d.client_id AND left(o.voucher_no, length(lead_)) = lead_ AND substr(o.voucher_no, length(lead_) + 1) ~ '^[0-9]+$';
    INSERT INTO public.gst_tds_deductions
        (firm_id, client_id, deductor_gstin, voucher_no, vendor_id, deductee_gstin, purchase_bill_id, document_no, document_date, document_value_paise, deducted_on,
         liable_paise, igst_paise, cgst_paise, sgst_paise, is_amendment, created_by)
    VALUES (d.firm_id, d.client_id, d.deductor_gstin, d.voucher_no, d.vendor_id, d.deductee_gstin, d.purchase_bill_id, d.document_no, d.document_date, d.document_value_paise, d.deducted_on,
            d.liable_paise, COALESCE(d.igst_paise, 0), COALESCE(d.cgst_paise, 0), COALESCE(d.sgst_paise, 0), cardinality(p_replaces) > 0, d.created_by)
    RETURNING id INTO d.id;
    IF cardinality(p_replaces) > 0 THEN
        UPDATE public.gst_tds_deductions o SET replaced_by = d.id
         WHERE o.id = ANY (p_replaces) AND o.firm_id = d.firm_id AND o.client_id = d.client_id AND o.deductor_gstin = d.deductor_gstin AND o.cancelled_at IS NULL AND o.replaced_by IS NULL
           AND EXISTS (SELECT 1 FROM public.gst_tds_returns r WHERE r.client_id = o.client_id AND r.deductor_gstin = o.deductor_gstin AND r.period = to_char(o.deducted_on, 'MMYYYY'));
        GET DIAGNOSTICS claimed = ROW_COUNT;
        IF claimed <> cardinality(p_replaces) THEN
            RAISE EXCEPTION 'This row was corrected or taken back while it was open, or its month is not recorded as filed. Nothing was saved: open the month again.' USING ERRCODE = '55000';
        END IF;
    END IF;
    RETURN jsonb_build_object('id', d.id, 'voucher_no', d.voucher_no);
END
$fn$;

-- p_put_back: undoes a take-back whose ledger entry could not be reversed. It names the rows the take-back had set free.
CREATE OR REPLACE FUNCTION public.take_back_gst_tds_deduction(p_firm_id uuid, p_client_id uuid, p_id uuid, p_by uuid, p_put_back uuid[] DEFAULT NULL)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $fn$
DECLARE
    d     public.gst_tds_deductions;
    freed uuid[];
    later text;
BEGIN
    SELECT * INTO d FROM public.gst_tds_deductions o WHERE o.id = p_id AND o.firm_id = p_firm_id AND o.client_id = p_client_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Deduction not found.' USING ERRCODE = 'P0002';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('gstr7:' || d.client_id::text || d.deductor_gstin, 0));
    IF p_put_back IS NOT NULL THEN
        UPDATE public.gst_tds_deductions SET cancelled_at = NULL, cancelled_by = NULL WHERE id = d.id;
        UPDATE public.gst_tds_deductions SET replaced_by = d.id WHERE id = ANY (p_put_back) AND replaced_by IS NULL;
        RETURN jsonb_build_object('id', d.id);
    END IF;
    SELECT * INTO d FROM public.gst_tds_deductions o WHERE o.id = p_id FOR UPDATE;
    IF d.cancelled_at IS NOT NULL THEN
        RAISE EXCEPTION 'Deduction not found.' USING ERRCODE = 'P0002';
    END IF;
    IF d.replaced_by IS NOT NULL THEN
        SELECT o.voucher_no INTO later FROM public.gst_tds_deductions o WHERE o.id = d.replaced_by;
        RAISE EXCEPTION '% was corrected by % in a later month. Take that back first.', d.voucher_no, later USING ERRCODE = '55000';
    END IF;
    UPDATE public.gst_tds_deductions SET cancelled_at = now(), cancelled_by = p_by WHERE id = d.id;
    WITH back AS (UPDATE public.gst_tds_deductions SET replaced_by = NULL WHERE replaced_by = d.id RETURNING id)
    SELECT COALESCE(array_agg(id), '{}') INTO freed FROM back;
    RETURN jsonb_build_object('id', d.id, 'voucher_no', d.voucher_no, 'deducted_on', d.deducted_on, 'journal_entry_id', d.journal_entry_id, 'freed', to_jsonb(freed));
END
$fn$;

CREATE OR REPLACE FUNCTION public.record_gst_tds_return(p_firm_id uuid, p_client_id uuid, p_deductor_gstin text, p_period text, p_filed_on date, p_arn text, p_by uuid)
RETURNS uuid
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $fn$
DECLARE
    made uuid;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = p_client_id AND c.firm_id = p_firm_id) THEN
        RAISE EXCEPTION 'Client not found' USING ERRCODE = 'P0002';
    END IF;
    INSERT INTO public.gst_tds_returns (firm_id, client_id, deductor_gstin, period, filed_on, arn, recorded_by)
    VALUES (p_firm_id, p_client_id, p_deductor_gstin, p_period, p_filed_on, p_arn, p_by)
    ON CONFLICT (client_id, deductor_gstin, period) DO UPDATE
       SET filed_on = EXCLUDED.filed_on, arn = EXCLUDED.arn, recorded_by = EXCLUDED.recorded_by, updated_at = now()
    RETURNING id INTO made;
    RETURN made;
END
$fn$;

-- The bills a deductor may still have to deduct from. p_registrations: the client's registrations that buy in the deductor's State. p_unnamed: a bill that names no registration is one of
-- theirs. p_codes: NULL for a body that deducts from every supply, or the starts of the tariff's codes for metal scrap, with p_mixed for the codes whose own words do not say.
CREATE OR REPLACE FUNCTION public.bills_a_gst_deductor_may_deduct_from(p_firm_id uuid, p_client_id uuid, p_registrations text[], p_unnamed boolean, p_state text, p_from date, p_month_start date,
                                                                       p_to date, p_codes text[], p_mixed text[], p_limit integer)
RETURNS jsonb
LANGUAGE sql
STABLE
SECURITY INVOKER
SET search_path = public, pg_temp
AS $fn$
    WITH ours AS (
        SELECT b.id, b.bill_date, b.is_reverse_charge, COALESCE(b.igst_paise, 0) AS igst, COALESCE(b.cgst_paise, 0) + COALESCE(b.sgst_paise, 0) AS inside, COALESCE(btrim(v.gstin), '') AS gstin
          FROM public.purchase_bills b
          JOIN public.vendors v ON v.id = b.vendor_id
         WHERE b.firm_id = p_firm_id AND b.client_id = p_client_id AND b.bill_date BETWEEN p_from AND p_to AND b.status IN ('received', 'partially_paid', 'paid')
           AND b.deleted_at IS NULL AND NOT COALESCE(b.is_opening, FALSE)
           AND (b.registration_gstin = ANY (p_registrations) OR (p_unnamed AND COALESCE(btrim(b.registration_gstin), '') = ''))
    ), said AS (
        SELECT o.id, o.bill_date, o.gstin, o.is_reverse_charge, o.igst + o.inside AS tax, o.igst = 0 AND o.inside > 0 AND o.gstin <> '' AND left(o.gstin, 2) <> p_state AS elsewhere,
               COALESCE(sum(l.taxable_amount_paise) FILTER (WHERE p_codes IS NULL OR k.scrap OR (k.unsure AND k.code <> '')), 0) AS liable,
               COALESCE(bool_or(p_codes IS NOT NULL AND k.code = ''), FALSE) AS no_code
          FROM ours o
          JOIN public.purchase_bill_lines l ON l.bill_id = o.id AND COALESCE(l.gst_rate_bps, 0) > 0
          CROSS JOIN LATERAL (SELECT regexp_replace(COALESCE(l.hsn_sac, ''), '[^0-9]', '', 'g') AS code) AS c
          CROSS JOIN LATERAL (SELECT c.code, EXISTS (SELECT 1 FROM unnest(p_codes) AS s(at) WHERE starts_with(c.code, s.at)) AS scrap,
                                     EXISTS (SELECT 1 FROM unnest(p_codes) AS s(at) WHERE starts_with(s.at, c.code))
                                     OR EXISTS (SELECT 1 FROM unnest(p_mixed) AS m(at) WHERE starts_with(c.code, m.at)) AS unsure) AS k
         GROUP BY o.id, o.bill_date, o.gstin, o.is_reverse_charge, o.igst, o.inside
    ), open_ AS (
        SELECT s.* FROM said s
         WHERE NOT s.elsewhere AND NOT EXISTS (SELECT 1 FROM public.gst_tds_not_due n WHERE n.purchase_bill_id = s.id)
           AND (s.liable > 0 OR s.no_code)
           AND s.liable - COALESCE((SELECT sum(d.liable_paise) FROM public.gst_tds_deductions d WHERE d.purchase_bill_id = s.id AND d.cancelled_at IS NULL AND d.replaced_by IS NULL), 0)
               > CASE WHEN s.liable > 0 THEN 0 ELSE -1 END
    ), asked AS (
        SELECT id, bill_date, row_number() OVER (ORDER BY bill_date, id) AS n FROM open_ WHERE length(gstin) = 15 AND liable > 0
    ), silent AS (
        SELECT id, bill_date, row_number() OVER (ORDER BY bill_date, id) AS n FROM open_ WHERE length(gstin) = 15 AND liable = 0
    )
    SELECT jsonb_build_object(
        'asked', COALESCE((SELECT jsonb_agg(id ORDER BY n) FROM asked WHERE n <= p_limit), '[]'::jsonb), 'asked_in_all', (SELECT count(*) FROM asked),
        'no_code', COALESCE((SELECT jsonb_agg(id ORDER BY n) FROM silent WHERE n <= p_limit), '[]'::jsonb), 'no_code_in_all', (SELECT count(*) FROM silent),
        'no_gstin', (SELECT count(*) FROM open_ WHERE length(gstin) <> 15 AND tax > 0 AND NOT COALESCE(is_reverse_charge, FALSE) AND liable > 0 AND bill_date >= p_month_start))
$fn$;

REVOKE ALL ON FUNCTION public.record_gst_tds_deduction(uuid, uuid, jsonb, uuid[]) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.take_back_gst_tds_deduction(uuid, uuid, uuid, uuid, uuid[]) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.record_gst_tds_return(uuid, uuid, text, text, date, text, uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.bills_a_gst_deductor_may_deduct_from(uuid, uuid, text[], boolean, text, date, date, date, text[], text[], integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.record_gst_tds_deduction(uuid, uuid, jsonb, uuid[]) TO service_role;
GRANT EXECUTE ON FUNCTION public.take_back_gst_tds_deduction(uuid, uuid, uuid, uuid, uuid[]) TO service_role;
GRANT EXECUTE ON FUNCTION public.record_gst_tds_return(uuid, uuid, text, text, date, text, uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.bills_a_gst_deductor_may_deduct_from(uuid, uuid, text[], boolean, text, date, date, date, text[], text[], integer) TO service_role;

INSERT INTO public.chart_of_accounts
  (firm_id, client_id, account_code, account_name, account_type, account_subtype, is_active, system_account_key)
SELECT DISTINCT c.firm_id, NULL::uuid,
       CASE WHEN EXISTS (SELECT 1 FROM public.chart_of_accounts x WHERE x.firm_id = c.firm_id AND x.account_code = l.code) THEN l.code || '-GDS' ELSE l.code END,
       l.name, l.type, l.subtype, TRUE, l.key
  FROM public.chart_of_accounts c
 CROSS JOIN (VALUES ('2016', 'GST Deducted at Source Payable', 'Liability', 'Current Liability', 'gst_deducted_payable'),
                    ('1404', 'GST Deducted by Customers', 'Asset', 'Tax', 'gst_deducted_by_customers')) AS l(code, name, type, subtype, key)
 WHERE c.client_id IS NULL
   AND NOT EXISTS (SELECT 1 FROM public.chart_of_accounts r
                    WHERE r.firm_id = c.firm_id AND r.client_id IS NULL AND (r.system_account_key = l.key OR lower(r.account_name) = lower(l.name)))
ON CONFLICT DO NOTHING;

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
             WHEN COALESCE(je.source_type, '') NOT IN ('manual', 'gst_tds') THEN 'only a manual journal or tax deducted under GST names a party on its lines'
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
                 -- Tax deducted under GST names its party the same way (migration 1004).
                 WHEN 'gst_tds'          THEN l.named_customer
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
                 WHEN 'gst_tds'              THEN l.named_vendor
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
