-- POST-A-521 and POST-A-408. Two facts the product could not record, each of which a stored text makes decide a figure.
--
-- 1. payroll_employees.eps_deferred_to_60 (POST-A-521). The Code on Social Security 2020 s.2(82) fixes superannuation at fifty-eight
--    for Chapter III, and the Employees' Pension Scheme, 2026 (G.S.R. 527(E)) ends pension membership "on attaining the age of
--    superannuation" while letting a member who has attained it defer drawing pension, and at the member's option continue
--    contributions, to sixty (para 12(9)); EPFO's revamped-ECR circular and FAQs (stored) refuse the pension part for a member of 58
--    or more whom the employer has not flagged for deferred pension. The product carried no such flag, so a member past fifty-eight
--    either kept a pension share the return refuses, or (once the share stops) could not keep one they are owed. FALSE means no
--    deferral is recorded: the share stops after the month of the 58th birthday, which is what the Scheme does by default.
--
-- 2. vendors.pan_inoperative_from (POST-A-408). Rule 114AAA(3)(iii) of the 1962 Rules and rule 162(3)(c) of the Income-tax Rules
--    2026 (both stored) deduct at the higher rate of s.206AA / s.397(2) for a person whose PAN has become inoperative for want of
--    Aadhaar linking, until it becomes operative again. Whether a PAN is inoperative is a fact of the department's records that the
--    product cannot see, so it is RECORDED by the CA from the portal's check, as the day from which it was found inoperative; NULL
--    means nobody has recorded it, never "operative".
--
-- Additive: no existing row changes meaning (every employee reads FALSE, every supplier NULL).

ALTER TABLE public.payroll_employees
  ADD COLUMN IF NOT EXISTS eps_deferred_to_60 boolean NOT NULL DEFAULT false;

COMMENT ON COLUMN public.payroll_employees.eps_deferred_to_60 IS
  'POST-A-521: the member, having attained 58, has opted under the Employees'' Pension Scheme, 2026 para 12(9) to defer drawing pension and continue contributions (to 60 at most). FALSE: no deferral recorded, so the pension share stops after the month of the 58th birthday.';

ALTER TABLE public.vendors
  ADD COLUMN IF NOT EXISTS pan_inoperative_from date;

COMMENT ON COLUMN public.vendors.pan_inoperative_from IS
  'POST-A-408: the day from which the CA found this supplier''s PAN inoperative on the portal (Rule 114AAA; rule 162 of the 2026 Rules). Tax is then deducted as for no PAN. NULL: nobody has recorded it.';
