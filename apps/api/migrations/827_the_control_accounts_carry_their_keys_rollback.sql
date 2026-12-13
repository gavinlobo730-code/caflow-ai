-- Rollback of migration 827: deliberately a no-op. 827 stamped a control key only where the key finds exactly the account the kernel's
-- name pattern already found (one firm-level active account, no client-level match, nothing keyed), so a stamped key changes no
-- posting, and a key cannot be told apart afterwards from one a CA or an earlier migration set: clearing by rule could take away a
-- key someone chose. Leaving them is the safe direction. To clear one account's key: UPDATE chart_of_accounts SET
-- system_account_key = NULL WHERE id = '<account>'.
SELECT 1;
