-- Migration 925: an employee's papers say when they last changed, so two people adding one at the same moment do not lose either (POST-A-736).
--
-- WHY. The papers kept with a record are a list on the record's own row, and every other record says when it was last changed (`updated_at`), which is
-- what a save is held to: a list changed by somebody else since it was read is refused, never written over. `payroll_employees` has no such stamp. This
-- one is about the papers alone and is named so: nothing else that changes an employee moves it. NULL is a list nobody has changed.
--
-- The file of an employee's paper is stored in a folder the payroll tier alone is given, so an entry names it by `path`; 922's comment said a document id.

BEGIN;

SELECT set_config('lock_timeout', '15s', true);

ALTER TABLE public.payroll_employees ADD COLUMN IF NOT EXISTS attachments_changed_at TIMESTAMPTZ;

COMMENT ON COLUMN public.payroll_employees.attachments_changed_at IS
    'POST-A-736, migration 925. When the papers kept with this employee last changed; NULL if never. A save of the list is held to it.';
COMMENT ON COLUMN public.payroll_employees.attachments IS
    'POST-A-736, migrations 922 and 925. The papers kept with an employee: a list of {id, kind, name, path, size, added_at, added_by}, written by the API '
    'only (domain/payroll/employee_papers.py). The file is in a folder of its own, reached by the payroll tier alone, and not a client document.';

COMMIT;
