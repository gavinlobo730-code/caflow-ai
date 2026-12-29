-- 987_expense_claims_and_flexible_benefits.sql
--
-- WHAT IS WRONG
--     What an employee spends on the employer's work could only be typed by the practice as a one-time payment: nobody could ask for it, no bill was kept, nobody was
--     recorded as having approved it, and rule 3(7)(v) of the Income-tax Rules 1962 (rule 15, Table IV, of the 2026 Rules) leaves such a payment out of salary only
--     where the employer keeps "complete details" of it and gives a certificate. A flexible benefit, a yearly sum the employee draws against bills, had no place at all.
--
-- WHAT THIS DOES
--   1. payroll_claim_kinds: what a client's staff may claim for, with what each is in law, its limits, whether it needs a bill, and whether it comes out of the
--      person's flexible benefit. The three answers (provident fund, ESI, tax) are kept as the CA saved them.
--   2. payroll_claims: each claim with the day the money was spent, the bill, who approved how much of it, and the payroll month that pays it.
--   3. payroll_flexible_plans: a person's flexible benefit for a year, how they divided it among the kinds, and the month that pays what they did not claim.
--
-- Written by the API alone, after it has asked who is calling. No payroll figure changes until a client has a kind and a claim is approved.

BEGIN;

CREATE TABLE IF NOT EXISTS public.payroll_claim_kinds (
  id                UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id           UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id         UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  name              TEXT        NOT NULL,
  -- What it is in law: `domain/payroll/claims.NATURES`.
  nature            TEXT        NOT NULL,
  pf_wages          BOOLEAN     NOT NULL,
  esi_wages         BOOLEAN     NOT NULL,
  -- Under which tax regime it is left out of salary: both, the old one only, or neither.
  tax_free          TEXT        NOT NULL,
  is_flexible       BOOLEAN     NOT NULL DEFAULT FALSE,
  needs_bill        BOOLEAN     NOT NULL DEFAULT TRUE,
  month_limit_paise BIGINT,
  year_limit_paise  BIGINT,
  is_active         BOOLEAN     NOT NULL DEFAULT TRUE,
  created_by        UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  updated_by        UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT payroll_claim_kinds_name CHECK (char_length(btrim(name)) BETWEEN 2 AND 60),
  CONSTRAINT payroll_claim_kinds_nature CHECK (nature IN ('work', 'tour', 'daily', 'conveyance', 'helper', 'academic', 'uniform', 'telephone', 'other')),
  CONSTRAINT payroll_claim_kinds_tax CHECK (tax_free IN ('both', 'old', 'none')),
  CONSTRAINT payroll_claim_kinds_limits CHECK (coalesce(month_limit_paise, 1) > 0 AND coalesce(year_limit_paise, 1) > 0)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_payroll_claim_kinds_name ON public.payroll_claim_kinds (client_id, lower(btrim(name)));

CREATE TABLE IF NOT EXISTS public.payroll_claims (
  id                     UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id                UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id              UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  employee_id            UUID        NOT NULL REFERENCES public.payroll_employees(id) ON DELETE CASCADE,
  -- A kind with a claim is switched off, never removed.
  kind_id                UUID        NOT NULL REFERENCES public.payroll_claim_kinds(id),
  spent_on               DATE        NOT NULL,
  what                   TEXT        NOT NULL,
  amount_paise           BIGINT      NOT NULL,
  -- The bill: where the private file is, and what it was called. NULL where the kind needs none.
  bill_path              TEXT,
  bill_name              TEXT,
  status                 TEXT        NOT NULL DEFAULT 'asked',
  approved_paise         BIGINT,
  -- The payroll month, YYYY-MM, that pays it.
  pay_month              TEXT,
  asked_by_employee      BOOLEAN     NOT NULL DEFAULT FALSE,
  decided_by             UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  decided_by_employee_id UUID        REFERENCES public.payroll_employees(id) ON DELETE SET NULL,
  decided_at             TIMESTAMPTZ,
  decision_note          TEXT,
  updated_by             UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at             TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT payroll_claims_status CHECK (status IN ('asked', 'approved', 'refused', 'withdrawn', 'cancelled')),
  CONSTRAINT payroll_claims_amount CHECK (amount_paise > 0 AND (approved_paise IS NULL OR approved_paise BETWEEN 1 AND amount_paise)),
  CONSTRAINT payroll_claims_words CHECK (char_length(btrim(what)) BETWEEN 1 AND 300 AND char_length(coalesce(decision_note, '')) <= 500),
  CONSTRAINT payroll_claims_month CHECK (pay_month IS NULL OR pay_month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
  CONSTRAINT payroll_claims_approved CHECK (status <> 'approved' OR (approved_paise IS NOT NULL AND pay_month IS NOT NULL)),
  CONSTRAINT payroll_claims_decided CHECK (status IN ('asked', 'withdrawn') OR decided_at IS NOT NULL),
  CONSTRAINT payroll_claims_bill CHECK ((bill_path IS NULL) = (bill_name IS NULL))
);
CREATE INDEX IF NOT EXISTS idx_payroll_claims_client ON public.payroll_claims (firm_id, client_id, spent_on DESC);
CREATE INDEX IF NOT EXISTS idx_payroll_claims_month ON public.payroll_claims (client_id, pay_month) WHERE status = 'approved';
CREATE INDEX IF NOT EXISTS idx_payroll_claims_employee ON public.payroll_claims (employee_id, spent_on);
CREATE INDEX IF NOT EXISTS idx_payroll_claims_kind ON public.payroll_claims (kind_id);

CREATE TABLE IF NOT EXISTS public.payroll_flexible_plans (
  id             UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id        UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id      UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  employee_id    UUID        NOT NULL REFERENCES public.payroll_employees(id) ON DELETE CASCADE,
  financial_year TEXT        NOT NULL,
  total_paise    BIGINT      NOT NULL,
  -- {kind id: paise}: how the person divided it. The part under no kind can be claimed under none and is paid with what is left.
  choices        JSONB       NOT NULL DEFAULT '{}'::jsonb,
  -- The last day the person may choose or change it in the portal. NULL: only the practice does.
  choose_by      DATE,
  chosen_at      TIMESTAMPTZ,
  -- The payroll month that pays what was not claimed, and how much that was.
  payout_month   TEXT,
  payout_paise   BIGINT,
  updated_by     UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT payroll_flexible_plans_year CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
  CONSTRAINT payroll_flexible_plans_total CHECK (total_paise > 0),
  CONSTRAINT payroll_flexible_plans_choices CHECK (jsonb_typeof(choices) = 'object'),
  CONSTRAINT payroll_flexible_plans_payout CHECK ((payout_month IS NULL) = (payout_paise IS NULL)
    AND (payout_month IS NULL OR (payout_month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$' AND payout_paise BETWEEN 1 AND total_paise))),
  CONSTRAINT payroll_flexible_plans_one_a_year UNIQUE (employee_id, financial_year)
);
CREATE INDEX IF NOT EXISTS idx_payroll_flexible_plans_client ON public.payroll_flexible_plans (firm_id, client_id, financial_year);

COMMENT ON TABLE public.payroll_claim_kinds IS 'POST-B-149, migration 987. What a client''s staff may claim for, and what each kind is in law.';
COMMENT ON TABLE public.payroll_claims IS 'POST-B-149, migration 987. Money an employee spent and asked for: the bill, who approved how much, and the payroll month that pays it.';
COMMENT ON TABLE public.payroll_flexible_plans IS 'POST-B-149, migration 987. A person''s flexible benefit for a year, how they divided it, and the month that pays what was not claimed.';

ALTER TABLE public.payroll_claim_kinds ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "payroll_claim_kinds_firm_isolation" ON public.payroll_claim_kinds;
CREATE POLICY "payroll_claim_kinds_firm_isolation" ON public.payroll_claim_kinds
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "payroll_claim_kinds_assignment_scope" ON public.payroll_claim_kinds;
CREATE POLICY "payroll_claim_kinds_assignment_scope" ON public.payroll_claim_kinds
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "payroll_claim_kinds_internal_partner_only" ON public.payroll_claim_kinds;
CREATE POLICY "payroll_claim_kinds_internal_partner_only" ON public.payroll_claim_kinds
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "payroll_claim_kinds_ro_insert" ON public.payroll_claim_kinds;
CREATE POLICY "payroll_claim_kinds_ro_insert" ON public.payroll_claim_kinds
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_claim_kinds_ro_update" ON public.payroll_claim_kinds;
CREATE POLICY "payroll_claim_kinds_ro_update" ON public.payroll_claim_kinds
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_claim_kinds_ro_delete" ON public.payroll_claim_kinds;
CREATE POLICY "payroll_claim_kinds_ro_delete" ON public.payroll_claim_kinds
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.payroll_claim_kinds FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.payroll_claim_kinds TO service_role;

ALTER TABLE public.payroll_claims ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "payroll_claims_firm_isolation" ON public.payroll_claims;
CREATE POLICY "payroll_claims_firm_isolation" ON public.payroll_claims
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "payroll_claims_assignment_scope" ON public.payroll_claims;
CREATE POLICY "payroll_claims_assignment_scope" ON public.payroll_claims
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "payroll_claims_internal_partner_only" ON public.payroll_claims;
CREATE POLICY "payroll_claims_internal_partner_only" ON public.payroll_claims
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "payroll_claims_ro_insert" ON public.payroll_claims;
CREATE POLICY "payroll_claims_ro_insert" ON public.payroll_claims
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_claims_ro_update" ON public.payroll_claims;
CREATE POLICY "payroll_claims_ro_update" ON public.payroll_claims
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_claims_ro_delete" ON public.payroll_claims;
CREATE POLICY "payroll_claims_ro_delete" ON public.payroll_claims
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.payroll_claims FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.payroll_claims TO service_role;

ALTER TABLE public.payroll_flexible_plans ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "payroll_flexible_plans_firm_isolation" ON public.payroll_flexible_plans;
CREATE POLICY "payroll_flexible_plans_firm_isolation" ON public.payroll_flexible_plans
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "payroll_flexible_plans_assignment_scope" ON public.payroll_flexible_plans;
CREATE POLICY "payroll_flexible_plans_assignment_scope" ON public.payroll_flexible_plans
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "payroll_flexible_plans_internal_partner_only" ON public.payroll_flexible_plans;
CREATE POLICY "payroll_flexible_plans_internal_partner_only" ON public.payroll_flexible_plans
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "payroll_flexible_plans_ro_insert" ON public.payroll_flexible_plans;
CREATE POLICY "payroll_flexible_plans_ro_insert" ON public.payroll_flexible_plans
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_flexible_plans_ro_update" ON public.payroll_flexible_plans;
CREATE POLICY "payroll_flexible_plans_ro_update" ON public.payroll_flexible_plans
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_flexible_plans_ro_delete" ON public.payroll_flexible_plans;
CREATE POLICY "payroll_flexible_plans_ro_delete" ON public.payroll_flexible_plans
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.payroll_flexible_plans FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.payroll_flexible_plans TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.payroll_claim_kinds');
    PERFORM public.guard_member_firm('public.payroll_claim_kinds');
    PERFORM public.guard_client_firm('public.payroll_claims');
    PERFORM public.guard_member_firm('public.payroll_claims');
    PERFORM public.guard_client_firm('public.payroll_flexible_plans');
    PERFORM public.guard_member_firm('public.payroll_flexible_plans');
END $$;

COMMIT;
