"use client";

/**
 * Journal entry page — client view. Handles BOTH create and edit:
 * entryId === "new" is the create-mode sentinel, exactly as sales invoices and
 * purchase bills do it. It was not a stylistic choice: a separate static
 * /journal/new route sitting beside this dynamic [entryId] one would have needed
 * its own shadow-splat rule in the redirect file Cloudflare capped at 100
 * dynamic rules (decision D10). The file and the cap went on 19-12-2026
 * (POST-A-652); the one route stays because it works.
 *
 * Ids come from window.location.pathname, NOT useParams(): under
 * `output: export` plus Cloudflare's rewrite-to-_placeholder hosting the App
 * Router's FlightRouterState is permanently anchored to the build-time
 * "_placeholder" param, so useParams() never resolves to the real ids (see
 * ClientNavContext.tsx). The client id comes from the shared useClientNav()
 * hook, and entryId is read the same way locally.
 */
import type { KeptDocument } from "@/lib/documents/keptDocuments";
import { useCallback, useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { writeTimelineEvent } from "@/lib/services/timeline";
import { clearReports } from "@/lib/accounting/reportCache";
import { useClientNav, getCurrentFinancialYear } from "@/lib/workspace/ClientNavContext";
import { api, type ApiResp, type JournalEntryDetail, type JournalLineIO } from "@/lib/api";
import { JournalEditor, type EditorAccount, type JournalSaveMode } from "@/components/journal/JournalEditor";
import { ErrorState } from "@/components/ui/states";
import { TableSkeleton } from "@/components/ui/skeleton";
import EntryHistory from "@/components/accounting/EntryHistory";
import { usePermissions } from "@/lib/auth/AuthContext";
import { useJournalApprovalRule } from "@/lib/accounting/journalApprovalRule";
import { editedJournalReference, removedJournalReferenceProblem } from "@/lib/accounting/journalReference";
import { useSaveKey } from "@/lib/api/saveKey";

function getEntryIdFromLocation(): string {
  if (typeof window === "undefined") return "";
  const m = window.location.pathname.match(/\/accounting\/journal\/([^/]+)\/edit/);
  return m ? decodeURIComponent(m[1]) : "";
}

/** Where the Journal list lives — a tab on the accounting page, not a route. */
function journalListHref(clientId: string): string {
  return `/clients/${clientId}/accounting?tab=journal`;
}

export default function JournalEntryPageClient() {
  // The key this page sends with the save that creates its entry (POST-B-279): a second press after a lost answer posts no second journal.
  const saveKey = useSaveKey();
  const { clientId } = useClientNav();
  // Only used to stamp the timeline event below. An edit happened when it
  // happened, so the year is the current one — not whichever year a selector
  // elsewhere on the screen was left on.
  // usePathname() is only a re-run trigger (its own value is the build-time
  // placeholder segment) — the real id always comes from window.location.
  const pathname = usePathname();
  const [entryId, setEntryId] = useState<string>(() => getEntryIdFromLocation());
  useEffect(() => { setEntryId(getEntryIdFromLocation()); }, [pathname]);
  const isNew = entryId === "new";
  const router = useRouter();
  // Posting, a new entry or a saved draft, asks `accounting` `write` at both routes and then the firm's rule (POST-A-456): where the
  // firm has a Partner approve every manual journal, only someone who may approve posts, or corrects an entry on the books. The
  // rule is the server's answer for this person; while it is unknown Post is offered and the server decides.
  const postingRule = useJournalApprovalRule();
  const mayPost = usePermissions().can("accounting", "write") && postingRule.mayPost !== false;
  // Saving a draft or a correction and posting a new entry ask `accounting` `write`; an Executive's is read only.
  const mayWrite = usePermissions().can("accounting", "write");

  const [accounts, setAccounts] = useState<EditorAccount[] | null>(null);
  const [entry, setEntry] = useState<JournalEntryDetail | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const ready = accounts !== null && (isNew || entry !== null);

  useEffect(() => {
    // Never query the static-export placeholder ids.
    if (!clientId || clientId === "_placeholder" || !entryId || entryId === "_placeholder") return;
    let cancelled = false;
    setAccounts(null); setEntry(null); setLoadError(null); setSaveError(null);

    const supabase = getSupabaseClient();
    const loadAccounts = selectAll(() => supabase
      .from("chart_of_accounts")
      .select("id, account_code, account_name, account_type, is_active, client_id")
      .or(`client_id.eq.${clientId},client_id.is.null`)
      .eq("is_active", true)
      .order("account_code")
      .order("id"))
      .then(({ data, error }) => {
        if (error) throw error;
        return (data ?? []) as unknown as EditorAccount[];
      });

    if (isNew) {
      loadAccounts
        .then((a) => { if (!cancelled) setAccounts(a); })
        .catch(() => { if (!cancelled) setLoadError("Couldn't load the chart of accounts."); });
      return () => { cancelled = true; };
    }

    Promise.all([
      loadAccounts,
      api.accounting.getJournalEntry(entryId) as Promise<ApiResp<JournalEntryDetail>>,
    ])
      .then(([a, res]) => {
        if (cancelled) return;
        if (!res?.success || !res.data) { setLoadError("Journal entry not found."); return; }
        setAccounts(a); setEntry(res.data);
      })
      .catch((e) => {
        if (!cancelled) setLoadError(e instanceof Error ? e.message : "Couldn't load this journal entry.");
      });
    return () => { cancelled = true; };
  }, [clientId, entryId, isNew, reloadKey]);

  const done = useCallback((eventType: string, title: string, description: string, id: string) => {
    // Non-blocking: the entry is already saved by the time this runs, and a
    // failed timeline write must never look like a failed post.
    void (async () => {
      try {
        await writeTimelineEvent({
          client_id: clientId, financial_year: getCurrentFinancialYear(),
          category: "accounting", event_type: eventType, severity: "info",
          title, description, entity_type: "journal_entry", entity_id: id,
        });
      } catch { /* non-blocking */ }
    })();
    // Reports read the ledger this just changed.
    clearReports(clientId);
    router.push(journalListHref(clientId));
  }, [clientId, router]);

  /**
   * Resolves `true` only when the entry was SAVED — the editor clears the
   * unsent draft it keeps in this tab on that, and a refusal must not.
   *
   * ON SUCCESS `saving` IS DELIBERATELY LEFT UP. `done()` starts a client-side
   * navigation that takes a moment to land, and lowering the flag here would
   * re-enable Post Entry for exactly that moment: a click in it posts the same
   * voucher a second time (frontend_ux-09). Every FAILING path lowers it, and
   * on the success path this component unmounts — the same shape
   * `app/login/page.tsx` holds its button disabled for while the router runs.
   */
  async function handleSave(mode: JournalSaveMode, payload: {
    entry_date: string; entry_type: string; reference_no: string;
    narration: string; lines: JournalLineIO[];
    attachments: KeptDocument[];
  }): Promise<boolean> {
    setSaving(true); setSaveError(null);
    let saved = false;
    try {
      if (isNew) {
        // Through the single posting kernel (manual_journal_service →
        // phase2_journal_service._create_journal), which writes the header and
        // every line in one transaction and enforces the FY lock server-side.
        const res = await api.accounting.createJournalEntry({
          client_id: clientId,
          entry_date: payload.entry_date,
          reference_no: payload.reference_no || undefined,
          narration: payload.narration,
          entry_type: payload.entry_type,
          status: mode === "post" ? "posted" : "draft",
          lines: payload.lines,
          // ACC-25. The kernel has taken these since migration 138 and this
          // screen never sent them; `models/accounting.JournalEntryIn` now
          // validates each one through `domain/attachments`, so a link that is
          // not http(s) comes back as a 422 the CA can read rather than
          // becoming a click-to-execute "receipt" on the voucher.
          attachments: payload.attachments,
        }, saveKey.current()) as ApiResp<{ id: string }>;
        // Saved: a further entry from this page gets a key of its own (POST-B-279).
        saveKey.renew();
        done(
          mode === "post" ? "journal_entry_posted" : "journal_entry_saved",
          mode === "post" ? "Journal entry posted" : "Journal entry saved (draft)",
          payload.narration, res.data.id,
        );
        saved = true;
        return true;
      }

      // A reference is changed and never removed (POST-A-399): every entry carries one, so an emptied box over the one on file
      // is said beside the button and nothing is sent. It used to be sent as null, which the server reads as "not sent": the
      // old reference stayed and this screen said the entry was corrected.
      const referenceRefusal = removedJournalReferenceProblem(entry?.reference_no, payload.reference_no);
      if (referenceRefusal) { setSaveError(referenceRefusal); return false; }

      // A posted entry must send its FULL line set — edit_posted_journal
      // rewrites them wholesale rather than diffing.
      await api.accounting.updateJournalEntry(entryId, {
        entry_date: payload.entry_date,
        entry_type: payload.entry_type,
        reference_no: editedJournalReference(payload.reference_no),
        narration: payload.narration,
        lines: payload.lines,
        // ACC-25, second half. This was the one field the editor collected and
        // the PATCH did not send, so a CA correcting a draft to add the
        // receipt lost it with no error. Sent only for a DRAFT, because a
        // posted entry's header is immutable outside edit_posted_journal and
        // the server refuses it with a sentence — the editor makes the control
        // read-only there for the same reason.
        ...(entry?.is_posted ? {} : { attachments: payload.attachments }),
      });

      // Posting a DRAFT goes through the approval endpoint, which is the
      // production path (journal_posting_service.post_draft). The legacy
      // PATCH /journal/{id}/post is backed by the in-memory engine and would
      // not touch this client's ledger at all.
      if (mode === "post") await api.accounting.postDraftJournal(entryId);

      done(
        mode === "post" ? "journal_entry_posted" : "journal_entry_updated",
        mode === "post" ? "Journal entry posted" : "Journal entry corrected",
        payload.narration, entryId,
      );
      saved = true;
      return true;
    } catch (e) {
      // The backend's message is written for the CA — a locked year, a filed
      // return, an unbalanced entry — so it is shown rather than replaced.
      setSaveError(e instanceof Error ? e.message : "Couldn't save this entry.");
      return false;
    } finally {
      if (!saved) setSaving(false);
    }
  }

  if (loadError) {
    return (
      <div className="p-4 sm:p-6 max-w-3xl mx-auto">
        <ErrorState message={loadError} onRetry={() => setReloadKey((k) => k + 1)} />
      </div>
    );
  }

  if (!ready) {
    return <div className="p-4 sm:p-6 max-w-3xl mx-auto"><TableSkeleton rows={6} /></div>;
  }

  return (
    <div className="p-4 sm:p-6 space-y-4">
      <JournalEditor
        accounts={accounts ?? []}
        clientId={clientId}
        existing={isNew ? null : entry}
        saving={saving}
        serverError={saveError}
        onSave={handleSave}
        mayPost={mayPost}
        postRuleNote={postingRule.error}
        mayWrite={mayWrite}
        onCancel={() => router.push(journalListHref(clientId))}
      />
      {/* Only for an entry that EXISTS: in create mode there is no row for the
          log to have anything about, and an empty History panel there would
          read as "nothing has been recorded" rather than "nothing yet is". */}
      {!isNew && entryId && <EntryHistory entryId={entryId} />}
    </div>
  );
}
