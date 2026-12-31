-- 1011_no_signed_in_session_reads_the_tables_of_the_deleted_escalations.sql
-- Ledger POST-A-023 (31-12-2026).
--
-- WHAT WAS WRONG. The escalation engine is deleted with this change: no door ever made one of its rules, so it read two empty tables every
-- night. With it went the last route that showed either table to anybody, while the signed-in role could still read both with a hand-made
-- request. Migration 958 took that read away from every table nothing reads, and its test holds the rule for the ones left later.
--
-- WHAT THIS DOES. SELECT is taken from the signed-in role, the anonymous role and PUBLIC on `escalation_rules` and `task_escalations`. The
-- server's role keeps it: the export of a firm's records still carries the rules table.
--
-- Idempotent. Reversible: the rollback gives the read back. No row is touched.

SELECT set_config('lock_timeout', '15s', true);

REVOKE SELECT ON public.escalation_rules FROM PUBLIC, authenticated, anon;
REVOKE SELECT ON public.task_escalations FROM PUBLIC, authenticated, anon;
