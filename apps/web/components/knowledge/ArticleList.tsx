"use client";
/**
 * The list of knowledge-base articles, on the firm's page and on a client's (POST-B-287, POST-A-779).
 *
 * One component because the two lists had drifted: a client's article was a title that opened nothing, so its text could be written and
 * never read again, and on neither page could an article be changed or put away, although the server has kept versions from the start. A
 * text that could not be read was shown as "No content."; it is said now.
 *
 * `openId` is the article a link names (the global search opens one here): it opens once, when the list first holds it.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Archive, ChevronDown, ChevronRight, Pencil, RotateCcw } from "lucide-react";
import { api, type ApiResp } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { confirmDialog } from "@/components/ui/confirm-dialog";
import { LoadingRegion, SkeletonText } from "@/components/ui/skeleton";
import { failureSentence } from "@/lib/api/failureSentence";
import { formatDate } from "@/lib/dates/format";

export interface Article {
  id: string; title: string; current_version: number; tags?: string[]; updated_at?: string;
  scope?: string; department?: string | null; client_id?: string | null; is_archived?: boolean;
  /** Where the searched words were found, when the list answers a search: the server reads the title and the current text. */
  matched_in?: string[];
}
interface Version { version: number; changed_by?: string | null; changed_at?: string }

/** The server found the searched words in this article's current text and not in its title, so the title alone does not
 *  show why it is listed. */
function foundInTextOnly(a: Article): boolean {
  return Array.isArray(a.matched_in) && a.matched_in.includes("text") && !a.matched_in.includes("title");
}

export function ArticleList({ articles, canAuthor, openId, onChanged }: {
  articles: Article[];
  canAuthor: boolean;
  openId?: string | null;
  /** An article was changed, restored or archived: read the list again. */
  onChanged: () => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const [text, setText] = useState<string | null>(null);
  const [versions, setVersions] = useState<Version[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const [draft, setDraft] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const latest = useRef(0);

  const read = useCallback(async (id: string) => {
    const run = ++latest.current;
    setOpen(id); setText(null); setVersions([]); setProblem(null); setDraft(null);
    try {
      const [a, v] = await Promise.all([
        api.knowledge.getArticle(id) as Promise<ApiResp<Article & { content?: string }>>,
        api.knowledge.listVersions(id) as Promise<ApiResp<Version[]>>,
      ]);
      if (run !== latest.current) return;
      setText(a.data?.content ?? "");
      setVersions(v.data ?? []);
    } catch (e) {
      if (run === latest.current) setProblem(failureSentence(e, "The article could not be read.", "read"));
    }
  }, []);

  const linked = useRef<string | null>(null);
  useEffect(() => {
    if (!openId || linked.current === openId || !articles.some((a) => a.id === openId)) return;
    linked.current = openId;
    void read(openId);
    document.getElementById(`article-${openId}`)?.scrollIntoView({ block: "center" });
  }, [openId, articles, read]);

  async function change(failure: string, write: () => Promise<unknown>, id: string, stays: boolean) {
    setBusy(true);
    setProblem(null);
    try {
      const res = (await write()) as { success?: boolean; error?: string | null } | null;
      if (res && res.success === false) throw new Error(res.error ?? failure);
      onChanged();
      if (stays) await read(id); else setOpen(null);
    } catch (e) {
      setProblem(failureSentence(e, failure));
    } finally {
      setBusy(false);
    }
  }
  const save = (id: string) => change("The change was not saved.", () => api.knowledge.editArticle(id, draft ?? ""), id, true);
  const restore = (id: string, version: number) => change("Couldn't restore that version.", () => api.knowledge.restoreVersion(id, version), id, true);
  async function archive(a: Article) {
    const yes = await confirmDialog({ title: "Archive this article?", message: `"${a.title}" leaves the list and the search. Its versions are kept.`, confirmLabel: "Archive" });
    if (yes) await change("The article was not archived.", () => api.knowledge.archiveArticle(a.id), a.id, false);
  }

  return (
    <>
      {articles.map((a) => (
        <div key={a.id} id={`article-${a.id}`} className="bg-white border border-ps-border rounded-xl shadow-sm">
          <button type="button" disabled={busy} aria-expanded={open === a.id} onClick={() => (open === a.id ? setOpen(null) : void read(a.id))}
            className="w-full flex items-center justify-between gap-3 px-4 py-3 text-left">
            <span className="min-w-0">
              <span className="block text-sm font-medium text-brand">{a.title}</span>
              <span className="block text-2xs text-ps-hint mt-0.5">
                {[a.scope && a.scope !== "client" ? `${a.scope}${a.department ? ` · ${a.department}` : ""}` : null, `v${a.current_version}`, a.tags?.join(", ")].filter(Boolean).join(" · ")}
              </span>
              {foundInTextOnly(a) && (
                <span className="block text-2xs text-ps-label mt-0.5" data-testid={`article-${a.id}-found-in-text`}>
                  The words are in the article&rsquo;s text, not its title.
                </span>
              )}
            </span>
            {open === a.id ? <ChevronDown size={14} className="shrink-0 text-ps-hint" /> : <ChevronRight size={14} className="shrink-0 text-ps-hint" />}
          </button>
          {open === a.id && (
            <div className="border-t border-ps-border px-4 py-3 space-y-3">
              {problem && <Callout tone="problem">{problem}</Callout>}
              {text === null && !problem && <LoadingRegion label="Loading the article"><SkeletonText lines={3} /></LoadingRegion>}
              {text !== null && draft === null && (
                <p className="text-sm text-ps-body whitespace-pre-wrap">{text || <span className="text-ps-hint">Nothing is written in it.</span>}</p>
              )}
              {draft !== null && (
                <div className="space-y-2">
                  <textarea aria-label="Article text" value={draft} onChange={(e) => setDraft(e.target.value)} rows={10}
                    className="w-full rounded-lg border border-ps-border px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-brand" />
                  <div className="flex gap-2">
                    <Button size="sm" onClick={() => save(a.id)} disabled={busy || draft === text}>Save as a new version</Button>
                    <Button size="sm" variant="outline" onClick={() => setDraft(null)} disabled={busy}>Cancel</Button>
                  </div>
                </div>
              )}
              {canAuthor && text !== null && draft === null && (
                <div className="flex gap-2">
                  <Button size="sm" variant="outline" className="gap-1.5 text-xs" disabled={busy} onClick={() => setDraft(text)}><Pencil size={12} /> Edit</Button>
                  <Button size="sm" variant="outline" className="gap-1.5 text-xs" disabled={busy} onClick={() => archive(a)}><Archive size={12} /> Archive</Button>
                </div>
              )}
              {versions.length > 1 && (
                <div>
                  <p className="text-2xs font-medium text-ps-hint uppercase mb-1">Version history</p>
                  <ul className="space-y-1">
                    {versions.map((v) => (
                      <li key={v.version} className="flex items-center justify-between text-xs text-ps-label">
                        <span>v{v.version}{v.changed_at ? ` · ${formatDate(v.changed_at)}` : ""}</span>
                        {canAuthor && v.version !== a.current_version && (
                          <Button variant="plain" size="none" spinner={false} disabled={busy} onClick={() => restore(a.id, v.version)} className="flex items-center gap-1 text-link hover:underline"><RotateCcw size={11} /> Restore</Button>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </div>
      ))}
      {openId && articles.length > 0 && !articles.some((a) => a.id === openId) && linked.current !== openId && (
        <p className="text-xs text-ps-label">The article that link names is not in this list. It may have been archived.</p>
      )}
    </>
  );
}
