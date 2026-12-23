-- Migration 874: what a payment is, for the payment code on a TDS statement (ledger POST-B-133), and what a supplier was credited earlier in
-- the year, before the client's books came here (POST-B-139).
--
-- WHY
--   From 01-04-2026 each row of Form 138, 140 and 144 carries a payment code (Annexure 2 of Protean's file format, stored under
--   docs/compliance/sources/protean/). Under s.194A, s.194J(b), s.194B, s.194R and s.194S the code turns on what the payment is, which
--   nothing recorded, so those rows had none. A supplier already records s.194A's (interest_threshold_class, migration 454).
--   The limits of s.194C and its neighbours are measured on what was credited to one person in the financial year. A client whose books came
--   here part-way through the year could not say what each supplier had been credited before that, so a limit already crossed read as not
--   crossed and the first bills here withheld nothing.
--
-- WHAT THIS DOES
--   1. vendors.tds_payment_kind: what the client pays this supplier for under s.194J(b): a professional fee, a sum for not competing, or a
--      royalty. NULL is nobody has said.
--   2. tds_deductions.payment_kind: the same fact, for every section it matters to, on a deduction typed on the TDS screen.
--      `domain/tds/payment_kind.py` says which kinds a section has and which code each takes.
--   3. vendor_tds_carried_in: one row for each supplier, section and financial year with what was credited and withheld up to a day the CA names. It is
--      counted in the supplier's year (`services/vendor_tds.aggregate_so_far`) and is on no statement: the tax on it was reported from where
--      the books were kept then.
--
-- SECURITY
--   No signed-in session holds a privilege on the table: the API uses its privileged client, naming the firm and the client, after the route has
--   asked whether the caller may see the client. The policies are the second lock, and the shared guards refuse another client's supplier.
--
-- NO BACKFILL AND NO STORED ROW CHANGES. SAFE TO RE-RUN. Reversible: 874_..._rollback.sql.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.vendors ADD COLUMN IF NOT EXISTS tds_payment_kind TEXT;
ALTER TABLE public.vendors DROP CONSTRAINT IF EXISTS vendors_tds_payment_kind_check;
ALTER TABLE public.vendors ADD CONSTRAINT vendors_tds_payment_kind_check
  CHECK (tds_payment_kind IS NULL OR tds_payment_kind IN ('professional_fee', 'not_to_compete', 'royalty')) NOT VALID;
ALTER TABLE public.vendors VALIDATE CONSTRAINT vendors_tds_payment_kind_check;
COMMENT ON COLUMN public.vendors.tds_payment_kind IS
  'POST-B-133, migration 874. What this supplier is paid for under s.194J(b), which decides the payment code of its rows on a 2025-Act TDS '
  'statement. NULL = nobody has said. domain/tds/payment_kind.py is the authority.';

ALTER TABLE public.tds_deductions ADD COLUMN IF NOT EXISTS payment_kind TEXT;
ALTER TABLE public.tds_deductions DROP CONSTRAINT IF EXISTS tds_deductions_payment_kind_check;
ALTER TABLE public.tds_deductions ADD CONSTRAINT tds_deductions_payment_kind_check
  CHECK (payment_kind IS NULL OR payment_kind IN ('ordinary', 'bank_deposit', 'bank_deposit_senior', 'professional_fee', 'not_to_compete',
                                                  'royalty', 'in_money', 'in_kind')) NOT VALID;
ALTER TABLE public.tds_deductions VALIDATE CONSTRAINT tds_deductions_payment_kind_check;
COMMENT ON COLUMN public.tds_deductions.payment_kind IS
  'POST-B-133, migration 874. What a payment typed on the TDS screen is, as the CA stated it: it decides the payment code, and for interest '
  'the limit. NULL = nobody has said, and then the supplier''s own record is read. domain/tds/payment_kind.py is the authority.';

CREATE TABLE IF NOT EXISTS public.vendor_tds_carried_in (
  id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id         UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id       UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  vendor_id       UUID        NOT NULL REFERENCES public.vendors(id) ON DELETE CASCADE,
  financial_year  TEXT        NOT NULL,
  -- The 1961-Act key the registry uses, as every TDS table stores it.
  section         TEXT        NOT NULL,
  -- The taxable value credited or paid, excluding GST, as on a bill.
  credited_paise  BIGINT      NOT NULL,
  tds_paise       BIGINT      NOT NULL DEFAULT 0,
  -- The last day the two figures cover. A bill recorded here on or before it is in both.
  up_to           DATE        NOT NULL,
  note            TEXT,
  created_by      UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  updated_by      UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT vendor_tds_carried_in_one_a_section_a_year UNIQUE (client_id, vendor_id, financial_year, section),
  CONSTRAINT vendor_tds_carried_in_year_is_a_label CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
  CONSTRAINT vendor_tds_carried_in_figures_make_sense CHECK (credited_paise > 0 AND tds_paise >= 0 AND tds_paise <= credited_paise),
  CONSTRAINT vendor_tds_carried_in_day_is_in_the_year CHECK (
    up_to >= make_date(left(financial_year, 4)::int, 4, 1) AND up_to < make_date(left(financial_year, 4)::int + 1, 4, 1))
);

COMMENT ON TABLE public.vendor_tds_carried_in IS
  'POST-B-139, migration 874. What a client credited to a supplier, and withheld, earlier in the financial year than its books came here. '
  'Counted in the supplier''s year for the s.194 limits and on no statement. Read and written by the API''s privileged client alone.';

CREATE INDEX IF NOT EXISTS idx_vendor_tds_carried_in_firm ON public.vendor_tds_carried_in (firm_id, client_id, financial_year);
CREATE INDEX IF NOT EXISTS idx_vendor_tds_carried_in_vendor ON public.vendor_tds_carried_in (vendor_id);

ALTER TABLE public.vendor_tds_carried_in ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "vendor_tds_carried_in_firm_isolation" ON public.vendor_tds_carried_in;
CREATE POLICY "vendor_tds_carried_in_firm_isolation" ON public.vendor_tds_carried_in
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "vendor_tds_carried_in_assignment_scope" ON public.vendor_tds_carried_in;
CREATE POLICY "vendor_tds_carried_in_assignment_scope" ON public.vendor_tds_carried_in
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "vendor_tds_carried_in_internal_partner_only" ON public.vendor_tds_carried_in;
CREATE POLICY "vendor_tds_carried_in_internal_partner_only" ON public.vendor_tds_carried_in
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

-- A member made read-only on a client writes nothing in it (797), as on every table that asks the assignment scope.
DROP POLICY IF EXISTS "vendor_tds_carried_in_ro_insert" ON public.vendor_tds_carried_in;
CREATE POLICY "vendor_tds_carried_in_ro_insert" ON public.vendor_tds_carried_in
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "vendor_tds_carried_in_ro_update" ON public.vendor_tds_carried_in;
CREATE POLICY "vendor_tds_carried_in_ro_update" ON public.vendor_tds_carried_in
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "vendor_tds_carried_in_ro_delete" ON public.vendor_tds_carried_in;
CREATE POLICY "vendor_tds_carried_in_ro_delete" ON public.vendor_tds_carried_in
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.vendor_tds_carried_in FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.vendor_tds_carried_in TO service_role;

-- The two shared guards: the client is the firm's and the supplier the client's; the people named are members of the firm.
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.vendor_tds_carried_in');
    PERFORM public.guard_member_firm('public.vendor_tds_carried_in');
END;
$$;

COMMIT;
