"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Network,
  BookUser,
  GitBranch,
  Copy,
  PieChart,
  AlertTriangle,
} from "lucide-react";
import { cn, isExactPath } from "@/lib/utils";
import { useScreenAccess } from "@/lib/access/useScreenAccess";

const NAV_ITEMS = [
  { label: "Entity Registry",        href: "/relationships",                     icon: BookUser },
  { label: "Relationship Explorer",  href: "/relationships/explorer",            icon: GitBranch },
  { label: "Cross-Client Matches",   href: "/relationships/cross-client",        icon: Copy },
  { label: "Ownership Map",          href: "/relationships/ownership-map",       icon: PieChart },
  { label: "Risk Intelligence",      href: "/relationships/intelligence",        icon: AlertTriangle },
];

export function RelationshipsPanel() {
  const pathname = usePathname();
  // Each entry is offered by the one table the menu and the page gate ask (POST-A-543).
  const { offered } = useScreenAccess();
  const items = NAV_ITEMS.filter((i) => offered(i.href));

  return (
    <div className="flex flex-col h-full text-white">
      {/* Header */}
      <div className="flex items-center gap-2 px-4 py-4 border-b border-white/10 shrink-0">
        <div className="w-6 h-6 rounded-md bg-white/10 flex items-center justify-center">
          <Network size={12} className="text-white" />
        </div>
        <div>
          <p className="text-xs font-semibold text-white leading-none">Relationships</p>
          <p className="text-3xs text-white/70 mt-0.5 leading-none">Entity intelligence</p>
        </div>
      </div>

      {/* Nav items */}
      <nav className="flex-1 overflow-y-auto py-2 px-2">
        {items.map(({ label, href, icon: Icon }) => {
          const isActive =
            href === "/relationships"
              ? isExactPath(pathname, "/relationships")
              : pathname === href || pathname.startsWith(href + "/");
          return (
            <Link
              key={href}
              href={href}
              className={cn(
                "flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium transition-colors mb-0.5",
                isActive
                  ? "bg-white text-brand after:ml-auto after:h-1.5 after:w-1.5 after:shrink-0 after:rounded-full after:bg-gold"
                  : "text-white/80 hover:text-white hover:bg-white/10"
              )}
            >
              <Icon size={13} className="shrink-0" />
              {label}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
