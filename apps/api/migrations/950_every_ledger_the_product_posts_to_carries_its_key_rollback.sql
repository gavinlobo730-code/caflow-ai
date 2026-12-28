-- Rollback of 950: nothing is undone, deliberately. A key names the account a posting already used, so taking it off changes nothing while the
-- name stands and stops a posting where the account has been renamed since. The ledgers added may hold entries. The code before 950 reads
-- both without harm: it asks no key it does not know.
BEGIN;
SELECT 1;
COMMIT;
