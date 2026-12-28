"use client";
/**
 * Bank — four tabs, one working screen.
 *
 *   Entries       the work. Every statement line becomes a Receipt, Payment or
 *                 Contra, is proposed for by the machine, and is PASSED by the
 *                 CA. Importing a statement and managing the bank accounts are
 *                 reached from here too — they are setup, not a step.
 *   Reconcile     the BRS — statement against books, signed off per period
 *   Worth a Look  risk-based review: which POSTED lines carry a reason for a
 *                 partner to look, and why. Read-only, and deliberately so —
 *                 domain/banking/exceptions.py carries the argument.
 *   Rules         what the machine proposes, and what it may pass on its own
 *
 * Rebuilt 2026-09-03 around ENTRIES — docs/architecture/09-bank-entries.md —
 * as five tabs, and collapsed to three the same day after first use: Accounts
 * was setup wearing a tab, and Bank Book was a report (it now lives under
 * Reports › Cash & Bank Book). Worth a Look was added as a fourth on
 * 2026-09-17, on the owner's decision. This file is the shell only; each tab
 * is its own file under components/banking/. The chart of accounts is loaded
 * once here because Entries and Rules both read it.
 */
import dynamic from "next/dynamic";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { useCallback, useEffect, useRef, useState } from "react";
import { useTabInView } from "@/lib/ui/tabInView";
import { useSearchParams } from "next/navigation";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { getFirmId } from "@/lib/data/getFirmId";
import { useClientNav } from "@/lib/workspace/ClientNavContext";
import type { Account } from "@/components/banking/shared";
import { EntriesTab } from "@/components/banking/EntriesTab";
import { openedAt } from "@/lib/accounting/sourceDocument";

// Each is loaded only when it is opened (POST-A-133): it was part of the page's first load, whichever of them a person came for.
const BankReconciliation = dynamic(() => import("@/components/banking/ReconcileTab").then((m) => m.BankReconciliation), {
  ssr: false, loading: () => <LoadingRegion label="Opening the bank reconciliation"><SkeletonText lines={4} /></LoadingRegion>,
});
const WorthALookTab = dynamic(() => import("@/components/banking/WorthALookTab").then((m) => m.WorthALookTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the list"><SkeletonText lines={4} /></LoadingRegion>,
});
const RulesTab = dynamic(() => import("@/components/banking/RulesTab").then((m) => m.RulesTab), {
  ssr: false, loading: () => <LoadingRegion label="Opening the rules"><SkeletonText lines={4} /></LoadingRegion>,
});

type BankTab = "entries" | "reconcile" | "worth-a-look" | "rules";

const TABS: { id: BankTab; label: string; title: string }[] = [
  { id: "entries",   label: "Entries",   title: "Turn statement lines into entries and pass them" },
  { id: "reconcile", label: "Reconcile", title: "Bank Reconciliation Statement" },
  { id: "worth-a-look", label: "Worth a Look", title: "Posted lines a partner should test, and why — read-only" },
  { id: "rules",     label: "Rules",     title: "What the machine proposes, and what it may pass on its own" },
];

export default function BankPage() {
  const { clientId } = useClientNav();
  const [tab, setTab] = useState<BankTab>("entries");
  // On a phone the tab strip scrolls; keep the open tab in view (the strip moves, never the page).
  const tabStrip = useRef<HTMLDivElement>(null);
  useTabInView(tabStrip, tab);
  const [accounts, setAccounts] = useState<Account[]>([]);
  // BANK-23. The Reconcile tab's "Not yet passed" bucket names lines that are on
  // the statement and not in the books; the work to clear them is on Entries, so
  // the tab state lifts just far enough for one to send the CA to the other with
  // the right bank account already chosen. The reconciliation's own PERIOD is
  // deliberately not carried over — Entries has no date filter to receive it,
  // and the bucket lists the dated lines, so inventing one here would be a
  // second filter to keep in step for no gain.
  const [entriesFocus, setEntriesFocus] = useState<string>("");
  // ACC-22 — a ledger row's drill-through arrives as ?tab=<id>&doc=<uuid>. Both
  // bank sources (a passed statement line and an over-payment) stamp the
  // BANK TRANSACTION, so Entries is where they land. Read in an effect: static
  // export, so nothing may touch `window` during render.
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  // Reactive, not mount-only: a same-route drill-through (e.g. from the
  // ledger) changes only the query string and does not remount this page, so
  // reading window.location.search once on mount misses it — the tab stays
  // wherever it was and the address bar disagrees with the screen.
  // useSearchParams() re-renders this effect on every URL change, mount or not.
  // apex-sales-purchases-09: keyed on the searchParams OBJECT this used to
  // re-run on every unrelated query-string write elsewhere on the page and
  // snap the tab back to whatever ?tab= still said. Keyed on the tab/doc
  // VALUES instead, so it only re-fires when one of those actually changes.
  const tabDeepLinkParams = useSearchParams();
  const tabParam = tabDeepLinkParams.get("tab");
  const docParam = tabDeepLinkParams.get("doc");
  useEffect(() => {
    const { tab: t, doc } = openedAt(tabDeepLinkParams.toString());
    if (t && TABS.some((x) => x.id === t)) setTab(t as BankTab);
    setOpenDoc(doc);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tabParam, docParam]);

  const loadAccounts = useCallback(async () => {
    if (!clientId || clientId === "_placeholder") return;
    try {
      const supabase = getSupabaseClient();
      const firmId = await getFirmId();
      const { data, error } = await selectAll(() => supabase
        .from("chart_of_accounts")
        .select("id, account_code, account_name, account_type, account_subtype, is_active, client_id")
        // firm_id explicitly, not RLS alone (CLAUDE.md: the app-layer filter is
        // the primary isolation control; the policy is defence in depth).
        .eq("firm_id", firmId)
        .or(`client_id.eq.${clientId},client_id.is.null`)
        .eq("is_active", true)
        .order("account_code")
        .order("id"));
      if (error) throw error;
      setAccounts((data as Account[]) ?? []);
    } catch {
      // A failed load leaves the pickers empty; each tab shows its own state.
      setAccounts([]);
    }
  }, [clientId]);

  useEffect(() => { loadAccounts(); }, [loadAccounts]);

  // An entry's address (`?entry=<id>`, POST-A-588) belongs to the Entries tab, so a tab change takes it out of the address.
  function selectTab(target: BankTab) {
    const p = new URLSearchParams(window.location.search);
    if (p.has("entry")) {
      p.delete("entry");
      const qs = p.toString();
      window.history.replaceState(null, "", `${window.location.pathname}${qs ? `?${qs}` : ""}`);
    }
    setTab(target);
  }

  return (
    <div className="flex flex-col h-full overflow-hidden">
      <div ref={tabStrip} className="flex-shrink-0 overflow-x-auto px-4 sm:px-6 pt-5 pb-0">
        <div className="flex gap-0.5 bg-ps-muted rounded-lg p-1 w-fit" role="tablist" aria-label="Bank">
          {TABS.map((t) => (
            <button key={t.id} data-active={tab === t.id} role="tab" aria-selected={tab === t.id} title={t.title}
              onClick={() => selectTab(t.id)}
              className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap ${
                tab === t.id ? "bg-white text-ps-ink shadow-sm" : "text-ps-label hover:text-ps-body"}`}>
              {t.label}
            </button>
          ))}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto px-4 sm:px-6 pb-6 pt-4 min-h-0">
        {tab === "entries"   && <EntriesTab clientId={clientId} accounts={accounts} focusBankAccountId={entriesFocus} openDoc={openDoc} />}
        {tab === "reconcile" && <BankReconciliation clientId={clientId}
                                  onGoToEntries={(id) => { setEntriesFocus(id); setTab("entries"); }} />}
        {tab === "worth-a-look" && <WorthALookTab clientId={clientId} />}
        {tab === "rules"     && <RulesTab clientId={clientId} accounts={accounts} />}
      </div>
    </div>
  );
}
