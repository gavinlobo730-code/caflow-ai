-- Migration 981: leave has kinds, balances, requests and a holiday calendar (POST-B-154).
--
-- WHAT WAS MISSING
--
-- Leave was one hand-typed row of three numbers a year for each employee, and five day-counts a month on the attendance sheet. Nothing gave leave, carried it to the next
-- year or knew a holiday; an employee could not ask for it and nobody could approve it. A half day could not be recorded at all.
--
-- WHAT THIS DOES
--
-- 1. `payroll_leave_settings`: a client's weekly off and how many days its month is paid on.
-- 2. `payroll_leave_kinds`: the client's own kinds of leave, how each gives days, what is carried forward, and which column of the attendance sheet it is.
-- 3. `payroll_leave_holidays`: the client's holidays.
-- 4. `payroll_leave_openings`: what a person brought into a year. No row means nobody has said, which is not nil.
-- 5. `payroll_leave_requests`: what was asked for, by whom, and what was decided. Two live requests of one person never cover the same half day: the database asks, under
--    a lock, because two people can approve at once.
-- 6. `payroll_employees.reports_to_employee_id`: the colleague who decides this person's leave in the employee portal.
-- 7. The attendance sheet and the payslip take half days at work and on paid leave, and paid leave that is none of casual, sick and earned. Loss of pay stays whole.
--
-- Additive. No balance typed before this is changed or read as a policy.

BEGIN;

CREATE TABLE IF NOT EXISTS public.payroll_leave_settings (
  id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id     UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id   UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  -- 0 is Monday, 6 is Sunday.
  weekly_off  SMALLINT[]  NOT NULL DEFAULT ARRAY[6]::smallint[],
  -- NULL: the month's days that are neither a weekly off nor a holiday.
  month_days  SMALLINT,
  updated_by  UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT payroll_leave_settings_one_a_client UNIQUE (client_id),
  CONSTRAINT payroll_leave_settings_weekly_off CHECK (weekly_off <@ ARRAY[0,1,2,3,4,5,6]::smallint[] AND cardinality(weekly_off) <= 6),
  CONSTRAINT payroll_leave_settings_month_days CHECK (month_days IS NULL OR month_days BETWEEN 1 AND 28)
);
COMMENT ON TABLE public.payroll_leave_settings IS 'POST-B-154, migration 981. A client''s weekly off and the days its month is paid on.';

CREATE TABLE IF NOT EXISTS public.payroll_leave_kinds (
  id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id     UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id   UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  name        TEXT        NOT NULL,
  counts_as   TEXT        NOT NULL,
  gives       TEXT        NOT NULL,
  days        NUMERIC(5,2),
  work_days   SMALLINT,
  needs_days  SMALLINT,
  carries     BOOLEAN     NOT NULL DEFAULT FALSE,
  -- NULL with carries: no limit.
  carry_most  NUMERIC(4,1),
  half_days   BOOLEAN     NOT NULL DEFAULT TRUE,
  holidays_inside_count BOOLEAN NOT NULL DEFAULT FALSE,
  counts_as_worked BOOLEAN NOT NULL DEFAULT FALSE,
  paid_on_leaving  BOOLEAN NOT NULL DEFAULT FALSE,
  -- The first calendar year whose balance is kept here.
  from_year   SMALLINT    NOT NULL,
  is_active   BOOLEAN     NOT NULL DEFAULT TRUE,
  updated_by  UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT payroll_leave_kinds_name CHECK (char_length(name) BETWEEN 2 AND 60),
  CONSTRAINT payroll_leave_kinds_counts_as CHECK (counts_as IN ('casual', 'sick', 'earned', 'other', 'unpaid')),
  CONSTRAINT payroll_leave_kinds_from_year CHECK (from_year BETWEEN 2000 AND 2100),
  CONSTRAINT payroll_leave_kinds_gives CHECK (coalesce(CASE gives
    WHEN 'none'  THEN days IS NULL AND work_days IS NULL
    WHEN 'year'  THEN days > 0 AND days <= 366 AND work_days IS NULL
    WHEN 'month' THEN days > 0 AND days <= 31 AND work_days IS NULL
    WHEN 'work'  THEN days IS NULL AND work_days BETWEEN 1 AND 366 AND needs_days BETWEEN 0 AND 366
    ELSE FALSE END, FALSE)),
  CONSTRAINT payroll_leave_kinds_unpaid_has_no_balance CHECK (counts_as <> 'unpaid' OR gives = 'none'),
  CONSTRAINT payroll_leave_kinds_carry CHECK (carry_most IS NULL OR (carries AND carry_most > 0 AND carry_most <= 366 AND carry_most * 2 = floor(carry_most * 2)))
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_payroll_leave_kinds_name ON public.payroll_leave_kinds (firm_id, client_id, lower(name));
COMMENT ON TABLE public.payroll_leave_kinds IS
  'POST-B-154, migration 981. A client''s own kinds of leave: how each gives days, what is carried to the next year and which column of the attendance sheet it is.';

CREATE TABLE IF NOT EXISTS public.payroll_leave_holidays (
  id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id     UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id   UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  on_date     DATE        NOT NULL,
  name        TEXT        NOT NULL,
  updated_by  UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT payroll_leave_holidays_name CHECK (char_length(name) BETWEEN 1 AND 80),
  CONSTRAINT payroll_leave_holidays_one_a_day UNIQUE (client_id, on_date)
);
COMMENT ON TABLE public.payroll_leave_holidays IS 'POST-B-154, migration 981. A client''s holidays: a day of leave is never counted on one.';

CREATE TABLE IF NOT EXISTS public.payroll_leave_openings (
  id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id     UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id   UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  employee_id UUID        NOT NULL REFERENCES public.payroll_employees(id) ON DELETE CASCADE,
  kind_id     UUID        NOT NULL REFERENCES public.payroll_leave_kinds(id) ON DELETE CASCADE,
  year        SMALLINT    NOT NULL,
  days        NUMERIC(5,1) NOT NULL,
  updated_by  UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT payroll_leave_openings_year CHECK (year BETWEEN 2000 AND 2100),
  CONSTRAINT payroll_leave_openings_days CHECK (days BETWEEN 0 AND 366 AND days * 2 = floor(days * 2)),
  CONSTRAINT payroll_leave_openings_one_a_year UNIQUE (employee_id, kind_id, year)
);
CREATE INDEX IF NOT EXISTS idx_payroll_leave_openings_client ON public.payroll_leave_openings (firm_id, client_id);
CREATE INDEX IF NOT EXISTS idx_payroll_leave_openings_kind ON public.payroll_leave_openings (kind_id);
COMMENT ON TABLE public.payroll_leave_openings IS
  'POST-B-154, migration 981. The leave a person brought into a calendar year, where somebody has said. It outranks what the year before would carry. No row is not nil.';

CREATE TABLE IF NOT EXISTS public.payroll_leave_requests (
  id          UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  firm_id     UUID        NOT NULL REFERENCES public.firms(id)   ON DELETE CASCADE,
  client_id   UUID        NOT NULL REFERENCES public.clients(id) ON DELETE CASCADE,
  employee_id UUID        NOT NULL REFERENCES public.payroll_employees(id) ON DELETE CASCADE,
  -- A kind with a request is switched off, never removed.
  kind_id     UUID        NOT NULL REFERENCES public.payroll_leave_kinds(id),
  first_day   DATE        NOT NULL,
  last_day    DATE        NOT NULL,
  from_midday BOOLEAN     NOT NULL DEFAULT FALSE,
  until_midday BOOLEAN    NOT NULL DEFAULT FALSE,
  -- Counted by the server on the client's calendar when it was asked for, and again when it was approved.
  days        NUMERIC(4,1) NOT NULL,
  unpaid_days NUMERIC(4,1) NOT NULL DEFAULT 0,
  -- Each day as approved: [day, paid, unpaid]. The attendance sheet and the year's balance read this, so a holiday added later changes neither.
  by_day      JSONB       NOT NULL DEFAULT '[]'::jsonb,
  reason      TEXT,
  status      TEXT        NOT NULL DEFAULT 'asked',
  asked_by_employee BOOLEAN NOT NULL DEFAULT FALSE,
  decided_by  UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  decided_by_employee_id UUID REFERENCES public.payroll_employees(id) ON DELETE SET NULL,
  decided_at  TIMESTAMPTZ,
  decision_note TEXT,
  updated_by  UUID        REFERENCES public.users(id) ON DELETE SET NULL,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT payroll_leave_requests_status CHECK (status IN ('asked', 'approved', 'refused', 'withdrawn', 'cancelled')),
  CONSTRAINT payroll_leave_requests_days CHECK (
    last_day >= first_day AND extract(year FROM first_day) = extract(year FROM last_day) AND NOT (first_day = last_day AND from_midday AND until_midday)
    AND days > 0 AND days * 2 = floor(days * 2) AND unpaid_days BETWEEN 0 AND days AND unpaid_days * 2 = floor(unpaid_days * 2)),
  CONSTRAINT payroll_leave_requests_words CHECK (char_length(coalesce(reason, '')) <= 500 AND char_length(coalesce(decision_note, '')) <= 500),
  CONSTRAINT payroll_leave_requests_by_day CHECK (jsonb_typeof(by_day) = 'array' AND (status <> 'approved' OR jsonb_array_length(by_day) > 0)),
  CONSTRAINT payroll_leave_requests_decided CHECK ((status IN ('asked', 'withdrawn')) OR decided_at IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS idx_payroll_leave_requests_client ON public.payroll_leave_requests (firm_id, client_id, first_day);
CREATE INDEX IF NOT EXISTS idx_payroll_leave_requests_employee ON public.payroll_leave_requests (employee_id, first_day);
CREATE INDEX IF NOT EXISTS idx_payroll_leave_requests_kind ON public.payroll_leave_requests (kind_id);
COMMENT ON TABLE public.payroll_leave_requests IS
  'POST-B-154, migration 981. Leave asked for and what was decided. An approved row is the record of leave taken; unpaid_days is the part the balance did not cover.';

CREATE OR REPLACE FUNCTION public.payroll_leave_requests_do_not_overlap() RETURNS trigger
LANGUAGE plpgsql SET search_path = public, pg_catalog AS $$
DECLARE
  v_first int := 2 * (NEW.first_day - DATE '2000-01-01') + NEW.from_midday::int;
  v_last  int := 2 * (NEW.last_day - DATE '2000-01-01') + (NOT NEW.until_midday)::int;
BEGIN
  IF NEW.status NOT IN ('asked', 'approved') THEN
    RETURN NEW;
  END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended('payroll_leave:' || NEW.employee_id::text, 0));
  IF EXISTS (SELECT 1 FROM public.payroll_leave_requests r
              WHERE r.employee_id = NEW.employee_id AND r.id <> NEW.id AND r.status IN ('asked', 'approved')
                AND 2 * (r.first_day - DATE '2000-01-01') + r.from_midday::int <= v_last
                AND v_first <= 2 * (r.last_day - DATE '2000-01-01') + (NOT r.until_midday)::int) THEN
    RAISE EXCEPTION 'LEAVE_OVERLAPS: this person already has leave on some of these days' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END $$;
REVOKE EXECUTE ON FUNCTION public.payroll_leave_requests_do_not_overlap() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS payroll_leave_requests_no_overlap ON public.payroll_leave_requests;
CREATE TRIGGER payroll_leave_requests_no_overlap BEFORE INSERT OR UPDATE OF status, first_day, last_day, from_midday, until_midday, employee_id
  ON public.payroll_leave_requests FOR EACH ROW EXECUTE FUNCTION public.payroll_leave_requests_do_not_overlap();

ALTER TABLE public.payroll_leave_settings ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "payroll_leave_settings_firm_isolation" ON public.payroll_leave_settings;
CREATE POLICY "payroll_leave_settings_firm_isolation" ON public.payroll_leave_settings
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "payroll_leave_settings_assignment_scope" ON public.payroll_leave_settings;
CREATE POLICY "payroll_leave_settings_assignment_scope" ON public.payroll_leave_settings
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "payroll_leave_settings_internal_partner_only" ON public.payroll_leave_settings;
CREATE POLICY "payroll_leave_settings_internal_partner_only" ON public.payroll_leave_settings
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "payroll_leave_settings_ro_insert" ON public.payroll_leave_settings;
CREATE POLICY "payroll_leave_settings_ro_insert" ON public.payroll_leave_settings
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_leave_settings_ro_update" ON public.payroll_leave_settings;
CREATE POLICY "payroll_leave_settings_ro_update" ON public.payroll_leave_settings
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_leave_settings_ro_delete" ON public.payroll_leave_settings;
CREATE POLICY "payroll_leave_settings_ro_delete" ON public.payroll_leave_settings
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.payroll_leave_settings FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.payroll_leave_settings TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.payroll_leave_settings');
    PERFORM public.guard_member_firm('public.payroll_leave_settings');
END $$;

ALTER TABLE public.payroll_leave_kinds ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "payroll_leave_kinds_firm_isolation" ON public.payroll_leave_kinds;
CREATE POLICY "payroll_leave_kinds_firm_isolation" ON public.payroll_leave_kinds
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "payroll_leave_kinds_assignment_scope" ON public.payroll_leave_kinds;
CREATE POLICY "payroll_leave_kinds_assignment_scope" ON public.payroll_leave_kinds
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "payroll_leave_kinds_internal_partner_only" ON public.payroll_leave_kinds;
CREATE POLICY "payroll_leave_kinds_internal_partner_only" ON public.payroll_leave_kinds
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "payroll_leave_kinds_ro_insert" ON public.payroll_leave_kinds;
CREATE POLICY "payroll_leave_kinds_ro_insert" ON public.payroll_leave_kinds
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_leave_kinds_ro_update" ON public.payroll_leave_kinds;
CREATE POLICY "payroll_leave_kinds_ro_update" ON public.payroll_leave_kinds
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_leave_kinds_ro_delete" ON public.payroll_leave_kinds;
CREATE POLICY "payroll_leave_kinds_ro_delete" ON public.payroll_leave_kinds
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.payroll_leave_kinds FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.payroll_leave_kinds TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.payroll_leave_kinds');
    PERFORM public.guard_member_firm('public.payroll_leave_kinds');
END $$;

ALTER TABLE public.payroll_leave_holidays ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "payroll_leave_holidays_firm_isolation" ON public.payroll_leave_holidays;
CREATE POLICY "payroll_leave_holidays_firm_isolation" ON public.payroll_leave_holidays
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "payroll_leave_holidays_assignment_scope" ON public.payroll_leave_holidays;
CREATE POLICY "payroll_leave_holidays_assignment_scope" ON public.payroll_leave_holidays
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "payroll_leave_holidays_internal_partner_only" ON public.payroll_leave_holidays;
CREATE POLICY "payroll_leave_holidays_internal_partner_only" ON public.payroll_leave_holidays
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "payroll_leave_holidays_ro_insert" ON public.payroll_leave_holidays;
CREATE POLICY "payroll_leave_holidays_ro_insert" ON public.payroll_leave_holidays
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_leave_holidays_ro_update" ON public.payroll_leave_holidays;
CREATE POLICY "payroll_leave_holidays_ro_update" ON public.payroll_leave_holidays
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_leave_holidays_ro_delete" ON public.payroll_leave_holidays;
CREATE POLICY "payroll_leave_holidays_ro_delete" ON public.payroll_leave_holidays
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.payroll_leave_holidays FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.payroll_leave_holidays TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.payroll_leave_holidays');
    PERFORM public.guard_member_firm('public.payroll_leave_holidays');
END $$;

ALTER TABLE public.payroll_leave_openings ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "payroll_leave_openings_firm_isolation" ON public.payroll_leave_openings;
CREATE POLICY "payroll_leave_openings_firm_isolation" ON public.payroll_leave_openings
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "payroll_leave_openings_assignment_scope" ON public.payroll_leave_openings;
CREATE POLICY "payroll_leave_openings_assignment_scope" ON public.payroll_leave_openings
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "payroll_leave_openings_internal_partner_only" ON public.payroll_leave_openings;
CREATE POLICY "payroll_leave_openings_internal_partner_only" ON public.payroll_leave_openings
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "payroll_leave_openings_ro_insert" ON public.payroll_leave_openings;
CREATE POLICY "payroll_leave_openings_ro_insert" ON public.payroll_leave_openings
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_leave_openings_ro_update" ON public.payroll_leave_openings;
CREATE POLICY "payroll_leave_openings_ro_update" ON public.payroll_leave_openings
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_leave_openings_ro_delete" ON public.payroll_leave_openings;
CREATE POLICY "payroll_leave_openings_ro_delete" ON public.payroll_leave_openings
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.payroll_leave_openings FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.payroll_leave_openings TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.payroll_leave_openings');
    PERFORM public.guard_member_firm('public.payroll_leave_openings');
END $$;

ALTER TABLE public.payroll_leave_requests ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "payroll_leave_requests_firm_isolation" ON public.payroll_leave_requests;
CREATE POLICY "payroll_leave_requests_firm_isolation" ON public.payroll_leave_requests
  FOR ALL TO authenticated
  USING (firm_id = (SELECT public.get_my_firm_id()))
  WITH CHECK (firm_id = (SELECT public.get_my_firm_id()));
DROP POLICY IF EXISTS "payroll_leave_requests_assignment_scope" ON public.payroll_leave_requests;
CREATE POLICY "payroll_leave_requests_assignment_scope" ON public.payroll_leave_requests
  AS RESTRICTIVE FOR ALL
  USING (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (SELECT public.get_my_role()) = 'Partner'::text
                   OR (client_id)::text IN (SELECT public.my_assigned_client_ids())), false));
DROP POLICY IF EXISTS "payroll_leave_requests_internal_partner_only" ON public.payroll_leave_requests;
CREATE POLICY "payroll_leave_requests_internal_partner_only" ON public.payroll_leave_requests
  AS RESTRICTIVE FOR ALL
  USING ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text)
  WITH CHECK ((SELECT public.get_my_role()) = 'Partner'::text
         OR (client_id)::text IS DISTINCT FROM ((SELECT public.my_internal_client_id()))::text);
DROP POLICY IF EXISTS "payroll_leave_requests_ro_insert" ON public.payroll_leave_requests;
CREATE POLICY "payroll_leave_requests_ro_insert" ON public.payroll_leave_requests
  AS RESTRICTIVE FOR INSERT TO authenticated
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_leave_requests_ro_update" ON public.payroll_leave_requests;
CREATE POLICY "payroll_leave_requests_ro_update" ON public.payroll_leave_requests
  AS RESTRICTIVE FOR UPDATE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false))
  WITH CHECK (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
DROP POLICY IF EXISTS "payroll_leave_requests_ro_delete" ON public.payroll_leave_requests;
CREATE POLICY "payroll_leave_requests_ro_delete" ON public.payroll_leave_requests
  AS RESTRICTIVE FOR DELETE TO authenticated
  USING (COALESCE(((client_id)::text IS NULL OR (client_id)::text NOT IN (SELECT public.my_read_only_client_ids())), false));
REVOKE ALL ON public.payroll_leave_requests FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.payroll_leave_requests TO service_role;
DO $$
BEGIN
    PERFORM public.guard_client_firm('public.payroll_leave_requests');
    PERFORM public.guard_member_firm('public.payroll_leave_requests');
END $$;

ALTER TABLE public.payroll_employees ADD COLUMN IF NOT EXISTS reports_to_employee_id UUID REFERENCES public.payroll_employees(id) ON DELETE SET NULL;
ALTER TABLE public.payroll_employees DROP CONSTRAINT IF EXISTS payroll_employees_does_not_report_to_themself;
ALTER TABLE public.payroll_employees ADD CONSTRAINT payroll_employees_does_not_report_to_themself CHECK (reports_to_employee_id IS NULL OR reports_to_employee_id <> id);
CREATE INDEX IF NOT EXISTS idx_payroll_employees_reports_to ON public.payroll_employees (reports_to_employee_id) WHERE reports_to_employee_id IS NOT NULL;
COMMENT ON COLUMN public.payroll_employees.reports_to_employee_id IS
  'Migration 981. The colleague at the same client who decides this person''s leave in the employee portal. NULL: the practice decides it.';

ALTER TABLE public.attendance DROP CONSTRAINT IF EXISTS attendance_days_are_within_a_month;
ALTER TABLE public.attendance DROP CONSTRAINT IF EXISTS attendance_days_add_up_to_the_working_days;
ALTER TABLE public.attendance
  ALTER COLUMN days_present  TYPE NUMERIC(4,1), ALTER COLUMN casual_leaves TYPE NUMERIC(4,1),
  ALTER COLUMN sick_leaves   TYPE NUMERIC(4,1), ALTER COLUMN earned_leaves TYPE NUMERIC(4,1),
  ADD COLUMN IF NOT EXISTS other_leaves NUMERIC(4,1) NOT NULL DEFAULT 0;
ALTER TABLE public.attendance ADD CONSTRAINT attendance_days_are_within_a_month CHECK (
  working_days BETWEEN 1 AND 31 AND days_present >= 0 AND casual_leaves >= 0 AND sick_leaves >= 0 AND earned_leaves >= 0 AND other_leaves >= 0 AND lop_days >= 0
  AND (days_present * 2) % 1 = 0 AND (casual_leaves * 2) % 1 = 0 AND (sick_leaves * 2) % 1 = 0 AND (earned_leaves * 2) % 1 = 0 AND (other_leaves * 2) % 1 = 0) NOT VALID;
ALTER TABLE public.attendance ADD CONSTRAINT attendance_days_add_up_to_the_working_days CHECK (
  days_present + casual_leaves + sick_leaves + earned_leaves + other_leaves + lop_days = working_days) NOT VALID;
COMMENT ON COLUMN public.attendance.other_leaves IS 'Migration 981. Paid leave that is none of casual, sick and earned (a client''s own kind).';
ALTER TABLE public.payroll_slips ALTER COLUMN days_present TYPE NUMERIC(4,1);

COMMIT;
