-- Migration 979: what a client owes its staff in gratuity at a year end, and the entry that says so in its books (POST-B-163).
--
-- WHAT WAS MISSING
--
-- Payroll could work out each person's gratuity and no year end carried any of it: there was no ledger for it, no entry, and nothing on the checklist said it was
-- missing. Accounting Standard 15 (Companies (Accounting Standards) Rules, 2021) makes it a liability of every year the staff work.
--
-- WHAT THIS DOES
--
-- 1. `gratuity_provisions`: one answer a client a financial year. An actuary's figure with who made it and when, the product's own figure, or that none is made and
--    why. It keeps what the ledger held at the time and the entry that follows, and points at the year-end adjustment that carries it.
-- 2. The two ledgers the entry is between, 'Provision for Gratuity' and 'Gratuity Expense', added to every chart that has none.
-- 3. `clients_with_staff_at_a_year_end`: for the firm's dashboard and its risk register, how many people each client had on the payroll on the last day of a year,
--    for the clients whose year was kept here (a year end opened for it, or payroll run in it). One row a client, so the dashboard reads no employees.
--    `services/gratuity_provision_service` holds the same rule in Python for a run with no database, and a test holds the two equal.
--
-- WHO MAY TOUCH THE TABLE: the API alone. The figure is the sum of what named people earn.
--
-- NOTHING IS POSTED BY THIS FILE, and no existing year end changes.

BEGIN;

CREATE TABLE IF NOT EXISTS public.gratuity_provisions (
  id                UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id           UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id         UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  financial_year    TEXT        NOT NULL,
  basis             TEXT        NOT NULL,
  -- What is owed for service up to the last day of the year, and what a gratuity fund or an insurer holds towards it.
  obligation_paise  BIGINT,
  fund_paise        BIGINT      NOT NULL DEFAULT 0,
  -- What the ledger said when this was recorded, and the entry that takes it to what is owed (negative takes a provision back).
  ledger_paise      BIGINT,
  entry_paise       BIGINT,
  -- The product's own figure only: how many people, and how much of it would be payable if they all left that day.
  people            INTEGER,
  payable_now_paise BIGINT,
  valued_by         TEXT,
  valued_on         DATE,
  reason            TEXT,
  adjustment_id     UUID        REFERENCES public.year_end_adjustments(id) ON DELETE SET NULL,
  recorded_by       UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT gratuity_provisions_one_a_year UNIQUE (client_id, financial_year),
  CONSTRAINT gratuity_provisions_year CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
  CONSTRAINT gratuity_provisions_basis CHECK (basis IN ('actuary', 'formula', 'not_provided')),
  CONSTRAINT gratuity_provisions_a_reason_or_a_figure CHECK (
    CASE WHEN basis = 'not_provided'
         THEN btrim(coalesce(reason, '')) <> '' AND num_nonnulls(obligation_paise, ledger_paise, entry_paise, adjustment_id) = 0 AND fund_paise = 0
         ELSE num_nonnulls(obligation_paise, ledger_paise, entry_paise) = 3 AND obligation_paise >= 0 AND fund_paise >= 0 END),
  CONSTRAINT gratuity_provisions_an_actuary_is_named CHECK (basis <> 'actuary' OR (btrim(coalesce(valued_by, '')) <> '' AND valued_on IS NOT NULL)),
  CONSTRAINT gratuity_provisions_entry_is_the_difference CHECK (basis = 'not_provided' OR entry_paise = greatest(obligation_paise - fund_paise, 0) - ledger_paise),
  CONSTRAINT gratuity_provisions_words CHECK (char_length(coalesce(reason, '')) <= 500 AND char_length(coalesce(valued_by, '')) <= 200)
);

COMMENT ON TABLE public.gratuity_provisions IS
  'POST-B-163, migration 979. One answer a client a financial year on gratuity owed to its staff (AS 15): an actuary''s figure, the product''s own, or none and why. '
  'The entry is the year-end adjustment it points at; the year is not finalised while it is neither posted nor answered.';

CREATE INDEX IF NOT EXISTS idx_gratuity_provisions_client ON public.gratuity_provisions (firm_id, client_id);
CREATE INDEX IF NOT EXISTS idx_gratuity_provisions_adjustment ON public.gratuity_provisions (adjustment_id);

ALTER TABLE public.gratuity_provisions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "gratuity_provisions_firm_isolation" ON public.gratuity_provisions;
CREATE POLICY "gratuity_provisions_firm_isolation" ON public.gratuity_provisions
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "gratuity_provisions_assignment_scope" ON public.gratuity_provisions;
CREATE POLICY "gratuity_provisions_assignment_scope" ON public.gratuity_provisions
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "gratuity_provisions_internal_partner_only" ON public.gratuity_provisions;
CREATE POLICY "gratuity_provisions_internal_partner_only" ON public.gratuity_provisions
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "gratuity_provisions_ro_insert" ON public.gratuity_provisions;
CREATE POLICY "gratuity_provisions_ro_insert" ON public.gratuity_provisions
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gratuity_provisions_ro_update" ON public.gratuity_provisions;
CREATE POLICY "gratuity_provisions_ro_update" ON public.gratuity_provisions
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "gratuity_provisions_ro_delete" ON public.gratuity_provisions;
CREATE POLICY "gratuity_provisions_ro_delete" ON public.gratuity_provisions
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.gratuity_provisions FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.gratuity_provisions TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.gratuity_provisions');
    PERFORM public.guard_member_firm('public.gratuity_provisions');
END $$;

CREATE OR REPLACE FUNCTION public.clients_with_staff_at_a_year_end(p_firm_id uuid, p_financial_year text, p_client_ids uuid[] DEFAULT NULL)
RETURNS TABLE(client_id uuid, people integer)
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = public
AS $$
  WITH y AS (SELECT make_date(left(p_financial_year, 4)::int, 4, 1) AS starts, make_date(left(p_financial_year, 4)::int + 1, 3, 31) AS ends),
  kept_here AS (
    SELECT e.client_id FROM year_end_engagements e WHERE e.firm_id = p_firm_id AND e.financial_year = p_financial_year
    UNION
    SELECT r.client_id FROM payroll_runs r, y WHERE r.firm_id = p_firm_id AND r.month BETWEEN to_char(y.starts, 'YYYY-MM') AND to_char(y.ends, 'YYYY-MM'))
  SELECT p.client_id, count(*)::int
    FROM payroll_employees p
   CROSS JOIN y
    LEFT JOIN LATERAL (SELECT max(s.leaving_date) AS leaving_date FROM payroll_settlements s
                        WHERE s.firm_id = p_firm_id AND s.employee_id = p.id AND s.later_payment_on IS NULL) s ON TRUE
   WHERE p.firm_id = p_firm_id
     AND p.client_id IN (SELECT k.client_id FROM kept_here k)
     AND (p_client_ids IS NULL OR p.client_id = ANY (p_client_ids))
     AND (p.joining_date IS NULL OR p.joining_date <= y.ends)
     AND CASE WHEN s.leaving_date IS NOT NULL THEN s.leaving_date > y.ends ELSE coalesce(p.status, 'active') = 'active' END
   GROUP BY p.client_id;
$$;

REVOKE ALL ON FUNCTION public.clients_with_staff_at_a_year_end(uuid, text, uuid[]) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.clients_with_staff_at_a_year_end(uuid, text, uuid[]) TO service_role;

INSERT INTO public.chart_of_accounts
  (firm_id, client_id, account_code, account_name, account_type, account_subtype, is_active, system_account_key)
SELECT DISTINCT c.firm_id, NULL::uuid,
       CASE WHEN EXISTS (SELECT 1 FROM public.chart_of_accounts x WHERE x.firm_id = c.firm_id AND x.account_code = l.code) THEN l.code || '-GRAT' ELSE l.code END,
       l.name, l.type, l.subtype, TRUE, l.key
  FROM public.chart_of_accounts c
 CROSS JOIN (VALUES ('2014', 'Provision for Gratuity', 'Liability', 'Long-term Provisions', 'payroll_gratuity_provision', '%Provision for Gratuity%'),
                    ('5017', 'Gratuity Expense', 'Expense', 'Employee Benefits', 'payroll_gratuity_expense', '%Gratuity Expense%')) AS l(code, name, type, subtype, key, pattern)
 WHERE c.client_id IS NULL
   AND NOT EXISTS (SELECT 1 FROM public.chart_of_accounts r
                    WHERE r.firm_id = c.firm_id AND r.client_id IS NULL
                      AND (r.system_account_key = l.key OR r.account_name ILIKE l.pattern))
ON CONFLICT DO NOTHING;

COMMIT;
