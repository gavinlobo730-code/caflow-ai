-- 963: a firm records another State's Labour Welfare Fund off the notification it read (POST-B-159).
--
-- WHAT WAS MISSING. Payroll takes the Labour Welfare Fund in Maharashtra and Karnataka, whose Acts have been read (migration 947). Fourteen more States and union
-- territories levy one, each by its own notification, and an employee in any of them was a named gap on every run with no remedy but outside this product. The owner
-- decided on 1-12-2026 that a firm may record the amounts, as it already does for professional tax (`firm_pt_slabs`, migration 327).
--
-- WHAT THIS ADDS. `firm_lwf_amounts`: one row a State and a day its amounts began, with the months whose last day the State counts the staff on, the last day the
-- money is paid by, who the Act reaches and leaves out, and the notification it came from. Only a fixed sum can be recorded; a State that charges a share of the
-- wages stays a gap. A row for Maharashtra or Karnataka is refused by the API and would be ignored by the rule (`domain/payroll/lwf_recorded.py`).
--
-- THE TABLE IS THE API'S ALONE, as every payroll table has been since migration 549. The policy is the second lock.
--
-- Idempotent. Reversible: the rollback drops the table, and with it only what a firm typed into it.

BEGIN;

CREATE TABLE IF NOT EXISTS public.firm_lwf_amounts (
  id                     UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id                UUID        NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
  state                  TEXT        NOT NULL,
  effective_from         DATE        NOT NULL,
  employee_paise         BIGINT      NOT NULL,
  employer_paise         BIGINT      NOT NULL,
  -- The months whose last day everybody on the register is counted on.
  count_months           INTEGER[]   NOT NULL,
  -- The last day the money is paid by: this many months after the count, on this day.
  pay_by_months          INTEGER     NOT NULL,
  pay_by_day             INTEGER     NOT NULL,
  -- Who the Act reaches, in its own words, and from how many people a shop or an ordinary business is reached.
  establishment          TEXT        NOT NULL,
  from_people            INTEGER     NOT NULL DEFAULT 1,
  leaves_out             TEXT[]      NOT NULL DEFAULT '{}',
  notification_reference TEXT        NOT NULL,
  notification_date      DATE        NOT NULL,
  note                   TEXT,
  recorded_by            UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT firm_lwf_amounts_state CHECK (state ~ '^[A-Z]{2}$'),
  CONSTRAINT firm_lwf_amounts_sums CHECK (employee_paise >= 0 AND employer_paise >= 0 AND employee_paise + employer_paise > 0),
  CONSTRAINT firm_lwf_amounts_months CHECK (cardinality(count_months) BETWEEN 1 AND 12 AND 1 <= ALL (count_months) AND 12 >= ALL (count_months)
                                            AND array_position(count_months, NULL) IS NULL),
  CONSTRAINT firm_lwf_amounts_pay_by CHECK (pay_by_months BETWEEN 0 AND 11 AND pay_by_day BETWEEN 1 AND 31),
  CONSTRAINT firm_lwf_amounts_people CHECK (from_people BETWEEN 1 AND 1000),
  CONSTRAINT firm_lwf_amounts_leaves_out CHECK (leaves_out <@ ARRAY['manager', 'supervisor', 'apprentice', 'other_work']::text[]),
  CONSTRAINT firm_lwf_amounts_words CHECK (length(btrim(establishment)) BETWEEN 1 AND 600 AND length(btrim(notification_reference)) BETWEEN 1 AND 200
                                           AND length(coalesce(note, '')) <= 500),
  CONSTRAINT firm_lwf_amounts_one_a_day UNIQUE (firm_id, state, effective_from)
);

COMMENT ON TABLE public.firm_lwf_amounts IS
  'POST-B-159, migration 963. A State''s Labour Welfare Fund as the firm read it: the fixed sums, the months counted, the pay-by day and the notification. '
  'Read by domain/payroll/lwf_recorded.py beside the two Acts held in code; written by the API only.';

ALTER TABLE public.firm_lwf_amounts ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "firm_lwf_amounts_firm_isolation" ON public.firm_lwf_amounts;
CREATE POLICY "firm_lwf_amounts_firm_isolation" ON public.firm_lwf_amounts
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));

REVOKE ALL ON public.firm_lwf_amounts FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.firm_lwf_amounts TO service_role;

DO $$
BEGIN
    PERFORM public.guard_member_firm('public.firm_lwf_amounts');
END $$;

COMMIT;
