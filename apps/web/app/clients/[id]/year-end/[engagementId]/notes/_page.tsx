"use client";

import { useEffect, useState, useCallback } from "react";
import { objectOrNull } from "@/lib/api/shape";
import { Sparkles, Lock, Unlock, ChevronDown, ChevronRight, Loader2 } from "lucide-react";
import { yearEndApi, type NoteToAccount, type NoteData } from "@/lib/api/yearEnd";
import { getSupabaseClient } from "@/lib/supabase/client";
import { Skeleton, LoadingRegion } from "@/components/ui/skeleton";
import { useEngagementId } from "../_engagementId";
import { ValueMovement } from "@/components/fixed-assets/ValueMovement";
import { GapList } from "@/components/ui/callout";
import { formatDate } from "@/lib/dates/format";
import { EmptyState } from "@/components/ui/states";
import { EmptyStateAction, EmptyStateActions } from "@/components/ui/empty-state-action";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/field";
import { usePermissions } from "@/lib/auth/AuthContext";

const TYPE_BADGE: Record<string, string> = {
  auto: "bg-brand-surface text-brand",
  manual: "bg-ps-muted text-ps-label",
};

function noteType(note: NoteToAccount): "auto" | "manual" {
  if (note.type) return note.type;
  return note.is_auto_generated ? "auto" : "manual";
}

function noteNumber(note: NoteToAccount): number {
  return note.note_number ?? note.sequence_no ?? 0;
}

export default function NotesPage() {
  // window.location, not useParams(): on the deployed static export every
  // dynamic segment is "_placeholder" (see ../_engagementId.ts).
  const engagementId = useEngagementId();

  const [notes, setNotes] = useState<NoteToAccount[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [editContent, setEditContent] = useState<Record<string, string>>({});
  const [savingId, setSavingId] = useState<string | null>(null);
  const [lockingId, setLockingId] = useState<string | null>(null);
  const mayLock = usePermissions().can("year_end", "approve");
  const [toast, setToast] = useState<{ msg: string; ok: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      // Plain filtered select (notes_to_accounts, RLS-scoped to the firm) —
      // no server-side computation for an existing list, so read directly
      // instead of round-tripping through the FastAPI backend. Mirrors
      // routers/year_end_notes.py::list_notes (same table, engagement_id
      // filter, sequence_no ordering). Note *generation* is a separate,
      // button-gated write (generateAll below) and stays backend-routed.
      // `year_end_notes`, NOT `notes_to_accounts`. Migration 067 named the table
      // notes_to_accounts; production was built by a divergent Studio migration
      // that called it year_end_notes, and migration 252's audit resolved the
      // split by repointing the ROUTERS at the real name rather than creating a
      // duplicate table. This query was missed in that pass, so it has been
      // asking PostgREST for a table production does not have — the Notes tab
      // could not load for anyone.
      //
      // The repository's migrations still describe notes_to_accounts, so the
      // schema replay in CI builds it and every static check here passes. That
      // is exactly the blind spot migration 252's header warns about: CI
      // validates the schema the repository DESCRIBES, not the one production
      // HAS.
      const supabase = getSupabaseClient();
      const { data, error: sbError } = await supabase
        .from("year_end_notes")
        .select("*")
        .eq("engagement_id", engagementId)
        .order("sequence_no");
      if (sbError) throw sbError;
      setNotes((data as NoteToAccount[]) ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load");
    } finally {
      setLoading(false);
    }
  }, [engagementId]);

  useEffect(() => { load(); }, [load]);

  function showToast(msg: string, ok: boolean) {
    setToast({ msg, ok });
    setTimeout(() => setToast(null), 4000);
  }

  async function handleGenerateAll() {
    setGenerating(true);
    try {
      const res = await yearEndApi.notes.generateAll(engagementId);
      if (!res.success) throw new Error(res.error ?? "Failed to generate notes");
      setNotes(res.data ?? []);
      showToast("All notes generated successfully", true);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Failed to generate", false);
    } finally {
      setGenerating(false);
    }
  }

  async function handleSave(note: NoteToAccount) {
    const content = editContent[note.id] ?? note.content ?? "";
    setSavingId(note.id);
    try {
      const res = await yearEndApi.notes.update(engagementId, note.id, { content });
      if (!res.success) throw new Error(res.error ?? "Failed to save");
      const updated = objectOrNull<NoteToAccount>(res.data);
      if (!updated) throw new Error("The answer came back in a form this screen cannot read. Reload to see the current state.");
      setNotes((prev) => prev.map((n) => (n.id === note.id ? updated : n)));
      setEditContent((prev) => { const n = { ...prev }; delete n[note.id]; return n; });
      showToast("Note saved", true);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Save failed", false);
    } finally {
      setSavingId(null);
    }
  }

  async function handleLock(note: NoteToAccount) {
    setLockingId(note.id);
    try {
      const res = await yearEndApi.notes.lock(engagementId, note.id);
      if (!res.success) throw new Error(res.error ?? "Failed to lock");
      const updated = objectOrNull<NoteToAccount>(res.data);
      if (!updated) throw new Error("The answer came back in a form this screen cannot read. Reload to see the current state.");
      setNotes((prev) => prev.map((n) => (n.id === note.id ? updated : n)));
      showToast("Note locked", true);
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Lock failed", false);
    } finally {
      setLockingId(null);
    }
  }

  if (loading) {
    return (
      <LoadingRegion label="Loading the notes" className="p-4 sm:p-6 space-y-2 max-w-3xl mx-auto">
        {[...Array(4)].map((_, i) => (
          <div key={i} className="bg-white rounded-xl border border-ps-border px-4 py-3 flex items-center gap-3 shadow-sm">
            <Skeleton className="h-3.5 w-3.5 rounded-sm shrink-0" />
            <Skeleton className="h-3 w-16 shrink-0" />
            <Skeleton className="h-4 w-20 rounded-full shrink-0" />
            <Skeleton className="h-3 flex-1" />
          </div>
        ))}
      </LoadingRegion>
    );
  }

  if (error) {
    return (
      <div className="p-4 sm:p-6">
        <div className="bg-state-problem-surface border border-state-problem-border rounded-xl px-4 py-4 text-sm text-state-problem">
          {error}
          <button onClick={load} className="ml-3 underline text-xs">Retry</button>
        </div>
      </div>
    );
  }

  return (
    <div className="p-4 sm:p-6 space-y-4 max-w-3xl mx-auto">
      {toast && (
        <div className={`rounded-lg px-4 py-3 text-xs font-medium border ${toast.ok ? "bg-state-ready-surface border-state-ready-border text-state-ready" : "bg-state-problem-surface border-state-problem-border text-state-problem"}`}>
          {toast.msg}
        </div>
      )}

      {/* Header */}
      <div className="flex items-center justify-between">
        <p className="text-xs font-semibold text-ps-body">
          {notes.length} note{notes.length !== 1 ? "s" : ""}
        </p>
        <Button variant="plain" size="none"
          onClick={handleGenerateAll}
          disabled={generating}
          className="flex items-center gap-1.5 text-xs bg-gold text-brand-dark px-3 py-1.5 rounded-lg hover:bg-gold-hover disabled:opacity-50"
        >
          {generating ? <Loader2 size={12} className="animate-spin" /> : <Sparkles size={12} />}
          {generating ? "Generating…" : "Auto-Generate All Notes"}
        </Button>
      </div>

      {notes.length === 0 && (
        <div className="bg-white rounded-xl border border-ps-border shadow-sm">
          <EmptyState
            icon={<Sparkles size={28} />}
            title="No notes yet"
            description="Generate the standard notes to the financial statements from the ledger, then edit and lock each one."
            action={
              <EmptyStateActions>
                <EmptyStateAction requires={["year_end", "write"]} icon={<Sparkles size={14} />} label="Auto-Generate All Notes"
                  onClick={() => handleGenerateAll()} />
              </EmptyStateActions>
            }
          />
        </div>
      )}

      {/* Notes list */}
      <div className="space-y-2">
        {notes.map((note) => {
          const isExpanded = expandedId === note.id;
          const isEditing = note.id in editContent;
          const contentValue = isEditing ? editContent[note.id] : (note.content ?? "");

          return (
            <div key={note.id} className="bg-white rounded-xl border border-ps-border overflow-hidden shadow-sm">
              {/* Header row */}
              <div
                className="px-4 py-3 flex items-center gap-3 cursor-pointer hover:bg-ps-bg"
                onClick={() => setExpandedId(isExpanded ? null : note.id)}
              >
                {isExpanded ? (
                  <ChevronDown size={14} className="text-ps-hint flex-shrink-0" />
                ) : (
                  <ChevronRight size={14} className="text-ps-hint flex-shrink-0" />
                )}
                <span className="text-xs font-semibold text-ps-body min-w-[56px]">
                  Note {noteNumber(note)}
                </span>
                <span className={`text-3xs font-medium px-1.5 py-0.5 rounded-full ${TYPE_BADGE[noteType(note)] ?? "bg-ps-muted text-ps-label"}`}>
                  {noteType(note) === "auto" ? "Auto-generated" : "Manual"}
                </span>
                <p className="text-xs text-ps-label flex-1 truncate">{note.title}</p>
                {note.is_locked && (
                  <span title="Locked"><Lock size={12} className="text-ps-hint flex-shrink-0" /></span>
                )}
              </div>

              {/* Expanded content */}
              {isExpanded && (
                <div className="border-t border-ps-border px-4 py-3 space-y-3">
                  {noteType(note) === "auto" ? (
                    // Auto-generated notes: display as formatted read-only view
                    <>
                      <AutoNoteContent content={note.content} locked={note.is_locked} />
                      {/* FA-05. The movement is what Schedule III Division I
                          asks for — opening, additions, deductions, closing —
                          and the router has always computed it into
                          `note_data`. The screen rendered `note.content` and
                          nothing else, so the CA rebuilt the schedule by hand
                          from a note that already held it. */}
                      <FixedAssetMovement data={note.note_data} />
                    </>
                  ) : (
                    // Manual notes: editable textarea
                    <div className="space-y-2">
                      {note.is_locked ? (
                        <p className="text-xs text-ps-label whitespace-pre-wrap bg-ps-bg rounded-lg p-3">
                          {note.content || "(empty)"}
                        </p>
                      ) : (
                        <>
                          <Textarea aria-label={`Text of the note: ${note.title}`}
                            value={contentValue}
                            onChange={(e) => setEditContent((prev) => ({ ...prev, [note.id]: e.target.value }))}
                            rows={5}
                            size="sm" className="font-mono px-3 py-2"
                            placeholder="Enter note content…"
                          />
                          {isEditing && (
                            <div className="flex gap-2 justify-end">
                              <button
                                onClick={() => setEditContent((prev) => { const n = { ...prev }; delete n[note.id]; return n; })}
                                className="text-xs px-3 py-1.5 border border-ps-border rounded hover:bg-ps-bg"
                              >
                                Discard
                              </button>
                              <Button variant="plain" size="none"
                                onClick={() => handleSave(note)}
                                disabled={savingId === note.id}
                                className="text-xs px-3 py-1.5 bg-gold text-brand-dark rounded hover:bg-gold-hover disabled:opacity-50 flex items-center gap-1"
                              >
                                {savingId === note.id && <Loader2 size={10} className="animate-spin" />}
                                Save
                              </Button>
                            </div>
                          )}
                          {!isEditing && (
                            <button
                              onClick={() => setEditContent((prev) => ({ ...prev, [note.id]: note.content ?? "" }))}
                              className="text-xs text-link hover:underline"
                            >
                              Edit
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  )}

                  {/* Lock button. Locking asks `year_end` `approve` (a Manager or a Partner) and was offered to an Executive,
                      who was refused (POST-A-455). */}
                  {!note.is_locked && mayLock && (
                    <div className="flex justify-end pt-1">
                      <Button variant="plain" size="none"
                        onClick={() => handleLock(note)}
                        disabled={lockingId === note.id}
                        className="flex items-center gap-1.5 text-xs text-ps-label hover:text-ps-body border border-ps-border px-3 py-1.5 rounded-lg hover:bg-ps-bg"
                      >
                        {lockingId === note.id ? (
                          <Loader2 size={11} className="animate-spin" />
                        ) : (
                          <Lock size={11} />
                        )}
                        Lock Note
                      </Button>
                    </div>
                  )}
                  {note.is_locked && (
                    <div className="flex items-center gap-1.5 text-3xs text-ps-hint">
                      <Unlock size={10} /> Note is locked: it is kept as it is, and is neither edited nor regenerated.
                    </div>
                  )}

                  <p className="text-3xs text-ps-hint">
                    Updated {formatDate(note.updated_at)}
                  </p>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ── Auto-generated note renderer ───────────────────────────────────────────

function rs(paise: number | undefined): string {
  return `₹${((paise ?? 0) / 100).toLocaleString("en-IN", {
    minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** The Schedule III fixed-assets movement, where the note carries one.
 *
 *  Renders nothing at all for every other note type — this is the only
 *  `note_data` shape any screen reads, and a component that guessed at the
 *  others would print a different table for each of six notes. */
function FixedAssetMovement({ data }: { data?: NoteData | null }) {
  const classes = data?.classes;
  const totals = data?.totals;
  if (!classes?.length || !totals) return null;
  const gaps = data?.statutory_gaps ?? [];

  return (
    <div className="space-y-2">
      <div className="overflow-x-auto rounded-lg border border-ps-border">
        <table className="w-full text-2xs">
          <thead>
            <tr className="bg-ps-bg text-ps-label">
              <th className="px-3 py-2 text-left font-semibold">Class</th>
              <th className="px-2 py-2 text-right font-semibold">Opening</th>
              <th className="px-2 py-2 text-right font-semibold">Additions</th>
              <th className="px-2 py-2 text-right font-semibold">Deductions</th>
              <th className="px-2 py-2 text-right font-semibold">Closing</th>
              <th className="px-2 py-2 text-right font-semibold">Charge</th>
              <th className="px-2 py-2 text-right font-semibold">Closing depn</th>
              <th className="px-3 py-2 text-right font-semibold">Net block</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-ps-border">
            {classes.map((c) => (
              <tr key={c.asset_class}>
                <td className="px-3 py-1.5 text-ps-ink whitespace-nowrap">{c.asset_class}</td>
                <td className="px-2 py-1.5 text-right font-mono text-ps-label">{rs(c.opening_gross_paise)}</td>
                <td className="px-2 py-1.5 text-right font-mono text-ps-label">{rs(c.additions_paise)}</td>
                <td className="px-2 py-1.5 text-right font-mono text-ps-label">{rs(c.deductions_paise)}</td>
                <td className="px-2 py-1.5 text-right font-mono text-ps-ink">{rs(c.closing_gross_paise)}</td>
                <td className="px-2 py-1.5 text-right font-mono text-ps-label">{rs(c.charge_paise)}</td>
                <td className="px-2 py-1.5 text-right font-mono text-ps-label">{rs(c.closing_accum_paise)}</td>
                <td className="px-3 py-1.5 text-right font-mono font-semibold text-ps-ink">{rs(c.closing_net_paise)}</td>
              </tr>
            ))}
            <tr className="bg-ps-bg font-semibold text-ps-ink">
              <td className="px-3 py-1.5">Total</td>
              <td className="px-2 py-1.5 text-right font-mono">{rs(totals.opening_gross_paise)}</td>
              <td className="px-2 py-1.5 text-right font-mono">{rs(totals.additions_paise)}</td>
              <td className="px-2 py-1.5 text-right font-mono">{rs(totals.deductions_paise)}</td>
              <td className="px-2 py-1.5 text-right font-mono">{rs(totals.closing_gross_paise)}</td>
              <td className="px-2 py-1.5 text-right font-mono">{rs(totals.charge_paise)}</td>
              <td className="px-2 py-1.5 text-right font-mono">{rs(totals.closing_accum_paise)}</td>
              <td className="px-3 py-1.5 text-right font-mono">{rs(totals.closing_net_paise)}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <ValueMovement classes={classes} totals={totals} disclosures={data?.disclosures} />
      {/* "does not account for" is a WITHHELD statement, not a warning: the
          figure below is what the ledger holds and these are the things it
          cannot see. Amber said the note was wrong. */}
      <GapList gaps={gaps} tone="withheld" title="What this note does not account for" />
    </div>
  );
}


interface NoteTable { headers: string[]; rows: (string | number)[][]; summary?: string }

/** A generated note is a table written as JSON. Null for one that is not, which is shown as the text it is. */
function tableOf(content: string): NoteTable | null {
  try {
    const parsed = JSON.parse(content) as Partial<NoteTable> | null;
    return Array.isArray(parsed?.headers) && Array.isArray(parsed.rows) && parsed.rows.every(Array.isArray) ? (parsed as NoteTable) : null;
  } catch {
    return null;
  }
}

function AutoNoteContent({ content, locked }: { content: string | null; locked: boolean }) {
  if (!content) {
    return <p className="text-xs text-ps-hint">No content generated yet.</p>;
  }

  const parsed = tableOf(content);
  if (parsed) {
    return (
      <div className="space-y-2">
        {parsed.summary && (
          <p className="text-xs text-ps-label">{parsed.summary}</p>
        )}
        <div className="overflow-x-auto">
          <table className="w-full text-xs border-collapse">
            <thead>
              <tr className="border-b border-ps-border text-ps-label bg-ps-bg">
                {parsed.headers.map((h, i) => (
                  <th key={i} className="py-2 px-3 text-left font-semibold text-3xs">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-ps-border">
              {parsed.rows.map((row, ri) => (
                <tr key={ri} className="hover:bg-ps-bg">
                  {row.map((cell, ci) => (
                    <td key={ci} className="py-1.5 px-3 text-ps-body">
                      {typeof cell === "number"
                        ? new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2 }).format(cell / 100)
                        : cell}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {locked && <p className="text-3xs text-ps-hint">🔒 Locked</p>}
      </div>
    );
  }

  return (
    <p className="text-xs text-ps-label whitespace-pre-wrap bg-ps-bg rounded-lg p-3">
      {content}
    </p>
  );
}
