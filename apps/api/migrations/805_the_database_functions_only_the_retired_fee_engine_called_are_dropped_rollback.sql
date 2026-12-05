-- Rollback of migration 805.
--
-- WHAT IT CANNOT UNDO: the three functions are NOT recreated. Nothing in apps/api, apps/web or the database calls them, and
-- recreating them would put back a door (the wrapper was executable by every signed-in member) to an engine that no longer
-- exists. If a database needs one back, its body is in migration 124 (`next_invoice_number`), 172 (`record_fee_receipt_atomic`,
-- made SECURITY DEFINER in 186 and granted in 272) and 486 (the guarded wrapper and the renamed original); read those in that
-- order, because each later one changes the earlier.
--
-- Nothing to run.
SELECT 1;
