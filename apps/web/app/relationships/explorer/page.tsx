"use client";

import { useState } from "react";
import { Search, Network, ArrowRight } from "lucide-react";
import Link from "next/link";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Skeleton, LoadingRegion } from "@/components/ui/skeleton";
import { getSupabaseClient } from "@/lib/supabase/client";
import { Callout } from "@/components/ui/callout";
import { PageHeader } from "@/components/ui/page-header";
import { ListWindowNotice } from "@/components/lists/ListWindowNotice";
import { windowDescription } from "@/lib/lists/window";
import { useEntityRegister } from "@/lib/relationships/useEntityRegister";
import { doingOf, fetchBounded, jsonPlain, type UntypedJson } from "@/lib/api/failureSentence";
import { errorMessage } from "@/lib/api";

const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function apiFetch(path: string, opts?: RequestInit) {
  const { data: { session } } = await getSupabaseClient().auth.getSession();
  const token = session?.access_token ?? "";
  const doing = doingOf(opts?.method);
  const res = await fetchBounded(`${API}${path}`, {
    ...opts,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts?.headers ?? {}),
    },
  }, doing);
  // A failed status is read by lib/api's `errorMessage`, the one reader of a refusal: FastAPI's `{detail}` carries no `error`, so the
  // server's sentence was lost and the screen said its own fallback or nothing (POST-A-650).
  if (!res.ok) return { success: false, data: null, error: await errorMessage(res) };
  return jsonPlain<UntypedJson>(res, doing);
}

interface Entity {
  id: string;
  full_name: string;
  entity_type: string;
  pan?: string;
  email?: string;
  roles?: { role_type: string; client_id: string; client_name: string | null }[];
  relationships?: { relationship_type: string; from_entity_id: string; to_entity_id: string; related_entity_id: string; related_entity_name: string | null }[];
}

interface ApiResponse<T> {
  success: boolean;
  data: T;
  error: string | null;
}

// An entity's type is a category, not a state, so every type wears the one
// neutral chip and the word says which type it is (POST-A-143: map by role).
const ENTITY_TYPE_CHIP = "bg-ps-muted text-ps-body";

/** The first window of the register this browse list asks for; "Show more" widens it by a hundred at a time. */
const EXPLORER_FIRST_WINDOW = 100;

export default function RelationshipExplorerPage() {
  // The register comes as a window: the server says whether more entities exist than are listed.
  const register = useEntityRegister<Entity>(EXPLORER_FIRST_WINDOW);
  const { entities, loading, error } = register;
  const [selected, setSelected] = useState<Entity | null>(null);
  const [search, setSearch] = useState("");
  // Distinguishes "detail fetch failed" from "genuinely no roles/relationships"
  // — a masked failure previously fell back to the list row's stale data
  // (which never has roles/relationships populated) and rendered identically
  // to a real empty state.
  const [detailError, setDetailError] = useState<string | null>(null);

  async function handleSelect(entity: Entity) {
    // Load full entity data (includes embedded roles + relationships)
    setSelected(entity);
    setDetailError(null);
    try {
      const json: ApiResponse<Entity> = await apiFetch(`/api/relationships/entities/${entity.id}`);
      if (json.success) setSelected(json.data);
      else setDetailError(json.error ?? "Couldn't load this entity's roles and relationships.");
    } catch (e) {
      setDetailError(e instanceof Error ? e.message : "Couldn't load this entity's roles and relationships.");
    }
  }

  const filtered = entities.filter((e) => {
    const q = search.toLowerCase();
    return (
      !q ||
      e.full_name.toLowerCase().includes(q) ||
      (e.pan ?? "").toLowerCase().includes(q) ||
      (e.email ?? "").toLowerCase().includes(q)
    );
  });

  return (
    <div className="p-4 sm:p-6 space-y-5 bg-ps-bg min-h-full">
      <PageHeader
        icon={<Network size={20} className="text-brand" />}
        title="Relationship Explorer"
        subtitle="Select an entity to explore its roles and relationships"
      />

      {error && <Callout tone="problem">{error}</Callout>}

      <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
        {/* Left — entity list */}
        <div className="md:col-span-1 space-y-3">
          <div className="relative">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-ps-hint" />
            <input aria-label="Search entities"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search entities…"
              className="w-full pl-9 pr-3 py-2 text-sm bg-white border border-ps-border-strong rounded-lg text-ps-ink placeholder:text-ps-hint focus:outline-none focus:ring-2 focus:ring-brand/20 focus:border-brand"
            />
          </div>
          {loading ? (
            <LoadingRegion label="Loading entities" className="space-y-1.5">
              {[1, 2, 3, 4].map((i) => (
                <div key={i} className="px-4 py-3 rounded-lg border border-ps-border bg-white space-y-1.5">
                  <Skeleton className="h-3 w-32" />
                  <Skeleton className="h-4 w-16 rounded-full" />
                </div>
              ))}
            </LoadingRegion>
          ) : filtered.length === 0 ? (
            <p className="text-sm text-ps-hint py-4 text-center">
              {register.window?.hasMore && entities.length > 0
                ? "None of the entities listed match. More exist that are not listed; show more to search them."
                : "No entities found"}
            </p>
          ) : (
            <div className="space-y-1.5 max-h-[60vh] overflow-y-auto">
              {filtered.map((e) => (
                <button
                  key={e.id}
                  onClick={() => handleSelect(e)}
                  className={`w-full text-left px-4 py-3 rounded-lg border transition-colors ${
                    selected?.id === e.id
                      ? "bg-brand-light/30 border-brand/30"
                      : "bg-white border-ps-border hover:bg-ps-hover"
                  }`}
                >
                  <p className="text-xs font-medium text-ps-ink truncate">{e.full_name}</p>
                  <div className="flex items-center gap-2 mt-1">
                    <Badge className={`text-3xs px-1.5 ${ENTITY_TYPE_CHIP}`}>
                      {e.entity_type}
                    </Badge>
                    {e.pan && <span className="text-3xs text-ps-hint font-mono">{e.pan}</span>}
                  </div>
                </button>
              ))}
            </div>
          )}
          {register.window && (
            <ListWindowNotice
              hasMore={register.window.hasMore}
              what={windowDescription(register.window.limit, "entities", "first", "by name")}
              limit={register.window.limit}
              maxLimit={register.window.maxLimit}
              onShowMore={register.showMore}
              busy={register.moreBusy}
            />
          )}
        </div>

        {/* Right — relationship detail */}
        <div className="md:col-span-2">
          {!selected ? (
            <Card className="bg-white border-ps-border shadow-sm h-full flex items-center justify-center">
              <CardContent className="py-16 text-center">
                <Network size={40} className="text-ps-hint mx-auto mb-3" />
                <p className="text-sm text-ps-hint">Select an entity to explore relationships</p>
              </CardContent>
            </Card>
          ) : (
            <div className="space-y-4">
              {/* Entity header */}
              <Card className="bg-white border-ps-border shadow-sm">
                <CardContent className="p-5">
                  <div className="flex items-start justify-between">
                    <div>
                      <h2 className="text-base font-semibold text-brand">{selected.full_name}</h2>
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mt-1">
                        <Badge className={`text-3xs ${ENTITY_TYPE_CHIP}`}>
                          {selected.entity_type}
                        </Badge>
                        {selected.pan && <span className="text-xs text-ps-hint font-mono">PAN: {selected.pan}</span>}
                        {selected.email && <span className="text-xs text-ps-hint break-words min-w-0">{selected.email}</span>}
                      </div>
                    </div>
                    <Link
                      href={`/relationships/${selected.id}`}
                      className="text-xs text-brand hover:text-brand/70 flex items-center gap-1"
                    >
                      View Full Profile <ArrowRight size={12} />
                    </Link>
                  </div>
                </CardContent>
              </Card>

              {/* Roles */}
              {(selected.roles ?? []).length > 0 && (
                <Card className="bg-white border-ps-border shadow-sm">
                  <CardContent className="p-5">
                    <h3 className="text-xs font-semibold text-ps-hint uppercase tracking-wide mb-3">
                      Client Roles ({selected.roles!.length})
                    </h3>
                    <div className="space-y-2">
                      {selected.roles!.map((r, i) => (
                        <div key={i} className="flex items-center gap-3 px-3 py-2 bg-ps-bg rounded-md">
                          <Badge className="bg-ps-muted text-ps-body text-3xs">{r.role_type}</Badge>
                          <span className="text-xs text-ps-body">{r.client_name ?? "Its name could not be read"}</span>
                        </div>
                      ))}
                    </div>
                  </CardContent>
                </Card>
              )}

              {/* Relationships */}
              {(selected.relationships ?? []).length > 0 && (
                <Card className="bg-white border-ps-border shadow-sm">
                  <CardContent className="p-5">
                    <h3 className="text-xs font-semibold text-ps-hint uppercase tracking-wide mb-3">
                      Entity Relationships ({selected.relationships!.length})
                    </h3>
                    <div className="space-y-2">
                      {selected.relationships!.map((r, i) => {
                        // The link is written one way ("A is a Director of B"), so whoever it is written FROM is drawn first.
                        const isFrom = r.from_entity_id === selected.id;
                        const other = (
                          <button
                            onClick={() => { const e = entities.find((e) => e.id === r.related_entity_id); if (e) handleSelect(e); }}
                            className="text-xs text-brand hover:underline"
                          >
                            {r.related_entity_name ?? "Their name could not be read"}
                          </button>
                        );
                        const self = <span className="text-xs text-ps-ink">{selected.full_name}</span>;
                        return (
                          <div key={i} className="flex items-center gap-3 px-3 py-2 bg-ps-bg rounded-md max-sm:flex-wrap">
                            {isFrom ? self : other}
                            <ArrowRight size={12} className="text-brand shrink-0" />
                            <Badge className="bg-brand/10 text-brand text-3xs">{r.relationship_type}</Badge>
                            <ArrowRight size={12} className="text-brand shrink-0" />
                            {isFrom ? other : self}
                          </div>
                        );
                      })}
                    </div>
                  </CardContent>
                </Card>
              )}

              {detailError && (
                <Card className="bg-white border-ps-border shadow-sm">
                  <CardContent className="py-10 text-center space-y-2">
                    <p className="text-sm text-state-problem font-medium">{detailError}</p>
                    <button
                      onClick={() => handleSelect(selected)}
                      className="text-xs px-3 py-1 border border-ps-border rounded hover:bg-ps-hover text-ps-body"
                    >
                      Retry
                    </button>
                  </CardContent>
                </Card>
              )}

              {!detailError && (selected.roles ?? []).length === 0 && (selected.relationships ?? []).length === 0 && (
                <Card className="bg-white border-ps-border shadow-sm">
                  <CardContent className="py-10 text-center">
                    <p className="text-sm text-ps-hint">No roles or relationships recorded</p>
                  </CardContent>
                </Card>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
