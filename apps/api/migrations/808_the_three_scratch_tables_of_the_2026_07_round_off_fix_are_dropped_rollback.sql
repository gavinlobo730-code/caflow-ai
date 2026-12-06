-- Rollback of migration 808: there is nothing to restore. The three tables were made by hand in production and no migration
-- defines their shape, so no statement here can bring them or their rows back. This file exists so the rollback convention holds
-- and says so; it changes nothing.
SELECT 1;
