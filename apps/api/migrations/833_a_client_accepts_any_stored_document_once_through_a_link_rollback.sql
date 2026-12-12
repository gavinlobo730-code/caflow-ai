-- Rollback of 833: document acceptance requests. A signed copy already stored stays in the client's folder.
DROP TABLE IF EXISTS public.document_acceptance_requests;
DROP FUNCTION IF EXISTS public.assert_acceptance_names_a_document_of_its_client();
