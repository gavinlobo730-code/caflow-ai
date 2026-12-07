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
  roles?: { role_type: string; client_id: string }[];
  relationships?: { relationship_type: string; from_entity_id: string; to_entity_id: string }[];
}

interface ApiResponse<T> {
  success: boolean;
  data: T;
  error: string | null;
}

const ENTITY_TYPE_COLORS: Record<string, string> = {
  Individual:        "bg-gray-100 text-gray-600",
  Proprietorship:    "bg-blue-100 text-blue-700",
  Partnership:       "bg-violet-100 text-violet-700",
  LLP:               "bg-purple-100 text-purple-700",
  "Private Limited": "bg-cyan-100 text-cyan-700",
  "Public Limited":  "bg-teal-100 text-teal-700",
  Trust:             "bg-emerald-100 text-emerald-700",
  Society:           "bg-green-100 text-green-700",
  HUF:               "bg-yellow-100 text-yellow-700",
  Other:             "bg-gray-100 text-gray-600",
};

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
    <div className="p-6 space-y-5 bg-ps-bg min-h-full">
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
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
            <input aria-label="Search entities"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search entities…"
              className="w-full pl-9 pr-3 py-2 text-sm bg-white border border-gray-300 rounded-lg text-gray-900 placeholder:text-ps-hint focus:outline-none focus:ring-2 focus:ring-brand/20 focus:border-brand"
            />
          </div>
          {loading ? (
            <LoadingRegion label="Loading entities" className="space-y-1.5">
              {[1, 2, 3, 4].map((i) => (
                <div key={i} className="px-4 py-3 rounded-lg border border-gray-200 bg-white space-y-1.5">
                  <Skeleton className="h-3 w-32" />
                  <Skeleton className="h-4 w-16 rounded-full" />
                </div>
              ))}
            </LoadingRegion>
          ) : filtered.length === 0 ? (
            <p className="text-sm text-gray-500 py-4 text-center">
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
                      : "bg-white border-gray-200 hover:bg-gray-50"
                  }`}
                >
                  <p className="text-xs font-medium text-gray-800 truncate">{e.full_name}</p>
                  <div className="flex items-center gap-2 mt-1">
                    <Badge className={`text-3xs px-1.5 ${ENTITY_TYPE_COLORS[e.entity_type] ?? "bg-gray-100 text-gray-600"}`}>
                      {e.entity_type}
                    </Badge>
                    {e.pan && <span className="text-3xs text-gray-500 font-mono">{e.pan}</span>}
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
            <Card className="bg-white border-gray-200 shadow-sm h-full flex items-center justify-center">
              <CardContent className="py-16 text-center">
                <Network size={40} className="text-gray-300 mx-auto mb-3" />
                <p className="text-sm text-gray-500">Select an entity to explore relationships</p>
              </CardContent>
            </Card>
          ) : (
            <div className="space-y-4">
              {/* Entity header */}
              <Card className="bg-white border-gray-200 shadow-sm">
                <CardContent className="p-5">
                  <div className="flex items-start justify-between">
                    <div>
                      <h2 className="text-base font-semibold text-brand">{selected.full_name}</h2>
                      <div className="flex items-center gap-3 mt-1">
                        <Badge className={`text-3xs ${ENTITY_TYPE_COLORS[selected.entity_type] ?? "bg-gray-100 text-gray-600"}`}>
                          {selected.entity_type}
                        </Badge>
                        {selected.pan && <span className="text-xs text-gray-500 font-mono">PAN: {selected.pan}</span>}
                        {selected.email && <span className="text-xs text-gray-500">{selected.email}</span>}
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
                <Card className="bg-white border-gray-200 shadow-sm">
                  <CardContent className="p-5">
                    <h3 className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-3">
                      Client Roles ({selected.roles!.length})
                    </h3>
                    <div className="space-y-2">
                      {selected.roles!.map((r, i) => (
                        <div key={i} className="flex items-center gap-3 px-3 py-2 bg-gray-50 rounded-md">
                          <Badge className="bg-blue-100 text-blue-700 text-3xs">{r.role_type}</Badge>
                          <span className="text-xs text-gray-500 font-mono">{r.client_id.slice(0, 12)}…</span>
                        </div>
                      ))}
                    </div>
                  </CardContent>
                </Card>
              )}

              {/* Relationships */}
              {(selected.relationships ?? []).length > 0 && (
                <Card className="bg-white border-gray-200 shadow-sm">
                  <CardContent className="p-5">
                    <h3 className="text-xs font-semibold text-gray-500 uppercase tracking-wide mb-3">
                      Entity Relationships ({selected.relationships!.length})
                    </h3>
                    <div className="space-y-2">
                      {selected.relationships!.map((r, i) => {
                        const isFrom = r.from_entity_id === selected.id;
                        const otherId = isFrom ? r.to_entity_id : r.from_entity_id;
                        const otherEntity = entities.find((e) => e.id === otherId);
                        return (
                          <div key={i} className="flex items-center gap-3 px-3 py-2 bg-gray-50 rounded-md">
                            <span className="text-xs text-gray-800">{selected.full_name}</span>
                            <ArrowRight size={12} className="text-brand shrink-0" />
                            <Badge className="bg-brand/10 text-brand text-3xs">{r.relationship_type}</Badge>
                            <ArrowRight size={12} className="text-brand shrink-0" />
                            <button
                              onClick={() => { const e = entities.find((e) => e.id === otherId); if (e) handleSelect(e); }}
                              className="text-xs text-brand hover:underline"
                            >
                              {otherEntity?.full_name ?? otherId.slice(0, 12) + "…"}
                            </button>
                          </div>
                        );
                      })}
                    </div>
                  </CardContent>
                </Card>
              )}

              {detailError && (
                <Card className="bg-white border-gray-200 shadow-sm">
                  <CardContent className="py-10 text-center space-y-2">
                    <p className="text-sm text-red-600 font-medium">{detailError}</p>
                    <button
                      onClick={() => handleSelect(selected)}
                      className="text-xs px-3 py-1 border border-gray-200 rounded hover:bg-gray-50 text-gray-700"
                    >
                      Retry
                    </button>
                  </CardContent>
                </Card>
              )}

              {!detailError && (selected.roles ?? []).length === 0 && (selected.relationships ?? []).length === 0 && (
                <Card className="bg-white border-gray-200 shadow-sm">
                  <CardContent className="py-10 text-center">
                    <p className="text-sm text-gray-500">No roles or relationships recorded</p>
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
