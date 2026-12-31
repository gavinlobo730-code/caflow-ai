-- Migration 1010: the return of a non-resident taxable person, FORM GSTR-5, is kept as it was filed (ledger POST-A-966).
--
-- WHAT WAS MISSING
--     CGST Act s.39(5) gives a non-resident taxable person one return a month, in place of GSTR-1 and GSTR-3B. A registration of the kind could be recorded and its due date was on the calendar;
--     the return was not prepared, and a month's sales stayed open to change after it was filed.
--
-- WHAT THIS DOES
--   1. gstr5_returns: a month's return as recorded filed, with what it said (`tables`, for the screen), the sections behind it (`declared`, which a later month is compared with) and the credit it
--      left, which is the next month's opening. One a month for a registration.
--   2. record_gstr5_return: the row and the month's row in public.filings, which is what closes the period to new entries, in one transaction.
--   3. take_back_gstr5_return: both off again, for a filing recorded by mistake. The filings row stays while another registration of the client has its own return for the month.
--   Both refuse where a later month of the registration is recorded: it opened with what this one left.
--   4. The return's Table 3 is the month's bills of entry, and the two GST pairs that open the return could not read them: a member who may see GST and not the books would have been given the return
--      with its imports missing. The read rule of bills_of_entry (migration 958) takes both pairs.
--
-- WHAT IT DOES NOT DO: nothing is filed anywhere. A row says what the CA filed on the portal.

BEGIN;

CREATE TABLE IF NOT EXISTS public.gstr5_returns (
    id                       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id                  UUID NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    client_id                UUID NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
    gstin                    TEXT NOT NULL CHECK (gstin ~ '^[0-9]{2}[A-Z0-9]{13}$'),
    period                   TEXT NOT NULL CHECK (period ~ '^(0[1-9]|1[0-2])[0-9]{4}$'),
    filed_on                 DATE NOT NULL,
    arn                      TEXT NOT NULL CHECK (btrim(arn) <> ''),
    declared                 JSONB NOT NULL CHECK (jsonb_typeof(declared) = 'object'),
    tables                   JSONB NOT NULL CHECK (jsonb_typeof(tables) = 'object'),
    credit_left_igst_paise   BIGINT NOT NULL DEFAULT 0 CHECK (credit_left_igst_paise >= 0),
    credit_left_cess_paise   BIGINT NOT NULL DEFAULT 0 CHECK (credit_left_cess_paise >= 0),
    recorded_by              UUID REFERENCES public.users(id),
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (client_id, gstin, period)
);
CREATE INDEX IF NOT EXISTS idx_gstr5_returns_firm ON public.gstr5_returns (firm_id);

ALTER TABLE public.gstr5_returns ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "gstr5_returns_firm_isolation" ON public.gstr5_returns;
CREATE POLICY "gstr5_returns_firm_isolation" ON public.gstr5_returns
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "gstr5_returns_assignment_scope" ON public.gstr5_returns;
CREATE POLICY "gstr5_returns_assignment_scope" ON public.gstr5_returns
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "gstr5_returns_internal_partner_only" ON public.gstr5_returns;
CREATE POLICY "gstr5_returns_internal_partner_only" ON public.gstr5_returns
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "gstr5_returns_ro_insert" ON public.gstr5_returns;
CREATE POLICY "gstr5_returns_ro_insert" ON public.gstr5_returns
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gstr5_returns_ro_update" ON public.gstr5_returns;
CREATE POLICY "gstr5_returns_ro_update" ON public.gstr5_returns
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gstr5_returns_ro_delete" ON public.gstr5_returns;
CREATE POLICY "gstr5_returns_ro_delete" ON public.gstr5_returns
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.gstr5_returns FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.gstr5_returns TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.gstr5_returns');
    PERFORM public.guard_member_firm('public.gstr5_returns');
END $$;

DROP TRIGGER IF EXISTS gstr5_returns_name_their_registration ON public.gstr5_returns;
CREATE TRIGGER gstr5_returns_name_their_registration BEFORE INSERT ON public.gstr5_returns
    FOR EACH ROW EXECUTE FUNCTION public.a_row_names_its_clients_own_registrations('gstin');

-- MMYYYY is compared by year and then month, which is what the two halves turned round give.
CREATE OR REPLACE FUNCTION public.record_gstr5_return(p_firm_id uuid, p_client_id uuid, p_gstin text, p_period text, p_period_start date, p_period_end date, p_filed_on date, p_arn text,
                                                      p_declared jsonb, p_tables jsonb, p_credit_left_igst_paise bigint, p_credit_left_cess_paise bigint, p_tax_payable_paise bigint, p_by uuid)
RETURNS uuid
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $fn$
DECLARE
    made   uuid;
    v_live uuid;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM public.clients c WHERE c.id = p_client_id AND c.firm_id = p_firm_id) THEN
        RAISE EXCEPTION 'Client not found' USING ERRCODE = 'P0002';
    END IF;
    -- One at a time for the client: two registrations of one client share the month's filings row.
    PERFORM pg_advisory_xact_lock(hashtextextended('gstr5:' || p_client_id::text, 0));
    IF EXISTS (SELECT 1 FROM public.gstr5_returns r WHERE r.client_id = p_client_id AND r.gstin = p_gstin AND r.period = p_period) THEN
        RAISE EXCEPTION 'This month is already recorded as filed.' USING ERRCODE = '55000';
    END IF;
    IF EXISTS (SELECT 1 FROM public.gstr5_returns r WHERE r.client_id = p_client_id AND r.gstin = p_gstin
                  AND right(r.period, 4) || left(r.period, 2) > right(p_period, 4) || left(p_period, 2)) THEN
        RAISE EXCEPTION 'A later month of this registration is recorded. Take that record back first.' USING ERRCODE = '55000';
    END IF;
    INSERT INTO public.gstr5_returns (firm_id, client_id, gstin, period, filed_on, arn, declared, tables, credit_left_igst_paise, credit_left_cess_paise, recorded_by)
    VALUES (p_firm_id, p_client_id, p_gstin, p_period, p_filed_on, p_arn, p_declared, p_tables, p_credit_left_igst_paise, p_credit_left_cess_paise, p_by)
    RETURNING id INTO made;

    -- The row the period lock reads. One that was recorded from the compliance calendar first is this return's, and is filled in.
    SELECT f.id INTO v_live FROM public.filings f
     WHERE f.client_id = p_client_id AND f.filing_type = 'GSTR-5' AND f.period_start = p_period_start AND f.period_end = p_period_end AND f.deleted_at IS NULL
     ORDER BY f.created_at LIMIT 1 FOR UPDATE;
    IF v_live IS NULL THEN
        INSERT INTO public.filings (firm_id, client_id, filing_type, period_start, period_end, filed_date, acknowledgement_number, tax_payable_paise, status)
        VALUES (p_firm_id, p_client_id, 'GSTR-5', p_period_start, p_period_end, p_filed_on, p_arn, p_tax_payable_paise, 'filed');
    ELSE
        UPDATE public.filings SET filed_date = LEAST(filed_date, p_filed_on), acknowledgement_number = p_arn, tax_payable_paise = p_tax_payable_paise, status = 'filed' WHERE id = v_live;
    END IF;
    RETURN made;
END
$fn$;

CREATE OR REPLACE FUNCTION public.take_back_gstr5_return(p_firm_id uuid, p_client_id uuid, p_gstin text, p_period text, p_period_start date, p_period_end date)
RETURNS uuid
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, pg_temp
AS $fn$
DECLARE
    gone uuid;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('gstr5:' || p_client_id::text, 0));
    IF EXISTS (SELECT 1 FROM public.gstr5_returns r WHERE r.firm_id = p_firm_id AND r.client_id = p_client_id AND r.gstin = p_gstin
                  AND right(r.period, 4) || left(r.period, 2) > right(p_period, 4) || left(p_period, 2)) THEN
        RAISE EXCEPTION 'A later month of this registration is recorded. Take that record back first.' USING ERRCODE = '55000';
    END IF;
    DELETE FROM public.gstr5_returns r WHERE r.firm_id = p_firm_id AND r.client_id = p_client_id AND r.gstin = p_gstin AND r.period = p_period RETURNING r.id INTO gone;
    IF gone IS NULL THEN
        RAISE EXCEPTION 'This month is not recorded as filed.' USING ERRCODE = 'P0002';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM public.gstr5_returns r WHERE r.client_id = p_client_id AND r.period = p_period) THEN
        UPDATE public.filings SET deleted_at = now()
         WHERE firm_id = p_firm_id AND client_id = p_client_id AND filing_type = 'GSTR-5' AND period_start = p_period_start AND period_end = p_period_end AND deleted_at IS NULL;
    END IF;
    RETURN gone;
END
$fn$;

REVOKE ALL ON FUNCTION public.record_gstr5_return(uuid, uuid, text, text, date, date, date, text, jsonb, jsonb, bigint, bigint, bigint, uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.take_back_gstr5_return(uuid, uuid, text, text, date, date) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.record_gstr5_return(uuid, uuid, text, text, date, date, date, text, jsonb, jsonb, bigint, bigint, bigint, uuid) TO service_role;
GRANT EXECUTE ON FUNCTION public.take_back_gstr5_return(uuid, uuid, text, text, date, date) TO service_role;

DROP POLICY IF EXISTS bills_of_entry_read_tier ON public.bills_of_entry;
CREATE POLICY bills_of_entry_read_tier ON public.bills_of_entry AS RESTRICTIVE FOR SELECT TO authenticated
  USING ((SELECT public.my_permission('accounting', 'approve', 'Partner'))
      OR (SELECT public.my_permission('accounting', 'read', 'Executive'))
      OR (SELECT public.my_permission('accounting', 'write', 'Executive'))
      OR (SELECT public.my_permission('compliance_record', 'write', 'Executive'))
      OR (SELECT public.my_permission('firm', 'admin', 'Partner'))
      OR (SELECT public.my_permission('gst', 'read', 'Reviewer'))
      OR (SELECT public.my_permission('gst', 'approve', 'Manager'))
      OR (SELECT public.my_permission('gst', 'compute', 'Executive')));

COMMIT;
