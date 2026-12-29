"use client";

import { useState, useEffect, useCallback } from "react";
import { StickyNote, Plus, Pin, Archive, RefreshCw } from "lucide-react";
import { api, type ApiResp } from "@/lib/api";
import { usePermissions } from "@/lib/auth/AuthContext";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { Input, Textarea } from "@/components/ui/field";
import { getSupabaseClient } from "@/lib/supabase/client";
import { selectAll } from "@/lib/supabase/selectAll";
import { SectionPlaceholder } from "@/components/ui/page-frame";

export interface Instruction {
  id: string; client_id: string; title: string; body: string;
  is_pinned: boolean; created_at?: string;
}

/**
 * Client standing instructions (Amendment v1.1 FR-KB-02). Display + actions only;
 * visibility/authoring is enforced by the backend (assignment-gated). When
 * `pinnedOnly` is set, renders a read-only pinned-card list (for the Overview).
 *
 * `title` exists because one host is not a client: /practice/instructions
 * renders the PRACTICE's own internal client (the firm's books), and headed
 * "Client Instructions" it read as though it listed every client's.
 */
export function ClientInstructions({
  clientId, pinnedOnly = false, title = "Client Instructions",
}: { clientId: string; pinnedOnly?: boolean; title?: string }) {
  // The pair the server asks to add, pin or archive one. A Reviewer reads them and was offered Add (POST-A-447).
  const canWrite = usePermissions().can("client_instruction", "write");
  const [items, setItems] = useState<Instruction[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState({ title: "", body: "", is_pinned: false });
  // This row's request is in flight. These handlers had no loading state at
  // all, so the button was never disabled and a second click sent it again.
  const [rowBusy, setRowBusy] = useState(false);

  // Direct Supabase read (RLS-enforced: knowledge_articles_own_firm /
  // client_instructions_assignment / *_internal_partner_only policies mirror
  // the backend's _assert_client_access + G1 gate) — avoids a FastAPI
  // cold-start for a plain filtered select. Mirrors kb.list_client_instructions'
  // ordering (pinned first, then newest).
  //
  // ARCHIVED ROWS ARE FILTERED HERE AS WELL AS IN THE BACKEND'S LIST: archive
  // is a PATCH setting `is_archived` (migration 430), not a delete, so a read
  // without the predicate shows an archived instruction straight back — and a
  // standing instruction somebody withdrew is exactly the one that must not
  // be followed. `.order("id")` last is the unique tiebreaker selectAll's
  // OFFSET paging needs; the two keys before it are not unique.
  //
  // The PostgREST `error` is CHECKED: selectAll reports a failure there rather
  // than throwing, so reading only `data` rendered an RLS denial or a timeout
  // as "No instructions yet".
  const load = useCallback(async () => {
    if (!clientId) return;
    setLoading(true); setError(null);
    try {
      const supabase = getSupabaseClient();
      const { data, error: readError } = await selectAll(() =>
        supabase.from("client_instructions")
          .select("id, client_id, title, body, is_pinned, created_at")
          .eq("client_id", clientId)
          .eq("is_archived", false)
          .order("is_pinned", { ascending: false })
          .order("created_at", { ascending: false })
          .order("id"));
      if (readError) throw new Error(readError.message);
      setItems((data as Instruction[]) ?? []);
    } catch (e) { setError(e instanceof Error ? e.message : "Failed to load instructions"); }
    finally { setLoading(false); }
  }, [clientId]);
  useEffect(() => { load(); }, [load]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    try { await api.instructions.create(clientId, form); setShowForm(false); setForm({ title: "", body: "", is_pinned: false }); await load(); }
    catch (e) { setError(e instanceof Error ? e.message : "Create failed"); }
  }
  // Both actions SAY when they fail. They used to `catch {}` with a comment
  // that the backend enforces — which it does, by refusing; swallowing the
  // refusal left the CA clicking Archive on an instruction that stayed put
  // (it 500'd on every client until `is_archived` existed) with nothing on
  // screen. The envelope is checked as well as the transport: a refusal can
  // arrive as HTTP 200 with `success: false`.
  async function runRowAction(fn: () => Promise<unknown>, failed: string) {
    setRowBusy(true); setError(null);
    try {
      const res = (await fn()) as ApiResp<unknown> | undefined;
      if (res && res.success === false) throw new Error(res.error || failed);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : failed);
    } finally { setRowBusy(false); }
  }
  function togglePin(i: Instruction) {
    return runRowAction(
      () => api.instructions.update(clientId, i.id, { is_pinned: !i.is_pinned }),
      i.is_pinned ? "Couldn't unpin this instruction." : "Couldn't pin this instruction.");
  }
  function archive(i: Instruction) {
    return runRowAction(
      () => api.instructions.archive(clientId, i.id),
      "Couldn't archive this instruction.");
  }

  const visible = pinnedOnly ? items.filter((i) => i.is_pinned) : items;
  if (loading) return <SectionPlaceholder label="Loading instructions" shape="list" rows={3} />;
  // A pinned-only card with nothing to show renders nothing — but a FAILED
  // read is not "nothing pinned", so the error still shows.
  if (pinnedOnly && visible.length === 0 && !error) return null;

  return (
    <div>
      {!pinnedOnly && (
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2">
            <StickyNote size={16} className="text-brand" />
            <h2 className="text-sm font-semibold text-brand">{title}</h2>
          </div>
          <div className="flex items-center gap-3">
            {canWrite && <button onClick={() => setShowForm((v) => !v)} className="flex items-center gap-1 text-xs px-2.5 py-1 rounded-lg bg-gold text-brand-dark"><Plus size={12} /> Add</button>}
            <button onClick={load} aria-label="Reload" title="Reload" className="text-ps-hint hover:text-brand"><RefreshCw size={13} aria-hidden="true" /></button>
          </div>
        </div>
      )}
      {error && <div className="text-xs text-state-problem mb-2">{error}</div>}
      {showForm && canWrite && (
        <form onSubmit={create} className="mb-3 bg-white border border-ps-border rounded-lg p-3 space-y-2 text-sm">
          <Input aria-label="Title" required placeholder="Title" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} className="px-2 py-1.5" />
          <Textarea aria-label="Standing instruction" placeholder="Standing instruction…" value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} className="px-2 py-1.5" rows={2} />
          <label className="flex items-center gap-2 text-xs text-ps-label"><input type="checkbox" checked={form.is_pinned} onChange={(e) => setForm({ ...form, is_pinned: e.target.checked })} /> Pin to top</label>
          <button type="submit" className="px-3 py-1.5 rounded-lg bg-gold text-brand-dark text-xs">Save</button>
        </form>
      )}
      <div className="space-y-2">
        {visible.map((i) => (
          <div key={i.id} className="bg-white border border-ps-border rounded-lg p-3">
            <div className="flex items-start justify-between gap-2">
              <div>
                <p className="text-sm font-medium text-brand flex items-center gap-1.5">
                  {i.is_pinned && <Pin size={11} className="text-state-attention" />}{i.title}
                </p>
                {i.body && <p className="text-xs text-ps-label mt-0.5 whitespace-pre-wrap">{i.body}</p>}
              </div>
              {!pinnedOnly && canWrite && (
                <div className="flex items-center gap-2 shrink-0">
                  <button disabled={rowBusy} onClick={() => togglePin(i)} title="Pin/unpin" className="text-ps-hint hover:text-state-attention"><Pin size={13} /></button>
                  <button disabled={rowBusy} onClick={() => archive(i)} title="Archive" className="text-ps-hint hover:text-state-problem"><Archive size={13} /></button>
                </div>
              )}
            </div>
          </div>
        ))}
        {!pinnedOnly && visible.length === 0 && (
          <EmptyState
            className="py-6"
            icon={<StickyNote size={24} />}
            title="No instructions yet"
            description="Note how this client wants their work handled, so everyone working on the client sees it."
            action={canWrite ? (
              <EmptyStateActions>
                <EmptyStateAction requires={["client_instruction", "write"]} icon={<Plus size={14} />} label="Add an instruction" onClick={() => setShowForm(true)} />
              </EmptyStateActions>
            ) : undefined}
          />
        )}
      </div>
    </div>
  );
}
