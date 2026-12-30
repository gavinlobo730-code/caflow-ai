-- Migration 1003: an Input Service Distributor shares out its credit, and a registration receives it (ledger POST-B-102).
--
-- WHAT WAS MISSING
--     From 1 April 2025 an office that receives input-service invoices for other registrations of the same PAN must register as an Input Service Distributor and
--     distribute the credit (CGST Act s.20 as the Finance Act 2024 s.12 substituted it, in force by Notification 16/2024-Central Tax). A client's distributor could
--     be recorded as a registration and nothing more: what it received reached no return, and GSTR-3B Table 4(A)(4) was nil whatever the client was sent.
--
-- WHAT THIS DOES
--   1. isd_recipient_years: each recipient's turnover for a financial year and for its quarters, and whether it operates in the year: what CGST Rule 39(1)(d) to (f)
--      divides by. A recipient is a GSTIN, or the State of an establishment with none (FORM GSTR-6 Table 5, column 1).
--   2. isd_service_users: who used a service, all of them or some. Nobody's answer is assumed, so a service with none is not distributed.
--   3. isd_transfers: the invoice of Rule 54(1A), by which a registration in the distributor's State passes it the credit of a reverse-charge service.
--   4. isd_documents and isd_document_lines: the Input Service Distributor invoices and credit notes of Rule 54(1), with what each is made of; and one received from
--      a distributor whose books are not kept here.
--   5. isd_returns: the month's FORM GSTR-6 as recorded filed. A month recorded as filed takes no more documents and gives none back.
--   6. issue_isd_documents, take_back_isd_documents and record_isd_return: each one transaction under one lock for the distributor.
-- Every table and function is the API's alone. No row is written here and no figure moves.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.isd_recipient_years (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id          UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id        UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    recipient         TEXT NOT NULL,
    place             TEXT,
    financial_year    TEXT NOT NULL CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
    turnover_paise    BIGINT CHECK (turnover_paise >= 0),
    q1_turnover_paise BIGINT CHECK (q1_turnover_paise >= 0),
    q2_turnover_paise BIGINT CHECK (q2_turnover_paise >= 0),
    q3_turnover_paise BIGINT CHECK (q3_turnover_paise >= 0),
    q4_turnover_paise BIGINT CHECK (q4_turnover_paise >= 0),
    operating         BOOLEAN NOT NULL DEFAULT TRUE,
    recorded_by       UUID REFERENCES public.users(id),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT isd_recipient_years_names_a_registration_or_a_state CHECK (recipient ~ '^[0-9]{2}$' OR recipient ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
    UNIQUE (client_id, recipient, financial_year)
);

CREATE TABLE IF NOT EXISTS public.isd_transfers (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id          UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id        UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    from_gstin          TEXT NOT NULL CHECK (from_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
    isd_gstin           TEXT NOT NULL CHECK (isd_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
    kind                TEXT NOT NULL CHECK (kind IN ('invoice', 'credit_note')),
    document_no         TEXT NOT NULL,
    document_date       DATE NOT NULL,
    source_kind         TEXT NOT NULL CHECK (source_kind IN ('bill', 'purchase_return')),
    source_id           UUID NOT NULL,
    -- The day the bill (or note) is in the books: the month whose GSTR-3B took its credit.
    source_date         DATE NOT NULL,
    against_id          UUID REFERENCES public.isd_transfers(id),
    supplier_gstin      TEXT,
    supplier_name       TEXT,
    supplier_invoice_no TEXT,
    taxable_paise       BIGINT NOT NULL CHECK (taxable_paise >= 0),
    igst_paise          BIGINT NOT NULL DEFAULT 0 CHECK (igst_paise >= 0),
    cgst_paise          BIGINT NOT NULL DEFAULT 0 CHECK (cgst_paise >= 0),
    sgst_paise          BIGINT NOT NULL DEFAULT 0 CHECK (sgst_paise >= 0),
    cess_paise          BIGINT NOT NULL DEFAULT 0 CHECK (cess_paise >= 0),
    -- The service's lines whose credit is passed, added up by rate and code, as the GSTR-1 asks for an invoice's items.
    items               JSONB NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(items) = 'array'),
    created_by          UUID REFERENCES public.users(id),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    cancelled_at        TIMESTAMPTZ,
    cancelled_by        UUID REFERENCES public.users(id),
    CONSTRAINT isd_transfers_stay_in_the_distributors_state CHECK (
        from_gstin <> isd_gstin AND substr(from_gstin, 1, 12) = substr(isd_gstin, 1, 12)),
    CONSTRAINT isd_transfers_a_credit_note_answers_an_invoice CHECK ((kind = 'credit_note') = (against_id IS NOT NULL)),
    CONSTRAINT isd_transfers_number_is_rule_54s CHECK (document_no ~ '^[A-Za-z0-9/-]{1,16}$')
);
CREATE UNIQUE INDEX IF NOT EXISTS isd_transfers_one_number_a_year ON public.isd_transfers
    (client_id, from_gstin, document_no, (EXTRACT(YEAR FROM (document_date - INTERVAL '3 months'))));
CREATE UNIQUE INDEX IF NOT EXISTS isd_transfers_one_live_for_a_source ON public.isd_transfers (source_kind, source_id) WHERE cancelled_at IS NULL;
CREATE INDEX IF NOT EXISTS isd_transfers_client_idx ON public.isd_transfers (client_id, isd_gstin, document_date);

CREATE TABLE IF NOT EXISTS public.isd_service_users (
    id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id          UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id        UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    isd_gstin    TEXT NOT NULL CHECK (isd_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
    source_kind  TEXT NOT NULL CHECK (source_kind IN ('bill', 'purchase_return', 'price_increase', 'transfer')),
    source_id    UUID NOT NULL,
    to_all       BOOLEAN NOT NULL,
    recipients   TEXT[] NOT NULL DEFAULT '{}',
    recorded_by  UUID REFERENCES public.users(id),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT isd_service_users_are_all_or_named CHECK (to_all = (cardinality(recipients) = 0)),
    UNIQUE (source_kind, source_id)
);
CREATE INDEX IF NOT EXISTS isd_service_users_client_idx ON public.isd_service_users (client_id, isd_gstin);

CREATE TABLE IF NOT EXISTS public.isd_documents (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id          UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id        UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    origin           TEXT NOT NULL CHECK (origin IN ('issued', 'received')),
    isd_gstin        TEXT NOT NULL CHECK (isd_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
    period           TEXT NOT NULL CHECK (period ~ '^(0[1-9]|1[0-2])[0-9]{4}$'),
    recipient        TEXT NOT NULL,
    kind             TEXT NOT NULL CHECK (kind IN ('invoice', 'credit_note')),
    form_table       TEXT NOT NULL CHECK (form_table IN ('5', '8', '9')),
    document_no      TEXT NOT NULL,
    document_date    DATE NOT NULL,
    against_id       UUID REFERENCES public.isd_documents(id),
    eligible_igst_paise BIGINT NOT NULL DEFAULT 0 CHECK (eligible_igst_paise >= 0),
    eligible_cgst_paise BIGINT NOT NULL DEFAULT 0 CHECK (eligible_cgst_paise >= 0),
    eligible_sgst_paise BIGINT NOT NULL DEFAULT 0 CHECK (eligible_sgst_paise >= 0),
    eligible_cess_paise BIGINT NOT NULL DEFAULT 0 CHECK (eligible_cess_paise >= 0),
    ineligible_igst_paise BIGINT NOT NULL DEFAULT 0 CHECK (ineligible_igst_paise >= 0),
    ineligible_cgst_paise BIGINT NOT NULL DEFAULT 0 CHECK (ineligible_cgst_paise >= 0),
    ineligible_sgst_paise BIGINT NOT NULL DEFAULT 0 CHECK (ineligible_sgst_paise >= 0),
    ineligible_cess_paise BIGINT NOT NULL DEFAULT 0 CHECK (ineligible_cess_paise >= 0),
    run_id           UUID,
    journal_entry_id UUID REFERENCES public.journal_entries(id) ON DELETE SET NULL,
    created_by       UUID REFERENCES public.users(id),
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    cancelled_at     TIMESTAMPTZ,
    cancelled_by     UUID REFERENCES public.users(id),
    CONSTRAINT isd_documents_name_a_registration_or_a_state CHECK (recipient ~ '^[0-9]{2}$' OR recipient ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
    CONSTRAINT isd_documents_stay_inside_one_pan CHECK (length(recipient) = 2 OR (recipient <> isd_gstin AND substr(recipient, 3, 10) = substr(isd_gstin, 3, 10))),
    CONSTRAINT isd_documents_received_names_a_registration CHECK (origin = 'issued' OR length(recipient) = 15),
    CONSTRAINT isd_documents_a_credit_note_answers_an_invoice CHECK (origin = 'received' OR (kind = 'credit_note') = (against_id IS NOT NULL)),
    CONSTRAINT isd_documents_number_is_rule_54s CHECK (document_no ~ '^[A-Za-z0-9/-]{1,16}$'),
    -- An issued document is in the return of the month it is dated in. A received one names the month whose GSTR-2B shows it, which is later where that GSTR-6 was late (Rule 60(7)).
    CONSTRAINT isd_documents_dated_inside_their_period CHECK (CASE WHEN origin = 'issued' THEN to_char(document_date, 'MMYYYY') = period
        ELSE substr(period, 3) || substr(period, 1, 2) >= to_char(document_date, 'YYYYMM') END)
);
CREATE UNIQUE INDEX IF NOT EXISTS isd_documents_one_number_a_year ON public.isd_documents
    (client_id, isd_gstin, document_no, (EXTRACT(YEAR FROM (document_date - INTERVAL '3 months')))) WHERE origin = 'issued' OR cancelled_at IS NULL;
CREATE INDEX IF NOT EXISTS isd_documents_period_idx ON public.isd_documents (client_id, isd_gstin, period);
CREATE INDEX IF NOT EXISTS isd_documents_recipient_idx ON public.isd_documents (client_id, recipient, period);
CREATE INDEX IF NOT EXISTS isd_documents_against_idx ON public.isd_documents (against_id) WHERE against_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS public.isd_document_lines (
    id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id          UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id        UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    document_id          UUID NOT NULL REFERENCES public.isd_documents(id) ON DELETE CASCADE,
    source_kind          TEXT NOT NULL CHECK (source_kind IN ('bill', 'transfer', 'price_increase', 'purchase_return', 'transfer_back', 'cancelled_bill')),
    source_id            UUID NOT NULL,
    eligible_igst_paise BIGINT NOT NULL DEFAULT 0 CHECK (eligible_igst_paise >= 0),
    eligible_cgst_paise BIGINT NOT NULL DEFAULT 0 CHECK (eligible_cgst_paise >= 0),
    eligible_sgst_paise BIGINT NOT NULL DEFAULT 0 CHECK (eligible_sgst_paise >= 0),
    eligible_cess_paise BIGINT NOT NULL DEFAULT 0 CHECK (eligible_cess_paise >= 0),
    ineligible_igst_paise BIGINT NOT NULL DEFAULT 0 CHECK (ineligible_igst_paise >= 0),
    ineligible_cgst_paise BIGINT NOT NULL DEFAULT 0 CHECK (ineligible_cgst_paise >= 0),
    ineligible_sgst_paise BIGINT NOT NULL DEFAULT 0 CHECK (ineligible_sgst_paise >= 0),
    ineligible_cess_paise BIGINT NOT NULL DEFAULT 0 CHECK (ineligible_cess_paise >= 0),
    turnover_paise       BIGINT CHECK (turnover_paise >= 0),
    turnover_total_paise BIGINT CHECK (turnover_total_paise >= 0),
    turnover_of          TEXT,
    UNIQUE (document_id, source_kind, source_id)
);
CREATE INDEX IF NOT EXISTS isd_document_lines_source_idx ON public.isd_document_lines (client_id, source_id);

CREATE TABLE IF NOT EXISTS public.isd_returns (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id          UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id        UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    isd_gstin   TEXT NOT NULL CHECK (isd_gstin ~ '^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$'),
    period      TEXT NOT NULL CHECK (period ~ '^(0[1-9]|1[0-2])[0-9]{4}$'),
    filed_on    DATE NOT NULL,
    arn         TEXT,
    recorded_by UUID REFERENCES public.users(id),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (client_id, isd_gstin, period)
);

COMMENT ON TABLE public.isd_recipient_years IS 'Migration 1003 (POST-B-102): a recipient''s turnover in its State for a year and its quarters, and whether it operates in the year (CGST Rule 39(1)(d) to (f)).';
COMMENT ON TABLE public.isd_transfers IS 'Migration 1003: a Rule 54(1A) invoice or credit note, passing the credit of a reverse-charge service to the distributor in the same State.';
COMMENT ON TABLE public.isd_service_users IS 'Migration 1003: which recipients used a service the distributor was billed for. No row is no answer, and nothing is distributed on it.';
COMMENT ON TABLE public.isd_documents IS 'Migration 1003: Input Service Distributor invoices and credit notes (Rule 54(1)), issued here or received from a distributor kept elsewhere.';
COMMENT ON TABLE public.isd_document_lines IS 'Migration 1003: which bill, note or transfer each of them distributes, and the turnovers its share was worked on.';
COMMENT ON TABLE public.isd_returns IS 'Migration 1003: a month''s FORM GSTR-6 as recorded filed on the portal.';

ALTER TABLE public.isd_recipient_years ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "isd_recipient_years_firm_isolation" ON public.isd_recipient_years;
CREATE POLICY "isd_recipient_years_firm_isolation" ON public.isd_recipient_years
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "isd_recipient_years_assignment_scope" ON public.isd_recipient_years;
CREATE POLICY "isd_recipient_years_assignment_scope" ON public.isd_recipient_years
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "isd_recipient_years_internal_partner_only" ON public.isd_recipient_years;
CREATE POLICY "isd_recipient_years_internal_partner_only" ON public.isd_recipient_years
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "isd_recipient_years_ro_insert" ON public.isd_recipient_years;
CREATE POLICY "isd_recipient_years_ro_insert" ON public.isd_recipient_years
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "isd_recipient_years_ro_update" ON public.isd_recipient_years;
CREATE POLICY "isd_recipient_years_ro_update" ON public.isd_recipient_years
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "isd_recipient_years_ro_delete" ON public.isd_recipient_years;
CREATE POLICY "isd_recipient_years_ro_delete" ON public.isd_recipient_years
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.isd_recipient_years FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.isd_recipient_years TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.isd_recipient_years');
    PERFORM public.guard_member_firm('public.isd_recipient_years');
END $$;

ALTER TABLE public.isd_transfers ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "isd_transfers_firm_isolation" ON public.isd_transfers;
CREATE POLICY "isd_transfers_firm_isolation" ON public.isd_transfers
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "isd_transfers_assignment_scope" ON public.isd_transfers;
CREATE POLICY "isd_transfers_assignment_scope" ON public.isd_transfers
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "isd_transfers_internal_partner_only" ON public.isd_transfers;
CREATE POLICY "isd_transfers_internal_partner_only" ON public.isd_transfers
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "isd_transfers_ro_insert" ON public.isd_transfers;
CREATE POLICY "isd_transfers_ro_insert" ON public.isd_transfers
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "isd_transfers_ro_update" ON public.isd_transfers;
CREATE POLICY "isd_transfers_ro_update" ON public.isd_transfers
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "isd_transfers_ro_delete" ON public.isd_transfers;
CREATE POLICY "isd_transfers_ro_delete" ON public.isd_transfers
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.isd_transfers FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.isd_transfers TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.isd_transfers');
    PERFORM public.guard_member_firm('public.isd_transfers');
END $$;

ALTER TABLE public.isd_service_users ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "isd_service_users_firm_isolation" ON public.isd_service_users;
CREATE POLICY "isd_service_users_firm_isolation" ON public.isd_service_users
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "isd_service_users_assignment_scope" ON public.isd_service_users;
CREATE POLICY "isd_service_users_assignment_scope" ON public.isd_service_users
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "isd_service_users_internal_partner_only" ON public.isd_service_users;
CREATE POLICY "isd_service_users_internal_partner_only" ON public.isd_service_users
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "isd_service_users_ro_insert" ON public.isd_service_users;
CREATE POLICY "isd_service_users_ro_insert" ON public.isd_service_users
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "isd_service_users_ro_update" ON public.isd_service_users;
CREATE POLICY "isd_service_users_ro_update" ON public.isd_service_users
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "isd_service_users_ro_delete" ON public.isd_service_users;
CREATE POLICY "isd_service_users_ro_delete" ON public.isd_service_users
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.isd_service_users FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.isd_service_users TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.isd_service_users');
    PERFORM public.guard_member_firm('public.isd_service_users');
END $$;

ALTER TABLE public.isd_documents ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "isd_documents_firm_isolation" ON public.isd_documents;
CREATE POLICY "isd_documents_firm_isolation" ON public.isd_documents
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "isd_documents_assignment_scope" ON public.isd_documents;
CREATE POLICY "isd_documents_assignment_scope" ON public.isd_documents
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "isd_documents_internal_partner_only" ON public.isd_documents;
CREATE POLICY "isd_documents_internal_partner_only" ON public.isd_documents
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "isd_documents_ro_insert" ON public.isd_documents;
CREATE POLICY "isd_documents_ro_insert" ON public.isd_documents
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "isd_documents_ro_update" ON public.isd_documents;
CREATE POLICY "isd_documents_ro_update" ON public.isd_documents
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "isd_documents_ro_delete" ON public.isd_documents;
CREATE POLICY "isd_documents_ro_delete" ON public.isd_documents
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.isd_documents FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.isd_documents TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.isd_documents');
    PERFORM public.guard_member_firm('public.isd_documents');
END $$;

ALTER TABLE public.isd_document_lines ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "isd_document_lines_firm_isolation" ON public.isd_document_lines;
CREATE POLICY "isd_document_lines_firm_isolation" ON public.isd_document_lines
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "isd_document_lines_assignment_scope" ON public.isd_document_lines;
CREATE POLICY "isd_document_lines_assignment_scope" ON public.isd_document_lines
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "isd_document_lines_internal_partner_only" ON public.isd_document_lines;
CREATE POLICY "isd_document_lines_internal_partner_only" ON public.isd_document_lines
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "isd_document_lines_ro_insert" ON public.isd_document_lines;
CREATE POLICY "isd_document_lines_ro_insert" ON public.isd_document_lines
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "isd_document_lines_ro_update" ON public.isd_document_lines;
CREATE POLICY "isd_document_lines_ro_update" ON public.isd_document_lines
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "isd_document_lines_ro_delete" ON public.isd_document_lines;
CREATE POLICY "isd_document_lines_ro_delete" ON public.isd_document_lines
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.isd_document_lines FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.isd_document_lines TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.isd_document_lines');
    PERFORM public.guard_member_firm('public.isd_document_lines');
END $$;

ALTER TABLE public.isd_returns ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "isd_returns_firm_isolation" ON public.isd_returns;
CREATE POLICY "isd_returns_firm_isolation" ON public.isd_returns
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "isd_returns_assignment_scope" ON public.isd_returns;
CREATE POLICY "isd_returns_assignment_scope" ON public.isd_returns
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "isd_returns_internal_partner_only" ON public.isd_returns;
CREATE POLICY "isd_returns_internal_partner_only" ON public.isd_returns
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "isd_returns_ro_insert" ON public.isd_returns;
CREATE POLICY "isd_returns_ro_insert" ON public.isd_returns
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "isd_returns_ro_update" ON public.isd_returns;
CREATE POLICY "isd_returns_ro_update" ON public.isd_returns
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "isd_returns_ro_delete" ON public.isd_returns;
CREATE POLICY "isd_returns_ro_delete" ON public.isd_returns
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.isd_returns FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.isd_returns TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.isd_returns');
    PERFORM public.guard_member_firm('public.isd_returns');
END $$;

DO $$
BEGIN
    PERFORM public.guard_journal_entry('public.isd_documents', 'journal_entry_id');
END $$;

-- A GSTIN one of these rows names is its client's own. The columns to ask are the trigger's arguments; a State code is no GSTIN and is not asked.
CREATE OR REPLACE FUNCTION public.a_row_names_its_clients_own_registrations() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = public, pg_temp AS $fn$
DECLARE
    named text;
    i     int;
BEGIN
    FOR i IN 0 .. TG_NARGS - 1 LOOP
        named := to_jsonb(NEW) ->> TG_ARGV[i];
        CONTINUE WHEN named IS NULL OR length(named) <> 15;
        IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = NEW.client_id AND c.gstin = named)
           AND NOT EXISTS (SELECT 1 FROM public.client_gst_registrations r WHERE r.client_id = NEW.client_id AND r.gstin = named AND r.deleted_at IS NULL) THEN
            RAISE EXCEPTION 'The GSTIN % is not a registration of this client.', named USING ERRCODE = '23514';
        END IF;
    END LOOP;
    RETURN NEW;
END
$fn$;
REVOKE ALL ON FUNCTION public.a_row_names_its_clients_own_registrations() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS isd_recipient_years_name_its_clients_registrations ON public.isd_recipient_years;
CREATE TRIGGER isd_recipient_years_name_its_clients_registrations BEFORE INSERT ON public.isd_recipient_years
    FOR EACH ROW EXECUTE FUNCTION public.a_row_names_its_clients_own_registrations('recipient');
DROP TRIGGER IF EXISTS isd_transfers_name_its_clients_registrations ON public.isd_transfers;
CREATE TRIGGER isd_transfers_name_its_clients_registrations BEFORE INSERT ON public.isd_transfers
    FOR EACH ROW EXECUTE FUNCTION public.a_row_names_its_clients_own_registrations('from_gstin', 'isd_gstin');
DROP TRIGGER IF EXISTS isd_service_users_name_its_clients_registrations ON public.isd_service_users;
CREATE TRIGGER isd_service_users_name_its_clients_registrations BEFORE INSERT ON public.isd_service_users
    FOR EACH ROW EXECUTE FUNCTION public.a_row_names_its_clients_own_registrations('isd_gstin');
DROP TRIGGER IF EXISTS isd_documents_name_their_recipient ON public.isd_documents;
CREATE TRIGGER isd_documents_name_their_recipient BEFORE INSERT ON public.isd_documents
    FOR EACH ROW EXECUTE FUNCTION public.a_row_names_its_clients_own_registrations('recipient');
DROP TRIGGER IF EXISTS isd_documents_name_their_distributor ON public.isd_documents;
CREATE TRIGGER isd_documents_name_their_distributor BEFORE INSERT ON public.isd_documents
    FOR EACH ROW WHEN (NEW.origin = 'issued') EXECUTE FUNCTION public.a_row_names_its_clients_own_registrations('isd_gstin');
DROP TRIGGER IF EXISTS isd_returns_name_its_clients_registrations ON public.isd_returns;
CREATE TRIGGER isd_returns_name_its_clients_registrations BEFORE INSERT ON public.isd_returns
    FOR EACH ROW EXECUTE FUNCTION public.a_row_names_its_clients_own_registrations('isd_gstin');

-- One lock for one distributor: two people issuing, taking back or recording the return wait for each other.
CREATE OR REPLACE FUNCTION public.lock_an_isd(p_firm_id uuid, p_client_id uuid, p_isd_gstin text) RETURNS void
LANGUAGE plpgsql SECURITY INVOKER SET search_path = public, pg_temp AS $fn$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = p_client_id AND c.firm_id = p_firm_id) THEN
        RAISE EXCEPTION 'Client not found' USING ERRCODE = 'P0002';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('isd:' || p_client_id::text || ':' || p_isd_gstin, 0));
END
$fn$;

-- p_seen: for each bill, note or transfer in the run, the live lines the API read for it. Where they moved since, somebody else distributed it and nothing is issued.
CREATE OR REPLACE FUNCTION public.issue_isd_documents(p_firm_id uuid, p_client_id uuid, p_isd_gstin text, p_period text, p_documents jsonb, p_lines jsonb,
                                                      p_seen jsonb, p_by uuid)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $fn$
DECLARE
    run    uuid := gen_random_uuid();
    d      jsonb;
    s      jsonb;
    fy     text;
    lead_  text;
    number_ text;
    made   jsonb := '[]'::jsonb;
BEGIN
    PERFORM public.lock_an_isd(p_firm_id, p_client_id, p_isd_gstin);
    IF EXISTS (SELECT 1 FROM public.isd_returns r WHERE r.client_id = p_client_id AND r.firm_id = p_firm_id AND r.isd_gstin = p_isd_gstin AND r.period = p_period) THEN
        RAISE EXCEPTION 'The GSTR-6 for this month is recorded as filed, so nothing more is issued in it.' USING ERRCODE = '55000';
    END IF;
    IF jsonb_typeof(p_documents) IS DISTINCT FROM 'array' OR jsonb_array_length(p_documents) = 0 THEN
        RAISE EXCEPTION 'There is nothing to issue.' USING ERRCODE = '23514';
    END IF;
    FOR s IN SELECT value FROM jsonb_array_elements(p_seen) LOOP
        IF COALESCE((SELECT jsonb_agg(l.id::text ORDER BY l.id::text) FROM public.isd_document_lines l JOIN public.isd_documents o ON o.id = l.document_id
                      WHERE l.client_id = p_client_id AND l.firm_id = p_firm_id AND l.source_kind = s->>'source_kind' AND l.source_id = (s->>'source_id')::uuid
                        AND o.isd_gstin = p_isd_gstin AND o.cancelled_at IS NULL), '[]'::jsonb)
           IS DISTINCT FROM COALESCE((SELECT jsonb_agg(e ORDER BY e) FROM jsonb_array_elements_text(s->'lines') AS e), '[]'::jsonb) THEN
            RAISE EXCEPTION 'Somebody distributed one of these while this was open. Nothing was issued: open the month again.' USING ERRCODE = '55000';
        END IF;
    END LOOP;
    FOR d IN SELECT value FROM jsonb_array_elements(p_documents) WITH ORDINALITY AS t(value, n) ORDER BY n LOOP
        fy := to_char((d->>'document_date')::date - INTERVAL '3 months', 'YY') || '-' || to_char((d->>'document_date')::date + INTERVAL '9 months', 'YY');
        lead_ := CASE WHEN d->>'kind' = 'invoice' THEN 'ISD/' ELSE 'ISC/' END || fy || '/';
        SELECT lead_ || lpad((COALESCE(max(substr(o.document_no, length(lead_) + 1)::int), 0) + 1)::text, 4, '0') INTO number_
          FROM public.isd_documents o
         WHERE o.client_id = p_client_id AND o.isd_gstin = p_isd_gstin AND o.origin = 'issued'
           AND left(o.document_no, length(lead_)) = lead_ AND substr(o.document_no, length(lead_) + 1) ~ '^[0-9]+$';
        INSERT INTO public.isd_documents
            (id, firm_id, client_id, origin, isd_gstin, period, recipient, kind, form_table, document_no, document_date, against_id,
             eligible_igst_paise, eligible_cgst_paise, eligible_sgst_paise, eligible_cess_paise, ineligible_igst_paise, ineligible_cgst_paise, ineligible_sgst_paise, ineligible_cess_paise, run_id, created_by)
        VALUES ((d->>'id')::uuid, p_firm_id, p_client_id, 'issued', p_isd_gstin, p_period, d->>'recipient', d->>'kind', d->>'form_table', number_,
                (d->>'document_date')::date, (d->>'against_id')::uuid,
                COALESCE((d->>'eligible_igst_paise')::bigint, 0), COALESCE((d->>'eligible_cgst_paise')::bigint, 0), COALESCE((d->>'eligible_sgst_paise')::bigint, 0), COALESCE((d->>'eligible_cess_paise')::bigint, 0), COALESCE((d->>'ineligible_igst_paise')::bigint, 0), COALESCE((d->>'ineligible_cgst_paise')::bigint, 0), COALESCE((d->>'ineligible_sgst_paise')::bigint, 0), COALESCE((d->>'ineligible_cess_paise')::bigint, 0), run, p_by);
        made := made || jsonb_build_object('id', d->>'id', 'document_no', number_);
    END LOOP;
    INSERT INTO public.isd_document_lines
        (firm_id, client_id, document_id, source_kind, source_id, eligible_igst_paise, eligible_cgst_paise, eligible_sgst_paise, eligible_cess_paise, ineligible_igst_paise, ineligible_cgst_paise, ineligible_sgst_paise, ineligible_cess_paise, turnover_paise, turnover_total_paise, turnover_of)
    SELECT p_firm_id, p_client_id, (l->>'document_id')::uuid, l->>'source_kind', (l->>'source_id')::uuid,
           COALESCE((l->>'eligible_igst_paise')::bigint, 0), COALESCE((l->>'eligible_cgst_paise')::bigint, 0), COALESCE((l->>'eligible_sgst_paise')::bigint, 0), COALESCE((l->>'eligible_cess_paise')::bigint, 0), COALESCE((l->>'ineligible_igst_paise')::bigint, 0), COALESCE((l->>'ineligible_cgst_paise')::bigint, 0), COALESCE((l->>'ineligible_sgst_paise')::bigint, 0), COALESCE((l->>'ineligible_cess_paise')::bigint, 0),
           (l->>'turnover_paise')::bigint, (l->>'turnover_total_paise')::bigint, l->>'turnover_of'
      FROM jsonb_array_elements(p_lines) AS l;
    IF EXISTS (SELECT 1 FROM public.isd_documents o LEFT JOIN public.isd_document_lines l ON l.document_id = o.id
                WHERE o.run_id = run GROUP BY o.id
               HAVING (o.eligible_igst_paise, o.eligible_cgst_paise, o.eligible_sgst_paise, o.eligible_cess_paise, o.ineligible_igst_paise, o.ineligible_cgst_paise, o.ineligible_sgst_paise, o.ineligible_cess_paise)
                      IS DISTINCT FROM (COALESCE(sum(l.eligible_igst_paise), 0)::bigint, COALESCE(sum(l.eligible_cgst_paise), 0)::bigint, COALESCE(sum(l.eligible_sgst_paise), 0)::bigint, COALESCE(sum(l.eligible_cess_paise), 0)::bigint, COALESCE(sum(l.ineligible_igst_paise), 0)::bigint, COALESCE(sum(l.ineligible_cgst_paise), 0)::bigint, COALESCE(sum(l.ineligible_sgst_paise), 0)::bigint, COALESCE(sum(l.ineligible_cess_paise), 0)::bigint)) THEN
        RAISE EXCEPTION 'A document does not add up to what it is made of. Nothing was issued.' USING ERRCODE = '23514';
    END IF;
    RETURN jsonb_build_object('run_id', run, 'documents', made);
END
$fn$;

-- Every document of the month goes back together, while the month is not recorded as filed and nothing later answers one of them. A number is not used again.
CREATE OR REPLACE FUNCTION public.take_back_isd_documents(p_firm_id uuid, p_client_id uuid, p_isd_gstin text, p_period text, p_run_id uuid, p_by uuid)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $fn$
DECLARE
    later text;
    done  jsonb;
BEGIN
    PERFORM public.lock_an_isd(p_firm_id, p_client_id, p_isd_gstin);
    IF EXISTS (SELECT 1 FROM public.isd_returns r WHERE r.client_id = p_client_id AND r.firm_id = p_firm_id AND r.isd_gstin = p_isd_gstin AND r.period = p_period) THEN
        RAISE EXCEPTION 'The GSTR-6 for this month is recorded as filed, so what it declared is corrected in a later month and not taken back.' USING ERRCODE = '55000';
    END IF;
    SELECT string_agg(n.document_no, ', ' ORDER BY n.document_no) INTO later
      FROM public.isd_documents n JOIN public.isd_documents o ON o.id = n.against_id
     WHERE o.client_id = p_client_id AND o.firm_id = p_firm_id AND o.isd_gstin = p_isd_gstin AND o.period = p_period AND o.origin = 'issued' AND o.cancelled_at IS NULL
       AND (p_run_id IS NULL OR o.run_id = p_run_id)
       AND n.cancelled_at IS NULL AND (n.period <> p_period OR (p_run_id IS NOT NULL AND n.run_id <> p_run_id));
    IF later IS NOT NULL THEN
        RAISE EXCEPTION 'Later credit notes (%) answer invoices of this month. Take those back first.', later USING ERRCODE = '55000';
    END IF;
    WITH gone AS (
        UPDATE public.isd_documents SET cancelled_at = now(), cancelled_by = p_by
         WHERE client_id = p_client_id AND firm_id = p_firm_id AND isd_gstin = p_isd_gstin AND period = p_period AND origin = 'issued' AND cancelled_at IS NULL
           AND (p_run_id IS NULL OR run_id = p_run_id)
        RETURNING document_no, journal_entry_id)
    SELECT jsonb_build_object('documents', COALESCE(jsonb_agg(document_no ORDER BY document_no), '[]'::jsonb),
                              'journals', COALESCE(jsonb_agg(DISTINCT journal_entry_id) FILTER (WHERE journal_entry_id IS NOT NULL), '[]'::jsonb))
      INTO done FROM gone;
    IF jsonb_array_length(done->'documents') = 0 THEN
        RAISE EXCEPTION 'Nothing is issued in this month.' USING ERRCODE = '55000';
    END IF;
    RETURN done;
END
$fn$;

CREATE OR REPLACE FUNCTION public.record_isd_return(p_firm_id uuid, p_client_id uuid, p_isd_gstin text, p_period text, p_filed_on date, p_arn text, p_by uuid)
RETURNS uuid
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $fn$
DECLARE
    made uuid;
BEGIN
    PERFORM public.lock_an_isd(p_firm_id, p_client_id, p_isd_gstin);
    INSERT INTO public.isd_returns (firm_id, client_id, isd_gstin, period, filed_on, arn, recorded_by)
    VALUES (p_firm_id, p_client_id, p_isd_gstin, p_period, p_filed_on, p_arn, p_by)
    ON CONFLICT (client_id, isd_gstin, period) DO UPDATE
       SET filed_on = EXCLUDED.filed_on, arn = EXCLUDED.arn, recorded_by = EXCLUDED.recorded_by, updated_at = now()
    RETURNING id INTO made;
    RETURN made;
END
$fn$;

REVOKE ALL ON FUNCTION public.lock_an_isd(uuid, uuid, text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.issue_isd_documents(uuid, uuid, text, text, jsonb, jsonb, jsonb, uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.take_back_isd_documents(uuid, uuid, text, text, uuid, uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.record_isd_return(uuid, uuid, text, text, date, text, uuid) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.lock_an_isd(uuid, uuid, text) TO service_role;
GRANT EXECUTE ON FUNCTION public.issue_isd_documents(uuid, uuid, text, text, jsonb, jsonb, jsonb, uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.take_back_isd_documents(uuid, uuid, text, text, uuid, uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.record_isd_return(uuid, uuid, text, text, date, text, uuid) TO service_role;

COMMIT;
