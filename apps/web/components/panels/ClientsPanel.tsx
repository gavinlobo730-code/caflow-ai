"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Users,
  KanbanSquare,
  ExternalLink,
  FolderOpen,
  Search,
  ListChecks,
  Plus,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { usePermissions } from "@/lib/auth/AuthContext";
import { ADD_CLIENT_HREF, ADD_CLIENT_LABEL } from "@/lib/clients/addClient";
import { useScreenAccess } from "@/lib/access/useScreenAccess";

const CLIENTS_ITEMS = [
  { href: "/clients", label: "All Clients", icon: Users },
  { href: "/pipeline", label: "Pipeline", icon: KanbanSquare },
  // THE CLIENT-ONBOARDING TRACKER (sweep-auth-and-public-05). It used to sit
  // at /onboarding/checklist, sharing a path prefix with the unrelated firm
  // SIGNUP wizard at /onboarding — which matched `AppShell`'s NO_SHELL entry
  // for that wizard and left it with no shell at all until both that entry
  // and the public-path one were made exact (see lib/auth/public-paths.ts).
  // It now lives under /clients, whose onboarding it tracks; the forwarding
  // page left at the old URL was deleted by POST-A-562, nothing linking to it.
  { href: "/clients/onboarding", label: "Client Onboarding", icon: ListChecks },
  { href: "/client-portal", label: "Client Portal", icon: ExternalLink },
  // Two distinct document surfaces: /documents is the OCR/intelligence
  // pipeline; /clients/documents is expiry-tracked Storage-backed vault.
  { href: "/documents", label: "Documents", icon: FolderOpen },
  { href: "/clients/documents", label: "Document Vault", icon: FolderOpen },
];

interface ClientsPanelProps {
  onOpenSearch: () => void;
}

export function ClientsPanel({ onOpenSearch }: ClientsPanelProps) {
  const pathname = usePathname();
  // Offered to those the server lets add a client (a Manager or a Partner), by the permission map and not a role list here
  // (POST-A-488): a tester who looked here for a way to add a company found none.
  const { can } = usePermissions();
  const canAdd = can("client", "write");
  // The pipeline is every lead of the firm and is read with pipeline:read (POST-A-543): the entry is offered to whoever holds
  // it. `can()` answers false until the permissions are known, so the entry appears once they are and never flashes away.
  const { offered } = useScreenAccess();
  const items = CLIENTS_ITEMS.filter((item) => offered(item.href) && (item.href !== "/pipeline" || can("pipeline", "read")));

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="px-4 py-3 border-b border-white/10 shrink-0">
        <p className="text-sm font-semibold text-white">Clients</p>
        <p className="text-2xs text-white/70 mt-0.5">Client management</p>
      </div>

      {/* Search shortcut */}
      <div className="px-2 py-2 border-b border-white/10 shrink-0">
        <button
          onClick={onOpenSearch}
          className="flex items-center gap-2 w-full px-2.5 py-1.5 rounded-[7px] bg-white/10 text-xs text-white/70 hover:text-white hover:bg-white/15 transition-all duration-75"
        >
          <Search size={12} className="shrink-0" />
          <span className="flex-1 text-left">Search clients...</span>
          <kbd className="text-3xs text-white/50 font-mono">⌘K</kbd>
        </button>
      </div>

      {canAdd && (
        <div className="px-2 pt-2 shrink-0">
          <Link
            href={ADD_CLIENT_HREF}
            className="flex items-center justify-center gap-2 w-full px-2.5 py-1.5 rounded-[7px] bg-gold text-xs font-semibold text-brand-dark hover:bg-gold-surface transition-colors"
          >
            <Plus size={13} className="shrink-0" />
            <span>{ADD_CLIENT_LABEL}</span>
          </Link>
        </div>
      )}

      {/* Nav */}
      <nav className="flex-1 overflow-y-auto py-2 px-2">
        <p className="text-3xs font-semibold uppercase tracking-[0.08em] text-white/60 px-2 mb-1.5 mt-1">
          Navigate
        </p>
        <div className="space-y-0.5">
          {items.map(({ href, label, icon: Icon }) => {
            const active =
              href === "/clients"
                ? pathname === "/clients" || pathname.startsWith("/clients/")
                : pathname === href || pathname.startsWith(href + "/");
            return (
              <Link
                key={href}
                href={href}
                className={cn(
                  "flex items-center gap-2.5 px-2.5 py-2 rounded-[7px] text-xs font-medium transition-all duration-75",
                  active
                    ? "bg-white text-brand after:ml-auto after:h-1.5 after:w-1.5 after:shrink-0 after:rounded-full after:bg-gold"
                    : "text-white/80 hover:bg-white/10 hover:text-white"
                )}
              >
                <Icon
                  size={15}
                  className={cn(
                    "shrink-0",
                    active ? "text-brand" : "text-white/60"
                  )}
                />
                <span className="truncate">{label}</span>
              </Link>
            );
          })}
        </div>

        <div className="mt-4 mx-2 p-2.5 rounded-[7px] bg-white/10">
          <p className="text-2xs text-white/80 leading-relaxed">
            Select a client from{" "}
            <Link href="/clients" className="font-medium text-white underline underline-offset-2">
              All Clients
            </Link>{" "}
            to view their GST, TDS, Income Tax and more.
          </p>
        </div>
      </nav>
    </div>
  );
}
