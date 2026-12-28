-- Migration 973: a filed GSTR-1 closes a month to the documents it reports, and not to those only the GSTR-3B carries (POST-A-963).
--
-- WHAT WAS WRONG. `period_lock_reason` (267, 361) refuses a document dated in a month for which ANY return is filed. GSTR-1 is due on the 11th and reports outward supplies
-- (CGST Act section 37, rule 59); GSTR-2B is made available on the 14th and GSTR-3B, which claims the credit on purchases, is due on the 20th. So from the day the GSTR-1 was
-- recorded as filed the product refused that month's purchase bills, bills of entry, purchase returns and assets bought, in exactly the days a CA matches GSTR-2B and enters
-- what was missed. No figure in the GSTR-1 comes from any of them.
--
-- WHAT THIS DOES. One more question, asked by those documents alone: `period_lock_reason_gstr3b`. The deliberate closures (`period_closure_reason`, 361) as before, then a filed
-- return that carries the document: any recorded filing but the GSTR-1. `period_lock_reason` is untouched, and is still what a sales document and a manual journal ask.
--
-- Read-only function, no table. Idempotent. Rollback: 973_..._rollback.sql (the API that asks it is rolled back first).

BEGIN;

CREATE OR REPLACE FUNCTION public.period_lock_reason_gstr3b(
    p_firm   uuid,
    p_client uuid,
    p_date   date
) RETURNS TEXT LANGUAGE plpgsql STABLE
SET search_path = public, pg_catalog AS $$
DECLARE
    v_reason  text;
    v_filing  record;
BEGIN
    IF p_date IS NULL THEN
        RETURN NULL;
    END IF;

    v_reason := public.period_closure_reason(p_firm, p_client, p_date);
    IF v_reason IS NOT NULL THEN
        RETURN v_reason;
    END IF;

    SELECT filing_type, filed_date INTO v_filing
      FROM public.filings
     WHERE client_id = p_client
       AND deleted_at IS NULL
       AND filed_date IS NOT NULL
       AND filing_type IS DISTINCT FROM 'GSTR-1'
       AND p_date BETWEEN period_start AND period_end
     ORDER BY filed_date
     LIMIT 1;
    IF FOUND THEN
        RETURN v_filing.filing_type || ' covering this date was filed on '
               || to_char(v_filing.filed_date, 'DD Mon YYYY')
               || '. Correct it with a reversal and an amendment in the next return.';
    END IF;

    RETURN NULL;
END;
$$;

COMMENT ON FUNCTION public.period_lock_reason_gstr3b(uuid, uuid, date) IS
    'POST-A-963, migration 973. Is this date open to a document that only the GSTR-3B carries (a purchase bill, a bill of entry, a purchase return, an asset bought or '
    'sold, a credit reversed)? The closures, then any filed return but the GSTR-1, which reports outward supplies and none of these. The twin is '
    'services/period_lock_service.gstr3b_reason_from_tables, pinned by tests/test_period_lock_reason_parity_pg.py.';

REVOKE ALL ON FUNCTION public.period_lock_reason_gstr3b(uuid, uuid, date) FROM PUBLIC, anon;
GRANT EXECUTE ON FUNCTION public.period_lock_reason_gstr3b(uuid, uuid, date) TO authenticated, service_role;

COMMIT;
