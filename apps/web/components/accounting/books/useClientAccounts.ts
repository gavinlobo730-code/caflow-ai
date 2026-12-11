"use client";

import { useCallback, useEffect, useState } from "react";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import type { Account } from "@/components/accounting/books/shared";

/**
 * The client's active ledger accounts and its firm's shared ones, in code order: the list the Chart of Accounts draws and a
 * ledger drill-down names its account from. One reader for both the Accounting page and Reports (moved out of the
 * Accounting page unchanged, 11-12-2026, IST).
 *
 * `error` keeps "the read failed" apart from "the client has no accounts": a silently-swallowed failure would otherwise
 * render as an empty chart, which every screen that reads it treats as authoritative.
 */
export function useClientAccounts(clientId: string) {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    setLoading(true);
    try {
      const supabase = getSupabaseClient();
      const { data, error } = await selectAll(() => supabase
        .from("chart_of_accounts")
        .select("id, account_code, account_name, account_type, account_subtype, is_active, client_id")
        .or(`client_id.eq.${clientId},client_id.is.null`)
        .eq("is_active", true)
        .order("account_code")
        .order("id"));
      if (error) throw error;
      setAccounts((data as Account[]) ?? []);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn't load the chart of accounts.");
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { reload(); }, [reload]);

  return { accounts, loading, error, reload };
}
