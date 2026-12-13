-- POST-A-589 (decided by the owner on 29-11-2026): one appraisal per team member per financial year, beside the year's performance
-- figures: a rating from 1 to 5 the Partner chooses, the Partner's notes, and the increment decided with the date it takes effect.
-- No formula proposes an increment. Partners see every appraisal; a member sees their own and nobody else's, which the API decides
-- (a signed-in session reaches nothing here: no grant, row security on with no policy). One transaction, as every migration is.

CREATE TABLE IF NOT EXISTS public.team_appraisals (
    id                        uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    firm_id                   uuid NOT NULL REFERENCES public.firms(id) ON DELETE CASCADE,
    member_id                 uuid NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    financial_year            text NOT NULL,
    rating                    smallint NOT NULL,
    notes                     text,
    increment_monthly_paise   bigint,
    increment_effective_from  date,
    decided_by                uuid REFERENCES public.users(id),
    decided_at                timestamptz NOT NULL DEFAULT now(),
    created_at                timestamptz NOT NULL DEFAULT now(),
    updated_at                timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT team_appraisals_one_a_year UNIQUE (firm_id, member_id, financial_year),
    CONSTRAINT team_appraisals_financial_year_check CHECK (financial_year ~ '^[0-9]{4}-[0-9]{2}$'),
    CONSTRAINT team_appraisals_rating_check CHECK (rating BETWEEN 1 AND 5),
    CONSTRAINT team_appraisals_notes_check CHECK (notes IS NULL OR length(notes) <= 4000),
    CONSTRAINT team_appraisals_increment_check CHECK (increment_monthly_paise IS NULL OR increment_monthly_paise >= 0),
    CONSTRAINT team_appraisals_increment_has_a_date CHECK ((increment_monthly_paise IS NULL) = (increment_effective_from IS NULL))
);

CREATE INDEX IF NOT EXISTS idx_team_appraisals_firm_year ON public.team_appraisals (firm_id, financial_year);

-- The member and the person who decided name rows of `users`; the database refuses a member of another firm.
SELECT public.guard_member_firm('public.team_appraisals');

-- A personnel decision keeps an edit log: the row-level audit trigger records every insert, change and delete with who made it.
DROP TRIGGER IF EXISTS trg_audit_capture ON public.team_appraisals;
CREATE TRIGGER trg_audit_capture AFTER INSERT OR UPDATE OR DELETE ON public.team_appraisals
    FOR EACH ROW EXECUTE FUNCTION public.audit_capture();

ALTER TABLE public.team_appraisals ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.team_appraisals FROM PUBLIC;
REVOKE ALL ON public.team_appraisals FROM anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.team_appraisals TO service_role;

COMMENT ON TABLE public.team_appraisals IS
    'POST-A-589: one appraisal per member per financial year. Written and read by the API only, which shows a Partner every one and '
    'a member their own. The increment is recorded; it is not yet carried into the practice''s own payroll.';
