-- Rollback of migration 820: the sales and purchase register function goes; nothing else was changed.
DROP FUNCTION IF EXISTS public.document_register(uuid, uuid, text, date, date);
