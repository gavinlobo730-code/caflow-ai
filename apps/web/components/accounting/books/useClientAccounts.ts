"use client";

import { useCallback, useEffect, useState } from "react";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { readAccountList } from "@/lib/data/accountLists";
import type { Account } from "@/components/accounting/books/shared";

/**
 * The client's active ledger accounts and its firm's shared ones, in code order: the list the Chart of Accounts draws and a
 * ledger drill-down names its account from. One reader for both the Accounting page and Reports (moved out of the
 * Accounting page unchanged, 11-12-2026, IST).
 *
 * `error` keeps "the read failed" apart from "the client has no accounts": a silently-swallowed failure would otherwise
 * render as an empty chart, which every screen that reads it treats as authoritative.
 *
 * ON THE SHARED READ CACHE (POST-A-124): a return to the chart paints the last answer at once and `paintedFrom` says when it was
 * read; the real read always follows and clears it. While `paintedFrom` is set the list is not current, so nothing edits an
 * account from it (`current` is false). `refreshFailed` says the real read failed while a painted list is on screen.
 */
export function useClientAccounts(clientId: string) {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [paintedFrom, setPaintedFrom] = useState<number | null>(null);
  const [refreshFailed, setRefreshFailed] = useState(false);

  const reload = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    setLoading(true);
    setRefreshFailed(false);
    let painted = false;
    try {
      const supabase = getSupabaseClient();
      const rows = await readAccountList<Account>(clientId, async () => {
        const { data, error } = await selectAll(() => supabase
          .from("chart_of_accounts")
          .select("id, account_code, account_name, account_type, account_subtype, is_active, client_id")
          .or(`client_id.eq.${clientId},client_id.is.null`)
          .eq("is_active", true)
          .order("account_code")
          .order("id"));
        if (error) throw error;
        return (data as Account[]) ?? [];
      }, (stale, readAt) => {
        painted = true;
        setAccounts(stale);
        setPaintedFrom(readAt);
        setLoading(false);
      });
      setAccounts(rows);
      setPaintedFrom(null);
      setError(null);
    } catch (e) {
      if (painted) setRefreshFailed(true);
      else setError(e instanceof Error ? e.message : "Couldn't load the chart of accounts.");
    } finally {
      setLoading(false);
    }
  }, [clientId]);

  useEffect(() => { reload(); }, [reload]);

  return { accounts, loading, error, reload, paintedFrom, refreshFailed, current: paintedFrom === null };
}
