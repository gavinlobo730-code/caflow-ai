-- Migration 915: the share count earnings per share needs (POST-C-151).
--
-- WHAT WAS WRONG
--
-- The Division I statement of profit and loss (Companies Act 2013, Schedule III, Part II) shows "Earnings per equity share: (1) Basic
-- (2) Diluted" at its foot. Nothing held the number of shares, so no per-share figure was shown.
--
-- WHAT THIS DOES
--
-- `client_equity_shares`: one row per company per financial year with the figures Accounting Standard 20 divides by and takes off,
-- as the CA states them: the weighted average number of equity shares (paragraph 15), their nominal value, the preference dividend
-- and any tax on it (paragraphs 11 and 13), and what potential equity shares would add (paragraphs 26 and 27). Whether there are any
-- is asked and NULL is "not said", never "none". Last year's count as restated for a bonus issue or a split (paragraph 44) is kept on
-- this year's row, so last year's own statement does not move.
--
-- WHO MAY TOUCH THE TABLE: the API alone; the row policies are the second lock.

BEGIN;
SELECT set_config('lock_timeout', '15s', true);

CREATE TABLE IF NOT EXISTS public.client_equity_shares (
  id            UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id       UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id     UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  financial_year                  TEXT        NOT NULL,
  weighted_average_shares         BIGINT      NOT NULL,
  nominal_value_paise             BIGINT      NOT NULL,
  preference_dividend_paise       BIGINT      NOT NULL,
  has_potential_shares            BOOLEAN,
  potential_shares                BIGINT,
  potential_shares_earnings_paise BIGINT,
  prior_weighted_average_shares   BIGINT,
  prior_potential_shares          BIGINT,
  note                            TEXT,
  recorded_by                     UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at                      TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at                      TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT client_equity_shares_fy_label CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
  CONSTRAINT client_equity_shares_counts CHECK (
    weighted_average_shares > 0 AND nominal_value_paise > 0 AND preference_dividend_paise >= 0
    AND coalesce(prior_weighted_average_shares, 1) > 0 AND coalesce(prior_potential_shares, 0) >= 0),
  CONSTRAINT client_equity_shares_potential_shares CHECK (
    CASE WHEN has_potential_shares THEN coalesce(potential_shares, 0) > 0 AND potential_shares_earnings_paise IS NOT NULL
         ELSE num_nonnulls(potential_shares, potential_shares_earnings_paise) = 0 END),
  CONSTRAINT client_equity_shares_note CHECK (char_length(coalesce(note, '')) <= 500),
  CONSTRAINT client_equity_shares_one_per_year UNIQUE (client_id, financial_year)
);

COMMENT ON TABLE public.client_equity_shares IS
  'POST-C-151, migration 915. What a company states for its earnings per share for one financial year (Accounting Standard 20; Schedule III, '
  'Part II). potential_shares_earnings_paise is signed: what conversion would add to the year''s earnings after tax. '
  'prior_* are last year''s counts as restated for this year''s statement, where a bonus issue or a split changed them.';

CREATE INDEX IF NOT EXISTS idx_client_equity_shares_client
  ON public.client_equity_shares (firm_id, client_id, financial_year);

ALTER TABLE public.client_equity_shares ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS "client_equity_shares_firm_isolation" ON public.client_equity_shares;
CREATE POLICY "client_equity_shares_firm_isolation" ON public.client_equity_shares
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

DROP POLICY IF EXISTS "client_equity_shares_assignment_scope" ON public.client_equity_shares;
CREATE POLICY "client_equity_shares_assignment_scope" ON public.client_equity_shares
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                        OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));

DROP POLICY IF EXISTS "client_equity_shares_internal_partner_only" ON public.client_equity_shares;
CREATE POLICY "client_equity_shares_internal_partner_only" ON public.client_equity_shares
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
              OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);

DROP POLICY IF EXISTS "client_equity_shares_ro_insert" ON public.client_equity_shares;
CREATE POLICY "client_equity_shares_ro_insert" ON public.client_equity_shares
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_equity_shares_ro_update" ON public.client_equity_shares;
CREATE POLICY "client_equity_shares_ro_update" ON public.client_equity_shares
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "client_equity_shares_ro_delete" ON public.client_equity_shares;
CREATE POLICY "client_equity_shares_ro_delete" ON public.client_equity_shares
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));

REVOKE ALL ON public.client_equity_shares FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.client_equity_shares TO service_role;

DO $$
BEGIN
    PERFORM public.guard_client_firm('public.client_equity_shares');
    PERFORM public.guard_member_firm('public.client_equity_shares');
END $$;

COMMIT;
